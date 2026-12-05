"""Discover candidates automatically; trade only exact approved settlement templates."""
import json
import re
import os
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from weather_feed import fetch, KALSHI

def discover(series):
    cursor=None
    seen=set()
    for _ in range(20):
        params={"series_ticker":series,"status":"open","limit":100}
        if cursor: params["cursor"]=cursor
        data=fetch(KALSHI+"/markets",params)
        for market in data.get("markets",[]):
            ticker=market["ticker"]
            if ticker not in seen:
                seen.add(ticker)
                yield market
        cursor=data.get("cursor")
        if not cursor: return
    raise RuntimeError("Pagination limit exceeded")

def verify(m, template):
    if m.get("status") != "active": return None
    if not template.get("station_verified"): return None
    rules=m.get("rules_primary","")
    title=m.get("title","")
    match=re.fullmatch(template["title_pattern"],title)
    if not match: return None
    fields=match.groupdict()
    date=datetime.strptime(fields["date"],template["date_format"]).date()
    today=datetime.now(ZoneInfo(template["timezone"])).date()
    if not 0 <= (date-today).days <= 5: return None
    if rules != template["rules_template"].format(**fields): return None
    if not template.get("rules_secondary") or m.get("rules_secondary") != template["rules_secondary"]: return None
    lower=int(fields["lower"]) if fields.get("lower") else None
    upper=int(fields["upper"]) if fields.get("upper") else None
    if lower is not None: lower += template.get("bound_offset",0)
    if upper is not None: upper += template.get("bound_offset",0)
    if lower is None and upper is None: return None
    if lower is not None and upper is not None and lower>upper: return None
    return dict(ticker=m["ticker"],verified_title=title,verified_rules=rules,
        verified_secondary=m["rules_secondary"],station_verified=True,latitude=template["latitude"],longitude=template["longitude"],
        timezone=template["timezone"],date=date.isoformat(),lower=lower,upper=upper)

def atomic(path, data):
    tmp=Path(str(path)+".tmp")
    tmp.write_text(json.dumps(data,indent=2))
    os.replace(tmp,path)

def tick():
    templates=json.loads(Path("experiments/weather_templates.json").read_text())
    path=Path("experiments/weather_contracts.json")
    existing=json.loads(path.read_text())
    # Retain previously approved contracts for settlement tracking.
    approved={c["ticker"]:c for c in existing}
    candidates=[]
    for series in ("KXHIGHNY","KXHIGHCHI","KXHIGHMIA","KXHIGHLA"):
        for m in discover(series):
            candidates.append({k:m.get(k) for k in ("ticker","title","rules_primary","rules_secondary","status","close_time")})
            for t in templates:
                if t["series"]!=series: continue
                try:
                    c=verify(m,t)
                    if c: approved[c["ticker"]]=c
                except (ValueError,KeyError): continue
    atomic("experiments/weather_candidates.json",candidates)
    atomic(path,list(approved.values()))
    print("Discovered",len(candidates),"Approved",len(approved),flush=True)

if __name__=="__main__":
    tick()
