import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','lib')); from mk import *
s=Lad(960,366); P=104
s.row(24,'Channel 1','24 V, 0.05 A',[('stop button','rest contact 1',1)],('KA',50,'coil'),pitch=P)
s.row(77,'Channel 2','24 V, 0.05 A',[('stop button','rest contact 2',1)],('KB',50,'coil'),pitch=P)
s.row(130,'Start path','of the safety relay',[('RESET A','press, release',0),('K-RUN','rest contact',1),('KA','rest contact',0),('KB','rest contact',0)],('start KA, KB',96,'box'),pitch=P)
s.row(183,'Motor supply','24 V, 3 A fuse',[('KA','output 1',1),('KB','output 1',1),('K-P','lift may move',0),('K-RUN','program alive',0)],('driver, motor: off',122,'box'),pitch=P)
s.row(236,'Brake coil','24 V, 1 A fuse',[('KA','output 2',1),('KB','output 2',1),('K-P','lift may move',0),('K-RUN','program alive',0),('transistor','lift program',0)],('brake: shut',88,'box'),pitch=P)
s.row(289,'Coils K-R1, K-R2','12 V, a line each',[('KA','outputs 3, 4',1),('KB','outputs 3, 4',1),('cart switch','one per line',1),('RELEASE','K-H, a pole each',1)],('K-R1, K-R2',84,'coil'),pitch=P)
s.row(342,'Rails at A','15 V DCC, both rails',[('K-R1','working contacts',1),('K-R2','working contacts',1)],('rails: live',92,'box'),pitch=P)
s.note(560,12,['Safety relay: one module, two relays inside','KA and KB each hold one contact in every output.','Either one alone opens motor, brake and both rail lines.'])
s.note(690,72,['Force-guided contacts','A welded working contact holds the rest','contact on the same bar open. That rest','contact lies in the start path: no RESET.'])
s.note(480,331,['Master stop: the same module, twice in a chain','SR-M opens K-S1, K-S2: 24 V of the machines. It also opens both channels','of SR-T, which opens K-T1, K-T2: 15 V to command station and booster.'],14)
heads=['','Train passes, lift parked','Pressed','Button turned out','RESET A','RELEASE from dispatcher']
rows=[('Channels 1, 2','closed','open, latched','closed','closed','closed'),
('KA, KB','in','out after 20 ms','out','in, once RESET is let go','in'),
('Motor, brake','off, shut','no supply, whatever K-P does','no supply','ready, K-P still out','ready, K-P still out'),
('K-R1, K-R2; rails','in; live','out; dead in 30 to 70 ms','out; dead','out; dead: K-H is open','tested singly, in; live'),
('K-H','in','out in 20 ms, by program','out','out','in')]
left=[('One contact of the button bridged or stuck:','the other channel drops its relay, and that one opens every output. The first relay stays in; its rest contact keeps the start path open.'),
('KA, KB or K-S welded:','the second contact in the same line cuts. RESET is refused. K-R1 or K-R2 welded: the other cuts, the lift gets no permission.'),
('Cable crushed, channels touch:','the module drops both relays and refuses RESET. A cut wire acts like a press.')]
right=[('RESET held or taped down:','no start. The module wants press and release.'),
('Not covered: button jammed or its contact block fallen off.','Both channels stay closed. Only a test press finds it: two of ten buttons at each run start, in turn.'),
('Not covered: a bridged contact in a loop with several buttons.','A second button opens both channels and clears the lock unseen.'),
('Not by wire: rails staying dead after RESET.','A program keeps K-H open. Two latching relays per place are recommended, not drawn yet.')]
h=ladder_page('Emergency Stop: How a Button Takes the Power off Motor and Rails',s,heads,rows,(112,146,176,122,170,None),left,right,'Drawn for the stop at A with a train passing and the lift parked; green has voltage. K-R1, K-R2, K-H, K-P: as on the page of the loading lift. Cart switch: waiting switch for K-R1, lower stop switch for K-R2. Times are allowances, not measured. Safety relay, button and brake not selected; the way the module finds touching channels is a condition of that choice. Designed, not fitted.')
finish(__file__,h)
