"""Tests for KITT LINK's loco table and path highlight (link_locos.py and the plan focus). Text only,
no GTK window, no hardware."""

import pathlib
import tempfile
import unittest

from services.pi_services import link_layout as lay
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm
from services.pi_services import link_plan as lp

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"


def demo_state() -> lm.MonitorState:
    state = lm.MonitorState()
    state.layout = lay.LayoutState(lay.load_layout(OVAL).with_demo_wiring())
    return state


def feed(state, ts, line, direction="rx", prog=""):
    state.ingest(lm.Event(ts=ts, link="csb1", dir=direction, line=line, prog=prog))


class LocoBookTests(unittest.TestCase):
    def test_reports_give_speed_and_direction(self) -> None:
        state = lm.MonitorState()
        feed(state, 1.0, "<l 6313 0 151 3>")          # forward, speed byte 23 -> step 22, F0 F1
        feed(state, 2.0, "<l 6303 0 5 0>")            # reverse, step 4
        seen = {s.cab: s for s in state.locos.active(3.0)}
        self.assertEqual(llo.speed_text(seen[6313]), ("22/126", "FWD"))
        self.assertEqual(llo.speed_text(seen[6303]), ("4/126", "REV"))
        self.assertEqual([s.cab for s in state.locos.active(3.0)], [6303, 6313])   # newest first
        self.assertEqual(state.locos.active(3.0 + llo.ACTIVE_S + 10), [])

    def test_route_start_marks_the_automation_until_it_ends(self) -> None:
        state = lm.MonitorState()
        feed(state, 1.0, "</ START 101>", "tx", "lap_scheduler")
        seen = state.locos.locos[6313]
        self.assertEqual(llo.control(seen, 2.0)[0], llo.AUTOMATION)
        self.assertEqual(state.locos.automation(seen, 2.0).name, "Lap test (6313)")
        feed(state, 3.0, "</ KILL ALL>", "tx", "lap_scheduler")
        self.assertIsNone(state.locos.automation(seen, 4.0))

    def test_automation_ends_on_power_off_restart_or_time(self) -> None:
        for end in ("<p0>", "<iDCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master>"):
            state = lm.MonitorState()
            feed(state, 1.0, "</ START 101>", "tx")
            feed(state, 2.0, end)
            self.assertIsNone(state.locos.automation(state.locos.locos[6313], 3.0), end)
        state = lm.MonitorState()
        feed(state, 1.0, "</ START 101>", "tx")
        self.assertIsNone(state.locos.automation(state.locos.locos[6313], 1.0 + 3600))

    def test_manual_control_names_the_program(self) -> None:
        state = lm.MonitorState()
        feed(state, 1.0, "<t 1 6313 20 1>", "tx", "usbmon")
        seen = state.locos.locos[6313]
        self.assertEqual(llo.control(seen, 2.0, ["chromium"]), (llo.MANUAL, "manual: WebThrottle (browser)"))
        feed(state, 3.0, "<t 6313 0 1>", "tx", "supervised_lap")
        self.assertEqual(llo.control(seen, 4.0), (llo.MANUAL, "manual: supervised_lap"))
        self.assertEqual(llo.control(llo.LocoSeen(1), 4.0)[0], llo.UNKNOWN_CONTROL)


class RosterTests(unittest.TestCase):
    def test_the_roster_has_6303_with_its_picture(self) -> None:
        roster, problem = llo.load_roster()
        self.assertEqual(problem, "")
        self.assertEqual(roster[6303].model, "EMD SD40-2")
        self.assertTrue(roster[6303].picture.exists())
        self.assertIn(6313, roster)

    def test_a_bad_address_is_a_problem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "roster.toml"
            path.write_text("[[locos]]\nid = 99999\n")
            self.assertIn("out of range", llo.load_roster(path)[1])
            self.assertEqual(llo.load_roster(pathlib.Path(tmp) / "none.toml"), ({}, ""))


class PathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = demo_state()
        layout = self.state.layout
        for line in ["<H 1 0>", "<H 2 0>", "<H 3 0>", "<H 4 0>"] + [f"<q {100 + n}>" for n in range(1, 7)]:
            layout.update("csb1", "rx", line, 1.0)
        self.layout = layout

    def test_path_follows_the_turnouts_until_a_block_that_is_not_clear(self) -> None:
        self.layout.update("csb1", "rx", "<Q 102>", 2.0)        # east curve occupied
        path = llo.path_ahead(self.layout, "west_curve", "A")  # out of the north end: T1 closed
        self.assertEqual(path, [("north_main", llo.CLEAR), ("east_curve", llo.NOT_CLEAR)])

    def test_round_the_loop_stops_before_its_own_block(self) -> None:
        path = llo.path_ahead(self.layout, "west_curve", "A")
        self.assertEqual([b for b, _ in path], ["north_main", "east_curve", "south_main"])
        self.assertTrue(all(kind == llo.CLEAR for _, kind in path))

    def test_unknown_turnout_ends_the_path(self) -> None:
        self.layout.turnouts["T1"] = None
        path = llo.path_ahead(self.layout, "west_curve", "A")
        self.assertEqual(path[-1][1], llo.END)

    def test_direction_from_the_block_it_came_from(self) -> None:
        location = llo.Location("west_curve", "RFID tag", heading_from="south_main")
        found = llo.paths(self.layout, location)
        self.assertEqual(list(found), ["A"])                  # leaving by the north end
        both = llo.paths(self.layout, llo.Location("west_curve", "RFID tag"))
        self.assertEqual(sorted(both), ["A", "B"])


class LocateAndFocusTests(unittest.TestCase):
    def test_single_loco_and_single_occupied_block_is_assumed(self) -> None:
        state = demo_state()
        feed(state, 1.0, "<l 6313 0 151 0>")
        state.layout.update("csb1", "rx", "<Q 102>", 1.5)
        seen = state.locos.locos[6313]
        where = llo.locate(seen, {}, state.layout, state.locos.active(2.0))
        self.assertEqual(where.block, "east_curve")
        self.assertTrue(where.how.startswith("assumed"))
        feed(state, 2.0, "<l 6303 0 151 0>")                 # a second loco: no longer assumed
        self.assertIsNone(llo.locate(seen, {}, state.layout, state.locos.active(3.0)).block)

    def test_focus_draws_loco_path_and_stop(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        state = demo_state()
        for line in ["<H 1 0>", "<H 2 0>", "<H 3 0>", "<H 4 0>"] + [f"<q {100 + n}>" for n in range(1, 7)]:
            state.layout.update("csb1", "rx", line, 1.0)
        feed(state, 1.0, "<l 6313 0 151 0>")
        state.layout.update("csb1", "rx", "<Q 101>", 1.5)     # west curve occupied: 6313 there (assumed)
        focus, text = gui.loco_focus(state, {}, 6313, 2.0)
        self.assertEqual(focus.block, "west_curve")
        self.assertIn("north_main", focus.clear)
        self.assertIn("both ways", text)
        svg = lp.styled_svg(lp.load_plan(state.layout.diagram.plan, state.layout.diagram), state.layout, focus)
        self.assertIn(lp.FOCUS_MAGENTA, svg)
        self.assertIn(lp.PATH_GREEN, svg)
        self.assertNotIn("◆", svg)                            # the ID is drawn on the block, not in the label
        rows = gui.loco_rows(state, {}, 2.0)
        self.assertEqual((rows[0].cab, rows[0].speed, rows[0].direction), (6313, "22/126", "FWD"))
        self.assertEqual(rows[0].where, "B1 west curve (assumed)")

    def test_active_locos_are_shown_on_their_block_by_id(self) -> None:
        from services.pi_services import link_monitor_gui as gui
        import xml.etree.ElementTree as ET

        state = demo_state()
        feed(state, 1.0, "<l 6303 0 151 0>")
        state.layout.update("csb1", "rx", "<Q 101>", 1.5)     # west curve occupied
        roster, _ = llo.load_roster()
        marks = gui.loco_marks(state, roster, 2.0, picked=6303)
        self.assertEqual(marks, (lp.LocoMark("6303", "west_curve", "right", "#2F6EBF", True),))
        svg = lp.styled_svg(lp.load_plan(state.layout.diagram.plan, state.layout.diagram), state.layout, None, marks)
        label = next(el for el in ET.fromstring(svg).iter() if el.get("data-loco") == "6303")
        self.assertEqual((label.tag.split("}")[1], label.text, label.get("x")), ("text", "6303", "116"))
        self.assertNotIn("<rect", ET.tostring(label, encoding="unicode"))    # the ID only, no picture
        self.assertEqual(label.get("fill"), lp.FOCUS_MAGENTA)                  # picked

    def test_roster_colour_must_be_hex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "roster.toml"
            path.write_text('[[locos]]\nid = 5\ncolour = "blue"\n')
            self.assertIn("#RRGGBB", llo.load_roster(path)[1])

    def test_unknown_location_says_how_to_fix_it(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        state = demo_state()
        feed(state, 1.0, "<l 6313 0 151 0>")
        focus, text = gui.loco_focus(state, {}, 6313, 2.0)
        self.assertIsNone(focus.block)
        self.assertIn("roster.toml", text)


if __name__ == "__main__":
    unittest.main()
