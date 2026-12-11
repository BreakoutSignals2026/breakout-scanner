"""Read-only financial report for the encrypted local paper ledger. No orders."""
import argparse
import csv
import json
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from state_store import restore

LOCAL = ZoneInfo("Europe/Bratislava")
STRATEGIES = ("overnight", "prediction")


def instant(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Ledger timestamps must include a timezone")
    return result.astimezone(timezone.utc)


def session_window(day=None, now=None):
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(LOCAL)
    if day is None:
        # Latest completed evening/night, including both sides of midnight.
        day = local.date() - timedelta(days=1 if local.hour >= 10 else 2)
    elif isinstance(day, str):
        day = date.fromisoformat(day)
    start = datetime.combine(day, time(18), LOCAL)
    end = datetime.combine(day + timedelta(days=1), time(10), LOCAL)
    if start > now:
        raise ValueError("The requested session has not started")
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def number(value, lower=0, upper=None):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(value) or value < lower or (upper is not None and value > upper):
        return None
    return value


def live_mark(trade, now):
    """GET-only valuation: bid for a long/owned contract, settlement when final."""
    if trade["strategy"] == "overnight":
        from research import get, overnight_session
        feed = "overnight" if overnight_session(now) else "iex"
        data = get("https://data.alpaca.markets/v2/stocks/quotes/latest",
                   {"symbols": trade["symbol"], "feed": feed})
        q = data.get("quotes", {}).get(trade["symbol"], {})
        stamp = instant(q["t"])
        bid, ask = number(q.get("bp")), number(q.get("ap"))
        if not -5 <= (now - stamp).total_seconds() <= 60:
            return {"status": "stale_quote"}
        if bid is None or bid <= 0 or ask is None or ask < bid:
            return {"status": "unusable_quote"}
        return {"status": "priced", "price": bid, "source": "Alpaca " + feed + " bid",
                "quote_at": stamp.isoformat(), "observed_at": now.isoformat()}
    from weather_feed import fetch, KALSHI
    market = fetch(KALSHI + "/markets/" + quote(trade["symbol"], safe=""))["market"]
    if market.get("status") in ("finalized", "settled") and market.get("result") in ("yes", "no"):
        return {"status": "priced", "price": float(trade["side"] == market["result"]),
                "source": "Kalshi final settlement (valuation only)", "observed_at": now.isoformat()}
    if market.get("status") != "active":
        return {"status": "market_not_active"}
    field = trade["side"] + "_bid_dollars"
    bid = number(market.get(field), upper=1)
    # A missing/zero bid is not evidence that a position can be sold for zero.
    if bid is None or bid <= 0:
        return {"status": "no_usable_bid"}
    return {"status": "priced", "price": bid, "source": "Kalshi bid snapshot",
            "observed_at": now.isoformat(), "quote_at": None}


def read_trades(db):
    db.row_factory = sqlite3.Row
    return [dict(row) for row in db.execute("SELECT * FROM trades ORDER BY id")]


def build_report(db, start, end, now, marker=live_mark):
    rows = read_trades(db)
    if end <= start:
        raise ValueError("Invalid report window")
    cutoff = min(end, now)
    visible = [r for r in rows if instant(r["opened"]) <= now]
    summaries = []
    positions = []
    for strategy in STRATEGIES:
        trades = [r for r in visible if r["strategy"] == strategy]
        closed = [r for r in trades if r["closed"] and start <= instant(r["closed"]) < end
                  and instant(r["closed"]) <= now]
        # Do not silently turn an incomplete closed ledger row into zero P/L.
        if any(number(r["pnl"], lower=-float("inf")) is None for r in closed):
            raise ValueError("Closed trade is missing a finite realized P/L")
        current = [r for r in trades if not r["closed"] or instant(r["closed"]) > now]
        end_open = [r for r in trades if instant(r["opened"]) < cutoff
                    and (not r["closed"] or instant(r["closed"]) >= cutoff)]
        valued = []
        for trade in current:
            pos = dict(trade)
            try:
                mark = marker(trade, now)
            except Exception as exc:
                # Never print exception URLs: they may contain provider credentials.
                mark = {"status": "quote_unavailable", "error_type": type(exc).__name__}
            if mark.get("status") == "priced":
                price = number(mark.get("price"), upper=1 if strategy == "prediction" else None)
                if price is None:
                    mark = {"status": "invalid_mark"}
                else:
                    pos["unrealized_pnl"] = trade["qty"] * (price - trade["entry"] - trade["fee"])
                    valued.append(pos["unrealized_pnl"])
            pos.setdefault("unrealized_pnl", None)
            pos["mark"] = mark
            positions.append(pos)
        summaries.append({
            "strategy": strategy,
            "opened_in_window": sum(start <= instant(r["opened"]) < end for r in trades),
            "closed_in_window": len(closed),
            "wins": sum(r["pnl"] > 0.000001 for r in closed),
            "losses": sum(r["pnl"] < -0.000001 for r in closed),
            "flat": sum(abs(r["pnl"]) <= 0.000001 for r in closed),
            "realized_pnl": sum(r["pnl"] for r in closed),
            "open_at_window_end": len(end_open),
            "open_now": len(current), "valued_now": len(valued),
            "unpriced_now": len(current) - len(valued),
            "known_unrealized_pnl_now": sum(valued),
            "unrealized_pnl_now": sum(valued) if len(valued) == len(current) else None,
            "realized_lifetime": sum(r["pnl"] for r in trades
                                     if r["closed"] and instant(r["closed"]) <= now and r["pnl"] is not None),
        })
    return {"session_date": start.astimezone(LOCAL).date().isoformat(),
            "window_start": start.isoformat(), "window_end": end.isoformat(),
            "timezone": "Europe/Bratislava", "generated_at": now.isoformat(),
            "window_complete": now >= end, "position_snapshot_at": cutoff.isoformat(),
            "strategies": summaries, "current_positions": positions, "trades": visible}


def money(value):
    return "nedostupné" if value is None else f"{value:+.2f} USD"


def markdown(report):
    start = instant(report["window_start"]).astimezone(LOCAL)
    end = instant(report["window_end"]).astimezone(LOCAL)
    lines = ["# Virtuálne nočné obchodovanie", "",
             f"Seansa: {start:%d.%m.%Y %H:%M} – {end:%d.%m.%Y %H:%M} (Europe/Bratislava).",
             f"Report vytvorený: {report['generated_at']}.", "",
             "| Stratégia | Otvorené v seanse | Uzavreté | Ziskové / stratové / nulové | Realizované P/L | Otvorené na konci seansy |",
             "|---|---:|---:|---:|---:|---:|"]
    for s in report["strategies"]:
        lines.append(f"| {s['strategy'].upper()} | {s['opened_in_window']} | {s['closed_in_window']} | "
                     f"{s['wins']} / {s['losses']} / {s['flat']} | {money(s['realized_pnl'])} | {s['open_at_window_end']} |")
    if not report["window_complete"]:
        lines += ["", "**Seansa ešte nie je ukončená; výsledky sú priebežné.**"]
    lines += ["", "## Aktuálne otvorené pozície", "",
              "Ocenenie patrí k času vytvorenia reportu, nie k historickému koncu seansy.", "",
              "| Stratégia | Symbol | Strana | Kusy | Vstup | Aktuálna cena | Nerealizované P/L | Zdroj / stav |",
              "|---|---|---|---:|---:|---:|---:|---|"]
    for p in report["current_positions"]:
        m = p["mark"]
        price = f"{m['price']:.4f}" if m.get("status") == "priced" else "nedostupná"
        lines.append(f"| {p['strategy'].upper()} | {p['symbol']} | {p['side']} | {p['qty']} | {p['entry']:.4f} | "
                     f"{price} | {money(p['unrealized_pnl'])} | {m.get('source', m['status'])} |")
    if not report["current_positions"]:
        lines += ["", "Žiadne aktuálne otvorené pozície."]
    for s in report["strategies"]:
        lines += ["", f"{s['strategy'].upper()}: aktuálne {s['open_now']} otvorených, {s['unpriced_now']} neocenených; "
                  f"celkové nerealizované P/L {money(s['unrealized_pnl_now'])}; "
                  f"realizované P/L od začiatku {money(s['realized_lifetime'])}."]
    lines += ["", "Realizované P/L preberá modelované náklady uložené v účtovnej knihe. "
              "Nerealizované P/L zahŕňa uložený vstupný poplatok; prípadný budúci výstupný poplatok nie je odhadovaný.",
              "Chýbajúca alebo zastaraná cena sa nikdy nepočíta ako nulový výsledok. "
              "Kalshi snapshot uvádza čas načítania, nie garantovaný čas poslednej zmeny kotácie.",
              "Ide o lokálnu simuláciu, nie o objednávky na účte Alpaca. "
              "Report nemení obchodnú databázu ani pozície.", ""]
    return "\n".join(lines)


def write_outputs(report, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.md").write_text(markdown(report), encoding="utf-8")
    compact = {k: v for k, v in report.items() if k != "trades"}
    (output / "summary.json").write_text(json.dumps(compact, indent=2, allow_nan=False), encoding="utf-8")
    fields = ["id", "strategy", "symbol", "side", "qty", "entry", "fee", "stop", "target",
              "opened", "closed", "exit", "pnl", "opened_in_window", "closed_in_window"]
    start, end = instant(report["window_start"]), instant(report["window_end"])
    with (output / "trades.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for t in report["trades"]:
            writer.writerow({**t, "opened_in_window": start <= instant(t["opened"]) < end,
                             "closed_in_window": bool(t["closed"] and start <= instant(t["closed"]) < end)})
    with (output / "positions.csv").open("w", newline="", encoding="utf-8-sig") as f:
        fields = ["id", "strategy", "symbol", "side", "qty", "entry", "opened", "mark_price",
                  "unrealized_pnl", "mark_status", "mark_source", "quote_at", "observed_at"]
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for p in report["current_positions"]:
            m = p["mark"]
            writer.writerow({**p, "mark_price": m.get("price"), "mark_status": m["status"],
                             "mark_source": m.get("source"), "quote_at": m.get("quote_at"),
                             "observed_at": m.get("observed_at")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, help="Existing authenticated encrypted snapshot")
    parser.add_argument("--session-date", default=None, help="Evening date YYYY-MM-DD, Bratislava 18:00–next 10:00")
    parser.add_argument("--output", default="financial-report")
    parser.add_argument("--no-live-prices", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    start, end = session_window(args.session_date, now)
    marker = (lambda trade, now: {"status": "live_prices_disabled"}) if args.no_live_prices else live_mark
    # Existing snapshot only; no Paper constructor, schema creation, state save or notifications.
    with tempfile.TemporaryDirectory() as temp:
        local = Path(temp) / "ledger.sqlite"
        restore(args.state, local)
        with closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            report = build_report(db, start, end, now, marker)
    write_outputs(report, Path(args.output))
    content = markdown(report)
    print(content, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(content)


if __name__ == "__main__":
    main()
