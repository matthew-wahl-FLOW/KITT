"""Tests for the graphical Link Monitor's track plan (link_plan.py) and window (link_monitor_gui.py).

The plan tests are text only. The window test renders off screen (never shown) and is skipped
where GTK 3, its SVG loader or a display is missing, as on CI. No hardware.
"""

import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from services.pi_services import link_layout as lay
from services.pi_services import link_plan as lp

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
NS = {"svg": lp.SVG_NS}


def plan_text(diagram: lay.Diagram) -> str:
    return lp.load_plan(diagram.plan, diagram)


def element(svg: str, **attrs) -> ET.Element:
    root = ET.fromstring(svg)
    for el in root.iter():
        if all(el.get(f"data-{k.replace('_', '-')}") == v for k, v in attrs.items()):
            return el
    raise AssertionError(f"no element with {attrs}")


class PlanFileTests(unittest.TestCase):
    def test_plan_draws_every_block_and_both_legs_of_every_turnout(self) -> None:
        diagram = lay.load_layout(OVAL)
        self.assertEqual(diagram.plan, OVAL / "track-plan.svg")
        plan_text(diagram)

    def test_bad_plans_are_refused(self) -> None:
        diagram = lay.load_layout(OVAL)
        text = diagram.plan.read_text()
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "plan.svg"
            bad.write_text(text.replace('data-block="south_main"', 'data-block="nowhere"'))
            with self.assertRaisesRegex(lp.PlanError, "nowhere"):
                lp.load_plan(bad, diagram)
            bad.write_text(text.replace('data-turnout="T3" data-leg="thrown"', 'data-turnout="T3" data-leg="sideways"'))
            with self.assertRaisesRegex(lp.PlanError, "T3"):
                lp.load_plan(bad, diagram)
            bad.write_text(text.replace('data-block="north_bypass" ', ""))
            with self.assertRaisesRegex(lp.PlanError, "north_bypass"):
                lp.load_plan(bad, diagram)
            bad.write_text(text.replace('data-signal="south_main.B"', 'data-signal="south_main.C"'))
            with self.assertRaisesRegex(lp.PlanError, "south_main.C"):
                lp.load_plan(bad, diagram)
            bad.write_text(text.replace('data-signal="south_main.B" ', ""))
            with self.assertRaisesRegex(lp.PlanError, "south_main.B"):
                lp.load_plan(bad, diagram)
            bad.write_text("<svg")
            with self.assertRaises(lp.PlanError):
                lp.load_plan(bad, diagram)


class AssumedTurnoutTests(unittest.TestCase):
    """No servos yet: every turnout is closed (assumed) and the CSB1's <H> replies are ignored."""

    def test_turnouts_are_assumed_closed_and_replies_ignored(self) -> None:
        diagram = lay.load_layout(OVAL)
        self.assertFalse(diagram.turnouts_reported)
        state = lay.LayoutState(diagram)
        # The flashed sketch's own turnouts 1 and 2 report thrown; that is not this oval.
        self.assertFalse(state.update("csb1", "rx", "<H 1 1>", 1.0))
        self.assertFalse(state.update("csb1", "rx", "<H 2 1>", 1.0))
        state.update("csb1", "rx", "<iDCC-EX V-5.6.6 / MEGA / EX-CSB1 G-c389fe9>", 2.0)
        for name in diagram.turnouts:
            self.assertEqual(state.turnout_word(name), f"{name} closed (assumed)")
        svg = lp.styled_svg(plan_text(diagram), state)
        for name in diagram.turnouts:
            self.assertEqual(element(svg, turnout=name, leg="closed").get("stroke"), lp.TRACK_WASHED)
            unset = element(svg, turnout=name, leg="thrown")
            self.assertEqual((unset.get("stroke"), unset.get("stroke-dasharray")), (lp.UNSET_GREY, "4 3"))
            label = element(svg, turnout_label=name)
            self.assertEqual(label.get("fill"), lp.TURNOUT_TEXT)
            self.assertEqual(label.text, f"{name} closed*")
        lines = [text for text, _, _ in lp.info_lines(state, 3.0, lambda s: f"{s:.0f} s ago")]
        self.assertIn("* assumed: no turnout servos yet", lines)

    def test_turnouts_reported_must_be_a_boolean(self) -> None:
        import tomllib

        from services.pi_services import dispatch_map as dm

        with open(OVAL / "diagram.toml", "rb") as f:
            data = tomllib.load(f)
        data["turnouts_reported"] = "yes"
        with self.assertRaisesRegex(lay.LayoutError, "turnouts_reported"):
            lay.parse_diagram(data, dm.load_map(OVAL / "map.toml"))
        data["turnouts_reported"] = True
        data["plan"] = "../elsewhere.svg"
        with self.assertRaisesRegex(lay.LayoutError, "plan"):
            lay.parse_diagram(data, dm.load_map(OVAL / "map.toml"))


