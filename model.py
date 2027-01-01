"""Rebuild outstanding vanilla options in the pairs below from public trade reports and compute gamma by strike."""
import csv, glob, gzip, datetime as dt
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent
PAIRS = {'EURUSD': ('EUR USD', 'EUR', 'USD'), 'USDJPY': ('JPY USD', 'USD', 'JPY'), 'GBPUSD': ('GBP USD', 'GBP', 'USD'),
         'AUDUSD': ('AUD USD', 'AUD', 'USD'), 'USDCAD': ('CAD USD', 'USD', 'CAD')}
# w = strike grouping on the bars, step = grouping for expiries, lo/hi = believable strikes, size = scale for "large" lists
SPEC = {'EURUSD': dict(w=.0025, step=.0005, lo=.95, hi=1.5, size=1), 'USDJPY': dict(w=.5, step=.05, lo=90, hi=260, size=1),
        'GBPUSD': dict(w=.0025, step=.0005, lo=1., hi=1.7, size=.5), 'AUDUSD': dict(w=.0025, step=.0005, lo=.45, hi=.95, size=.5),
        'USDCAD': dict(w=.0025, step=.0005, lo=1.1, hi=1.8, size=.5)}
NAME = {v[0]: k for k, v in PAIRS.items()}
RATES = {'EURUSD': 'EU', 'USDJPY': 'JP', 'USDCAD': 'CA'}      # pairs with a free 2-year yield, for the yield test
SQ2PI = np.sqrt(2 * np.pi)
def num(s):
    try: return float(s.replace(',', '').replace('+', ''))
    except ValueError: return None
def day(s): return dt.date.fromisoformat(s[:10]).toordinal()

def parse(r, file_day):
    if '/O Van' not in r['UPI FISN']: return None
    pair = NAME.get(r['UPI Underlier Name'])
    if not pair: return None
    _, base, quote = PAIRS[pair]; sp = SPEC[pair]
    K = num(r['Strike Price'])
    if not K or not r['Expiration Date'] or not r['Execution Timestamp']: return None
    if not sp['lo'] < K < sp['hi']: K = 1 / K      # some are quoted the other way round
    if not sp['lo'] < K < sp['hi']: return None
    raw = next((r[f'Notional amount-Leg {i}'] for i in (1, 2) if r[f'Notional currency-Leg {i}'] == base), '')
    N = num(raw)
    other = next((r[f'Notional amount-Leg {i}'] for i in (1, 2) if r[f'Notional currency-Leg {i}'] == quote), '')
    capped = '+' in raw or '+' in other
    if not N: 
        q = num(other)
        if not q: return None
        N = q / K
    if N > 5e9: return None                       # reporting errors
    # Call or put on the base currency. Some reporters swap the fields; these rules were set by comparing
    # labels with premiums actually paid (Oct-Dec 2026): conflicting labels turned out to be puts.
    cc, pc = r['Call currency'], r['Put currency']
    upi = ('Call' in r['UPI FISN']) == (base != 'USD')      # USDJPY and USDCAD product names are written from the JPY / CAD side
    if cc and pc: call = (cc == base) and upi
    elif cc: call = True if base == 'USD' else cc == base
    elif pc: call = False if base == 'USD' else pc == quote
    else: call = upi
    return dict(pair=pair, K=K, N=N, call=call, capped=capped, exp=day(r['Expiration Date']),
                start=max(day(r['Execution Timestamp']), 0), seen=file_day, time=r['Execution Timestamp'],
                event=r['Event type'], action=r['Action type'], platform=r['Platform identifier'],
                prem=num(r['Option Premium Amount']), pccy=r['Option Premium Currency'],
                package=r['Package indicator'] == 'TRUE', block=r['Block trade election indicator'] == 'TRUE')

def load(files=None):
    """Each position gets a live interval [on, off): from first report to termination, replacement or expiry."""
    alias, pos = {}, {}
    files = files or sorted(glob.glob(str(HERE / 'data/dtcc/*.csv.gz')))
    for f in files:
        fd = day(Path(f).name)
        with gzip.open(f, 'rt', encoding='utf8') as g: rows = list(csv.DictReader(g))
        rows.sort(key=lambda r: r['Event timestamp'])
        for r in rows:
            i, o, a = r['Dissemination Identifier'], r['Original Dissemination Identifier'], r['Action type']
            root = alias.get(o, o) if o else i
            if o: alias[i] = root
            if a in ('TERM', 'EROR'):
                if root in pos: pos[root]['off'] = min(pos[root]['off'], fd)
                continue
            p = parse(r, fd)
            if not p: continue
            old = pos.get(root)
            p['on'] = old['on'] if old else fd    # corrections keep the first report date
            p['off'] = p['exp']
            p['new'] = old['new'] if old else (a == 'NEWT' and p['event'] == 'TRAD' and fd - p['start'] <= 1)   # a fresh trade, for volume
            if old and old['off'] < old['exp']: p['off'] = old['off']
            if old: p['prem'] = p['prem'] or old['prem']
            pos[root] = p
    return [p for p in pos.values() if p['off'] > p['on'] or p['exp'] == p['on']]

