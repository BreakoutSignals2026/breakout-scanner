#!/usr/bin/env python3
"""Forward-only, long-only swing experiment. No broker mutations or messages.

Daily 20-session breakout in a rising SMA20/SMA50 trend; QQQ trend filter.
Signals use yesterday's finished session. Entries use the NEXT 5-minute open
after observation, never a historical daily open. Intraday stops/targets replay
through completed bars over multiple sessions, with conservative gap handling.
"""
import csv
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
import virtual_vwap as feed  # Standalone module exposes GET-only network helpers.

STATE = Path('virtual_swing_state_v1.json')
RESULTS = Path('virtual_swing_results_v1.csv')
SYMBOLS = ['INTC', 'AMD', 'NVDA', 'MRVL', 'AAPL', 'TSLA', 'META', 'AMZN', 'MSFT', 'GOOGL']
INITIAL_CASH, RISK, CAP, MAX_POSITIONS = 5000.0, 10.0, 1000.0, 5
SLIP, FEE, MAX_SESSIONS = 0.0005, 0.005, 10


def fetch_bars(symbols, start, end, timeframe):
    out, token = {}, None
    while True:
        p = {'symbols': ','.join(symbols), 'timeframe': timeframe, 'feed': 'iex',
             'adjustment': 'raw', 'start': start.isoformat(), 'end': end.isoformat(),
             'limit': 10000, 'sort': 'asc'}
        if token:
            p['page_token'] = token
        r = feed.get('https://data.alpaca.markets/v2/stocks/bars', p)
        for sym, bs in r.get('bars', {}).items():
            out.setdefault(sym, []).extend(bs)
        token = r.get('next_page_token')
        if not token:
            return out


def bar_day(b):
    return feed.dt(b['t']).astimezone(feed.NY).date().isoformat()


def mean_close(bs, n):
    return sum(b['c'] for b in bs[-n:]) / n


def trend(bs):
    return len(bs) >= 50 and bs[-1]['c'] > mean_close(bs, 20) > mean_close(bs, 50)


def signal(bs):
    if not trend(bs) or bs[-1]['c'] <= max(b['h'] for b in bs[-21:-1]):
        return None
    trs = [max(c['h']-c['l'], abs(c['h']-p['c']), abs(c['l']-p['c']))
           for p, c in zip(bs[-15:-1], bs[-14:])]
    atr = sum(trs) / 14
    return {'signal_day': bar_day(bs[-1]), 'atr': atr} if atr > 0 else None


def close_trade(state, key, p, raw_price, reason, timestamp):
    price = raw_price * (1-SLIP)
    state['cash'] += price*p['qty'] - FEE*p['qty']
    result = {**p, 'key': key, 'exit': price, 'exit_time': timestamp, 'reason': reason,
              'gross_pnl': (price-p['entry'])*p['qty'], 'fees': 2*FEE*p['qty']}
    result['net_pnl'] = result['gross_pnl'] - result['fees']
    state['results'].append(result)
    del state['positions'][key]


def advance(state, key, bars, sessions):
    p = state['positions'][key]
    for b in bars:
        t = feed.dt(b['t'])
        day = bar_day(b)
        if day not in sessions or not sessions[day][0] <= t < sessions[day][1]:
            continue
        if t < feed.dt(p['eligible']) or (p.get('last') and t <= feed.dt(p['last'])):
            continue
        if 'entry' not in p:
            if t > feed.dt(p['eligible']) + timedelta(minutes=5):
                state['canceled'].append({'key': key, 'reason': 'missing_entry_bar'})
                del state['positions'][key]
                return
            price = b['o']*(1+SLIP)
            width = 1.5*p['atr']
            # Includes assumed stop slippage and both per-share fees in sizing.
            qty = math.floor(min(RISK/(width+price*SLIP+2*FEE), CAP/price,
                                 state['cash']/(price+FEE)))
            if qty < 1 or width >= price:
                state['canceled'].append({'key': key, 'reason': 'sizing_or_cash'})
                del state['positions'][key]
                return
            state['cash'] -= qty*(price+FEE)
            p.update(entry=price, qty=qty, stop=price-width, target=price+2*width,
                     entry_time=b['t'], entry_day=day)
        age = len([d for d in sessions if p['entry_day'] <= d <= day])
        if age >= MAX_SESSIONS and t >= sessions[day][1]-timedelta(minutes=15):
            close_trade(state, key, p, b['o'], 'time_exit', b['t'])
            return
        if b['l'] <= p['stop']:
            close_trade(state, key, p, min(b['o'], p['stop']), 'stop', b['t'])
            return
        if b['h'] >= p['target']:
            close_trade(state, key, p, p['target'], 'target', b['t'])
            return
        p['last'], p['mark'] = b['t'], b['c']


