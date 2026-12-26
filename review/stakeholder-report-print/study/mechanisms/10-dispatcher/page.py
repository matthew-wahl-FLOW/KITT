import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,336)
s.t(0,24,'Plan',13.5,INK,600); s.t(0,40,'every 20 s at least,',12,GR); s.t(0,54,'or at a new event',12,GR)
chain(s,0,76,[(118,176,['search','adds one movement of one','train at a time, times it,','keeps the 40 cheapest']),(318,190,['proof','works in this order without','a clock; the last placing','has a way out for each train']),(532,184,['queue per stretch','every block and turnout gets','a list: which train is first,','second, third']),(740,220,['release, block by block','at most two blocks ahead of the','head; a turnout only together','with the block behind it'])])
s.ar(850,77,850,100,BL,1.6)
P=100
s.row(142,'Next block','checks 1 to 7, one no',[('1 reports','complete, no halt',1),('2 train','no stop, no lift',1),('3 needed','track runs short',1),('4 clear, free','held by BEER-01',0),('5 its turn','queue of the plan',1),('6 right of way','no meet ahead',1),('7 turnouts','switches prove it',1)],('train waits',98,'box'),pitch=P,tail=24)
s.t(0,166,'keeps the train',12,GR)
s.t(118,184,'Drawn as contacts; each is a check in the program, run in every cycle. Case drawn: FREIGHT-01 before section 2, 142 to 154 s after the order.',12,GR)
s.t(0,232,'Go',13.5,INK,600); s.t(0,248,'to the end of the',12,GR); s.t(0,262,'last block given',12,GR)
chain(s,204,76,[(118,196,['speed','lower of limit and √(2 x b x d);','d: distance to the stop line,','b: braking of this train']),(338,164,['speed step','0 to 126, from a table','measured for each','locomotive']),(526,190,['command gate','one at a time; link, power,','halt and detectors checked','again just before sending']),(740,220,['command station, rails','the decoder of this','locomotive turns the step','into motor voltage'])])
s.t(118,300,'Stop line: 0.28 m before the next turnout. Limit 30 scale mph, 154 mm/s; car in front 20. A plan alone moves nothing: without a block given, d is 0.',12.5)
heads=['Section 2 at B, after the order','Before 33 s','33 s','50 s','88 s','96 s']
rows=[('Event','plan in force','block given','head enters','tail out','given back'),
('Detector of the block','clear','clear','occupied','clear','clear'),
('Held by','nobody','BEER-02','BEER-02','BEER-02: tail not yet proven','nobody'),
('What decides','check 3: not needed yet','all seven say yes','detector finds the head','clear alone gives nothing back','next block has the head'),
('Queue','BEER-02, BEER-01, FREIGHT-01','the same','the same','the same','BEER-01, FREIGHT-01')]
left=[('Report late:','after 1.3 x the distance due + 0.42 m the train is planned as standing for 60 s; after 2.0 x + 0.83 m every train holds.'),
('Detection nobody can explain:','every train holds until an operator has settled it.'),
('Block given, then no longer clear:','the train brakes to a stop before it.'),
('Plan fails the proof:','thrown away. The last proven plan stays; without one every train holds, new try after 5 s.')]
right=[('Right of way knows no plan','and wins over it. In the example the beer arrives after 423 s instead of 400 s. Proposed: a proven plan decides who goes first; blocks and turnouts stay checked.'),
('Not covered: overrun of the stop line.','Nothing stops a train there except its speed order. The simulation takes the stop for granted.'),
('Not known yet:','speed tables, braking and acceleration of every locomotive. The command gate is written and sends nothing.'),
('Not through this program:','emergency stop, lift and hatch relays.')]
h=ladder_page('Dispatcher: How a Plan Becomes a Train Movement',s,heads,rows,(200,178,120,142,176,None),left,right,'Example from the simulation, Phase 3 of the present map; the track plan is not chosen. Cheapest: lowest sum of weighted seconds until every beer is delivered, plus small amounts for other trains. The search can miss the best plan: one ten times wider gave 5 % better delivery times in 32 cases. “Clear” counts only once the detector cable check exists; until then no train runs automatically. Cycle 1 s in the simulation. Program written and simulated, not connected to trains.',gap=0)
finish(__file__,h)
