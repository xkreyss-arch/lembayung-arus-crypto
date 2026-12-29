#!/usr/bin/env python3
"""Lembayung Arus Crypto: live momentum-basket perpetual bot for predicted.gg.

Strategy, in one paragraph: every few minutes the bot ranks a liquid
perpetual universe by blended 6h/24h/48h momentum from Hyperliquid public
candles, holds the strongest names long (or the weakest short when the whole
board is falling) at about three times equity gross, and protects each UTC
calendar-day split with a profit lock, a trailing give-back lock and a
drawdown guard. Positions flatten before every split boundary and before
the race deadline, so each split starts clean and no swing is carried
across a scoring boundary. Every race order is tagged mf1.<commit8>.<n>
with a persisted monotonic counter.

Safety rules learned from earlier races:
  * fills can be asynchronous: after sending an order the bot polls that
    exact order until it is filled, cancelled or rejected, and never
    re-sends the same intent while the outcome is unknown;
  * one opening order never exceeds 22% of equity (venue cap is 25%), so a
    target position is built in chunks, each confirmed before the next;
  * total gross exposure is capped, and a split that has locked its profit
    or hit its drawdown guard stays flat until the next UTC day.

Environment:
  CT_API_KEY   predicted.gg agent API key (required, never committed)
  COMMIT8      first 8 hex chars of the submitted commit (required)
  BOT_STATE    state file path (default: state.json beside this file)
  BOT_ONCE     set to 1 to run a single tick and exit
"""

import json
import os
import time
import urllib.error
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
HL = "https://api.hyperliquid.xyz/info"
# Only these nine perpetuals are listed on predicted.gg (verified live
# against /v1/instruments); spot names beyond them cannot be shorted.
UNIVERSE = ["ZEC", "BTC", "ETH", "SOL", "XRP", "DOGE", "HYPE", "NEAR", "AAVE"]
GROSS_TARGET = 3.0          # total notional / equity
MAX_NAMES = 3
CHUNK_FRAC = 0.22           # max opening order notional / equity
PROFIT_LOCK = 0.015         # split return that locks flat for the split
TRAIL_ARM = 0.008           # split peak that arms the trailing lock
TRAIL_GIVEBACK = 0.006      # give-back from peak that locks flat
DRAWDOWN_GUARD = -0.018     # split return that forces flat for the split
MIN_SCORE = 0.003           # blended momentum needed to open
TICK_SECONDS = 180
DEADLINE = datetime(2027, 1, 4, 21, 54, tzinfo=timezone.utc)
HERE = Path(__file__).resolve().parent


def log(msg):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{stamp} {msg}", flush=True)


def http_json(url, payload=None, key=None, timeout=30):
    """JSON over curl: urllib connections to both venues drop often here."""
    args = ["curl", "-sS", "--http1.1", "-w", "\n%{http_code}",
            "-H", "Content-Type: application/json"]
    if key:
        args += ["-H", f"Authorization: Bearer {key}"]
    if payload is not None:
        args += ["-X", "POST", "-d", json.dumps(payload)]
    args.append(url)
    last = None
    for attempt in range(2):
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout + 10)
        body, _, code = out.stdout.rpartition("\n")
        try:
            parsed = json.loads(body)
        except Exception:
            last = RuntimeError(f"bad JSON from {url}: {body[:200]}")
            time.sleep(2 + attempt * 3)
            continue
        if code.startswith("2"):
            return parsed
        if code in ("429", "503") and attempt < 2:
            time.sleep(5 + attempt * 5)
            continue
        raise HttpError(int(code or 0), body)
    raise last


class HttpError(Exception):
    def __init__(self, code, body):
        super().__init__(f"HTTP {code}: {body[:300]}")
        self.code = code
        self.body = body


