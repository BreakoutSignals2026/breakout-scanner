# Local paper experiments
No broker orders are sent. Run from repository root on a persistent Python 3.11+ host.
 
    python -m unittest discover -s experiments -p 'test_*.py'
    python experiments/run_system.py --once
    python experiments/run_system.py

Set APCA_API_KEY_ID and APCA_API_SECRET_KEY in the host environment for overnight quotes. Never commit credentials or runtime databases. Keep only one scheduler process. SQLite must reside on persistent storage. Discovery runs every 15 minutes and writes weather_candidates.json. Approved templates in weather_templates.json must match actual settlement rules and verified station coordinates. Empty templates intentionally prevent new prediction entries. Review candidate primary and secondary rules and station details before approving templates. No live endpoint or deployment test has yet been performed. GitHub Actions ephemeral runners are not a persistent host.
