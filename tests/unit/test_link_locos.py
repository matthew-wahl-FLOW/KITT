"""Tests for KITT LINK's loco table and path highlight (link_locos.py and the plan focus). Text only,
no GTK window, no hardware."""

import json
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
        feed(state, 2.0, "<l 3176 0 5 0>")            # reverse, step 4
        seen = {s.cab: s for s in state.locos.active(3.0)}
        self.assertEqual(llo.speed_text(seen[6313]), ("22/126", "FWD"))
        self.assertEqual(llo.speed_text(seen[3176]), ("4/126", "REV"))
        self.assertEqual([s.cab for s in state.locos.active(3.0)], [3176, 6313])   # newest first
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
        self.assertEqual(llo.control(seen, 2.0, ["chromium"]), (llo.MANUAL, "manual: another program (chromium)"))
        feed(state, 3.0, "<t 6313 0 1>", "tx", "supervised_lap")
        self.assertEqual(llo.control(seen, 4.0), (llo.MANUAL, "manual: supervised_lap"))
        self.assertEqual(llo.control(llo.LocoSeen(1), 4.0)[0], llo.UNKNOWN_CONTROL)


class RosterTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.overrides = self.dir / "roster_overrides.json"
        self.audit = self.dir / "admin_audit.jsonl"

    def roster(self):
        roster, problem = llo.load_roster(overrides=self.overrides)
        self.assertEqual(problem, "")
        return roster

    def test_the_roster_has_exactly_the_four_locos(self) -> None:
        roster = self.roster()
        self.assertEqual(sorted(roster), [645, 688, 3176, 6313])
        self.assertEqual(roster[3176].model, "EMD SD40-2")
        self.assertEqual(roster[645].model, "MLW M420W")
        self.assertEqual(roster[688].model, "MLW M420B")
        self.assertEqual(roster[6313].model, "EMD SD40-2")
        self.assertEqual(roster[6313].mute, 8)
        self.assertFalse((REPO / "kitt" / "locos" / "sd40-2.svg").exists())   # 6303 is dropped

    def test_6313_facts(self) -> None:
        """From https://www.rrpicturearchives.net/locomotives/emdx-6313/45012 (cited as its source)."""
        entry = self.roster()[6313]
        h = entry.history
        self.assertEqual((entry.model, entry.road, entry.type), ("EMD SD40-2", "EMDX", "beer"))
        self.assertEqual(h.marks, "EMDX 6313")
        self.assertEqual(h.owner, "EMDX (EMD leasing fleet)")
        self.assertEqual(h.serial, "72643-4 (order 72643)")
        self.assertEqual(h.built, "7/1973")
        self.assertEqual(h.built_as, "MILW 29 (Milwaukee Road)")
        self.assertEqual(h.other_numbers, ("SOO 6313", "GSWR 6313", "GSWR 4000", "BAYL 4000", "GSWR 3309",
                                           "GSCX 3309", "AGR 3309"))
        self.assertIn("Georgia Southwestern at Smithville, GA", h.notes)
        self.assertIn("2002-2006", h.notes)
        self.assertEqual(h.source, "https://www.rrpicturearchives.net/locomotives/emdx-6313/45012")
        for word in ("Tsunami2", "F0 lights", "F1 bell", "F2 horn", "F8 mute"):
            self.assertIn(word, h.decoder)
        self.assertEqual(entry.mute, 8)
        self.assertEqual(entry.picture.name, "sd40-2-emdx-6313.svg")
        self.assertIn("not confirmed", entry.picture_note.lower())   # the model's livery is not confirmed

    def test_every_picture_exists_and_is_an_svg(self) -> None:
        import xml.etree.ElementTree as ET

        roster = self.roster()
        for ident in (6313, 3176, 645, 688):
            picture = roster[ident].picture
            self.assertTrue(picture.exists(), picture)
            root = ET.parse(picture).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
            self.assertEqual(root.get("viewBox"), "0 0 240 64")
            texts = [el.text for el in root.iter("{http://www.w3.org/2000/svg}text")]
            self.assertIn(str(ident), texts)

    def test_types_and_priorities(self) -> None:
        roster = self.roster()
        self.assertEqual({i: e.type for i, e in roster.items()},
                         {6313: "beer", 3176: "beer", 645: "freight", 688: "freight"})
        # Owner, 2026-12-12: a beer train ranks as beer only on a delivery, otherwise as freight.
        self.assertEqual([llo.priority(roster[i]) for i in (6313, 3176, 645, 688)], [2, 2, 2, 2])
        self.assertEqual([llo.priority(roster[i], on_delivery=True) for i in (6313, 3176, 645, 688)], [1, 1, 2, 2])
        self.assertEqual(llo.priority(llo.RosterLoco(5, type="passenger")), 3)
        self.assertEqual(llo.priority(llo.RosterLoco(5)), llo.NO_TYPE_PRIORITY)
        self.assertEqual(llo.priority(None), llo.NO_TYPE_PRIORITY)
        self.assertGreater(llo.NO_TYPE_PRIORITY, max(llo.TYPES.values()))
        self.assertEqual(llo.type_text(llo.RosterLoco(5)), "NO TYPE · priority none (last)")
        self.assertEqual(llo.row_priority(roster[645]), 2)
        self.assertIsNone(llo.row_priority(llo.RosterLoco(5)))

    def test_type_display_names_in_capitals(self) -> None:
        self.assertEqual(llo.TYPE_NAMES, {"beer": "PRECIOUS CARGO", "freight": "FREIGHT", "passenger": "PASSENGER",
                                          "": "NO TYPE"})
        self.assertEqual(set(llo.TYPES), {"beer", "freight", "passenger"})        # the key stays "beer"
        self.assertEqual(llo.type_name("beer"), "PRECIOUS CARGO")
        self.assertEqual(llo.type_name(None), "NO TYPE")
        for name in llo.TYPE_NAMES.values():
            self.assertEqual(name, name.upper())
        self.assertEqual(llo.type_text(self.roster()[3176]), "PRECIOUS CARGO · priority 2 (1 on a delivery)")

    def test_priority_text_and_key(self) -> None:
        self.assertEqual([llo.priority_text(p) for p in llo.PRIORITIES], ["1 (highest)", "2", "3 (lowest)"])
        self.assertEqual(llo.priority_text(None), "none (last)")
        self.assertEqual(llo.priority_text(llo.NO_TYPE_PRIORITY), "none (last)")
        self.assertEqual(llo.PRIORITY_KEY, "Priority: 1 is highest")

    def test_a_bad_type_is_a_problem(self) -> None:
        path = self.dir / "roster.toml"
        path.write_text('[[locos]]\nid = 5\ntype = "coal"\n')
        self.assertIn("type must be one of", llo.load_roster(path, None)[1])

    def test_history_lines(self) -> None:
        roster = self.roster()
        lines = llo.history_lines(roster[688])
        self.assertIn("Model: MLW M420B", lines)
        self.assertIn("Serial number: 6088-08", lines)
        self.assertIn("Built: 7/1975", lines)
        self.assertIn("Built as: BCOL 688", lines)
        self.assertIn("Later numbers: DLMX 1", lines)
        self.assertIn("Notes: Wrecked at Squamish, BC, 1/30/94, to DLMX.", lines)
        self.assertIn("Marks: BCOL 688", lines)
        self.assertIn("Train type: FREIGHT", lines)
        self.assertIn("Priority: 2, from its type FREIGHT", lines)
        # The source (a web address) only in admin mode, everywhere.
        self.assertFalse(any(line.startswith("Source: ") or "http" in line for line in lines))
        admin = llo.history_lines(roster[688], admin=True)
        self.assertTrue(any(line.startswith("Source: ") and "rrpicturearchives.net" in line for line in admin))
        self.assertIn("Later numbers: CEFX 7124, CITX 3176", llo.history_lines(roster[3176]))
        self.assertIn("Owner: BCOL (now Canadian National)", llo.history_lines(roster[645]))
        text = "\n".join(llo.history_lines(roster[6313]))
        self.assertIn("Model: EMD SD40-2", text)
        self.assertIn("Built as: MILW 29 (Milwaukee Road)", text)
        self.assertIn("Tsunami2", text)
        self.assertIn("Picture: ", text)
        self.assertNotIn("emdx-6313/45012", text)
        self.assertIn("emdx-6313/45012", "\n".join(llo.history_lines(roster[6313], admin=True)))
        self.assertIn("History: not known yet.", llo.history_lines(llo.RosterLoco(5)))
        self.assertIn("not known", llo.history_lines(None)[0])

    def test_history_rejects_unknown_keys(self) -> None:
        path = self.dir / "roster.toml"
        path.write_text('[[locos]]\nid = 5\n[locos.history]\nowner = "x"\nbilt = "1975"\n')
        self.assertIn("bilt", llo.load_roster(path, None)[1])

    def test_set_type_overrides_and_logs_who_when_before_after(self) -> None:
        clock = lambda: 1_800_000_000.0
        ok, message = llo.set_type(645, "passenger", "admin-a", overrides_path=self.overrides,
                                   audit_path=self.audit, clock=clock)
        self.assertTrue(ok, message)
        roster = self.roster()
        self.assertEqual((roster[645].type, roster[645].roster_type), ("passenger", "freight"))
        self.assertEqual(roster[645].type_changed_by, "admin-a")
        self.assertEqual(llo.priority(roster[645]), 3)
        self.assertEqual(roster[688].type, "freight")                  # the others are untouched
        records = [json.loads(line) for line in self.audit.read_text().splitlines()]
        self.assertEqual(len(records), 1)
        self.assertEqual({k: records[0][k] for k in ("by", "loco", "before", "after", "ts")},
                         {"by": "admin-a", "loco": 645, "before": "freight", "after": "passenger",
                          "ts": 1_800_000_000.0})
        self.assertIn("when", records[0])
        # no change: nothing logged
        self.assertTrue(llo.set_type(645, "passenger", "admin-a", overrides_path=self.overrides,
                                     audit_path=self.audit)[0])
        self.assertEqual(len(self.audit.read_text().splitlines()), 1)
        # back to roster.toml's type: the override goes, the change is logged
        self.assertTrue(llo.set_type(645, "freight", "admin-b", overrides_path=self.overrides,
                                     audit_path=self.audit)[0])
        self.assertEqual(json.loads(self.overrides.read_text()), {"types": {}})
        self.assertEqual(self.roster()[645].type_changed_by, "")
        last = json.loads(self.audit.read_text().splitlines()[-1])
        self.assertEqual((last["by"], last["before"], last["after"]), ("admin-b", "passenger", "freight"))
        # no type at all is allowed (lowest priority)
        self.assertTrue(llo.set_type(688, "", "admin-a", overrides_path=self.overrides, audit_path=self.audit)[0])
        self.assertEqual(llo.priority(self.roster()[688]), llo.NO_TYPE_PRIORITY)

    def test_set_type_keeps_the_other_locos_saved_entries(self) -> None:
        kw = dict(overrides_path=self.overrides, audit_path=self.audit)
        self.assertTrue(llo.set_type(645, "beer", "admin-a", clock=lambda: 1_800_000_000.0, **kw)[0])
        first = json.loads(self.overrides.read_text())["types"]["645"]
        self.assertIn("when", first)
        self.assertTrue(llo.set_type(688, "beer", "admin-b", clock=lambda: 1_800_000_600.0, **kw)[0])
        saved = json.loads(self.overrides.read_text())["types"]
        self.assertEqual(saved["645"], first)                          # its "when" is still there
        self.assertEqual(saved["688"]["by"], "admin-b")

    def test_set_type_refuses_bad_input(self) -> None:
        kw = dict(overrides_path=self.overrides, audit_path=self.audit)
        self.assertFalse(llo.set_type(645, "coal", "admin-a", **kw)[0])
        self.assertFalse(llo.set_type(6303, "beer", "admin-a", **kw)[0])      # not in the roster
        self.assertFalse(llo.set_type(645, "beer", "  ", **kw)[0])            # who is required
        self.assertFalse(self.overrides.exists())
        self.assertFalse(self.audit.exists())

    def test_set_type_is_undone_when_it_cannot_be_logged(self) -> None:
        self.audit.mkdir()                                              # a folder: appending fails
        ok, message = llo.set_type(645, "beer", "admin-a", overrides_path=self.overrides, audit_path=self.audit)
        self.assertFalse(ok)
        self.assertIn("audit", message)
        self.assertFalse(self.overrides.exists())
        self.assertEqual(self.roster()[645].type, "freight")

    def test_a_damaged_overrides_file_keeps_the_roster_types(self) -> None:
        for text in ("{", '{"types": []}', '{"types": {"645": "coal"}}'):
            self.overrides.write_text(text)
            roster, problem = llo.load_roster(overrides=self.overrides)
            self.assertTrue(problem, text)
            self.assertEqual(roster[645].type, "freight")
            self.assertFalse(llo.set_type(645, "beer", "admin-a", overrides_path=self.overrides,
                                          audit_path=self.audit)[0])

    def test_a_bad_address_is_a_problem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "roster.toml"
            path.write_text("[[locos]]\nid = 99999\n")
            self.assertIn("out of range", llo.load_roster(path)[1])
            self.assertEqual(llo.load_roster(pathlib.Path(tmp) / "none.toml", None), ({}, ""))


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

    def test_next_block_only_when_nothing_is_guessed(self) -> None:
        """The plan's "next block ahead" (owner, 2026-12-11; never guess where trains are)."""
        going = llo.Location("west_curve", "RFID tag", heading_from="south_main")
        self.assertEqual(llo.next_block(self.layout, going), "north_main")       # T1 reported closed
        self.assertIsNone(llo.next_block(self.layout, llo.Location("west_curve", "RFID tag")))   # direction?
        assumed = llo.Location("west_curve", "assumed: the only active loco", heading_from="south_main")
        self.assertIsNone(llo.next_block(self.layout, assumed))                  # place not known for sure
        self.layout.update("csb1", "rx", "<Q 103>", 2.0)                          # north main occupied
        self.assertIsNone(llo.next_block(self.layout, going))                     # drawn as occupied instead
        self.layout.update("csb1", "rx", "<q 103>", 3.0)
        self.layout.turnouts["T1"] = None                                         # unknown points
        self.assertIsNone(llo.next_block(self.layout, going))
        self.layout.turnouts["T1"] = lay.ASSUMED_CLOSED                           # assumed, not reported
        self.assertIsNone(llo.next_block(self.layout, going))


