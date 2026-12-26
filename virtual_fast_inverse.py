#!/usr/bin/env python3
"""GET-only forward comparison of actual FAST fills, original vs inverse direction."""
import csv
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

STATE = Path("virtual_fast_inverse_state_v1.json")
RESULTS = Path("virtual_fast_inverse_results_v1.csv")
SUMMARY = Path("virtual_fast_inverse_summary_v1.json")
SOURCE_STATE = Path("breakout_state_fast_v31.json")
NY = ZoneInfo("America/New_York")
API = "https://paper-api.alpaca.markets/v2"
DATA = "https://data.alpaca.markets/v2/stocks/bars"
TRAIL = .012
SLIP = .0005
FEE = .005
FALLBACK_SPREAD = .001


def dt(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("Timestamp without timezone")
    return t.astimezone(timezone.utc)


def normalized_side(value):
    # Alpaca activity sides distinguish a short sale from an ordinary sale,
    # while the corresponding order uses side="sell" for both.
    aliases = {"buy": "buy", "buy_to_cover": "buy", "sell": "sell", "sell_short": "sell"}
    if value not in aliases:
        raise ValueError("Unknown Alpaca execution side")
    return aliases[value]


def get(url, params=None):
    """The only network primitive. No broker mutation methods are supported."""
    key = os.environ.get("ALPACA_API_KEY") or os.environ["APCA_API_KEY_ID"]
    secret = os.environ.get("ALPACA_SECRET_KEY") or os.environ["APCA_API_SECRET_KEY"]
    if params:
        url += "?" + urlencode(params)
    request = Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}, method="GET")
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def new_state(now):
    return {"version": 1, "started_at": now.isoformat(), "seen": [], "order_cache": {},
            "sources": {}, "checks": {}, "books": {
                name: {"positions": {}, "results": []} for name in ("original", "inverse")}}


def calendar(day):
    rows = get(API + "/calendar", {"start": day, "end": day})
    if not rows:
        return None
    return tuple(datetime.fromisoformat(day + "T" + rows[0][field]).replace(tzinfo=NY).astimezone(timezone.utc)
                 for field in ("open", "close"))


def activities(start, now):
    found, token, tokens = {}, None, set()
    while True:
        params = {"after": start.isoformat(), "until": now.isoformat(), "direction": "asc", "page_size": 100}
        if token:
            params["page_token"] = token
        rows = get(API + "/account/activities/FILL", params)
        if not isinstance(rows, list):
            raise ValueError("Unexpected fill activity response")
        for r in rows:
            if r.get("activity_type") == "FILL":
                found[r["id"]] = r
        if len(rows) < 100:
            break
        token = rows[-1]["id"]
        if token in tokens or len(tokens) >= 100:
            raise ValueError("Fill pagination incomplete")
        tokens.add(token)
    return sorted(found.values(), key=lambda r: (dt(r["transaction_time"]), r["id"]))


def bars(symbols, session, now):
    found, token, tokens = {}, None, set()
    while True:
        params = {"symbols": ",".join(sorted(symbols)), "timeframe": "1Min", "feed": "iex",
                  "adjustment": "raw", "start": session[0].isoformat(),
                  "end": min(now, session[1]).isoformat(), "limit": 10000, "sort": "asc"}
        if token:
            params["page_token"] = token
        result = get(DATA, params)
        for symbol, values in result.get("bars", {}).items():
            found.setdefault(symbol, {}).update({b["t"]: b for b in values
                if session[0] <= dt(b["t"]) < session[1] and dt(b["t"]) + timedelta(minutes=2) <= now})
        token = result.get("next_page_token")
        if not token:
            break
        if token in tokens or len(tokens) >= 100:
            raise ValueError("Bar pagination incomplete")
        tokens.add(token)
    return {s: sorted(values.values(), key=lambda b: dt(b["t"])) for s, values in found.items()}


