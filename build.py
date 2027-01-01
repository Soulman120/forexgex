"""Compute today's gamma map and write dashboard.html"""
import json, datetime as dt
from zoneinfo import ZoneInfo
import numpy as np
import model as M, market, risk_reversal
def run():
    mk = market.load(); P = M.load(); tests = json.loads((M.HERE / 'data/tests.json').read_text())
    asof = max(p['seen'] for p in P); iso = lambda d: str(dt.date.fromordinal(d)); now = dt.datetime.now(ZoneInfo('America/New_York')); today = now.date().toordinal(); hour = now.hour + now.minute / 60
    first = today if hour < 10 else today + 1   # options expire at 10:00 New York
    out = {'asof': iso(asof), 'pairs': {}}
    for pair in M.PAIRS:
        Q = [p for p in P if p['pair'] == pair]; S = mk[pair][-1][3]
        close = {}
        for t, h, l, c in mk[pair]: close[dt.datetime.fromtimestamp(t, dt.timezone.utc).date().toordinal()] = c
        carry = M.carry(mk, pair); sp = M.SPEC[pair]
        iv = M.implied(Q, close, carry); rec = iv[iv[:, 0] > asof - 14]
        buckets = [(5, 14), (14, 35), (35, 100)]; pts = []
        for a, b in buckets:
            v = rec[(rec[:, 1] >= a) & (rec[:, 1] < b), 2]
            if len(v) >= 10: pts.append(((a * b) ** .5, float(np.median(v)), len(v)))
        L = [p for p in Q if p['off'] > asof and p['exp'] >= first]
        K, N, ex = M.arr(L, 'K'), M.arr(L, 'N'), M.arr(L, 'exp'); days = ex - today + (10 - hour) / 24; dte = (ex - today).astype(int)
        vol = np.interp(days, [p[0] for p in pts], [p[1] for p in pts])
        g = M.gamma_1pct(N, K, S * np.exp(carry * days / 365), days / 365, vol)
        w = sp['w']; b = np.round(K / w).astype(int); c0 = round(S / w); bars = []
        for j in range(c0 - 16, c0 + 17):
            m = b == j; soon = m & (dte <= 7)
            bars.append([round(j * w, 4), g[m].sum() / 1e6, g[soon].sum() / 1e6, N[m].sum() / 1e6, int(m.sum())])
        cs = np.array([1. if p['call'] else 0. if p['call'] is False else .5 for p in L])   # .5 = type not reported
        # volume: new trades reported on the last weekday, and on the last five weekdays, in options that are still to expire
        wk = [d for d in range(asof, asof - 10, -1) if dt.date.fromordinal(d).weekday() < 5][:5]
        VV = [p for p in Q if p['new'] and p['on'] in wk and p['exp'] >= first and p['off'] > p['on']]
        vb = np.round(M.arr(VV, 'K') / w).astype(int); ve = M.arr(VV, 'exp').astype(int); vn = M.arr(VV, 'N'); vc = np.array([p['call'] for p in VV], bool); v1 = M.arr(VV, 'on') == wk[0]
        # chain: [expiry, days to expiry, gamma, open, trades, {strike index: cell}, all-strike totals]
        # cell = [call gamma, put gamma, call open, put open, trades, call vol 1d, put vol 1d, call vol 5d, put vol 5d]; totals = the same without trades
        mn = lambda v: round(float(v) / 1e6, 3)
        vols = lambda q: [mn(vn[q & vc & v1].sum()), mn(vn[q & ~vc & v1].sum()), mn(vn[q & vc].sum()), mn(vn[q & ~vc].sum())]
        four = lambda q: [mn((g*cs)[q].sum()), mn((g*(1-cs))[q].sum()), mn((N*cs)[q].sum()), mn((N*(1-cs))[q].sum())]
        chain = []
        for e in sorted(set(ex.astype(int)) | set(ve)):
            m = ex == e; n = ve == e; cells = {}
            for j in set(b[m]) | set(vb[n]):
                if 0 <= j - c0 + 16 < 33: cells[int(j - c0 + 16)] = four(m & (b == j)) + [int((m & (b == j)).sum())] + vols(n & (vb == j))
            chain.append([iso(int(e)), int(e - today), g[m].sum() / 1e6, N[m].sum() / 1e6, int(m.sum()), cells, four(m) + vols(n)])
        step = sp['step']; exps = []
        for e in sorted(set(ex.astype(int))):
            if e > today + 95: break
            m = ex == e; k = np.round(K[m] / step) * step
            for u in np.unique(k):
                s = np.where(m)[0][k == u]; n = N[s].sum() / 1e6
                if n >= sp['size'] * (200 if e <= today + 1 else 300 if e <= today + 5 else 500) and abs(u / S - 1) < .03: exps.append([iso(e), round(float(u), 4), n, bool(any(L[i]['capped'] for i in s)), (u / S - 1) * 100, int(e - today)])
        big = sorted((p for p in Q if p['action'] == 'NEWT' and p['event'] == 'TRAD' and p['on'] == p['start'] and p['on'] > asof - 7 and p['N'] >= 1e8 * sp['size']), key=lambda p: -p['N'])[:25]
        big = [[p['time'][:16].replace('T', ' '), 'call' if p['call'] else 'put', round(p['K'], 4), iso(p['exp']), p['N'] / 1e6, p['capped'], p['platform']] for p in big]
        out['pairs'][pair] = dict(spot=S, base=pair[:3], quote=pair[3:], bigmin=round(100 * sp['size']), binw=w, iv=pts, total=float(g.sum() / 1e6), notional=float(N.sum() / 1e9), count=len(L),
            capped=int(sum(p['capped'] for p in L)), bars=bars, chain=chain, rr=risk_reversal.summary(Q, mk, pair, asof), vday=iso(wk[0]), vfrom=iso(wk[-1]), exps=exps, big=big, tests=tests[pair],
            cot=mk['cot'][pair][-1])
        print(pair, 'spot', round(S, 4), 'carry', round(carry, 4), 'vol', pts, 'outstanding bn', round(N.sum() / 1e9), 'n', len(L), 'gamma M per 1%', round(g.sum() / 1e6))
        print('  type not reported', int((cs == .5).sum()), 'of', len(L)); print('  top strikes', [(b[0], round(b[1])) for b in sorted(bars, key=lambda b: -b[1])[:5]]); print('  expiries', len(exps), exps[:6]); print('  big', big[:3])
    out['built_utc'] = now.isoformat(); out['built'] = now.strftime('%Y-%m-%d %H:%M'); out['priced'] = dt.datetime.fromtimestamp(mk['EURUSD'][-1][0], dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    (M.HERE / 'dashboard.html').write_text((M.HERE / 'template.html').read_text(encoding='utf8').replace('/*DATA*/null', json.dumps(out, separators=(',', ':'))), encoding='utf8')
if __name__ == '__main__': run()
