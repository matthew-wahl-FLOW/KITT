"""Tests for the occupancy and train-tracking engine (services/pi_services/occupancy.py). Scenario
tests on the 4' x 8' oval and on small made-up tracks (a reversing loop), plus a randomized property
test with fixed seeds: the engine never says CLEAR for a block a simulated train is in, and never
halts a correct run. Pure logic: no window, no device, no clock. Then KITT LINK's tracker
(link_occupancy.py), fed with made-up tapped lines, and the files it shares, in a temporary folder."""

import pathlib
from dataclasses import replace
import random
import tempfile
import unittest

from services.pi_services import link_layout as lay
from services.pi_services import link_monitor as lm
from services.pi_services import link_occupancy as lo
from services.pi_services import link_signals as sig
from services.pi_services import occupancy as oc

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
DIAGRAM = lay.load_layout(OVAL)
TRACK = DIAGRAM.signals
BLOCKS = list(DIAGRAM.blocks)
ALL_STRAIGHT = {"T1": oc.STRAIGHT, "T2": oc.STRAIGHT, "T3": oc.STRAIGHT, "T4": oc.STRAIGHT}


def oval_with_b1_commissioned():
    """The oval's occupancy.toml as it will be once B1's BD20 passes its loco on/off retest. The file itself
    has B1 uncommissioned (owner, 2026-12-12: the BD20 is unwired); these tests exercise the engine's logic
    around a trusted detector, so they use this copy."""
    cfg = oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS)
    b1 = cfg.detectors["west_curve"]
    return replace(cfg, detectors={**cfg.detectors, "west_curve": replace(b1, commissioned=True)})


def config(detected=(), uncommissioned=(), readers=None, pairs=(), reversing=(), reference="north_main.B",
           repeats=False, holdoff=0.0):
    """A made-up occupancy.toml. ``holdoff``: [timing] clear_holdoff_s (0 here, so a CLEAR counts at once;
    the hold-off has its own tests)."""
    data = {"direction": {"cw_reference": reference}, "timing": {"clear_holdoff_s": holdoff},
            "detectors": [{"block": b, "sensor": f"csb1:{100 + i}", "commissioned": True, "repeats": repeats}
                          for i, b in enumerate(detected)]
            + [{"block": b, "sensor": f"csb1:{200 + i}", "commissioned": False} for i, b in enumerate(uncommissioned)],
            "rfid_readers": [{"id": k, "block": v} for k, v in (readers or {}).items()],
            "direction_pairs": list(pairs),
            "reversing_sections": list(reversing)}
    return oc.parse_config(data)


class Rig:
    """An engine on a track, stepped like KITT LINK steps it."""

    def __init__(self, cfg, track=TRACK, t: float = 1000.0) -> None:
        self.topo = oc.Topo(track, cfg)
        self.state = oc.EngineState()
        self.t = t
        self.turnouts = {}
        self.trains = {}
        self.report = None

    def step(self, detectors=(), rfid=(), dt: float = 1.0, resets=()):
        self.t += dt
        readings = tuple(oc.DetectorReading(b, occ, self.t) for b, occ in detectors)
        reads = tuple(oc.RfidRead(r, cab, self.t) for r, cab in rfid)
        trains = tuple(oc.TrainIn(cab, *v) for cab, v in self.trains.items())
        self.state, self.report = oc.update(self.topo, self.state, oc.Inputs(readings, reads, dict(self.turnouts),
                                                                             trains, tuple(resets)), self.t)
        return self.report

    def place(self, cab, block, direction=None):
        self.state, ok, text, record = oc.place_train(self.topo, self.state, cab, block, True, "Pat Example", self.t,
                                                      direction)
        assert ok, text
        return record

    def confirm(self, block):
        self.state, ok, text, _ = oc.confirm_clear(self.topo, self.state, block, True, "Pat Example", self.t)
        return ok, text

    def block(self, name):
        return self.report.blocks[name]

    def train(self, key):
        return self.report.trains[str(key)]


class ConfigTests(unittest.TestCase):
    def test_the_oval_file_loads_and_the_test_track_detector_is_uncommissioned(self) -> None:
        cfg = oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS, list(DIAGRAM.turnouts))
        self.assertEqual(list(cfg.detectors), ["west_curve"])
        det = cfg.detectors["west_curve"]
        self.assertFalse(det.commissioned)          # owner 2026-12-12: the BD20 is unwired until retested
        self.assertEqual(det.sensor, "mega:B1")
        self.assertIn("uncommissioned 2026-12-12", det.notes.lower())

    def test_the_oval_b1_detector_clear_is_not_trusted_but_occupied_is(self) -> None:
        # With the BD20 unplugged, the Mega's pull-up reports B1 CLEAR: that must not clear west_curve.
        cfg = oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS, list(DIAGRAM.turnouts))
        rig = Rig(cfg)
        report = rig.step([("west_curve", False)])
        self.assertEqual(report.blocks["west_curve"].state, oc.UNKNOWN)
        self.assertIn("not commissioned", report.blocks["west_curve"].reason)
        report = rig.step([("west_curve", True)])
        self.assertEqual(report.blocks["west_curve"].state, oc.OCCUPIED)
        self.assertIn(oc.SENSOR, report.blocks["west_curve"].source)
        self.assertEqual(cfg.parking, "")                         # not defined yet
        self.assertTrue(all(r.placeholder for r in cfg.readers.values()))
        self.assertTrue(all(p.placeholder for p in cfg.pairs))
        self.assertEqual(cfg.reversing, frozenset())

    def test_cw_is_clockwise_on_the_plan(self) -> None:
        topo = oc.Topo(TRACK, config())
        self.assertEqual(topo.cw_end, {"north_main": "B", "north_bypass": "B", "east_curve": "B",
                                       "south_main": "A", "south_bypass": "A", "west_curve": "A"})
        self.assertEqual(topo.direction("west_curve", "A"), oc.CW)
        self.assertEqual(topo.direction("south_main", "B"), oc.CCW)

    def test_bad_files_are_refused(self) -> None:
        with self.assertRaises(oc.OccupancyConfigError):
            oc.parse_config({"direction": {"cw_reference": "nowhere"}})
        with self.assertRaises(oc.OccupancyConfigError):
            oc.parse_config({"direction": {"cw_reference": "west_curve.A"},
                             "detectors": [{"block": "attic", "sensor": "csb1:1"}]}, BLOCKS)
        with self.assertRaises(oc.OccupancyConfigError):
            oc.parse_config({"direction": {"cw_reference": "west_curve.A"},
                             "detectors": [{"block": "west_curve", "sensor": "gpio:1"}]}, BLOCKS)
        with self.assertRaises(oc.OccupancyConfigError):
            oc.parse_config({"direction": {"cw_reference": "west_curve.A"}, "surprise": 1})
        with self.assertRaises(oc.OccupancyConfigError):      # a pair's readers must exist
            oc.parse_config({"direction": {"cw_reference": "west_curve.A"},
                             "direction_pairs": [{"id": "D", "block": "", "first": "a", "second": "b",
                                                  "cw_first": "a", "placeholder": True}]})

    def test_a_track_that_turns_back_on_itself_needs_a_reversing_section(self) -> None:
        with self.assertRaises(oc.OccupancyConfigError):
            oc.Topo(balloon(), config(reference="M.B"))
        oc.Topo(balloon(), config(reference="M.B", reversing=["L"]))


def balloon(exit_block: bool = False) -> sig.Track:
    """P - M - (U) - R(turnout) - L, L a balloon loop back to R: a reversing section."""
    blocks = ["P", "M", "U", "L"] if exit_block else ["P", "M", "L"]
    pairs = [["P.B", "M.A"], ["R.straight", "L.A"], ["R.diverging", "L.B"]]
    pairs += [["M.B", "U.A"], ["U.B", "R.trunk"]] if exit_block else [["M.B", "R.trunk"]]
    return sig.parse_signals({"connections": pairs}, blocks, ["R"])


