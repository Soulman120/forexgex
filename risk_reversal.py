"""Estimate the 25-delta risk reversal (call vol minus put vol) for options with up to 7 days left,
from premiums actually paid. Usage: python risk_reversal.py"""
import datetime as dt, json
from zoneinfo import ZoneInfo
import numpy as np
import model as M, market
NY = ZoneInfo('America/New_York'); ND25 = 0.6744898     # normal quantile for 25 delta
def cut(d): return dt.datetime.combine(dt.date.fromordinal(d), dt.time(10), NY).timestamp()
def iv(frac, F, S, K, T, c):
    lo, hi = np.full(len(K), .005), np.full(len(K), .8)
    for _ in range(40):
        m = (lo + hi) / 2; d = m * np.sqrt(T); d1 = np.log(F / K) / d + d / 2; d2 = d1 - d
        v = np.where(c, F * M.ncdf(d1) - K * M.ncdf(d2), K * M.ncdf(-d2) - F * M.ncdf(-d1)) / S
        hi = np.where(v > frac, m, hi); lo = np.where(v > frac, lo, m)
    return m
def trades(P, mk, pair, maxd=7):
    """rows: trade day, years left, log(K/F), vol, is call, size, expiry"""
    px = mk[pair]; t = np.array([x[0] + 3600 for x in px]); c = np.array([x[3] for x in px])
    A = []
    for p in P:
        if p['pair'] != pair or not p['new'] or not p['prem'] or p['capped'] or p['call'] is None: continue
        ts = dt.datetime.fromisoformat(p['time'].replace('Z', '+00:00')).timestamp(); T = (cut(p['exp']) - ts) / 86400
        if .5 <= T <= maxd + .6 and p['exp'] - p['start'] <= maxd:
            i = np.searchsorted(t, ts)
            if 0 < i < len(t) and t[i] - t[i-1] <= 7200: A.append((p, ts, T / 365))
    if not A: return np.zeros((0, 7))
    S = np.interp([a[1] for a in A], t, c); T = np.array([a[2] for a in A]); K = np.array([a[0]['K'] for a in A]); on = np.array([a[0]['start'] for a in A])
    F = S * np.exp(M.carry(mk, pair) * T); base = pair[:3]
    fr = np.array([a[0]['prem'] / a[0]['N'] / (1 if a[0]['pccy'] == base else s) for a, s in zip(A, S)]); call = np.array([a[0]['call'] for a in A])
    v = iv(fr, F, S, K, T, call); x = np.log(K / F)
    otm = np.where(call, x > -.15 * v * np.sqrt(T), x < .15 * v * np.sqrt(T))   # in-the-money premiums say little about vol
    ok = otm & (v > .02) & (v < .35) & (np.abs(x) < 2.2 * v * np.sqrt(T))
    return np.c_[on, T, x, v, call, [a[0]['N'] for a in A], [a[0]['exp'] for a in A]][ok]
def fit(R, rounds=12):
    """Robust smile: vol = level + slope*z + curve*z^2, z = distance to strike in standard deviations."""
    if len(R) < 15 or R[:, 4].sum() < 5 or (1 - R[:, 4]).sum() < 5: return None
    atm = np.median(R[:, 3])
    z = R[:, 2] / (atm * np.sqrt(R[:, 1])); X = np.c_[np.ones(len(z)), z, z * z]; w = np.ones(len(z)); v = R[:, 3]
    for _ in range(rounds):
        b = np.linalg.lstsq(X * w[:, None]**.5, v * w**.5, rcond=None)[0]; r = v - X @ b; s = 1.4826 * np.median(np.abs(r)) + 1e-5
        w = np.where(np.abs(r) < 4.7 * s, (1 - (r / (4.7 * s))**2)**2, 0)
    f = lambda q: b[0] + b[1] * q + b[2] * q * q
    cv, pv = f(ND25), f(-ND25); return (cv - pv) * 100, cv * 100, pv * 100, b[0] * 100
def boot(R, n=400, seed=1):
    g = np.random.default_rng(seed); o = [fit(R[g.integers(0, len(R), len(R))]) for _ in range(n)]
    return np.percentile([x[0] for x in o if x], [2.5, 97.5])
def summary(P, mk, pair, asof):
    """Estimate for the page from the last 7 days of trades, or 14 / 21 days when a pair has fewer than 40.
    None when there are still too few trades or the range is too wide to mean anything."""
    for back in (7, 14, 21):
        R = trades([p for p in P if p['start'] > asof - back], mk, pair)
        if len(R) >= 40: break
    r = fit(R) if len(R) >= 40 else None
    if not r: return None
    lo, hi = boot(R)
    if hi - lo > 3: return None
    d = lambda x: str(dt.date.fromordinal(int(x)))
    return dict(rr=round(float(r[0]), 2), call=round(float(r[1]), 2), put=round(float(r[2]), 2), lo=round(float(lo), 2), hi=round(float(hi), 2),
                n=len(R), calls=int(R[:, 4].sum()), a=d(R[:, 0].min()), b=d(R[:, 0].max()))
if __name__ == '__main__':
    import glob, pickle, sys
    mk = market.load(); P = M.load(sorted(glob.glob(str(M.HERE / 'data/dtcc/*.gz')))[-60:]); asof = max(p['seen'] for p in P)
    for pair in M.PAIRS:
        R = trades(P, mk, pair); print(pair)
        for name, a, b in (('last 7 days', 0, 7), ('week before', 7, 14), ('last 30 days', 0, 30), ('30 days before', 30, 58)):
            Q = R[(R[:, 0] <= asof - a) & (R[:, 0] > asof - b)]; r = fit(Q)
            if r: lo, hi = boot(Q); print(f'  {name:15s} RR {r[0]:+.2f} ({lo:+.2f} to {hi:+.2f})  call {r[1]:.2f}  put {r[2]:.2f}  atm {r[3]:.2f}  n {len(Q)} calls {int(Q[:,4].sum())}')
            else: print('  ', name, 'too few', len(Q))
