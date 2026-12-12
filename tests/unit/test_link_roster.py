"""Tests for KITT LINK's roster views: the write-ups (kitt/locos/writeups.toml), the roster table and info
card text (link_roster.py), priority reassignment in admin mode (link_locos.py) with its audit, and that
edited priorities reach the right-of-way planner while a meet already being resolved keeps its decision.
Text and files only: no GTK window, no hardware, no real password, no real data folder."""

import json
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET

from services.pi_services import link_layout as lay
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm
from services.pi_services import link_plan as lp
from services.pi_services import link_roster as lr
from services.pi_services import right_of_way as rw
from services.pi_services import throttle_auth as ta
from services.pi_services import throttle_gui as tg

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
LOCOS = REPO / "kitt" / "locos"
WHO = "Pat Example"


class TempData(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.overrides = self.dir / "roster_overrides.json"
        self.audit = self.dir / "admin_audit.jsonl"
        self.kw = dict(overrides_path=self.overrides, audit_path=self.audit)

    def roster(self):
        roster, problem = llo.load_roster(overrides=self.overrides)
        self.assertEqual(problem, "")
        return roster

    def records(self):
        return [json.loads(line) for line in self.audit.read_text().splitlines()]


class RosterFileTests(TempData):
    def test_exactly_the_four_locos(self) -> None:
        self.assertEqual(sorted(self.roster()), [645, 688, 3176, 6313])

    def test_every_picture_exists_and_parses(self) -> None:
        for entry in self.roster().values():
            self.assertIsNotNone(entry.picture, entry.id)
            root = ET.parse(entry.picture).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
            self.assertEqual(root.get("viewBox"), "0 0 240 64")
        texts = [el.text for el in ET.parse(LOCOS / "sd40-2-emdx-6313.svg").getroot()
                 .iter("{http://www.w3.org/2000/svg}text")]
        self.assertEqual(texts, ["EMDX", "6313"])

    def test_6313_livery_is_marked_as_not_confirmed(self) -> None:
        text = (LOCOS / "roster.toml").read_text()
        self.assertIn("not confirmed", text.lower())
        self.assertIn("NOT CONFIRMED", (LOCOS / "sd40-2-emdx-6313.svg").read_text())


class WriteupTests(TempData):
    def setUp(self) -> None:
        super().setUp()
        self.writeups, problem = lr.load_writeups()
        self.assertEqual(problem, "")

    def test_the_drafts_asked_for_are_there(self) -> None:
        self.assertEqual(set(self.writeups), {"bc-rail", "cefx", "emdx", "milwaukee-road", "sd40-2", "m420w", "m420b",
                                              "canadian-national"})
        for w in self.writeups.values():
            self.assertEqual(w.status, "draft", w.key)            # until the owner has checked them
            self.assertTrue(w.text and w.check, w.key)
            self.assertNotIn("http", w.text)
            lines = lr.writeup_lines(w)
            self.assertIn(("draft", "Draft: for review"), lines)
            self.assertTrue(lines[-1][1].startswith("To check: "))

    def test_every_road_model_and_owner_has_a_writeup(self) -> None:
        roster = self.roster()
        self.assertEqual(lr.missing_writeups(roster, self.writeups), [])
        links = {(e.id, label): [w.key for w in found]
                 for e in roster.values() for label, _value, found in lr.linked_fields(e, self.writeups)}
        self.assertEqual(links[(6313, "Road")], ["emdx"])
        self.assertEqual(links[(6313, "Model")], ["sd40-2"])
        self.assertEqual(links[(6313, "Owner")], ["emdx"])
        self.assertEqual(links[(6313, "Built as")], ["milwaukee-road"])
        self.assertEqual(links[(3176, "Owner")], ["cefx"])
        self.assertEqual(links[(645, "Model")], ["m420w"])
        self.assertEqual(links[(688, "Model")], ["m420b"])
        self.assertEqual(links[(645, "Owner")], ["bc-rail", "canadian-national"])   # "now Canadian National"
        self.assertEqual(links[(3176, "Built as")], [])                               # BN: no write-up yet

    def test_matching_is_whole_words_any_capitals(self) -> None:
        self.assertEqual([w.key for w in lr.writeups_for(self.writeups, "milw 29")], ["milwaukee-road"])
        self.assertEqual(lr.writeups_for(self.writeups, "EMD SD40"), [])      # SD40-2 only
        self.assertEqual(lr.writeups_for(self.writeups, "CNX 5"), [])         # CN as a whole word only

    def test_a_bad_writeups_file_is_a_problem(self) -> None:
        path = self.dir / "writeups.toml"
        cases = {'[[writeups]]\nkey = "a"\nkind = "railway"\nmatches = ["A"]\ntext = "x"\nstatus = "final"\n': "status",
                 '[[writeups]]\nkey = "a"\nkind = "railway"\nmatches = []\ntext = "x"\n': "matches",
                 '[[writeups]]\nkey = "a"\nkind = "railway"\nmatches = ["A"]\ntext = "x"\nsource = "y"\n': "unknown",
                 "[[writeups]\n": "cannot read"}
        for text, word in cases.items():
            path.write_text(text)
            self.assertIn(word, lr.load_writeups(path)[1], text)
        self.assertEqual(lr.load_writeups(self.dir / "none.toml"), ({}, ""))


class CardAndTableTests(TempData):
    def test_card_lines_and_the_source_only_in_admin_mode(self) -> None:
        entry = self.roster()[6313]
        lines = dict(lr.card_lines(6313, entry, "B2 east curve", "22/126 FWD"))
        self.assertEqual(lines["TYPE"], "PRECIOUS CARGO")
        self.assertEqual(lines["Priority"], "2 (1 on a delivery)")
        self.assertEqual((lines["Model"], lines["Road"]), ("EMD SD40-2", "EMDX"))
        self.assertEqual((lines["Where"], lines["Speed"]), ("B2 east curve", "22/126 FWD"))
        self.assertNotIn("Source", lines)
        admin = dict(lr.card_lines(6313, entry, "B2 east curve", "22/126 FWD", admin=True))
        self.assertEqual(admin["Source"], "https://www.rrpicturearchives.net/locomotives/emdx-6313/45012")
        unknown = dict(lr.card_lines(4014, None, "", ""))
        self.assertEqual((unknown["TYPE"], unknown["Where"]), ("NO TYPE", "unknown"))

    def test_table_rows_have_no_history_and_no_source(self) -> None:
        rows = lr.table_rows(self.roster())
        self.assertEqual(len(rows[0]), 6)
        self.assertFalse(any("http" in str(cell) or "Squamish" in str(cell) for row in rows for cell in row))
        self.assertEqual(lr.priority_choices(), [("1", "1 (highest)"), ("2", "2"), ("3", "3 (lowest)")])
        self.assertIn("PRECIOUS CARGO 1 (highest), FREIGHT 2, PASSENGER 3 (lowest)", lr.rule_text(llo.TYPES))


class PriorityReassignmentTests(TempData):
    def test_per_type_priority_with_audit(self) -> None:
        ok, message = llo.set_type_priority("freight", 1, WHO, clock=lambda: 1_800_000_000.0, **self.kw)
        self.assertTrue(ok, message)
        self.assertIn("next right-of-way decision", message)
        roster = self.roster()
        self.assertEqual([llo.priority(roster[i]) for i in (6313, 3176, 645, 688)], [1, 1, 1, 1])
        self.assertEqual(llo.type_priorities(self.overrides), {"beer": 1, "freight": 1, "passenger": 3})
        self.assertIn("type priority changed by Pat Example", llo.priority_source(roster[645]))
        (record,) = self.records()
        self.assertEqual({k: record[k] for k in ("what", "type", "before", "after", "by", "ts")},
                         {"what": "type priority", "type": "freight", "before": 2, "after": 1, "by": WHO,
                          "ts": 1_800_000_000.0})
        self.assertIn("when", record)
        # the same again: nothing changed, nothing logged
        self.assertTrue(llo.set_type_priority("freight", 1, WHO, **self.kw)[0])
        self.assertEqual(len(self.records()), 1)
        # back to the default: the change is removed, and logged
        self.assertTrue(llo.set_type_priority("freight", None, WHO, **self.kw)[0])
        self.assertEqual(json.loads(self.overrides.read_text())["type_priority"], {})
        self.assertEqual(self.records()[-1]["after"], 2)

    def test_per_loco_priority_with_audit(self) -> None:
        ok, message = llo.set_loco_priority(688, 3, WHO, clock=lambda: 1_800_000_100.0, **self.kw)
        self.assertTrue(ok, message)
        roster = self.roster()
        self.assertEqual((llo.priority(roster[688]), roster[688].loco_priority), (3, 3))
        self.assertEqual(llo.priority(roster[645]), 2)                       # the other freight is untouched
        self.assertEqual(llo.priority_source(roster[688]), "its own priority, set by Pat Example")
        record = self.records()[-1]
        self.assertEqual({k: record[k] for k in ("what", "loco", "before", "after", "own_before", "own_after", "by")},
                         {"what": "loco priority", "loco": 688, "before": 2, "after": 3, "own_before": None,
                          "own_after": 3, "by": WHO})
        # its own priority wins over a change to its type
        self.assertTrue(llo.set_type_priority("freight", 1, WHO, **self.kw)[0])
        roster = self.roster()
        self.assertEqual((llo.priority(roster[645]), llo.priority(roster[688])), (1, 3))
        # take it away: it follows its type again
        self.assertTrue(llo.set_loco_priority(688, None, WHO, **self.kw)[0])
        self.assertEqual(llo.priority(self.roster()[688]), 1)
        self.assertEqual((self.records()[-1]["before"], self.records()[-1]["after"]), (3, 1))

    def test_changes_keep_each_other(self) -> None:
        self.assertTrue(llo.set_type(645, "passenger", WHO, **self.kw)[0])
        self.assertTrue(llo.set_loco_priority(688, 1, WHO, **self.kw)[0])
        self.assertTrue(llo.set_type_priority("beer", 2, WHO, **self.kw)[0])
        saved = json.loads(self.overrides.read_text())
        self.assertEqual(saved["types"]["645"]["type"], "passenger")
        self.assertEqual(saved["loco_priority"]["688"]["priority"], 1)
        self.assertEqual(saved["type_priority"]["beer"]["priority"], 2)
        roster = self.roster()
        self.assertEqual({i: llo.priority(roster[i]) for i in roster}, {6313: 2, 3176: 2, 645: 3, 688: 1})
        self.assertTrue(llo.set_type(645, "freight", WHO, **self.kw)[0])     # back to roster.toml's type
        self.assertEqual(json.loads(self.overrides.read_text())["loco_priority"]["688"]["priority"], 1)

    def test_bad_input_is_refused_and_nothing_is_written(self) -> None:
        for call in (lambda: llo.set_type_priority("coal", 1, WHO, **self.kw),
                     lambda: llo.set_type_priority("beer", 4, WHO, **self.kw),
                     lambda: llo.set_type_priority("beer", 0, WHO, **self.kw),
                     lambda: llo.set_type_priority("beer", 2, " ", **self.kw),
                     lambda: llo.set_loco_priority(6303, 1, WHO, **self.kw),
                     lambda: llo.set_loco_priority(688, True, WHO, **self.kw),
                     lambda: llo.set_loco_priority(688, 9, WHO, **self.kw)):
            self.assertFalse(call()[0])
        self.assertFalse(self.overrides.exists())
        self.assertFalse(self.audit.exists())

    def test_undone_when_it_cannot_be_logged(self) -> None:
        self.audit.mkdir()                                           # a folder: appending fails
        ok, message = llo.set_loco_priority(688, 1, WHO, **self.kw)
        self.assertFalse(ok)
        self.assertIn("audit", message)
        self.assertFalse(self.overrides.exists())
        self.assertFalse(llo.set_type_priority("beer", 3, WHO, **self.kw)[0])
        self.assertEqual(llo.priority(self.roster()[6313], on_delivery=True), 1)

    def test_a_damaged_priority_entry_is_a_problem_and_changes_nothing(self) -> None:
        for text in ('{"type_priority": {"beer": {"priority": 7}}}', '{"loco_priority": {"688": 1}}',
                     '{"type_priority": {"coal": {"priority": 1}}}', '{"loco_priority": []}'):
            self.overrides.write_text(text)
            roster, problem = llo.load_roster(overrides=self.overrides)
            self.assertTrue(problem, text)
            self.assertEqual(llo.priority(roster[688]), 2)
            self.assertFalse(llo.set_loco_priority(688, 1, WHO, **self.kw)[0])


class PrioritiesReachRightOfWayTests(TempData):
    """Owner, 2026-12-11: a priority change applies to the NEXT right-of-way decision; a meet already being
    resolved keeps its decision until both trains are clear, and no turnout is re-thrown because of it."""

    T2_SET = {"T1": rw.STRAIGHT, "T2": rw.DIVERGING, "T3": rw.STRAIGHT, "T4": rw.STRAIGHT}
    IR = {t: True for t in ("T1", "T2", "T3", "T4")}

    def trains(self):
        roster = self.roster()
        # 6313 is on a delivery here: PRECIOUS CARGO priority (off a delivery it would rank as freight)
        return [rw.Train(6313, llo.row_priority(roster[6313], on_delivery=True), "west_curve", "A",
                         kind=roster[6313].type),
                rw.Train(688, llo.row_priority(roster[688]), "east_curve", "A", kind=roster[688].type)]

    def test_changing_a_priority_mid_meet_keeps_the_meets_yielder(self) -> None:
        topo = rw.Topology(lay.load_layout(OVAL).signals)
        clear = {b: rw.CLEAR for b in topo.blocks}
        first = rw.plan(topo, self.trains(), clear, self.T2_SET, self.IR)
        self.assertEqual(first.yields_to(688), 6313)                  # freight gives way to PRECIOUS CARGO
        self.assertEqual(first.trains[688].next_block, "north_bypass")
        # mid-meet, an admin makes 688 the highest and PRECIOUS CARGO the lowest
        self.assertTrue(llo.set_loco_priority(688, 1, WHO, **self.kw)[0])
        self.assertTrue(llo.set_type_priority("beer", 3, WHO, **self.kw)[0])
        changed = self.trains()
        self.assertEqual([t.priority for t in changed], [3, 1])       # the edited priorities reach the planner
        fresh = rw.plan(topo, changed, clear, self.T2_SET, self.IR)
        self.assertEqual(fresh.yields_to(6313), 688)                  # a new meet would go the other way
        kept = rw.plan(topo, changed, clear, self.T2_SET, self.IR, meets=first.meets)
        self.assertEqual(kept.yields_to(688), 6313)                   # this meet keeps its decision
        self.assertIsNone(kept.yields_to(6313))
        self.assertEqual(kept.trains[688].next_block, "north_bypass")
        self.assertEqual(kept.throws, ())                             # nothing re-thrown
        self.assertEqual(kept.meets, first.meets)

    def test_the_throttle_takes_priorities_from_the_roster_and_rereads_them(self) -> None:
        roster_path = self.dir / "roster.toml"
        roster_path.write_text((LOCOS / "roster.toml").read_text())
        roster, _ = llo.load_roster(roster_path, self.overrides)
        now = [100.0]
        session = tg.ThrottleSession(6313, lm.MonitorState(), roster, {},
                                     ta.Gate(check=lambda user, pw: False, user="tester"), None, lambda: now[0])
        self.assertEqual((session.priority(6313), session.priority(688)), (2, 2))   # 6313 not on a delivery
        self.assertEqual(session.priority(6313, frozenset({6313})), 1)                # on a delivery
        self.assertFalse(session.reload_roster(roster_path, self.overrides))     # first look: nothing new
        self.assertTrue(llo.set_loco_priority(688, 1, WHO, roster_path=roster_path, **self.kw)[0])
        now[0] += 0.5
        self.assertFalse(session.reload_roster(roster_path, self.overrides))     # looked at most every 2 s
        now[0] += 2.0
        self.assertTrue(session.reload_roster(roster_path, self.overrides))
        self.assertEqual(session.priority(688), 1)
        self.assertIsNone(tg.ThrottleSession(5, lm.MonitorState(), {}, {}, ta.Gate(check=lambda u, p: False),
                                             None).priority(5))


class PlanMarkTests(unittest.TestCase):
    def test_a_click_on_a_trains_id_finds_it(self) -> None:
        diagram = lay.load_layout(OVAL)
        text = lp.load_plan(diagram.plan, diagram)
        marks = (lp.LocoMark("6313", "east_curve"), lp.LocoMark("688", "east_curve"))
        at = lp.mark_positions(text, marks)
        self.assertEqual(at["6313"], (564.0, 252.0))
        self.assertEqual(at["688"], (604.0, 252.0))                   # the second sits beside the first
        self.assertEqual(lp.hit_mark(at, 566, 249), "6313")
        self.assertEqual(lp.hit_mark(at, 600, 255), "688")
        self.assertIsNone(lp.hit_mark(at, 300, 100))
        self.assertEqual(lp.mark_positions("<not svg", marks), {})


if __name__ == "__main__":
    unittest.main()


class BeerPriorityOffAssignmentTests(TempData):
    """Owner, 2026-12-12: "beer trains when not on assignment should revert back to freight level priority"."""

    def test_beer_train_ranks_as_freight_off_a_delivery(self) -> None:
        roster = self.roster()
        self.assertEqual(llo.priority(roster[6313]), llo.priority(roster[645]))     # off a delivery: freight's
        self.assertEqual(llo.priority(roster[6313], on_delivery=True), 1)
        self.assertEqual(llo.priority(roster[645], on_delivery=True), 2)          # freight is never raised
        self.assertEqual(llo.rank_text(roster[6313]), "2 (1 on a delivery)")
        self.assertEqual(llo.rank_text(roster[645]), "2")

    def test_off_a_delivery_follows_an_admins_freight_priority(self) -> None:
        self.assertTrue(llo.set_type_priority("freight", 3, WHO, **self.kw)[0])
        roster = self.roster()
        self.assertEqual((llo.priority(roster[6313]), llo.priority(roster[6313], on_delivery=True)), (3, 1))
        self.assertEqual(llo.rank_text(roster[6313]), "3 (lowest) (1 on a delivery)")

    def test_a_locos_own_priority_still_wins(self) -> None:
        self.assertTrue(llo.set_loco_priority(6313, 3, WHO, **self.kw)[0])
        roster = self.roster()
        self.assertEqual((llo.priority(roster[6313]), llo.priority(roster[6313], on_delivery=True)), (3, 3))
        self.assertEqual(llo.rank_text(roster[6313]), "3 (lowest)")

    def test_the_throttle_reads_the_assigned_trains_once_per_plan(self) -> None:
        roster = self.roster()
        session = tg.ThrottleSession(645, lm.MonitorState(), roster, {},
                                     ta.Gate(check=lambda user, pw: False, user="tester"), None)
        self.assertEqual(session.priority(3176), 2)                       # no beer queue: freight

        class Queue:
            reads = 0

            def assigned_trains(self):
                Queue.reads += 1
                return frozenset({3176})

        session.beer_queue = Queue()
        self.assertEqual((session.priority(3176), session.priority(6313)), (1, 2))

        class Broken:
            def assigned_trains(self):
                raise ValueError("damaged queue file")

        session.beer_queue = Broken()
        self.assertEqual(session.priority(3176), 2)                       # unreadable: freight (it yields)


class BeerDemotedBelowFreightTests(TempData):
    """An admin who demotes the beer type below freight demotes idle beer trains too (the lower of the two)."""

    def test_idle_beer_train_takes_the_lower_of_beer_and_freight(self) -> None:
        self.assertTrue(llo.set_type_priority("beer", 3, WHO, **self.kw)[0])
        roster = self.roster()
        self.assertEqual((llo.priority(roster[6313]), llo.priority(roster[6313], on_delivery=True)), (3, 3))
        self.assertEqual(llo.rank_text(roster[6313]), "3 (lowest)")           # the same on a delivery: shown once
        self.assertEqual(rw.priority_of("beer"), 2)

    def test_side_panel_and_messages_say_which_rank_applies(self) -> None:
        roster = self.roster()
        self.assertTrue(any(line.startswith("Priority: 2 (1 on a delivery)")
                            for line in llo.history_lines(roster[6313])))
        ok, message = llo.set_loco_priority(6313, 3, WHO, **self.kw)
        self.assertTrue(ok)
        self.assertIn("now has priority 3 (lowest), its own priority (was 2 (1 on a delivery))", message)
        record = self.records()[-1]
        self.assertEqual((record["shown_before"], record["shown_after"]), ("2 (1 on a delivery)", "3 (lowest)"))
