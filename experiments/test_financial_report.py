import csv
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from paper_engine import Paper
from state_store import snapshot
from financial_report import build_report, instant, live_mark, markdown, session_window, write_outputs


NOW = instant("2026-12-11T12:00:00Z")


class FinancialReportTests(unittest.TestCase):
    def setUp(self):
        self.paper = Paper(":memory:")
        self.db = self.paper.db
        self.start, self.end = session_window("2026-12-10", NOW)

    def tearDown(self):
        self.db.close()

    def trade(self, opened, closed=None, pnl=None, strategy="overnight", side="long", fee=0):
        with self.db:
            self.db.execute("INSERT INTO trades(strategy,symbol,side,qty,entry,fee,stop,target,opened,closed,exit,pnl) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (strategy, "SYM" + str(self.db.execute("SELECT COUNT(*) FROM trades").fetchone()[0]),
                             side, 2, 100 if strategy == "overnight" else .4, fee, 99, 102,
                             opened, closed, 101 if closed else None, pnl))

    def report(self, marker=lambda t, n: {"status": "unavailable"}):
        return build_report(self.db, self.start, self.end, NOW, marker)

    def test_midnight_and_boundaries_and_prior_entry(self):
        self.trade("2026-12-10T16:00:00Z", "2026-12-10T17:00:00Z", 3)
        self.trade("2026-12-10T22:00:00Z", "2026-12-11T02:00:00Z", -1)
        self.trade("2026-12-11T03:00:00Z", "2026-12-11T09:00:00Z", 9)
        s = self.report()["strategies"][0]
        self.assertEqual((s["opened_in_window"], s["closed_in_window"], s["wins"], s["losses"]), (2, 2, 1, 1))
        self.assertEqual(s["realized_pnl"], 2)
        self.assertEqual(s["open_at_window_end"], 1)
        self.assertEqual(s["open_now"], 0)

    def test_strategy_separation_and_missing_marks(self):
        self.trade("2026-12-10T20:00:00Z")
        self.trade("2026-12-10T21:00:00Z", strategy="prediction", side="no", fee=.02)
        report = self.report()
        for s in report["strategies"]:
            self.assertEqual(s["open_now"], 1)
            self.assertIsNone(s["unrealized_pnl_now"])
            self.assertEqual(s["unpriced_now"], 1)
        self.assertIn("nedostupné", markdown(report))

    def test_mark_to_bid_includes_entry_fee(self):
        self.trade("2026-12-10T20:00:00Z", fee=.2)
        r = self.report(lambda t, n: {"status": "priced", "price": 101, "source": "test"})
        self.assertAlmostEqual(r["strategies"][0]["unrealized_pnl_now"], 1.6)
        self.assertEqual(r["strategies"][1]["unrealized_pnl_now"], 0)

    def test_quote_failure_does_not_hide_realized_pnl_or_leak_error(self):
        self.trade("2026-12-10T20:00:00Z")
        def fail(t, n):
            raise RuntimeError("https://secret-token.example")
        r = self.report(fail)
        self.assertIsNone(r["current_positions"][0]["unrealized_pnl"])
        self.assertNotIn("secret-token", json.dumps(r))

    def test_default_latest_completed_and_dst(self):
        self.assertEqual(session_window(now=instant("2026-12-11T08:30:00Z"))[0], self.start - timedelta(days=1))
        spring = session_window("2026-03-28", NOW)
        autumn = session_window("2026-10-24", NOW)
        self.assertEqual((spring[1] - spring[0]).total_seconds(), 15 * 3600)
        self.assertEqual((autumn[1] - autumn[0]).total_seconds(), 17 * 3600)

    def test_historical_end_and_current_positions_are_distinct(self):
        self.trade("2026-12-10T20:00:00Z", "2026-12-11T10:00:00Z", 1)
        s = self.report()["strategies"][0]
        self.assertEqual(s["open_at_window_end"], 1)
        self.assertEqual(s["open_now"], 0)
        self.assertEqual(s["realized_pnl"], 0)

    def test_missing_realized_is_an_error(self):
        self.trade("2026-12-10T20:00:00Z", "2026-12-11T02:00:00Z")
        with self.assertRaises(ValueError):
            self.report()

    def test_exports_include_empty_headers_and_flags(self):
        self.trade("2026-12-10T20:00:00Z", "2026-12-11T02:00:00Z", 1.23)
        with tempfile.TemporaryDirectory() as d:
            write_outputs(self.report(), Path(d))
            with (Path(d) / "trades.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["closed_in_window"], "True")
            self.assertEqual(rows[0]["pnl"], "1.23")
            self.assertIn("mark_status", (Path(d) / "positions.csv").read_text())
            self.assertIn("strategies", json.loads((Path(d) / "summary.json").read_text()))

    def test_live_stock_quote_rejects_stale_and_uses_bid(self):
        trade = {"strategy": "overnight", "symbol": "AAPL"}
        with patch("research.get", return_value={"quotes": {"AAPL": {"t": NOW.isoformat(), "bp": 100, "ap": 101}}}):
            self.assertEqual(live_mark(trade, NOW)["price"], 100)
        with patch("research.get", return_value={"quotes": {"AAPL": {"t": "2026-12-10T01:00:00Z", "bp": 100, "ap": 101}}}):
            self.assertEqual(live_mark(trade, NOW)["status"], "stale_quote")

    def test_prediction_bid_and_final_zero_valuation(self):
        trade = {"strategy": "prediction", "symbol": "TEST", "side": "no"}
        with patch("weather_feed.fetch", return_value={"market": {"status": "active", "no_bid_dollars": ".35", "no_ask_dollars": ".6"}}):
            self.assertEqual(live_mark(trade, NOW)["price"], .35)
        with patch("weather_feed.fetch", return_value={"market": {"status": "settled", "result": "yes"}}):
            self.assertEqual(live_mark(trade, NOW)["price"], 0)
        with patch("weather_feed.fetch", return_value={"market": {"status": "active", "no_bid_dollars": "0"}}):
            self.assertEqual(live_mark(trade, NOW)["status"], "no_usable_bid")

    def test_encrypted_cli_preserves_state_and_exports(self):
        self.trade("2026-12-10T20:00:00Z", "2026-12-11T02:00:00Z", 2.5)
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"STATE_KEY": "synthetic-test-key-" * 4}):
            state = Path(d) / "paper-state.enc"
            snapshot(self.db, state)
            before = hashlib.sha256(state.read_bytes()).digest()
            out = Path(d) / "report"
            summary = Path(d) / "step-summary"
            env = dict(os.environ, GITHUB_STEP_SUMMARY=str(summary))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("financial_report.py")),
                                     "--state", str(state), "--session-date", "2026-12-10",
                                     "--output", str(out), "--no-live-prices"], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(before, hashlib.sha256(state.read_bytes()).digest())
            self.assertIn("+2.50 USD", summary.read_text())
            self.assertEqual(len(list(out.iterdir())), 4)


if __name__ == "__main__":
    unittest.main()
