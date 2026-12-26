"""Hatch 2 pages for the short report, from study/how-examples/hatch-2-options/hatch-2-options.html (pages 2 and 4):
noun titles, no lead sentence, the 'Recommended' box replaced by a neutral comparison of all options.
Writes page.html here (arrangements) and ../26-hatch2b/page.html (what moves with each).
Sources of the new box: study/hatch-review/hatch-2-smaller/notes.md lines 5, 22 to 33, 76 to 111; PR 290 head a02d73b
docs/wall-hatches/materials-and-prices.md lines 26, 27, 44, 53, 65, 118 to 122; hatch-2-options.html (p4.py) for the fit figures."""
import io, os, re, sys
H = os.path.dirname(os.path.abspath(__file__)); R = os.path.join(H, '..', '..', '..')
sys.path.insert(0, os.path.join(R, 'study', 'mechanisms', 'lib')); from mk import *
src = io.open(os.path.join(R, 'study', 'how-examples', 'hatch-2-options', 'hatch-2-options.html'), encoding='utf-8').read()
secs = re.findall(r'<section.*?</section>', src, re.S); sty = re.search(r'<style>.*?</style>', secs[0], re.S)[0]
def fix(sec, title):
    sec = re.sub(r'<style>.*?</style>', '', sec, flags=re.S)
    sec = re.sub(r'<h1>.*?</h1>', f'<h1>{title}</h1>', sec, count=1, flags=re.S)
    sec = re.sub(r'<p class="ld">.*?</p>', '', sec, count=1, flags=re.S)
    return sec.replace('<section class="wide ll">', '<section class="wide ll">' + sty, 1)
p2 = fix(secs[1], 'Hatch 2: Track Arrangements Through the Wall')
p4 = fix(secs[3], 'Hatch 2: What Moves With Each Arrangement')
box = ('<div style="border:1.4px solid #6c6d6f;border-radius:4px;padding:7px 10px 5px"><h2 style="font-size:14px">All arrangements, side by side</h2>'
       + ul(['<b>1, inside, today&rsquo;s plan:</b> 450 mm (18 in) rough. Panel and drive lack at least 63 mm: drive above the panel or a wider solid wall.',
             '<b>2a, 2b, 2c, outside:</b> 200 mm (8 in) rough, finished 140 mm, 28 mm for fingers against 25 wanted. Panel and drive fit by 33 to 52 mm.',
             '<b>2a against 1, simulated:</b> Phase 1 +4 s (&plusmn;3) for one beer, +18 s (&plusmn;4) for four at once; Phase 2 +6 s (&plusmn;3) and +15 s (&plusmn;8). 2b and 2c not simulated.',
             '<b>2a track, shelf and cable:</b> $24 to $38 more than 1 in Phase 1, $14 to $22 after Phase 2, at track rates on record, not read on a seller page.',
             '<b>2a lounge track:</b> 1.07 m (42 in) from the wall centre, over the pool table area; lights and sprinklers there not known yet. 2b, 2c: 0.16 or 0.27 m nearer the wall.',
             '<b>3:</b> 250 mm, panel and drive do not fit, one train at a time. <b>4b, 5a, 6:</b> 225, 200 and 300 mm; not simulated; 5a not placed on the map; 6 fit within the reading error.',
             '<b>Hatch hardware:</b> priced lines are the same for every arrangement; panel, frame and guides, the only parts sized by the opening, are not priced.'])
       + '</div>')
p4n, k = re.subn(r'<div style="border:1.6px solid #1a7f37.*?</div>(?=</div>)', box, p4, count=1, flags=re.S)
assert k == 1, 'box not found'
p4n = p4n.replace('Costs: 1.15 m and 0.66 m of track at $20.83 to $33.10 per metre, rates on record.', 'Costs: 1.15 m and 0.66 m of track at $20.83 to $33.10 per metre, rates on record. Simulation: optimization study simulator, 30 s stops, 25 December; the night shift found unsafe cases in the map logic since, not repaired yet.')
finish(__file__, p2)
os.makedirs(os.path.join(H, '..', '26-hatch2b'), exist_ok=True)
finish(os.path.join(H, '..', '26-hatch2b', 'page.py'), p4n)
