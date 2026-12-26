import os,sys,math
D=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,D); sys.path.insert(0,os.path.join(D,'..','lib')); from mk import *; from scene import scene,flap,can,BX,BY
s=Lad(960,356)
C1=[(186,844.8),(119.4,837.5)]
s.add('<defs><marker id="ma" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3.4" markerHeight="3.4" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#2f3034"/></marker></defs>')
def frame(x,y,w,h,vx,vy,k,cs,ang,fl,ex=''): s.add(f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="{vx} {vy} {w/k:.1f} {h/k:.1f}">'+scene(cs,ang,fl)+ex+'</svg>'); s.r(x,y,w,h,'none','#b9bbc2',1.1)
def arc(a0,a1,rad=48):
    q=lambda t:(BX+rad*math.cos(math.radians(t)),BY+rad*math.sin(math.radians(t))); (x0,y0),(x1,y1)=q(a0),q(a1)
    return f'<path d="M{x0:.1f} {y0:.1f}A{rad} {rad} 0 0 {1 if a1>a0 else 0} {x1:.1f} {y1:.1f}" fill="none" stroke="{INK}" stroke-width="4" marker-end="url(#ma)"/>'
seat=lambda a:(BX+16*math.cos(math.radians(a)),BY+16*math.sin(math.radians(a)))
F=[(C1,0,flap(14.5),'','Home','brake shut'),([(171,840.5),(105,836.4)],-95,flap(14.5),can(*seat(-95),1)+arc(100,190),'Load, back 95°','first can drops in'),(C1,-41,flap(14.5),can(*seat(-41),1)+arc(190,135),'Forward, past 52°','next can on the round back'),(C1,0,flap(75.6),can(275,919.4,1)+'<path d="M312 921H334" stroke="#2f3034" stroke-width="4" marker-end="url(#ma)"/>','Home again','can rolls to the cart')]
for i,(cs,a,fl,ex,h,sub) in enumerate(F):
    x=i*154; frame(x,2,142,138,(118,112,122,176)[i],803,.86,cs,a,fl,ex); s.t(x,156,h,12.5,INK,600); s.t(x,171,sub,12,GR)
s.note(634,14,['Barrel with one pocket','One can fills the pocket while it faces up.','Turning forward, the round back is under the next','can before the pocket faces the outlet.','Mouth 68 mm, can 66.2 mm. Cans roll by weight.'])
s.note(634,100,['Two switches on cams of the barrel shaft','“home” and “load” end the strokes. The step count','only checks them. Hard stops lie beyond both ends.','Gear 3:1 between motor and barrel.'])
J=478; P=118
s.t(0,216,'Coil of K-P',13.5,INK,600); s.t(0,232,'24 V, two paths',12,GR); s.t(104,218,'1',12.5,INK,600,'middle'); s.t(104,270,'2',12.5,INK,600,'middle')
s.row(214,'','',[('home','barrel at “home”',0)],None,pitch=P); s.l(266,214,J,214,GR,2)
s.row(266,'','',[('cart','at the bottom',1),('guard','lift shaft shut',1)],None,pitch=P); s.l(384,266,J,266,GN,2); s.l(J,214,J,240,GR,2); s.l(J,266,J,240,GN,2); s.c(J,240,2.4,GN,GN)
s.row(240,'','',[('door','of the fridge shut',1),('K-RUN','program alive',1)],('K-P: in',64,'box'),x0=J,pitch=P,tail=24)
s.row(322,'Motor, brake coil','24 V, a line each',[('stop','emergency stop at A',1),('K-P','working contacts',1),('K-RUN','working contacts',1)],('barrel motor runs, brake open',196,'box'),pitch=P)
s.t(836,236,'Drawn in the stroke:',12,GR); s.t(836,250,'path 1 is open, the',12,GR); s.t(836,264,'cart alone allows it.',12,GR)
heads=['','Home','Turns back','Load','Turns forward','Can rolls out','Can on cart']
rows=[('home, load','closed, open','both open','open, closed','both open','closed, open','closed, open'),
('Pocket','to the outlet','takes the can from 43° on','up, full','full','lets the can go','empty'),
('Next can','on the round back','slides after the first','on the first can','from 52° on the round back','on the round back','on the round back'),
('K-P fed by','path 1','path 2','path 2','path 2','paths 1, 2','paths 1, 2'),
('Motor; brake','off; shut','runs; open','stands; open','runs; open','off; shut','off; shut')]
left=[('Cart leaves or door opens in the stroke:','K-P drops, motor off, spring brake shuts. No program involved.'),
('Power fails half way:','the brake holds 0.5 Nm x 3 = 1.5 Nm against 0.92 Nm from a full box. After that nothing moves until RESET, then slowly to “home”.'),
('Barrel thrown round by the cans:','“load” closes too early by step count. The barrel turns away from the outlet. Without the gear the motor holds 0.59 Nm: too little.')]
right=[('No can on the cart after 30 s:','no second stroke. Order held, operator called.'),
('Contact “home” stuck closed:','path 1 would allow a stroke without a cart. A copy must open in every stroke, else the next one is refused.'),
('Empty or jammed:','count = cans filled in minus cans seen on the cart. Switch “can waiting” open at count 1 or more is a jam, at 0 the box is empty.'),
('Not known yet:','time of a stroke, behaviour of dented cans. The box is 285 mm wide; about 248 mm is free, not measured.')]
h=ladder_page('Fridge: How Exactly One Can Is Released',s,heads,rows,(104,126,176,120,182,112,None),left,right,'Barrel in front view, to scale; ladder drawn in the stroke, green has voltage. K-RUN pulls in only while K-P is at rest; before every can the board drops both once and reads that the motor supply goes and returns. Emergency stop leaves the 120 V of the fridge on. Torque: designer’s model, without friction. Gear and brake recommended, not selected; sensor for “can waiting” not selected. Designed, not constructed.',gap=4)
finish(__file__,h)