class ReportedTurnoutTests(unittest.TestCase):
    """Once servos are fitted (turnouts_reported = true), <H id state> drives the colours."""

    def setUp(self) -> None:
        self.diagram = lay.load_layout(OVAL).with_demo_wiring()
        self.assertTrue(self.diagram.turnouts_reported)
        self.state = lay.LayoutState(self.diagram)
        self.plan = plan_text(self.diagram)

    def test_unknown_until_reported(self) -> None:
        svg = lp.styled_svg(self.plan, self.state)
        label = element(svg, turnout_label="T1")
        self.assertEqual(label.get("fill"), lp.UNKNOWN_GREY)
        self.assertEqual(label.text, "T1 ?")
        self.assertEqual(element(svg, turnout="T1", leg="closed").get("stroke"), lp.TRACK_WASHED)
        self.assertIsNone(element(svg, turnout="T1", leg="thrown").get("stroke-dasharray"))   # unknown: not dashed

    def test_colour_follows_the_reported_direction(self) -> None:
        self.state.update("csb1", "rx", "<H 1 1>", 1.0)
        svg = lp.styled_svg(self.plan, self.state)
        self.assertEqual(element(svg, turnout="T1", leg="thrown").get("stroke"), lp.TRACK_WASHED)
        self.assertEqual(element(svg, turnout="T1", leg="closed").get("stroke"), lp.UNSET_GREY)
        self.assertEqual(element(svg, turnout="T1", leg="closed").get("stroke-dasharray"), "4 3")
        self.assertEqual(element(svg, turnout_label="T1").text, "T1 thrown")
        self.state.update("csb1", "rx", "<H 1 0>", 2.0)
        svg = lp.styled_svg(self.plan, self.state)
        self.assertEqual(element(svg, turnout="T1", leg="closed").get("stroke"), lp.TRACK_WASHED)
        self.assertEqual(element(svg, turnout="T1", leg="thrown").get("stroke"), lp.UNSET_GREY)

    def test_commands_sent_do_not_move_a_turnout(self) -> None:
        self.state.update("csb1", "tx", "<H 1 1>", 1.0)
        self.assertIsNone(self.state.turnouts["T1"])


class OccupancyColourTests(unittest.TestCase):
    def test_occupied_free_unknown_and_no_detector(self) -> None:
        demo = lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())
        demo.update("csb1", "rx", "<Q 103>", 1.0)
        demo.update("csb1", "rx", "<q 105>", 1.0)
        svg = lp.styled_svg(plan_text(demo.diagram), demo)
        occupied = element(svg, block="north_main")
        self.assertEqual((occupied.get("stroke"), occupied.get("stroke-width")), (lp.OCCUPIED_BLUE, "7"))
        self.assertEqual(element(svg, label="north_main").get("fill"), lp.OCCUPIED_BLUE)
        self.assertEqual(element(svg, block="south_main").get("stroke"), lp.TRACK_WASHED)  # free: washed blue
        self.assertEqual(element(svg, block="north_bypass").get("stroke-opacity"), "0.35")  # unknown: faded

        real = lay.LayoutState(lay.load_layout(OVAL))
        real.update("csb1", "rx", "<Q 103>", 1.0)
        svg = lp.styled_svg(plan_text(real.diagram), real)
        self.assertEqual(element(svg, block="north_main").get("stroke"), lp.TRACK_WASHED)   # no detector
        self.assertIsNone(element(svg, block="north_main").get("stroke-opacity"))

    def test_train_name_on_the_label(self) -> None:
        demo = lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())
        demo.update("csb1", "rx", "<Q 101>", 1.0)
        demo.update("rfid", "rx", "TAG 0A1B2C3D4E", 1.0)
        svg = lp.styled_svg(plan_text(demo.diagram), demo)
        label = element(svg, label="west_curve")
        self.assertEqual("".join(label.itertext()), "B1 · 6313")

    def test_output_is_still_an_svg_with_the_same_elements(self) -> None:
        diagram = lay.load_layout(OVAL)
        text = plan_text(diagram)
        svg = lp.styled_svg(text, lay.LayoutState(diagram))
        signal_parts = sum(1 for g in ET.fromstring(text).iter()
                           if g.get("data-signals") is not None or g.get("data-legend") == "signal"
                           for _ in g.iter())
        after = [el.tag for el in ET.fromstring(svg).iter()]
        # the same drawing, less the signal lamps and their legend entry
        self.assertEqual(len(after), len(list(ET.fromstring(text).iter())) - signal_parts)
        self.assertTrue(svg.startswith("<svg"))