def save(state):
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True)+'\n')
    tmp.replace(STATE)
    fields = ['key','symbol','signal_day','entry_time','entry','qty','stop','target',
              'exit_time','exit','reason','gross_pnl','fees','net_pnl']
    tmp = RESULTS.with_suffix('.tmp')
    with tmp.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(state['results'])
    tmp.replace(RESULTS)


def main(now=None):
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(feed.NY).date().isoformat()
    state = json.loads(STATE.read_text()) if STATE.exists() else {
        'version': 1, 'started_at': now.isoformat(), 'cash': INITIAL_CASH,
        'positions': {}, 'results': [], 'canceled': [], 'seen': {}, 'checks': {}}
    # Reject corruption rather than silently reinitializing an experiment.
    if state.get('version') != 1 or not all(k in state for k in ('cash','positions','results','seen')):
        raise ValueError('Invalid virtual swing state')
    start = (now-timedelta(days=120)).astimezone(feed.NY).date().isoformat()
    rows = feed.get('https://paper-api.alpaca.markets/v2/calendar', {'start': start, 'end': day})
    sessions = {r['date']: tuple(datetime.fromisoformat(r['date']+'T'+r[k]).replace(
        tzinfo=feed.NY).astimezone(timezone.utc) for k in ('open','close')) for r in rows}
    if day not in sessions or now < sessions[day][0]:
        print('SWING VIRTUAL: no active session')
        return
    previous = max(d for d in sessions if d < day)
    if state.get('cache_day') != day:
        end = datetime.fromisoformat(day).replace(tzinfo=feed.NY).astimezone(timezone.utc)
        history = fetch_bars(SYMBOLS+['QQQ'], end-timedelta(days=120), end-timedelta(microseconds=1), '1Day')
        history = {s: [b for b in bs if bar_day(b) < day] for s, bs in history.items()}
        state['daily_cache'], state['cache_day'] = history, day
    history = state['daily_cache']
    # Replay stops/targets across ALL intervening sessions, including overnight gaps.
    if state['positions']:
        earliest = min(feed.dt(p['eligible']) for p in state['positions'].values())
        symbols = sorted({p['symbol'] for p in state['positions'].values()})
        data = fetch_bars(symbols, earliest, now, '5Min')
        for key, p in list(state['positions'].items()):
            bs = [b for b in data.get(p['symbol'], []) if feed.dt(b['t'])+timedelta(minutes=6) <= now]
            advance(state, key, bs, sessions)
    # Candidate ordering is fixed in advance; no ranking by later returns.
    if now < sessions[day][1]-timedelta(minutes=30):
        qb = history.get('QQQ', [])
        market_ok = bool(qb) and bar_day(qb[-1]) == previous and trend(qb)
        for sym in SYMBOLS:
            key = sym+':'+day
            if state['seen'].get(sym) == key:
                continue
            bs = history.get(sym, [])
            if len(bs) < 50 or bar_day(bs[-1]) != previous:
                continue
            sig = signal(bs)
            state['seen'][sym] = key
            if not sig or not market_ok:
                continue
            if len(state['positions']) >= MAX_POSITIONS or any(p['symbol']==sym for p in state['positions'].values()):
                continue
            eligible = datetime.fromtimestamp((int(now.timestamp())//300+1)*300, timezone.utc)
            state['positions'][key] = {'symbol': sym, **sig, 'observed_at': now.isoformat(),
                                       'eligible': eligible.isoformat()}
    state['checks'][day] = {'at': now.isoformat(), 'last_signal_session': previous,
                          'session_close': sessions[day][1].isoformat()}
    state['equity_estimate'] = state['cash'] + sum(p.get('mark', p.get('entry', 0))*p.get('qty', 0)
                                                       for p in state['positions'].values())
    save(state)
    print('SWING VIRTUAL ONLY:', {'open_or_pending': len(state['positions']),
          'closed': len(state['results']), 'cash': round(state['cash'], 2),
          'equity_estimate': round(state['equity_estimate'], 2),
          'realized_net': round(sum(r['net_pnl'] for r in state['results']), 2)})


if __name__ == '__main__':
    main()
