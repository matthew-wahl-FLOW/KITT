"""Tests for the Link Monitor's block-entrance signals (link_signals.py) on the 4' x 8' oval.

The rules match the block signal controller's (block_signals/logic.py). Text only, no hardware.
"""

import pathlib
import shutil
import tempfile
import tomllib
import unittest

from services.pi_services import link_layout as lay
from services.pi_services import link_signals as sig

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
BLOCKS = ["west_curve", "east_curve", "north_main", "north_bypass", "south_main", "south_bypass"]
TURNOUTS = ["T1", "T2", "T3", "T4"]
C, O, U = sig.CLEAR, sig.OCCUPIED, sig.UNKNOWN
S, D = sig.STRAIGHT, sig.DIVERGING
ALL_CLOSED = {t: S for t in TURNOUTS}


def clear(**changes):
    occupancy = {b: C for b in BLOCKS}
    occupancy.update(changes)
    return occupancy


class ParseTests(unittest.TestCase):
    def test_oval_has_a_lamp_at_both_ends_of_every_block(self) -> None:
        track = lay.load_layout(OVAL).signals
        self.assertEqual(len(track.heads), 12)
        self.assertEqual({h.block for h in track.heads}, set(BLOCKS))

    def test_bad_tables_are_refused(self) -> None:
        good = [["north_main.A", "T1.straight"]]
        cases = {
            "connections": {"connections": [["north_main.C", "T1.straight"]]},
            "turnout leg": {"connections": [["north_main.A", "T1.left"]]},
            "not a block": {"connections": [["nowhere.A", "T1.trunk"]]},
            "already connected": {"connections": good + [["north_bypass.A", "T1.straight"]]},
            "itself": {"connections": [["T1.trunk", "T1.trunk"]]},
            "pair": {"connections": [["north_main.A"]]},
            "exactly": {"connections": good, "extra": 1},
            "non-empty": {"connections": []},
        }
        for message, raw in cases.items():
            with self.subTest(message=message):
                with self.assertRaisesRegex(sig.SignalError, "connect|leg|block|pair|exactly|non-empty|itself"):
                    sig.parse_signals(raw, BLOCKS, TURNOUTS)

    def test_a_dead_end_gets_no_lamp_and_shows_green_ahead(self) -> None:
        track = sig.parse_signals({"connections": [["north_main.A", "T1.straight"], ["west_curve.A", "T1.trunk"]]},
                                  BLOCKS, TURNOUTS)
        self.assertEqual([h.name for h in track.heads], ["west_curve.A", "north_main.A"])
        # Entering north_main at A heads for its B end, which goes nowhere: clear ahead.
        self.assertEqual(sig.aspects(track, clear(), ALL_CLOSED)["north_main.A"], sig.GREEN)


class OvalAspectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.track = lay.load_layout(OVAL).signals

    def aspects(self, occupancy, turnouts=ALL_CLOSED):
        return sig.aspects(self.track, occupancy, turnouts)

    def test_all_clear_mains_green_bypasses_red_with_turnouts_closed(self) -> None:
        a = self.aspects(clear())
        for name in ("north_main.A", "north_main.B", "south_main.A", "south_main.B",
                     "west_curve.A", "west_curve.B", "east_curve.A", "east_curve.B"):
            self.assertEqual(a[name], sig.GREEN, name)
        for name in ("north_bypass.A", "north_bypass.B", "south_bypass.A", "south_bypass.B"):
            self.assertEqual(a[name], sig.RED, name)        # their route enters a turnout set against them

    def test_occupied_block_is_red_and_the_block_behind_it_yellow(self) -> None:
        a = self.aspects(clear(north_main=O))
        self.assertEqual((a["north_main.A"], a["north_main.B"]), (sig.RED, sig.RED))
        self.assertEqual(a["west_curve.B"], sig.YELLOW)     # entering west curve from the south, T1 closed
        self.assertEqual(a["east_curve.B"], sig.YELLOW)     # entering east curve from the south, T2 closed
        self.assertEqual(a["west_curve.A"], sig.GREEN)      # heading south: T4 closed leads to south main

    def test_thrown_turnout_routes_to_the_bypass(self) -> None:
        turnouts = dict(ALL_CLOSED, T1=D, T2=D)
        a = self.aspects(clear(north_bypass=O), turnouts)
        self.assertEqual(a["west_curve.B"], sig.YELLOW)     # T1 thrown leads into the occupied bypass
        self.assertEqual(a["north_main.B"], sig.RED)        # T1 is set against the main
        self.assertEqual(a["north_bypass.A"], sig.RED)      # own block occupied

    def test_unknown_is_never_clear(self) -> None:
        self.assertEqual(set(self.aspects({}).values()), {sig.RED})     # no reports at all
        a = self.aspects(clear(east_curve=U))
        self.assertEqual(a["north_main.A"], sig.YELLOW)     # the block ahead is unknown
        self.assertEqual(a["east_curve.A"], sig.RED)
        unknown_points = self.aspects(clear(), dict(ALL_CLOSED, T1=None))
        self.assertEqual(unknown_points["north_main.B"], sig.RED)    # enters T1 by a branch
        self.assertEqual(unknown_points["west_curve.B"], sig.GREEN)  # enters T1 at its trunk: both ways clear


class LayoutStateSignalTests(unittest.TestCase):
    def test_real_map_has_no_detectors_so_every_lamp_is_red(self) -> None:
        state = lay.LayoutState(lay.load_layout(OVAL))
        self.assertEqual(set(state.signal_aspects().values()), {sig.RED})

    def test_demo_wiring_follows_sensor_and_turnout_reports(self) -> None:
        state = lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())
        for line in ["<H 1 0>", "<H 2 0>", "<H 3 0>", "<H 4 0>"] + [f"<q {100 + n}>" for n in range(1, 7)]:
            state.update("csb1", "rx", line, 1.0)
        self.assertEqual(state.signal_aspects()["north_main.A"], sig.GREEN)
        state.update("csb1", "rx", "<Q 102>", 2.0)          # east curve occupied
        self.assertEqual(state.signal_aspects()["north_main.A"], sig.YELLOW)
        self.assertEqual(state.signal_aspects()["east_curve.A"], sig.RED)
        state.update("csb1", "rx", "<H 2 1>", 3.0)          # T2 thrown: north main's route is set against it
        self.assertEqual(state.signal_aspects()["north_main.A"], sig.RED)
        self.assertEqual(state.signal_aspects()["north_bypass.A"], sig.YELLOW)

    def test_the_lamps_come_from_block_signals_toml(self) -> None:
        with open(OVAL / "block_signals.toml", "rb") as handle:
            raw = tomllib.load(handle)
        expected = sig.parse_signals({"connections": raw["connections"]}, BLOCKS, TURNOUTS)
        self.assertEqual(lay.load_layout(OVAL).signals.peers, expected.peers)

    def test_a_signals_table_in_diagram_toml_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            shutil.copy(OVAL / "map.toml", folder / "map.toml")
            text = (OVAL / "diagram.toml").read_text(encoding="utf-8")
            (folder / "diagram.toml").write_text(text + '\n[signals]\nconnections = [["north_main.A", "T1.straight"]]\n',
                                                 encoding="utf-8")
            with self.assertRaisesRegex(lay.LayoutError, "block_signals.toml"):
                lay.load_layout(folder)

    def test_no_block_signals_file_means_no_lamps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            shutil.copy(OVAL / "map.toml", folder / "map.toml")
            shutil.copy(OVAL / "diagram.toml", folder / "diagram.toml")
            self.assertIsNone(lay.load_layout(folder).signals)

    def test_no_signals_table_means_no_lamps(self) -> None:
        import dataclasses

        diagram = dataclasses.replace(lay.load_layout(OVAL), signals=None)
        self.assertEqual(lay.LayoutState(diagram).signal_aspects(), {})


if __name__ == "__main__":
    unittest.main()
