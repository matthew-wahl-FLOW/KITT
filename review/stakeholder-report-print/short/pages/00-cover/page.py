import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'study', 'mechanisms', 'lib')); from mk import *
body = '''<div style="padding:70px 0 0 40px">
<div style="font-size:84px;line-height:1;color:#0000dd">KITT</div>
<div style="font-size:24px;color:#6c6d6f;margin-top:10px">Kokanee Integrated Transport Team</div>
<div style="font-size:40px;line-height:1.1;margin-top:64px">Stakeholder Report</div>
<div style="font-size:18px;color:#6c6d6f;margin-top:12px;max-width:760px;line-height:1.35">Automated HO (1:87) model railway that delivers cans of beer in the office.
How each mechanism works, layout options by price and beer delivery time, prices with a source, and the decisions required.</div>
<div style="font-size:15px;margin-top:70px;line-height:1.5">27 December 2026<br>
<span style="color:#6c6d6f">Designed, not constructed, except where a page says otherwise. The layout is not chosen.</span></div>
</div>'''
h = page('', '', body, '').replace('<h1></h1>', '').replace('<p class="ld"></p>', '')
h = h.replace('<section class="wide ll">', '<section class="wide ll">' + kit.CSS, 1)
finish(__file__, h)
