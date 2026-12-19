"""Tests for Cirkitt's draft editor: the TOML writer (cirkitt_toml.py), the draft model with undo
(cirkitt_edit.py) and the editor bar's text helpers (cirkitt_editor_gui.py). The repository's wiring
files are never written: every test works on copies in a temporary folder. No GTK, no hardware."""

import json
import pathlib
import shutil
import tempfile
import tomllib
import unittest

from services.pi_services import cirkitt_edit as ed
from services.pi_services import cirkitt_editor_gui as ceg
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_toml as ct
from services.pi_services import link_system as ls

WIRING = ls.DEFAULT_SYSTEM.parent


class TomlWriterTests(unittest.TestCase):
    def test_round_trip_of_the_real_test_track_is_byte_identical(self) -> None:
        text = (WIRING / "test-track.toml").read_text()
        out = ct.dumps(tomllib.loads(text), ct.leading_comments(text), ct.section_comments(text))
        self.assertEqual(out, text)

    def test_values(self) -> None:
        data = {"schema_version": 1, "name": 'a "quoted"\\ line\nnext', "on": True, "x": 1.5, "y": 2.0,
                "list": ["a", 1], "wires": [{"id": "W1", "pins": [{"board": "mega", "pin": "D2"}]}]}
        self.assertEqual(tomllib.loads(ct.dumps(data)), data)
        self.assertIn("y = 2.0", ct.dumps(data))
        with self.assertRaises(ct.TomlWriteError):
            ct.dumps({"x": float("nan")})
        with self.assertRaises(ct.TomlWriteError):
            ct.dumps({"table": {"a": 1}})