class RouteTests(unittest.TestCase):
    def test_routes_work_either_way_round(self) -> None:
        topo = oc.Topo(TRACK, config())
        paths = oc.route_paths(topo, "west_curve", "east_curve", ALL_STRAIGHT)
        self.assertIn(("west_curve", "north_main", "east_curve"), paths)       # CW
        self.assertIn(("west_curve", "south_main", "east_curve"), paths)       # CCW
        self.assertEqual(oc.route_blocks(topo, "west_curve", "east_curve", via=["north_main"], turnouts=ALL_STRAIGHT),
                         frozenset({"west_curve", "north_main", "east_curve"}))
        self.assertEqual(oc.route_blocks(topo, "west_curve", "east_curve"), frozenset(BLOCKS))


class SpanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rig = Rig(config(detected=["west_curve", "east_curve"]))

    def start(self, direction, speed=30, forward=True):
        rig = self.rig
        rig.step([("west_curve", True), ("east_curve", False)])    # first reports: 6313 sits in west_curve
        rig.place(6313, "west_curve", direction)
        rig.trains[6313] = (0, forward, None, oc.CW if direction == oc.CW else oc.CCW if direction else None)
        rig.step()
        rig.trains[6313] = (speed, forward, None, None)

    def test_leaving_cw_the_span_runs_to_the_next_detector(self) -> None:
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.start(oc.CW)
        self.rig.step()
        self.assertEqual(self.rig.train(6313).span, ("west_curve", "north_main"))   # in west, may be into north
        self.assertEqual(self.rig.train(6313).block, "west_curve")
        report = self.rig.step([("west_curve", False)])
        train = report.trains["6313"]
        self.assertEqual((train.where, train.block), (oc.BLOCK, "north_main"))     # the only place it can be
        self.assertEqual(train.span, ("north_main",))
        self.assertEqual(train.direction, oc.CW)
        self.assertEqual((report.blocks["north_main"].state, report.blocks["north_main"].source), (oc.OCCUPIED, oc.LOGIC))
        self.assertEqual(report.blocks["south_main"].state, oc.UNKNOWN)
        self.assertEqual((report.blocks["west_curve"].state, report.blocks["west_curve"].source), (oc.CLEAR, oc.SENSOR))

    def test_leaving_ccw_the_span_is_the_south_side(self) -> None:
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.start(oc.CCW)
        report = self.rig.step([("west_curve", False)])
        self.assertEqual(report.trains["6313"].span, ("south_main",))
        self.assertEqual(report.trains["6313"].direction, oc.CCW)
        self.assertEqual(report.blocks["south_main"].state, oc.OCCUPIED)

    def test_an_unknown_turnout_counts_both_ways(self) -> None:
        self.rig.turnouts = {"T1": None, "T2": oc.STRAIGHT, "T3": oc.STRAIGHT, "T4": oc.STRAIGHT}
        self.start(oc.CW)
        report = self.rig.step([("west_curve", False)])
        self.assertEqual(report.trains["6313"].span, ("north_main", "north_bypass"))
        self.assertEqual(report.trains["6313"].where, oc.SPAN)
        self.assertIsNone(report.trains["6313"].block)        # a span: never one block picked from it
        for block in ("north_main", "north_bypass"):
            self.assertEqual(report.blocks[block].state, oc.OCCUPIED, block)
            self.assertEqual(report.blocks[block].source, oc.LOGIC, block)

    def test_an_unknown_direction_counts_both_ways(self) -> None:
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.start(None)
        report = self.rig.step([("west_curve", False)])
        self.assertEqual(report.trains["6313"].span, ("north_main", "south_main"))
        self.assertIsNone(report.trains["6313"].direction)

    def test_the_span_is_never_narrowed_by_a_later_turnout_report(self) -> None:
        self.rig.turnouts = {"T1": None, "T2": None, "T3": None, "T4": None}
        self.start(oc.CW)
        before = set(self.rig.step([("west_curve", False)]).trains["6313"].span)
        self.rig.turnouts = dict(ALL_STRAIGHT)                   # T1 now reported straight: it may already be past
        after = set(self.rig.step().trains["6313"].span)
        self.assertTrue(before <= after, (before, after))
        self.assertIn("north_bypass", after)

    def test_reaching_the_next_detector_keeps_the_tail_until_that_detector_clears(self) -> None:
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.assertTrue(self.rig.confirm("north_main")[0])       # checked by eye before the run
        self.assertEqual(self.rig.step().blocks["north_main"].state, oc.CLEAR)
        self.start(oc.CW)
        self.rig.step([("west_curve", False)])
        report = self.rig.step([("east_curve", True)])
        self.assertEqual(report.trains["6313"].block, "east_curve")
        self.assertEqual(report.blocks["east_curve"].source, oc.SENSOR_LOGIC)
        self.assertEqual(report.blocks["north_main"].state, oc.OCCUPIED)        # its tail may still be there
        report = self.rig.step([("east_curve", False)])
        self.assertEqual((report.blocks["north_main"].state, report.blocks["north_main"].source), (oc.CLEAR, oc.LOGIC))
        self.assertEqual(report.trains["6313"].span, ("south_main",))
        self.assertIsNone(report.halt)

    def test_clear_only_when_proven(self) -> None:
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.start(oc.CW)
        self.rig.step([("west_curve", False)])
        self.rig.step([("east_curve", True)])
        report = self.rig.step([("east_curve", False)])
        self.assertEqual(report.blocks["north_main"].state, oc.UNKNOWN)     # never checked: not proven clear
        ok, text = self.rig.confirm("south_main")
        self.assertFalse(ok)                                                # 6313 may be there
        self.assertIn("6313", text)

    def test_a_lost_moving_loco_wipes_logic_clear(self) -> None:
        self.rig.confirm("north_main")
        self.rig.trains[645] = (20, True, None, None)                     # moving, and nobody knows where
        report = self.rig.step()
        self.assertEqual(report.blocks["north_main"].state, oc.UNKNOWN)
        self.assertTrue(any("645" in w for w in report.warnings))
        self.rig.trains[645] = (0, True, None, None)
        self.rig.step(dt=30)
        self.assertEqual(self.rig.step().blocks["north_main"].state, oc.UNKNOWN)   # not restored by itself

    def test_an_unreported_dcc_direction_counts_both_ways(self) -> None:
        """A loco whose direction bit is not reported may turn round unseen: its span runs both ways."""
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.rig.step([("west_curve", True), ("east_curve", False)])
        self.rig.place(6313, "west_curve", oc.CW)
        self.rig.trains[6313] = (30, None, None, None)
        report = self.rig.step([("west_curve", False)])
        self.assertEqual(report.trains["6313"].span, ("north_main", "south_main"))
        self.assertIsNone(report.trains["6313"].direction)
        self.assertIsNone(self.rig.step([("east_curve", True)]).halt)       # from either side: no halt

    def test_an_identified_train_or_a_lost_one_is_never_picked(self) -> None:
        self.rig.turnouts = dict(ALL_STRAIGHT)
        self.rig.step([("west_curve", True), ("east_curve", False)])
        self.rig.place(6313, "west_curve", oc.CW)
        self.rig.trains[6313] = (30, True, None, oc.CW)
        self.rig.trains[645] = (30, True, None, None)                     # moving, and nobody knows where
        report = self.rig.step([("east_curve", True)])
        self.assertIsNone(report.halt)
        self.assertIn("west_curve", report.trains["6313"].span)            # not moved to east_curve on a guess
        self.assertIn("east_curve", report.trains["6313"].span)
        self.assertTrue(any("cannot tell which" in w for w in report.warnings))

    def test_a_tail_block_that_still_reads_occupied_stays_in_the_train(self) -> None:
        rig = Rig(config(detected=["west_curve", "north_main"]))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([("west_curve", True), ("north_main", False)])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        rig.step([("north_main", True)])                                 # head in north_main, tail in west
        report = rig.step([("north_main", False)])                         # north_main reads clear first
        self.assertIn("west_curve", report.trains["6313"].span)          # west still reads occupied: kept
        self.assertEqual(report.blocks["west_curve"].source, oc.SENSOR_LOGIC)


