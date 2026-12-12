import inspect
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import virtual_fast_inverse as sim


START = sim.dt("2026-12-11T14:30:00Z")
NOW = sim.dt("2026-12-11T16:00:00Z")
CID = "FAST31E_TEST_12111500000000"


def activity(ident="fill1", order="entry1", side="buy", qty="3", price="100", at="2026-12-11T15:00:30Z"):
    return {"id": ident, "activity_type": "FILL", "order_id": order, "side": side,
            "qty": qty, "price": price, "transaction_time": at}


def candle(at="2026-12-11T15:01:00Z", o=100, h=100.1, l=99.9, c=100):
    return {"t": at, "o": o, "h": h, "l": l, "c": c}


class InverseTests(unittest.TestCase):
    def setUp(self):
        self.state = sim.new_state(START)
        self.order = {"client_order_id": CID, "side": "buy", "symbol": "TEST"}
        self.local = {"trades": {"TEST": {"entry_cid": CID, "spread_at_entry": .1}}}

    def ingest(self, fills=None):
        with patch.object(sim, "get", return_value=self.order):
            sim.ingest(self.state, fills or [activity()], self.local)

    def test_exact_time_qty_side_and_spread_costs(self):
        self.ingest()
        a = self.state["books"]["original"]["positions"]["fill1"]
        b = self.state["books"]["inverse"]["positions"]["fill1"]
        self.assertEqual((a["side"], b["side"]), ("buy", "sell"))
        self.assertEqual((a["qty"], b["qty"]), (3, 3))
        self.assertEqual(sim.dt(a["entry_time"]), sim.dt(activity()["transaction_time"]))
        self.assertAlmostEqual(a["entry"], 100 * 1.0005)
        self.assertAlmostEqual(b["entry"], 99.9 * .9995)
        self.assertEqual(sim.dt(b["eligible"]), sim.dt("2026-12-11T15:01:00Z"))

    def test_short_becomes_long_and_unrelated_orders_are_ignored(self):
        self.order["side"] = "sell"
        self.ingest([activity(side="sell")])
        self.assertEqual(self.state["books"]["inverse"]["positions"]["fill1"]["side"], "buy")
        self.order["client_order_id"] = "MICRO1_TEST"
        self.ingest([activity("unrelated", "micro")])
        self.assertNotIn("unrelated", self.state["books"]["inverse"]["positions"])

    def test_real_alpaca_sell_short_activity_and_buy_to_cover(self):
        self.order["side"] = "sell"
        self.ingest([activity(side="sell_short")])
        self.assertEqual(self.state["books"]["inverse"]["positions"]["fill1"]["side"], "buy")
        close_order = {"client_order_id": CID.replace("FAST31E_", "FAST31X_"), "side": "buy", "symbol": "TEST"}
        with patch.object(sim, "get", return_value=close_order):
            sim.ingest(self.state, [activity("cover", "exit", "buy_to_cover", "3", "99", "2026-12-11T15:10:00Z")], self.local)
        self.assertEqual(sim.summaries(self.state)["days"]["2026-12-11"]["actual_fast"]["realized_gross_pnl_closed_orders"], 3)

    def test_unknown_execution_side_is_not_silently_inverted(self):
        with self.assertRaises(ValueError):
            sim.normalized_side("unexpected")

    def test_reconstruction_audit_remains_visible_in_summary(self):
        event = {"day": "2026-12-11", "reason": "collector interruption"}
        self.state["recovery_events"] = [event]
        self.assertEqual(sim.summaries(self.state)["recovery_events"], [event])

    def test_restart_dedupe_and_partial_fill_lots(self):
        self.ingest()
        self.state = json.loads(json.dumps(self.state))
        self.ingest([activity(), activity("fill2", qty="2", at="2026-12-11T15:00:31Z")])
        self.ingest([activity(), activity("fill2", qty="2", at="2026-12-11T15:00:31Z")])
        positions = self.state["books"]["inverse"]["positions"]
        self.assertEqual(len(positions), 2)
        self.assertEqual(sum(p["qty"] for p in positions.values()), 5)
        self.assertEqual(len(self.state["sources"][CID]["entries"]), 2)

    def test_historical_fills_are_not_adopted(self):
        self.ingest([activity(at="2026-12-10T15:00:00Z")])
        self.assertFalse(self.state["sources"])

    def test_unrelated_fill_does_not_repeat_order_lookup(self):
        with patch.object(sim, "get", return_value={"client_order_id": "B252_TEST"}) as fetch:
            sim.ingest(self.state, [activity()], {})
            sim.ingest(self.state, [activity()], {})
            self.assertEqual(fetch.call_count, 1)

    def test_partial_minute_not_used_and_future_bar_not_used(self):
        self.ingest()
        b = self.state["books"]["inverse"]
        sim.advance(b, "fill1", [candle("2026-12-11T15:00:00Z", h=120)], sim.dt("2026-12-11T20:45:00Z"))
        self.assertIn("fill1", b["positions"])
        with patch.object(sim, "get", return_value={"bars": {"TEST": [candle()]}}):
            data = sim.bars({"TEST"}, (START, NOW), sim.dt("2026-12-11T15:02:59Z"))
            self.assertEqual(data["TEST"], [])

    def test_independent_trailing_results_not_negated(self):
        self.ingest()
        values = [candle(h=103, l=99, c=102)]
        for book in self.state["books"].values():
            sim.advance(book, "fill1", values, sim.dt("2026-12-11T20:45:00Z"))
        a = self.state["books"]["original"]["results"][0]
        b = self.state["books"]["inverse"]["results"][0]
        self.assertNotAlmostEqual(a["net_pnl"], -b["net_pnl"])
        self.assertAlmostEqual(a["cost_fees"], .03)
        self.assertEqual(b["reason"], "trailing_stop_1.2pct")

    def test_short_and_long_gap_execution_uses_worse_open(self):
        self.ingest()
        cutoff = sim.dt("2026-12-11T20:45:00Z")
        original = self.state["books"]["original"]
        inverse = self.state["books"]["inverse"]
        sim.advance(original, "fill1", [candle(o=95, h=96, l=94, c=95)], cutoff)
        sim.advance(inverse, "fill1", [candle(o=105, h=106, l=104, c=105)], cutoff)
        self.assertAlmostEqual(original["results"][0]["exit"], (95 - .05) * .9995)
        self.assertAlmostEqual(inverse["results"][0]["exit"], (105 + .05) * 1.0005)

    def test_trailing_extreme_survives_restart(self):
        self.ingest()
        b = self.state["books"]["original"]
        cutoff = sim.dt("2026-12-11T20:45:00Z")
        sim.advance(b, "fill1", [candle(h=100.5, l=100, c=100.4)], cutoff)
        b = json.loads(json.dumps(b))
        sim.advance(b, "fill1", [candle("2026-12-11T15:02:00Z", o=99, h=99.1, l=98.9, c=99)], cutoff)
        self.assertEqual(len(b["results"]), 1)

    def test_early_close_and_missing_eod_data(self):
        self.ingest()
        cutoff = sim.dt("2026-12-11T17:45:00Z")
        b = self.state["books"]["inverse"]
        sim.advance(b, "fill1", [candle()], cutoff)
        self.assertTrue(b["positions"])
        sim.advance(b, "fill1", [candle("2026-12-11T17:46:00Z")], cutoff)
        self.assertEqual(b["results"][0]["reason"], "late_session_exit_data_gap")
        self.assertGreater(b["results"][0]["missing_minutes"], 0)

    def test_observed_spread_fallback_is_flagged(self):
        self.local = {}
        self.ingest()
        p = self.state["books"]["inverse"]["positions"]["fill1"]
        self.assertTrue(p["spread_source"].startswith("assumed"))

    def test_actual_realized_and_matched_closed_comparison(self):
        self.ingest()
        close_order = {"client_order_id": CID.replace("FAST31E_", "FAST31C_"), "side": "sell", "symbol": "TEST"}
        with patch.object(sim, "get", return_value=close_order):
            sim.ingest(self.state, [activity("exit1", "exit", "sell", "3", "101", "2026-12-11T15:10:00Z")], self.local)
        for b in self.state["books"].values():
            sim.finish(b, "fill1", 101, "2026-12-11T15:10:00Z", "fixture")
        day = sim.summaries(self.state)["days"]["2026-12-11"]
        self.assertEqual(day["actual_fast"]["realized_gross_pnl_closed_orders"], 3)
        self.assertEqual(day["matched_closed_comparison"]["orders"], 1)
        self.assertEqual(day["inverse"]["closed_orders"], 1)

    def test_fill_pagination(self):
        rows = [activity(str(i)) for i in range(100)]
        with patch.object(sim, "get", side_effect=[rows, [activity("last")]]) as fetch:
            self.assertEqual(len(sim.activities(START, NOW)), 101)
            self.assertEqual(fetch.call_args_list[1].args[1]["page_token"], "99")

    def test_get_only_network_primitive(self):
        with patch.dict("os.environ", {"ALPACA_API_KEY": "fixture", "ALPACA_SECRET_KEY": "fixture"}), \
             patch.object(sim, "urlopen") as fetch:
            fetch.return_value.__enter__.return_value.read.return_value = b'{}'
            sim.get(sim.API + "/calendar", {})
            self.assertEqual(fetch.call_args.args[0].method, "GET")
        self.assertNotIn("import scanner_fast", inspect.getsource(sim))

    def test_integration_restart_csv_and_rollback_on_data_failure(self):
        with tempfile.TemporaryDirectory() as d:
            paths = {name: Path(d) / name for name in ("STATE", "RESULTS", "SUMMARY", "SOURCE_STATE")}
            for name, path in paths.items():
                patcher = patch.object(sim, name, path)
                patcher.start()
                self.addCleanup(patcher.stop)
            paths["SOURCE_STATE"].write_text(json.dumps(self.local))
            sim.save(self.state)
            original_state = paths["STATE"].read_bytes()
            session = (START, sim.dt("2026-12-11T21:00:00Z"))
            with patch.object(sim, "activities", return_value=[activity()]), \
                 patch.object(sim, "get", return_value=self.order), \
                 patch.object(sim, "calendar", return_value=session), \
                 patch.object(sim, "bars", side_effect=RuntimeError("feed unavailable")):
                with self.assertRaises(RuntimeError):
                    sim.main(NOW)
            self.assertEqual(original_state, paths["STATE"].read_bytes())
            with patch.object(sim, "activities", return_value=[activity()]), \
                 patch.object(sim, "get", return_value=self.order), \
                 patch.object(sim, "calendar", return_value=session), \
                 patch.object(sim, "bars", return_value={"TEST": [candle(h=103, l=99, c=102)]}):
                sim.main(NOW)
                first = paths["RESULTS"].read_text()
                sim.main(NOW + timedelta(minutes=5))
                self.assertEqual(first, paths["RESULTS"].read_text())
            s = json.loads(paths["STATE"].read_text())
            self.assertEqual(len(s["books"]["inverse"]["results"]), 1)
            self.assertEqual(len(paths["RESULTS"].read_text().splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