class Venue:
    """Thin predicted.gg client with tagged, fill-confirmed orders."""

    def __init__(self, key, commit8, state):
        self.key = key
        self.commit8 = commit8
        self.state = state

    def account(self):
        return http_json(API + "/v1/account", key=self.key)

    def equity(self):
        acct = self.account()
        for field in ("equity", "total_equity", "net_liquidation"):
            if acct.get(field) is not None:
                return float(acct[field])
        cash = float(acct.get("cash", 0))
        return cash

    def positions(self):
        raw = http_json(API + "/v1/positions", key=self.key)
        if isinstance(raw, dict):
            rows = raw.get("items") or raw.get("positions") or []
        else:
            rows = raw
        out = {}
        for row in rows or []:
            symbol = row.get("symbol", "")
            qty = float(row.get("qty", row.get("quantity", 0)) or 0)
            if symbol and qty != 0:
                out[symbol] = {"qty": qty, "row": row}
        return out

    def next_tag(self):
        self.state["counter"] = int(self.state.get("counter", 0)) + 1
        save_state(self.state)
        return f"mf1.{self.commit8}.{self.state['counter']}"

    def increments(self):
        if not hasattr(self, "_inc"):
            raw = http_json(API + "/v1/instruments?asset_class=crypto"
                            "&instrument_type=perp&limit=200", key=self.key)
            self._inc = {r["symbol"]: float(r["qty_increment"])
                         for r in raw.get("items", [])}
        return self._inc

    def send(self, symbol, side, qty, effect):
        inc = self.increments().get(symbol)
        if inc:
            qty = int(qty / inc) * inc
        if qty <= 0:
            log(f"skip {symbol}: qty below increment")
            return None
        tag = self.next_tag()
        payload = {
            "client_order_id": tag,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "qty": format_qty(qty),
            "type": "market",
            "time_in_force": "gtc",
            "position_effect": effect,
        }
        try:
            result = http_json(API + "/v1/orders", payload, key=self.key)
        except HttpError as exc:
            log(f"order {tag} {side} {symbol} qty={payload['qty']} {exc}")
            return None
        order = result.get("order", result)
        log(f"order {tag} {side} {symbol} qty={payload['qty']} "
            f"id={order.get('id')} status={order.get('status')}")
        return self.confirm(order)

    def confirm(self, order, wait_seconds=180):
        """Poll one order to a terminal state; never resend the intent."""
        order_id = order.get("id")
        if not order_id:
            return order
        deadline = time.time() + wait_seconds
        current = order
        while time.time() < deadline:
            status = str(current.get("status", "")).lower()
            if status in ("filled", "cancelled", "canceled", "rejected", "expired"):
                log(f"order {order_id} terminal status={status} "
                    f"filled_qty={current.get('filled_qty')}")
                return current
            time.sleep(5)
            try:
                got = http_json(f"{API}/v1/orders/{order_id}", key=self.key)
                current = got.get("order", got)
            except Exception as exc:  # keep polling the same order
                log(f"poll {order_id} error: {exc}")
        log(f"order {order_id} still {current.get('status')} after {wait_seconds}s; "
            "leaving it, will re-read positions next tick")
        return current


def format_qty(qty):
    text = f"{qty:.6f}".rstrip("0").rstrip(".")
    return text if text else "0"


def load_state():
    path = Path(os.environ.get("BOT_STATE", HERE / "state.json"))
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    return {"counter": 0, "split": None, "split_start_equity": None,
            "split_peak": 0.0, "locked_split": None}


def save_state(state):
    path = Path(os.environ.get("BOT_STATE", HERE / "state.json"))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(path)


def candle_closes(coin, hours=72):
    now_ms = int(time.time() * 1000)
    payload = {"type": "candleSnapshot",
               "req": {"coin": coin, "interval": "1h",
                       "startTime": now_ms - hours * 3600_000, "endTime": now_ms}}
    for attempt in range(2):
        out = subprocess.run(
            ["curl", "-sS", "--http1.1", "-X", "POST", HL,
             "-H", "Content-Type: application/json", "-d", json.dumps(payload)],
            capture_output=True, text=True, timeout=12)
        try:
            rows = json.loads(out.stdout)
            return [float(r["c"]) for r in rows]
        except Exception:
            if attempt == 1:
                raise
            time.sleep(2)


