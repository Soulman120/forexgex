"""Turn dashboard.html into the website's front page (public/index.html)."""
from pathlib import Path
H = Path(__file__).parent; s = (H / 'dashboard.html').read_text(encoding='utf8')
s = s.replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta name="robots" content="noindex">', 1)    # ask search engines not to list it
assert 'noindex' in s
(H / 'public').mkdir(exist_ok=True); (H / 'public/index.html').write_text(s, encoding='utf8'); print('public/index.html ready,', len(s) // 1024, 'KB')