class HaltTests(unittest.TestCase):
    def all_detected(self, occupied=(), **kw):
        rig = Rig(config(detected=BLOCKS, **kw))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([(b, b in occupied) for b in BLOCKS])
        return rig

    def test_a_detection_no_train_can_explain_halts_until_an_admin_acknowledges(self) -> None:
        rig = self.all_detected()
        report = rig.step([("east_curve", True)])
        self.assertIsNotNone(report.halt)
        self.assertIn("east_curve", report.halt.text)
        self.assertIn("<!>", report.halt.text)
        self.assertIn("track power stays on", report.halt.text)
        self.assertIsNotNone(rig.step([("east_curve", False)]).halt)       # latched: clearing does not end it
        state, ok, text, record = oc.acknowledge_halt(rig.state, False, "Pat Example", rig.t)
        self.assertFalse(ok)
        self.assertIn("admin mode", text)
        self.assertIsNone(record)
        rig.state, ok, text, record = oc.acknowledge_halt(rig.state, True, "Pat Example", rig.t)
        self.assertTrue(ok, text)
        self.assertEqual(record["by"], "Pat Example")
        self.assertEqual(record["blocks"], ["east_curve"])
        self.assertIsNone(rig.step().halt)

    def test_an_acknowledged_detection_stays_an_obstacle(self) -> None:
        rig = self.all_detected()
        rig.step([("east_curve", True)])
        rig.state, ok, _, _ = oc.acknowledge_halt(rig.state, True, "Pat Example", rig.t)
        report = rig.step()
        self.assertEqual(report.blocks["east_curve"].state, oc.OCCUPIED)
        self.assertEqual(report.blocks["east_curve"].source, oc.SENSOR_LOGIC)

    def test_first_reading_is_not_a_change_and_never_halts(self) -> None:
        rig = Rig(config(detected=BLOCKS))
        report = rig.step([("east_curve", True)])
        self.assertIsNone(report.halt)
        self.assertEqual(report.blocks["east_curve"].state, oc.OCCUPIED)
        self.assertTrue(any("unidentified" in w for w in report.warnings))

    def test_a_lost_moving_loco_may_explain_one_detection_but_not_two(self) -> None:
        rig = self.all_detected()
        rig.trains[645] = (20, True, None, None)
        report = rig.step([("east_curve", True)])
        self.assertIsNone(report.halt)
        self.assertTrue(any("?" in k for k in report.trains))
        report = rig.step([("south_bypass", True)])                   # a second, separate one
        self.assertIsNotNone(report.halt)

    def test_a_stopped_train_cannot_explain_the_next_block(self) -> None:
        rig = self.all_detected(["west_curve"])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (0, True, None, oc.CW)
        report = rig.step([("north_main", True)], dt=30)
        self.assertIsNotNone(report.halt)

    def test_coasting_after_speed_zero_still_explains_the_next_block(self) -> None:
        rig = self.all_detected(["west_curve"])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        rig.step()
        rig.trains[6313] = (0, True, None, None)
        report = rig.step([("north_main", True)], dt=2)
        self.assertIsNone(report.halt)
        self.assertEqual(report.trains["6313"].block, "north_main")

    def test_a_route_that_does_not_use_the_block_halts(self) -> None:
        rig = self.all_detected(["west_curve"])
        rig.turnouts = {"T1": None, "T2": None, "T3": oc.STRAIGHT, "T4": oc.STRAIGHT}
        rig.place(6313, "west_curve", oc.CW)
        route = oc.route_blocks(rig.topo, "west_curve", "east_curve", via=["north_main"], turnouts=ALL_STRAIGHT)
        rig.trains[6313] = (30, True, route, oc.CW)
        report = rig.step([("north_bypass", True)])
        self.assertIsNotNone(report.halt)
        self.assertIn("route", report.halt.text)

    def test_a_route_that_uses_the_block_does_not_halt(self) -> None:
        rig = self.all_detected(["west_curve"])
        rig.place(6313, "west_curve", oc.CW)
        route = oc.route_blocks(rig.topo, "west_curve", "east_curve", via=["north_main"], turnouts=ALL_STRAIGHT)
        rig.trains[6313] = (30, True, route, oc.CW)
        self.assertIsNone(rig.step([("north_main", True)]).halt)

    def test_running_against_its_known_direction_halts(self) -> None:
        rig = self.all_detected(["west_curve"])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        report = rig.step([("south_main", True)])                   # CCW side: only by going the wrong way
        self.assertIsNotNone(report.halt)
        self.assertIn("direction", report.halt.text)

    def test_direction_pair_learns_facing_then_a_mismatch_halts(self) -> None:
        pair = {"id": "DIR-1", "block": "north_main", "first": "RA", "second": "RB", "cw_first": "RA"}
        rig = Rig(config(detected=BLOCKS, readers={"RA": "north_main", "RB": "north_main"}, pairs=[pair]))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([(b, False) for b in BLOCKS])
        rig.trains[6313] = (30, False, None, None)                    # running in reverse
        rig.step([("north_main", True)], rfid=[("RA", 6313)])
        report = rig.step(rfid=[("RB", 6313)])                         # RA then RB: CW
        self.assertIsNone(report.halt)
        self.assertEqual(report.trains["6313"].facing, oc.CCW)         # reverse moves it CW, so forward is CCW
        self.assertEqual(report.trains["6313"].direction, oc.CW)
        # Later pass, same DCC direction, read the other way round: a mismatch.
        rig.step(rfid=[("RB", 6313)], dt=60)
        report = rig.step(rfid=[("RA", 6313)])
        self.assertIsNotNone(report.halt)
        self.assertIn("DIR-1", report.halt.text)

    def test_a_train_read_in_two_places_halts(self) -> None:
        rig = Rig(config(detected=BLOCKS, readers={"R1": "east_curve"}))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([(b, b == "west_curve") for b in BLOCKS])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (0, True, None, oc.CW)
        report = rig.step(rfid=[("R1", 6313)], dt=30)
        self.assertIsNotNone(report.halt)
        self.assertIn("two places", report.halt.text)

    def test_override_needs_throttle_debug_and_confirm_and_covers_one_halt(self) -> None:
        rig = self.all_detected()
        halt = rig.step([("east_curve", True)]).halt
        self.assertIsNone(oc.override_halt(halt, False, "CONFIRM", "Pat Example", rig.t)[0])
        self.assertIsNone(oc.override_halt(halt, True, "", "Pat Example", rig.t)[0])
        override, text, record = oc.override_halt(halt, True, "CONFIRM", "Pat Example", rig.t)
        self.assertIsNotNone(override)
        self.assertEqual(record["action"], "occupancy halt overridden in throttle debug")
        self.assertTrue(oc.override_active(override, halt))
        later = rig.step([("south_main", True)]).halt                  # a new reason: halted again
        self.assertFalse(oc.override_active(override, later))
        self.assertEqual(len(later.reasons), 2)

    def test_two_trains_are_followed_separately(self) -> None:
        rig = self.all_detected(["west_curve", "east_curve"])
        rig.place(6313, "west_curve", oc.CW)
        rig.place(645, "east_curve", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        rig.trains[645] = (0, True, None, oc.CW)
        report = rig.step([("north_main", True)])
        self.assertEqual(report.trains["6313"].block, "north_main")
        self.assertEqual(report.trains["645"].block, "east_curve")
        report = rig.step([("west_curve", False)])
        # east_curve already reads occupied (645), so 6313 could roll into it unseen: it may be there too.
        self.assertEqual(report.trains["6313"].span, ("east_curve", "north_main"))   # in track order
        self.assertEqual(report.trains["645"].span, ("east_curve",))
        self.assertIsNone(report.halt)
        report = rig.step([("north_main", False)])                    # 6313 cannot go on: 645 holds east_curve
        self.assertIn("east_curve", report.trains["6313"].span)
        self.assertEqual(report.blocks["east_curve"].source, oc.SENSOR_LOGIC)


class SensorTrustTests(unittest.TestCase):
    def test_an_uncommissioned_detector_is_shown_but_not_trusted_for_clear(self) -> None:
        rig = Rig(config(detected=["west_curve"], uncommissioned=["east_curve"]))
        report = rig.step([("west_curve", False), ("east_curve", False)])
        self.assertEqual(report.blocks["east_curve"].state, oc.UNKNOWN)
        self.assertIn("not commissioned", report.blocks["east_curve"].reason)
        self.assertTrue(any("not commissioned" in w for w in report.warnings))
        report = rig.step([("east_curve", True)])                       # trusted for OCCUPIED
        self.assertEqual(report.blocks["east_curve"].state, oc.OCCUPIED)
        self.assertIn(oc.SENSOR, report.blocks["east_curve"].source)
        self.assertIn("not commissioned", report.halt.text)               # and nothing can explain it

    def test_an_uncommissioned_detector_does_not_end_a_span(self) -> None:
        rig = Rig(config(detected=["west_curve"], uncommissioned=["north_main"]))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([("west_curve", True), ("north_main", False)])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        report = rig.step([("west_curve", False)])
        self.assertIn("north_main", report.trains["6313"].span)
        self.assertIn("east_curve", report.trains["6313"].span)    # past the untrusted detector too
        self.assertEqual(report.blocks["north_main"].state, oc.OCCUPIED)

    def test_a_repeating_detector_goes_stale(self) -> None:
        rig = Rig(config(detected=["west_curve"], repeats=True))
        self.assertEqual(rig.step([("west_curve", False)]).blocks["west_curve"].state, oc.CLEAR)
        report = rig.step(dt=10)
        self.assertEqual(report.blocks["west_curve"].state, oc.UNKNOWN)
        self.assertIn("stale", report.blocks["west_curve"].reason)

    def test_the_test_track_once_b1_is_commissioned(self) -> None:
        rig = Rig(oval_with_b1_commissioned())
        report = rig.step([("west_curve", False)])
        self.assertEqual(len(report.unknown_blocks()), 5)
        self.assertIn("Occupancy unknown in 5 blocks", oc.unknown_line(report))
        rig.trains[6313] = (30, True, None, None)                        # running, and no RFID to place it
        report = rig.step([("west_curve", True)])
        self.assertIsNone(report.halt)                                  # the lost loco may be this one
        report = rig.step([("west_curve", False)])
        for block in BLOCKS[1:]:                                        # it may be anywhere round the loop
            self.assertEqual((report.blocks[block].state, report.blocks[block].source), (oc.OCCUPIED, oc.LOGIC))
        report = rig.step([("west_curve", True)])                      # the lap comes round: no halt
        self.assertIsNone(report.halt)
        self.assertEqual(len(report.trains), 2)                        # 6313 (lost) and one unidentified train


class LongTrainTests(unittest.TestCase):
    """A train longer than one block, two trains sharing a detected block, reversing, a dropout, an RFID read
    in a second place: no block a train may be in is reported CLEAR, and a correct run never halts."""

    def test_the_block_a_train_was_placed_in_stays_occupied_when_its_head_reaches_a_detector(self) -> None:
        rig = Rig(config(detected=["west_curve", "east_curve"]))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([("west_curve", False), ("east_curve", False)])
        self.assertTrue(rig.confirm("south_main")[0])
        rig.place(6313, "south_main", oc.CW)                             # no detector in south_main
        rig.trains[6313] = (20, True, None, oc.CW)
        rig.step()
        report = rig.step([("west_curve", True)], dt=0.5)                # the head reaches west_curve
        self.assertEqual(report.blocks["south_main"].state, oc.OCCUPIED)  # its tail may still be in south_main
        self.assertIn("south_main", report.trains["6313"].span)
        self.assertNotEqual(oc.refuse_automatic(report, ["south_main"]), "")
        report = rig.step([("west_curve", False)])                       # the whole train has passed west_curve
        self.assertEqual((report.blocks["south_main"].state, report.blocks["south_main"].source), (oc.CLEAR, oc.LOGIC))

    def test_a_block_a_train_was_read_in_stays_occupied_when_it_is_read_further_on(self) -> None:
        rig = Rig(config(detected=["west_curve"], readers={"R1": "south_main"}))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([("west_curve", False)])
        for block in BLOCKS[1:]:
            rig.confirm(block)
        rig.place(6313, "east_curve", oc.CW)
        rig.trains[6313] = (20, True, None, oc.CW)
        rig.step()
        report = rig.step(rfid=[("R1", 6313)])                           # read in south_main: the rest may be behind
        self.assertEqual(report.blocks["east_curve"].state, oc.OCCUPIED)
        self.assertEqual(report.blocks["south_main"].state, oc.OCCUPIED)
        report = rig.step([("west_curve", True)], dt=0.5)
        self.assertEqual(report.blocks["south_main"].state, oc.OCCUPIED)
        self.assertEqual(report.blocks["east_curve"].state, oc.OCCUPIED)

    def test_a_train_entering_a_block_that_already_reads_occupied_is_followed(self) -> None:
        rig = Rig(config(detected=["west_curve", "east_curve"]))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([("west_curve", True), ("east_curve", False)])
        self.assertTrue(rig.confirm("north_main")[0])
        rig.place(6313, "west_curve", oc.CW)
        rig.place(3176, "south_main", oc.CW)
        rig.trains[6313] = (0, True, None, oc.CW)
        rig.trains[3176] = (20, True, None, oc.CW)
        report = rig.step()                                              # 3176 may roll into west_curve unseen
        self.assertIn("west_curve", report.trains["3176"].span)
        rig.trains[6313] = (20, True, None, oc.CW)
        rig.step([("east_curve", True)])                                 # 6313 (or 3176) reaches east_curve
        rig.step([("east_curve", False)])
        report = rig.step([("west_curve", False)])                       # 3176 leaves west_curve too, into north_main
        self.assertIsNone(report.halt)
        self.assertNotEqual(report.blocks["north_main"].state, oc.CLEAR)
        self.assertIn("north_main", report.trains["3176"].span)

    def test_a_clear_in_one_leg_of_a_tail_keeps_the_other_leg(self) -> None:
        rig = Rig(config(detected=["west_curve", "east_curve", "north_bypass"]))
        rig.turnouts = {"T1": None, "T2": None, "T3": oc.STRAIGHT, "T4": oc.STRAIGHT}
        rig.step([("west_curve", True), ("east_curve", False), ("north_bypass", True)])
        for block in ("north_main", "south_main", "south_bypass"):
            self.assertTrue(rig.confirm(block)[0])
        rig.place(6313, "west_curve", oc.CW)
        rig.place(3176, "north_bypass", oc.CCW)
        rig.trains[6313] = (20, True, None, oc.CW)
        rig.trains[3176] = (0, True, None, oc.CCW)
        rig.step()
        rig.step([("west_curve", False)])
        rig.step([("east_curve", True)])                                 # 6313's body may be in north_main
        rig.trains[3176] = (20, True, None, oc.CCW)
        report = rig.step([("north_bypass", False)])                     # 3176 leaves the bypass
        self.assertEqual(report.blocks["north_main"].state, oc.OCCUPIED)
        self.assertIn("north_main", report.trains["6313"].span)
        self.assertIsNone(report.halt)

    def test_a_train_read_in_a_second_place_keeps_the_first(self) -> None:
        rig = Rig(config(readers={"R1": "south_main"}))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.confirm("north_main")
        rig.place(6313, "north_main")
        rig.trains[6313] = (0, True, None, None)
        report = rig.step(rfid=[("R1", 6313)], dt=30)
        self.assertIsNotNone(report.halt)
        self.assertIn("two places", report.halt.text)
        self.assertEqual(set(report.halt.blocks), {"north_main", "south_main"})
        for block in ("north_main", "south_main"):
            self.assertEqual(report.blocks[block].state, oc.OCCUPIED, block)
        rig.state, ok, _, _ = oc.acknowledge_halt(rig.state, True, "Pat Example", rig.t)
        self.assertTrue(ok)
        report = rig.step()
        for block in ("north_main", "south_main"):
            self.assertEqual(report.blocks[block].state, oc.OCCUPIED, block)

    def test_an_uncommissioned_detector_never_narrows_a_span(self) -> None:
        rig = Rig(config(detected=["west_curve"], uncommissioned=["north_main"]))
        rig.turnouts = {"T1": None, "T2": oc.STRAIGHT, "T3": oc.STRAIGHT, "T4": oc.STRAIGHT}
        rig.step([("west_curve", True), ("north_main", False)])
        self.assertTrue(rig.confirm("north_bypass")[0])
        rig.place(6313, "west_curve", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        report = rig.step([("west_curve", False)])
        self.assertEqual(report.blocks["north_bypass"].state, oc.OCCUPIED)
        rig.trains[6313] = (0, True, None, oc.CW)
        report = rig.step([("north_main", True)])                       # not proven to sit in north_main
        self.assertEqual(report.blocks["north_bypass"].state, oc.OCCUPIED)
        self.assertIn("north_bypass", report.trains["6313"].span)
        self.assertEqual(rig.step(dt=20).blocks["north_bypass"].state, oc.OCCUPIED)

    def test_a_reversal_in_the_same_update_as_a_detection_does_not_halt(self) -> None:
        rig = Rig(config(detected=BLOCKS))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([(b, b == "north_main") for b in BLOCKS])
        rig.place(6313, "north_main", oc.CW)
        rig.trains[6313] = (30, True, None, oc.CW)
        rig.step()
        rig.trains[6313] = (30, False, None, None)                       # reversed just after entering east_curve
        report = rig.step([("east_curve", True)])
        self.assertIsNone(report.halt)
        self.assertEqual(sorted(report.trains), ["6313"])                # no unidentified train
        self.assertIn("east_curve", report.trains["6313"].span)

    def test_a_long_train_backing_out_through_its_tail_does_not_halt(self) -> None:
        rig = Rig(config(detected=BLOCKS))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([(b, b == "south_main") for b in BLOCKS])
        rig.place(6313, "south_main", oc.CW)
        rig.trains[6313] = (20, True, None, oc.CW)
        rig.step()
        rig.step([("west_curve", True)])                                 # head in west_curve, tail in south_main
        rig.trains[6313] = (0, True, None, oc.CW)
        rig.step(dt=2)
        rig.trains[6313] = (0, False, None, oc.CW)
        rig.step()
        rig.trains[6313] = (20, False, None, oc.CW)
        rig.step()
        report = rig.step([("east_curve", True)])                        # the old rear end now leads
        self.assertIsNone(report.halt)
        self.assertEqual(report.trains["6313"].block, "east_curve")
        for block in ("west_curve", "south_main", "east_curve"):
            self.assertIn(block, report.trains["6313"].span)

    def test_a_short_dropout_is_ignored_and_a_real_clear_counts_after_the_hold_off(self) -> None:
        rig = Rig(config(detected=BLOCKS, holdoff=1.0))
        rig.turnouts = dict(ALL_STRAIGHT)
        rig.step([(b, b == "north_main") for b in BLOCKS])
        rig.place(6313, "north_main", oc.CW)
        rig.trains[6313] = (10, True, None, oc.CW)
        rig.step()
        report = rig.step([("north_main", False)], dt=0.2)              # a dropout under the train
        self.assertEqual(report.blocks["north_main"].state, oc.OCCUPIED)
        self.assertIn("held as occupied", report.blocks["north_main"].reason)
        report = rig.step([("north_main", True)], dt=0.2)
        self.assertIsNone(report.halt)
        self.assertEqual(report.trains["6313"].block, "north_main")
        self.assertTrue(any("dropout" in w for w in report.warnings))
        rig.step([("east_curve", True)], dt=0.5)                          # it moves on for real
        report = rig.step([("north_main", False)], dt=0.5)
        self.assertEqual(report.blocks["north_main"].state, oc.OCCUPIED)  # not yet: within the hold-off
        report = rig.step(dt=1.0)
        self.assertEqual(report.blocks["north_main"].state, oc.CLEAR)
        self.assertEqual(report.trains["6313"].span, ("east_curve",))
        self.assertIsNone(report.halt)

    def test_the_hold_off_is_set_in_the_file(self) -> None:
        self.assertEqual(oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS).clear_holdoff_s, 1.0)
        with self.assertRaises(oc.OccupancyConfigError):
            config(holdoff=-1)


class ReversingTests(unittest.TestCase):
    def run_loop(self, exit_block: bool):
        blocks = ["P", "M"]
        rig = Rig(config(detected=blocks, reference="M.B", reversing=["L"]), track=balloon(exit_block))
        rig.step([("P", False), ("M", True)])
        rig.place(7, "M", oc.CW)
        rig.trains[7] = (30, True, None, oc.CW)
        rig.step()
        report = rig.step([("M", False)])
        self.assertIn("L", report.trains["7"].span)
        return rig, rig.step([("M", True)])

    def test_passing_a_reversing_section_flips_the_direction(self) -> None:
        rig, report = self.run_loop(False)
        self.assertIsNone(report.halt)
        self.assertEqual(report.trains["7"].facing, oc.CCW)            # forward now moves it CCW
        self.assertEqual(report.trains["7"].direction, oc.CCW)
        report = rig.step([("P", True)])                               # out towards P: as expected, no halt
        self.assertIsNone(report.halt)
        self.assertEqual(report.trains["7"].block, "P")

    def test_no_detector_at_the_exit_makes_the_direction_unknown(self) -> None:
        _, report = self.run_loop(True)
        self.assertIsNone(report.halt)
        self.assertIsNone(report.trains["7"].facing)
        self.assertTrue(any("reversing" in w for w in report.warnings))


class HelperTests(unittest.TestCase):
    def test_automatic_runs_need_every_block_known_clear(self) -> None:
        today = Rig(oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS)).step([("west_curve", False)])
        self.assertIn("west_curve is UNKNOWN", oc.refuse_automatic(today, ["west_curve"]))   # B1 uncommissioned
        rig = Rig(oval_with_b1_commissioned())
        report = rig.step([("west_curve", False)])
        self.assertEqual(oc.refuse_automatic(report, ["west_curve"]), "")
        self.assertIn("north_main is UNKNOWN", oc.refuse_automatic(report, ["west_curve", "north_main"]))
        self.assertIn("no occupancy report", oc.refuse_automatic(None, ["west_curve"]))

    def test_siding_rules(self) -> None:
        cfg = oval_with_b1_commissioned()
        rig = Rig(cfg)
        report = rig.step([("west_curve", False)])
        advice = oc.siding_rule(cfg, "north_bypass", "B", "east_curve", report)
        self.assertEqual(advice.speed_limit, cfg.bypass_speed_limit)
        self.assertTrue(advice.stop)                                    # east_curve is UNKNOWN
        self.assertFalse(advice.position_verified)
        self.assertTrue(any("cannot be verified" in line for line in advice.lines))
        self.assertTrue(any("PLACEHOLDER" in line for line in advice.lines))
        clear = oc.siding_rule(cfg, "south_bypass", "A", "west_curve", report, {"IR-SB-W": True})
        self.assertFalse(clear.stop)
        self.assertFalse(clear.stop_now)
        self.assertTrue(clear.position_verified)
        held = oc.siding_rule(cfg, "north_bypass", "B", "east_curve", report, {"IR-NB-E": True})
        self.assertTrue(held.stop_now)

    def test_commissioning_checklist_covers_every_sensor(self) -> None:
        cfg = oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS)
        steps = oc.commissioning_checklist(cfg)
        kinds = [s.kind for s in steps]
        self.assertEqual(kinds.count("detector"), 1)
        self.assertEqual(kinds.count("rfid reader"), 2)
        self.assertEqual(kinds.count("direction pair"), 1)
        self.assertEqual(kinds.count("turnout IR"), 4)
        self.assertEqual(kinds.count("siding IR"), 4)
        self.assertEqual(steps[0].status, oc.PENDING)          # B1 uncommissioned until its retest (2026-12-12)
        self.assertEqual(oc.commissioning_checklist(oval_with_b1_commissioned())[0].status, oc.COMMISSIONED)
        self.assertTrue(all(s.trigger and s.expect for s in steps))

    def test_the_sign_off_table_lists_every_sensor(self) -> None:
        cfg = oc.load_config(OVAL / oc.CONFIG_FILE, BLOCKS)
        doc = (REPO / "docs" / "commissioning.md").read_text(encoding="utf-8")
        for step in oc.commissioning_checklist(cfg):
            self.assertIn(f"| {step.sensor} |", doc, step.sensor)
        lines = oc.checklist_text(cfg)
        self.assertTrue(lines[0].startswith("1. DETECTOR mega:B1 (west_curve) - PENDING"))
        self.assertTrue(any(line.strip().startswith("Expect:") for line in lines))

    def test_report_and_halt_survive_a_round_trip(self) -> None:
        rig = Rig(config(detected=BLOCKS))
        rig.step([(b, False) for b in BLOCKS])
        report = rig.step([("east_curve", True)])
        again = oc.report_from_dict(oc.report_to_dict(report))
        self.assertEqual(again.halt, report.halt)
        self.assertEqual(again.blocks, report.blocks)
        self.assertEqual(again.trains, report.trains)
        self.assertIsNone(oc.report_from_dict({"blocks": "nonsense"}))

    def test_update_never_changes_the_state_passed_in(self) -> None:
        rig = Rig(config(detected=BLOCKS))
        rig.step([(b, False) for b in BLOCKS])
        before = rig.state
        oc.update(rig.topo, before, oc.Inputs((oc.DetectorReading("east_curve", True, rig.t + 1),)), rig.t + 1)
        self.assertIsNone(before.halt)


