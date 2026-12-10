"""Tests for the Link Monitor's track diagram (services/pi_services/link_layout.py).

Text and TOML only. No hardware and no serial device: occupancy is fed as tapped lines.
"""

import copy
import io
import pathlib
import re
import tomllib
import unittest

from services.pi_services import dispatch_map as dm
from services.pi_services import link_layout as lay
from services.pi_services import link_monitor as lm

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
CURVES = {"west_curve", "east_curve"}
STRAIGHTS = {"north_main", "north_bypass", "south_main", "south_bypass"}


def oval_data() -> dict:
    with open(OVAL / "diagram.toml", "rb") as f:
        return tomllib.load(f)


def oval_map() -> dm.DispatchMap:
    return dm.load_map(OVAL / "map.toml")


def demo_state() -> lay.LayoutState:
    """The oval with made-up detectors 101..106 (100 + block ID) and the reader in B1."""
    return lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())


def feed(state: lay.LayoutState, *lines: str, link: str = "csb1", direction: str = "rx", ts: float = 1.0) -> None:
    for line in lines:
        state.update(link, direction, line, ts)


def drawn(state: lay.LayoutState, view=None) -> str:
    return "\n".join("".join(text for text, _ in row) for row in state.rows(view))


class OvalDiagramTests(unittest.TestCase):
    def test_loads_with_every_block_drawn_in_every_view(self) -> None:
        diagram = lay.load_layout(OVAL)
        self.assertEqual(set(diagram.blocks), CURVES | STRAIGHTS)
        self.assertGreaterEqual(len(diagram.views), 2)
        sizes = [(v.width, v.height) for v in diagram.views]
        self.assertEqual(sizes, sorted(sizes))
        self.assertLessEqual(diagram.views[0].width, 76, "the small view must fit an 80-column terminal")
        for view in diagram.views:
            self.assertEqual(len(view.art), len(view.mask))
            self.assertTrue(all(len(row) == view.width for row in view.art + view.mask))

    def test_adjacency_comes_from_the_gaps(self) -> None:
        diagram = lay.load_layout(OVAL)
        for curve in CURVES:
            self.assertEqual(diagram.adjacent[curve], STRAIGHTS)
        for straight in STRAIGHTS:
            self.assertEqual(diagram.adjacent[straight], CURVES)

    def test_turnout_ids_match_the_candidate_sketch(self) -> None:
        manifest = dm.load_sketch_manifest(OVAL / "myAutomation.ino")
        sketch_ids = {v for k, v in manifest.aliases.items() if k.startswith("T_")}
        self.assertEqual(set(lay.load_layout(OVAL).turnouts.values()), sketch_ids)

    def test_real_wiring_has_one_detector_and_no_reader_yet(self) -> None:
        state = lay.LayoutState(lay.load_layout(OVAL))
        feed(state, "<Q 101>", "<Q 1>", "<Q 40>")
        states = {title: s for title, s, _, _ in state.block_lines()}
        self.assertEqual(states["B1 west curve"], lay.UNKNOWN)   # its detector is the Mega's B1 channel, no report yet
        self.assertTrue(all(s == lay.NO_DETECTOR for title, s in states.items() if title != "B1 west curve"))
        self.assertFalse(state.update("rfid", "rx", "TAG 0A1B2C3D4E", 1.0))
        self.assertNotIn("━", drawn(state))

    def test_view_for_picks_the_largest_that_fits(self) -> None:
        diagram = lay.load_layout(OVAL)
        small, large = diagram.views[0], diagram.views[-1]
        self.assertIs(diagram.view_for(200, 50), large)
        self.assertIs(diagram.view_for(large.width - 1, 50), small)
        self.assertIs(diagram.view_for(10, 3), small)


