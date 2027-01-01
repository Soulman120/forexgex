"""Does gamma / expiries / flow / yields / positioning line up with price? Writes data/tests.json."""
import json, sys, datetime as dt
from zoneinfo import ZoneInfo
import numpy as np
import model as M, market
NY = ZoneInfo('America/New_York'); rng = np.random.default_rng(7)
BURN = 90   # days of trade history needed before the outstanding book is trusted

def bars(mk, pair):
    """NY-close days (17:00-17:00): close, realised vol, and price at 04:00 / 10:00 / 16:00 NY."""
    D, prev = {}, None
    for t, h, l, c in mk[pair]:
        x = dt.datetime.fromtimestamp(t, NY); d = (x + dt.timedelta(hours=7)).date()
        if d.weekday() > 4: continue
        b = D.setdefault(d.toordinal(), {'r2': 0, 'n': 0, 'at': {}})
        if prev: b['r2'] += np.log(c / prev) ** 2
        prev = c; b['close'] = c; b['n'] += 1; b['at'][x.hour] = c      # hourly bar labelled by its start
    return {d: b for d, b in D.items() if b['n'] >= 18}

def corr(x, y, block=5, n=2000):
    """Spearman correlation with a block-bootstrap 95% interval."""
    x, y = np.asarray(x, float), np.asarray(y, float); ok = np.isfinite(x) & np.isfinite(y); x, y = x[ok], y[ok]
    rk = lambda a: np.argsort(np.argsort(a))
    x, y = rk(x), rk(y); m = len(x); nb = m // block + 1
    s = (rng.integers(0, m, (n, nb))[:, :, None] + np.arange(block)).reshape(n, -1)[:, :m] % m
    X, Y = x[s] - x[s].mean(1, keepdims=True), y[s] - y[s].mean(1, keepdims=True)
    b = (X * Y).sum(1) / np.sqrt((X**2).sum(1) * (Y**2).sum(1))
    return dict(r=float(np.corrcoef(x, y)[0, 1]), lo=float(np.percentile(b, 2.5)), hi=float(np.percentile(b, 97.5)), n=m)
def mean(x):
    x = np.asarray(x, float); se = x.std(ddof=1) / np.sqrt(len(x))
    return dict(r=float(x.mean()), lo=float(x.mean() - 1.96 * se), hi=float(x.mean() + 1.96 * se), n=len(x))

