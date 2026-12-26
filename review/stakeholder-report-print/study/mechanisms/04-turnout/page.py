import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,340)
def bx(x,y,w,h,ls,col=GR,f='#fff'): s.r(x,y,w,h,f,col,1.5); [s.t(x+w/2,y+h/2+4.5+(i-(len(ls)-1)/2)*14.5,l,12.5 if i==0 else 12,INK if i==0 else GR,600 if i==0 else 400,'middle',0) for i,l in enumerate(ls)]
s.t(0,18,'Order',13.5,INK,600); s.t(0,34,'on the 15 V rails',12,GR)
P=[(118,120,['command station','DCC, sent once']),(268,116,['light coupler','15 V to 5 V side']),(414,138,['hut controller','checks, see right']),(582,108,['D6, D9','relay, pulse'])]
for i,(x,w,l) in enumerate(P):
    bx(x,2,w,44,l)
    if i: s.ar(P[i-1][0]+P[i-1][1],24,x-1,24,BL,1.6)
s.row(88,'Servo','5 V, fused',[('K-KA','program alive',1),('K-SV','D6; 2 s at most',0)],('servo: no supply',122,'box'))
s.l(636,46,636,66,BL,1.4,'4 3'); s.l(636,66,330,66,BL,1.4,'4 3'); s.ar(334,66,316,66,BL,1.4)
# position switches
y=150; W=GN; s.t(0,y+4,'Position switches',13.5,INK,600); s.t(0,y+20,'5 V, behind K-KA',12,GR)
def co(x,y0,y1,c): s.l(x,y0,x+30,y1,c,2.2)
m=y+18; s.l(118,m,176,m,W,2); s.c(176,m,2.4,W,W); co(176,m,y-4,W); s.c(206,y-4,2.4,W,W); s.c(206,y+40,2.4,GR,GR)
s.l(206,y-4,366,y-4,W,2); s.l(206,y+40,366,y+40,GR,2); s.c(366,y-4,2.4,W,W); s.c(366,y+40,2.4,GR,GR); s.l(366,y-4,396,m,W,2.2); s.c(396,m,2.4,W,W)
s.t(286,y-10,'A: main',12.5,INK,600,'middle'); s.t(286,y+34,'B: siding',12.5,INK,600,'middle')
s.t(176,y+58,'main switch, pressed',12,GR,400,'middle'); s.t(396,y+58,'siding switch, free',12,GR,400,'middle')
s.l(396,m,470,m,W,2); s.t(432,m-6,'X: proven',12.5,INK,600,'middle'); s.c(470,m,2.4,W,W); s.l(470,m,470,y+70,W,2)
s.l(470,m,500,m,W,2); s.box(500,m,'K-FE',58,1,fill=0); s.l(558,m,598,m,W,2); s.con(598,m,1,W,W); s.t(615,m-15,'D8',12.5,INK,600,'middle'); s.t(615,m+17,'program allows',12,GR,400,'middle'); s.l(632,m,662,m,W,2); s.t(668,m+4,'0 V',12,GR)
q=y+70; s.l(470,q,500,q,W,2); s.box(500,q,'K-RT',58,0,fill=0); s.l(558,q,598,q,W,2); s.con(598,q,0,W,GR); s.t(615,q-15,'wire B',12.5,INK,600,'middle'); s.t(615,q+17,'no program',12,GR,400,'middle'); s.l(632,q,662,q,GR,2); s.t(668,q+4,'0 V',12,GR)
s.t(478,m+38,'100 ohm to 0 V as well',12,GR) if 0 else None
# frog
f=290; s.t(0,f,'Frog feed',13.5,INK,600); s.t(0,f+16,'15 V DCC',12,GR)
s.l(200,f-22,260,f-22,GN,2); s.t(194,f-18,'inner rail',12,INK,400,'end'); s.l(200,f+22,260,f+22,GR,2); s.t(194,f+26,'outer rail',12,INK,400,'end')
s.c(260,f-22,2.4,GN,GN); s.c(260,f+22,2.4,GR,GR); s.l(260,f-22,294,f,GN,2.2); s.c(294,f,2.4,GN,GN); s.t(300,f-18,'K-RT',12.5,INK,600); s.t(300,f+20,'at rest: inner',12,GR)
s.l(294,f,400,f,GN,2); s.con(400,f,1,GN,GN); s.t(417,f-18,'K-FE',12.5,INK,600,'middle'); s.t(417,f+20,'working contact',12,GR,400,'middle'); s.l(434,f,500,f,GN,2); s.box(500,f,'frog: live, inner rail',150)
s.note(722,14,['The turnout hut refuses the order while','a signal here shows more than Stop,','or did so in the last 30 s;','one of three light beams is dark;','a move runs; its 5 V is low;','it has not seen all clear since a restart.'])
s.note(722,122,['Two change-over switches in a chain','The tie bar presses them, not the servo.','X has 5 V only if exactly one is pressed.','Both coils draw their current through X:','between the ends neither can pull in.'])
s.note(722,216,['Points','The servo pushes them for 1 s through a','spring link, then loses its supply. A spring in','the turnout holds points and switch.'])
heads=['','At main','Order accepted','Points travel','New end reached','Reported: siding']
rows=[('Time from the order','','0.10 s','to 1.10 s','1.12 s','1.20 s'),
('Main, siding switch','pressed, free','pressed, free','free, free','free, pressed','free, pressed'),
('X; K-RT','5 V; at rest','5 V; at rest','0 V; at rest','5 V; wire B pulls it in','5 V; in'),
('K-FE; frog','in; inner rail','out: D8 taken away; dead','no coil supply; dead','out; dead','in by D8; outer rail'),
('K-SV; servo','out; off','pulse first, then in','ramps to the new angle','out; off','out; off'),
('Signals','as routed','Stop','Stop','Stop','may clear')]
left=[('Link slips off the servo:','the points stay, the old switch stays pressed, the new one never closes. Servo off after 2 s, position differs from the order: no train.'),
('Car breaks a beam in the move:','servo off at once, frog dead, position unknown. A new order is needed; nothing is repeated or stored.'),
('Hut program freezes:','K-KA drops after 0.1 s and takes the 5 V from servo, switches, coils and signals. The points stay.')]
right=[('K-FE welded:','the frog is live in the travel. A wheel there shorts the rails, the supply trips. The hut still reads “proven”.'),
('K-RT does not pull in:','“proven” is read, frog on the wrong rail, the next wheel shorts it.'),
('Switch stuck pressed:','reads “proven” with the points half way. Found only at the next move: the old end must go free first.'),
('Not settled:','the spring gives 0.31 N by one user report; the 16 switches in hand are of a class that needs up to 0.49 N. Bench test before a bracket is made.')]
h=ladder_page('Turnout: How a Throw Is Ordered, Proven and Fed to the Frog',s,heads,rows,(122,112,166,152,154,None),left,right,'Drawn with the points at main and the frog live; green has voltage. Times: servo ramp 1 s is an allowance, the rest calculated or from data sheets. K-RT, K-FE: Omron G2R-1-E, 5 V. Hot relays need about 4.3 V, 4.28 V is calculated at the coil: no reserve. Inner and outer rail to be checked with a meter at each turnout. Turnouts and servos stand on the test track; hut, switches and beams are designed, not fitted; program not written.',gap=6)
finish(__file__,h)