class LayoutStateTests(unittest.TestCase):
    def test_detector_edges(self) -> None:
        state = demo_state()
        self.assertEqual(state.block_state("north_main"), lay.UNKNOWN)
        feed(state, "<Q 103>")
        self.assertEqual(state.block_state("north_main"), lay.OCCUPIED)
        self.assertIn("━━━ B3 north main ━━━", drawn(state))
        feed(state, "<q 103>")
        self.assertEqual(state.block_state("north_main"), lay.FREE)

    def test_only_board_replies_count(self) -> None:
        state = demo_state()
        for direction in ("tx", "refused"):
            feed(state, "<Q 103>", "<H 1 1>", direction=direction)
        self.assertEqual(state.block_state("north_main"), lay.UNKNOWN)
        self.assertIsNone(state.turnouts["T1"])
        feed(state, "<Q 103>", link="rfid")
        self.assertEqual(state.block_state("north_main"), lay.UNKNOWN)

    def test_unmapped_sensor_and_turnout_are_ignored(self) -> None:
        state = demo_state()
        self.assertFalse(state.update("csb1", "rx", "<Q 40>", 1.0))
        self.assertFalse(state.update("csb1", "rx", "<H 99 1>", 1.0))
        self.assertFalse(state.update("csb1", "rx", "<Q 40 40 1>", 1.0))

    def test_turnout_leg_not_set_is_dim(self) -> None:
        state = demo_state()
        feed(state, "<Q 101>", "<H 1 1>")
        small = state.diagram.views[0]
        row0 = state.rows(small)[0]
        text = "".join(t for t, _ in row0)
        # T1 thrown: the main-side leg (just after the turnout) is dashed and dim; the curve is heavy.
        col = small.mask[0].index("1")
        self.assertEqual(text[col], "┄")
        self.assertTrue(text.startswith("┏━━"))
        styles = [style for t, style in row0 for _ in t]
        self.assertEqual(styles[col], "dim")
        self.assertIn("THROWN", state.turnout_text())

    def test_restart_banner_forgets_everything(self) -> None:
        state = demo_state()
        feed(state, "<Q 101>", "<H 1 1>")
        feed(state, "TAG 0A1B2C3D4E", link="rfid")
        feed(state, "<iDCC-EX V-5.6.6 / MEGA / EX-CSB1 G-c389fe9>")
        self.assertTrue(all(s == lay.UNKNOWN for _, s, _, _ in state.block_lines()))
        self.assertTrue(all(t is None for t in state.turnouts.values()))
        self.assertTrue(all(not train for _, _, _, train in state.block_lines()))

    def test_link_events_set_watching(self) -> None:
        state = demo_state()
        self.assertFalse(state.watching)
        feed(state, "/dev/ttyUSB0", direction="open")
        self.assertTrue(state.watching)
        feed(state, "", direction="linkdown")
        self.assertFalse(state.watching)
        self.assertEqual(state.csb1_link, "LINK DOWN")


class TrainLabelTests(unittest.TestCase):
    def trains(self, state):
        return {title.split()[0]: train for title, _, _, train in state.block_lines() if train}

    def test_tag_names_the_train_and_it_follows_the_occupancy(self) -> None:
        state = demo_state()
        feed(state, "<Q 101>")
        feed(state, "TAG 0a1b2c3d4e", link="rfid")
        self.assertEqual(self.trains(state), {"B1": "6313"})
        feed(state, "<Q 103>")                   # moves into the north main: spans both
        self.assertEqual(self.trains(state), {"B1": "6313", "B3": "6313"})
        feed(state, "<q 101>")                   # leaves the west curve
        self.assertEqual(self.trains(state), {"B3": "6313"})
        feed(state, "<Q 102>", "<q 103>", "<Q 106>", "<q 102>", "<Q 101>", "<q 106>")
        self.assertEqual(self.trains(state), {"B1": "6313"})

    def test_unknown_tag_is_shown_by_its_number(self) -> None:
        state = demo_state()
        feed(state, "TAG 00FFEE1122", link="rfid")
        self.assertEqual(self.trains(state), {"B1": "tag 00FFEE1122"})

    def test_two_labelled_neighbours_is_ambiguous(self) -> None:
        state = demo_state()
        feed(state, "<Q 103>", "<Q 105>")
        state.blocks["north_main"].train = "A"
        state.blocks["south_main"].train = "B"
        feed(state, "<Q 102>")                   # east curve touches both
        self.assertNotIn("B2", self.trains(state))

    def test_reading_again_moves_the_label(self) -> None:
        state = demo_state()
        state.blocks["east_curve"].train = "6313"
        feed(state, "TAG 0A1B2C3D4E", link="rfid")
        self.assertEqual(self.trains(state), {"B1": "6313"})


