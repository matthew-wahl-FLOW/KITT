"""Tests for services/pi_services/link_xref.py (where each sensor is used) and the pure helpers of the
Monitor, Sensors and Schedule tabs that use it. No GTK, no device, nothing written outside a temp folder."""

from __future__ import annotations

import datetime as dt
import pathlib
import shutil
import tempfile
import unittest

from services.pi_services import link_layout as lay
from services.pi_services import link_monitor as lm
from services.pi_services import link_schedule as lsc
from services.pi_services import link_sensors as lsn
from services.pi_services import link_system as ls
from services.pi_services import link_xref as lx

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"


def monitor(diagram=None) -> lm.MonitorState:
    state = lm.MonitorState()
    state.layout = lay.LayoutState(diagram or lay.load_layout(OVAL))
    return state


def feed(state: lm.MonitorState, ts: float, link: str, line: str) -> None:
    state.ingest(lm.Event(ts=ts, link=link, dir="rx", line=line))


class IndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.system = ls.load_system()
        cls.index = lx.build(system=cls.system)

    def test_builds_without_problems(self) -> None:
        self.assertEqual(self.index.problems, [])

    def test_every_sensor_row_has_a_spec_and_a_group(self) -> None:
        vpins = [(int(k[5:]), s.name, s.serves) for k, s in self.index.specs.items() if k.startswith("vpin:")]
        for diagram in (lay.load_layout(OVAL), lay.load_layout(OVAL).with_demo_wiring()):
            index = lx.build(diagram=diagram, system=self.system)
            rows = lsn.sensor_rows(monitor(diagram), 1.0, lm.fmt_age, self.system, vpins)
            for row in rows:
                self.assertIn(row.key, index.specs, row.key)
                self.assertNotEqual(lx.group_for(row.key), "other", row.key)

    def test_the_oval_sensors(self) -> None:
        specs = self.index.specs
        b1 = specs["occ:B1"]
        self.assertEqual((b1.board, b1.group, b1.placeholder), ("Arduino Mega 2560", "detector", False))
        self.assertIn("pin 24", b1.pin)
        self.assertIn("west curve", b1.serves)
        self.assertTrue(specs["block:north_main"].placeholder)
        self.assertEqual(specs["block:north_main"].board, lx.NOT_FITTED)
        for name in ("T1", "T2", "T3", "T4"):
            self.assertTrue(specs[f"turnout:{name}"].placeholder)     # turnouts_reported = false on the oval
        self.assertTrue(specs["device:ir"].placeholder)
        self.assertEqual(specs["device:ir"].group, "ir")
        self.assertEqual(specs["rfid"].board, "Arduino Mega 2560")
        # The flashed sketch's SENSOR_ aliases are sensors of their own, marked as another track plan's.
        self.assertIn("vpin:40", specs)
        self.assertIn("not the oval", specs["vpin:40"].serves)

    def test_where_used_has_each_kind_of_reference(self) -> None:
        refs = self.index.where_used("occ:B1")
        categories = {r.category for r in refs}
        self.assertTrue({lx.WIRING, lx.LOGIC, lx.ROUTES_GROUP} <= categories, categories)
        wiring = [r for r in refs if r.category == lx.WIRING]
        self.assertTrue(all(r.tab == "wiring" and r.target in self.system.devices for r in wiring))
        self.assertIn("bd20", {r.target for r in wiring})
        sources = {r.source for r in refs}
        for name in ("block_signals.toml", "map.toml", "automation.toml"):
            self.assertIn(f"kitt/layouts/oval-4x8/{name}", sources)
        self.assertIn("kitt/layouts/oval-4x8/myAutomation.ino", sources)    # ALIAS(BLOCK_WEST_CURVE, 1)
        # Sorted by category, then file and line; no line listed twice.
        order = [(lx.CATEGORIES.index(r.category), r.source, r.line) for r in refs]
        self.assertEqual(order, sorted(order))
        self.assertEqual(len({(r.source, r.line) for r in refs}), len(refs))

    def test_every_reference_points_at_its_own_line(self) -> None:
        for key in self.index.specs:
            for ref in self.index.where_used(key):
                line = self.index.line_text(ref.source, ref.line).strip()
                if ref.category == lx.WIRING:      # described in words; the line is the device id or the wire label
                    self.assertTrue(line.startswith(("id = ", "label = ")), (key, ref, line))
                    if ref.text.startswith("device:"):
                        self.assertEqual(line, f'id = "{ref.target}"')
                else:
                    self.assertEqual(line, ref.text, (key, ref))

    def test_comments_are_not_references(self) -> None:
        for ref in self.index.where_used("turnout:T1"):
            if ref.source.endswith(".toml") and ref.category == lx.LOGIC:
                self.assertFalse(ref.text.startswith("#"), ref)

    def test_turnouts_reach_the_ir_foul_rule_and_the_sketches(self) -> None:
        refs = self.index.where_used("turnout:T1")
        self.assertTrue(any("throttle_modes.py" in r.source and "IR foul" in r.text for r in refs))
        candidate = [r for r in refs if r.source.endswith("oval-4x8/myAutomation.ino")]
        self.assertTrue(any("T_NORTH_WEST" in r.text for r in candidate))
        self.assertTrue(all(r.tab is None for r in candidate))           # not flashed: no Schedule job
        flashed = [r for r in refs if r.source == self.index.flashed and r.tab == "schedule"]
        self.assertTrue(flashed)
        self.assertTrue(all("flashed sketch" in r.note for r in flashed))
        self.assertTrue(any("IR foul" in r.text for r in self.index.where_used("device:ir")))

    def test_schedule_targets_are_jobs_on_the_schedule_tab(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            keys = {j.key for j in lsc.jobs(dt.datetime(2026, 12, 11, 9, 0), pathlib.Path(tmp), proc_root=tmp)}
        for key in self.index.specs:
            for ref in self.index.where_used(key):
                if ref.tab == "schedule":
                    self.assertIn(ref.target, keys, ref)

    def test_sensor_used_by_an_automation_reaches_its_name(self) -> None:
        refs = self.index.where_used("vpin:40")
        targets = {(r.source, r.target) for r in refs if r.tab == "schedule"}
        self.assertIn((self.index.flashed, "exrail:AUTOMATION:10"), targets)
        self.assertIn((self.index.routes, "exrail:AUTOMATION:10"), targets)

    def test_firmware_pins(self) -> None:
        refs = self.index.where_used("device:fridge")
        self.assertTrue(any(r.category == lx.FIRMWARE_GROUP and "kDoorSensorPin" in r.text for r in refs))

    def test_line_links(self) -> None:
        flashed = self.index.flashed
        line = "  AFTER(SENSOR_LOOP_EXIT)   // then CLOSE(1)"
        links = self.index.line_links(flashed, line)
        self.assertEqual([(line[a:b], k) for a, b, k in links], [("SENSOR_LOOP_EXIT", "vpin:40")])  # not the comment
        links = self.index.line_links(flashed, "CLOSE(1) THROW(2) AT(41)")
        self.assertEqual([k for _, _, k in links], ["turnout:T1", "turnout:T2", "vpin:41"])
        oval = "kitt/layouts/oval-4x8/myAutomation.ino"
        links = self.index.line_links(oval, "  CLOSE(T_SOUTH_WEST)")
        self.assertEqual([k for _, _, k in links], ["turnout:T4"])
        self.assertEqual(self.index.line_links("kitt/routes/routes.toml", "id = 1  CLOSE(1)"), [])

    def test_occupancy_file_is_read_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp) / "oval"
            shutil.copytree(OVAL, folder)
            (folder / "occupancy.toml").unlink()
            index = lx.build(system=self.system, layout_dir=folder)
            self.assertFalse(any(r.source.endswith("occupancy.toml") for r in index.refs))
            (folder / "occupancy.toml").write_text(
                '# occupancy logic (test)\n[[detectors]]\nsensor = "occ:B1"\nblock = "west_curve"\n'
                '# north_main has no detector\n[[detectors]]\nsensor = "block:north_main"\n', encoding="utf-8")
            index = lx.build(system=self.system, layout_dir=folder)
            b1 = [r.line for r in index.where_used("occ:B1") if r.source.endswith("occupancy.toml")]
            north = [r.line for r in index.where_used("block:north_main") if r.source.endswith("occupancy.toml")]
            self.assertEqual((b1, north), ([3, 4], [7]))

    def test_the_ovals_occupancy_sensors_are_indexed(self) -> None:
        index = lx.build(system=self.system)
        self.assertEqual(index.problems, [])
        source = "kitt/layouts/oval-4x8/occupancy.toml"
        lines = index.texts[source]

        def used(key: str) -> List[str]:
            return [lines[r.line - 1].strip() for r in index.where_used(key) if r.source == source]

        self.assertIn('sensor = "mega:B1"', used("occ:B1"))          # the west curve detector (uncommissioned 2026-12-12)
        for key, group in (("rfid:RFID-A", "rfid"), ("rfid:RFID-B", "rfid"), ("ir:IR-T1", "ir"),
                           ("ir:IR-SB-E", "ir")):
            spec = index.specs[key]
            self.assertEqual((spec.group, lx.group_for(key), spec.placeholder), (group, group, True))
            self.assertTrue(used(key), key)
        self.assertIn('first = "RFID-A"', used("rfid:RFID-A"))       # the direction pair names it
        self.assertTrue(any(r.category == lx.LOGIC and r.source.endswith("throttle_modes.py")
                            for r in index.where_used("ir:IR-T1")))   # the IR foul check rule
        self.assertTrue(any(r.tab == "wiring" and r.target == "ir" for r in index.where_used("ir:IR-T1")))
        rows = lx.occupancy_rows(index)
        self.assertEqual({k for k, *_ in rows}, {"rfid:RFID-A", "rfid:RFID-B", "ir:IR-T1", "ir:IR-T2", "ir:IR-T3",
                                                 "ir:IR-T4", "ir:IR-NB-W", "ir:IR-NB-E", "ir:IR-SB-W", "ir:IR-SB-E"})

    def test_a_damaged_occupancy_file_is_a_problem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp) / "oval"
            shutil.copytree(OVAL, folder)
            (folder / "occupancy.toml").write_text("[[foul_ir]\nid = \n", encoding="utf-8")
            index = lx.build(system=self.system, layout_dir=folder)
        self.assertTrue(any("occupancy.toml not read for sensors" in p for p in index.problems))
        self.assertFalse(any(k.startswith("ir:IR-") for k in index.specs))

    def test_missing_files_are_problems_not_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = lx.build(system=self.system, flashed=pathlib.Path(tmp) / "nope.ino",
                             routes=pathlib.Path(tmp) / "nope.toml")
        self.assertTrue(any("nope.ino" in p for p in index.problems))
        self.assertIn("occ:B1", index.specs)
        self.assertEqual(lx.job_code(index, "exrail:ROUTE:101").sections, ())

    def test_job_code(self) -> None:
        view = lx.job_code(self.index, "lap_timed")
        titles = [s.title for s in view.sections]
        self.assertEqual(titles[:2], ["ROUTE 101", "SEQUENCE 201, started by ROUTE 101"])
        self.assertTrue(view.sections[0].lines[0].startswith("ROUTE(101"))
        self.assertTrue(view.sections[0].lines[-1].strip().startswith("DONE"))
        self.assertTrue(any(s.source == self.index.routes for s in view.sections))
        rows = view.text_lines()
        row = lx.code_line_for(view, self.index.flashed, view.sections[0].start)
        self.assertEqual(rows[row][0], view.sections[0].lines[0])
        self.assertIsNone(lx.code_line_for(view, self.index.flashed, 1))
        self.assertEqual(lx.job_code(self.index, "prog_reader").sections, ())
        self.assertIn("PLACEHOLDER", lx.job_code(self.index, "delivery").note)
        auto = lx.job_code(self.index, "exrail:AUTOMATION:10")
        self.assertTrue(any("SENSOR_LOOP_EXIT" in l for s in auto.sections for l in s.lines))

    def test_groups_and_popover(self) -> None:
        groups = lx.groups_in(["mega", "occ:B1", "power", "vpin:40", "turnout:T1"])
        self.assertEqual([g for g, _, _ in groups], ["track", "detector", "turnout", "exrail", "link"])
        lines = dict(lx.popover_lines(self.index.specs["occ:B1"], self.index.where_used("occ:B1")))
        self.assertIn("pin 24", lines["Wired to"])
        self.assertIn("wiring", lines["Used in"])
        self.assertTrue(lines["Status"].startswith("in use"))
        lines = dict(lx.popover_lines(self.index.specs["device:lift"], []))
        self.assertTrue(lines["Status"].startswith("PLACEHOLDER"))
        self.assertEqual(lines["Used in"], "nothing found")


