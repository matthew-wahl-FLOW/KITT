import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,316)
chain(s,2,76,[(0,150,['sensors','points: 2 switches','3 light beams','detector, live rails']),(180,140,['turnout huts','report ten times','a second, by cable']),(350,166,['main computer','each report becomes a','proof that expires after','1.0 to 2.5 s']),(546,190,['command station','11 proofs in AND, else Stop;','picks the code, repeats it','every 0.5 s on the rails']),(766,194,['hut at the signal','own switches, beams, rails','must agree; it can only','lower the code to Stop'])])
# lamps
s.t(0,176,'Lamps, upper head',13.5,INK,600); s.t(0,192,'5 V, 0.25 A fuse',12,GR)
s.l(118,180,160,180,GN,2); s.con(160,180,1,GN,GN); s.t(177,163,'K-KA',12.5,INK,600,'middle'); s.t(177,197,'program alive',12,GR,400,'middle'); s.l(194,180,240,180,GN,2); s.l(240,130,240,230,GN,2)
s.c(240,180,2.4,GN,GN)
for y,n,on,c,pin,cur in ((130,'green',1,'#19a34a','D37','3.8 mA'),(180,'yellow',0,'#e0a100','D38',''),(230,'red',0,'#c8102e','D39','')):
    k=GN if on else GR; s.l(240,y,280,y,GN,2); s.c(289,y,9,c if on else '#fff',c,2); s.t(289,y-14,n,12.5,INK,600,'middle'); s.l(298,y,328,y,GN if on else GN,2); s.r(328,y-6,34,12,'#fff',GR,1.3); s.t(345,y+20,'470 ohm',12,GR,400,'middle')
    s.l(362,y,410,y,GN,2); s.con(410,y,on,GN,k); s.t(427,y-16,pin,12.5,INK,600,'middle'); s.t(427,y+17,'transistor',12,GR,400,'middle'); s.l(444,y,474,y,k,2); s.t(480,y+4,'0 V',12,GR)
s.l(863,78,863,96,BL,1.4,'4 3'); s.l(863,96,427,96,BL,1.4,'4 3'); s.ar(427,96,427,103,BL,1.4)
s.t(640,92,'one pin per lamp',12,BL,400,'middle')
s.t(0,276,'Dark counts as Stop: a lamp needs a program that pulses K-KA every 0.1 s and its own transistor at the same time.',12.5)
s.t(0,292,'Ribbon cable: every green conductor lies between two at +5 V, so no bridge between neighbours can light a green.',12.5)
# choice
X=560; s.t(X,132,'Choice of the code',12.5,INK,600); s.t(X,150,'next signal shows',12,GR,600); s.t(X+160,150,'route straight',12,GR,600); s.t(X+284,150,'route curved',12,GR,600); s.l(X,155,960,155,GR,1.2)
for i,(a,b,c) in enumerate((('405, 409, 411: go','405 Clear','431 Slow to Clear'),('431, 435: slow','409 Clear to Slow','435 Slow to Stop'),('Stop, dark, old, none','411 Clear to Stop','435 Slow to Stop'))): s.t(X,171+i*19,a,12.5); s.t(X+160,171+i*19,b,12.5); s.t(X+284,171+i*19,c,12.5); s.l(X,176+i*19,960,176+i*19,LG,1)
s.t(X,232,'438, beer train into a lift siding: arm proven up as well.',12.5)
heads=['','No route','Points moving','All proven, next at Stop','Next signal clears','Train passes','Train in the block']
rows=[('Points','any','locked, unproven','locked, proven','locked, proven','locked, proven','locked, proven'),
('Beams; detector','any','clear; clear','clear; clear','clear; clear','dark; clear','any; occupied'),
('Code on the rails','0, Stop','0, Stop','411','405','405','0: block not clear'),
('Hut at the signal','Stop','Stop','agrees','agrees','agrees: beam no longer counts','Stop'),
('Entry signal','red over red','red over red','yellow over red','green over red','green over red','red over red')]
left=[('Points leave their place:','the hut sees its own switches open and sets Stop in 0.01 s, without any computer.'),
('Hut program freezes:','K-KA opens after 0.1 s, all lamps dark. If K-KA is welded, the last lamps stay lit; found at the next start only.'),
('Rails dead or command station down:','no valid packet for 0.25 s, Stop. If only the repeats stop, 1.25 s: one lost packet is allowed, two are not.'),
('Main computer or network stops:','the proofs run out, the command station sends Stop to every signal.')]
right=[('Not covered: wrong code of the same speed.','The hut knows straight from curved, but not 405 from 411. Every signal and route is tested once with the real program.'),
('Not covered: green conductor on bare 0 V.','That lamp lights without its transistor. A burnt lamp is not reported either: no lamp current is measured.'),
('Lamps inform people only.','Trains are held by speed orders of the dispatcher, and at the lifts by dead rails.')]
h=ladder_page('Signals: How an Aspect Is Made, from Sensor to Lamp',s,heads,rows,(118,96,120,162,132,186,None),left,right,'Drawn: upper head of an entry signal at Clear, lower head red; green has voltage. Aspect numbers: Canadian Rail Operating Rules, January 28, 2025. The 11 proofs: route asked; points in place, free, locked; blocks clear; rails live; track reserved; no opposing signal; next signal known; at a lift also beer train expected and arm up. Times calculated. The decision program has 131 tests and must be adapted to these heads; the programs of command station and hut are not written. LEDs not selected.',gap=4)
finish(__file__,h)
