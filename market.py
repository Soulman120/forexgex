"""Prices, yields and futures positioning (all free sources), cached in data/market.json."""
import csv, io, json, urllib.error, urllib.request, zipfile, datetime as dt
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
D = Path(__file__).parent / 'data'
PRICES = ('EURUSD', 'USDJPY', 'GBPUSD', 'AUDUSD', 'USDCAD')
def get(u): return urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=60).read()
def opt(u):
    """This year's yearly file may not exist yet in early January; any other error still stops the update."""
    try: return get(u)
    except urllib.error.HTTPError as e:
        if e.code == 404: return b''
        raise
def refresh():
    y = dt.date.today().year
    T = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/%d/all?type=daily_treasury_yield_curve&field_tdr_date_value=%d&_format=csv'
    MOF = 'https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/'
    U = {
         **{p: f'https://query1.finance.yahoo.com/v8/finance/chart/{p}=X?range=700d&interval=1h' for p in PRICES},
         'ca': f'https://www.bankofcanada.ca/valet/observations/BD.CDN.2YR.DQ.YLD/json?start_date={y-2}-06-01',
         'u_': T % (y-2, y-2), 'u0': T % (y-1, y-1), 'u1': T % (y, y), 'm0': MOF + 'historical/jgbcme_all.csv', 'm1': MOF + 'jgbcme.csv',
         'b': f'https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y?startPeriod={y-2}-06-01&format=csvdata',
         'c_': f'https://www.cftc.gov/files/dea/history/fut_fin_txt_{y-2}.zip', 'c0': f'https://www.cftc.gov/files/dea/history/fut_fin_txt_{y-1}.zip', 'c1': f'https://www.cftc.gov/files/dea/history/fut_fin_txt_{y}.zip'}
    with ThreadPoolExecutor(5) as ex: R = dict(zip(U, ex.map(lambda k: (opt if k in ('u1', 'c1') else get)(U[k]), U)))
    out = {}
    for n in PRICES:
        r = json.loads(R[n])['chart']['result'][0]; q = r['indicators']['quote'][0]
        out[n] = [[t, h, l, c] for t, h, l, c in zip(r['timestamp'], q['high'], q['low'], q['close']) if c]
    us, eu, jp = {}, {}, {}
    for k in ('u_', 'u0', 'u1'):
        for r in csv.DictReader(io.StringIO(R[k].decode())):
            m, d, yy = r['Date'].split('/')
            if r['2 Yr']: us[f'{yy}-{m}-{d}'] = float(r['2 Yr'])
    for r in csv.DictReader(io.StringIO(R['b'].decode())): eu[r['TIME_PERIOD']] = float(r['OBS_VALUE'])
    for k in ('m0', 'm1'):
        for r in csv.reader(io.StringIO(R[k].decode('utf8', 'ignore'))):
            p = r[0].split('/') if r else []
            if len(p) == 3 and int(p[0]) >= y - 2 and r[2] not in ('-', ''): jp['%s-%02d-%02d' % (p[0], int(p[1]), int(p[2]))] = float(r[2])
    ca = {o['d']: float(o['BD.CDN.2YR.DQ.YLD']['v']) for o in json.loads(R['ca'])['observations'] if o.get('BD.CDN.2YR.DQ.YLD', {}).get('v')}
    out['y2'] = {'US': us, 'EU': eu, 'JP': jp, 'CA': ca}
    cot = {n: [] for n in PRICES}
    for k in ('c_', 'c0', 'c1'):
        if not R[k]: continue
        z = zipfile.ZipFile(io.BytesIO(R[k]))
        for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]))):
            n = {'099741': 'EURUSD', '097741': 'USDJPY', '096742': 'GBPUSD', '232741': 'AUDUSD', '090741': 'USDCAD'}.get(r['CFTC_Contract_Market_Code'].strip())
            if n:
                g = lambda c: int(r[c])
                cot[n].append([r['Report_Date_as_YYYY-MM-DD'][:10], g('Asset_Mgr_Positions_Long_All') - g('Asset_Mgr_Positions_Short_All'),
                               g('Lev_Money_Positions_Long_All') - g('Lev_Money_Positions_Short_All'), g('Open_Interest_All')])
    for n in cot: cot[n].sort()
    out['cot'] = cot
    (D / 'market.json').write_text(json.dumps(out)); return out
def load():
    f = D / 'market.json'
    return json.loads(f.read_text()) if f.exists() else refresh()
if __name__ == '__main__':
    o = refresh(); print({k: len(v) for k, v in o.items()}, {k: (max(v), v[max(v)]) for k, v in o['y2'].items()}, {k: v[-1] for k, v in o['cot'].items()})