class DraftTests(unittest.TestCase):
    """Each test works on a copy of hardware/wiring in a temporary folder."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.wiring_dir = self.root / "wiring"
        shutil.copytree(WIRING, self.wiring_dir)
        self.system = self.wiring_dir / ls.DEFAULT_SYSTEM.name
        self.repo_text = (self.wiring_dir / "test-track.toml").read_text()
        self.draft = ed.start(self.system)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_edits_undo_redo(self) -> None:
        d = self.draft
        self.assertFalse(d.dirty)
        d.place_part("test-track.toml", "psu_csb1", "psu-dc", "PS1")
        wire = d.add_wire("test-track.toml", "psu_csb1:V_POS", "csb1:PWR_IN_POS", net="12V", colour="red", awg=16,
                          length_m=0.6)
        self.assertEqual(wire, "W007")
        d.update_wire(wire, colour="red/white", awg=None)          # None: back to not recorded
        w = next(x for x in d.wiring().wires if x.id == wire)
        self.assertEqual((w.colour, w.awg), ("red/white", None))
        self.assertTrue(d.dirty)
        self.assertEqual(d.undo(), f"changed wire {wire}: awg, colour")
        self.assertEqual(next(x for x in d.wiring().wires if x.id == wire).awg, 16)
        d.redo()
        self.assertIsNone(next(x for x in d.wiring().wires if x.id == wire).awg)
        d.undo(), d.undo(), d.undo()
        self.assertFalse(d.dirty)
        with self.assertRaises(ed.EditError):
            d.undo()

    def test_bad_changes_are_refused_and_change_nothing(self) -> None:
        d = self.draft
        before = json.dumps(d.data, sort_keys=True)
        for action in (lambda: d.add_wire("test-track.toml", "csb1:NOPE", "bd20:GND"),
                       lambda: d.add_wire("test-track.toml", "csb1:USB", "nowhere:X"),
                       lambda: d.add_wire("test-track.toml", "csb1:USB", "bd20:GND", ident="W001"),
                       lambda: d.add_wire("test-track.toml", "csb1:USB", "bd20:GND", awg=23),
                       lambda: d.add_wire("test-track.toml", "csb1:USB", "bd20:GND", link="csb1 -> nowhere"),
                       lambda: d.add_wire("test-track.toml", "csb1:USB", "bd20:GND", wattage=3),
                       lambda: d.place_part("test-track.toml", "csb1", "ex-csb1", "U9"),          # placed twice
                       lambda: d.place_part("test-track.toml", "new_thing", "ex-csb1", "U2"),     # ref taken
                       lambda: d.place_part("test-track.toml", "new_thing", "no-such-part"),
                       lambda: d.place_part("other.toml", "x", "resistor"),
                       lambda: d.remove_place("bd20"),                                           # still wired
                       lambda: d.remove_wire("W999"),
                       lambda: d.update_place("bd20", ref="U9")):
            with self.assertRaises(ed.EditError):
                action()
        self.assertEqual(json.dumps(d.data, sort_keys=True), before)
        self.assertEqual(d.undo_stack, [])

    def test_save_resume_and_the_repository_file_is_untouched(self) -> None:
        d = self.draft
        d.update_wire("W001", colour="red", awg=14, length_m=1.2, status="known")
        folder = d.save(self.root / "data" / "cirkitt")
        self.assertEqual((self.wiring_dir / "test-track.toml").read_text(), self.repo_text)
        self.assertTrue((folder / "test-track.toml").is_file())
        again, warnings = ed.resume(self.root / "data" / "cirkitt", self.system)
        self.assertEqual(warnings, [])
        self.assertEqual(next(w for w in again.wiring().wires if w.id == "W001").awg, 14)
        self.assertIn("changed wire W001", again.log[-1])
        # The repository file changes meanwhile: resuming says so.
        (self.wiring_dir / "test-track.toml").write_text(self.repo_text + "\n# edited elsewhere\n")
        _, warnings = ed.resume(self.root / "data" / "cirkitt", self.system)
        self.assertTrue(any("changed in the repository" in w for w in warnings))
        ed.discard(self.root / "data" / "cirkitt")
        self.assertEqual(ed.resume(self.root / "data" / "cirkitt", self.system), (None, []))

    def test_patch_is_minimal_and_applies(self) -> None:
        d = self.draft
        d.add_wire("test-track.toml", "csb1:TRACK_A_1", "track_main:RAIL_1", net="TRACK_A_1")
        patch = d.diff()
        self.assertIn("+[[wires]]", patch)
        self.assertIn('+id = "W007"', patch)
        removed = [l for l in patch.splitlines() if l.startswith("-") and not l.startswith("---")]
        self.assertEqual(removed, [])                                        # only additions: nothing reformatted
        path = d.export_patch(self.root / "draft.patch")
        self.assertEqual(path.read_text(), patch)
        self.assertEqual(ed.start(self.system).diff(), "")                   # nothing changed: empty patch

    def test_a_patch_is_never_written_into_the_repository(self) -> None:
        d = self.draft
        d.add_wire("test-track.toml", "csb1:TRACK_A_1", "track_main:RAIL_1")
        for bad in (ls.REPO / "draft.patch", ls.REPO / "hardware" / "wiring" / "test-track.toml",
                    ls.REPO / "services" / "data" / "cirkitt" / "x.patch", self.root / "draft.txt",
                    self.root / "draft"):
            with self.assertRaises(ed.EditError, msg=str(bad)):
                d.export_patch(bad)
            self.assertFalse(bad.exists() and bad.suffix in ed.PATCH_SUFFIXES and bad.parent == ls.REPO, bad)
        self.assertFalse((ls.REPO / "draft.patch").exists())
        self.assertEqual((ls.REPO / "hardware" / "wiring" / "test-track.toml").read_text(),
                         (WIRING / "test-track.toml").read_text())
        self.assertTrue(d.export_patch(self.root / "ok.diff").is_file())

    def test_the_default_export_folder_is_allowed(self) -> None:
        """Export patch offers ~/cirkitt-patches: it must pass the guard (outside every checkout)."""
        self.assertEqual(ed.check_patch_path(ed.PATCH_DIR / "cirkitt-draft.patch"),
                         (ed.PATCH_DIR / "cirkitt-draft.patch").resolve())

    def test_no_patch_in_any_working_tree(self) -> None:
        """A run-vX.Y worktree must not be able to write into the main checkout, a sibling worktree or
        another repository. A fake layout: main/.git (folder), wt/.git (file, gitdir into main's
        worktrees, commondir ../..), other/.git (file)."""
        main, wt, other, free = (self.root / n for n in ("main", "wt", "other", "free"))
        (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
        (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
        other.mkdir()
        (other / ".git").write_text("gitdir: /nowhere\n")
        free.mkdir()
        self.assertEqual(ed.main_checkout(wt), main.resolve())
        self.assertEqual(ed.main_checkout(main), main.resolve())
        for bad in (main / "x.patch", main / "deep" / "x.patch", wt / "x.patch", other / "sub" / "x.diff"):
            with self.assertRaises(ed.EditError, msg=str(bad)):
                ed.check_patch_path(bad, repo=wt)
            self.assertFalse(bad.exists())
        self.assertEqual(ed.check_patch_path(free / "x.patch", repo=wt), (free / "x.patch").resolve())
        # The real checkout this runs in: its main checkout is refused too.
        main_real = ed.main_checkout()
        self.assertIsNotNone(main_real)
        with self.assertRaises(ed.EditError):
            ed.check_patch_path(main_real / "cirkitt.patch")

    def test_a_draft_json_of_the_wrong_shape_is_unreadable(self) -> None:
        folder = self.root / "data" / "cirkitt"
        self.draft.save(folder)
        for bad in ("[1, 2]", '{"files": [], "log": []}', '{"files": {}, "log": "x"}'):
            (folder / ed.DRAFT_DIR / ed.META).write_text(bad)
            draft, warnings = ed.resume(folder, self.system)
            self.assertIsNone(draft, bad)
            self.assertTrue(any("expected shape" in w for w in warnings))
        ed.discard(folder)
        self.assertFalse((folder / ed.DRAFT_DIR).exists())

    def test_non_finite_numbers_are_refused(self) -> None:
        with self.assertRaises(ed.EditError):
            self.draft.add_wire("test-track.toml", "csb1:USB", "bd20:GND", length_m=float("inf"))
        with self.assertRaises(ed.EditError):
            self.draft.add_wire("test-track.toml", "csb1:USB", "bd20:GND", length_m=float("nan"))

    def test_next_ids(self) -> None:
        self.assertEqual(self.draft.next_wire_id(), "W007")
        self.assertEqual(self.draft.next_ref("U"), "U6")
        self.assertEqual(self.draft.next_ref("R"), "R1")

    def test_a_broken_repository_file_cannot_start_a_draft(self) -> None:
        (self.wiring_dir / "test-track.toml").write_text('schema_version = 1\n[wires]\nid = "W1"\n')
        with self.assertRaises(cm.ModelError):
            ed.start(self.system)


class SafeWriteTests(unittest.TestCase):
    def test_a_planted_tmp_symlink_is_never_followed(self) -> None:
        from services.pi_services import cirkitt_build as cb
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            victim = root / "victim.txt"
            victim.write_text("keep me")
            out = root / "out"
            out.mkdir()
            target = out / "draft.patch"
            (out / "draft.patch.tmp").symlink_to(victim)                 # the old fixed temp name
            ed._write(target, "patch text")
            self.assertEqual(target.read_text(), "patch text")
            self.assertEqual(victim.read_text(), "keep me")
            for name in cb.FILES:
                (out / f"{name}.tmp").symlink_to(victim)
            w = cm.load_wiring()
            cb.write_outputs(w, out)
            self.assertEqual(victim.read_text(), "keep me")
            self.assertTrue((out / "bom.csv").is_file())
            leftovers = [p.name for p in out.iterdir() if p.name.startswith(".")]
            self.assertEqual(leftovers, [])                                # no temporary files left behind

    def test_a_failed_write_leaves_no_temporary_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            (folder / "target").mkdir()                                    # os.replace onto a folder fails
            with self.assertRaises(OSError):
                ed.write_atomic(folder / "target", "x")
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["target"])


class EditorTextTests(unittest.TestCase):
    def test_lengths(self) -> None:
        self.assertEqual(ceg.parse_length("1.8"), 1.8)
        self.assertEqual(ceg.parse_length("1.8 m"), 1.8)
        self.assertEqual(ceg.parse_length("6 ft"), 1.8288)
        self.assertEqual(ceg.parse_length("6'"), 1.8288)
        self.assertEqual(ceg.parse_length("30 in"), 0.762)
        self.assertEqual(ceg.parse_length("50 cm"), 0.5)
        self.assertIsNone(ceg.parse_length(""))
        for bad in ("abc", "3 furlongs", "-1", "0", "inf", "nan m", "1e999"):
            with self.assertRaises(ValueError):
                ceg.parse_length(bad)

    def test_currents(self) -> None:
        self.assertEqual(ceg.parse_current("1.5"), 1.5)
        self.assertEqual(ceg.parse_current("300 mA"), 0.3)
        self.assertIsNone(ceg.parse_current(" "))
        for bad in ("x", "2 V", "0", "-1", "inf", "nan A"):
            with self.assertRaises(ValueError):
                ceg.parse_current(bad)

    def test_ref_prefixes(self) -> None:
        self.assertEqual(ceg.ref_prefix("resistor"), "R")
        self.assertEqual(ceg.ref_prefix("nce-bd20"), "U")


if __name__ == "__main__":
    unittest.main()
