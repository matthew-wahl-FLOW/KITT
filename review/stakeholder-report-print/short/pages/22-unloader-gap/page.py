"""Unloader at B: free space between an open plate and the train outline.
Sources: PR 282 head 011d1e2 (lift designer, files committed 2026-12-25 05:45 UTC): hardware/bdt1/pusher_test_p3/README.md
line 366 (check 13: room plate 3.00, wall plate 3.00), line 367 (check 14: HOME opens by 1.0 mm past HOME, 2.00 mm left),
line 309 (plate tips 31.1 and 34.4 mm from the track centre); lifter_model_p3.py lines 204, 205 (finger tip 25.5 mm, at 17.0 mm);
SEQUENCE.md line 52 (plates close at 20 mm/s; HOME switch accepted if it opens within 4.5 mm).
Design allowance: study/lift-design/lift-and-hatch-design.md lines 55, 273 (switch lets go within 2 mm; run-on about 3 mm, 0.1 s at 30 mm/s, estimate).
Train outline 45 x 80 mm: D-511 (decisions.md line 308), to be measured."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'study', 'mechanisms', 'lib')); from mk import *
s = S(960, 380)
k = 4.0; cx = 250; rail = 352            # 4 px per mm, end view
X = lambda mm: cx + mm * k; Y = lambda mm: rail - mm * k
s.l(X(-60), rail, X(60), rail, INK, 2); s.l(cx, Y(-4), cx, Y(82), GR, 1, '6 4'); s.t(cx, rail + 20, 'track centre', 12, GR, 400, 'middle')
s.r(X(-22.5), Y(80), 45 * k, 80 * k, '#fff', RD, 1.5, 0, '6 4'); s.t(cx, Y(80) - 8, 'train outline 45 x 80 mm', 12.5, RD, 600, 'middle')
for side, tip, nm in ((-1, 31.1, 'wall plate'), (1, 34.4, 'room plate')):
    xe = X(side * tip); xo = X(side * (tip + 9))
    s.r(min(xe, xo), Y(48), abs(xo - xe), 30 * k, BLF, BL, 1.5)
    xf = X(side * 25.5); s.r(min(xf, xe), Y(17) - 5, abs(xe - xf), 10, BL, BL, 1)
    s.t((xe + xo) / 2, Y(48) - 22, nm, 12.5, BL, 600, 'middle'); s.t((xe + xo) / 2, Y(48) - 8, 'open, at HOME', 12, GR, 400, 'middle')
s.dim(X(-31.1), Y(68), X(-22.5), Y(68), '8.6 mm to the edge', X(-31.1) - 6, Y(68) + 4, 'end', GR, 12)
s.dim(X(22.5), Y(68), X(34.4), Y(68), '11.9 mm to the edge', X(34.4) + 6, Y(68) + 4, 'start', GR, 12)
s.dim(X(22.5), Y(8), X(25.5), Y(8), '', c=RD); s.lead(X(24), Y(8) + 3, X(42), Y(-2), RD)
s.t(X(43), Y(-2) + 4, '3.0 mm to the finger:', 12.5, RD, 600); s.t(X(43), Y(-2) + 19, 'the smallest gap', 12.5, RD, 600)
ox, q = 760, 20
s.t(560, 22, 'Plate travel toward the train before it stops', 13.5, INK, 600)
s.t(560, 38, 'the switch still reads open, then the motor runs on', 12, GR)
s.t(ox - 4, 64, 'finger at HOME', 12, BL, 400, 'end'); s.t(ox + 3.0 * q + 4, 64, 'train outline', 12, RD, 400, 'start')
cases = [('design allowance', 2.0, 3.0, 'switch 2 mm, run-on 3 mm at 30 mm/s'),
         ("lift designer's model", 1.0, 2.0, 'switch 1.0 mm, run-on 2.0 mm at 20 mm/s'),
         ("lift designer's test limit", 4.5, 2.0, 'switch may open as late as 4.5 mm')]
for i, (nm, sw, ro, sub) in enumerate(cases):
    y = 84 + i * 92; left = 3.0 - sw - ro
    s.t(ox - 12, y + 9, nm, 12.5, INK, 600, 'end'); s.t(ox - 12, y + 25, sub, 12, GR, 400, 'end')
    s.r(ox, y, sw * q, 22, BLF, BL, 1.2); s.t(ox + sw * q / 2, y + 15.5, f'{sw:.1f}', 12, BL, 600, 'middle', 0)
    s.r(ox + sw * q, y, ro * q, 22, '#ececef', GR, 1.2); s.t(ox + (sw + ro / 2) * q, y + 15.5, f'{ro:.1f}', 12, INK, 600, 'middle', 0)
    s.l(ox, y - 8, ox, y + 30, BL, 1.5); s.l(ox + 3.0 * q, y - 8, ox + 3.0 * q, y + 30, RD, 1.5, '4 3')
    s.t(ox, y + 46, ('%.1f mm left' % left) if left >= 0 else ('%.1f mm inside the outline' % -left), 12.5, RD, 600)
heads = ['', 'Design allowance', "Lift designer's model", "Lift designer's test limit"]
rows = [('Gap at HOME, finger to outline', '3.0 mm', '3.0 mm', '3.0 mm'),
        ('Travel before the HOME switch lets go', '2.0 mm', '1.0 mm', 'up to 4.5 mm'),
        ('Run-on after the cut, 0.1 s', '3.0 mm (30 mm/s)', '2.0 mm (20 mm/s)', '2.0 mm (20 mm/s)'),
        ('Left after switch travel and run-on', '-2.0 mm', '0.0 mm', '-3.5 mm')]
left = [('8.6 and 11.9 mm', 'are the gaps to the lifting edges. The fingers stand 5.6 and 8.9 mm further in; the earlier "3.6 mm left" was worked from the edge.'),
        ('Run-on time 0.1 s', 'is an estimate; nothing is measured. The bench test measures what is left.')]
right = [('Settled by the lift designer:', 'finger position at HOME, where the HOME switch opens, plate speed. Then the bench test.'),
         ('Rule in force:', 'open means plates clear of the largest car outline, proven by a switch. The outline itself, 45 x 80 mm, is to be measured.')]
h = ladder_page('Unloader at B: Free Space Beside an Open Plate', s, heads, rows, (300, 200, 220, None), left, right,
                "Figures from the lift designer's model of the unloader (pull request 282, open, 25 December 2026) and the lift and hatch design. End view: horizontal distances to scale, plate heights schematic. Designed, not fitted; nothing measured.", gap=4)
finish(__file__, h)
