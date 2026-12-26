import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,310); P=102; Y=[23,73,123,173,227,281]
s.row(Y[0],'Safety relay SR1','24 V, two channels',[('OPEN-A','channel 1',1),('OPEN-B','channel 2',1)],('SR1',46,'coil'),pitch=P)
s.row(Y[1],'Coils K4a, K4b','24 V, a line each',[('SR1','hatch 1',1),('SR2','hatch 2',1),('close request *','opens first',1)],('K4a, K4b',74,'coil'),pitch=P)
s.row(Y[2],'Rails of the loop','15 V DCC, both rails',[('K4a','working',1),('K4b','working',1)],('rails: live',92,'box'),pitch=P)
s.row(Y[3],'Track stop SR-T','24 V, two channels',[('K4a','channel 1',1),('K4b','channel 2',1)],('all track on',92,'box'),pitch=P)
s.row(Y[4],'Holding magnet','24 V',[('hatch stop','both poles',1),('OPEN button','opens',1),('K-MAG','may close',0)],('magnet: off',84,'box'),pitch=P)
s.row(Y[5],'Panel motor *','24 V',[('hatch stop','both poles',1),('K4, SR-T','at rest for 1.5 s',0),('curtains, edge','both faces clear',1),('close timer','6.6 or 10.4 s',0),('motor board','steps',0)],('motor: off',80,'box'),pitch=P)
# panel, seen from the room, not to scale
x0,y0=572,34; s.t(560,12,'Panel, seen from the room, not to scale',12.5,INK,600)
s.r(x0-12,y0-6,388,92,'none',GR,1.4)
s.r(x0+206,y0+4,122,72,'#fff',INK,1.2,0,'5 3'); s.t(x0+267,y0+32,'wall opening',12,INK,400,'middle'); 
for q in (258,276): s.r(x0+q-2,y0+58,4,8,GN)
s.t(x0+267,y0+50,'track',12,GN,400,'middle')
s.r(x0+44,y0+4,106,72,'#d9dade',INK,1.4); s.t(x0+97,y0+36,'panel, open',12.5,INK,600,'middle',0); s.t(x0+97,y0+52,'0.21 to 0.33 kg',12,GR,400,'middle',0)
s.p(f'M{x0-12} {y0+40}h6l4 -7l7 14l7 -14l7 14l7 -14l4 7h14',INK,1.6); s.t(x0-10,y0+66,'spring',12,INK)
s.ar(x0+152,y0+20,x0+200,y0+20,BL,1.8); s.t(x0+178,y0+14,'motor',12,BL,400,'middle'); s.dim(x0+151,y0+62,x0+205,y0+62,'75 mm',ty=y0+56,z=12)
s.r(x0+330,y0+24,14,26,'#fff',INK,1.4); s.t(x0+337,y0+66,'magnet,',12,INK,400,'middle') if 0 else None
s.t(x0+350,y0+42,'M',12.5,INK,600)
s.tt(560,142,['Motor only pulls shut, through a slip clutch of 20 N.','Spring, 10 N, always pulls open. Magnet M holds with 22 N at','the hard stop. OPEN-A and OPEN-B close only with the panel','fully back; two switches, two actuators.'],12.5,dy=15,head=0)
heads=['','Open, trains run','Close request','1.5 s later','At the hard stop','OPEN, stop, no power','RESET 1, RESET T']
rows=[('OPEN-A, OPEN-B','closed','closed','open: panel moves','open','closed once fully back','closed'),
('SR1; K4a, K4b','in; in','in; out','out; out','out; out','out; out','in; in'),
('Track','live','dead in 0.2 s','dead','dead','dead','live, speeds at 0'),
('Motor','no supply','waits','pulls, 50 mm/s at most','off','off','no supply'),
('Magnet','off','fed','fed','holds, driver off','lets go','off'),
('Panel','spring holds it back','stands','75 mm, then the opening','shut','spring, 100 mm/s at most','back')]
left=[('Power fails at any point:','magnet and motor lose it together. The spring pulls 9 N or more, guides, motor and switches resist with 5.5 N: panel opens, track stays dead.'),
('Hand or car in the way:','curtain or contact edge cuts the motor and latches it off until RESET. The spring takes the panel back. The clutch limits the push to 20 N.'),
('Shut, magnet fed:','a push of 17 N opens it from either side.'),
('K4a or K4b welded, or one OPEN switch stuck:','the other one cuts. RESET 1 and 2 are refused; a stuck switch shows at the next closing.')]
right=[('Not covered: panel pulled shut by a fast hand.','At 1 m/s it needs 75 ms for the 75 mm; a train rolls on for about 1 s after the cut.'),
('Not covered: clutch seized.','The motor could push with about 40 N until the contact edge acts.'),
('Not drawn yet: * motor circuit and close request.','They are requirements to the wiring. A light curtain small enough is not found.'),
('Not decided:','all track dead while a hatch is shut; how the panel passes the rails; opening and drive at hatch 2.')]
h=ladder_page('Wall Hatch: How It Closes, and How It Opens without Power',s,heads,rows,(110,132,110,162,126,166,None),left,right,'Drawn with both hatches open; green has voltage. K4a, K4b: one pair for both hatches, with their third contacts in the track stop. Close timer: 6.6 s at hatch 1, 10.4 s at hatch 2 for today’s sizes. Forces, masses and speeds are assumed values, none measured; mechanics to be confirmed by their designer. Locomotives with stored power stay barred until their run-on is measured. Proposed, not constructed.',gap=4)
finish(__file__,h)
