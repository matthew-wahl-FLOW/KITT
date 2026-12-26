"""Prices with a source. No total that mixes acquired, quoted, read and estimated money.
Sources: study/layout-study/cost-book/acquired.md lines 3, 16, 100, 144, 181, 189 to 196 (state 25 December);
PR 289 head 5629d2c docs/track-supports/materials-and-prices.md lines 6 to 9, 29, 34, 49, 56, 57, 61, 83 to 99;
PR 290 head a02d73b docs/wall-hatches/materials-and-prices.md lines 4 to 9, 44, 53, 65 to 77, 88, 105, 118 to 122;
PR 282 head 011d1e2 hardware/bdt1/wall_lift_v2/LIFT_BUY_LIST.md lines 3, 80 to 85; bdt1_bench_test_kit/hardware_list.md line 117;
PR 189 head 681375a hardware/bos1/README.md line 28; PR 160 head a6d956c control_board/revH/README.md line 3."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'study', 'mechanisms', 'lib')); from mk import *
heads = ['Item', 'Amount, CAD', 'Basis', 'Not in it']
rows = ['Spent',
        ('paid or on firm order, all items', '$4,921.50', 'invoices and order confirmations, state 25 December', 'final US order with shipping, duty and tax'),
        ('of it, in hand for the layout', '$2,842.96', 'same records: trains, track, servos, switches, fridge parts', 'destroyed, undelivered, tools, parts without use'),
        'Approved, not bought: price recorded when approved',
        ('replacement main computer', '$576.97', 'project record', ''),
        ('turnout controller parts, 5 sets and shared parts', '$950.54', 'project record, partly estimate', ''),
        ('3 occupancy detectors; wheel resistors and glue', '$71.97; $26.30', 'project record', ''),
        ('unloader parts and light towers; second 12 V supply', '$92.30; $27.00', 'project record; the first &ldquo;or more&rdquo;', 'adapter and cord of the supply'),
        'Quoted',
        ('lift control boards (Rev H), 5', 'US$97.19', 'supplier quotation', 'shipping; 10 boards reported ordered, no invoice on record'),
        'Read on shop pages, nothing bought or quoted, no tax',
        ('track supports, Phase 1', '$4,929.26 to $9,219.06', 'support designer, 26 December; back-to-back or deep rails', 'anchors, labour, platform, drilling, scans, sprinkler check'),
        ('track supports, Phase 2, added', '$4,984.36 to $8,845.18', 'same', 'same; Phase 3 not priced'),
        ('wall hatches, both', '$2,659.47 and US$3,288.00', 'hatch designer, 25 December; the currencies are not added', 'panel, frame, guides, drive, clutch, spring, damper, magnet, contact edge, wiring'),
        ('wall lift, priced lines', '$163.45 to $206.94', 'lift designer, 24 December; the higher with a ready-made screw', 'small parts, motor lead, shipping'),
        ('unloader bench test, mechanical', '$48.80', 'lift designer, 21 December', 'loose screws, button, plywood, track')]
left = [('No price with a source yet:', 'fridge, dispenser and its relay box; order station; turnouts and track for any layout option; 24 V supplies; brakes; safety relays; emergency stop buttons; lift cable.'),
        ('Due 26 December 18:00:', 'prices from the lift designer for lifts, unloader, fridge and order station. Not in at 21:45 UTC on 26 December.')]
right = [('No total is printed.', 'In the cost book on record, 82 % of what is still to spend rests on prices nobody has read or been quoted.'),
         ('Approved is not acquired.', 'The amounts in the second group are recorded at approval; nothing in it is bought.')]
body = table(heads, rows, (290, 190, 300, None)) + '<div class="row bb" style="margin-top:9px;gap:28px">' + \
       f'<div style="flex:1">{ul([f"<b>{a}</b> {b}" for a, b in left])}</div><div style="flex:1">{ul([f"<b>{a}</b> {b}" for a, b in right])}</div></div>'
foot = ('Canadian dollars unless marked US$. Track supports and hatches: pull requests 289 and 290; wall lift and unloader: pull request 282; all open, not approved. '
        'Spent and approved amounts: the expense records of the project, state 25 December 2026. Fridge controls ($154.98) are paid; no fridge is bought. Prices checked 26 December, 21:45 UTC.')
h = page('Prices With a Source', '', body, foot).replace('<p class="ld"></p>', '')
h = h.replace('<section class="wide ll">', '<section class="wide ll">' + kit.CSS, 1)
finish(__file__, h)
