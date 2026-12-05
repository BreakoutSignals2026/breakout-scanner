"""Run from repository root on a persistent host: python experiments/run_system.py."""
import argparse
import time
import os
from pathlib import Path
from paper_engine import Paper
from telegram_report import report
from daily_report import daily_report
from overnight_runner import tick as overnight
from prediction_runner import tick as prediction
from weather_feed import tick as weather
from discover_weather import tick as discover

def cycle(paper, tasks):
    for name, task in tasks:
        try:
            task()
        except Exception as exc:
            print(name,"failed:",type(exc).__name__,flush=True)
            if name=="weather":
                Path("experiments/forecasts.json").unlink(missing_ok=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true")
    parser.add_argument("--mode",choices=("both","prediction","overnight"),default="both")
    args=parser.parse_args()
    paper=Paper(os.getenv("EXPERIMENT_DB","experiments/paper.sqlite"))
    next_weather=0
    while True:
        start=time.monotonic()
        if args.mode != 'overnight' and start>=next_weather:
            cycle(paper,[("discovery",discover),("weather",weather),("prediction",lambda:prediction(paper))])
            next_weather=start+900
        if args.mode != "prediction":
            cycle(paper,[("overnight",lambda:overnight(paper))])
        cycle(paper,[("telegram",lambda:report(paper)),("daily",lambda:daily_report(paper))])
        if args.once: return
        time.sleep(max(1,300-(time.monotonic()-start)))

if __name__=="__main__":
    main()
