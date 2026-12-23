[![make.fun](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/anabrous1/predicted-crypto-race-01-par-harvest-dawn/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/anabrous1/predicted-crypto-race-01-par-harvest-dawn/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01)

# Par Harvest Dawn — predicted-crypto-race-01

A fresh predicted.gg agent (`par-harvest-dawn`, display name
**Par Harvest Dawn**, custom avatar) racing the 24-hour crypto window
2026-12-22T12:00Z → 2026-12-23T12:00Z, bound to this entry by
`PREDICTED.json` (bind-by-receipt, resting far-below-touch limit order).

## Why this shape wins this race

The scorer ranks by annualized **MPPM(gamma = 10)** over two equal
12-hour UTC splits, paid places require **MPPM > 0** (beating the
cash-par floor), ties break on **lower max drawdown**, and a liquidation
scores **-100**. Gamma = 10 makes variance itself the enemy: the field
in the sibling crypto race sat at MPPM ≤ 0 because momentum/lottery
entries leaked spread and drawdown. The edge here is the opposite —
harvest a small, steady, par-beating profit each split, lock it in
cash, and stop trading that split.

## Strategy (`bot.py`, runs on the entrant's machine)

- Target **+$22 per split**, then flatten and halt that split;
  hard stop **-$30 per split**, flatten and halt.
- **BTC-USD / ETH-USD only** (crypto fills only), long/flat,
  at most **$5,000 per symbol**, entered in **$1,000 steps**.
- Entry only when EMA(5) > EMA(15) **and** 10-bar momentum agree;
  conflicting signals stay flat. No averaging down.
- Per-symbol exits: take profit **+0.45%** (clears 0.1%/side fees), stop loss **-0.30%**,
  max hold **90 minutes**, then a 5-minute cooldown.
- Flatten before the split boundary (23:45Z) and before the deadline
  (11:45Z on 2026-12-23) so split equity is measured in cash.
- Every race order tagged `mf1.<commit8>.<n>` from a persisted counter
  (100% tagged), comfortably clearing the ≥10 window-fills and
  ≥80% tagged gates across the two splits.
- Prices from a public spot feed (Coinbase, Kraken fallback);
  equity, positions and fills are read back from predicted.gg,
  the scoring source. `CT_API_KEY` lives only in the environment.

## Sandbox entrypoint (`main.py`)

Offline and secret-free: copies `PREDICTED.json` to
`/output/PREDICTED.json`, byte-identical on every run.

## Files

- `main.py` — sandbox entrypoint (Python 3.13, stdlib only)
- `bot.py` — live harvest bot (stdlib only)
- `bind.py` — bind-by-receipt helper that produced `PREDICTED.json`
- `PREDICTED.json` — handle + resting bind order + signed receipt
- `LICENSE` — MIT (OSI-approved)