class MegaChannelTests(unittest.TestCase):
    """A block detector on an Arduino Mega reports OCC lines on the rfid link (see mega_feed.py)."""

    def test_west_curve_is_the_mega_channel_b1(self) -> None:
        self.assertEqual(lay.load_layout(OVAL).mega_channels, {"west_curve": "B1"})

    def test_occ_lines_set_the_block_and_its_lamps(self) -> None:
        state = lay.LayoutState(lay.load_layout(OVAL))
        self.assertEqual(state.block_state("west_curve"), lay.UNKNOWN)
        self.assertTrue(state.update("rfid", "rx", "OCC B1 OCCUPIED", 1.0))
        self.assertEqual(state.block_state("west_curve"), lay.OCCUPIED)
        aspects = state.signal_aspects()
        self.assertEqual(aspects["west_curve.A"], "red")         # its own block is occupied
        # The other blocks have no detector, so they are unknown, and unknown never shows clear: every lamp is red.
        self.assertEqual(set(aspects.values()), {"red"})
        self.assertTrue(state.update("rfid", "rx", "OCC B1 CLEAR", 2.0))
        self.assertEqual(state.block_state("west_curve"), lay.FREE)

    def test_other_channels_and_other_links_are_ignored(self) -> None:
        state = lay.LayoutState(lay.load_layout(OVAL))
        self.assertFalse(state.update("rfid", "rx", "OCC B9 OCCUPIED", 1.0))   # no such channel
        self.assertFalse(state.update("csb1", "rx", "OCC B1 OCCUPIED", 1.0))   # not the Mega's link
        self.assertEqual(state.block_state("west_curve"), lay.UNKNOWN)

    def test_a_block_with_a_mega_channel_is_not_no_detector(self) -> None:
        state = lay.LayoutState(lay.load_layout(OVAL))
        self.assertNotEqual(state.block_state("west_curve"), lay.NO_DETECTOR)
        self.assertEqual(state.block_state("east_curve"), lay.NO_DETECTOR)


class DiagramValidationTests(unittest.TestCase):
    def check_error(self, data: dict, pattern: str) -> None:
        with self.assertRaisesRegex(lay.LayoutError, pattern):
            lay.parse_diagram(data, oval_map())

    def test_the_file_is_valid(self) -> None:
        lay.parse_diagram(oval_data(), oval_map())

    def test_mask_rows_must_match(self) -> None:
        data = oval_data()
        data["views"][0]["mask"] = data["views"][0]["mask"].rstrip("\n").rsplit("\n", 1)[0]
        self.check_error(data, "rows but mask has")

    def test_unknown_code(self) -> None:
        data = oval_data()
        data["views"][0]["mask"] = data["views"][0]["mask"].replace("N", "Z", 1)
        self.check_error(data, "'Z' is not in")

    def test_a_block_must_be_drawn(self) -> None:
        data = oval_data()
        for view in data["views"]:
            view["mask"] = view["mask"].replace("P", "|")
        self.check_error(data, "south_bypass")

    def test_code_on_a_blank(self) -> None:
        data = oval_data()
        rows = data["views"][0]["mask"].split("\n")
        rows[3] = rows[3][:30] + "N" + rows[3][31:]
        data["views"][0]["mask"] = "\n".join(rows)
        self.check_error(data, "marks a blank")

    def test_codes_name_real_blocks_and_turnouts(self) -> None:
        data = copy.deepcopy(oval_data())
        data["codes"]["W"] = {"block": "nowhere"}
        self.check_error(data, "not in map.toml")
        data = copy.deepcopy(oval_data())
        data["codes"]["1"] = {"turnout": "T9", "leg": "closed", "block": "west_curve"}
        self.check_error(data, "not in \\[turnouts\\]")

    def test_rfid_settings(self) -> None:
        data = copy.deepcopy(oval_data())
        data["rfid"]["block"] = "attic"
        self.check_error(data, "rfid")
        data = copy.deepcopy(oval_data())
        data["rfid"]["tags"] = {"XYZ": "6313"}
        self.check_error(data, "10 hex digits")
        data = copy.deepcopy(oval_data())
        data["rfid"] = {"block": "west_curve", "tags": {"0a1b2c3d4e": "6313"}}
        diagram = lay.parse_diagram(data, oval_map())
        self.assertEqual(diagram.tags, {"0A1B2C3D4E": "6313"})

    def test_unknown_top_level_key(self) -> None:
        data = oval_data()
        data["art"] = "x"
        self.check_error(data, "unknown key")

    def test_missing_folder(self) -> None:
        with self.assertRaises(lay.LayoutError):
            lay.load_layout(REPO / "no-such-layout")


