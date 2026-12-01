#!/usr/bin/env python3
"""Forward-only virtual VWAP pullback experiment. Only HTTP GET; no broker orders.

Two independent books receive the same signals: baseline and QQQ-filtered.
Signals use bars closed at least 60 seconds earlier. Entry is the first subsequent
5-minute bar open, observed on a later cycle. Costs: adverse 5bp each fill plus
$0.005/share/side. $3 planned price risk, $1000 notional ceiling, integer shares.
The persistent JSON is authoritative; CSV is rebuilt from it each cycle.
"""
import csv
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from urllib.request import Request, urlopen

STATE = Path('virtual_vwap_state_v1.json')
RESULTS = Path('virtual_vwap_results_v1.csv')
NY = ZoneInfo('America/New_York')
SYMBOLS = ['INTC', 'AMD', 'NVDA', 'MRVL', 'AAPL', 'TSLA', 'META', 'AMZN', 'MSFT', 'GOOGL']
SLIP, FEE, RISK, CAP = 0.0005, 0.005, 3.0, 1000.0


def dt(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def get(url, params):
    headers = {'APCA-API-KEY-ID': os.environ['ALPACA_API_KEY'],
               'APCA-API-SECRET-KEY': os.environ['ALPACA_SECRET_KEY']}
    request = Request(url + '?' + urlencode(params), headers=headers, method='GET')
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def calendar(day):
    rows = get('https://paper-api.alpaca.markets/v2/calendar', {'start': day, 'end': day})
    if not rows:
        return None
    r = rows[0]
    return tuple(datetime.fromisoformat(day + 'T' + r[k]).replace(tzinfo=NY).astimezone(timezone.utc)
                 for k in ('open', 'close'))


def fetch(day, session, now):
    data, token = {}, None
    while True:
        p = {'symbols': ','.join(SYMBOLS + ['QQQ']), 'timeframe': '5Min', 'feed': 'iex',
             'adjustment': 'raw', 'start': session[0].isoformat(),
             'end': min(now, session[1]).isoformat(), 'limit': 10000, 'sort': 'asc'}
        if token:
            p['page_token'] = token
        r = get('https://data.alpaca.markets/v2/stocks/bars', p)
        for sym, bars in r.get('bars', {}).items():
            data.setdefault(sym, []).extend(bars)
        token = r.get('next_page_token')
        if not token:
            break
    return {s: [b for b in bs if session[0] <= dt(b['t']) < session[1]
                and dt(b['t']) + timedelta(minutes=6) <= now] for s, bs in data.items()}


def vwap(bs):
    vol = sum(b['v'] for b in bs)
    return sum(b['vw'] * b['v'] for b in bs) / vol if vol else None


def contiguous(bs):
    return all(dt(y['t']) - dt(x['t']) == timedelta(minutes=5) for x, y in zip(bs, bs[1:]))


def market_ok(bs):
    return len(bs) >= 4 and contiguous(bs[-4:]) and bs[-1]['c'] > vwap(bs) and bs[-1]['c'] > bs[-4]['c']


def signal(bs):
    if len(bs) < 15 or not contiguous(bs[-15:]):
        return None
    p, c = bs[-2:]
    avg = vwap(bs[:-1])
    prior = bs[-4]
    if not avg or not (prior['c'] > vwap(bs[:-3]) and p['l'] <= avg * 1.001
                       and p['c'] >= avg * 0.999 and c['c'] > p['h']
                       and c['c'] > c['o'] and c['c'] > vwap(bs)
                       and c['v'] >= sum(b['v'] for b in bs[-14:-2]) / 12
                       and c['v'] >= 1500 and c.get('n', 0) >= 15):
        return None
    stop = p['l'] - 0.01
    if not 0 < c['c'] - stop <= c['c'] * 0.01:
        return None
    return {'bar': c['t'], 'stop': stop}


def finish(book, key, pos, price, reason, timestamp):
    exit_price = price * (1 - SLIP)
    result = {**pos, 'key': key, 'exit': exit_price, 'exit_time': timestamp,
              'reason': reason, 'gross_pnl': (exit_price - pos['entry']) * pos['qty'],
              'cost_fees': 2 * FEE * pos['qty']}
    result['net_pnl'] = result['gross_pnl'] - result['cost_fees']
    book['results'].append(result)
    del book['positions'][key]


def advance(book, key, bs, cutoff):
    pos = book['positions'][key]
    for b in bs:
        t = dt(b['t'])
        if t < dt(pos['eligible']) or (pos.get('last') and t <= dt(pos['last'])):
            continue
        if 'entry' not in pos:
            if t >= cutoff or t > dt(pos['eligible']) + timedelta(minutes=5):
                book['canceled'].append({'key': key, 'reason': 'late_or_missing_entry_bar'})
                del book['positions'][key]
                return
            entry = b['o'] * (1 + SLIP)
            width = entry - pos['stop']
            qty = math.floor(min(RISK / (width + 2 * FEE), CAP / entry)) if width > 0 else 0
            if not qty or width > entry * 0.01:
                book['canceled'].append({'key': key, 'reason': 'entry_gap_or_sizing'})
                del book['positions'][key]
                return
            pos.update(entry=entry, qty=qty, target=entry + 2 * width, entry_time=b['t'])
        if t >= cutoff:
            finish(book, key, pos, b['o'], 'session_exit', b['t'])
            return
        # Stop first if both boundaries occur in the same bar; gaps use open.
        if b['l'] <= pos['stop']:
            finish(book, key, pos, min(b['o'], pos['stop']), 'stop', b['t'])
            return
        if b['h'] >= pos['target']:
            finish(book, key, pos, pos['target'], 'target', b['t'])
            return
        pos['last'] = b['t']


def save(state):
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + '\n')
    tmp.replace(STATE)
    fields = ['book', 'key', 'symbol', 'entry_time', 'entry', 'qty', 'stop', 'target',
              'exit_time', 'exit', 'reason', 'gross_pnl', 'cost_fees', 'net_pnl']
    tmp = RESULTS.with_suffix('.tmp')
    with tmp.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        for name, book in state['books'].items():
            for r in book['results']:
                w.writerow({'book': name, **r})
    tmp.replace(RESULTS)