def arr(P, k, t=float): return np.array([p[k] for p in P], dtype=t)
def gamma_1pct(N, K, S, T, vol):
    """Hedge a holder must trade, in base currency, if spot moves 1%."""
    T = np.maximum(T, 1 / 24 / 365)      # floor: one hour
    d1 = (np.log(S / K) + .5 * vol**2 * T) / (vol * np.sqrt(T))
    return N * np.exp(-d1**2 / 2) / SQ2PI / (vol * np.sqrt(T)) * 0.01

_FWD = {}
def carry(mk, pair, files=20):
    """Yearly interest gap built into forward prices: median of log(forward / spot at that time) per year, over recent forward trades 20 to 200 days out."""
    if (pair, files) in _FWD: return _FWD[pair, files]
    px = np.array(mk[pair], float); t, c = px[:, 0] + 3600, px[:, 3]; out = []; sp = SPEC[pair]
    for f in sorted(glob.glob(str(HERE / 'data/dtcc/*.csv.gz')))[-files:]:
        with gzip.open(f, 'rt', encoding='utf8') as g:
            for r in csv.DictReader(g):
                if r['UPI Underlier Name'] != PAIRS[pair][0] or '/Fwd' not in r['UPI FISN'] or r['Action type'] != 'NEWT' or r['Event type'] != 'TRAD': continue
                F = num(r['Exchange rate'])
                if not F or not r['Expiration Date'] or not r['Execution Timestamp']: continue
                if not sp['lo'] < F < sp['hi']: F = 1 / F
                ts = dt.datetime.fromisoformat(r['Execution Timestamp'].replace('Z', '+00:00')).timestamp(); n = day(r['Expiration Date']) - day(r['Execution Timestamp']); i = np.searchsorted(t, ts)
                if 20 <= n <= 200 and 0 < i < len(t) and t[i] - t[i-1] <= 7200:
                    x = np.log(F / np.interp(ts, t, c)) * 365 / n
                    if abs(x) < .15: out.append(x)
    if len(out) < 30: raise SystemExit(f'PROBLEM: only {len(out)} usable forward trades for {pair}. Page not rebuilt.')
    _FWD[pair, files] = float(np.median(out)); return _FWD[pair, files]

def ncdf(x):
    from math import erf
    return .5 * (1 + np.vectorize(erf)(x / np.sqrt(2)))
def implied(P, close, carry):
    """Back out implied vol from the premium actually paid. Returns (trade day, days to expiry, vol)."""
    out = []
    A = [p for p in P if p['prem'] and p['call'] is not None and not p['capped'] and p['on'] == p['start'] and 5 <= p['exp'] - p['on'] <= 100 and p['on'] in close]
    if not A: return np.zeros((0, 3))
    S = np.array([close[p['on']] for p in A]); K = arr(A, 'K'); T = (arr(A, 'exp') - arr(A, 'on')) / 365
    F = S * np.exp(carry * T)
    base = A[0]['pair'][:3]
    frac = np.array([p['prem'] / p['N'] / (1 if p['pccy'] == base else s) for p, s in zip(A, S)])
    c = arr(A, 'call', bool); lo, hi = np.full(len(A), .005), np.full(len(A), .6)
    for _ in range(35):
        m = (lo + hi) / 2; d = m * np.sqrt(T); d1 = np.log(F / K) / d + d / 2; d2 = d1 - d
        v = np.where(c, F * ncdf(d1) - K * ncdf(d2), K * ncdf(-d2) - F * ncdf(-d1)) / S
        hi = np.where(v > frac, m, hi); lo = np.where(v > frac, lo, m)
    ok = (np.abs(np.log(K / F)) < .02) & (m > .02) & (m < .4)
    return np.c_[arr(A, 'on'), T * 365, m][ok]