class AdminCallTests(unittest.TestCase):
    def test_drop_an_unidentified_train_only_in_admin_mode_and_only_when_nothing_reads_occupied(self) -> None:
        rig = Rig(config(detected=BLOCKS))
        rig.step([(b, b == "east_curve") for b in BLOCKS])               # ?1: in east_curve at the first report
        key = next(k for k in rig.state.trains if k.startswith("?"))
        self.assertFalse(oc.drop_train(rig.state, key, False, "Pat Example", rig.t)[1])
        self.assertFalse(oc.drop_train(rig.state, key, True, "Pat Example", rig.t)[1])     # still reads occupied
        rig.step([("east_curve", False)])
        state, ok, _, record = oc.drop_train(rig.state, key, True, "Pat Example", rig.t)
        self.assertTrue(ok)
        self.assertEqual(record["action"], "unidentified train removed")
        self.assertNotIn(key, state.trains)
        self.assertFalse(oc.drop_train(rig.state, "6313", True, "Pat Example", rig.t)[1])  # only unidentified ones

    def test_place_train_is_refused_where_a_trusted_detector_reads_clear(self) -> None:
        rig = Rig(config(detected=["west_curve"]))
        rig.step([("west_curve", False)])
        self.assertFalse(oc.place_train(rig.topo, rig.state, 6313, "west_curve", True, "Pat Example", rig.t)[1])
        self.assertFalse(oc.place_train(rig.topo, rig.state, 6313, "north_main", False, "Pat Example", rig.t)[1])


