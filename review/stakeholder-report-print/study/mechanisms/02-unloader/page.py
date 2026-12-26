import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,356); P=100
s.row(24,'Coil of K-C1','24 V',[('switch L','wall plate fully open',1)],('K-C1',58,'coil'),pitch=128)
s.row(75,'Coil of K-C2','24 V',[('switch R','room plate fully open',1)],('K-C2',58,'coil'),pitch=128)
s.row(126,'Coils K-R1, K-R2','12 V, a line each',[('stop','emergency stop',1),('K-C1, K-C2','one per line',1),('RELEASE','K-H, a pole each',1)],('K-R1, K-R2',84,'coil'),pitch=P)
s.row(177,'Rails at B','15 V DCC, both rails',[('K-R1','working',1),('K-R2','working',1)],('rails: live',92,'box'),pitch=P)
J=640
s.t(0,222,'Coil of K-P',13.5,INK,600); s.t(0,238,'24 V, three ways in',12,GR)
def wy(y,n): s.c(104,y,8,INK,INK); s.t(104,y+4.3,n,12,'#fff',600,'middle',0)
x,c=s.row(228,'','',[('K-C1','wall plate open',1),('K-C2','room plate open',1)],None,pitch=P); s.l(x,228,J,228,GN,2)
x,c=s.row(280,'','',[('K-R1','rest contact',0),('K-R2','rest contact',0),('car in place','tag, beams',0),('K-E1','lift up, empty',0),('K-E2','lift up, empty',0)],None,pitch=P,tail=J-618)
s.l(326,280,326,332,GR,2); s.c(326,280,2.4,GR,GR); s.row(332,'','',[('switch REL','can past the release point',0)],None,live=0,x0=326,pitch=150,tail=J-476)
s.l(J,228,J,280,GN,2); s.l(J,280,J,332,GR,2); s.c(J,280,2.4,GN,GN)
s.t(100,232,'1',12.5,INK,600,'middle'); s.t(100,284,'2',12.5,INK,600,'middle'); s.t(312,336,'3',12.5,INK,600,'middle')
x,c=s.row(280,'','',[('plate links','both seated',1)],('K-P: motor has supply',150,'box'),x0=J,pitch=90,tail=20)
# end view, not to scale
X0=700; R=112; s.l(X0-55,R+14,X0+215,R+14,GR,1.4); s.t(X0+215,R+29,'end view, not to scale',12,GR,400,'end')
s.r(X0+42,R-88,76,100,'none',RD,1.2,0,'5 3'); s.t(X0+80,R-93,'space for trains 45 x 80 mm',12,RD,400,'middle')
for q in (66,94): s.r(X0+q-2,R+7,4,7,GN)
for q in (66,94): s.c(X0+q,R,6,INK,INK)
s.r(X0+56,R-11,48,5,LG,GR,1); s.c(X0+80,R-44,31,AM,AMD,1.4); s.t(X0+80,R-40,'can',12.5,INK,600,'middle',0)
s.p(f'M{X0+28} {R-15}l-42 -4','#0000dd',4.5); s.p(f'M{X0+132} {R-16}l42 0','#0000dd',4.5)
s.ar(X0+4,R-30,X0+36,R-30,BL,1.8); s.ar(X0+156,R-30,X0+124,R-30,BL,1.8)
s.t(X0-2,R-36,'29.5 mm',12,BL,400,'middle'); s.t(X0+162,R-36,'29.5 mm',12,BL,400,'middle')
s.r(X0-22,R-27,8,16,'#fff',INK,1.3); s.r(X0+174,R-24,8,16,'#fff',INK,1.3); s.t(X0-27,R-15,'L',12.5,INK,600,'end'); s.t(X0+186,R-12,'R',12.5,INK,600)
s.p(f'M{X0-54} {R-46}V{R+3}H{X0-36}',INK,2.2); s.t(X0-54,R-54,'wall lift',12,INK,400,'middle')
s.note(560,160,['One motor, both plates; a spring pulls both back.','Switches L and R are held closed only by a plate that','stands fully open. 2 mm of travel at most opens them.'])
heads=['','Train passes','Train stopped, rails off','Plates close and lift','Can rolls to the wall lift','Spring opens plates','RELEASE']
rows=[('K-C1, K-C2','in','in','out after 2 mm at most','out','out until both open','in'),
('K-R1, K-R2; rails','in; live','out; dead','out; cannot pull in','out; dead','out; dead','tested singly, in; live'),
('K-E1, K-E2','in','in','in','out: lift is not empty','out','out until the lift is back'),
('K-P fed by','way 1','ways 1 and 2','way 2','way 3, once REL closes','none; then way 1','way 1'),
('Motor','supply, no steps','supply, no steps','runs','runs to 29.5 mm, off','no supply, then back','supply, no steps')]
left=[('Program closes the plates while a train passes:','L and R open, K-C1 and K-C2 drop. Way 1 opens; ways 2 and 3 are open because car proof and REL are missing. Motor supply gone, rails dead by the same two relays.'),
('One switch L or R stuck closed:','the other relay still opens one rail relay and way 1. The two lines then differ: no RELEASE.'),
('Can jams or misses the wall lift:','lever and beam must both report it, and the car must read empty. Otherwise no DONE, rails stay dead, operator called.')]
right=[('Spring or rack broken:','K-C1 or K-C2 not in after 3 s. Rails stay dead.'),
('Stop pressed or 24 V lost:','motor off, spring opens the plates, rails dead until RELEASE. B is on the only main line, so every train waits.'),
('Not settled: run-on.','2 mm switch travel plus about 3 mm until the motor stands. Free space beside an open plate: 3.0 mm in one drawing, 8.6 mm in another; 5 mm needed.'),
('Not covered:','a can lying on the track is not detected for certain.')]
h=ladder_page('Unloading at B: How Plates and Trains Keep Clear of Each Other',s,heads,rows,(112,108,146,152,164,140,None),left,right,'Drawn with a train passing; green has voltage. K-E1: top switch A and lever. K-E2: beam and top switch B, both on the wall lift. The motor supply also runs through emergency stop and the relay “program alive”. Not in the drawings of the unloader yet: spring and REL. The can rolls at 27.2 mm of 29.5; REL must close before the arriving can opens way 2, or is left out if the can always finishes its roll without it. Switching the rails off at B is recommended, not decided. Designed, not fitted.',gap=6)
finish(__file__,h)
