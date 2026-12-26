"""Page maker for the mechanism pages, in the manner of how-examples/eng-sheet/circuit.py. One page per folder: page.py writes page.html, then page-1.png."""
import io, os, re, subprocess, sys, tempfile, time
L = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, L); sys.dont_write_bytecode = True
import kit
from kit import *
DR = next(d for d in (os.path.join(L, '..', '..', 'report', 'draft'), os.path.join(L, '..', '..', '..', 'draft')) if os.path.exists(os.path.join(d, 'ff.css'))); GNF, GYF, RDF, BLF = '#dfeee3', '#ececef', '#f9e3e7', '#e6e6fb'
class Lad(S):
    """ladder drawing: row() draws one circuit with its contacts and its load"""
    def con(s, x, y, on, c, c2):
        s.l(x, y, x+34, y-(0 if on else 11), c, 2.2); s.c(x, y, 2.4, c, c); s.c(x+34, y, 2.4, c2, c2)
    def box(s, x, y, txt, w, on=1, col=None, h=26, fill=1):
        c = col or (GN if on else GR); f = {GN: GNF, GR: GYF, RD: RDF, BL: BLF}.get(c, '#fff') if fill else '#fff'
        s.r(x, y-h/2, w, h, f, c, 1.5); s.t(x+w/2, y+4.5, txt, 12.5, c, 600, 'middle', 0)
    def row(s, y, name, v, els, end=None, live=1, x0=118, pitch=118, tail=30, up=17, dn=17):
        """els: (label, sub, closed). end: (text, width, 'coil'|'box'). returns x and whether voltage arrives"""
        if name: s.t(x0-118, y-6, name, 13.5, INK, 600); s.t(x0-118, y+10, v, 12, GR)
        x, c = x0, GN if live else GR; g = (pitch-34)/2
        for lab, sub, on in els:
            c2 = c if on else GR
            s.l(x, y, x+g, y, c, 2); s.con(x+g, y, on, c, c2); s.l(x+g+34, y, x+pitch, y, c2, 2)
            s.t(x+pitch/2, y-up, lab, 12.5, INK, 600, 'middle')
            if sub: s.t(x+pitch/2, y+dn, sub, 12, GR, 400, 'middle')
            x += pitch; c = c2
        s.l(x, y, x+tail, y, c, 2); x += tail
        if end: s.box(x, y, end[0], end[1], c == GN, fill=end[2] == 'box'); x += end[1]
        return x, c
    def note(s, x, y, lines, dy=15): s.tt(x, y, lines, 12.5, dy=dy)
    def node(s, x, y, w, h, head, lines=(), col=GR, dash='', fill='#fff', dy=14, hz=12.5):
        """box with a heading and lines, left aligned"""
        s.r(x, y, w, h, fill, col, 1.5, 0, dash); s.t(x+8, y+16, head, hz, INK, 600, 'start', 0)
        for i, l in enumerate(lines): s.t(x+8, y+16+dy*(i+1)+1, l, 12, GR if not l.startswith('!') else INK, 400, 'start', 0) if not l.startswith('!') else s.t(x+8, y+16+dy*(i+1)+1, l[1:], 12, INK, 400, 'start', 0)
def bx(s, x, y, w, h, ls, col=GR, f='#fff', dash=''):
    s.r(x, y, w, h, f, col, 1.5, 0, dash)
    for i, l in enumerate(ls): s.t(x+w/2, y+h/2+4.5+(i-(len(ls)-1)/2)*14.5, l, 12.5 if i == 0 else 12, INK if i == 0 else GR, 600 if i == 0 else 400, 'middle', 0)
def chain(s, y, h, boxes, dash=''):
    """boxes: (x, w, lines[, colour]) joined by arrows"""
    for i, b in enumerate(boxes):
        bx(s, b[0], y, b[1], h, b[2], *(b[3:4]))
        if i: q = boxes[i-1]; s.l(q[0]+q[1], y+h/2, b[0]-6, y+h/2, BL, 1.6, dash); s.ar(b[0]-7, y+h/2, b[0]-1, y+h/2, BL, 1.6)
def ladder_page(title, svg, heads, rows, widths, left, right, foot, gap=8, extra=''):
    ub = lambda q: ul([f'<b>{a}</b> {b}' for a, b in q])
    body = svg.html() + extra + f'<div style="margin-top:{gap}px">{table(heads, rows, widths)}</div><div class="row bb" style="margin-top:9px;gap:28px"><div style="flex:1">{ub(left)}</div><div style="flex:1">{ub(right)}</div></div>'
    h = page(title, '', body, foot).replace('<p class="ld"></p>', '')
    return h.replace('<section class="wide ll">', '<section class="wide ll">' + kit.CSS.replace('</style>', '.ll svg{overflow:visible}.ll svg svg{overflow:hidden}</style>'), 1)
