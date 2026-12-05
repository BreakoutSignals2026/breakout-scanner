"""Conservative weather feed: only explicitly configured, verified contracts."""
import json
import os
import time
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
METEO = "https://ensemble-api.open-meteo.com/v1/ensemble"

def fetch(url, params=None):
    if params:
        url += "?" + urlencode(params)
    with urlopen(Request(url, headers={"User-Agent":"PaperWeatherResearch/1.0"}), timeout=30) as response:
        return json.load(response)

def probability(daily, date, lower, upper):
    idx = daily["time"].index(date)
    values = [v[idx] for k,v in daily.items()
              if k.startswith("temperature_2m_max_member") and v[idx] is not None]
    if len(values) < 20:
        raise ValueError("Insufficient ensemble members")
    # Round Fahrenheit to whole degrees; bounds inclusive.
    hits = sum((lower is None or int(x+0.5)//1 >= lower) and
               (upper is None or int(x+0.5)//1 <= upper) for x in values)
    return (hits+1)/(len(values)+2)

def record(c):
    ticker=c["ticker"]
    market=fetch(KALSHI+"/markets/"+ticker)["market"]
    if market.get("result") in ("yes","no") and market.get("status") in ("finalized","settled"):
        return {"symbol":ticker,"settled":market["result"]}
    if market.get("status") != "active":
        return None
    if market.get("title") != c["verified_title"] or market.get("rules_primary") != c["verified_rules"]:
        raise ValueError("Contract terms changed or unverified")
    if not c.get("verified_secondary") or market.get("rules_secondary") != c["verified_secondary"]:
        raise ValueError("Secondary settlement rules changed or unverified")
    if not c.get("station_verified"):
        raise ValueError("Settlement station not verified")
    asks=[float(market[k]) for k in ("yes_ask_dollars","no_ask_dollars")]
    if not all(0 < x < 1 for x in asks):
        return None
    data=fetch(METEO,{"latitude":c["latitude"],"longitude":c["longitude"],
        "daily":"temperature_2m_max","temperature_unit":"fahrenheit",
        "timezone":c["timezone"],"models":"gfs_seamless",
        "start_date":c["date"],"end_date":c["date"]})
    p=probability(data["daily"],c["date"],c.get("lower"),c.get("upper"))
    return {"symbol":ticker,"probability":p,"yes_ask":asks[0],"no_ask":asks[1],
            "timestamp":datetime.now(timezone.utc).isoformat()}

def tick(config="experiments/weather_contracts.json", output="experiments/forecasts.json"):
    contracts=json.loads(Path(config).read_text())
    records=[]
    for c in contracts:
        try:
            r=record(c)
            if r: records.append(r)
        except Exception as exc:
            print("Skipped",c.get("ticker"),type(exc).__name__,flush=True)
    tmp=Path(output+".tmp")
    tmp.write_text(json.dumps(records))
    os.replace(tmp,output)
    print("Published",len(records),"records",flush=True)

if __name__=="__main__":
    while True:
        try:
            tick()
        except Exception as exc:
            print("Feed failed",type(exc).__name__,flush=True)
        time.sleep(900)
