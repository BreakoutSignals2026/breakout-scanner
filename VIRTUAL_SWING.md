# Virtual swing V1 — fixed forward experiment

GET-only data collection, no Alpaca orders, account changes, or messages. Runs with the existing MICRO session loop; previous PAPER and VWAP strategies retain their rules.

Universe: INTC AMD NVDA MRVL AAPL TSLA META AMZN MSFT GOOGL. Long only. Yesterday's finished daily close must exceed the prior 20 daily highs, and close > SMA20 > SMA50. QQQ must satisfy close > SMA20 > SMA50 on the same completed session. Fixed candidate order as listed; no retroactive performance ranking. Missing latest daily data prevents the signal.

New signals are observed during the next active market session. Virtual entry is the first 5-minute candle open strictly AFTER observation, processed only after it has fully closed plus a 60-second data delay. No historical opening price is used for a newly observed signal. No new candidates within 30 minutes of market close. Pending entry cancels if its bar is missing by more than one 5-minute slot. One pending/open position per symbol, maximum five positions.

Independent virtual cash $5000, maximum $1000 notional per position, planned risk estimate $10 per position including assumed stop slippage and fees, whole shares only. Stop 1.5 x ATR14 below entry; target two times the initial price risk. ATR14 is a simple mean of true ranges on daily IEX bars. These are experiment parameters, not a capital recommendation or guarantee of maximum loss.

Positions persist overnight. Check all completed regular-session 5-minute candles since entry/last check. Stop gaps exit at the worse open; if stop and target both occur within the same bar, stop first. Time exit at the first candle open at/after 15 minutes before actual close on the tenth holding session, including early-close dates. No forced end-of-day liquidation before the tenth holding session.

Assumed adverse fill slippage 5 basis points per side and fees $0.005/share per side. State JSON is authoritative; CSV is rebuilt without duplicate appends. Separate cash, unrealized price equity estimate and realized net results. Raw IEX prices only; dividends, financing, taxes and corporate-action adjustments (including splits) are NOT modeled. Missing intraday data and corporate actions require review before interpreting performance. Overnight loss can exceed the $10 sizing estimate. Pending/open positions and stale marks must be included in assessment, not counted as zero profit/loss.

Outputs: virtual_swing_state_v1.json and virtual_swing_results_v1.csv. Logs contain SWING VIRTUAL ONLY. First record requires the next MICRO run that checks out these files; installation alone is not evidence of a successful data cycle. No historical trades are seeded.

Review after at least 30 trading sessions; extend if too few completed trades. Compare against the concurrent VWAP experiment and report costs, drawdown, holding duration, signal count, canceled entries and unresolved positions. Do not infer profitability from test correctness.

Validation: python -m unittest -v test_virtual_swing.py (12 tests: overnight persistence, gap losses, first future bar, replay dedupe, daily breakout/warmup, cost/cash sizing, CSV persistence, early-close time exit, ambiguity, GET-only boundary and integrated resume).