JS = '''<script>document.fonts.ready.then(()=>{let o=[],R=e=>e.getBoundingClientRect(),ft=R(document.querySelector('.ft')),bb=document.querySelector('.bb');
if(bb)o.push('room below bullets '+Math.round(ft.top-R(bb).bottom)+' px');
document.querySelectorAll('svg').forEach(v=>{let q=[...v.querySelectorAll('text')].map(t=>[t.textContent,R(t)]),b=R(v);
q.forEach(([t,r],i)=>{if(r.left<b.left-1||r.right>b.right+1||r.top<b.top-6||r.bottom>b.bottom+2)o.push('OUT '+t);
q.slice(i+1).forEach(([u,w])=>{let dx=Math.min(r.right,w.right)-Math.max(r.left,w.left),dy=Math.min(r.bottom,w.bottom)-Math.max(r.top,w.top);if(dx>1&&dy>4.5)o.push('OVERLAP '+t+' / '+u)})});
v.querySelectorAll('rect').forEach(k=>{if((k.getAttribute('stroke')||'none')=='none'||k.closest('defs'))return;let w=R(k);q.forEach(([t,r])=>{let dx=Math.min(r.right,w.right)-Math.max(r.left,w.left),dy=Math.min(r.bottom,w.bottom)-Math.max(r.top,w.top);if(dx>1&&dy>4&&(r.left<w.left-1||r.right>w.right+1||r.top<w.top-3||r.bottom>w.bottom+3))o.push('EDGE '+t)})})});
document.querySelectorAll('td').forEach(t=>{if(t.scrollWidth>t.clientWidth+1)o.push('WIDE '+t.textContent)});
let d=document.createElement('pre');d.id='rep';d.textContent=o.join('\\n');d.style.display='none';document.body.append(d)})</script>'''
BAD = r"\b(we|our|ours|us|you|your|electrician|district|cupboard|RONALD|honour|tires?|center|color|meter\b(?= long)|labeled|gray)\b|[!—–]"
def finish(file, h, shot=1):
    h = re.sub(r'(\d) (s|ms|min|mm|m|V|A|mA|N|Nm|W|kg|%|ohm|kohm|mph)(?=[\s,.;:)<])', '\\1\u00a0\\2', h)
    d = os.path.dirname(os.path.abspath(file)); out = os.path.join(d, 'page.html'); io.open(out, 'w', encoding='utf-8', newline='\n').write(h)
    plain = re.sub(r'<[^>]+>', ' ', re.sub(r'<style>.*?</style>', '', h, flags=re.S)); sys.stdout.reconfigure(encoding='utf-8')
    for m in re.finditer(BAD, plain, re.I): print('WORD', plain[max(0, m.start()-30):m.end()+20].replace('\n', ' '))
    if not shot: return
    css = io.open(os.path.join(DR, 'ff.css'), encoding='utf-8').read() + re.search(r"CSS = '''(.*?)'''", io.open(os.path.join(DR, '..', 'build.py'), encoding='utf-8').read(), re.S)[1]
    t = os.path.join(d, '_p.html'); io.open(t, 'w', encoding='utf-8').write(f'<!DOCTYPE html><meta charset="utf-8"><style>{css}</style><body style="margin:0"><div style="width:1056px;height:816px;padding:67px 48px 48px;background:#fff;box-sizing:border-box">{h}</div>{JS}')
    E = [r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', '--headless=new', '--no-first-run', '--disable-gpu', '--hide-scrollbars', '--virtual-time-budget=9000', '--force-device-scale-factor=1.8', '--window-size=1056,816', '--user-data-dir=' + os.path.join(tempfile.gettempdir(), f'kitt-mech-{os.getpid()}')]
    url = 'file:///' + t.replace('\\', '/'); png = os.path.join(d, 'page-1.png')
    try:
        r = subprocess.run(E + ['--dump-dom', url], capture_output=True, timeout=40).stdout.decode('utf-8', 'replace'); m = re.search(r'<pre id="rep"[^>]*>(.*?)</pre>', r, re.S); print(m[1] if m else 'no report')
    except subprocess.TimeoutExpired: print('report timed out')
    t0 = time.time(); p = subprocess.Popen(E + ['--screenshot=' + png, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while time.time()-t0 < 45 and p.poll() is None and not (os.path.exists(png) and os.path.getmtime(png) > t0 and os.path.getsize(png) > 9999): time.sleep(.5)
    time.sleep(1)
    if p.poll() is None: subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
    os.remove(t); print('drawn' if os.path.exists(png) and os.path.getmtime(png) > t0-1 else 'NOT DRAWN')