class LocateAndFocusTests(unittest.TestCase):
    def test_single_loco_and_single_occupied_block_is_assumed(self) -> None:
        state = demo_state()
        feed(state, 1.0, "<l 6313 0 151 0>")
        state.layout.update("csb1", "rx", "<Q 102>", 1.5)
        seen = state.locos.locos[6313]
        where = llo.locate(seen, {}, state.layout, state.locos.active(2.0))
        self.assertEqual(where.block, "east_curve")
        self.assertTrue(where.how.startswith("assumed"))
        feed(state, 2.0, "<l 3176 0 151 0>")                 # a second loco: no longer assumed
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
        feed(state, 1.0, "<l 3176 0 151 0>")
        state.layout.update("csb1", "rx", "<Q 101>", 1.5)     # west curve occupied
        roster, _ = llo.load_roster()
        marks = gui.loco_marks(state, roster, 2.0, picked=3176)
        self.assertEqual(marks, (lp.LocoMark("3176", "west_curve", "right", "#2456B8", True),))
        svg = lp.styled_svg(lp.load_plan(state.layout.diagram.plan, state.layout.diagram), state.layout, None, marks)
        label = next(el for el in ET.fromstring(svg).iter() if el.get("data-loco") == "3176")
        self.assertEqual((label.tag.split("}")[1], label.text, label.get("x")), ("text", "3176", "116"))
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