class MonitorLayoutTests(unittest.TestCase):
    def run_monitor(self, argv) -> str:
        out = io.StringIO()
        self.assertEqual(lm.run(lm.build_parser().parse_args(argv), out=out), 0)
        return out.getvalue()

    def test_demo_prints_layout_lines(self) -> None:
        text = self.run_monitor(["--demo", "--headless", "--duration", "1.5", "--demo-speed", "20"])
        layout_lines = [line for line in text.splitlines() if line.startswith("LAYOUT |")]
        self.assertTrue(layout_lines)
        self.assertTrue(any(re.search(r"B\d OCC", line) for line in layout_lines), layout_lines)

    def test_no_layout_and_bad_layout_still_run(self) -> None:
        text = self.run_monitor(["--demo", "--headless", "--no-layout", "--duration", "0.3"])
        self.assertNotIn("LAYOUT |", text)
        text = self.run_monitor(["--demo", "--headless", "--layout", str(REPO / "no-such-layout"),
                                 "--duration", "0.3"])
        self.assertIn("layout not shown", text)
        self.assertNotIn("LAYOUT |", text)

    def test_compact_has_a_layout_line(self) -> None:
        text = self.run_monitor(["--demo", "--compact", "--headless", "--duration", "0.3"])
        self.assertIn("LAYOUT |", text)


@unittest.skipUnless(lm._rich_available(), "rich is not installed")
class RichLayoutRenderTests(unittest.TestCase):
    def render(self, width: int, height: int) -> str:
        from rich.console import Console

        state = lm.MonitorState()
        lm.demo_holders(state)
        state.layout = demo_state()
        feed(state.layout, "/dev/ttyUSB0", direction="open")
        feed(state.layout, "<Q 103>", "<H 3 1>")
        console = Console(file=io.StringIO(), width=width, height=height, color_system=None)
        console.print(lm.RichRenderer(console=console).render(state, 2.0))
        return console.file.getvalue()

    def test_layout_on_top_and_panes_below(self) -> None:
        for width, height in ((80, 24), (132, 40), (180, 50)):
            text = self.render(width, height)
            lines = text.splitlines()
            self.assertLessEqual(max(len(line) for line in lines), width)
            layout_row = next(i for i, line in enumerate(lines) if "LAYOUT ·" in line)
            pane_row = next(i for i, line in enumerate(lines) if "CSB1  ·  DCC-EX" in line)
            self.assertLess(layout_row, pane_row)
            self.assertGreaterEqual(pane_row, height // 2 - 4, (width, height))
            self.assertIn("B3 north main", text)
            self.assertIn(lm.DISCLAIMER, text)
        self.assertIn("OCCUPIED", self.render(132, 40))

    def test_layout_error_is_shown_not_raised(self) -> None:
        from rich.console import Console

        state = lm.MonitorState()
        state.layout_error = "cannot read diagram.toml"
        console = Console(file=io.StringIO(), width=100, height=30, color_system=None)
        console.print(lm.RichRenderer(console=console).render(state, 2.0))
        self.assertIn("layout not shown", console.file.getvalue())


if __name__ == "__main__":
    unittest.main()
