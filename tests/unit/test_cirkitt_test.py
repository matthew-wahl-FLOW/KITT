"""Tests for passive commissioning (cirkitt_test.py): steps, what KITT watches for, readings, and
stage changes recorded only in a test draft with an audit line and a patch. Every test works on
copies of inventory.toml and occupancy.toml in a temporary folder. No GTK, no hardware."""

import json
import pathlib
import shutil
import tempfile
import tomllib
import unittest

from services.pi_services import cirkitt_edit as ed
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_test as ct
from services.pi_services import kitt_inventory as ki
from services.pi_services import link_layout as lay
from services.pi_services import link_monitor as lm
from services.pi_services import occupancy as occ


def fixture_inventory_text() -> str:
    """The repository's inventory with B1's detector at "tested", the stage these tests start from,
    whatever its real stage is today (it changes as the owner wires and unwires it)."""
    return ct.set_stage(ki.DEFAULT_INVENTORY.read_text(), "bd20_b1", "tested", "2026-12-10", "test fixture")


def state_with(*lines):
    state = lm.MonitorState()
    state.layout = lay.LayoutState(lay.load_layout(lay.DEFAULT_LAYOUT))
    for ts, link, line in lines:
        state.ingest(lm.Event(ts=ts, link=link, dir="rx", line=line))
    return state


class StepTests(unittest.TestCase):
    def setUp(self) -> None:
        self.inv = ki.parse(tomllib.loads(fixture_inventory_text()))
        self.steps = ct.steps_for(self.inv, cm.load_wiring(), {"B1": "west_curve", "B2": "east_curve"})

    def test_detector_steps(self) -> None:
        mine = [s for s in self.steps if s.item == "bd20_b1"]
        self.assertEqual([s.id for s in mine], ["bd20_b1:clear", "bd20_b1:occupied", "bd20_b1:clear-again"])
        self.assertTrue(all(s.kind == "watch" and s.channel == "occ:B1" for s in mine))
        self.assertIn("west_curve", mine[1].do)

    def test_only_installed_or_tested_items(self) -> None:
        stages = {i.id: i.stage for i in self.inv.items}
        self.assertTrue(all(stages[s.item] in ct.TESTABLE for s in self.steps))
        self.assertTrue(any(s.kind == "manual" for s in self.steps))       # an item with nothing to watch

    def test_wire_continuity_steps(self) -> None:
        from services.pi_services import cirkitt_edit as cedit
        draft = cedit.start()
        draft.update_wire("W003", awg=22, length_m=0.5)                    # bd20's feeder
        steps = ct.steps_for(self.inv, draft.wiring(), {"B1": "west_curve"})
        wire = next(s for s in steps if s.id == "bd20_b1:wire:W003")
        self.assertEqual(wire.kind, "typed")
        self.assertAlmostEqual(wire.expected_ohm, 0.5 * 0.05296, places=4)

    def test_readings(self) -> None:
        step = ct.Step("x:wire:W1", "x", "typed", "w", "", "", expected_ohm=0.1)
        self.assertEqual(ct.check_reading(step, 0.12)[0], ct.PASS)
        self.assertEqual(ct.check_reading(step, 5.0)[0], ct.FAIL)
        self.assertEqual(ct.check_reading(step, None), (ct.FAIL, "open circuit"))


class WatchTests(unittest.TestCase):
    clear = ct.Step("d:clear", "d", "watch", "", "", "", "occ:B1", "CLEAR")
    occupied = ct.Step("d:occupied", "d", "watch", "", "", "", "occ:B1", "OCCUPIED", ("occ:B2",))
    tag = ct.Step("r:tag", "r", "watch", "", "", "", "tag", "TAG")

    def test_clear_needs_a_fresh_report(self) -> None:
        state = state_with((1.0, "rfid", "OCC B1 CLEAR"))
        self.assertEqual(ct.watch(self.clear, state, 5.0, 6.0)[0], ct.WAITING)    # only an old report
        state.ingest(lm.Event(ts=6.0, link="rfid", dir="rx", line="OCC B1 CLEAR"))
        self.assertEqual(ct.watch(self.clear, state, 5.0, 6.5)[0], ct.PASS)

    def test_occupied_must_change_after_start(self) -> None:
        state = state_with((1.0, "rfid", "OCC B1 OCCUPIED"))
        self.assertEqual(ct.watch(self.occupied, state, 5.0, 6.0)[0], ct.WAITING)   # was already OCCUPIED
        state = state_with((1.0, "rfid", "OCC B1 CLEAR"), (7.0, "rfid", "OCC B1 OCCUPIED"))
        result, evidence = ct.watch(self.occupied, state, 5.0, 7.5)
        self.assertEqual(result, ct.PASS)
        self.assertIn("2.0 s after Start", evidence)

    def test_another_detector_changing_fails(self) -> None:
        state = state_with((6.0, "rfid", "OCC B2 OCCUPIED"))
        self.assertEqual(ct.watch(self.occupied, state, 5.0, 6.5)[0], ct.FAIL)

    def test_timeout(self) -> None:
        result, evidence = ct.watch(self.occupied, state_with(), 0.0, ct.WATCH_TIMEOUT_S + 1)
        self.assertEqual(result, ct.FAIL)
        self.assertIn("nothing reported", evidence)

    def test_tag(self) -> None:
        state = state_with((6.0, "rfid", "TAG 0A1B2C3D4E"))
        self.assertEqual(ct.watch(self.tag, state, 5.0, 6.5)[0], ct.PASS)
        self.assertEqual(ct.watch(self.tag, state, 7.0, 7.5)[0], ct.WAITING)


class StageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.inventory = root / "inventory.toml"
        self.inventory.write_text(fixture_inventory_text())
        self.layout = root / "layout"
        self.layout.mkdir()
        shutil.copy(lay.DEFAULT_LAYOUT / occ.CONFIG_FILE, self.layout / occ.CONFIG_FILE)
        self.audit = root / "data" / "audit.jsonl"
        self.root = root
        self.repo_inventory = ki.DEFAULT_INVENTORY.read_text()
        self.fixture = self.inventory.read_text()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def draft(self):
        return ct.start_draft(self.inventory, self.layout)

    def test_confirm_needs_the_owner(self) -> None:
        d = self.draft()
        for owner, evidence in (("", "loco on and off"), ("Owner", ""), (" ", " ")):
            with self.assertRaises(ct.TestError):
                d.change_stage("bd20_b1", "confirmed", evidence, "me", self.audit, owner=owner)
        self.assertFalse(self.audit.exists())                               # nothing recorded
        self.assertEqual(d.diff(), "")

    def test_confirm_records_audit_patch_and_commissioning(self) -> None:
        d = self.draft()
        line = d.change_stage("bd20_b1", "confirmed", "loco on and off at the track", "me", self.audit,
                              owner="Owner", sensor="mega:B1")
        self.assertEqual((line["from"], line["to"], line["owner"]), ("tested", "confirmed", "Owner"))
        audit = [json.loads(l) for l in self.audit.read_text().splitlines()]
        self.assertEqual(audit[0]["item"], "bd20_b1")
        self.assertIn("confirmed by Owner", audit[0]["evidence"])
        self.assertEqual(d.inventory().item("bd20_b1").stage, "confirmed")
        self.assertIn('commissioned = true', d.occupancy_text)             # the draft is commissioned ...
        self.assertIsNotNone(occ.load_config(self.layout / occ.CONFIG_FILE))   # ... the file still reads
        self.assertEqual(self.inventory.read_text(), self.fixture)         # the copy on disk is untouched too
        self.assertEqual(ki.DEFAULT_INVENTORY.read_text(), self.repo_inventory)
        patch = d.diff()
        removed = [l for l in patch.splitlines() if l.startswith("-") and not l.startswith("---")]
        self.assertIn('-stage = "tested"', removed)
        self.assertIn("+commissioned = true", patch.splitlines())
        allowed = ("-stage =", "-stage_date =", "-evidence =", "-commissioned =", "-date =")
        self.assertTrue(all(l.startswith(allowed) for l in removed), removed)   # nothing else is touched

    def test_tested_needs_every_step_passed(self) -> None:
        self.inventory.write_text(ct.set_stage(self.inventory.read_text(), "bd20_b1", "installed", "2026-12-12",
                                               "rewired"))
        d = self.draft()
        steps = ct.steps_for(d.inventory(), None, {"B1": "west_curve"})
        results = {s.id: ct.Outcome(ct.PASS, "now", "seen") for s in steps if s.item == "bd20_b1"}
        results["bd20_b1:occupied"] = ct.Outcome(ct.FAIL, "now", "not seen")
        with self.assertRaises(ct.TestError):
            d.change_stage("bd20_b1", "tested", "", "me", self.audit, step_results=results, steps=steps)
        results["bd20_b1:occupied"] = ct.Outcome(ct.PASS, "now", "OCCUPIED 0.8 s after Start")
        d.change_stage("bd20_b1", "tested", "", "me", self.audit, step_results=results, steps=steps)
        self.assertEqual(d.inventory().item("bd20_b1").stage, "tested")
        self.assertIn("OCCUPIED 0.8 s after Start", d.inventory().item("bd20_b1").evidence)

    def test_refused_moves(self) -> None:
        d = self.draft()
        for item, to in (("bd20_b1", "tested"), ("bd20_b1", "planned"), ("no_such_item", "confirmed")):
            with self.assertRaises(ct.TestError, msg=(item, to)):
                d.change_stage(item, to, "x", "me", self.audit, owner="Owner")

    def test_no_audit_no_change(self) -> None:
        d = self.draft()
        blocked = self.root / "blocked"
        blocked.mkdir()
        with self.assertRaises(ct.TestError):                               # the audit path is a folder
            d.change_stage("bd20_b1", "confirmed", "seen", "me", blocked, owner="Owner")
        self.assertEqual(d.diff(), "")
        self.assertEqual(d.changes, [])

    def test_patch_goes_outside_any_checkout(self) -> None:
        d = self.draft()
        d.change_stage("bd20_b1", "confirmed", "seen", "me", self.audit, owner="Owner")
        with self.assertRaises(ed.EditError):
            d.export_patch(ki.DEFAULT_INVENTORY.parent / "test.patch")
        (self.root / "out").mkdir()
        out = d.export_patch(self.root / "out" / "test.patch")
        self.assertIn('+stage = "confirmed"', out.read_text())

    def test_set_stage_keeps_everything_else(self) -> None:
        text = self.inventory.read_text()
        new = ct.set_stage(text, "bd20_b1", "confirmed", "2026-12-13", 'quote " and backslash \\ kept')
        self.assertEqual(len(new.splitlines()), len(text.splitlines()))
        self.assertEqual(ki.parse(__import__("tomllib").loads(new)).item("bd20_b1").evidence,
                         'quote " and backslash \\ kept')
        with self.assertRaises(ct.TestError):
            ct.set_stage(text, "nope", "confirmed", "2026-12-13", "x")


if __name__ == "__main__":
    unittest.main()