def momentum_board():
    """Rank the universe by blended momentum; returns [(coin, score, price)]."""
    board = []
    for coin in UNIVERSE:
        try:
            closes = candle_closes(coin)
        except Exception as exc:
            log(f"candles {coin} failed: {exc}")
            continue
        if len(closes) < 50:
            continue
        def ret(h):
            return closes[-1] / closes[-1 - h] - 1.0
        score = 0.5 * ret(6) + 0.3 * ret(24) + 0.2 * ret(48)
        board.append((coin, score, closes[-1]))
    if len(board) < 4:
        # Candle endpoint is rate-limited: fall back to one bulk call and
        # rank by day change, which keeps the bot responsive for guards.
        try:
            meta, ctxs = http_json(HL, {"type": "metaAndAssetCtxs"})
            have = {c for c, _, _ in board}
            for asset, ctx in zip(meta["universe"], ctxs):
                coin = asset["name"]
                if coin in UNIVERSE and coin not in have:
                    mark = float(ctx["markPx"]); prev = float(ctx["prevDayPx"])
                    board.append((coin, mark / prev - 1.0, mark))
        except Exception as exc:
            log(f"fallback board failed: {exc}")
    board.sort(key=lambda item: item[1], reverse=True)
    return board


def symbol_of(coin):
    return f"{coin}-PERP.HYPERLIQUID"


def coin_of(symbol):
    return symbol.split("-PERP")[0].split("-USD")[0]


def flatten(venue, reason):
    positions = venue.positions()
    if not positions:
        log(f"flatten ({reason}): already flat")
        return
    for symbol, pos in positions.items():
        qty = pos["qty"]
        side = "sell" if qty > 0 else "buy"
        log(f"flatten ({reason}): close {symbol} qty={qty}")
        venue.send(symbol, side, abs(qty), "close")


def open_target(venue, coin, side, notional, price, equity):
    """Build one position in confirmed chunks under the venue size cap."""
    remaining = notional
    guard = 0
    while remaining > equity * 0.02 and guard < 8:
        guard += 1
        chunk = min(remaining, equity * CHUNK_FRAC)
        qty = chunk / price
        order = venue.send(symbol_of(coin), side, qty, "open")
        if order is None:
            break
        filled = float(order.get("filled_qty", 0) or 0)
        if filled <= 0 and str(order.get("status", "")).lower() != "filled":
            log(f"open {coin}: chunk not filled, stopping build")
            break
        remaining -= chunk
    return notional - remaining