class OccupancySourceTests(unittest.TestCase):
    """The occupancy engine's view on the plan: where each block's state comes from."""

    def test_source_tags_logic_dashes_and_unknown_hatching(self) -> None:
        real = lay.LayoutState(lay.load_layout(OVAL))
        marks = {"west_curve": ("CLEAR", "SENSOR"), "north_main": ("OCCUPIED", "LOGIC"),
                 "east_curve": ("OCCUPIED", "SENSOR+LOGIC"), "north_bypass": ("UNKNOWN", "UNKNOWN"),
                 "south_main": ("UNKNOWN", "UNKNOWN"), "south_bypass": ("UNKNOWN", "UNKNOWN")}
        svg = lp.styled_svg(plan_text(real.diagram), real, occupancy=marks)
        self.assertTrue("".join(element(svg, label="west_curve").itertext()).endswith("[S]"))
        self.assertTrue("".join(element(svg, label="north_main").itertext()).endswith("[L]"))
        self.assertTrue("".join(element(svg, label="east_curve").itertext()).endswith("[S+L]"))
        self.assertTrue("".join(element(svg, label="north_bypass").itertext()).endswith("[?]"))
        logic = element(svg, block="north_main")
        self.assertEqual((logic.get("stroke"), logic.get("stroke-dasharray")), (lp.OCCUPIED_BLUE, "9 5"))
        root = ET.fromstring(svg)
        hatch = root.find(".//svg:g[@data-occupancy-hatch='true']", NS)
        self.assertEqual(len(hatch), 3)                                   # the three UNKNOWN blocks
        self.assertIsNotNone(root.find(f".//svg:pattern[@id='{lp.HATCH_ID}']", NS))
        self.assertEqual([t for t, _, _ in lp.OCCUPANCY_KEY], ["[S]", "[L]", "[S+L]", "[?]"])

    def test_without_the_engine_nothing_changes(self) -> None:
        real = lay.LayoutState(lay.load_layout(OVAL))
        text = plan_text(real.diagram)
        self.assertEqual(lp.styled_svg(text, real), lp.styled_svg(text, real, occupancy={}))


class SignalLampTests(unittest.TestCase):
    """Trains run both ways, so the owner asked for no signal lamps on KITT LINK's map (2026-12-10).
    The plan file still marks where the real lamps will stand."""

    def test_no_lamps_or_lamp_key_on_the_map(self) -> None:
        demo = lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())
        demo.update("csb1", "rx", "<Q 102>", 2.0)
        text = plan_text(demo.diagram)
        self.assertIn("data-signal=", text)
        svg = lp.styled_svg(text, demo)
        self.assertNotIn("data-signal", svg)
        self.assertNotIn(">Signal<", svg)
        lines = [text for text, _, _ in lp.info_lines(demo, 3.0, lambda s: f"{s:.0f} s ago")]
        self.assertNotIn("SIGNALS", lines)
        self.assertFalse(any("lamps:" in line for line in lines))
        self.assertEqual(element(svg, block="east_curve").get("stroke-width"), "7")   # occupied: bold


