import os
import json
from urllib.request import Request, urlopen

def notify(message):
    token=os.getenv("TELEGRAM_BOT_TOKEN")
    chat=os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    payload=json.dumps({"chat_id":chat,"text":message}).encode()
    req=Request("https://api.telegram.org/bot"+token+"/sendMessage",data=payload,headers={"Content-Type":"application/json"})
    with urlopen(req,timeout=15) as response:
        return bool(json.load(response).get("ok"))

def report(paper):
    paper.db.execute("CREATE TABLE IF NOT EXISTS notification_log (event TEXT PRIMARY KEY)")
    paper.db.commit()
    for row in paper.db.execute("SELECT id,strategy,symbol,side,qty,entry,closed,pnl FROM trades ORDER BY id").fetchall():
        ident,strategy,symbol,side,qty,entry,closed,pnl=row
        events=[(str(ident)+":open",f"PAPER {strategy} OPEN {symbol} {side} {qty} @ {entry}")]
        if closed:
            events.append((str(ident)+":close",f"PAPER {strategy} CLOSE {symbol} P/L {pnl:.2f} USD"))
        for key,message in events:
            if paper.db.execute("SELECT 1 FROM notification_log WHERE event=?",(key,)).fetchone():
                continue
            if notify(message):
                with paper.db:
                    paper.db.execute("INSERT OR IGNORE INTO notification_log VALUES (?)",(key,))
