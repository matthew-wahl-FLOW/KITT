"""Short stakeholder report, US letter landscape: the pages listed in ORDER, each a page.html with one
<section class="wide ll"> (made by a page.py with study/mechanisms/lib/mk.py), into short-report.html and
short-report.pdf. Needs Microsoft Edge and internet for the D-DIN font.
Run: python -I build_short.py"""
import html, io, os, re, subprocess, sys, tempfile, time

D = os.path.dirname(os.path.abspath(__file__)); R = os.path.dirname(D)
M = os.path.join(R, 'study', 'mechanisms'); P = os.path.join(D, 'pages')
rd = lambda f: io.open(f, encoding='utf-8').read()
# (group, page.html, title in the footer and the contents)
ORDER = [
    ('', os.path.join(P, '00-cover'), 'Cover'),
    ('', 'CONTENTS', 'Contents'),
    ('System', os.path.join(P, '05-system'), 'System and Status'),
    ('Beer Path', os.path.join(M, '11-order'), 'Order: Card Tap to Delivered Can'),
    ('Beer Path', os.path.join(M, '07-fridge'), 'Fridge Release'),
    ('Beer Path', os.path.join(R, 'study', 'how-examples', 'eng-sheet', 'loading-lift.html'), 'Loading Lift and Rails at A'),
    ('Beer Path', os.path.join(M, '03-stopping'), 'Stopping the Beer Car at Its Mark'),
    ('Beer Path', os.path.join(M, '02-unloader'), 'Unloader and Wall Lift at B'),
    ('Beer Path', os.path.join(P, '22-unloader-gap'), 'Unloader at B: Free Space Beside an Open Plate'),
    ('Beer Path', os.path.join(M, '08-wall-hatch'), 'Wall Hatch'),
    ('Train Control', os.path.join(M, '10-dispatcher'), 'Dispatcher'),
    ('Train Control', os.path.join(M, '06-occupancy'), 'Occupancy Detection'),
    ('Train Control', os.path.join(M, '05-signals'), 'Signals'),
    ('Train Control', os.path.join(M, '04-turnout'), 'Turnout Throw and Frog'),
    ('Train Control', os.path.join(M, '09-track-power'), 'Track Power and Reversing Sections'),
    ('Train Control', os.path.join(M, '01-emergency-stop'), 'Emergency Stop'),
    ('Options and Cost', os.path.join(P, '20-layouts'), 'Layout Options: Pieces Still in Question'),
    ('Options and Cost', os.path.join(P, '25-hatch2'), 'Hatch 2: Track Arrangements'),
    ('Options and Cost', os.path.join(P, '26-hatch2b'), 'Hatch 2: What Moves With Each Arrangement'),
    ('Options and Cost', os.path.join(P, '30-prices'), 'Prices With a Source'),
    ('Open Items', os.path.join(P, '35-unsettled'), 'Values Not Settled'),
    ('Open Items', os.path.join(P, '40-decisions'), 'Decisions Required: Layout, Walls and Safety'),
    ('Open Items', os.path.join(P, '41-decisions2'), 'Decisions Required: Power, Equipment and Operation'),
]
hf = lambda d: d if d.endswith('.html') else os.path.join(d, 'page.html')
ORDER = [o for o in ORDER if o[1] == 'CONTENTS' or os.path.exists(hf(o[1])) or '--all' in sys.argv]
sys.path.insert(0, os.path.join(M, 'lib')); import kit
def contents():
    rows, last = [], None
    for n, (g, d, t) in enumerate(ORDER, 1):
        if not g: continue
        if g != last: rows.append(g); last = g
        rows.append((t, str(n)))
    half = (len(rows) + 1) // 2
    while isinstance(rows[half - 1], str): half -= 1
    tab = lambda r: kit.table(None, r, (330, 40), num=(1,))
    right = rows[half:]
    if right and not isinstance(right[0], str): right = [next(x for x in reversed(rows[:half]) if isinstance(x, str)) + ', continued'] + right
    return ('<section class="wide ll">' + kit.CSS + '<div class="pg0"><h1>Contents</h1><div class="row" style="gap:60px;margin-top:14px;font-size:14px">'
            + f'<div style="width:390px">{tab(rows[:half])}</div><div style="width:390px">{tab(right)}</div></div></div></section>')
css = rd(os.path.join(R, 'draft', 'ff.css')) + re.search(r"CSS = '''(.*?)'''", rd(os.path.join(R, 'build.py')), re.S)[1]
STAMP = 'KITT stakeholder report, 27 December 2026'
foot = lambda t, n: (f'@bottom-left{{content:"{STAMP}  |  {t}";font:9pt D-DIN,Bahnschrift,"Segoe UI",sans-serif;color:#6c6d6f}}'
                     f'@bottom-right{{content:"{n}";font:10pt D-DIN,Bahnschrift,"Segoe UI",sans-serif;color:#6c6d6f}}')
pcss, body = [], []
for n, (g, d, t) in enumerate(ORDER, 1):
    h = contents() if d == 'CONTENTS' else rd(hf(d)).strip()
    secs = re.findall(r'<section.*?</section>', h, re.S); assert len(secs) == 1, (d, len(secs))
    f = foot(html.unescape(t).replace('"', "'"), n) if n > 1 else '@bottom-left{content:none}@bottom-right{content:none}'
    pcss.append(f'@page q{n}{{size:11in 8.5in;margin:.7in .5in .5in .5in;{f}}}.q{n}{{page:q{n}}}')
    body.append(h.replace('<section class="', f'<section id="page-{n}" class="q{n} ', 1))
full = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>KITT stakeholder report</title><style>'
        + css + ''.join(pcss) + '.ll{break-after:page}</style></head><body>' + ''.join(body) + '</body></html>')
src = os.path.join(D, 'short-report.html'); io.open(src, 'w', encoding='utf-8', newline='\n').write(full)
pdf = os.path.join(D, 'short-report.pdf'); tmp = pdf + '.tmp'; prof = tempfile.mkdtemp(prefix='kitt-short-')
if os.path.exists(tmp): os.remove(tmp)
pr = subprocess.Popen([r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', '--headless=new', '--no-pdf-header-footer',
                       '--virtual-time-budget=20000', '--user-data-dir=' + prof, '--print-to-pdf=' + tmp, 'file:///' + src.replace('\\', '/')],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
whole = lambda: os.path.exists(tmp) and open(tmp, 'rb').read()[-32:].rstrip().endswith(b'%%EOF')
t0 = time.time()
while time.time() - t0 < 120 and pr.poll() is None and not whole(): time.sleep(.5)
ok = whole(); time.sleep(.5); pr.kill(); time.sleep(1)
if not ok: sys.exit('PDF not finished')
os.replace(tmp, pdf)
k = len(re.findall(rb'/Type\s*/Page[^s]', open(pdf, 'rb').read()))
print('short-report.pdf', os.path.getsize(pdf) // 1024, 'KB,', k, 'pages, planned', len(ORDER))
assert k == len(ORDER), 'a page spills over or a page break is missing'
