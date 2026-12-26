import io,os,sys
D=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,D); sys.dont_write_bytecode=True
import kit
from kit import *
GN2='#dfeee3'; RD2='#f6dcdf'; BL2='#dfe0fb'; GY='#ececef'
s=S(960,262); X=lambda t:168+t*31.5; xs=[-1.6,0,2,6,15,20,24.6]
L=[(48,'Train'),(112,'Track at A'),(176,'Lift cart')]
for y,n in L: s.t(0,y+22,n,14,INK,600)
def bar(y,a,b,f,txt,c=INK,st=GR): s.r(X(a),y,X(b)-X(a),34,f,st,1); s.t((X(a)+X(b))/2,y+22,txt,13,c,400,'middle',0)
bar(48,-1.6,0,GY,'arrives'); bar(48,0,20,'#fff','stands at its mark'); bar(48,20,24.6,GY,'leaves')
bar(112,-1.6,2,GN2,'live',GN); bar(112,2,20,RD2,'dead',RD); bar(112,20,24.6,GN2,'live',GN)
bar(176,-1.6,2,GY,'waits with can'); bar(176,2,6,BL2,'rises'); bar(176,6,15,'#fff','can rolls onto the car'); bar(176,15,20,BL2,'down, clear'); bar(176,20,24.6,GY,'fetches next can')
for t,n in ((2,'1'),(20,'2')): s.l(X(t),36,X(t),222,BL,1.6,'5 4'); s.c(X(t),24,11,BL,BL); s.t(X(t),28.5,n,13,'#fff',600,'middle',0)
for t in (0,2,6,15,20): s.t(X(t),240,f'{t} s' if t else '0',12.5,GR,400,'middle')
P=lambda x:f'<p style="margin:0 0 9px;font-size:14px;line-height:1.42">{x}</p>'; H=lambda x:f'<h2 style="margin:0 0 5px">{x}</h2>'
left=P('Cart and train use the same space, so the lift motor and the track are never both powered. Contacts in the two supplies enforce that, independent of software. Car position and can detection come from the controller program.')+P('<b>1. Cart may rise:</b> track at A dead, and beer car at its mark. If the train is late, the cart stays 150 mm below the rail and other trains can pass.')+P('<b>2. Track may go live:</b> cart back below the rail, opening beside the track empty, can detected on the car. The train does not wait for the cart to reach the bottom; that is what brings the stop from 34 s down to 20 s.')+P('The can is brought up before the train arrives. Fetching it from the fridge takes about 30 s and would otherwise be part of the stop.')
rows=[('Can not on the car, or stuck in the opening','Track stays dead, cart stays, operator called'),('Wrong car, or not at its mark','Cart stays below the rail'),('Can has waited 10 min','Cart goes down; a person removes the can'),('Power failure or emergency stop','Brake holds the cart, track dead, manual reset'),('Order cancelled','Can stays for the next order, 10 min at most')]
right=H('When a step fails')+table(['Condition','Response'],rows,(200,None))+'<div style="height:10px"></div>'+H('Undecided or missing')+ul(['No wired proof of the car position; it rests on the program alone.','No guard yet at the upper opening of the shaft.','No brake selected. Without it no can may wait at the top.','A beer train that already stands at A when the order comes needs about 44 s, not 20.'])
body=s.html()+f'<div class="row" style="margin-top:4px;gap:34px"><div style="flex:1">{left}</div><div style="flex:1">{right}</div></div>'
h=page('Loading at A: Lift and Train','',body,'Times are design values, not measured. Lift constructed; brake, switches and interlock designed, not fitted.').replace('<section class="wide ll">','<section class="wide ll">'+kit.CSS,1).replace('<p class="ld"></p>','')
io.open(os.path.join(D,'loading-lift.html'),'w',encoding='utf-8',newline='\n').write(h)
