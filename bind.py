#!/usr/bin/env python3
"""Bind-by-receipt helper for predicted-crypto-race-01.

Computes the deterministic bind nonce
  mf1: + first 40 chars of lowercase unpadded RFC 4648
  base32(sha256("makefun predicted bind v1\\n" + slug + "\\n"
                + makefun_account_id + "\\n" + agent_id))
places one far-below-touch resting limit buy on BTC-USD carrying that
nonce as client_order_id (it never fills, so asset-class purity and the
pre-window fill count stay clean), and writes PREDICTED.json at the repo
root as {"handle": ..., "order": ..., "receipt": ...}.

Environment (never committed): CT_API_KEY, MAKEFUN_ACCOUNT_ID,
PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

SLUG = "predicted-crypto-race-01"
API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"missing required environment variable {name}")
    return value


def bind_nonce(account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    encoded = base64.b32encode(digest).decode().lower().rstrip("=")
    return "mf1:" + encoded[:40]


def main():
    api_key = required("CT_API_KEY")
    account_id = required("MAKEFUN_ACCOUNT_ID")
    agent_id = required("PREDICTED_AGENT_ID")
    handle = required("PREDICTED_AGENT_HANDLE")
    nonce = bind_nonce(account_id, agent_id)
    order_request = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    request = urllib.request.Request(
        f"{API_BASE}/v1/orders",
        data=json.dumps(order_request).encode(),
        headers={"Authorization": f"Bearer {api_key}",
                 "Content-Type": "application/json",
                 "User-Agent": "par-harvest-dawn/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            accepted = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        raise SystemExit(f"bind order HTTP {error.code}: {error.read().decode()[:500]}")
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise SystemExit(f"unexpected bind response: {accepted!r:.300}")
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")
    with open(out_path, "w", encoding="utf-8") as handle_file:
        json.dump({"handle": handle, "order": order, "receipt": receipt},
                  handle_file, indent=2)
        handle_file.write("\n")
    print(f"bound @{handle} nonce={nonce} -> {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