class SensorBookTests(unittest.TestCase):
    def test_vpin_reports_and_rows(self) -> None:
        state = monitor()
        feed(state, 1.0, "csb1", "<Q 40>")
        feed(state, 2.0, "csb1", "<q 40>")
        self.assertEqual(state.sensors.reading("vpin:40").value, "inactive")
        self.assertEqual(state.sensors.previous["vpin:40"].value, "active")
        rows = {r.key: r for r in lsn.sensor_rows(state, 3.0, lm.fmt_age, None, [(40, "EX-RAIL sensor 40", "x"),
                                                                                   (41, "EX-RAIL sensor 41", "y")])}
        self.assertEqual(rows["vpin:41"].health, lsn.PLACEHOLDER)
        self.assertNotEqual(rows["vpin:40"].health, lsn.PLACEHOLDER)
        self.assertEqual(rows["vpin:40"].last.value, "inactive")

    def test_turnouts_have_a_row_each(self) -> None:
        rows = {r.key: r for r in lsn.sensor_rows(monitor(), 1.0, lm.fmt_age)}
        self.assertNotIn("turnouts", rows)
        for name in ("T1", "T2", "T3", "T4"):
            self.assertEqual(rows[f"turnout:{name}"].health, lsn.PLACEHOLDER)
            self.assertIn("assumed", rows[f"turnout:{name}"].now)


