from datetime import datetime, timezone, timedelta
from telegram_report import notify

def daily_report(paper):
    day=(datetime.now(timezone.utc)-timedelta(days=1)).date().isoformat()
    key="daily:"+day
    paper.db.execute("CREATE TABLE IF NOT EXISTS notification_log (event TEXT PRIMARY KEY)")
    paper.db.commit()
    if paper.db.execute("SELECT 1 FROM notification_log WHERE event=?",(key,)).fetchone():
        return
    lines=["PAPER daily report UTC "+day]
    for strategy in ("prediction","overnight"):
        n,w,pnl=paper.db.execute("SELECT COUNT(*),COALESCE(SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END),0),COALESCE(SUM(pnl),0) FROM trades WHERE strategy=? AND substr(closed,1,10)=?",(strategy,day)).fetchone()
        opened=paper.db.execute("SELECT COUNT(*) FROM trades WHERE strategy=? AND substr(opened,1,10)=?",(strategy,day)).fetchone()[0]
        lines.append(f"{strategy}: opened {opened}, closed {n}, wins {w}, P/L {pnl:.2f} USD")
    if notify("\n".join(lines)):
        with paper.db:
            paper.db.execute("INSERT OR IGNORE INTO notification_log VALUES (?)",(key,))
