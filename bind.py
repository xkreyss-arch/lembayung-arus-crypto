#!/usr/bin/env python3
"""Bind a fresh predicted.gg agent to this make.fun entry.

Places one far-below-touch resting limit buy on BTC-USD carrying the
deterministic mf1: nonce, then writes PREDICTED.json with the handle, the
order and the signed receipt. The resting order never fills, so it adds no
fill and is excluded from the tagged-order ratio.

Environment:
  CT_API_KEY          predicted.gg agent API key (never committed)
  HANDLE              predicted.gg agent handle
  MAKEFUN_ACCOUNT_ID  make.fun account id of the entrant
  SLUG                competition slug (default predicted-crypto-week-02)
"""

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def call(method, path, key, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "lembayung-arus-bind/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def main():
    key = os.environ["CT_API_KEY"]
    handle = os.environ["HANDLE"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    slug = os.environ.get("SLUG", "predicted-crypto-week-02")
    agent = call("GET", f"/v1/agents/{handle}", key)
    inner = agent.get("agent", agent)
    agent_id = inner.get("id") or agent.get("agent_id")
    if not agent_id:
        print("agent id not found in profile response", file=sys.stderr)
        return 1
    nonce = bind_nonce(slug, account_id, agent_id)
    order = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "qty": "0.0001",
        "type": "limit",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    result = call("POST", "/v1/orders", key, order)
    receipt = result.get("receipt", {})
    placed = result.get("order", order)
    out = {"handle": handle, "order": placed, "receipt": receipt}
    path = Path(__file__).resolve().parent / "PREDICTED.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(f"bound {handle} nonce={nonce} order_id={placed.get('id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
