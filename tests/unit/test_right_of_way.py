"""Tests for the right-of-way planner and its simulator (right_of_way.py), on the 4' x 8' oval's real
track connections (kitt/layouts/oval-4x8/block_signals.toml). Pure planning: nothing is sent."""

import ast
import itertools
import pathlib
import unittest

from services.pi_services import link_layout as lay
from services.pi_services import right_of_way as rw

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
TURNOUTS = ("T1", "T2", "T3", "T4")


def topology() -> rw.Topology:
    return rw.Topology(lay.load_layout(OVAL).signals)


TOPO = topology()
ALL_CLEAR = {b: rw.CLEAR for b in TOPO.blocks}
CLOSED = {t: rw.STRAIGHT for t in TURNOUTS}
IR_CLEAR = {t: True for t in TURNOUTS}


def beer(cab, block, leaving, **kw):
    return rw.Train(cab, 1, block, leaving, kind="beer", **kw)


def freight(cab, block, leaving, **kw):
    return rw.Train(cab, 2, block, leaving, kind="freight", **kw)


class SafetyChecks:
    """Invariants every plan and every simulated step must keep."""

    def check_plan(self, p: rw.Plan, trains, occupancy, ir) -> None:
        at = {t.block: t.cab for t in trains if t.block}
        manual = {t.cab for t in trains if t.manual}
        entering = [tp.next_block for tp in p.trains.values() if tp.speed_allowed]
        self.assertEqual(len(entering), len(set(entering)), "two trains sent into one block")
        if p.halt:
            self.assertEqual(entering, [], "a train sent on during a halt")
            self.assertEqual(p.throws, (), "a turnout thrown during a halt")
        for tp in p.trains.values():
            if tp.speed_allowed:
                state = occupancy.get(tp.next_block, rw.UNKNOWN)
                if tp.cab in manual and state == rw.UNKNOWN:
                    self.assertIn("UNKNOWN", tp.warning, tp)          # by hand into UNKNOWN: with a warning
                else:
                    self.assertEqual(state, rw.CLEAR, tp)
                self.assertNotIn(tp.next_block, at, tp)
                self.assertIn(tp.action, (rw.PROCEED, rw.DIVERT))
            else:
                self.assertIn(tp.action, (rw.HOLD, rw.WAIT))
            self.assertTrue(tp.reason)
        for turnout, _, _ in p.throws:
            self.assertIs(ir.get(turnout), True, f"{turnout} thrown without its IR sensor confirming it clear")

    def run_sim(self, trains, occupancy=None, turnouts=None, ir=None, steps=8, **kw):
        occupancy = dict(ALL_CLEAR if occupancy is None else occupancy)
        ir = IR_CLEAR if ir is None else ir
        snaps = rw.simulate(TOPO, trains, occupancy, CLOSED if turnouts is None else turnouts, ir, steps, **kw)
        for snap in snaps:
            blocks = [b for b in snap.blocks.values() if b]
            self.assertEqual(len(blocks), len(set(blocks)), f"step {snap.step}: two trains in one block")
            placed = [rw.Train(c, block=b) for c, b in snap.blocks.items()]
            self.check_plan(snap.plan, placed, snap.occupancy, ir)
        for before, after in zip(snaps, snaps[1:]):
            for cab, block in after.blocks.items():
                if block != before.blocks[cab]:
                    tp = before.plan.trains[cab]
                    self.assertTrue(tp.speed_allowed and tp.next_block == block, (cab, before.step))
        return snaps


class TopologyTests(unittest.TestCase):
    def test_the_two_passing_places_on_the_oval(self) -> None:
        self.assertEqual({(s.main, s.bypass) for s in TOPO.sections},
                         {("north_main", "north_bypass"), ("south_main", "south_bypass")})
        self.assertEqual(TOPO.section_of["north_bypass"].turnouts, ("T1", "T2"))

    def test_routes_name_the_turnout_positions(self) -> None:
        routes = {r.block: r.needs for r in TOPO.routes("west_curve", "A")}
        self.assertEqual(routes, {"north_main": (("T1", rw.STRAIGHT),), "north_bypass": (("T1", rw.DIVERGING),)})
        self.assertEqual([(r.block, r.needs) for r in TOPO.routes("north_bypass", "B")],
                         [("east_curve", (("T2", rw.DIVERGING),))])

    def test_direction_from_the_block_it_came_from(self) -> None:
        self.assertEqual(TOPO.leaving_end("west_curve", "south_main"), "A")
        self.assertEqual(TOPO.leaving_end("west_curve", "north_bypass"), "B")
        self.assertIsNone(TOPO.leaving_end("west_curve", None))
        self.assertIsNone(TOPO.leaving_end(None, "west_curve"))

    def test_priorities(self) -> None:
        self.assertEqual([rw.priority_of(k, on_delivery=True) for k in ("beer", "Freight", "passenger", "", None,
                                                                        "coal")],
                         [1, 2, 3, None, None, None])
        # Owner, 2026-12-12: a beer train off a delivery ranks as freight.
        self.assertEqual([rw.priority_of(k) for k in ("beer", " Beer ", "freight", "passenger")], [2, 2, 2, 3])
        self.assertEqual(rw.yield_banner("688 (freight)"),
                         "YIELDING RIGHT OF WAY to 688 (freight): control returns when it has passed")


