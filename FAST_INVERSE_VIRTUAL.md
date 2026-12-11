# FAST original vs inverse — forward-only virtual comparison

Original FAST still submits exactly its existing Alpaca PAPER orders. The new
collector only makes HTTP GET requests; it never creates, cancels or changes an
Alpaca order and sends no notifications. It runs after every FAST scanner cycle
in both existing workflow sessions (about 270 seconds apart), with isolated
errors. Its authoritative JSON and derived CSV/summary are saved every cycle.

## What is compared

Only **actual execution activities** belonging to `FAST31E_` entries after the
stored `started_at` timestamp enter the experiment. No rejected/unfilled signal,
MICRO, BREAKOUT, manual order or earlier historical trade is adopted.
The fill's exact time and filled quantity are used. Each partial execution is
its own lot, identified by the immutable activity ID: no duplicate after restart,
and a late additional fill is modeled even if an earlier virtual lot stopped.
Daily trade counts aggregate lots by original entry client ID.

Two simulated books receive each lot:

* `original`: same direction as the source FAST fill.
* `inverse`: LONG becomes SHORT and SHORT becomes LONG.

Each book independently trails by **1.2%**, from the underlying reference price.
No profit target is introduced. Positions close using the first available bar
open at actual exchange close minus 15 minutes (including early closes). An
inverse position can stop at a different time from the original; P/L is never
obtained by negating the broker result. Later entries still depend on original
FAST behavior, not on virtual stops. No extra virtual leverage/position cap or
new signal filter changes which source fills are mirrored.

## Prices, costs and data limitations

The real source execution is calibrated to an assumed midpoint using FAST's
saved entry spread. Both directions then pay/receive their corresponding
ask/bid. If that entry quote is unavailable, use a clearly flagged **0.10% full
spread**. The spread estimate remains constant during that lot's virtual life.
Each virtual entry and exit additionally pays **5 basis points adverse slippage**
and **$0.005/share/side**. Entry price differences between original and inverse
are intentional: the opposite side crosses the spread. These are modeled costs,
not an assertion about exact broker/exchange fees or borrow availability/costs.

Trailing exits use completed **IEX one-minute OHLC bars**, delayed at least
60 seconds after their close. The partial entry minute is excluded because its
high/low may precede the actual fill. Entry time/quantity are exact, but the
remaining seconds of that minute cannot be reconstructed from OHLC data.
For subsequent minutes evaluate both O-H-L-C and O-L-H-C paths and use the
adverse stop outcome. A gap through an existing stop executes at the worse bar
open before costs. Missing minutes are counted and flagged. An absent EOD bar
leaves the position unresolved for later recovery; no invented exit or zero P/L.
IEX is a subset of market data; these results are estimates, not a reconstruction
of tick-by-tick consolidated execution. Actual original partial fills may share
one broker stop, whereas virtual partial lots have independent trails.

## Reports

* `virtual_fast_inverse_state_v1.json`: fill IDs, source executions, positions,
  results, per-day data checks, experiment start and last update.
* `virtual_fast_inverse_results_v1.csv`: every closed virtual lot, book, direction,
  exact source fill, modeled prices/costs and coverage flags.
* `virtual_fast_inverse_summary_v1.json`: per-day actual FAST **gross** P/L for
  fully closed source orders, both virtual books' realized **net modeled** P/L,
  open positions and wins/losses. `matched_closed_comparison` compares only
  source orders whose virtual lots have all closed in both books. Do not compare
  realized totals as a complete paired test while either book still has positions.

Actual broker fees are not allocated to individual FAST orders here. The virtual
original book gives a consistent modeled-cost control for comparison with the
inverse book. An open virtual position is not counted as a zero-result trade.

No retrospective tuning/backtest is added. Evaluate future samples with the same
settings; report missing data and partial-minute limitations alongside P/L.

Verification: `python -m unittest discover -s tests -p test_fast_inverse.py`.
The **FAST inverse virtual checks (NO ORDERS)** workflow runs tests and a GET-only
smoke collection; smoke results are temporary. Authoritative ongoing state is
written exclusively by the original FAST workflow, preventing competing writers.