class TrackColourTests(unittest.TestCase):
    """Owner, 2026-12-11: washed Flow blue track, occupied solid Flow blue, next block mid blue."""

    def test_pending_block_and_gaps(self) -> None:
        demo = lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())
        demo.update("csb1", "rx", "<Q 101>", 1.0)
        svg = lp.styled_svg(plan_text(demo.diagram), demo, pending=("north_main", "west_curve"))
        nxt = element(svg, block="north_main")
        self.assertEqual((nxt.get("stroke"), nxt.get("stroke-width")), (lp.PENDING_BLUE, "6"))
        self.assertEqual(element(svg, block="west_curve").get("stroke"), lp.OCCUPIED_BLUE)   # occupied wins
        root = ET.fromstring(svg)
        gaps = root.find(".//svg:path[@data-gaps='true']", NS)
        self.assertEqual(gaps.get("stroke"), lp.GAP_BLACK)
        self.assertEqual(lp.OCCUPIED_BLUE, "#0000DD")                    # flowengineering.ca


class ProgTrackTests(unittest.TestCase):
    """The programming track: a loco on it from an address read, or from its current at power-on."""

    def setUp(self) -> None:
        self.diagram = lay.load_layout(OVAL)
        self.assertEqual(self.diagram.prog, lay.ProgConfig(track="B", min_ma=10))
        self.state = lay.LayoutState(self.diagram)
        self.plan = plan_text(self.diagram)

    def feed(self, *lines, ts=1.0) -> None:
        for line in lines:
            self.state.update("csb1", "rx", line, ts)

    def test_unknown_until_the_csb1_says(self) -> None:
        self.assertEqual(self.state.prog_state(), lay.PROG_UNKNOWN)
        svg = lp.styled_svg(self.plan, self.state)
        self.assertEqual(element(svg, prog="track").get("stroke-opacity"), "0.35")
        self.assertEqual(element(svg, prog_state="true").text, "?")

    def test_address_read_names_the_loco(self) -> None:
        self.feed("<r 6313>")
        self.assertEqual((self.state.prog_state(), self.state.prog_text()), (lay.PROG_LOCO, "6313"))
        svg = lp.styled_svg(self.plan, self.state)
        self.assertEqual(element(svg, prog="track").get("stroke"), lp.OCCUPIED_BLUE)
        self.assertEqual(element(svg, prog_state="true").text, "6313")
        lines = [t for t, _, _ in lp.info_lines(self.state, 4.0, lambda s: f"{s:.0f} s ago")]
        self.assertIn("6313 on it (address read)  3 s ago", lines)
        self.feed("<r -1>")
        self.assertEqual(self.state.prog_state(), lay.PROG_EMPTY)

    def test_current_at_power_on_as_captured_from_the_csb1(self) -> None:
        self.feed("<= A MAIN>", "<= B PROG>", "<p1 B>", "<* TRACK B ALERT  803mA *>",
                  "<* TRACK B NORMAL (after 20msec/20msec) 60mA *>")
        self.assertEqual((self.state.prog_state(), self.state.prog_text()), (lay.PROG_LOCO, "loco"))
        self.feed("<* TRACK A NORMAL (after 20msec/20msec) 3mA *>")      # the main track: ignored
        self.assertEqual(self.state.prog_state(), lay.PROG_LOCO)
        self.feed("<* TRACK B NORMAL (after 20msec/20msec) 2mA *>")
        self.assertEqual(self.state.prog_state(), lay.PROG_EMPTY)

    def test_follows_the_track_manager_and_resets_on_restart(self) -> None:
        self.feed("<= B MAIN>", "<= A PROG>", "<* TRACK A NORMAL (after 20msec/20msec) 45mA *>")
        self.assertEqual(self.state.prog_state(), lay.PROG_LOCO)
        self.feed("<iDCC-EX V-5.6.6 / ESP32 / EXCSB1>")
        self.assertEqual(self.state.prog_state(), lay.PROG_UNKNOWN)

    def test_config_and_plan_checks(self) -> None:
        import tomllib

        from services.pi_services import dispatch_map as dm

        with open(OVAL / "diagram.toml", "rb") as f:
            data = tomllib.load(f)
        dmap = dm.load_map(OVAL / "map.toml")
        for bad in ({"track": "Z"}, {"min_ma": 0}, {"min_ma": True}, {"where": "centre"}):
            data["prog"] = bad
            with self.assertRaises(lay.LayoutError):
                lay.parse_diagram(data, dmap)
        text = self.diagram.plan.read_text()
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "plan.svg"
            bad.write_text(text.replace('data-prog="track"', 'data-prog="elsewhere"'))
            with self.assertRaisesRegex(lp.PlanError, "programming track"):
                lp.load_plan(bad, self.diagram)


