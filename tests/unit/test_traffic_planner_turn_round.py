"""Traffic planner: a request to run the other end first stands only as long as the train is clear of the turnouts.

Found by the night shift, runs 5200056, 5200207 and 5800577. A beer train had just changed direction close to a
turnout. The planner asked it to change back, and the next report showed the train on the detector of that turnout.
The request was not looked at again: it stood until the drive side did it, on the turnout."""

from __future__ import annotations

import unittest
from dataclasses import replace

from services.pi_services import traffic_planner as tp
from tests.unit import traffic_sim as ts
from tests.unit.test_traffic_planner_beer import BEERS, at_loading, placed


def asked(**faults):
    """BEER-01 at the loading lift with a beer for B, asked to leave with its car first and not turned round yet."""
    r = placed({"BEER-01": ("WT", False)}, tested=BEERS, **{"reverse_time": 1e9, **faults})
    car = at_loading(r, "BEER-01")
    r.run(5)
    return r, car


class TheRequestIsLookedAtAgain(unittest.TestCase):
    def advice(self, r, car, **change):
        snap = r.snapshot()
        snap = replace(snap, trains=(replace(snap.trains[0], **change),))
        p = r.planner.propose(snap, r.last, r.permission(snap))
        return p, p.advice[car.name]

    def test_it_stands_while_the_train_is_clear(self):
        r, car = asked()
        p, a = self.advice(r, car)
        self.assertEqual((a.go, a.turn_round, dict(p.faults)), (False, ("WT", True), {}))

    def test_it_is_taken_back_when_a_detector_shows_the_train_on_a_turnout(self):
        for turnout in ("FE", "FW"):
            with self.subTest(turnout):
                r, car = asked()
                p, a = self.advice(r, car, covers=frozenset({"WT0", turnout}))
                self.assertIsNone(a.turn_round)
                self.assertNotIn(car.name, p.reversing)
                self.assertEqual(dict(p.faults), {})

    def test_it_is_taken_back_when_the_estimate_puts_the_train_on_a_turnout(self):
        r, car = asked()
        n = r.track.length["WT"]
        for head in (car.length + r.track.margin["WT"][1] - .5, n - r.track.margin["WT"][0] + .5):
            with self.subTest(head):
                self.assertIsNone(self.advice(r, car, seen_offset=head, since_seen=0.0)[1].turn_round)

    def test_it_is_not_asked_again_while_the_train_stands_there(self):
        r, car = asked()
        p, _ = self.advice(r, car, covers=frozenset({"WT0", "FE"}))
        for _ in range(60):
            snap = r.snapshot()
            snap = replace(snap, now=snap.now + 1, trains=(replace(snap.trains[0], covers=frozenset({"WT0", "FE"})),))
            r.now += 1
            p = r.planner.propose(snap, p, r.permission(snap))
            self.assertIsNone(p.advice[car.name].turn_round)


class AsFound(unittest.TestCase):
    """The place of run 5200207: 0.93 of a map unit (26 mm) between the train and the turnout after the last bend of WT."""

    def test_a_train_close_to_a_turnout_is_never_turned_round_on_it(self):
        r = placed({"BEER-01": ("WT", False)}, tested=BEERS, reverse_time=50)
        car = at_loading(r, "BEER-01")
        car.head = car.offset = r.track.length["WT"] - 53 + .93 + car.length
        r.last = None
        r.step()                                           # the detectors still show WT alone, as in the run
        r.last = replace(r.last, reversing={car.name: (("WT", True), r.now)})
        car.covers = {"WT0"}
        r.step()
        self.assertIn("FE", car.covers)                    # from now on they show the turnout too
        r.run(600, until_delivered=True)
        self.assertEqual((r.unsafe, list(r.delivered)), ([], [1]))


if __name__ == "__main__":
    unittest.main()
