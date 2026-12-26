import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,318); K=.6; X=lambda mm: 612+mm*K; Y=78
# strip, to scale along the track
s.l(X(-1000),Y,X(560),Y,GN,3); s.l(X(-1000),Y-16,X(-1000),Y+12,INK,1.6); s.t(X(-1000)+4,Y-20,'rail cut, 1,000 mm before the mark',12,GR)
def loco(x,dash=''):
    f='none' if dash else '#8f9099'; s.p(f'M{X(x)} {Y-8}V{Y-28}h{180*K:.1f}v-5h{25*K:.1f}l3 7h{26*K:.1f}V{Y-8}z',GR if dash else INK,1.2,f,dash)
    if not dash: [s.c(X(x+d),Y-5,4,INK,INK) for d in (35,60,180,205)]
def car(x,dash=''):
    s.r(X(x)+2,Y-11,221*K,5,'none' if dash else LG,GR if dash else INK,1.1,0,dash)
    if not dash: [s.c(X(x+d),Y-4.5,3.6,INK,INK) for d in (25,45,180,200)]
loco(-450-241,'4 3'); car(-450-241-225,'4 3'); car(-112.5); s.r(X(-33),Y-44,66*K,33,AM,AMD,1.2); s.t(X(0),Y-24,'can',12.5,INK,600,'middle',0); loco(112.5)
for m in (-450,450): s.l(X(m),Y-34,X(m),Y+12,BL,1.6); s.t(X(m),Y+25,'arm beam',12.5,BL,600,'middle')
for n,m,dx in (('b1',-120.5,-8),('b2',-104.5,7),('b3',104.5,-7),('b4',120.5,8)): s.l(X(m),Y-34,X(m),Y+12,BL,1.6); s.t(X(m)+dx,Y+25,n,12.5,BL,600,'middle')
s.l(X(0),Y-66,X(0),Y+30,INK,1.1,'7 3 2 3'); s.t(X(0),Y-70,'mark',12.5,INK,600,'middle')
s.t(X(-1000),Y+40,'Arrival from side 1, locomotive in front, drawn at the arm beam (dashed) and at rest. Lengths to scale.',12,GR)
# two paths
def bx(x,y,w,h,ls,col=GR,f='#fff'): s.r(x,y,w,h,f,col,1.5); [s.t(x+w/2,y+h/2+4.5+(i-(len(ls)-1)/2)*14.5,l,12.5 if i==0 else 12,INK if i==0 else GR,600 if i==0 else 400,'middle',0) for i,l in enumerate(ls)]
def ar(x1,x2,y): s.ar(x1,y,x2-1,y,BL,1.6)
y=150; s.t(0,y+16,'Stop order',13.5,INK,600); s.t(0,y+32,'through the program',12,GR); H=44
P=[(118,72,['b1','light again']),(220,176,['zone controller','two equal scans, then 0.1 s']),(426,104,['main computer','sends speed 0']),(560,116,['command station','DCC on the rails']),(706,126,['decoder in the','locomotive brakes'])]
for i,(x,w,l) in enumerate(P):
    bx(x,y,w,H,l)
    if i: ar(P[i-1][0]+P[i-1][1],x,y+H/2)
s.t(308,y+58,'110 to 125 ms',12,INK,400,'middle'); s.t(551,y+58,'60 to 250 ms',12,INK,400,'middle'); s.t(769,y+58,'0 to 50 ms, then 0.4 to 3.8 mm',12,INK,400,'middle')
y=238; s.t(0,y+16,'Overrun cut',13.5,INK,600); s.t(0,y+32,'zone controller alone',12,GR)
P=[(118,72,['b2','light again']),(220,176,['zone controller','two equal scans']),(426,104,['K-H','opens']),(560,116,['K-R1, K-R2','both drop']),(706,126,['rails dead','gears hold *'])]
for i,(x,w,l) in enumerate(P):
    bx(x,y,w,H,l,RD if i>3 else GR,'#fff')
    if i: ar(P[i-1][0]+P[i-1][1],x,y+H/2)
s.t(486,y+58,'20 to 40 ms allowed, up to 70 ms by the sum of the relay times; no network, no main computer',12,INK,400,'middle')
s.note(846,y+6,['Also open K-H:','35 s after the arm','beam without a mark;','far arm beam dark'],14.5)
heads=['Event','Arm beam dark','b1 dark','b3 dark','Timer runs out','b1 light again','At rest']
rows=[('Still to go','804 mm','474 mm','249 mm','74 mm at 50 mm/s','8 mm','2 mm on average'),
('b1 b2 b3 b4','0 0 0 0','1 0 0 0','1 1 1 0','1 1 1 1','0 1 1 1','0 1 1 1'),
('Zone controller','reports','starts clock','stops clock: true speed','reports: creep now','waits 0.1 s, reports: stop','same picture for 0.5 s'),
('Speed ordered','103 to 50 mm/s','50','50','15 mm/s','0','0'),
('Rails','live','live','live','live','live','dead: K-H opens')]
left=[('Creep point:','16 mm + 0.33 s x v + v²/60 before the mark. v is timed over b1 to b3, 225 mm, one car length. The set speed may be 30 % off; the timed one 1 to 2 %.'),
('Overrun by more than 8 mm:','b2 turns light. From creep the car rests at most 18 mm past the mark. If the creep order was lost, 81 mm: the nose stops 15 mm before the far arm, which is up.'),
('Main computer or network dead:','no stop order comes. b2, the far arm beam or the 35 s limit cuts the rails. At A a wired timer cuts them after 47 s as well.')]
right=[('Zone controller frozen:','its own timer drops K-H in less than 0.2 s, rails dead.'),
('Car in front:','b3 stops the train by going dark. It then backs off and returns once, 4 s, so that b3 is proven to switch.'),
('From side 2:','mirror image; b4 or b2 stops the car.'),
('Not covered:','b2 fails dark in the same arrival in which the car overruns: up to 30 mm past reads as in place. A post knocked by a few mm is found only by a monthly gauge.'),
('Not proven:','that a beam sees the narrow coupler heads.')]
h=ladder_page('Stopping at the Mark: How Beams Place the Beer Car',s,heads,rows,(104,128,110,152,146,166,None),left,right,'0 = light, 1 = dark. The beams turn the track off only from “stop expected”; for a passing train the mode is set to “pass”. * Assumption: a locomotive without power is held by its gears; run-on 50 mm from 103 mm/s. Locomotives with stored power are barred. Allowed error ±8 mm comes from an older unloader; what the present machines accept is not known yet. 40,000 simulated stops at 15 mm/s: 99 % between 6 mm short and 4 mm past. Car 225 mm, locomotive 241 mm: estimates. Nothing measured.',gap=6)
finish(__file__,h)