def spread_for(order, price, source_state):
    for row in source_state.get("trades", {}).values():
        if row.get("entry_cid") == order["client_order_id"] and "spread_at_entry" in row:
            spread = float(row.get("spread_at_entry", 0))
            if math.isfinite(spread) and 0 <= spread < price:
                return spread, "FAST observed entry spread"
    return price * FALLBACK_SPREAD, "assumed 0.10% spread (entry quote unavailable)"


def entry_price(mid, side, spread):
    return (mid + (spread / 2 if side == "buy" else -spread / 2)) * (1 + SLIP if side == "buy" else 1 - SLIP)


def exit_price(price, side, spread):
    # Original side buy means sell to exit; original side sell means buy to exit.
    return max(0, price - spread / 2) * (1 - SLIP) if side == "buy" else (price + spread / 2) * (1 + SLIP)


def ingest(state, fills, source_state):
    seen = set(state["seen"])
    closing = []
    for fill in fills:
        if fill["id"] in seen:
            continue
        t = dt(fill["transaction_time"])
        if t < dt(state["started_at"]):
            continue
        order_id = fill["order_id"]
        if order_id not in state["order_cache"]:
            order = get(API + "/orders/" + quote(order_id, safe=""))
            cid = order.get("client_order_id", "")
            # Retain no unrelated account/order details.
            state["order_cache"][order_id] = ({"client_order_id": cid, "side": order["side"],
                "symbol": order["symbol"]} if cid.startswith(("FAST31E_", "FAST31X_", "FAST31C_")) else None)
        order = state["order_cache"][order_id]
        if order:
            cid = order["client_order_id"]
            qty, price = float(fill["qty"]), float(fill["price"])
            if not all(math.isfinite(x) and x > 0 for x in (qty, price)):
                raise ValueError("Invalid FAST fill")
            if cid.startswith("FAST31E_"):
                side = normalized_side(order["side"])
                if normalized_side(fill["side"]) != side:
                    raise ValueError("Inconsistent entry side")
                spread, source = spread_for(order, price, source_state)
                mid = price - spread / 2 if side == "buy" else price + spread / 2
                opposite = "sell" if side == "buy" else "buy"
                entry_mode = "inverse" if cid.endswith("_INV") else "original"
                directions = {entry_mode: side,
                              ("original" if entry_mode == "inverse" else "inverse"): opposite}
                source_order = state["sources"].setdefault(cid, {"symbol": order["symbol"], "side": side,
                    "day": t.astimezone(NY).date().isoformat(), "entries": [], "exits": []})
                source_order["entries"].append({"id": fill["id"], "qty": qty, "price": price, "time": t.isoformat()})
                # Each actual partial fill has its own exact time/qty and independent simulated trail.
                # This also handles a late source fill after an earlier virtual lot has stopped.
                eligible = t.replace(second=0, microsecond=0)
                if eligible < t:
                    eligible += timedelta(minutes=1)
                for name, book in state["books"].items():
                    direction = directions[name]
                    book["positions"][fill["id"]] = {
                        "key": fill["id"], "source_cid": cid, "symbol": order["symbol"],
                        "day": source_order["day"], "side": direction, "qty": qty,
                        "source_entry": price, "entry_time": t.isoformat(), "reference": mid,
                        "entry": entry_price(mid, direction, spread), "spread": spread,
                        "spread_source": source, "extreme": mid, "eligible": eligible.isoformat(),
                        "partial_entry_minute_excluded": eligible > t, "missing_minutes": 0}
            else:
                parent = "FAST31E_" + cid.split("_", 1)[1]
                closing.append((parent, fill, qty, price, t))
        seen.add(fill["id"])
    # Activity timestamps can tie at microsecond precision; entries must be registered first.
    for parent, fill, qty, price, t in closing:
        if parent in state["sources"]:
            source_order = state["sources"][parent]
            if normalized_side(fill["side"]) == source_order["side"]:
                raise ValueError("Inconsistent closing side")
            source_order["exits"].append({"id": fill["id"], "qty": qty, "price": price, "time": t.isoformat()})
    state["seen"] = sorted(seen)