class HeadOnTests(SafetyChecks, unittest.TestCase):
    def test_lower_priority_turns_into_the_bypass(self) -> None:
        trains = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)
        self.assertEqual(p.notices, ("688 yields right of way to 6313",))
        y, w = p.trains[688], p.trains[6313]
        self.assertEqual((y.action, y.next_block, y.bypass, y.yields_to), (rw.DIVERT, "north_bypass", "north_bypass", 6313))
        self.assertEqual(p.throws, (("T2", rw.DIVERGING, 688),))
        self.assertEqual((w.action, w.next_block, w.yields_to), (rw.PROCEED, "north_main", None))
        self.assertIn("6313 (PRECIOUS CARGO)", y.reason)

    def test_the_other_way_round(self) -> None:
        trains = [freight(6313, "west_curve", "A"), beer(688, "east_curve", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual(p.notices, ("6313 yields right of way to 688",))
        self.assertEqual((p.trains[6313].next_block, p.trains[6313].yields_to), ("north_bypass", 688))
        self.assertEqual(p.throws, (("T1", rw.DIVERGING, 6313),))
        self.assertEqual(p.trains[688].next_block, "north_main")

    def test_the_yielder_holds_in_the_bypass_until_the_other_has_passed(self) -> None:
        trains = [beer(6313, "south_main", "A"), freight(688, "east_curve", "A")]
        snaps = self.run_sim(trains, steps=4)
        self.assertEqual(snaps[1].blocks, {6313: "west_curve", 688: "north_bypass"})
        held = snaps[1].plan.trains[688]
        self.assertEqual((held.action, held.yields_to), (rw.HOLD, 6313))
        self.assertIn("until 6313 has passed", held.reason)
        self.assertEqual(snaps[2].blocks, {6313: "north_main", 688: "north_bypass"})
        self.assertEqual(snaps[3].blocks, {6313: "east_curve", 688: "west_curve"})   # passed: both go on

    def test_the_winner_waits_in_the_passing_place_for_the_yielder(self) -> None:
        trains = [beer(6313, "north_main", "B"), freight(688, "east_curve", "A")]
        snaps = self.run_sim(trains, steps=3)
        p = snaps[0].plan
        self.assertEqual((p.trains[688].action, p.trains[688].next_block), (rw.DIVERT, "north_bypass"))
        self.assertEqual(p.trains[6313].action, rw.HOLD)
        self.assertIn("until the other train is in north_bypass", p.trains[6313].reason)
        self.assertEqual(snaps[1].blocks, {6313: "north_main", 688: "north_bypass"})
        self.assertEqual(snaps[2].blocks, {6313: "east_curve", 688: "west_curve"})

    def test_a_yielder_already_in_a_passing_place_holds_there(self) -> None:
        trains = [beer(6313, "north_main", "B"), freight(688, "south_main", "B")]   # meet round the east
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual((p.trains[688].action, p.trains[688].yields_to), (rw.HOLD, 6313))
        self.assertEqual((p.trains[6313].action, p.trains[6313].next_block), (rw.PROCEED, "east_curve"))
        snaps = self.run_sim(trains, steps=3)
        self.assertEqual(snaps[2].blocks, {6313: "south_bypass", 688: "south_main"})

    def test_equal_priority_the_one_closer_to_a_free_passing_place_gives_way(self) -> None:
        # 645 on the west curve heading north; 688 in south main heading east (round to the north):
        # 688 is already in a passing place, so it gives way there.
        trains = [freight(645, "west_curve", "A"), freight(688, "south_main", "B")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual(p.notices, ("688 yields right of way to 645",))
        self.assertEqual(p.trains[688].action, rw.HOLD)
        self.assertIn("closer to a free passing place", p.trains[688].reason)
        self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)

    def test_equal_priority_and_equal_distance_the_lower_number_gives_way(self) -> None:
        trains = [freight(688, "west_curve", "A"), freight(645, "east_curve", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual(p.notices, ("645 yields right of way to 688",))
        self.assertEqual(p.trains[645].next_block, "north_bypass")
        # no type at all is the lowest priority, and gives way to a typed train
        untyped = [rw.Train(10, None, "west_curve", "A"), rw.Train(3176, 3, "east_curve", "A", kind="passenger")]
        self.assertEqual(rw.plan(TOPO, untyped, ALL_CLEAR, CLOSED, IR_CLEAR).notices, ("10 yields right of way to 3176",))

    def test_bypass_already_occupied_both_hold(self) -> None:
        occupancy = dict(ALL_CLEAR, north_bypass=rw.OCCUPIED)          # acknowledged by an admin: an obstacle
        trains = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A")]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, acknowledged=("north_bypass",))
        self.check_plan(p, trains, occupancy, IR_CLEAR)
        for cab in (6313, 688):
            self.assertEqual(p.trains[cab].action, rw.HOLD)
            self.assertIn("no free passing place", p.trains[cab].reason)
        self.assertEqual(p.trains[688].yields_to, 6313)
        self.assertEqual(p.throws, ())

    def test_bypass_occupied_uses_a_farther_free_one(self) -> None:
        occupancy = dict(ALL_CLEAR, north_bypass=rw.OCCUPIED)
        trains = [beer(6313, "south_main", "B"), freight(688, "north_main", "B")]   # meet round the east
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, acknowledged=("north_bypass",))
        self.assertEqual(p.notices, ("688 yields right of way to 6313",))
        self.assertEqual((p.trains[688].action, p.trains[688].next_block, p.trains[688].bypass),
                         (rw.DIVERT, "east_curve", "south_bypass"))
        self.assertEqual(p.trains[6313].action, rw.HOLD)            # waits in south main for 688
        self.check_plan(p, trains, occupancy, IR_CLEAR)
        self.run_sim(trains, occupancy, steps=5, acknowledged=("north_bypass",))

    def test_ir_sensor_unknown_holds_the_yielder_and_throws_nothing(self) -> None:
        trains = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A")]
        for ir in ({}, {t: None for t in TURNOUTS}, {t: False for t in TURNOUTS}):
            p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, ir)
            self.check_plan(p, trains, ALL_CLEAR, ir)
            self.assertEqual(p.throws, ())
            self.assertEqual((p.trains[688].action, p.trains[688].yields_to), (rw.HOLD, 6313))
            self.assertIn("IR foul sensor", p.trains[688].reason)
            self.assertEqual(p.trains[6313].next_block, "north_main")     # set already: no throw needed
        snaps = self.run_sim(trains, ir={}, steps=4)
        self.assertEqual(snaps[-1].blocks, {6313: "north_main", 688: "east_curve"})   # both held, apart
        self.assertIn("until the other train is in north_bypass", snaps[-1].plan.trains[6313].reason)

    def test_unknown_turnout_position_needs_a_throw(self) -> None:
        trains = [beer(6313, "west_curve", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, {}, {})
        self.assertEqual(p.trains[6313].action, rw.HOLD)
        self.assertIn("T1 would have to be set straight", p.trains[6313].reason)


class FollowAndThreeTrainTests(SafetyChecks, unittest.TestCase):
    def test_follower_waits_and_does_not_overtake(self) -> None:
        trains = [freight(688, "west_curve", "A"), freight(645, "north_main", "B", moving=False)]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual(p.trains[688].action, rw.WAIT)
        self.assertIn("no overtaking", p.trains[688].reason)
        self.assertIsNone(p.trains[688].next_block)                    # not into the free bypass beside it
        snaps = self.run_sim(trains, steps=3)
        self.assertEqual(snaps[-1].blocks[688], "west_curve")

    def test_follower_goes_on_when_the_leader_moves_away(self) -> None:
        trains = [freight(688, "west_curve", "A"), beer(6313, "north_main", "B")]
        snaps = self.run_sim(trains, steps=3)
        self.assertEqual(snaps[0].plan.trains[688].action, rw.WAIT)
        self.assertEqual(snaps[1].blocks, {688: "west_curve", 6313: "east_curve"})
        self.assertEqual(snaps[2].blocks, {688: "north_main", 6313: "south_main"})

    def test_same_direction_in_one_passing_place_the_lower_priority_waits(self) -> None:
        trains = [freight(688, "north_bypass", "B"), beer(6313, "north_main", "B")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual(p.trains[688].action, rw.WAIT)
        self.assertEqual(p.trains[6313].action, rw.PROCEED)

    def test_three_trains(self) -> None:
        trains = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A"),
                  rw.Train(3176, 3, "south_main", "A", kind="passenger")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)
        self.assertIn("688 yields right of way to 6313", p.notices)
        self.assertEqual(p.trains[3176].action, rw.WAIT)                # behind 6313 on the west curve
        self.assertEqual(p.trains[688].next_block, "north_bypass")
        snaps = self.run_sim(trains, steps=10)
        self.assertTrue(any(s.plan.trains[688].yields_to == 6313 for s in snaps))

    def test_many_scenarios_keep_the_safety_rules(self) -> None:
        places = [("west_curve", "A"), ("east_curve", "A"), ("south_main", "B"), ("north_bypass", "A"),
                  ("south_bypass", "A"), ("north_main", "B")]
        count = 0
        for (a, b, c) in itertools.permutations(places, 3):
            for prio in ((1, 2, 3), (2, 2, 2), (3, None, 1)):
                trains = [rw.Train(6313, prio[0], *a), rw.Train(688, prio[1], *b), rw.Train(645, prio[2], *c)]
                for ir in (IR_CLEAR, {}):
                    self.run_sim(trains, ir=ir, steps=6)
                    count += 1
        self.assertGreater(count, 500)


class UnknownAndDebugTests(SafetyChecks, unittest.TestCase):
    def test_unknown_location_keeps_others_away(self) -> None:
        occupancy = dict(ALL_CLEAR, east_curve=rw.OCCUPIED)           # something there, nobody claims it
        trains = [beer(6313, "west_curve", "A"), rw.Train(688, 2, None, None)]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, occupancy, IR_CLEAR)
        self.assertEqual(p.trains[688].action, rw.HOLD)
        self.assertIn("does not know where 688 is", p.trains[688].reason)
        self.assertEqual(p.trains[6313].action, rw.HOLD)              # north main is next to the east curve
        self.assertIn("688", p.trains[6313].reason)

    def test_unknown_location_with_no_candidate_block_holds_everyone(self) -> None:
        trains = [beer(6313, "west_curve", "A"), rw.Train(688, 2, None, None)]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertFalse(any(tp.speed_allowed for tp in p.trains.values()))
        self.assertTrue(p.notes)

    def test_unknown_direction_blocks_both_ways(self) -> None:
        trains = [beer(6313, "west_curve", "A"), freight(688, "east_curve", None),
                  rw.Train(645, 2, "south_bypass", "B")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)
        self.assertEqual(p.trains[688].action, rw.HOLD)
        self.assertIn("which way 688 is heading", p.trains[688].reason)
        for cab in (6313, 645):
            self.assertFalse(p.trains[cab].speed_allowed, cab)
            self.assertIn("688", p.trains[cab].reason)

    def test_todays_layout_nothing_known_nothing_moves(self) -> None:
        trains = [beer(6313, "west_curve", "A")]
        p = rw.plan(TOPO, trains, {"west_curve": rw.OCCUPIED}, {}, {})
        self.assertFalse(p.trains[6313].speed_allowed)
        self.assertIn("not known to be clear", p.trains[6313].reason)

    def test_rules_off_only_in_debug(self) -> None:
        trains = [freight(688, "west_curve", "A", rules_enabled=False), beer(6313, "east_curve", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertIn("688 yields right of way to 6313", p.notices)       # not in debug: rules stay on
        self.assertTrue(any("only in debug" in n for n in p.notes))
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR, rules_on=False)
        self.assertTrue(any("only in debug" in n for n in p.notes))
        debug = [freight(688, "west_curve", "A", rules_enabled=False, debug=True), beer(6313, "east_curve", "A")]
        p = rw.plan(TOPO, debug, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.assertEqual(p.notices, ("6313 yields right of way to 688",))   # the debug train never gives way

    def test_rules_off_in_debug_still_never_enters_an_occupied_block(self) -> None:
        cases = [
            ([freight(688, "west_curve", "A"), freight(645, "north_main", "A")], ALL_CLEAR),
            ([freight(688, "west_curve", "A"), freight(645, "north_main", "A")], dict(ALL_CLEAR, north_bypass=rw.OCCUPIED)),
            ([freight(688, "west_curve", "A")], dict(ALL_CLEAR, north_main=rw.OCCUPIED, north_bypass=rw.UNKNOWN)),
            ([freight(688, "west_curve", "A"), freight(645, "east_curve", "A")], ALL_CLEAR),
        ]
        for trains, occupancy in cases:
            debug = [rw.Train(t.cab, t.priority, t.block, t.leaving, rules_enabled=False, debug=True) for t in trains]
            ack = [b for b, state in occupancy.items() if state == rw.OCCUPIED]    # admin-acknowledged obstacles
            for ir in (IR_CLEAR, {}):
                p = rw.plan(TOPO, debug, occupancy, CLOSED, ir, rules_on=False, debug=True, acknowledged=ack)
                self.check_plan(p, debug, occupancy, ir)
                self.assertEqual(p.notices, ())
                self.assertEqual(p.halt, "")
                self.run_sim(debug, occupancy, ir=ir, steps=6, rules_on=False, debug=True, acknowledged=ack)
        # with the rules off, 688 may pass the stopped 645 on the free bypass (with T1 confirmed clear)
        trains = [rw.Train(688, 2, "west_curve", "A", rules_enabled=False, debug=True),
                  rw.Train(645, 2, "north_main", "A", moving=False, rules_enabled=False, debug=True)]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR, rules_on=False, debug=True)
        self.assertEqual(p.trains[688].next_block, "north_bypass")
        self.assertEqual(p.trains[645].action, rw.HOLD)


class StoppedPassedAndScopeTests(SafetyChecks, unittest.TestCase):
    def test_a_stopped_higher_priority_train_is_an_obstacle_not_a_meeting(self) -> None:
        trains = [beer(6313, "north_main", "B", moving=False), freight(645, "east_curve", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)
        self.assertEqual(p.notices, ())
        self.assertIsNone(p.yields_to(645))
        self.assertEqual(p.trains[6313].action, rw.HOLD)
        self.assertIsNone(p.trains[6313].next_block)                     # nothing planned for a stopped train
        self.assertFalse([t for t in p.throws if t[2] == 6313])
        snaps = self.run_sim(trains, steps=8)
        self.assertFalse(any(s.plan.yields_to(645) for s in snaps))

    def test_trains_passing_in_one_passing_place_have_passed(self) -> None:
        trains = [freight(688, "north_bypass", "B"), beer(6313, "north_main", "A")]
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)
        self.assertIsNone(p.yields_to(688))
        self.assertEqual(p.notices, ())
        self.assertTrue(p.trains[688].speed_allowed)
        self.assertTrue(p.trains[6313].speed_allowed)

    def test_rules_off_for_the_whole_plan_reaches_only_debug_trains(self) -> None:
        trains = [freight(645, "west_curve", "A", rules_enabled=False, debug=True), beer(6313, "east_curve", "A")]
        for rules_on in (True, False):
            p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR, rules_on=rules_on, debug=True)
            self.check_plan(p, trains, ALL_CLEAR, IR_CLEAR)
            self.assertEqual(p.notices, ("6313 yields right of way to 645",), rules_on)
            self.assertEqual(p.trains[6313].next_block, "north_bypass")


class UnaccountedDetectionHaltTests(SafetyChecks, unittest.TestCase):
    """Owner, 2026-12-11: a detector reporting a train where no train is accounted for halts
    everything until an admin acknowledges it."""

    def test_a_ghost_detection_halts_every_train_and_throws_nothing(self) -> None:
        occupancy = dict(ALL_CLEAR, north_main=rw.OCCUPIED, west_curve=rw.OCCUPIED)
        trains = [freight(688, "west_curve", "A"), beer(6313, "south_bypass", "A")]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR)
        self.check_plan(p, trains, occupancy, IR_CLEAR)
        self.assertEqual(p.unaccounted, ("north_main",))
        for text in ("HALT", "north_main", "<!>", "track power stays on", "admin mode"):
            self.assertIn(text, p.halt)
        self.assertEqual(p.throws, ())
        self.assertEqual(p.notices, ())
        for tp in p.trains.values():
            self.assertEqual((tp.action, tp.speed_allowed), (rw.HOLD, False))
            self.assertEqual(tp.reason, p.halt)
        self.assertIn(p.halt, rw.describe(p))

    def test_the_halt_holds_debug_and_hand_driven_trains_too(self) -> None:
        occupancy = dict(ALL_CLEAR, north_main=rw.OCCUPIED, west_curve=rw.OCCUPIED)
        trains = [rw.Train(688, 2, "west_curve", "A", rules_enabled=False, debug=True, manual=True)]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, rules_on=False, debug=True)
        self.assertTrue(p.halt)
        self.assertFalse(p.trains[688].speed_allowed)

    def test_an_acknowledged_detection_is_an_obstacle(self) -> None:
        occupancy = dict(ALL_CLEAR, north_main=rw.OCCUPIED, west_curve=rw.OCCUPIED)
        trains = [freight(688, "west_curve", "A")]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, acknowledged=("north_main",))
        self.assertEqual(p.halt, "")
        self.assertEqual(p.trains[688].next_block, "north_bypass")     # round it, never into it
        self.check_plan(p, trains, occupancy, IR_CLEAR)

    def test_the_block_behind_a_train_is_its_tail_through_the_turnouts_as_set(self) -> None:
        trains = [beer(6313, "north_main", "B")]                       # came from the west curve over T1
        occupancy = dict(ALL_CLEAR, north_main=rw.OCCUPIED, west_curve=rw.OCCUPIED)
        self.assertEqual(rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR).halt, "")
        thrown = dict(CLOSED, T1=rw.DIVERGING)                         # T1 set for the bypass: not its tail
        self.assertEqual(rw.plan(TOPO, trains, occupancy, thrown, IR_CLEAR).unaccounted, ("west_curve",))
        ahead = dict(ALL_CLEAR, north_main=rw.OCCUPIED, east_curve=rw.OCCUPIED)    # ahead of it: never a tail
        self.assertEqual(rw.plan(TOPO, trains, ahead, CLOSED, IR_CLEAR).unaccounted, ("east_curve",))

    def test_a_lost_train_explains_one_group_of_detections_only(self) -> None:
        lost = [rw.Train(688, 2, None, None)]
        one = dict(ALL_CLEAR, east_curve=rw.OCCUPIED, north_main=rw.OCCUPIED)   # next to each other (T2)
        self.assertEqual(rw.plan(TOPO, lost, one, CLOSED, IR_CLEAR).halt, "")     # it may be there
        for two in (dict(ALL_CLEAR, east_curve=rw.OCCUPIED, west_curve=rw.OCCUPIED),
                    dict(ALL_CLEAR, north_main=rw.OCCUPIED, north_bypass=rw.OCCUPIED)):   # side by side
            self.assertEqual(len(rw.plan(TOPO, lost, two, CLOSED, IR_CLEAR).unaccounted), 2)
        both = lost + [rw.Train(645, 2, None, None)]
        self.assertEqual(rw.plan(TOPO, both, two, CLOSED, IR_CLEAR).halt, "")    # two lost trains may be there

    def test_nothing_moves_in_a_simulated_halt(self) -> None:
        occupancy = dict(ALL_CLEAR, east_curve=rw.OCCUPIED)
        snaps = self.run_sim([beer(6313, "west_curve", "A")], occupancy, steps=3)
        self.assertTrue(all(s.plan.halt and s.blocks == {6313: "west_curve"} for s in snaps))

    def test_the_occupancy_engines_halt_is_the_one_latch(self) -> None:
        """occupancy.py keeps the HALT latch: given, the plan uses it and does not look for itself."""
        occupancy = dict(ALL_CLEAR, north_main=rw.OCCUPIED, west_curve=rw.OCCUPIED)
        trains = [freight(688, "west_curve", "A")]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, halt="")       # the engine accounts for it
        self.assertEqual(p.halt, "")
        self.assertEqual(p.trains[688].next_block, "north_bypass")         # still never into north_main
        self.check_plan(p, trains, occupancy, IR_CLEAR)
        text = "HALT: a test reason. Would stop every loco (<!>); track power stays on."
        p = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR, halt=text)  # nothing occupied: the engine halts
        self.assertEqual(p.halt, text)
        self.assertEqual(p.throws, ())
        self.assertTrue(all(not tp.speed_allowed for tp in p.trains.values()))