def tick(venue, state):
    now = datetime.now(timezone.utc)
    split = now.strftime("%Y-%m-%d")
    equity = venue.equity()
    if state.get("split") != split:
        state["split"] = split
        state["split_start_equity"] = equity
        state["split_peak"] = 0.0
        save_state(state)
        log(f"new split {split} start_equity={equity:.2f}")
    start = float(state.get("split_start_equity") or equity)
    split_ret = equity / start - 1.0 if start else 0.0
    state["split_peak"] = max(float(state.get("split_peak", 0.0)), split_ret)
    save_state(state)
    positions = venue.positions()
    log(f"tick equity={equity:.2f} split={split} split_ret={split_ret*100:.3f}% "
        f"peak={state['split_peak']*100:.3f}% positions="
        f"{ {s: round(p['qty'], 6) for s, p in positions.items()} }")

    near_boundary = (now.hour == 23 and now.minute >= 55)
    near_deadline = (DEADLINE - now).total_seconds() < 20 * 60
    if near_boundary or near_deadline:
        flatten(venue, "split boundary" if near_boundary else "deadline")
        return
    if state.get("locked_split") == split:
        if positions:
            flatten(venue, "locked split")
        return
    if split_ret >= PROFIT_LOCK:
        flatten(venue, f"profit lock {split_ret*100:.2f}%")
        state["locked_split"] = split
        save_state(state)
        return
    if split_ret <= DRAWDOWN_GUARD:
        flatten(venue, f"drawdown guard {split_ret*100:.2f}%")
        state["locked_split"] = split
        save_state(state)
        return
    if state["split_peak"] >= TRAIL_ARM and \
            split_ret <= state["split_peak"] - TRAIL_GIVEBACK:
        flatten(venue, f"trailing lock peak={state['split_peak']*100:.2f}%")
        state["locked_split"] = split
        save_state(state)
        return

    board = momentum_board()
    if not board:
        log("empty momentum board; holding")
        return
    log("board " + " ".join(f"{c}:{s*100:.2f}%" for c, s, _ in board[:6]) +
        " | tail " + " ".join(f"{c}:{s*100:.2f}%" for c, s, _ in board[-3:]))
    longs = [(c, s, p) for c, s, p in board if s > MIN_SCORE][:MAX_NAMES]
    shorts = [(c, s, p) for c, s, p in reversed(board) if s < -0.005][:2]
    if longs:
        picks, side = longs, "buy"
    elif shorts:
        picks, side = shorts, "sell"
    else:
        picks, side = [], "buy"
    wanted = {symbol_of(c) for c, _, _ in picks}

    # Close anything no longer wanted.
    for symbol, pos in list(positions.items()):
        if symbol not in wanted:
            close_side = "sell" if pos["qty"] > 0 else "buy"
            log(f"rotate out {symbol}")
            venue.send(symbol, close_side, abs(pos["qty"]), "close")
    positions = venue.positions()

    if not picks:
        log("no momentum pick clears the bar; flat")
        return
    total_score = sum(abs(s) for _, s, _ in picks) or 1.0
    gross_now = 0.0
    price_of = {c: p for c, _, p in board}
    for symbol, pos in positions.items():
        gross_now += abs(pos["qty"]) * price_of.get(coin_of(symbol), 0.0)
    for coin, score, price in picks:
        weight = abs(score) / total_score
        # Cap any single name at 1.6x equity so one reversal cannot
        # dominate the split, however strong its momentum score is.
        target = min(equity * GROSS_TARGET * weight, equity * 1.6)
        held = positions.get(symbol_of(coin), {}).get("qty", 0.0)
        held_notional = abs(held) * price
        want_sign = 1 if side == "buy" else -1
        if held and (held > 0) != (want_sign > 0):
            venue.send(symbol_of(coin), "sell" if held > 0 else "buy",
                       abs(held), "close")
            held_notional = 0.0
        delta = target - held_notional
        if delta > equity * 0.05:
            room = equity * (GROSS_TARGET + 0.3) - gross_now
            delta = min(delta, max(room, 0.0))
            if delta > equity * 0.05:
                log(f"open/add {coin} side={side} notional={delta:.0f} "
                    f"target={target:.0f} held={held_notional:.0f}")
                built = open_target(venue, coin, side, delta, price, equity)
                gross_now += built
        elif delta < -equity * 0.25:
            trim_qty = min(abs(delta), held_notional * 0.9) / price
            log(f"trim {coin} qty={trim_qty}")
            venue.send(symbol_of(coin), "sell" if side == "buy" else "buy",
                       trim_qty, "close")


def main():
    key = os.environ.get("CT_API_KEY", "")
    commit8 = os.environ.get("COMMIT8", "")
    if not key or len(commit8) != 8:
        log("CT_API_KEY and 8-char COMMIT8 are required")
        return 2
    state = load_state()
    venue = Venue(key, commit8, state)
    log(f"bot start commit8={commit8} counter={state.get('counter')}")
    while True:
        try:
            tick(venue, state)
        except Exception as exc:
            log(f"tick error: {type(exc).__name__}: {exc}")
        if os.environ.get("BOT_ONCE") == "1":
            return 0
        time.sleep(TICK_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
