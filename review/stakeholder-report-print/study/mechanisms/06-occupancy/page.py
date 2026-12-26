import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,322); A,B=34,104
def res(x,y0,y1,c=GN): s.l(x,y0,x,(y0+y1)/2-11,c,1.8); s.r(x-5,(y0+y1)/2-11,10,22,'#fff',INK,1.3); s.l(x,(y0+y1)/2+11,x,y1,c,1.8)
bx(s,0,A-16,112,102,['command station','15 V DCC'],GR)
s.l(112,A,262,A,GN,2.4); s.l(112,B,262,B,GN,2.4)
s.l(262,A,660,A,GN,4); s.l(262,B,660,B,GN,4)
for x in (262,660): s.l(x,A-9,x,A+9,INK,2); s.l(x,B-9,x,B+9,INK,2)
s.l(666,A,690,A,LG,4); s.l(666,B,690,B,LG,4); s.t(666,A-14,'rail cut',12,GR)
s.t(268,A-14,'block, both rails cut at each end',12,GR)
# ring
s.add(f'<ellipse cx="186" cy="{A}" rx="9" ry="21" fill="none" stroke="{INK}" stroke-width="5"/>'); s.l(188,A,210,A,GN,2.4)
s.t(186,A+36,'ring of the detector',12,INK,400,'middle'); s.t(186,A+50,'feeder passes once',12,GR,400,'middle')
# vehicles
s.r(290,A+16,108,B-A-32,'#fff',GR,1.3); s.t(344,A+33,'locomotive',12.5,INK,600,'middle',0); s.t(344,A+47,'decoder draws',12,GR,400,'middle',0); s.l(344,A,344,A+16,GN,1.8); s.l(344,B-16,344,B,GN,1.8)
[res(x,A,B) for x in (424,446,474,496)]; s.t(460,B+20,'car, four resistor axles',12.5,INK,600,'middle'); s.t(460,B+34,'3.3 kohm each: 18 mA',12,GR,400,'middle')
for x in (572,620): s.l(x,A+2,x,A+22,GR,1.8); s.l(x,B-22,x,B-2,GR,1.8); s.c(x,A+24,2.4,GR,GR); s.c(x,B-24,2.4,GR,GR)
s.t(596,B+20,'car without resistors',12.5,INK,600,'middle'); s.t(596,B+34,'0 mA',12,GR,400,'middle')
# detector electronics
y=190; bx(s,118,y-24,136,48,['detector NCE BD20','on at 8 mA, one turn'],INK); s.l(186,A+56,186,B-5,BL,1.6); s.p(f'M186 {B-5}a5 5 0 0 1 0 10',BL,1.6); s.l(186,B+5,186,y-24,BL,1.6)
s.l(254,y,300,y,BL,1.8); s.con(300,y,1,BL,BL); s.t(317,y-16,'open collector',12,GR,400,'middle'); s.t(317,y+20,'pulls to 0 V: occupied',12,GR,400,'middle'); s.l(334,y,452,y,BL,1.8); s.c(420,y,2.4,BL,BL); s.l(420,y,420,y-8,BL,1.6); s.r(415,y-28,10,20,'#fff',INK,1.3); s.t(432,y-16,'10 kohm to 5 V',12,GR)
bx(s,452,y-7,90,56,['turnout hut','D32 reads','D11 tests'],GR)
s.l(452,y+38,200,y+38,BL,1.5,'5 3'); s.ar(200,y+38,200,y+25,BL,1.5); s.t(330,y+65,'self-test, once a second: 15 mA pulses, four turns through the ring, 20 ms',12,BL,400,'middle')
# decision
s.ar(542,y+18,590,y+18,BL,1.6); s.t(566,y+11,'cable',12,BL,400,'middle'); s.t(566,y+36,'10 / s',12,GR,400,'middle')
bx(s,590,y-7,110,56,['main computer','block empty','only if all hold'],GR)
s.note(722,40,['Empty needs all of these','detector reads clear for 0.3 s;','its self-test passed; report under 0.25 s old;','packets arrive on the rails there;','every light beam of the block is clear;','turnout in it proven; train not marked “parted”,','its rear tag has been read.'])
s.note(722,164,['Anything missing = occupied','The result goes to the command station.','Reservation, signals and turnout orders use it.','A turnout order wants 3 s of “clear”.'])
s.t(0,284,'The ring senses the current that goes into one rail. It touches no rail and cannot tell what draws the current or where in the block it stands.',12.5)
s.t(0,300,'A cut detector wire looks like an empty block: D32 is held at 5 V by its resistor. Only the self-test tells the two apart.',12.5)
heads=['In the block','Locomotive','Car, resistor axles','One axle past the cut','Car without','Nothing, rails dead','Nothing, lead cut']
rows=[('Current in the ring','decoder, not measured','18.2 mA','4.5 mA','none','none','none'),
('D32','0 V','0 V','5 V: under 8 mA','5 V','5 V','5 V'),
('Light beam','dark if in one of three','same','same','same','light','light'),
('Self-test','not run: occupied','not run: occupied','passes','passes','passes','fails'),
('Block counts as','occupied','occupied','empty; next block occupied','empty: wrong *','occupied: no packets','occupied: not proven')]
left=[('Coupler opens, cars stay behind:','their axles keep the block occupied. Each beam also times the train: under 0.75 or over 1.25 of its recorded length stops it and holds its blocks.'),
('Rear tag not read:','the blocks behind stay held until a later reader sees it.'),
('Hut or network silent:','after 0.25 s all its blocks count as occupied.'),
('During the self-test','the hut keeps reporting the last real reading. A train that enters then is seen up to 0.1 s later.')]
right=[('Not covered: * a car without current draw.','Between the beams of a turnout, 370 mm apart, or on open track, no sensor sees it. A resistor that comes loose is found only by the check before a run.'),
('Not settled: turns of the feeder.','At one turn the detector needs two axles: 9.1 mA against 8, a reserve of 14 %. At two turns, 4 mA, a single axle would do. The self-test needs four turns in the same hole; its size is not published.')]
h=ladder_page('Occupancy: How a Train Is Detected, and What an Unpowered Car Does',s,heads,rows,(116,140,126,164,110,136,None),left,right,'Resistors: 200 pieces of 3.3 kohm approved, four per car, not fitted. mA = 15 V / 3.3 kohm per axle. Detector sensitivity: maker, 1 turn 8 mA, 2 turns 4, 3 turns 2.5, 4 turns 1.9. Long blocks can trip it through rail capacitance; the maker then adds a resistor, not measured here. Release time of the detector is not published: the self-test must end within 0.1 s. Rails at a lift: detector reads clear while they are dead, so “held” counts as occupied. Designed, not fitted.',gap=4)
finish(__file__,h)