class GuiHelperTests(unittest.TestCase):
    def test_sensor_groups_summary(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        rows = lsn.sensor_rows(monitor(), 1.0, lm.fmt_age, ls.load_system())
        groups = gui.sensor_groups(rows)
        self.assertEqual(sum(len(g[4]) for g in groups), len(rows))
        detector = next(g for g in groups if g[0] == "detector")
        self.assertTrue(detector[1].startswith("Block detectors (6)"))
        self.assertIn("placeholder", detector[2])

    def test_svg_origin(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        self.assertEqual(gui.svg_origin('<svg viewBox="40 22 600 352">'), (40.0, 22.0))
        self.assertEqual(gui.svg_origin("<svg>"), (0.0, 0.0))

    def test_snapshot_size(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        self.assertEqual(gui.snapshot_size("1920x1040"), (1920, 1040))
        self.assertEqual(gui.snapshot_size(None), gui.DEFAULT_SIZE)
        self.assertEqual(gui.snapshot_size("big"), gui.DEFAULT_SIZE)
        self.assertEqual(gui.snapshot_size("10x10"), gui.DEFAULT_SIZE)

    def test_markup_escapes(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        row = gui.LocoRow(6313, "6313 · <model>", None, "20", "fwd", "—", "manual & co", "manual", "B1 <x>", "1 s",
                          "PRECIOUS CARGO · 1")
        markup = gui.loco_cell_markup(row)
        self.assertEqual(len(markup.split("\n")), 2)          # the tiny panel: number, then speed
        self.assertIn("6313", markup)
        tip = gui.loco_tooltip(row)
        self.assertIn("&lt;model&gt;", tip)
        self.assertIn("manual &amp; co", tip)
        self.assertIn("B1 &lt;x&gt;", tip)
        ref = lx.Ref("occ:B1", lx.LOGIC, "a.toml", 3, 'x = "<b>"', "note & more")
        self.assertIn("&lt;b&gt;", gui.ref_markup(ref))
        self.assertEqual(gui.ref_go_label(ref), "Open file")
        self.assertEqual(gui.ref_go_label(lx.Ref("k", lx.WIRING, "s", 1, "t", tab="wiring")), "Go to Wiring")
        index = lx.build()
        markup = gui.sensor_popover_markup(None, index.specs["occ:B1"], index.where_used("occ:B1"), 1.0)
        self.assertIn("B1 west curve detector", markup)
        self.assertIn("pin 24 &lt;- BD20", markup)

    def test_wire_values_bold_the_highlighted_device(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        system = ls.load_system()
        rows = gui.wire_values(system, "logic", "bd20")
        bold = [r for r in rows if r[6] == 700]
        self.assertEqual([r[2] for r in bold], ["BD20 block detector"])
        self.assertTrue(all(r[6] == 400 for r in gui.wire_values(system, "logic")))

    def test_job_detail_has_the_code_link_under_the_name(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        index = lx.build()
        job = lsc.Job("exrail:ROUTE:1", "1 · Line up", "EX-RAIL route", "any", "w", "n", "l", lsc.ON_CSB1, ["x"])
        link = gui.code_link_markup(lx.job_code(index, job.key), False)
        self.assertIn('href="kitt:code">Show code', link)
        lines = gui.job_detail_markup(job, link).split("\n")
        self.assertIn("Show code", lines[2])
        self.assertEqual(gui.code_link_markup(lx.job_code(index, "prog_reader"), False), "")


if __name__ == "__main__":
    unittest.main()
