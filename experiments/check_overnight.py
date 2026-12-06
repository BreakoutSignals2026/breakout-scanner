from research import get,SYMBOLS,overnight_session
from datetime import datetime,timezone
from urllib.error import HTTPError,URLError
import sys
try:
    data=get("https://data.alpaca.markets/v2/stocks/quotes/latest",{"symbols":SYMBOLS,"feed":"overnight"})
    now=datetime.now(timezone.utc)
    print("Alpaca overnight API: OK")
    print("Research window:",overnight_session(now))
    for symbol,q in data.get("quotes",{}).items():
        age=(now-datetime.fromisoformat(q["t"].replace("Z","+00:00"))).total_seconds()
        print(symbol,"quote age seconds:",round(age),"bid:",q["bp"],"ask:",q["ap"])
except KeyError:
    print("Missing Alpaca credentials or quote fields")
    sys.exit(1)
except (HTTPError,URLError) as exc:
    print("Alpaca API failed:",str(exc))
    sys.exit(1)
