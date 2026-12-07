import math
import time
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from research import collect, breakout
from paper_engine import Paper

def tick(paper):
    data = collect()
    quotes = data.get("quotes", {})
    now = datetime.now(timezone.utc)
    paper.db.execute("CREATE TABLE IF NOT EXISTS samples(symbol TEXT, stamp TEXT, bid REAL, PRIMARY KEY(symbol,stamp))")
    paper.db.commit()
    positions = paper.positions("overnight")
    local = now.astimezone(ZoneInfo("America/New_York"))
    closing = local.hour == 3 and local.minute >= 30
    missing_position_quote=any(p["symbol"] not in quotes for p in positions)
    if missing_position_quote:
        print("WARNING: open overnight position lacks fresh quote; no new entries",flush=True)
    session_date = local.date() + timedelta(days=1 if local.hour >= 21 else 0)
    exited=set()
    for pos in positions:
        q = quotes.get(pos["symbol"])
        opened = datetime.fromisoformat(pos["opened"]).astimezone(ZoneInfo("America/New_York"))
        opened_session = opened.date() + timedelta(days=1 if opened.hour >= 21 else 0)
        overdue = opened_session < session_date
        if q and (overdue or closing or q["bid"] <= pos["stop"] or q["bid"] >= pos["target"]):
            paper.close(pos["id"], q["bid"])
            exited.add(pos["symbol"])
    for symbol,q in quotes.items():
        bid,ask = q["bid"],q["ask"]
        rows = paper.db.execute("SELECT bid,stamp FROM samples WHERE symbol=? AND stamp<? ORDER BY stamp DESC LIMIT 12",(symbol,q["timestamp"])).fetchall()
        history = [r[0] for r in reversed(rows)]
        fresh = len(rows)==12 and (now-datetime.fromisoformat(rows[-1][1].replace("Z","+00:00"))).total_seconds() <= 4200
        last=paper.db.execute("SELECT MAX(closed) FROM trades WHERE strategy=? AND symbol=?",("overnight",symbol)).fetchone()[0]
        cooldown=not last or (now-datetime.fromisoformat(last)).total_seconds()>=1800
        seen=paper.db.execute("SELECT 1 FROM samples WHERE symbol=? AND stamp=?",(symbol,q["timestamp"])).fetchone()
        if not closing and not missing_position_quote and symbol not in exited and cooldown and not seen and fresh and breakout(history,bid,ask):
            stop = ask*0.99
            qty = min(math.floor(10/(ask-stop)),math.floor(1000/ask))
            if qty > 0:
                paper.enter("overnight",symbol,"long",qty,ask,0,stop,ask*1.02)
        with paper.db:
            paper.db.execute("INSERT OR IGNORE INTO samples VALUES(?,?,?)",(symbol,q["timestamp"],bid))
            paper.db.execute("DELETE FROM samples WHERE symbol=? AND stamp NOT IN (SELECT stamp FROM samples WHERE symbol=? ORDER BY stamp DESC LIMIT 24)",(symbol,symbol))
    print(json.dumps({"time":now.isoformat(),"status":data.get("status"),"quotes":len(quotes)}),flush=True)

if __name__ == "__main__":
    paper = Paper()
    while True:
        try:
            tick(paper)
        except Exception as exc:
            print("Scan failed:",type(exc).__name__,flush=True)
        time.sleep(300)
