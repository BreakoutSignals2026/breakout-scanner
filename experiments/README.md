# Local paper experiments
## Read-only financial reports

In GitHub Actions open **Virtual overnight financial report → Run workflow** on
`main`. Enter the evening date (YYYY-MM-DD), or leave blank for the latest
completed night. One report covers Bratislava 18:00 through the following 10:00,
including midnight and daylight-saving transitions. A requested unfinished night
is explicitly marked provisional. OVERNIGHT and PREDICTION are shown separately.

The Summary contains entries, closures, wins/losses/flat trades, realized P/L,
positions open at the window end, and **current** positions with current bid
valuations. Historical end-of-session positions are not valued using today's
prices. Missing/stale quotes are shown as unavailable, never as zero. For partly
priced portfolios, the overall unrealized total stays unavailable. Settlement
prices may value a prediction position but never close it in this report.

Download the run artifact for `summary.md`, `summary.json`, `trades.csv` (all
ledger trades, with window-membership columns), and `positions.csv` (current
positions, valuation status/source/times). CSVs use UTF-8 BOM for Excel.
Stored model fees are included in realized results; current unrealized values
include stored entry fees and do not estimate unknown future exit fees.

The workflow has contents-read permission only. It restores an existing
authenticated encrypted snapshot to a temporary directory, opens SQLite read-only,
and removes the temporary database. It cannot initialize state, submit orders,
alter positions, save encrypted state, or send Telegram messages. Only the four
report files are uploaded; no database or key is exported. Reports/artifacts have
the repository's existing visibility and artifacts expire after 30 days.

Local use:

    python3 experiments/financial_report.py --state paper-state.enc --session-date 2026-12-10
    PYTHONPATH=experiments python3 -m unittest discover -s experiments -p 'test_financial_report.py'

`STATE_KEY` is required for decryption. Optional existing Alpaca credentials are
used only for GET quote valuation; missing providers do not suppress realized
results. `--no-live-prices` exports results without making quote requests.

No broker orders are sent. Run from repository root on a persistent Python 3.11+ host.
 
    python -m unittest discover -s experiments -p 'test_*.py'
    python experiments/run_system.py --once
    python experiments/run_system.py

Set APCA_API_KEY_ID and APCA_API_SECRET_KEY in the host environment for overnight quotes. Never commit credentials or runtime databases. Keep only one scheduler process. SQLite must reside on persistent storage. Discovery runs every 15 minutes and writes weather_candidates.json. Approved templates in weather_templates.json must match actual settlement rules and verified station coordinates. Empty templates intentionally prevent new prediction entries. Review candidate primary and secondary rules and station details before approving templates. No live endpoint or deployment test has yet been performed. GitHub Actions ephemeral runners are not a persistent host.