class KeyTests(unittest.TestCase):
    def test_key_is_under_the_plan_not_in_the_list(self) -> None:
        from services.pi_services import link_monitor as lm
        from services.pi_services import link_monitor_gui as gui

        state = lm.MonitorState()
        state.layout = lay.LayoutState(lay.load_layout(OVAL))
        side, key = gui.side_markup(state, 1.0), gui.key_markup(state)
        self.assertIn("BLOCKS", side)
        self.assertNotIn("KEY", side)
        self.assertIn(">KEY<", key)
        self.assertNotIn("signal", key)
        for _, meaning in lp.KEY + lp.FOCUS_KEY:
            self.assertIn(meaning.replace(" ", "\u00a0"), key)      # no line break inside an entry
        state.layout = None
        self.assertEqual(gui.key_markup(state), "")


class PaneUpdateTests(unittest.TestCase):
    """The panes append new lines only; a rescan of the port holders must not redraw them."""

    def test_append_only_new_lines_and_rebuild_on_filter_or_pause(self) -> None:
        from services.pi_services import link_monitor as lm
        from services.pi_services import link_monitor_gui as gui

        state = lm.MonitorState()
        state.ingest(lm.Event(ts=1.0, link="csb1", dir="rx", line="<p0>"))
        action, events = gui.new_events(None, 0, state, "csb1")
        self.assertEqual((action, len(events)), ("rebuild", 1))
        key, last = (state.filter, state.paused), events[-1].seq
        state.version += 1                                   # what a holder rescan does
        self.assertEqual(gui.new_events(key, last, state, "csb1"), ("same", []))
        state.ingest(lm.Event(ts=2.0, link="csb1", dir="rx", line="<p1>"))
        state.ingest(lm.Event(ts=2.0, link="rfid", dir="rx", line="TAG 0A1B2C3D4E"))
        action, events = gui.new_events(key, last, state, "csb1")
        self.assertEqual((action, [e.line for e in events]), ("append", ["<p1>"]))
        state.cycle_filter()
        self.assertEqual(gui.new_events(key, last, state, "csb1")[0], "rebuild")


def gui_available() -> bool:
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except (ImportError, ValueError):
        return False
    return any(f.get_name() == "svg" for f in GdkPixbuf.Pixbuf.get_formats())


@unittest.skipUnless(gui_available(), "GTK 3 with an SVG loader and a display are needed")
class GuiSnapshotTests(unittest.TestCase):
    def test_demo_window_renders_off_screen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            png = pathlib.Path(tmp) / "window.png"
            proc = subprocess.run(
                [sys.executable, "-m", "services.pi_services.link_monitor", "--gui", "--demo", "--demo-speed", "5",
                 "--duration", "2", "--snapshot", str(png)],
                cwd=REPO, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertNotIn("TypeError", proc.stderr)
            self.assertGreater(png.stat().st_size, 20_000)


class PanelCropTest(unittest.TestCase):
    """The Monitor panel's plan: legend dropped, viewBox cropped to the track and its labels."""

    def test_oval_plan_is_cropped_and_keeps_its_drawing_units(self) -> None:
        import pathlib
        import xml.etree.ElementTree as ET

        from services.pi_services import link_plan as lp

        text = (pathlib.Path(lp.__file__).resolve().parents[2] / "kitt/layouts/oval-4x8/track-plan.svg").read_text()
        out = lp.panel_svg(text)
        root = ET.fromstring(out)
        x, y, w, h = (float(v) for v in root.get("viewBox").split())
        self.assertEqual((x, y), (40.0, 22.0))                  # board 52..628 less 12; top label 38 less 16
        self.assertEqual(x + w, 640.0)
        self.assertLess(y + h, 390.0)                           # above the legend row (y 390-402)
        self.assertGreater(y + h, 366.0)                        # below the south labels (y 366)
        self.assertNotIn('data-legend="true"', out)
        self.assertIn('data-block="west_curve"', out)

    def test_bad_or_plain_svg_is_left_alone(self) -> None:
        from services.pi_services import link_plan as lp

        self.assertEqual(lp.panel_svg("not svg"), "not svg")
        plain = '<svg xmlns="http://www.w3.org/2000/svg"><text y="5">x</text></svg>'
        self.assertEqual(lp.panel_svg(plain), plain)            # no viewBox: unchanged

if __name__ == "__main__":
    unittest.main()
