import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'study', 'mechanisms', 'lib')); from mk import *
# Sources: draft/chapters/40-communication.html pages 1 and 3 (cables, failure times: design values, not tested);
# 15-overview.html page 2 (what exists, 25 December); 30-power.html (supplies, stops); 47-brewery.html (computer replacement).
s = Lad(960, 268)
bx(s, 0, 8, 170, 62, ['order station', 'card reader, lights', 'screen: KITT LINK'])
bx(s, 0, 96, 170, 62, ['status board', 'lamps, state', 'of the stops'])
bx(s, 262, 40, 200, 92, ['main computer', 'R.O.N.A.L.D.: plans every', 'movement, sends each command,', 'waits for its proof'], INK)
for y in (39, 127):
    s.l(170, y, 262, y if y < 100 else 110, BL, 1.6)
s.t(216, 32, 'USB', 12, BL, 400, 'middle'); s.t(216, 122, 'USB', 12, BL, 400, 'middle')
bx(s, 560, 0, 190, 56, ['command station', '15 V DCC: power and', 'commands on the two rails'])
bx(s, 800, 0, 160, 56, ['trains', 'a decoder per', 'locomotive'])
bx(s, 560, 76, 190, 56, ['turnout huts', 'a controller per turnout:', 'servo, frog, signals, detectors'])
bx(s, 560, 152, 190, 56, ['lifts, fridge, hatches', 'a control board each,', 'relays wired as interlocks'])
s.l(462, 60, 560, 28, BL, 1.6); s.t(510, 36, 'USB', 12, BL, 400, 'middle')
s.l(750, 28, 800, 28, BL, 1.6); s.t(775, 22, 'rails', 12, BL, 400, 'middle')
s.l(462, 104, 560, 104, INK, 1.6); s.t(511, 98, 'network', 12, INK, 400, 'middle'); s.t(511, 120, 'reports only', 12, GR, 400, 'middle')
s.l(462, 124, 560, 180, BL, 1.6); s.t(492, 172, 'lift cable', 12, BL, 400, 'middle')
s.l(655, 56, 655, 76, BL, 1.6, '4 3'); s.t(664, 70, 'turnout orders through the rails', 12, BL)
s.r(0, 224, 960, 40, '#fff', RD, 1.5, 0, '5 4')
s.t(12, 249, '**Emergency stops: own wiring, none of the cables above.** Ten buttons. They open the outputs of the 15 V track supplies and the 24 V machine supplies; 120 V stays on.', 12.5, INK)
heads = ['Link fails', 'What stops', 'What else', 'Within']
rows = [('main computer', 'every train, by the command station', 'a lift stops, or finishes its move under its own interlocks', 'approx. 1 s'),
        ('network cable cut', 'every train', 'track beyond the cut counts as occupied; turnouts stay', 'not set yet'),
        ('commands on the rails', 'every train: the track supply switches off', 'signals show Stop; turnouts stay', '0.1 s'),
        ('lift cable cut', 'the train at that lift, trains at a wall hatch', 'the lift goes to its safe state, which needs the brake', 'approx. 3 s')]
left = [('Command is never proof:', 'a turnout is ordered through the rails and proves its position through the network cable.'),
        ('No access from outside:', 'the main computer accepts no incoming connection. Ordering by phone would need its own design.')]
right = [('Exists:', 'test table with 4 turnouts; order station reader and lights on the bench; loading lift at A, without a brake; 4 locomotives; 2 command stations ordered.'),
         ('Paper only:', 'huts, signals, unloader and wall lift, fridge body, hatches, all emergency stops, network link. Not selected: 24 V supplies, brakes, lift cable.')]
h = ladder_page('System: Parts, Cables and Status', s, heads, rows, (170, 270, 400, None), left, right,
                'Blue: commands and answers on the same cable; black: reports only. Times are design values, not tested. The first main computer and command station were destroyed by 120 V on the test track on 15 December 2026; the replacements are not installed. No hut or lift is connected yet. Status as recorded on 25 December 2026.', gap=6)
finish(__file__, h)
