"""The fridge drawn in mm from the designer's front view (box 285 x 1018; read by new-pages/22-fridge_draw.py)."""
import math
from kit import *
X = lambda p: (p - 150)*.4612
Y1 = lambda p: 172.6 + p*.4595
Y2 = lambda p: 560.4 + p*.4595
CANS = [(X(x), Y1(y)) for x, y in [(349,69),(491,90),(631,127),(550,246),(406,258),(285,337),(402,421),(546,431),(566,574),(423,595),(285,635),(367,753),(511,765),(630,845)]]
CANS += [(X(x), Y2(y)) for x, y in [(512,95),(367,108),(351,251),(494,270),(630,317),(543,431),(398,441),(285,530),(409,603),(553,619)]]
LEFT = [(Y1(72),Y1(150)),(Y1(409),Y1(487)),(Y1(746),Y1(824)),(Y2(254),Y2(331)),(Y2(591),Y2(668))]
RIGHT = [(Y1(240),Y1(318)),(Y1(578),Y1(655)),(Y2(86),Y2(161)),(Y2(423),Y2(500))]
BX, BY = 205.7, 913.3; PALE, FOAM, AIR = '#fdebc8', '#dfe0e4', '#eef6fd'
def can(x, y, hot=0): return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="32.3" fill="{AM if hot else PALE}" stroke="{AMD}" stroke-width="1.6"/>'
def barrel(ang):
    px, r, R = 16., 34., 38.; x = (R*R - r*r + px*px)/(2*px); h = math.sqrt(R*R - x*x)
    return f'<g transform="translate({BX} {BY}) rotate({ang})"><path d="M{x:.2f} {-h:.2f}A{R} {R} 0 1 0 {x:.2f} {h:.2f}A{r} {r} 0 0 1 {x:.2f} {-h:.2f}Z" fill="#5b5e68" stroke="{INK}"/></g><path d="M{BX-6} {BY}h12M{BX} {BY-6}v12" stroke="{INK}" stroke-width="1.3"/>'
def flap(deg):
    t = math.radians(deg); return f'<path d="M247.6 878.8L{247.6+75*math.sin(t):.1f} {878.8+75*math.cos(t):.1f}" stroke="{GN}" stroke-width="5" stroke-linecap="round"/><circle cx="247.6" cy="878.8" r="3" fill="{INK}"/>'
def scene(cs, ang, fl, shaft=1):
    s = f'<rect x="0" y="0" width="285" height="1018" fill="{FOAM}" stroke="{GR}" stroke-width="2.5"/><rect x="30" y="55" width="225" height="918" fill="{AIR}" stroke="{GR}"/><rect x="253" y="879" width="33.5" height="77" fill="{AIR}"/>'
    if shaft: s += f'<path d="M297 -170V811M297 957V1050" stroke="{GR}" stroke-width="5"/><path d="M405 -170V1050" stroke="{GR}" stroke-width="3"/>'
    for k, r in LEFT: s += f'<path d="M30 {k:.1f}L92 {r+1:.1f}L30 {r:.1f}Z" fill="{INK}"/><path d="M30 {r:.1f}L{175 if r < 860 else 170} {r+8.5:.1f}" stroke="{INK}" stroke-width="4"/>'
    for k, r in RIGHT: s += f'<path d="M255 {k:.1f}L193 {r+1:.1f}L255 {r:.1f}Z" fill="{INK}"/><path d="M255 {r:.1f}L109 {r+8.6:.1f}" stroke="{INK}" stroke-width="4"/>'
    s += '<rect x="238.5" y="791" width="16.5" height="88" fill="#9a9ca3"/>' + barrel(ang) + ''.join(can(*c) for c in cs)
    return s + f'<path d="M222.3 950L300 956.4" stroke="{INK}" stroke-width="4"/>' + (f'<path d="M303 957L351 960L397 957V886H402V965H303Z" fill="{GR}"/>' if shaft else '') + fl