def tracker(data_dir=None, demo=False, persist=True, watch_csb1=False):
    """KITT LINK's tracker on the oval, fed like KITT LINK feeds it. ``watch_csb1``: as on a live tap
    (the CSB1's detectors are void while the CSB1 link cannot be seen)."""
    state = lm.MonitorState()
    diagram = lay.load_layout(OVAL)
    state.layout = lay.LayoutState(diagram.with_demo_wiring() if demo else diagram)
    found, problem = lo.Tracker.build(state.layout.diagram, OVAL, demo, data_dir, {}, persist, watch_csb1)
    assert found is not None, problem
    return state, found


def line(state, link, text, ts, history=False):
    event = lm.Event(ts=ts, link=link, dir="rx", line=text)
    event.history = history
    state.ingest(event)


class TrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_lines_reloaded_from_the_log_never_halt(self) -> None:
        state, track = tracker(self.dir)
        line(state, "rfid", "OCC B1 CLEAR", 100.0, history=True)
        line(state, "rfid", "OCC B1 OCCUPIED", 101.0, history=True)
        report = track.feed(state, 101.5)
        self.assertIsNone(report.halt)
        self.assertEqual(report.blocks["west_curve"].state, oc.OCCUPIED)

    def test_a_live_detection_nobody_accounts_for_halts_and_is_shared(self) -> None:
        state, track = tracker(self.dir)
        line(state, "rfid", "OCC B1 CLEAR", 100.0)
        track.feed(state, 100.2)
        line(state, "rfid", "OCC B1 OCCUPIED", 101.0)
        report = track.feed(state, 101.2)
        self.assertIsNotNone(report.halt)
        self.assertIn("west_curve", lo.halt_banner(report))
        shared, problem = lo.read_report(self.dir, 102.0)
        self.assertEqual(problem, "")
        self.assertEqual(shared.halt, report.halt)
        self.assertEqual(lo.load_halt(self.dir), report.halt)
        # A restart of KITT LINK keeps the latch.
        state2, again = tracker(self.dir)
        self.assertIsNotNone(again.feed(state2, 103.0).halt)
        # Only admin mode clears it; the latch file is cleared too.
        self.assertFalse(again.acknowledge(False, "Pat Example", 104.0)[0])
        ok, message, record = again.acknowledge(True, "Pat Example", 104.0)
        self.assertTrue(ok, message)
        self.assertEqual(record["blocks"], ["west_curve"])
        self.assertIsNone(lo.load_halt(self.dir))
        self.assertIsNone(lo.read_report(self.dir, 104.5)[0].halt)

    def test_a_halt_acknowledgement_that_cannot_be_logged_changes_nothing(self) -> None:
        state, track = tracker(self.dir)
        line(state, "rfid", "OCC B1 CLEAR", 100.0)
        track.feed(state, 100.2)
        line(state, "rfid", "OCC B1 OCCUPIED", 101.0)
        halt = track.feed(state, 101.2).halt
        self.assertIsNotNone(halt)

        def full_disk(record):
            raise OSError(28, "No space left on device")

        ok, message, record = track.acknowledge(True, "Pat Example", 102.0, log=full_disk)
        self.assertFalse(ok)
        self.assertIn("nothing was changed", message)
        self.assertIsNone(record)
        self.assertEqual(track.state.halt, halt)                        # still latched
        self.assertEqual(lo.load_halt(self.dir), halt)
        written = []
        ok, message, record = track.acknowledge(True, "Pat Example", 103.0, log=written.append)
        self.assertTrue(ok, message)
        self.assertEqual(written, [record])                             # logged, then cleared
        self.assertIsNone(lo.load_halt(self.dir))

    def test_checks_by_eye_are_logged_first_then_applied_and_shared(self) -> None:
        state, track = tracker(self.dir)
        track.feed(state, 100.0)
        written = []
        # Admin mode only.
        self.assertFalse(track.confirm_clear("north_main", False, "Pat Example", 101.0, log=written.append)[0])
        self.assertFalse(track.place_train(6313, "north_main", "CW", False, "Pat Example", 101.0,
                                           log=written.append)[0])
        self.assertEqual(written, [])
        ok, message, record = track.confirm_clear("north_main", True, "Pat Example", 101.0, log=written.append)
        self.assertTrue(ok, message)
        self.assertEqual(written, [record])
        self.assertEqual(record["block"], "north_main")
        self.assertEqual(track.report.blocks["north_main"].state, oc.CLEAR)
        ok, message, record = track.place_train(6313, "north_main", "CW", True, "Pat Example", 102.0,
                                                log=written.append)
        self.assertTrue(ok, message)
        self.assertEqual((record["loco"], record["block"], record["direction"]), (6313, "north_main", "CW"))
        self.assertIn("possibly moving", message)          # the CSB1 never reported 6313's speed
        self.assertEqual(track.report.blocks["north_main"].state, oc.OCCUPIED)
        self.assertIn("6313", lo.read_report(self.dir, 102.5)[0].trains)          # shared with the Throttle window
        # A block a placed loco may be in cannot be confirmed clear.
        ok, message, _ = track.confirm_clear("north_main", True, "Pat Example", 103.0, log=written.append)
        self.assertFalse(ok)
        self.assertIn("6313", message)
        self.assertEqual(len(written), 2)

    def test_a_placed_loco_the_csb1_reports_stopped_stays_in_its_block(self) -> None:
        state, track = tracker(self.dir)
        line(state, "csb1", "<l 6313 0 128 0>", 99.0)            # speed 0, forward
        track.feed(state, 100.0)
        ok, message, _ = track.place_train(6313, "north_main", "CW", True, "Pat Example", 101.0)
        self.assertTrue(ok, message)
        self.assertNotIn("possibly moving", message)
        for ts in (102.0, 200.0):
            self.assertEqual(track.feed(state, ts).trains["6313"].span, ("north_main",))

    def test_a_check_by_eye_that_cannot_be_logged_changes_nothing(self) -> None:
        state, track = tracker(self.dir)
        track.feed(state, 100.0)
        before = track.state

        def full_disk(record):
            raise OSError(28, "No space left on device")

        for ok, message, record in (
                track.confirm_clear("north_main", True, "Pat Example", 101.0, log=full_disk),
                track.place_train(6313, "north_main", None, True, "Pat Example", 101.0, log=full_disk)):
            self.assertFalse(ok)
            self.assertIn("nothing was changed", message)
            self.assertIsNone(record)
        self.assertIs(track.state, before)
        self.assertNotEqual(track.report.blocks["north_main"].state, oc.CLEAR)
        self.assertNotIn("6313", track.report.trains)

    def test_an_unidentified_train_is_listed_and_removed_once_its_detector_reads_clear(self) -> None:
        state, track = tracker(self.dir)
        line(state, "rfid", "OCC B1 CLEAR", 100.0)
        track.feed(state, 100.2)
        line(state, "rfid", "OCC B1 OCCUPIED", 101.0)
        track.feed(state, 101.2)
        self.assertTrue(track.acknowledge(True, "Pat Example", 102.0)[0])
        ghosts = track.unidentified()
        self.assertEqual(len(ghosts), 1)
        key, where = ghosts[0]
        self.assertEqual(where, ["west_curve"])
        written = []
        ok, message, _ = track.drop_train(key, True, "Pat Example", 103.0, log=written.append)
        self.assertFalse(ok)                                   # B1 still reads occupied: something is there
        self.assertIn("still reads occupied", message)
        self.assertEqual(written, [])
        self.assertFalse(track.drop_train("?99", True, "Pat Example", 103.0)[0])

    def test_an_unidentified_train_is_removed_once_its_detector_reads_clear(self) -> None:
        # B1 commissioned here, whatever the oval's occupancy.toml says today: only a commissioned
        # detector's CLEAR proves the train left the block.
        state, track = tracker(self.dir)
        cfg = track.config
        cfg = replace(cfg, detectors={**cfg.detectors,
                                      "west_curve": replace(cfg.detectors["west_curve"], commissioned=True)})
        track = lo.Tracker(state.layout.diagram, cfg, self.dir, {}, True, False)
        line(state, "rfid", "OCC B1 CLEAR", 100.0)
        track.feed(state, 100.2)
        line(state, "rfid", "OCC B1 OCCUPIED", 101.0)
        track.feed(state, 101.2)
        self.assertTrue(track.acknowledge(True, "Pat Example", 102.0)[0])
        key, _ = track.unidentified()[0]
        line(state, "rfid", "OCC B1 CLEAR", 103.0)             # it left B1: KITT now has it in the blocks beyond
        track.feed(state, 106.0)                               # after the 1 s clear hold-off
        self.assertNotIn("west_curve", dict(track.unidentified())[key])
        written = []
        ok, message, record = track.drop_train(key, True, "Pat Example", 107.0, log=written.append)
        self.assertTrue(ok, message)
        self.assertEqual(written, [record])
        self.assertEqual(record["train"], key)
        self.assertEqual(track.unidentified(), [])
        self.assertNotIn(key, track.report.trains)

    def test_an_admin_change_keeps_the_csb1_not_visible_warning(self) -> None:
        state, track = tracker(self.dir)
        track.feed(state, 100.0)
        track.csb1_blind = "no usbmon"
        ok, message, _ = track.confirm_clear("north_main", True, "Pat Example", 101.0)
        self.assertTrue(ok, message)
        self.assertTrue(track.report.warnings[0].startswith("CSB1 link not visible"))

    def test_an_old_report_counts_every_block_unknown_but_keeps_the_halt(self) -> None:
        state, track = tracker(self.dir)
        line(state, "rfid", "OCC B1 CLEAR", 100.0)
        track.feed(state, 100.2)
        line(state, "rfid", "OCC B1 OCCUPIED", 101.0)
        track.feed(state, 101.2)
        report, problem = lo.read_report(self.dir, 101.2 + lo.REPORT_STALE_S + 5)
        self.assertIn("old", problem)
        self.assertTrue(all(b.state == oc.UNKNOWN for b in report.blocks.values()))
        self.assertIsNotNone(report.halt)
        self.assertEqual(lo.read_report(self.dir / "nothing-here", 0.0)[0], None)

    def test_no_files_without_persist(self) -> None:
        state, track = tracker(self.dir, persist=False)
        line(state, "rfid", "OCC B1 OCCUPIED", 100.0)
        track.feed(state, 100.2)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_assumed_turnouts_count_as_unknown(self) -> None:
        state, track = tracker(None)
        self.assertTrue(all(v is None for v in track._turnouts(state.layout).values()))

    def test_demo_wiring_follows_a_train_round_the_oval(self) -> None:
        state, track = tracker(None, demo=True)
        t = 100.0
        for text in ["<H 1 0>", "<H 2 0>", "<H 3 0>", "<H 4 0>", "<Q 101>"] + [f"<q {n}>" for n in range(102, 107)]:
            line(state, "csb1", text, t)
        track.feed(state, t)
        line(state, "rfid", "TAG 0A1B2C3D4E", t + 1)                       # the demo tag: 6313, in west_curve
        line(state, "csb1", "<l 6313 0 151 1>", t + 1)                    # running forward
        report = track.feed(state, t + 1)
        self.assertEqual(report.trains["6313"].block, "west_curve")
        for when, text in ((2, "<Q 103>"), (3, "<q 101>")):
            line(state, "csb1", text, t + when)
            report = track.feed(state, t + when)
        self.assertEqual(report.blocks["west_curve"].state, oc.OCCUPIED)   # a CLEAR counts after the hold-off
        report = track.feed(state, t + 3 + track.config.clear_holdoff_s)
        self.assertEqual(report.trains["6313"].span, ("north_main",))
        self.assertEqual(report.trains["6313"].direction, oc.CW)
        self.assertIsNone(report.halt)
        line(state, "csb1", "<Q 105>", t + 4)                               # south_main: 6313 cannot be there
        self.assertIsNotNone(track.feed(state, t + 4).halt)

    def test_a_csb1_restart_voids_its_sensors(self) -> None:
        state, track = tracker(None, demo=True)
        for text in ["<q 101>", "<q 102>"]:
            line(state, "csb1", text, 100.0)
        track.feed(state, 100.0)
        line(state, "csb1", "<iDCC-EX V-5.6.6 / MEGA / EX-CSB1 G-c389fe9>", 101.0)
        report = track.feed(state, 101.0)
        self.assertEqual(report.blocks["west_curve"].state, oc.UNKNOWN)

    def test_csb1_detectors_are_unknown_while_the_csb1_link_cannot_be_seen(self) -> None:
        state, track = tracker(None, demo=True, watch_csb1=True)
        state.ingest(lm.Event(ts=99.0, link="csb1", dir="open", line=""))     # a tapped program opened the port
        for text in ["<q 101>", "<q 102>"]:
            line(state, "csb1", text, 100.0)
        report = track.feed(state, 100.0)
        self.assertEqual(report.blocks["west_curve"].state, oc.CLEAR)
        state.untapped["csb1"] = ["a program KITT does not tap"]            # the port is taken: the link is not seen
        report = track.feed(state, 101.0)
        self.assertEqual(report.blocks["west_curve"].state, oc.UNKNOWN)       # its CLEAR is not trusted any more
        self.assertTrue(any("CSB1 link not visible" in w for w in report.warnings))
        self.assertEqual(oc.refuse_automatic(report, ["west_curve"]).count("west_curve is UNKNOWN"), 1)
        state.untapped["csb1"] = []                                          # seen again: counts from its next report
        self.assertEqual(track.feed(state, 102.0).blocks["west_curve"].state, oc.UNKNOWN)
        line(state, "csb1", "<q 101>", 103.0)
        report = track.feed(state, 103.0)
        self.assertEqual(report.blocks["west_curve"].state, oc.CLEAR)
        self.assertIsNone(report.halt)

    def test_display_helpers(self) -> None:
        state, track = tracker(None)
        line(state, "rfid", "OCC B1 CLEAR", 100.0)
        report = track.feed(state, 100.0)
        self.assertIn("Occupancy unknown in 6 blocks", lo.unknown_text(report))   # B1's CLEAR is not trusted
        self.assertEqual(lo.plan_marks(report)["west_curve"][0], oc.UNKNOWN)
        self.assertEqual(lo.halt_banner(report), "")
        self.assertEqual(lo.unknown_text(None), "")