class ManualDrivingIntoUnknownTests(SafetyChecks, unittest.TestCase):
    """Owner, 2026-12-11: by hand a train may enter a block whose occupancy is UNKNOWN, with a warning;
    anything automatic needs known occupancy; a block known to be occupied is never entered."""

    TODAY = dict({b: rw.UNKNOWN for b in TOPO.blocks}, west_curve=rw.OCCUPIED)    # one detector

    def test_by_hand_into_unknown_with_a_warning(self) -> None:
        for kw in ({}, {"debug": True, "rules_enabled": False}):
            trains = [beer(6313, "west_curve", "A", manual=True, **kw)]
            p = rw.plan(TOPO, trains, self.TODAY, CLOSED, IR_CLEAR, rules_on=not kw, debug=bool(kw))
            self.check_plan(p, trains, self.TODAY, IR_CLEAR)
            tp = p.trains[6313]
            self.assertEqual((tp.action, tp.next_block), (rw.PROCEED, "north_main"), kw)
            self.assertIn("UNKNOWN", tp.warning)
            self.assertIn("north_main", tp.warning)
            self.assertIn(tp.warning, tp.reason)

    def test_automatic_moves_need_known_occupancy(self) -> None:
        p = rw.plan(TOPO, [beer(6313, "west_curve", "A")], self.TODAY, CLOSED, IR_CLEAR)
        self.assertFalse(p.trains[6313].speed_allowed)
        self.assertIn("not known to be clear", p.trains[6313].reason)
        self.assertEqual(p.trains[6313].warning, "")

    def test_a_known_occupied_block_is_never_entered_by_hand(self) -> None:
        occupancy = dict(self.TODAY, north_main=rw.OCCUPIED)
        trains = [beer(6313, "west_curve", "A", manual=True, debug=True, rules_enabled=False)]
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, rules_on=False, debug=True,
                    acknowledged=("north_main",))
        self.assertEqual(p.trains[6313].next_block, "north_bypass")    # round it (UNKNOWN, with a warning)
        self.assertIn("UNKNOWN", p.trains[6313].warning)
        occupancy = dict(occupancy, north_bypass=rw.OCCUPIED)
        p = rw.plan(TOPO, trains, occupancy, CLOSED, IR_CLEAR, rules_on=False, debug=True,
                    acknowledged=("north_main", "north_bypass"))
        self.assertFalse(p.trains[6313].speed_allowed)
        self.assertIn("north_main is occupied", p.trains[6313].reason)
        held = [beer(6313, "west_curve", "A", manual=True), freight(688, "north_main", "A", moving=False)]
        p = rw.plan(TOPO, held, self.TODAY, CLOSED, IR_CLEAR)
        self.assertNotEqual(p.trains[6313].next_block, "north_main")    # holds a train: never by hand either
        self.check_plan(p, held, self.TODAY, IR_CLEAR)

    def test_a_known_clear_route_is_preferred_and_diverts_need_known_tracks(self) -> None:
        occupancy = dict(ALL_CLEAR, north_main=rw.UNKNOWN)
        trains = [beer(6313, "west_curve", "A", manual=True)]
        p = rw.plan(TOPO, trains, occupancy, dict(CLOSED, T1=rw.DIVERGING), IR_CLEAR)
        self.assertEqual((p.trains[6313].next_block, p.trains[6313].warning), ("north_bypass", ""))
        # giving way is automatic: a passing place with an UNKNOWN track is not used, even by hand
        meet = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A", manual=True)]
        occupancy = dict(ALL_CLEAR, north_bypass=rw.UNKNOWN)
        p = rw.plan(TOPO, meet, occupancy, CLOSED, IR_CLEAR)
        self.assertEqual(p.trains[688].action, rw.HOLD)
        self.assertIn("no free passing place", p.trains[688].reason)