def run():
    mk = market.load(); P = M.load(); first = min(p['on'] for p in P); out = {}
    for pair in M.PAIRS:
        Q = [p for p in P if p['pair'] == pair]; B = bars(mk, pair); ds = sorted(d for d in B if d >= first)
        K, N, on, off, ex = (M.arr(Q, k) for k in ('K', 'N', 'on', 'off', 'exp'))
        call = np.array([1 if p['call'] else -1 if p['call'] is False else 0 for p in Q])
        C = np.array([B[d]['close'] for d in ds]); ret = np.r_[np.nan, np.diff(np.log(C))]; rv = np.array([np.sqrt(B[d]['r2']) for d in ds])
        R = {}; G, nv, pin, rel, big, flow = [], [], [], [], [], []
        for i, d in enumerate(ds):
            vol = max(rv[max(0, i-20):i+1].mean() * np.sqrt(252), .03)
            live = (on <= d) & (off > d)
            G.append(M.gamma_1pct(N[live], K[live], C[i], (ex[live] - d) / 365, vol).sum())
            new = (on == d) & (ex - d <= 95) & (ex > d); flow.append((call[new] * N[new]).sum() / max(N[new].sum(), 1))
        G = np.array(G); flow = np.array(flow)
        use = [i for i, d in enumerate(ds) if d >= first + BURN and i + 1 < len(ds) and i >= 20]
        rel_g = [G[i] / np.median(G[i-20:i]) for i in use]; nxt = [rv[i+1] / rv[i-19:i+1].mean() for i in use]
        R['gamma_nextvol'] = corr(rel_g, nxt)
        # control: today's volatility already predicts tomorrow's; remove it from both sides
        z = np.array([rv[i] / rv[i-19:i+1].mean() for i in use]); f = lambda a: np.argsort(np.argsort(a)).astype(float)
        res = lambda a: f(a) - np.polyval(np.polyfit(f(z), f(a), 1), f(z))
        R['gamma_nextvol_controlled'] = corr(res(np.array(rel_g)), res(np.array(nxt)))
        # expiry magnet: biggest strike 0.1-0.6% away at 04:00 NY, known from the previous day's book
        step = M.SPEC[pair]['step']
        for i in use:
            d = ds[i+1]; a = B[d]['at']
            if not {3, 9, 15} <= a.keys(): continue
            m = (ex == d) & (on < d) & (off >= d)
            if not m.any(): continue
            k = np.round(K[m] / step) * step; u = np.unique(k); t = np.array([N[m][k == v].sum() for v in u]); s0 = a[3]
            dist = np.log(u / s0); near = (abs(dist) > .001) & (abs(dist) < .006)
            if not near.any(): continue
            j = np.argmax(np.where(near, t, 0)); side = np.sign(dist[j]); unit = rv[i-19:i+1].mean() / 2
            pin.append(side * np.log(a[9] / s0) / unit); rel.append(side * np.log(a[15] / a[9]) / unit); big.append(t[j])
        pin, rel, big = map(np.array, (pin, rel, big)); q = np.median(big)
        R['pin_all'] = mean(pin); R['pin_big'] = mean(pin[big >= q]); R['pin_big_threshold'] = float(q); R['after_cut'] = mean(rel[big >= q])
        R['flow_same'] = corr([flow[i] for i in use], [ret[i] for i in use]); R['flow_next'] = corr([flow[i] for i in use], [ret[i+1] for i in use])
        y = mk['y2']; iso = lambda d: str(dt.date.fromordinal(d)); fo = M.RATES.get(pair); sg = 1 if pair[:3] == 'USD' else -1
        sp = np.array([y['US'].get(iso(d), np.nan) - y.get(fo, {}).get(iso(d), np.nan) for d in ds]) * sg; dsp = np.r_[np.nan, np.diff(sp)]
        us = np.array([y['US'].get(iso(d), np.nan) for d in ds]) * sg; dus = np.r_[np.nan, np.diff(us)]
        if fo: R['yield_same'] = corr(dsp[1:], ret[1:]); R['yield_next'] = corr(dsp[1:-1], ret[2:])
        R['us2y_same'] = corr(dus[1:], ret[1:])
        # futures positioning, full price history
        A = sorted(B); lv = {}; last = None
        cls = lambda s: next((B[x]['close'] for x in range(M.day(s), M.day(s) - 6, -1) if x in B), None)
        c = mk['cot'][pair]; flip = -1 if pair[:3] == 'USD' else 1; px = [cls(r[0]) for r in c]
        dn, wr, nx = [], [], []
        for i in range(1, len(c) - 1):
            if None in (px[i-1], px[i], px[i+1]): continue
            dn.append(flip * ((c[i][1] + c[i][2]) - (c[i-1][1] + c[i-1][2])) / c[i][3]); wr.append(np.log(px[i] / px[i-1])); nx.append(np.log(px[i+1] / px[i]))
        R['cot_same'] = corr(dn, wr, 3); R['cot_next'] = corr(dn, nx, 3)
        out[pair] = R
        print(pair, 'days tested', len(use), iso(ds[use[0]]), iso(ds[use[-1]]))
        for k, v in R.items(): print('  %-26s' % k, {a: round(b, 3) for a, b in v.items()} if isinstance(v, dict) else round(v / 1e6))
    (M.HERE / 'data/tests.json').write_text(json.dumps(out)); return out
if __name__ == '__main__': run()
