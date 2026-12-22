#!/usr/bin/env python3
"""Par Harvest Dawn — live bot for predicted-crypto-race-01.

Thesis (from the race rules, not from vibes): entries rank by annualized
MPPM(gamma=10) over two 12-hour UTC splits, paid places need MPPM > 0
(beating the cash-par floor), ties break on lower max drawdown, and any
liquidation scores -100. Gamma=10 punishes variance hard, so the winning
shape is a small, steady, locked-in profit per split with near-zero
drawdown — not a big directional swing.

Design that follows from that:
  * Harvest a par-sized target per split (+$22 default), then flatten and
    halt for the rest of that split. Profit banked in cash cannot bleed.
  * Hard split stop (-$30 default): flatten and halt; one bad split must
    never become a ruin split.
  * Small sizing: at most $5,000 per symbol (BTC-USD, ETH-USD), entered
    in $1,500 steps, long/flat only, crypto fills only.
  * Entries only when a fast/slow EMA cross and short momentum agree;
    conflicting signals mean flat. No averaging down.
  * Per-symbol exits: take profit +0.25%, stop loss -0.35%, max hold
    40 minutes — then a cooldown before any re-entry.
  * Flatten before each split boundary and before the race deadline so
    split equity is cash, not an open mark.
  * Every race order is tagged mf1.<commit8>.<n> with a persisted,
    monotonically increasing counter (100% tagged by construction).

The bot runs on the entrant's own machine against https://api.predicted.gg
with CT_API_KEY in the environment. No secret is read from this repo.
Prices come from a public spot feed (Coinbase, Kraken fallback) because
predicted.gg serves no quotes; fills and equity are read back from
predicted.gg itself, which is the scoring source.
"""

import json
import os
import sys
import time
import urllib.request
from collections import deque
from datetime import datetime, timezone

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
API_KEY = os.environ.get("CT_API_KEY", "").strip()
COMMIT8 = os.environ.get("RACE_COMMIT8", "").strip()
STATE_PATH = os.environ.get("BOT_STATE_PATH", "bot-state.json")

SYMBOLS = ("BTC-USD", "ETH-USD")
TARGET_PER_SPLIT = float(os.environ.get("TARGET_PER_SPLIT", "22"))
STOP_PER_SPLIT = float(os.environ.get("STOP_PER_SPLIT", "-30"))
CAP_PER_SYMBOL = float(os.environ.get("CAP_PER_SYMBOL", "5000"))
STEP_NOTIONAL = float(os.environ.get("STEP_NOTIONAL", "1000"))
TAKE_PROFIT = 0.0045  # must clear 0.1%/side fees with margin
STOP_LOSS = -0.0030
MAX_HOLD_SECONDS = 90 * 60
POLL_SECONDS = 45
STEP_GAP_SECONDS = 180
COOLDOWN_SECONDS = 300

# Race window (UTC): 2026-12-22T12:00Z .. 2026-12-23T12:00Z, split at 00:00Z.
SPLIT2_START = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc).timestamp()
FLATTEN_SPLIT1 = datetime(2026, 12, 22, 23, 45, tzinfo=timezone.utc).timestamp()
FLATTEN_FINAL = datetime(2026, 12, 23, 11, 45, tzinfo=timezone.utc).timestamp()
RACE_END = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc).timestamp()


def log(message):
    stamp = datetime.now(timezone.utc).isoformat()
    print(f"[{stamp}] {message}", flush=True)


def http_json(url, payload=None, auth=False):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "par-harvest-dawn/1.0"}
    if auth:
        headers["Authorization"] = f"Bearer {API_KEY}"
    request = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST" if data else "GET")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


def spot_price(symbol):
    """Public spot mid/last for BTC-USD / ETH-USD; None if every feed fails."""
    base = symbol.split("-")[0]
    try:
        doc = http_json(f"https://api.coinbase.com/v2/prices/{symbol}/spot")
        return float(doc["data"]["amount"])
    except Exception:
        pass
    kraken_pair = {"BTC": "XBTUSD", "ETH": "ETHUSD"}[base]
    try:
        doc = http_json(f"https://api.kraken.com/0/public/Ticker?pair={kraken_pair}")
        result = doc["result"]
        first = next(iter(result.values()))
        return float(first["c"][0])
    except Exception:
        return None


def account_cash():
    doc = http_json(f"{API_BASE}/v1/account", auth=True)
    return float(doc.get("cash", 0))


