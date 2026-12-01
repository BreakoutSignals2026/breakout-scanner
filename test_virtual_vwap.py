import ast
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import virtual_vwap as v


class VirtualTests(unittest.TestCase):
    def setUp(self):
        self.book = {'positions': {}, 'results': [], 'canceled': []}
        self.t = datetime(2026, 11, 30, 16, tzinfo=timezone.utc)
        self.key = 'TEST'
        self.book['positions'][self.key] = {'symbol': 'TEST', 'day': '2026-11-30',
            'eligible': self.t.isoformat(), 'stop': 99.5}

    def bar(self, minutes=0, **kw):
        return {'t': (self.t + timedelta(minutes=minutes)).isoformat(),
                'o': 100, 'h': 100.5, 'l': 99.8, 'c': 100.2, 'v': 2000, 'vw': 100, 'n': 20, **kw}

    def test_stop_wins_ambiguous_bar_and_replay_is_idempotent(self):
        bs = [self.bar(h=103, l=99)]
        v.advance(self.book, self.key, bs, self.t + timedelta(hours=2))
        self.assertEqual(self.book['results'][0]['reason'], 'stop')
        self.assertLess(self.book['results'][0]['net_pnl'], 0)
        self.assertNotIn(self.key, self.book['positions'])

    def test_no_fill_before_future_eligible_bar(self):
        v.advance(self.book, self.key, [self.bar(-5)], self.t + timedelta(hours=2))
        self.assertNotIn('entry', self.book['positions'][self.key])

    def test_gap_at_stop_uses_worse_open(self):
        v.advance(self.book, self.key, [self.bar()], self.t + timedelta(hours=2))
        v.advance(self.book, self.key, [self.bar(5, o=98, h=99, l=97)], self.t + timedelta(hours=2))
        self.assertAlmostEqual(self.book['results'][0]['exit'], 98 * (1-v.SLIP))

    def test_early_close_exit(self):
        cutoff = self.t + timedelta(minutes=15)
        v.advance(self.book, self.key, [self.bar()], cutoff)
        v.advance(self.book, self.key, [self.bar(15)], cutoff)
        self.assertEqual(self.book['results'][0]['reason'], 'session_exit')

    def test_late_pending_entry_canceled(self):
        v.advance(self.book, self.key, [self.bar(10)], self.t + timedelta(hours=2))
        self.assertEqual(len(self.book['canceled']), 1)

    def test_bar_contiguity(self):
        self.assertFalse(v.contiguous([self.bar(), self.bar(10)]))

    def test_signal_requires_confirmed_rebound(self):
        bs = [self.bar(5*i) for i in range(15)]
        bs[-2] = self.bar(65, l=99.98, h=100.2, c=100.1)
        bs[-1] = self.bar(70, c=100.4)
        self.assertIsNotNone(v.signal(bs))
        bs[-1]['c'] = 100.1
        self.assertIsNone(v.signal(bs))

    def test_target_and_costs(self):
        v.advance(self.book, self.key, [self.bar(h=103)], self.t+timedelta(hours=2))
        r = self.book['results'][0]
        self.assertEqual(r['reason'], 'target')
        self.assertLess(r['net_pnl'], 2*(r['entry']-r['stop'])*r['qty'])

    def test_first_cycle_cannot_backfill_trade(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / 'state.json'
            results = Path(folder) / 'results.csv'
            now = self.t + timedelta(seconds=45)
            bs = [self.bar(-10)]
            # An earlier signal is never filled in the already elapsed current bar.
            bs = [self.bar(-5*i) for i in range(15, 0, -1)]
            with patch.object(v, 'STATE', state), patch.object(v, 'RESULTS', results), \
                 patch.object(v, 'SYMBOLS', ['TEST']), \
                 patch.object(v, 'calendar', return_value=(self.t-timedelta(hours=2), self.t+timedelta(hours=2))), \
                 patch.object(v, 'fetch', return_value={'TEST': bs, 'QQQ': bs}), \
                 patch.object(v, 'signal', return_value={'bar': bs[-1]['t'], 'stop': 99.5}):
                # At :45, latest fully available bar is the one ending at :55.
                now = self.t + timedelta(minutes=1, seconds=45)
                v.main(now)
                import json
                saved = json.loads(state.read_text())
                p = next(iter(saved['books']['baseline']['positions'].values()))
                self.assertGreater(v.dt(p['eligible']), now)
                self.assertNotIn('entry', p)
                self.assertEqual(saved['books']['baseline']['results'], [])

    def test_network_surface_is_get_only(self):
        tree = ast.parse(Path(v.__file__).read_text())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == 'Request']
        self.assertEqual(len(calls), 1)
        methods = [kw.value.value for kw in calls[0].keywords if kw.arg == 'method']
        self.assertEqual(methods, ['GET'])


    def test_normal_45_second_scan_accepts_latest_published_candle(self):
        # At 16:00:45, the 15:55 bar is too young for the 60s publication
        # delay. The latest eligible bar starts at 15:50, 10m45s earlier.
        import json
        now = self.t + timedelta(seconds=45)
        bs = [self.bar(-10-5*i) for i in range(14,-1,-1)]
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(v, 'STATE', Path(folder)/'state.json'), \
             patch.object(v, 'RESULTS', Path(folder)/'results.csv'), \
             patch.object(v, 'SYMBOLS', ['TEST']), \
             patch.object(v, 'calendar', return_value=(self.t-timedelta(hours=2),self.t+timedelta(hours=2))), \
             patch.object(v, 'fetch', return_value={'TEST':bs}), \
             patch.object(v, 'signal', return_value=None) as analyze:
            v.main(now)
            analyze.assert_called_once()
            state = json.loads(v.STATE.read_text())
            self.assertIn('TEST', state['processed'])


if __name__ == '__main__':
    unittest.main()
