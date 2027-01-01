"""Run this each day: downloads new trades and prices, reruns the tests, rebuilds dashboard.html.
Prints 'OK ...' and exits 0 only when the page was rebuilt with recent data; otherwise exits 1 and leaves the old page."""
import datetime as dt, subprocess, sys, market, analyze, build
from pathlib import Path
HERE = Path(__file__).parent
subprocess.run([sys.executable, str(HERE / 'fetch.py'), '30'], check=True)      # 30 days back, so gaps fill themselves
mk = market.refresh(); now = dt.datetime.now(dt.timezone.utc)
newest = max(p.name[:10] for p in (HERE / 'data/dtcc').glob('*.csv.gz'))
age = (now.date() - dt.date.fromisoformat(newest)).days
price_age = max((now.timestamp() - mk[p][-1][0]) / 3600 for p in market.PRICES)
if age > 3: sys.exit(f'PROBLEM: newest trade file is {newest}, {age} days old. Page not rebuilt.')
holiday = (now.month, now.day) in ((1, 1), (12, 25))      # forex is closed, so old prices are normal
if price_age > 6 and now.weekday() < 5 and not holiday: sys.exit(f'PROBLEM: prices are {price_age:.0f} hours old. Page not rebuilt.')
analyze.run(); build.run()
print(f'OK trades through {newest}, prices {price_age * 60:.0f} min old. Open dashboard.html')
