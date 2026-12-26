import base64, io, os, sys
H = os.path.dirname(os.path.abspath(__file__)); R = os.path.join(H, '..', '..', '..')
sys.path.insert(0, os.path.join(R, 'study', 'mechanisms', 'lib')); from mk import *
from PIL import Image
# Key plan: the live map picture with every optional piece drawn (study/layout-study/pic_S2_TB_TS_all.png), cropped.
im = Image.open(os.path.join(R, 'study', 'layout-study', 'pic_S2_TB_TS_all.png')).convert('RGB').crop((0, 40, 1430, 790))
W, Hh = 560, round(560 * 750 / 1430); im = im.resize((W * 2, Hh * 2), Image.LANCZOS)
b = io.BytesIO(); im.save(b, 'PNG', optimize=True); uri = 'data:image/png;base64,' + base64.b64encode(b.getvalue()).decode()
k = W / 1430
pins = [(1, 1265, 100), (2, 800, 520), (3, 420, 372), (4, 420, 495), (5, 1335, 380), (6, 860, 700), (7, 1150, 652)]
s = S(W, Hh)
for n, x, y in pins:
    X, Y = x * k, (y - 40) * k; s.c(X, Y, 9, BL, '#fff', 1.5); s.t(X, Y + 4.3, str(n), 12, '#fff', 600, 'middle', 0)
plan = f'<div style="position:relative;width:{W}px;height:{Hh}px;flex:none"><img src="{uri}" style="width:{W}px;height:{Hh}px;display:block">' \
       f'<div style="position:absolute;left:0;top:0">{s.html()}</div></div>'
side = ul(['<b>The layout is not chosen.</b> Trains run, load and deliver in both directions on every option.',
           '<b>Price: no piece has one with a source.</b> Each needs 2 turnouts, 2 turnout controllers and 1 block; the turnout pair with its controllers is most of a piece. Turnout and track prices on record are web listings, not read on a seller page.',
           '<b>Supports</b> for the layout as drawn are priced; see Prices With a Source.',
           '<b>Simulated times are provisional:</b> the night shift, a program that runs simulations around the clock, found 12 unsafe cases in the map logic and 3 in the planner; none is repaired yet. The real control program adds right-of-way holds, see Decisions Required.'])
heads = ['', 'Piece', 'Phase', 'Needs', 'Effect on beer delivery time', 'Basis']
rows = [('1', 'passing track at A', '1, drawn', '2.1 m (7 ft), 2 turnouts', 'left out: +26 s (17 to 35 s) mean; freight laps 16.2 to 10.3 per hour', 'layout study, 45 s stops'),
        ('2', 'siding at C', '2, drawn', '2.9 m (10 ft), 2 turnouts', 'left out: Phase 2 +1 s (&plusmn;2 s); Phase 3 median 3.7 to 3.9 min', 'confirmation runs 30 s; night shift'),
        ('3', 'north office siding', '3, drawn', '8.2 m (27 ft), 2 turnouts', 'left out: median 3.7 to 5.3 min, slow tenth 11.0 to 13.8 min', 'night shift'),
        ('4', 'south office siding', '3, drawn', '7.9 m (26 ft), 2 turnouts', 'left out: median 3.7 to 4.5 min; 4 of 12,681 beers not delivered', 'night shift'),
        ('3+4', 'both office sidings', '3, drawn', '', 'left out: 6 of 12 direction mixes cannot run at all', 'layout study'),
        ('5', 'short leg beside the wellness room', '2, new', '1.7 m (6 ft), 2 turnouts', 'added: median 3.6 min, no clear difference; long trains stop lapping the wellness room', 'night shift; layout study'),
        ('6', 'short leg at the arrival', '3, new', '1.6 m (5 ft), 2 turnouts', 'added: worst 10.2 to 8.5 min; 0 to 1 laps of the wellness room per hour', 'layout study, 45 s stops'),
        ('7', 'kitchen south siding', '2, new', '9.3 m (31 ft), 2 turnouts', 'added, with C left out: Phase 2 worst 9.0 to 7.8 min, mean the same', 'layout study, 45 s stops'),
        ('8', 'long cut-off past the wellness room, not on the plan', '2, new', '8.3 m (27 ft), 2 turnouts', 'added, with C left out: Phase 2 median 3.4 to 3.2 min, mean 3.5 to 3.8 min; no laps of the wellness room', 'layout study, 45 s stops')]
body = (f'<div class="row" style="gap:22px;align-items:flex-start">{plan}<div style="flex:1;margin-top:2px">{side}</div></div>'
        f'<div style="margin-top:8px">{table(heads, rows, (34, 176, 62, 150, None, 168))}</div>')
foot = ('Medians and slow tenths: night shift job compare-layouts-4, Phase 3, 7,080 runs, map of 25 December 23:50 UTC; its result files do not record the stop time, the map in use stops 30 s. '
        'Layout study: map of 25 December 09:41, 45 s stops, middle, mean and worst of 1,152 to 1,260 beers. Confirmation runs: optimization study, new seeds, 30 s. '
        'Lengths scaled from the layout map, &plusmn;15 %, not measured. Creston and Nelson places (optional second loading and unloading places) are not compared.')
h = page('Layout Options: Pieces Still in Question', '', body, foot).replace('<p class="ld"></p>', '')
h = h.replace('<section class="wide ll">', '<section class="wide ll">' + kit.CSS, 1)
finish(__file__, h)