class PropertyTests(unittest.TestCase):
    """Simulated trains on the oval (and the balloon), with random detectors, turnout knowledge, speeds and
    turnarounds. Whatever happens, a block a train is really in is never reported CLEAR, and a correct run
    never halts."""

    def simulate(self, seed: int, track=TRACK, turnout_names=("T1", "T2", "T3", "T4"), reference="north_main.B",
                 reversing=(), steps: int = 120, lost_rate: float = 0.0) -> None:
        rnd = random.Random(seed)
        blocks = list(track.blocks)
        detected = [b for b in blocks if b not in reversing and rnd.random() < 0.6]
        untrusted = [b for b in blocks if b not in detected and rnd.random() < 0.3]
        rig = Rig(config(detected=detected, uncommissioned=untrusted, reference=reference, reversing=reversing),
                  track=track)
        topo = rig.topo
        points = {t: rnd.choice([oc.STRAIGHT, oc.DIVERGING]) for t in turnout_names}
        n = rnd.choice([1, 2, 3])
        where = rnd.sample(blocks, n)
        trains = {}
        for i, block in enumerate(where):
            cab = 100 + i
            leaving = rnd.choice(sig.BLOCK_ENDS)
            trains[cab] = {"block": block, "leaving": leaving, "forward": rnd.random() < 0.5, "speed": 0,
                           "reports": rnd.random() < 0.7,       # False: its DCC direction is never reported
                           "lost": rnd.random() < lost_rate}    # True: never placed, KITT does not know where
        occupied = {t["block"] for t in trains.values()}
        rig.step([(b, b in occupied) for b in detected + untrusted])
        for cab, t in trains.items():
            heading = topo.direction(t["block"], t["leaving"])
            told = heading if rnd.random() < 0.5 else None
            if told is not None:
                facing = told if t["forward"] else oc.opposite(told)
            if not t["lost"]:
                rig.place(cab, t["block"], told)
            rig.trains[cab] = (0, t["forward"] if t["reports"] else None, None,
                               facing if told is not None and t["reports"] else None)
        rig.step()
        for _ in range(steps):
            if rnd.random() < 0.1:                                   # the points move under no train
                name = rnd.choice(list(turnout_names))
                points[name] = rnd.choice([oc.STRAIGHT, oc.DIVERGING])
            told = {k: (v if rnd.random() < 0.6 else None) for k, v in points.items()}
            rig.turnouts = told
            events = []
            for cab, t in trains.items():
                choice = rnd.random()
                if choice < 0.15 and t["speed"] == 0:
                    t["forward"] = not t["forward"]
                    t["leaving"] = "B" if t["leaving"] == "A" else "A"
                    continue
                if choice < 0.35:
                    t["speed"] = 0
                    continue
                t["speed"] = 30
                ahead = topo.next(t["block"], t["leaving"], points)
                if not ahead:
                    continue
                nxt, entered = ahead[0]
                if nxt in {o["block"] for c, o in trains.items() if c != cab}:
                    continue
                old = t["block"]
                t["block"], t["leaving"] = nxt, "B" if entered == "A" else "A"
                watched = set(detected) | set(untrusted)
                pair = []
                if nxt in watched:
                    pair.append((nxt, True))
                if old in watched and old not in {o["block"] for o in trains.values()}:
                    pair.append((old, False))
                if rnd.random() < 0.5:
                    pair.reverse()                                   # either order: bridging or a short gap
                events += pair
            for cab, t in trains.items():
                rig.trains[cab] = (t["speed"], t["forward"] if t["reports"] else None, None, None)
            report = rig.step(events)
            for cab, t in trains.items():
                block = report.blocks[t["block"]]
                self.assertNotEqual(block.state, oc.CLEAR, f"seed {seed}: {cab} is in {t['block']}: {block}")
                if not t["lost"]:
                    self.assertIn(t["block"], report.trains[str(cab)].span, f"seed {seed}: {cab}")
            self.assertIsNone(report.halt, f"seed {seed}: {report.halt.text if report.halt else ''}")
            if rnd.random() < 0.2:                                   # an admin checks an empty block by eye
                empty = [b for b in blocks if b not in {t["block"] for t in trains.values()}]
                if empty:
                    rig.confirm(rnd.choice(empty))

    def simulate_long(self, seed: int, holdoff: float, steps: int = 150) -> None:
        """Trains one or two blocks long that stop, reverse (the old rear end then leads) and run on, with
        RFID readers here and there and an admin's clear checks before the run. Every block of every
        train's body is never reported CLEAR, and nothing halts."""
        rnd = random.Random(seed)
        blocks = list(TRACK.blocks)
        detected = [b for b in blocks if rnd.random() < 0.5]
        readers = {f"R{i}": b for i, b in enumerate(rnd.sample(blocks, rnd.choice([0, 1, 2])))}
        rig = Rig(config(detected=detected, readers=readers, holdoff=holdoff))
        topo = rig.topo
        points = {t: rnd.choice([oc.STRAIGHT, oc.DIVERGING]) for t in ALL_STRAIGHT}
        where = rnd.sample(blocks, rnd.choice([1, 2]))
        trains = {100 + i: {"body": [b], "len": rnd.choice([1, 2, 2]), "leaving": rnd.choice(sig.BLOCK_ENDS),
                            "forward": True, "speed": 0} for i, b in enumerate(where)}
        rig.turnouts = dict(points)
        rig.step([(b, b in where) for b in detected])
        for b in blocks:
            if b not in where:
                rig.confirm(b)
        for cab, t in trains.items():
            heading = topo.direction(t["body"][0], t["leaving"])
            rig.place(cab, t["body"][0], heading)
            rig.trains[cab] = (0, True, None, heading)
        rig.step()
        for step in range(steps):
            if rnd.random() < 0.1:
                points[rnd.choice(list(points))] = rnd.choice([oc.STRAIGHT, oc.DIVERGING])
            rig.turnouts = dict(points)
            events, reads = [], []
            for cab, t in trains.items():
                if rnd.random() < 0.1 and t["speed"] == 0:           # reverse: the old rear end leads now
                    t["forward"] = not t["forward"]
                    body = t["body"]
                    if len(body) == 2:
                        ends = [e for e in sig.BLOCK_ENDS if any(n == body[0] for n, _ in topo.next(body[1], e, {}))]
                        t["body"] = [body[1], body[0]]
                        t["leaving"] = "B" if ends[0] == "A" else "A"
                    else:
                        t["leaving"] = "B" if t["leaving"] == "A" else "A"
                    continue
                if rnd.random() < 0.3:
                    t["speed"] = 0
                    continue
                t["speed"] = 30
                ahead = topo.next(t["body"][0], t["leaving"], points)
                if not ahead:
                    continue
                nxt, entered = ahead[0]
                others = {b for c, o in trains.items() if c != cab for b in o["body"]}
                if nxt in others or nxt in t["body"]:
                    continue
                old = list(t["body"])
                t["body"] = ([nxt] + old)[: t["len"]]
                t["leaving"] = "B" if entered == "A" else "A"
                if nxt in detected:
                    events.append((nxt, True))
                events += [(b, False) for b in old if b not in t["body"] and b in detected and b not in others]
                reads += [(rid, cab) for rid, rb in readers.items() if rb == nxt and rnd.random() < 0.8]
            for cab, t in trains.items():
                rig.trains[cab] = (t["speed"], t["forward"], None, None)
            report = rig.step(events, reads)
            for cab, t in trains.items():
                for b in t["body"]:
                    self.assertNotEqual(report.blocks[b].state, oc.CLEAR,
                                        f"seed {seed} step {step}: {cab} is in {b}: {report.blocks[b]}")
            self.assertIsNone(report.halt, f"seed {seed} step {step}: {report.halt.text if report.halt else ''}")

    def test_oval(self) -> None:
        for seed in range(60):
            self.simulate(seed)

    def test_oval_long_trains_that_reverse(self) -> None:
        for seed in range(80):
            self.simulate_long(3000 + seed, holdoff=0.0)
        for seed in range(80):
            self.simulate_long(4000 + seed, holdoff=0.5)       # a CLEAR counts half a step later

    def test_oval_with_trains_kitt_has_lost(self) -> None:
        for seed in range(40):
            self.simulate(2000 + seed, lost_rate=0.4)

    def test_balloon(self) -> None:
        for seed in range(30):
            self.simulate(1000 + seed, track=balloon(True), turnout_names=("R",), reference="M.B", reversing=("L",))


if __name__ == "__main__":
    unittest.main()