def main(now=None):
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(NY).date().isoformat()
    state = json.loads(STATE.read_text()) if STATE.exists() else {
        'version': 1, 'started_at': now.isoformat(), 'processed': {}, 'checks': {},
        'books': {k: {'positions': {}, 'results': [], 'canceled': []} for k in ('baseline', 'qqq_filter')}}
    days = {day} | {p['day'] for b in state['books'].values() for p in b['positions'].values()}
    for scan_day in sorted(days):
        session = calendar(scan_day)
        if not session or now < session[0]:
            continue
        data = fetch(scan_day, session, now)
        cutoff = session[1] - timedelta(minutes=15)
        for book in state['books'].values():
            for key, pos in list(book['positions'].items()):
                if pos['day'] == scan_day:
                    advance(book, key, data.get(pos['symbol'], []), cutoff)
        if scan_day != day:
            continue
        state['checks'][day] = {'at': now.isoformat(), 'symbols_with_data': len(data),
                               'close': session[1].isoformat()}
        if now >= session[1] - timedelta(minutes=30):
            continue
        for sym in SYMBOLS:
            bs = data.get(sym, [])
            if not bs or now - (dt(bs[-1]['t']) + timedelta(minutes=5)) > timedelta(minutes=6):
                continue
            key = sym + ':' + bs[-1]['t']
            if state['processed'].get(sym) == key:
                continue
            state['processed'][sym] = key
            sig = signal(bs)
            if not sig:
                continue
            # No simulated entry in a bar already underway when the signal was seen.
            next_slot = datetime.fromtimestamp((int(now.timestamp()) // 300 + 1) * 300, timezone.utc)
            qb = [b for b in data.get('QQQ', []) if dt(b['t']) <= dt(sig['bar'])]
            aligned = bool(qb) and qb[-1]['t'] == sig['bar'] and market_ok(qb)
            for name, book in state['books'].items():
                if name == 'qqq_filter' and not aligned:
                    continue
                if any(p['symbol'] == sym for p in book['positions'].values()):
                    continue
                book['positions'][key] = {'symbol': sym, 'day': day, 'signal': sig['bar'],
                    'observed_at': now.isoformat(), 'eligible': next_slot.isoformat(), 'stop': sig['stop']}
    save(state)
    print('VWAP VIRTUAL ONLY:', {k: {'open_or_pending': len(b['positions']),
          'closed': len(b['results']), 'net_pnl': round(sum(r['net_pnl'] for r in b['results']), 2)}
          for k, b in state['books'].items()})


if __name__ == '__main__':
    main()
