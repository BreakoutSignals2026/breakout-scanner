"""Read-only paper research. No broker orders are submitted."""
import argparse
import json
import os
import math
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.parse import urlencode

SYMBOLS = "AAPL,AMD,NVDA,MSFT,TSLA,QQQ"
FEE = 0.02

def overnight_session(now):
    t = now.astimezone(ZoneInfo("America/New_York"))
    return (t.weekday() in (6,0,1,2,3) and t.hour >= 21) or (t.weekday() in (0,1,2,3,4) and t.hour < 4)

def prediction(p, yes_ask, no_ask, budget=10):
    if not all(math.isfinite(x) and 0 <= x <= 1 for x in (p, yes_ask, no_ask)):
        raise ValueError("Invalid probabilities")
    if not (0 < yes_ask < 1 and 0 < no_ask < 1 and budget > 0):
        raise ValueError("Invalid quote or budget")
    candidates = [(p-yes_ask-FEE, "yes", yes_ask), (1-p-no_ask-FEE, "no", no_ask)]
    edge, side, ask = max(candidates)
    qty = int(budget/(ask+FEE))
    return dict(side=side, edge=round(edge,6), qty=qty, cost=round(qty*(ask+FEE),2)) if edge >= 0.05 and qty else None

def breakout(history, bid, ask):
    if len(history) < 12 or not (0 < bid <= ask) or not all(math.isfinite(x) and x > 0 for x in history):
        return False
    return (ask-bid)/((ask+bid)/2) <= 0.002 and bid >= max(history[-12:])*1.0015

def get(url, params):
    key = os.getenv("APCA_API_KEY_ID") or os.environ["ALPACA_API_KEY"]
    secret = os.getenv("APCA_API_SECRET_KEY") or os.environ["ALPACA_SECRET_KEY"]
    req = Request(url+"?"+urlencode(params), headers={"APCA-API-KEY-ID":key,"APCA-API-SECRET-KEY":secret})
    with urlopen(req, timeout=20) as response:
        return json.load(response)

def collect():
    now = datetime.now(timezone.utc)
    if not overnight_session(now):
        return {"status":"outside research window"}
    local = now.astimezone(ZoneInfo("America/New_York"))
    session_date = local.date() + timedelta(days=1 if local.hour >= 21 else 0)
    day = session_date.isoformat()
    calendar = get("https://paper-api.alpaca.markets/v2/calendar", {"start":day,"end":day})
    if not isinstance(calendar,list):
        raise RuntimeError("Unexpected calendar response")
    if not any(row.get("date")==day for row in calendar):
        return {"status":"exchange calendar closed"}
    data = get("https://data.alpaca.markets/v2/stocks/quotes/latest", {"symbols":SYMBOLS,"feed":"overnight"})
    quotes = {}
    for symbol,q in data.get("quotes",{}).items():
        age = (now-datetime.fromisoformat(q["t"].replace("Z","+00:00"))).total_seconds()
        if -5 <= age <= 60 and 0 < q["bp"] <= q["ap"]:
            quotes[symbol] = {"bid":q["bp"],"ask":q["ap"],"timestamp":q["t"]}
    return {"timestamp":now.isoformat(),"feed":"overnight","quotes":quotes,"status":"indicative quotes only"}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["overnight","prediction"])
    parser.add_argument("--probability",type=float)
    parser.add_argument("--yes-ask",type=float)
    parser.add_argument("--no-ask",type=float)
    args = parser.parse_args()
    if args.mode == "overnight":
        result = collect()
    else:
        if None in (args.probability,args.yes_ask,args.no_ask):
            parser.error("Independent probability and both asks required")
        result = prediction(args.probability,args.yes_ask,args.no_ask)
    print(json.dumps(result))

if __name__ == "__main__":
    main()