def stop_level(extreme, side):
    return extreme * (1 - TRAIL if side == "buy" else 1 + TRAIL)


def path_exit(pos, path):
    extreme, side = pos["extreme"], pos["side"]
    for i, price in enumerate(path):
        stop = stop_level(extreme, side)
        hit = price <= stop if side == "buy" else price >= stop
        if hit:
            return (price if i == 0 else stop), extreme
        extreme = max(extreme, price) if side == "buy" else min(extreme, price)
    return None, extreme


def finish(book, key, reference, timestamp, reason):
    pos = book["positions"].pop(key)
    price = exit_price(reference, pos["side"], pos["spread"])
    gross = (price - pos["entry"]) * pos["qty"] * (1 if pos["side"] == "buy" else -1)
    fees = 2 * FEE * pos["qty"]
    book["results"].append({**pos, "exit": price, "exit_time": timestamp, "reason": reason,
                            "gross_pnl": gross, "cost_fees": fees, "net_pnl": gross - fees})


def advance(book, key, values, cutoff):
    pos = book["positions"][key]
    for b in values:
        t = dt(b["t"])
        if t < dt(pos["eligible"]) or (pos.get("last") and t <= dt(pos["last"])):
            continue
        o, h, l, c = (float(b[field]) for field in ("o", "h", "l", "c"))
        if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c)) or not l <= min(o, c) <= max(o, c) <= h:
            raise ValueError("Invalid OHLC bar")
        expected = dt(pos["last"]) + timedelta(minutes=1) if pos.get("last") else dt(pos["eligible"])
        pos["missing_minutes"] += max(0, int((t - expected).total_seconds() // 60))
        if t >= cutoff:
            finish(book, key, o, b["t"], "session_exit" if t == cutoff else "late_session_exit_data_gap")
            return
        # Both possible OHLC extreme orders: choose the adverse stop result.
        # If only one path stops, use it; never assume that the favorable path occurred.
        options = [path_exit(pos, (o, h, l, c)), path_exit(pos, (o, l, h, c))]
        hits = [price for price, _ in options if price is not None]
        if hits:
            price = min(hits) if pos["side"] == "buy" else max(hits)
            finish(book, key, price, b["t"], "trailing_stop_1.2pct")
            return
        pos["extreme"] = options[0][1]
        pos["last"] = b["t"]


def virtual_summary(state, day, book):
    sources = {cid for cid, source in state["sources"].items() if source["day"] == day}
    results = [r for r in book["results"] if r["source_cid"] in sources]
    positions = [p for p in book["positions"].values() if p["source_cid"] in sources]
    open_cids = {p["source_cid"] for p in positions}
    closed = {r["source_cid"] for r in results} - open_cids
    totals = [sum(r["net_pnl"] for r in results if r["source_cid"] == cid) for cid in closed]
    return {"source_orders": len(sources), "closed_orders": len(closed), "open_orders": len(open_cids),
            "closed_fill_lots": len(results), "open_fill_lots": len(positions),
            "wins": sum(x > 1e-6 for x in totals), "losses": sum(x < -1e-6 for x in totals),
            "flat": sum(abs(x) <= 1e-6 for x in totals), "realized_net_pnl": sum(r["net_pnl"] for r in results),
            "results_with_data_gaps": sum(r["missing_minutes"] > 0 for r in results),
            "results_with_assumed_spread": sum(r["spread_source"].startswith("assumed") for r in results)}


def summaries(state):
    out = {"started_at": state["started_at"], "updated_at": state.get("updated_at"), "days": {}}
    if state.get("recovery_events"):
        out["recovery_events"] = state["recovery_events"]
    for day in sorted({s["day"] for s in state["sources"].values()}):
        actual = {"original": [], "inverse": []}
        source_qty = 0
        for cid, source in state["sources"].items():
            if source["day"] != day:
                continue
            entries, exits = source["entries"], source["exits"]
            qty = sum(e["qty"] for e in entries)
            source_qty += qty
            xqty = sum(e["qty"] for e in exits)
            if abs(qty - xqty) < 1e-7:
                cash = sum(e["qty"] * e["price"] for e in exits) - sum(e["qty"] * e["price"] for e in entries)
                mode = "inverse" if cid.endswith("_INV") else "original"
                actual[mode].append(cash * (1 if source["side"] == "buy" else -1))
        out["days"][day] = {"actual_fast": {"closed_orders": sum(len(pnls) for pnls in actual.values()),
            "realized_gross_pnl_closed_orders": sum(sum(pnls) for pnls in actual.values()),
            "fees": "not allocated; gross only", "entry_qty": source_qty,
            "by_entry_mode": {mode: {"closed_orders": len(pnls), "realized_gross_pnl": sum(pnls)}
                              for mode, pnls in actual.items()}},
            **{name: virtual_summary(state, day, b) for name, b in state["books"].items()}}
        completed = []
        for cid, source in state["sources"].items():
            if source["day"] != day:
                continue
            if any(p["source_cid"] == cid for b in state["books"].values() for p in b["positions"].values()):
                continue
            values = {name: sum(r["net_pnl"] for r in b["results"] if r["source_cid"] == cid)
                      for name, b in state["books"].items()}
            completed.append(values)
        out["days"][day]["matched_closed_comparison"] = {"orders": len(completed),
            **{name + "_net_pnl": sum(v[name] for v in completed) for name in state["books"]}}
    return out


def atomic_json(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def save(state):
    # JSON is authoritative; derived exports can be rebuilt after a restart.
    atomic_json(STATE, state)
    fields = ["book", "source_cid", "key", "symbol", "side", "qty", "entry_time", "entry", "source_entry",
              "exit_time", "exit", "reason", "gross_pnl", "cost_fees", "net_pnl", "spread",
              "spread_source", "missing_minutes", "partial_entry_minute_excluded"]
    tmp = RESULTS.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for name, book in state["books"].items():
            for result in book["results"]:
                writer.writerow({"book": name, **result})
    tmp.replace(RESULTS)
    atomic_json(SUMMARY, summaries(state))


def main(now=None):
    now = now or datetime.now(timezone.utc)
    state = json.loads(STATE.read_text()) if STATE.exists() else new_state(now)
    if state.get("version") != 1:
        raise ValueError("Unsupported inverse experiment state version")
    fills = activities(dt(state["started_at"]), now)
    local = json.loads(SOURCE_STATE.read_text()) if SOURCE_STATE.exists() else {}
    ingest(state, fills, local)
    days = {now.astimezone(NY).date().isoformat()} | {
        p["day"] for book in state["books"].values() for p in book["positions"].values()}
    for day in sorted(days):
        session = calendar(day)
        if not session or now < session[0]:
            continue
        symbols = {p["symbol"] for book in state["books"].values() for p in book["positions"].values() if p["day"] == day}
        data = bars(symbols, session, now) if symbols else {}
        cutoff = session[1] - timedelta(minutes=15)
        for book in state["books"].values():
            for key, pos in list(book["positions"].items()):
                if pos["day"] == day:
                    advance(book, key, data.get(pos["symbol"], []), cutoff)
        state["checks"][day] = {"at": now.isoformat(), "symbols_with_bars": len(data),
            "session_close": session[1].isoformat(), "cutoff": cutoff.isoformat(),
            "unresolved_at_close": sum(p["day"] == day for b in state["books"].values() for p in b["positions"].values())
                if now >= session[1] else None}
    state["updated_at"] = now.isoformat()
    save(state)
    print(json.dumps({"FAST_inverse_virtual": "OK", **summaries(state)}), flush=True)


if __name__ == "__main__":
    main()
