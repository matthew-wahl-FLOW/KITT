import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
H=364; s=Lad(960,H)
LX=dict(st=116,pc=262,fr=392,li=494,cs=622,zo=752,un=850,wl=930); N=dict(st='order station',pc='main computer',fr='fridge',li='loading lift',cs='command station',zo='controller A, B',un='unloader',wl='wall lift')
for k,x in LX.items(): s.l(x,16,x,H-2,LG,1.4); s.t(x,11,N[k],12.5,INK,600,'middle')
s.t(0,11,'Time',12.5,INK,600)
y=34; dy=17
def m(t,a,b,txt,wire=0,at=None):
    global y
    c=GN if wire else BL; x1,x2=LX[a],LX[b]; d=1 if x2>x1 else -1
    s.t(0,y+1,t,12,GR); s.l(x1,y,x2-d*6,y,c,1.5); s.ar(x2-d*7,y,x2-d*1,y,c,1.5); s.c(x1,y,2.2,c,c)
    X=at if at else (x1+8 if d>0 else x2+12); s.t(X,y-4,txt,12); y+=dy
m('','st','pc','TAP 12 04A1B2C3',at=128); m('4 s at most','pc','st','OK, QUEUED or NO 12',at=128)
m('T - 80 s','pc','fr','CAN 12'); m('T - 70 s','li','pc','CAN ON CART, 1 s steady'); m('','pc','li','WAIT 12: rise to the waiting place'); m('T - 49 s','li','pc','AT WAIT: brake proven, asleep')
m('T - 36 s','pc','cs','RELEASE A, speed orders'); y-=dy; m('','cs','zo','over the rails'); m('T','zo','pc','tag and beams: car at its mark, report ten times a second')
m('','pc','cs','speed 0, HOLD A, three times'); m('T + 2 s','zo','li','contact “car in place”',1); m('','pc','li','GO 12'); m('T + 14 s','li','pc','LOADED, then AT WAIT, DONE')
m('T + 20 s','pc','cs','RELEASE A, train to B; there HOLD B as at A'); m('B + 2 s','zo','un','car in place',1,at=764)
m('','pc','un','GO 12'); m('B + 20 s','wl','pc','can arrived: lever and beam'); m('B + 28 s','un','pc','DONE: both plates open')
m('','pc','cs','RELEASE B, train leaves'); m('','pc','wl','go down'); m('','st','pc','TAKEN, typed at the screen beside it',at=128) if 0 else None
s.t(0,y+1,'can taken',12,GR); s.t(128,y-3,'DONE 12',12); s.l(LX['pc'],y,LX['st']+6,y,BL,1.5); s.ar(LX['st']+7,y,LX['st']+1,y,BL,1.5); s.c(LX['pc'],y,2.2,BL,BL); s.t(LX['pc']+12,y+1,'recipient types TAKEN at the screen; order closed on disk',12,GR)
heads=['','Tapped','Accepted','Can on the cart','Can on the car','On the way','On the wall lift','Taken']
rows=[('Order 12 known to','station only','main computer','fridge, lift','lift','main computer','unloader, wall lift','closed'),
('Can proven by','no can yet','count of the fridge','switch on the cart','beam “can on train”','nothing','lever and beam','tray sensor'),
('If the next message is missing','two red flashes, order forgotten','order waits','30 s: held, no second can','train held on dead rails','35 s after the arm beam: rails off','rails at B stay dead','order stays open')]
left=[('GO at the wrong time:','the lift rises to the stop line at most. Rail relays and the contact “car in place” decide, not the message.'),
('Old or repeated order:','each board obeys only the number it was given the can for. A stop deletes it.'),
('Lift cable cut:','no GO, no DONE, train held.'),
('Main computer restarts:','the queue is read back from disk. Place of trains and cans must be confirmed by an operator.')]
right=[('Not covered: can lost between A and B.','It is noticed only when the car arrives at B empty; then all trains stop.'),
('Not covered: order cancelled with the can on its way.','The return to the fridge is not designed.'),
('Not settled: ring of lights.','Its green ends by itself after 2 min. The simulation gives 2.1 min for a typical beer in Phase 1.'),
('Not written:','the program that receives a tap; order numbers, addresses and check sum on the lift cable. The present lift program knows GO without a number.')]
h=ladder_page('Order: From Card Tap to Delivered Can, Message by Message',s,heads,rows,(118,104,120,112,122,122,128,None),left,right,'T: car at its mark at A; B: the same at B. Blue: message. Green: contact, no program at the receiving end. Station: serial line, 9,600 bit/s, sign of life every second. Fridge, lifts, unloader: shared lift cable, 19,200 bit/s. RELEASE and HOLD go over the rails; the answer comes back on the network cable. A loaded train leaves A only if the wall lift will be up and empty in time. An operator starts every run. Capitals: names set in the design. Times calculated. Designed, not tested.',gap=2)
finish(__file__,h)
