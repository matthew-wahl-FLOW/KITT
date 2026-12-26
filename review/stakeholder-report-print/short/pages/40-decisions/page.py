"""Decisions Required, two pages. Source: draft/chapters/78-open-questions.html (35 items, 25 December), with the items decided
since left out (early departure at A: D-804, D-811; barrier arms: D-758; holding without power is the rule: D-540, D-754),
item 7 narrowed (hatch motors D-795, walls not fire-rated D-792), hatch 2 added (D-819), the track trip current added
(no decision on record), right of way figures from docs/traffic-planner.md on main lines 153 to 170.
Writes page.html here and ../41-decisions2/page.html."""
import os, sys
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(H, '..', '..', '..', 'study', 'mechanisms', 'lib')); from mk import *
heads = ['', 'Decision', 'Options', 'Needed before']
W = (26, 210, None, 170)
A = ['Layout and walls',
     ('1', 'Track pieces 1 to 8', 'each in or out; price not known yet, beer delivery time on Layout Options', 'rail cuts, Phase 1 track'),
     ('2', 'Track arrangement at hatch 2', '1, 2a, 2b, 2c, 3, 4b, 5a or 6; see Hatch 2 pages', 'south wall framed'),
     ('3', 'Hatch state when power is lost', 'spring opens: hand freed, track clear, privacy ends at every power cut or master stop; or stays shut: privacy kept, a hand can be held, track blocked', 'Phase 1 design'),
     ('4', 'Reversing sections', 'two sections, wellness room and Port Line, counter-clockwise trains back up; or add the short legs (pieces 5, 6) so every train turns forward; or cut the rails only', 'Phase 1 track'),
     ('5', 'Ceiling material test and shelving calculation', 'who orders the test of the textured ceiling; who calculates and who checks the shelving', 'any drilling'),
     ('6', 'Track above window desk chairs and private offices', 'not permitted; or permitted with a raised edge that holds a derailed train', 'Phase 3 design'),
     'Safety',
     ('7', 'Reset of the track emergency stop', 'latching stop of the 15 V outputs and a project program, no restart after a short circuit (recommended); stock program, power returns by itself after a short circuit; cut the feed only, trains resume at their last speed', 'first train run'),
     ('8', 'Track trip current', '3.0 A: two trains in a reversing section; 2.0 A: keeps the 1 V loss with hatch and lift contacts in the line. Needs measured locomotive and inrush currents', 'first train run'),
     ('9', 'Track dead at the unloader while it is in the train&rsquo;s path', 'yes, by switches, emergency stop and controller (recommended); the same with a bypass at B, 2.7 m (9 ft); no, software holds the train', 'lift B built'),
     ('10', 'Track switched off by the stops', 'yes: a hatch stop kills all track, a stop at A or B the track there (recommended); or only the machine stops', 'stop wiring'),
     ('11', 'Turnout huts in the master stop', 'no: huts keep reporting, a faulty hut could move a turnout (recommended); yes: every motor stops, positions are lost', 'stop wiring'),
     ('12', 'Locomotives that roll on without track power', 'not permitted until their run-on is tested (recommended); permitted', 'trains at a lift or hatch'),
     ('13', 'Stopping a train at the lifts', 'four light beams per lift, 1.0 m (39 in) of switched track each side of A, guard beams at B (recommended if it fits at A); two beams, one direction only', 'lifts A and B built'),
     ('14', 'Hand protection at the top of the loading lift', 'fixed hood (recommended); light beam with its own circuit', 'unattended operation at A'),
     ('15', 'Tests before unattended operation', 'all eight proposed tests, signed by the owners (recommended); a shorter list', 'unattended operation')]
B = ['Power and control',
     ('16', 'Control enclosure location', 'print area; pool table room; arrival area; wellness room by the door, needs a master stop outside it (recommended for Phase 1); lounge side of that wall', 'any long cable'),
     ('17', 'KITT LINK screen location', 'wall facing the arrival (recommended), keyboard in sight of lift B; wellness room wall, lounge side; floor stand', 'any long cable'),
     ('18', 'Ground-fault protection shared with the fridge', 'one receptacle for all; a separate one for the fridge (recommended)', 'full layout power'),
     ('19', '24 V supplies for the machines', 'one supply and fuse pair per machine (recommended); one common supply', 'lift wiring'),
     ('20', 'Controllers at the turnouts', 'one hut per turnout (recommended); one per two turnouts, up to 3 m apart; smaller boards', 'hut purchase'),
     ('21', 'Tag readers and their cables', 'one per block, 17 (recommended); two per block, about 35. Cable below the shelf (recommended) or on top', 'hut design, shelves'),
     ('22', 'Cable to the lifts', 'one shared network cable, interface board not selected (recommended); USB to each lift, about 5 m limit', 'lift wiring'),
     'Equipment and operation',
     ('23', 'Fridge', 'small complete commercial fridge (recommended, after size and wall checks); cooling unit taken from another fridge', 'lift A placed'),
     ('24', 'Brake at the wall lift', 'keep it; or omit it after a fixed tray, a drop test with power removed and a hand-lift test', 'brake selection'),
     ('25', 'Cancelled orders', 'cancel until the can is on the train (recommended); return the can to the fridge, not designed', 'lift programs'),
     ('26', 'Seven right-of-way rules that hold a beer back', 'change the first four, each tested: with a loaded train waiting at D, beer minutes middle, 90 %, worst go from 2.2, 6.7, 9.5 to 2.0, 2.2, 2.2; or keep them', 'dispatcher in use'),
     ('27', 'Beer car ahead of its locomotive', 'permitted after each locomotive passes a reversing test (recommended); not permitted', 'first delivery'),
     ('28', 'Freight locomotives', 'both in front, the train turns round; one at each end; both at one end, cars pushed one way', 'Phase 1 track'),
     ('29', 'Beer at C, Creston, Nelson; bypass at B; loaded train waiting at D', 'none now, review after Phase 1; each needs lifts, turnouts or a way back for an unordered can', 'Phase 2 and 3 design'),
     ('30', 'Budget, parts on hold, passenger train', 'no total is known; decide Phase 1 once its prices are in; Phase 1 parts only; one long car as a test first', 'next order'),
     ('31', 'Operator call-out after a stop', 'lamps, sounder, screen and a Teams message (recommended); the same by text modem; lamps and screen only', 'unattended operation')]
foot = 'Decided and left out: train leaves the loading lift early; barrier arms in Phase 1; hatches motorized; walls not fire-rated; every machine holds its load without power.'
p1 = page('Decisions Required: Layout, Walls and Safety', '', table(heads, A, W), foot).replace('<p class="ld"></p>', '')
p2 = page('Decisions Required: Power, Equipment and Operation', '', table(heads, B, W), 'Recommended: from the design notes; the owners decide. Right-of-way figures: the train planner of the control program, simulated, one order at a time, four trains, layout as drawn. Minor items (lift locations, waiting-can time limits, wired keyboard and similar) proceed unless an owner objects.').replace('<p class="ld"></p>', '')
add = lambda h: h.replace('<section class="wide ll">', '<section class="wide ll">' + kit.CSS, 1)
finish(__file__, add(p1))
os.makedirs(os.path.join(H, '..', '41-decisions2'), exist_ok=True)
finish(os.path.join(H, '..', '41-decisions2', 'page.py'), add(p2))
