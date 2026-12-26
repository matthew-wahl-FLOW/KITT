"""replay_planner.py <planner folder> seed [seed...]: plays saved cases of the planner. With LOOK=1 it prints the state at each step where a train is asked to run the other end first"""
import sys, os
root = os.path.abspath(sys.argv[1]); seeds = [int(x) for x in sys.argv[2:]]; look = os.environ.get('LOOK')
sys.argv = [sys.argv[0], root]; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'engine'))
import stress_planner as sp
from tests.unit import traffic_sim as ts
if look:
    old = ts.Railway.other_end
    def other(self, car, advice):
        if advice.turn_round is not None:
            snap = self.report(car)
            print(self.now, car.name, 'asked', advice.turn_round, 'real', [tuple(s) for s in car.path], 'head %.1f' % car.head, 'v', car.v, 'covers', sorted(car.covers), 'tested', car.reverse_tested, 'due', car.due, 'at', car.reverse_at, '| planner sees', tuple(car.seen), 'entered', car.entered, car.seen_at, 'detected', sorted(snap.covers), 'off %.1f since %.1f' % (snap.seen_offset, snap.since_seen), 'standing', car.standing, advice.reason[:60], 'stop', advice.stop_at)
        old(self, car, advice)
    ts.Railway.other_end = other
for s in seeds:
    r = sp.case(s, {}); print(s, r['cls'] or 'ok', r.get('what'), 'orders', r['orders'], 'done', r['done'], 'hours', r['hours'], 'left', r.get('left'))
