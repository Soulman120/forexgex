"""Download public FX trade reports (DTCC, under CFTC rules) and keep the rows for the pairs in KEEP.
Usage: python fetch.py [days_back=420] [output folder, default data/dtcc]"""
import csv, gzip, io, sys, zipfile, urllib.request, urllib.error, datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
OUT = Path(__file__).parent / 'data' / 'dtcc'
URL = 'https://pddata.dtcc.com/ppd/api/report/cumulative/cftc/CFTC_CUMULATIVE_FOREX_%s.zip'
KEEP = ('EUR USD', 'JPY USD', 'GBP USD', 'AUD USD', 'CAD USD')
COLS = ['Dissemination Identifier','Original Dissemination Identifier','Action type','Event type','Event timestamp',
 'Execution Timestamp','Effective Date','Expiration Date','Platform identifier','Block trade election indicator',
 'Large notional off-facility swap election indicator','Notional amount-Leg 1','Notional amount-Leg 2',
 'Notional currency-Leg 1','Notional currency-Leg 2','Call amount','Call currency','Put amount','Put currency',
 'Exchange rate','Exchange rate basis','Option Premium Amount','Option Premium Currency','Strike Price',
 'Strike price currency/currency pair','Package indicator','UPI FISN','UPI Underlier Name']

def one(day):
    dst = OUT / f'{day}.csv.gz'
    if dst.exists(): return 'have'
    try:
        req = urllib.request.Request(URL % day.replace('-', '_'), headers={'User-Agent': 'python'})
        raw = urllib.request.urlopen(req, timeout=90).read()
    except urllib.error.HTTPError as e:
        return f'{day} http {e.code}'
    except Exception as e:
        return f'{day} {type(e).__name__}'
    z = zipfile.ZipFile(io.BytesIO(raw))
    tmp = dst.with_suffix('.tmp')
    with z.open(z.namelist()[0]) as f, gzip.open(tmp, 'wt', newline='', encoding='utf8') as g:
        w = csv.DictWriter(g, COLS, extrasaction='ignore'); w.writeheader()
        for r in csv.DictReader(io.TextIOWrapper(f, encoding='utf-8-sig')):
            if r.get('UPI Underlier Name') in KEEP: w.writerow(r)
    tmp.replace(dst)
    return 'new'

if __name__ == '__main__':
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 420
    if len(sys.argv) > 2: OUT = Path(sys.argv[2])
    OUT.mkdir(parents=True, exist_ok=True)
    today = dt.datetime.now(dt.timezone.utc).date()
    days = [str(today - dt.timedelta(i)) for i in range(1, n + 1)]
    days = [d for d in days if dt.date.fromisoformat(d).weekday() != 5]
    with ThreadPoolExecutor(4) as ex: res = list(ex.map(one, days))
    print('new', res.count('new'), 'already had', res.count('have'))
    for r in res:
        if r not in ('new', 'have'): print('  missing:', r)
