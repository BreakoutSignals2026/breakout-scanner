"""Consumes independently generated forecasts; no exchange orders."""
import json
import time
from pathlib import Path
from datetime import datetime, timezone
from research import prediction, FEE
from paper_engine import Paper

def tick(paper, path="experiments/forecasts.json"):
    if not Path(path).exists():
        print("Waiting for independent forecast and market quote feed",flush=True)
        return
    records=json.loads(Path(path).read_text())
    now=datetime.now(timezone.utc)
    for r in records:
        symbol=r["symbol"]
        positions=[p for p in paper.positions("prediction") if p["symbol"]==symbol]
        if r.get("settled") in ("yes","no"):
            for p in positions:
                paper.close(p["id"],float(p["side"]==r["settled"]))
            continue
        age=(now-datetime.fromisoformat(r["timestamp"].replace("Z","+00:00"))).total_seconds()
        if not 0 <= age <= 900:
            continue
        if positions or paper.db.execute("SELECT 1 FROM trades WHERE strategy=? AND symbol=?",("prediction",symbol)).fetchone():
            continue
        signal=prediction(r["probability"],r["yes_ask"],r["no_ask"])
        if signal:
            side=signal["side"]
            paper.enter("prediction",symbol,side,signal["qty"],r[side+"_ask"],FEE,0,1)
    print(json.dumps({"forecast_records":len(records),"status":"prediction scan complete"}),flush=True)

if __name__=="__main__":
    paper=Paper()
    while True:
        try:
            tick(paper)
        except Exception as exc:
            print("Scan failed:",type(exc).__name__,flush=True)
        time.sleep(900)