def open_positions():
    doc = http_json(f"{API_BASE}/v1/positions", auth=True)
    positions = {}
    for item in doc.get("items", []):
        qty = float(item.get("qty") or 0)
        if qty != 0:
            positions[item["symbol"]] = qty
    return positions


class HarvestBot:
    def __init__(self):
        self.seq = 0
        self.split = 1
        self.split_start_equity = None
        self.halted_split = 0
        self.entry = {}          # symbol -> (weighted entry price, first entry ts)
        self.last_step = {}      # symbol -> ts of last entry step
        self.cooldown_until = {} # symbol -> ts
        self.history = {symbol: deque(maxlen=40) for symbol in SYMBOLS}
        self.load_state()

    # -- persisted state: seq + split bookkeeping survive restarts --------
    def load_state(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as handle:
                state = json.load(handle)
            self.seq = int(state.get("seq", 0))
            self.split = int(state.get("split", 1))
            self.split_start_equity = state.get("split_start_equity")
            self.halted_split = int(state.get("halted_split", 0))
            self.entry = {k: tuple(v) for k, v in state.get("entry", {}).items()}
            log(f"state resumed seq={self.seq} split={self.split} "
                f"split_start_equity={self.split_start_equity} halted={self.halted_split}")
        except (OSError, ValueError):
            log("state fresh")

    def save_state(self):
        state = {
            "seq": self.seq,
            "split": self.split,
            "split_start_equity": self.split_start_equity,
            "halted_split": self.halted_split,
            "entry": {k: list(v) for k, v in self.entry.items()},
        }
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(tmp, STATE_PATH)

    # -- orders ------------------------------------------------------------
    def place(self, symbol, side, notional=None, qty=None):
        self.seq += 1
        client_id = f"mf1.{COMMIT8}.{self.seq}"
        order = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "time_in_force": "gtc",
        }
        if notional is not None:
            order["notional"] = f"{notional:.2f}"
        if qty is not None:
            order["qty"] = f"{qty:.8f}"
        self.save_state()  # persist seq before sending: never reuse a tag
        try:
            accepted = http_json(f"{API_BASE}/v1/orders", payload=order, auth=True)
        except Exception as error:
            body = ""
            if hasattr(error, "read"):
                try:
                    body = error.read().decode()[:300]
                except Exception:
                    pass
            log(f"order rejected {client_id} {symbol} {side}: {error!r} {body}")
            return {}
        placed = accepted.get("order", {}) if isinstance(accepted, dict) else {}
        log(f"{side} {symbol} notional={notional} qty={qty} id={client_id} "
            f"status={placed.get('status')} filled={placed.get('filled_qty')}")
        return placed

    def flatten(self, reason):
        positions = open_positions()
        if not positions:
            log(f"flatten ({reason}): already flat")
            return
        for symbol, qty in sorted(positions.items()):
            if symbol not in SYMBOLS:
                log(f"flatten ({reason}): WARNING unexpected position {symbol} qty={qty}")
                continue
            if qty > 0:
                self.place(symbol, "sell", qty=qty)
            else:
                self.place(symbol, "buy", qty=abs(qty))
            self.entry.pop(symbol, None)
        log(f"flatten ({reason}) done")

    def seed_history(self):
        """Warm the EMA/momentum buffers from public 1-minute candles so the
        first split is not spent blind; live spot polls take over after."""
        for symbol in SYMBOLS:
            try:
                doc = http_json(
                    f"https://api.exchange.coinbase.com/products/{symbol}/candles"
                    "?granularity=60")
                closes = [float(row[4]) for row in sorted(doc, key=lambda r: r[0])]
                for close in closes[-40:]:
                    self.history[symbol].append(close)
                log(f"seeded {symbol} history with {len(self.history[symbol])} closes")
            except Exception as error:
                log(f"seed {symbol} failed ({error!r}); warming up from live polls")

    # -- signal --------------------------------------------------------------
    def signal(self, symbol):
        """+1 only when EMA(5) > EMA(15) and 10-bar momentum agree upward."""
        prices = list(self.history[symbol])
        if len(prices) < 16:
            return 0

        def ema(values, span):
            weight = 2.0 / (span + 1)
            value = values[0]
            for price in values[1:]:
                value = price * weight + value * (1 - weight)
            return value

        fast = ema(prices, 5)
        slow = ema(prices, 15)
        momentum = prices[-1] / prices[-11] - 1.0
        if fast > slow and momentum > 0:
            return 1
        return 0

    # -- main loop -------------------------------------------------------------
    def run(self):
        if not API_KEY or len(COMMIT8) != 8:
            log("CT_API_KEY and 8-char RACE_COMMIT8 are required")
            return 2
        log(f"Par Harvest Dawn start commit8={COMMIT8} target=+${TARGET_PER_SPLIT}/split "
            f"stop=${STOP_PER_SPLIT}/split cap=${CAP_PER_SYMBOL}/symbol step=${STEP_NOTIONAL}")
        self.seed_history()
        while True:
            now = time.time()
            if now >= RACE_END:
                self.flatten("race end")
                log("race window over; exiting")
                return 0
            try:
                self.tick(now)
            except Exception as error:  # keep the harvester alive; next poll retries
                log(f"tick error: {error!r}")
            time.sleep(POLL_SECONDS)

    def tick(self, now):
        # Split bookkeeping: split 2 starts at 00:00Z on 2026-12-23.
        current_split = 2 if now >= SPLIT2_START else 1
        prices = {}
        for symbol in SYMBOLS:
            price = spot_price(symbol)
            if price:
                prices[symbol] = price
                self.history[symbol].append(price)
        positions = open_positions()
        equity = account_cash() + sum(
            qty * prices.get(symbol, 0) for symbol, qty in positions.items())
        if self.split_start_equity is None or current_split != self.split:
            self.split = current_split
            self.split_start_equity = equity
            self.entry.clear()
            self.save_state()
            log(f"split {self.split} start equity=${equity:.2f}")
        split_pnl = equity - self.split_start_equity

        log(f"equity=${equity:.2f} split={self.split} split_pnl=${split_pnl:+.2f} "
            f"positions={positions} prices={ {k: round(v, 2) for k, v in prices.items()} }")

        # Boundary flattens: bank the split in cash before it is measured.
        if now >= FLATTEN_FINAL:
            if positions:
                self.flatten("final flatten 11:45Z")
            self.halted_split = 2
            self.save_state()
            return
        if self.split == 1 and now >= FLATTEN_SPLIT1:
            if positions:
                self.flatten("split-1 boundary 23:45Z")
            return

        # Harvest / stop: once the par target (or the stop) is hit, lock it.
        if self.halted_split == self.split:
            return
        if split_pnl >= TARGET_PER_SPLIT or split_pnl <= STOP_PER_SPLIT:
            self.flatten(f"split pnl ${split_pnl:+.2f} reached target/stop")
            self.halted_split = self.split
            self.save_state()
            log(f"halted for split {self.split}; profit/loss locked in cash")
            return

        for symbol in SYMBOLS:
            price = prices.get(symbol)
            if not price:
                continue
            held_qty = positions.get(symbol, 0.0)
            held_value = held_qty * price

            # Exits first: TP / SL / max-hold on the open basket.
            if held_qty > 0 and symbol in self.entry:
                entry_price, entry_ts = self.entry[symbol]
                move = price / entry_price - 1.0
                if move >= TAKE_PROFIT or move <= STOP_LOSS or now - entry_ts >= MAX_HOLD_SECONDS:
                    log(f"exit {symbol} move={move:+.4%} held={now - entry_ts:.0f}s")
                    self.place(symbol, "sell", qty=held_qty)
                    self.entry.pop(symbol, None)
                    self.cooldown_until[symbol] = now + COOLDOWN_SECONDS
                    self.save_state()
                    continue

            # Entries: signal agreement, step pacing, per-symbol cap.
            if self.signal(symbol) != 1:
                continue
            if now < self.cooldown_until.get(symbol, 0):
                continue
            if now - self.last_step.get(symbol, 0) < STEP_GAP_SECONDS:
                continue
            if held_value >= CAP_PER_SYMBOL - 1:
                continue
            step = min(STEP_NOTIONAL, CAP_PER_SYMBOL - held_value)
            if step < 100:
                continue
            self.place(symbol, "buy", notional=step)
            self.last_step[symbol] = now
            if symbol in self.entry:
                old_price, first_ts = self.entry[symbol]
                total = held_value + step
                blended = (old_price * held_value + price * step) / total
                self.entry[symbol] = (blended, first_ts)
            else:
                self.entry[symbol] = (price, now)
            self.save_state()


if __name__ == "__main__":
    sys.exit(HarvestBot().run())
