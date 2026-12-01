# Virtual VWAP pullback V1

Forward experiment only. No orders, account mutations, or Telegram messages. Uses Alpaca IEX bars and calendar via HTTP GET.

Universe: INTC AMD NVDA MRVL AAPL TSLA META AMZN MSFT GOOGL. Long-only. Independent baseline and QQQ-filter books, one open/pending entry per symbol/book. No portfolio capital constraint; books are comparisons, not deployable portfolio returns.

Signal: at least 15 contiguous completed 5-minute bars; trend above session IEX VWAP; previous candle touches VWAP within 0.1%; current bullish candle closes above prior high and VWAP, with at least mean prior-12 volume, 1500 shares and 15 prints. Stop 0.01 below pullback low, maximum initial distance 1%. QQQ filter: QQQ above session VWAP and above its close 15 minutes earlier. Completed bars require 60-second publication delay.

Orders are simulated at first subsequent 5-minute bar open AFTER signal observation (not retroactive); late entry gaps/missing bars cancel entry. Risk sizing $3 estimated, integer shares, notional ceiling $1000 per trade. Target 2 times price risk; stop checked first on ambiguous bars. Adverse 5 basis points each fill plus $0.005 per share per side. Stop gaps fill at worse open. New entries stop 30 minutes before actual market close; virtual exits start 15 minutes before actual close, including early-close days. Missing data can leave unresolved virtual positions explicitly in state; do not treat them as zero loss.

Runs from scripts/fast_micro_session.sh at the existing 5-minute cadence. A collector error is logged and must not interrupt existing PAPER reconciliation. JSON is authoritative; CSV is derived and rebuilt without duplicate results. State persists across job handover. Two books have identical cost model and independent positions.

Outputs: virtual_vwap_state_v1.json (checks, pending/open, results, cancellations), virtual_vwap_results_v1.csv (book, entries, exits, costs, P/L). Review after 20 trading sessions; report sample size, unresolved positions, cost sensitivity and baseline vs QQQ-filter. This rule was designed after examining November data, so forward results are the validation, not the prior retrospective comparison.

Validation: python -m unittest -v test_virtual_vwap.py. Tests cover future entry, early close, gaps, ambiguous candles, costs, signal confirmation, missing bars and GET-only network surface.

## Data quality correction — 2026-12-01

The initial freshness check compared candle START age against 8 minutes. At the normal 45-second scan slot, the 60-second publication delay means the latest eligible 5-minute candle starts 10m45s earlier; this prevented signal evaluation. The check now measures age from candle CLOSE with a six-minute ceiling. A regression test reproduces the normal slot. Exclude 2026-11-30 and the pre-fix part of 2026-12-01 from strategy evaluation; their empty journals are not evidence of no qualifying signals. Resume forward collection with the next job checkout; do not backfill historical entries into the forward experiment.
