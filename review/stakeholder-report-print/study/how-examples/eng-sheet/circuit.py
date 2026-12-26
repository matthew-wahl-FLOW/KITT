import io,os,sys
D=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,D); sys.dont_write_bytecode=True
import kit
from kit import *
s=S(960,318)
def no(x,y,on,c): # contact in a line at x..x+34
    s.l(x,y,x+34,y-(0 if on else 11),c,2.2); s.c(x,y,2.4,c,c); s.c(x+34,y,2.4,c,c)
def coil(x,y,n,c): s.r(x,y-13,58,26,'#fff',c,1.6); s.t(x+29,y+4.5,n,12.5,c,600,'middle',0)
def line(y,name,v,els,end,live):
    s.t(0,y-6,name,13.5,INK,600); s.t(0,y+10,v,12,GR); x=118; c=GN if live else GR
    for kind,lab,sub,on in els:
        s.l(x,y,x+44,y,c,2); no(x+44,y,on,c); s.l(x+78,y,x+118,y,c if on else GR,2); s.c(x+78,y,2.4,c if on else GR,c if on else GR)
        s.t(x+61,y-20,lab,12.5,INK,600,'middle'); s.t(x+61,y+19,sub,12,GR,400,'middle')
        x+=118
        if not on: c=GR
    s.l(x,y,x+30,y,c,2); return x+30,c
y=34; x,c=line(y,'Rails at A','15 V DCC',[('','K-R1','working contact',1),('','K-R2','working contact',1)],'',1); s.r(x,y-13,92,26,GN2 if 0 else '#dfeee3',GN,1.4); s.t(x+46,y+4.5,'rails: live',12.5,GN,600,'middle',0)
y=100; x,c=line(y,'Coil of K-R1','12 V',[('','stop','emergency stop',1),('','waiting switch','cart parked at -150 mm',1),('','RELEASE','program, K-H',1)],'',1); coil(x,y,'K-R1',c)
y=166; x,c=line(y,'Coil of K-R2','12 V',[('','stop','emergency stop',1),('','lower stop switch','cart below -110 mm',1),('','RELEASE','program, K-H',1)],'',1); coil(x,y,'K-R2',c)
y=232; x,c=line(y,'Coil of K-P','24 V',[('','K-R1','rest contact',0),('','K-R2','rest contact',0),('','car in place *','program: tag, beams',0),('','guard','shaft door shut',1)],'',1); coil(x,y,'K-P',c)
y=286; x,c=line(y,'Motor, brake','24 V',[('','K-P','working contact',0)],'',1); s.r(x,y-13,150,26,GY if 0 else '#ececef',GR,1.4); s.t(x+75,y+4.5,'motor off, brake shut',12.5,GR,600,'middle',0)
# mechanical links
T=lambda ls,x0,y0: s.tt(x0,y0,ls,12.5,dy=15)
T(['One force-guided bar per relay','K-R1 and K-R2 each carry a working contact','(rails) and a rest contact (lift) on one bar.','Rails on and lift released cannot','happen together: the bar is in one','position or the other. If a rail contact','welds, the bar stays and the rest','contact never closes: no lift.'],694,40)
heads=['','Can waiting, trains pass','Train stopped','Cart above the wait point','Cart back at the wait point']
rows=[('Switches closed','waiting, lower stop','waiting, lower stop','none above -110 mm','waiting, lower stop'),
('K-R1, K-R2','in','out: RELEASE withdrawn','out, cannot pull in','in, after RELEASE'),
('Rails','live','dead','dead','live'),
('Car in place','open','closes: tag read, beams steady, rails dead 0.5 s','closed until the can is on the car','open'),
('K-P: motor and brake','off, brake shut','pulls in: brake opens, cart starts','in','off, brake shut')]
tab=table(heads,rows,(130,176,None,190,190))
ul2=ul(['<b>Program sends the lift up at the wrong time:</b> rest contacts are open while the rails are on, so motor and brake have no supply.','<b>Program switches the rails on while the cart is up:</b> waiting and lower switch are open, so neither relay can pull in.'])
ur=ul(['<b>Cart creeps while a train passes:</b> the waiting switch opens after 10 mm, K-R1 drops, rails dead in about 20 ms.','<b>Not covered by wire:</b> “car in place” is a program decision. A wrong tag reading or a stuck beam would let the cart rise beside a car that is not at its mark.'])
body=s.html()+f'<div style="margin-top:8px">{tab}</div><div class="row" style="margin-top:9px;gap:28px"><div style="flex:1">{ul2}</div><div style="flex:1">{ur}</div></div>'
h=page('Loading at A: How Lift and Rails Lock Each Other Out','',body,'* Below -100 mm the stop switches, wired in parallel, bypass this contact: the cart travels to and from the fridge without a train at A, but only while the rails there are dead. Drawn with a can waiting and the rails live; green has voltage. Heights from top of rail. K-R1, K-R2: Omron G7SA. Barrier arm contacts, 47 s timer, relay test and manual lowering left out here. Designed, not fitted.').replace('<section class="wide ll">','<section class="wide ll">'+kit.CSS,1).replace('<p class="ld"></p>','')
io.open(os.path.join(D,'loading-lift.html'),'w',encoding='utf-8',newline='\n').write(h)