class MeetKeepsItsDecisionTests(SafetyChecks, unittest.TestCase):
    """Owner, 2026-12-11: a priority change applies to the next meet; a meet already being resolved
    keeps its decision until both trains are clear, and no turnout is re-thrown because of it."""

    T2_SET = dict(CLOSED, T2=rw.DIVERGING)              # already set for 688 to go into the north bypass

    def test_a_priority_swap_mid_meet_keeps_the_yielder_and_throws_nothing(self) -> None:
        first = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A")]
        p1 = rw.plan(TOPO, first, ALL_CLEAR, self.T2_SET, IR_CLEAR)
        self.assertEqual((p1.trains[688].action, p1.trains[688].next_block), (rw.DIVERT, "north_bypass"))
        self.assertEqual(p1.throws, ())
        self.assertEqual(p1.meets, (rw.Meet(6313, 688, "north_main|north_bypass", "north_bypass"),))
        swapped = [freight(6313, "west_curve", "A"), beer(688, "east_curve", "A")]
        fresh = rw.plan(TOPO, swapped, ALL_CLEAR, self.T2_SET, IR_CLEAR)
        self.assertEqual(fresh.yields_to(6313), 688)                    # with no memory it would flip
        p2 = rw.plan(TOPO, swapped, ALL_CLEAR, self.T2_SET, IR_CLEAR, meets=p1.meets)
        self.check_plan(p2, swapped, ALL_CLEAR, IR_CLEAR)
        self.assertEqual(p2.yields_to(688), 6313)
        self.assertIsNone(p2.yields_to(6313))
        self.assertEqual((p2.trains[688].next_block, p2.trains[6313].next_block), ("north_bypass", "north_main"))
        self.assertEqual(p2.throws, ())
        self.assertEqual(p2.meets, p1.meets)
        self.assertTrue(any("next meet" in n for n in p2.notes))

    def test_the_decision_holds_while_one_train_stands_and_ends_once_they_have_passed(self) -> None:
        start = [beer(6313, "south_main", "A"), freight(688, "east_curve", "A")]
        p = rw.plan(TOPO, start, ALL_CLEAR, CLOSED, IR_CLEAR)
        standing = [freight(6313, "south_main", "A", moving=False), beer(688, "east_curve", "A")]
        kept = rw.plan(TOPO, standing, ALL_CLEAR, CLOSED, IR_CLEAR, meets=p.meets)
        self.assertEqual(kept.meets, p.meets)                          # carried while 6313 stands
        passing = [freight(6313, "north_main", "B"), beer(688, "north_bypass", "A")]
        kept = rw.plan(TOPO, passing, ALL_CLEAR, CLOSED, IR_CLEAR, meets=p.meets)
        self.assertEqual(kept.meets, p.meets)                          # passing each other in the section
        passed = [freight(6313, "east_curve", "B"), beer(688, "west_curve", "B")]
        later = rw.plan(TOPO, passed, ALL_CLEAR, CLOSED, IR_CLEAR, meets=kept.meets)
        self.assertEqual(later.notices, ("6313 yields right of way to 688",))   # round the far side: a new meet
        self.assertEqual(later.meets[0].section, "south_main|south_bypass")

    def test_a_meet_is_kept_while_a_train_is_not_located_for_a_moment(self) -> None:
        first = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A")]
        p1 = rw.plan(TOPO, first, ALL_CLEAR, self.T2_SET, IR_CLEAR)
        swapped = [freight(6313, "west_curve", "A"), beer(688, "east_curve", "A")]     # an admin swaps priorities
        p2 = rw.plan(TOPO, swapped, ALL_CLEAR, self.T2_SET, IR_CLEAR, meets=p1.meets)
        for gap in ([freight(6313, "west_curve", None), beer(688, "east_curve", "A")],    # heading not known
                    [freight(6313, "west_curve", "A"), beer(688, None, None)]):          # location not known
            p3 = rw.plan(TOPO, gap, ALL_CLEAR, self.T2_SET, IR_CLEAR, meets=p2.meets)
            self.assertEqual(p3.meets, p1.meets)
            p4 = rw.plan(TOPO, swapped, ALL_CLEAR, self.T2_SET, IR_CLEAR, meets=p3.meets)
            self.check_plan(p4, swapped, ALL_CLEAR, IR_CLEAR)
            self.assertEqual(p4.yields_to(688), 6313)                     # the yield did not flip
            self.assertIsNone(p4.yields_to(6313))
            self.assertEqual(p4.throws, ())                               # and T2 is not re-thrown

    def test_a_meet_ends_once_they_have_passed_with_the_yielder_still_in_the_bypass(self) -> None:
        occ, points = ALL_CLEAR, dict(CLOSED, T1=rw.DIVERGING)
        p1 = rw.plan(TOPO, [beer(6313, "east_curve", "A"), freight(688, "west_curve", "A")], occ, CLOSED, IR_CLEAR)
        self.assertEqual(p1.yields_to(688), 6313)
        waiting = [beer(6313, "east_curve", "A"), freight(688, "north_bypass", "B")]
        p2 = rw.plan(TOPO, waiting, occ, points, IR_CLEAR, meets=p1.meets)
        passing = [beer(6313, "north_main", "A"), freight(688, "north_bypass", "B")]
        p3 = rw.plan(TOPO, passing, occ, points, IR_CLEAR, meets=p2.meets)
        self.assertEqual(p3.meets, p1.meets)                              # still passing each other
        # 6313 has passed; 688 is still in the bypass. An admin now makes 688 priority 1.
        passed = [rw.Train(6313, 3, "west_curve", "B", kind="beer"), rw.Train(688, 1, "north_bypass", "B", kind="freight")]
        p4 = rw.plan(TOPO, passed, occ, points, IR_CLEAR, meets=p3.meets)
        fresh = rw.plan(TOPO, passed, occ, points, IR_CLEAR)
        self.assertEqual(p4.yields_to(6313), 688)                         # a new meet, with the new priorities
        self.assertEqual(p4.yields_to(6313), fresh.yields_to(6313))
        self.assertNotIn("decided when this meet began", p4.trains[688].reason)
        self.assertFalse(any("passes 6313 on north_main" in p4.trains[c].reason for c in (688, 6313)))

    def test_a_meet_ends_when_the_gap_grows_even_if_the_pass_was_not_seen(self) -> None:
        occ, points = ALL_CLEAR, dict(CLOSED, T1=rw.DIVERGING)
        p1 = rw.plan(TOPO, [beer(6313, "east_curve", "A"), freight(688, "north_bypass", "B")], occ, points, IR_CLEAR)
        self.assertEqual(p1.yields_to(688), 6313)
        passed = [rw.Train(6313, 3, "west_curve", "B", kind="beer"), rw.Train(688, 1, "north_bypass", "B", kind="freight")]
        p2 = rw.plan(TOPO, passed, occ, points, IR_CLEAR, meets=p1.meets)
        self.assertEqual(p2.yields_to(6313), 688)

    def test_the_tie_break_does_not_flip_mid_meet(self) -> None:
        trains = [beer(6313, "west_curve", "A"), beer(3176, "east_curve", "A")]
        p1 = rw.plan(TOPO, trains, ALL_CLEAR, CLOSED, IR_CLEAR)
        yielder = p1.meets[0].yielder
        moved = [beer(6313, "south_bypass", "B"), beer(3176, "east_curve", "A")] if yielder == 6313 else trains
        p2 = rw.plan(TOPO, moved, ALL_CLEAR, CLOSED, IR_CLEAR, meets=p1.meets)
        self.assertEqual(p2.meets[0].yielder, yielder)

    def test_a_yielder_switched_to_rules_off_in_debug_no_longer_gives_way(self) -> None:
        first = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A")]
        p1 = rw.plan(TOPO, first, ALL_CLEAR, self.T2_SET, IR_CLEAR)
        off = [beer(6313, "west_curve", "A"), freight(688, "east_curve", "A", rules_enabled=False, debug=True)]
        p2 = rw.plan(TOPO, off, ALL_CLEAR, self.T2_SET, IR_CLEAR, debug=True, meets=p1.meets)
        self.assertEqual(p2.notices, ("6313 yields right of way to 688",))

    def test_the_simulator_carries_meets(self) -> None:
        snaps = self.run_sim([beer(6313, "south_main", "A"), freight(688, "east_curve", "A")], steps=3)
        self.assertEqual([s.plan.meets[0].yielder for s in snaps], [688, 688, 688])


class TypeNameTests(unittest.TestCase):
    def test_types_show_as_kitt_link_shows_them(self) -> None:
        from services.pi_services import link_locos as llo

        for kind in ("beer", "freight", "passenger"):
            self.assertEqual(rw.type_name(kind), llo.type_name(kind))
        self.assertEqual(beer(6313, "west_curve", "A").label, "6313 (PRECIOUS CARGO)")
        self.assertEqual(freight(688, "east_curve", "A").label, "688 (FREIGHT)")


class PlannerIsPureTests(unittest.TestCase):
    def test_no_device_no_sending(self) -> None:
        tree = ast.parse((REPO / "services" / "pi_services" / "right_of_way.py").read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for module in modules:
                    self.assertTrue(module in ("__future__", "dataclasses", "typing", "services.pi_services"), module)
            if isinstance(node, ast.Name):
                self.assertNotIn(node.id, ("open", "SerialTransport", "send_command"))


if __name__ == "__main__":
    unittest.main()
