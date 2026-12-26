import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,322); R1,R2=GN,'#0000dd'
x,c=s.row(30,'Track supply','15 V, 5 A',[('K-T1','track stop',1),('K-T2','track stop',1)],None,pitch=104)
bx(s,x,2,124,104,['command station','reverses the 15 V;','the length of each','half is the message'],INK)
X=x+124
def out(y,n,t,els,end,w):
    s.l(X,y,X+16,y,GN,2); s.t(X+8,y-7,n,12.5,INK,600); return s.row(y,'','',els,(end,w,'box'),x0=X+16,pitch=104,tail=14)
out(26,'A','',[('switches','limit 3.0 A',1)],'track outside: live',140); out(82,'B','',[('switches','limit 3.0 A',1),('K4, K-R','hatch, lift',1)],'reversing section: live',160)
s.tt(0,70,['A loop alone needs no','reversing section. Track','that leads a train back','facing the other way does.'],12,GR,dy=14,head=0)
# three strips
def strip(x0,flip,n,head,sub,train,bad):
    y=196; w=296; g1,g2=x0+62,x0+234; a,b=(R2,R1) if flip else (R1,R2)
    s.t(x0,y-50,n,12.5,INK,600); s.t(x0+14,y-50,head,12.5,INK,600); s.t(x0+14,y-35,sub,12,GR)
    for p,q,u,l in ((x0,g1-3,R1,R2),(g1+3,g2-3,a,b),(g2+3,x0+w,R2,R1)): s.l(p,y,q,y,u,4); s.l(p,y+34,q,y+34,l,4)
    for g,t in ((g1,'gap 1'),(g2,'gap 2')): s.t(g,y+54,t,12.5,INK,600,'middle')
    s.t(x0+148,y+54,'fed by B',12,GR,400,'middle'); s.t(x0+20,y+54,'by A',12,GR,400,'middle'); s.t(x0+276,y+54,'by A',12,GR,400,'middle')
    s.r(train,y+8,84,18,'#8f9099',INK,1.1); s.t(train+42,y+21,'train',12,'#fff',600,'middle',0)
    if bad: 
        for yy in (y,y+34): s.c(g2,yy,8,'none',RD,2)
strip(0,0,'1','Train enters at gap 1','B in setting 1, rails match: nothing happens',22,0)
strip(330,0,'2','First wheel on gap 2','B still in setting 1: wheel joins rail 1 and rail 2',482,1)
strip(660,1,'3','B has flipped','setting 2 matches gap 2, train leaves',874-20,0)
s.l(0,274,24,274,R1,4); s.t(30,278,'rail 1',12.5); s.l(80,274,104,274,R2,4); s.t(110,278,'rail 2. Colours show polarity.',12.5)
s.t(330,278,'Both rails are cut at each gap. The flip exchanges rail 1 and rail 2 for the whole section. A decoder',12.5)
s.t(330,293,'does not care which rail is which, so the locomotive keeps its direction. One message is lost.',12.5)
heads=['','On gap 1','All inside','First wheel on gap 2','First check of the program','Leaves','Section empty']
rows=[('Output A','on','on','feeds the short','on','on','on'),
('Output B','setting 1','setting 1','over 3.0 A or fault line','flips, under 5 ms needed','setting 2','stays in setting 2'),
('Rails at the wheel','match','match','joined crosswise: short','match','match','next train may flip it'),
('Booking of gap 1; 2','held; held','free after rear tag; held','free; held','free; held','free; held','both free')]
left=[('Two trains on the two gaps at once:','they need opposite settings, no flip can cure it. The dispatcher books each gap with its setting and refuses the second train. If it errs: one flip, then all track off. No wire prevents it.'),
('Real short, for example a derailed wheel:','the chip opens in 3 µs and retries every 2 ms. The program switches the output off after 5 to 100 ms and latches. Output B first tries one flip.'),
('15 V plug pulled and returned:','relays K-V1, K-V2 drop SR-T. Track stays off until RESET T.')]
right=[('Hatch cut with a train on a gap:','K4 opens output B, but the wheels carry voltage in from A. Only the cut of all track, 0.2 s, counts there.'),
('Not proven: the flip itself.','It must come before output A trips at 5 ms. Release notes of 2025 call it beta on this board. The short may also pull down the common 5 A supply.'),
('Not settled: trip limit.','Reversing needs 3.0 A for two trains. With hatch and lift contacts in the line, 1 V loss is kept only if each contact has 0.010 ohm or less; else 2.0 A.'),
('Not settled: surge after RELEASE at a lift','could flip B. A resistor for the first 0.1 s is chosen, not drawn.')]
h=ladder_page('Track Power: How a Train Passes a Reversing Section',s,heads,rows,(112,88,140,148,178,96,None),left,right,'Principle; the track plan is not chosen. The section must be longer than the longest train, 5.1 m (estimated, not measured; the simulations use 5.95 m); the present map gives 11.4 m and 30.2 m. Every gap lies beyond the frog of its turnout. A and B: two outputs of one command station; the stock program switches on again after a trip by itself, the KITT program must not and is not written. Locomotives on plain direct current are barred. Times from the maker’s program, not measured. Designed, not constructed.',gap=0)
finish(__file__,h)
