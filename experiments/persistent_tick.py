import argparse
from pathlib import Path
from paper_engine import Paper
from state_store import snapshot, restore
from overnight_runner import tick as overnight
from prediction_runner import tick as prediction
from weather_feed import tick as weather
from discover_weather import tick as discover
from telegram_report import report
from daily_report import daily_report

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("phase",choices=["init","trade","notify"])
    parser.add_argument("--mode",choices=["overnight","prediction","both"],default="both")
    parser.add_argument("--state",required=True)
    args=parser.parse_args()
    state=Path(args.state)
    local=Path("experiment-runtime.sqlite")
    if local.exists(): raise RuntimeError("Unexpected local database")
    if args.phase=="init":
        if state.exists(): raise RuntimeError("State already initialized")
    else:
        if not state.is_file(): raise RuntimeError("Missing state; refusing to trade")
        restore(state,local)
    p=Paper(str(local))
    try:
        if args.phase=="trade":
            if args.mode in ("prediction","both"):
                # Persist approved contract registry in SQLite for settlement tracking.
                p.db.execute("CREATE TABLE IF NOT EXISTS registry (id INTEGER PRIMARY KEY, payload TEXT)")
                row=p.db.execute("SELECT payload FROM registry WHERE id=1").fetchone()
                if row: Path("experiments/weather_contracts.json").write_text(row[0])
                discover()
                payload=Path("experiments/weather_contracts.json").read_text()
                with p.db:
                    p.db.execute("INSERT OR REPLACE INTO registry VALUES (1,?)",(payload,))
                weather()
                prediction(p)
            if args.mode in ("overnight","both"): overnight(p)
        elif args.phase=="notify":
            report(p)
            daily_report(p)
        snapshot(p.db,state)
    finally:
        p.db.close()
        for suffix in ("","-wal","-shm"):
            Path(str(local)+suffix).unlink(missing_ok=True)

if __name__=="__main__": main()
