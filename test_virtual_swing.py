import ast
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import virtual_swing as s


class SwingTests(unittest.TestCase):
    def setUp(self):
        self.t = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
        self.state = {'cash': 5000., 'positions': {'T': {'symbol':'TEST', 'atr':1.,
                       'eligible':self.t.isoformat()}}, 'results': [], 'canceled': []}
        self.sessions = {self.t.date().isoformat():(self.t-timedelta(minutes=30),self.t+timedelta(hours=6))}

    def bar(self, t=None, **kw):
        return {'t':(t or self.t).isoformat(), 'o':100., 'h':100.5, 'l':99.8, 'c':100.2, **kw}

    def test_entry_waits_for_future_bar(self):
        s.advance(self.state, 'T', [self.bar(self.t-timedelta(minutes=5))], self.sessions)
        self.assertNotIn('entry', self.state['positions']['T'])

    def test_position_survives_close_and_next_day(self):
        s.advance(self.state, 'T', [self.bar()], self.sessions)
        t = self.t+timedelta(days=1)
        self.sessions[t.date().isoformat()] = (t-timedelta(minutes=30),t+timedelta(hours=6))
        s.advance(self.state, 'T', [self.bar(t, o=100.2)], self.sessions)
        self.assertIn('T', self.state['positions'])
        self.assertLess(self.state['cash'], 5000)

    def test_overnight_gap_stop_uses_open(self):
        s.advance(self.state, 'T', [self.bar()], self.sessions)
        t = self.t+timedelta(days=1)
        self.sessions[t.date().isoformat()] = (t,t+timedelta(hours=6))
        s.advance(self.state, 'T', [self.bar(t, o=95, h=96, l=94)], self.sessions)
        self.assertAlmostEqual(self.state['results'][0]['exit'], 95*(1-s.SLIP))
        self.assertLess(self.state['results'][0]['net_pnl'], -10)

    def test_ambiguous_bar_stop_first(self):
        s.advance(self.state, 'T', [self.bar(h=110, l=95)], self.sessions)
        self.assertEqual(self.state['results'][0]['reason'], 'stop')

    def test_missing_entry_canceled(self):
        s.advance(self.state, 'T', [self.bar(self.t+timedelta(minutes=10))], self.sessions)
        self.assertNotIn('T', self.state['positions'])
        self.assertEqual(self.state['cash'], 5000)

    def test_time_exit_uses_early_close_not_later_bar_high(self):
        s.advance(self.state, 'T', [self.bar()], self.sessions)
        t = self.t+timedelta(days=1)
        cutoff = t+timedelta(hours=3, minutes=15)
        self.sessions[t.date().isoformat()] = (t,cutoff+timedelta(minutes=15))
        with patch.object(s, 'MAX_SESSIONS', 2):
            s.advance(self.state, 'T', [self.bar(cutoff, h=110, l=90)], self.sessions)
        self.assertEqual(self.state['results'][0]['reason'], 'time_exit')
        self.assertAlmostEqual(self.state['results'][0]['exit'],100*(1-s.SLIP))

    def test_replaying_completed_bars_does_not_double_buy(self):
        b = self.bar()
        s.advance(self.state, 'T', [b], self.sessions)
        cash = self.state['cash']
        s.advance(self.state, 'T', [b], self.sessions)
        self.assertEqual(self.state['cash'], cash)

    def test_breakout_rule_and_warmup(self):
        bs = [self.bar(self.t-timedelta(days=60-i), o=50+i, h=51+i,
                       l=49+i, c=50.5+i) for i in range(60)]
        self.assertIsNotNone(s.signal(bs))
        self.assertIsNone(s.signal(bs[:30]))
        bs[-1]['c'] = bs[-2]['c']
        self.assertIsNone(s.signal(bs))

    def test_csv_is_derived_without_duplicate_append(self):
        s.advance(self.state,'T',[self.bar(h=110)],self.sessions)
        with tempfile.TemporaryDirectory() as d, patch.object(s,'STATE',Path(d)/'state.json'), \
             patch.object(s,'RESULTS',Path(d)/'results.csv'):
            s.save(self.state)
            original = s.RESULTS.read_text()
            s.save(self.state)
            self.assertEqual(original,s.RESULTS.read_text())
            self.assertEqual(len(original.splitlines()),2)

    def test_sizing_respects_cash_and_costs(self):
        self.state['cash'] = 200
        s.advance(self.state,'T',[self.bar()],self.sessions)
        self.assertGreaterEqual(self.state['cash'],0)
        self.assertEqual(self.state['positions']['T']['qty'],1)

    def test_no_mutating_network_calls(self):
        tree=ast.parse(Path(s.__file__).read_text())
        forbidden={'post','put','delete','patch','request','api','notify'}
        calls=[n.func.attr for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)]
        self.assertFalse(forbidden.intersection(calls))

    def test_main_is_forward_only_and_resumes_without_duplicate_signal(self):
        import json
        now = self.t+timedelta(seconds=45)
        previous = self.t.date()-timedelta(days=3)
        history = [self.bar(datetime.combine(previous-timedelta(days=59-i),
                   datetime.min.time(),tzinfo=timezone.utc)+timedelta(hours=5),
                   o=50+i,h=51+i,l=49+i,c=50.5+i) for i in range(60)]
        calendar = [{'date':'2026-11-27','open':'09:30','close':'13:00'},
                    {'date':'2026-11-30','open':'09:30','close':'16:00'}]
        with tempfile.TemporaryDirectory() as d, patch.object(s,'STATE',Path(d)/'state.json'), \
             patch.object(s,'RESULTS',Path(d)/'results.csv'), patch.object(s,'SYMBOLS',['TEST']), \
             patch.object(s.feed,'get',return_value=calendar), \
             patch.object(s,'fetch_bars',return_value={'TEST':history,'QQQ':history}):
            s.main(now)
            st=json.loads(s.STATE.read_text())
            self.assertEqual(len(st['positions']),1)
            p=next(iter(st['positions'].values()))
            self.assertGreater(s.feed.dt(p['eligible']),now)
            self.assertNotIn('entry',p)
            eligible=s.feed.dt(p['eligible'])
            with patch.object(s,'fetch_bars',return_value={'TEST':[self.bar(eligible)]}):
                s.main(eligible+timedelta(minutes=6))
            st=json.loads(s.STATE.read_text())
            self.assertEqual(len(st['positions']),1)
            self.assertIn('entry',next(iter(st['positions'].values())))
            self.assertLess(st['cash'],5000)


if __name__ == '__main__':
    unittest.main()
