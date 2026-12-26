"""Values not settled. Sources: the contradiction check of 26 December (both sources for each, second check on the safety ones),
study/mechanisms/DONE.md, HANDOVER.md section 4 (fridge), decisions.md D-385, D-386, D-722, D-795, D-511."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'study', 'mechanisms', 'lib')); from mk import *
heads = ['Value', 'Used in this report', 'What is open', 'Settled by']
rows = ['Safety',
        ('free space, open unloader plate to train outline', '3.0 mm at the finger', 'switch travel and run-on use all of it or more; 5 mm wanted. 8.6 and 11.9 mm are to the plate edges', 'lift designer, then bench test'),
        ('track trip current', 'not settled', '3.0 A or 2.0 A; locomotive and switch-on currents never measured', 'owners, after measurement'),
        ('cut time, car past its mark to dead rails', 'up to 70 ms', 'sum of relay times; a 20 to 40 ms figure in one design file has no derivation; not measured', 'bench test'),
        ('release time of the rail relays', '10 to 50 ms', 'coil diode and zener slow the release; 10 ms holds only without them', 'bench test'),
        ('hatch panel overlap past its switches', '75 mm', 'estimate; may be short for a locomotive that rolls on without track power', 'hatch designer'),
        ('HOME switch of the unloader', 'opens within 1.0 mm', 'the test procedure accepts up to 4.5 mm: a finger 1.5 mm inside the outline', 'lift designer'),
        'Size and fit',
        ('longest train, FREIGHT-01', '5.1 m', 'estimated from 0.235 m per car, not measured. The simulations use 5.95 m: the map draws every vehicle 16 % longer to be visible, and the simulator took the drawn lengths', 'owners: measure the coupled train'),
        ('fridge at A', 'box 285 mm wide', 'about 248 mm free, by estimate', 'measured on site after the meeting'),
        ('turnout spring force', '0.31 N, one user report', 'the switches in hand need up to 0.49 N', 'bench test'),
        ('track lengths and positions', 'scaled from the layout map', '&plusmn;15 %; nothing measured on site', 'site survey'),
        'Detection',
        ('wheel resistors', '3.3 kohm, four per car', 'decided by the owners; an older draft with 10 kohm is withdrawn', 'settled'),
        ('feeder turns through the train detector', 'not settled', 'one turn: two axles give 9.1 mA against an 8 mA threshold', 'bench test')]
left = [('Simulated beer delivery times', 'are provisional: 12 unsafe cases in the map logic and 3 in the train planner, found by the night shift, are not repaired.'),
        ('Bench tests', 'need power on the test track, which stays off until the conditions for re-energizing are met.')]
right = [('Prices', 'are on Prices With a Source; anything not listed there has no price yet.'),
         ('Decisions', 'that depend on these values are on Decisions Required.')]
body = table(heads, rows, (250, 180, None, 200)) + '<div class="row bb" style="margin-top:9px;gap:28px">' + \
       f'<div style="flex:1">{ul([f"<b>{a}</b> {b}" for a, b in left])}</div><div style="flex:1">{ul([f"<b>{a}</b> {b}" for a, b in right])}</div></div>'
h = page('Values Not Settled', '', body, 'Each value was checked against every file that prints it; where two files disagreed, the newer design file of the person responsible for that part, or a decision of the owners, was taken. State 26 December 2026.').replace('<p class="ld"></p>', '')
h = h.replace('<section class="wide ll">', '<section class="wide ll">' + kit.CSS, 1)
finish(__file__, h)
