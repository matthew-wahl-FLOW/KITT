"""Tests for kitt_backup.py: daily backups on the Pi, pruning to 30 days, listing and restoring.
Temporary folders only; no hardware."""

import datetime as dt
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from services.orders.api import OrderService
from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_users as ku

NOW = dt.datetime(2026, 12, 10, 3, 0).astimezone()


class BackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name) / "data"
        seed = pathlib.Path(self._tmp.name) / "staff.json"
        seed.write_text(json.dumps({"staff": ["Alex", "Jordan"]}))
        self.users = ku.Users(self.data, seed_file=seed, clock=lambda: NOW)
        self.users.add("Kim")
        self.users.place_order("Alex", 2, by="test")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def beers(self, name: str) -> int:
        row = self.users.totals(NOW + dt.timedelta(days=400)).row(name)
        return row.all_time if row else 0

    def test_daily_backup_once_per_day_with_a_consistent_database(self) -> None:
        folder = kb.daily_backup(self.data, NOW)
        self.assertEqual(folder.name, "2026-12-10")
        self.assertIsNone(kb.daily_backup(self.data, NOW + dt.timedelta(hours=5)))
        manifest = json.loads((folder / kb.MANIFEST).read_text())
        self.assertEqual(sorted(manifest["files"]), sorted([ku.USERS_FILE, ku.ORDERS_DB]))
        self.assertIn(kb.ROSTER_OVERRIDES, manifest["missing"])
        history = OrderService(db_path=folder / ku.ORDERS_DB).get_history()
        self.assertEqual([(o.user_id, o.metadata["beers"]) for o in history], [("Alex", 2)])
        self.assertFalse([p for p in (self.data / kb.BACKUP_DIR).iterdir() if p.name.startswith(".tmp")])

    def test_backup_now_makes_an_extra_named_backup_and_logs_it(self) -> None:
        kb.daily_backup(self.data, NOW)
        first = kb.backup_now(self.data, by="admin", now=NOW)
        second = kb.backup_now(self.data, by="admin", now=NOW)
        self.assertEqual(first.name, "manual-" + NOW.strftime("%Y-%m-%dT%H%M%S"))
        self.assertEqual(second.name, first.name + "-2")
        kinds = {b.name: b.kind for b in kb.list_backups(self.data)}
        self.assertEqual(kinds[first.name], "manual")
        self.assertEqual(kinds[NOW.date().isoformat()], "daily")
        self.assertIn("orders.db", next(b for b in kb.list_backups(self.data) if b.name == first.name).files)
        audit = [json.loads(line) for line in (self.data / ku.AUDIT_FILE).read_text().splitlines()]
        self.assertEqual([a["action"] for a in audit if a["action"] == "backup"], ["backup", "backup"])
        with self.assertRaises(kb.BackupError):
            kb.backup_now(self.data, by=" ", now=NOW)
        kb.prune(self.data, NOW + dt.timedelta(days=31))
        self.assertEqual(kb.list_backups(self.data), [])

    def test_keeps_thirty_days(self) -> None:
        for days in range(35, -1, -1):
            kb.daily_backup(self.data, NOW - dt.timedelta(days=days))
        names = [b.name for b in kb.list_backups(self.data)]
        self.assertEqual(len(names), kb.KEEP_DAYS)
        self.assertEqual(names[0], "2026-12-10")
        self.assertEqual(names[-1], "2026-11-11")

    def test_restore_backs_up_first_and_keeps_the_audit_log(self) -> None:
        kb.daily_backup(self.data, NOW)
        self.users.place_order("Alex", 3, by="test")
        self.users.rename("Kim", "Kim Lee", by="admin")
        (self.data / kb.ROSTER_OVERRIDES).write_text("{}")
        self.assertEqual(self.beers("Alex"), 5)

        result = kb.restore("2026-12-10", self.data, by="admin", now=NOW + dt.timedelta(hours=1))
        self.assertEqual(self.beers("Alex"), 2)
        self.assertEqual(self.users.find("kim"), "Kim")
        self.assertFalse((self.data / kb.ROSTER_OVERRIDES).exists())
        self.assertEqual(result.removed, [kb.ROSTER_OVERRIDES])
        self.assertIn(ku.AUDIT_FILE, result.left)
        self.assertTrue(result.pre_restore.name.startswith("pre-restore-2026-12-10T"))

        audit, _ = ku.read_jsonl(self.data / ku.AUDIT_FILE)
        self.assertEqual([a["action"] for a in audit], ["rename", "restore"])
        self.assertEqual(audit[-1]["before"]["current_state_saved_as"], result.pre_restore.name)

        # The state before the restore can itself be restored.
        kb.restore(result.pre_restore.name, self.data, by="admin", now=NOW + dt.timedelta(hours=2))
        self.assertEqual(self.beers("Alex"), 5)
        self.assertEqual(self.users.find("kim lee"), "Kim Lee")
        self.assertTrue((self.data / kb.ROSTER_OVERRIDES).exists())

    def test_restore_refuses_unknown_or_incomplete_backups(self) -> None:
        with self.assertRaises(kb.BackupError):
            kb.restore("2026-01-01", self.data, by="admin", now=NOW)
        with self.assertRaises(kb.BackupError):
            kb.restore("../data", self.data, by="admin", now=NOW)
        (self.data / kb.BACKUP_DIR / "2026-12-09").mkdir(parents=True)
        self.assertEqual(kb.list_backups(self.data)[0].problem, "incomplete: no manifest")
        with self.assertRaises(kb.BackupError):
            kb.restore("2026-12-09", self.data, by="admin", now=NOW)
        kb.daily_backup(self.data, NOW)
        with self.assertRaises(kb.BackupError):
            kb.restore("2026-12-10", self.data, by="", now=NOW)
        self.assertFalse(any(b.kind == "pre-restore" for b in kb.list_backups(self.data)))

    def test_no_audit_line_means_no_backup_and_no_restore(self) -> None:
        kb.daily_backup(self.data, NOW)
        self.users.place_order("Alex", 3, by="test")
        before = {b.name for b in kb.list_backups(self.data)}
        with mock.patch.object(ku, "audit", side_effect=OSError("disk full")):
            with self.assertRaises(kb.BackupError) as ctx:
                kb.backup_now(self.data, by="admin", now=NOW)
            self.assertIn("no backup was made", str(ctx.exception))
            self.assertEqual({b.name for b in kb.list_backups(self.data)}, before)
            with self.assertRaises(kb.BackupError) as ctx:
                kb.restore("2026-12-10", self.data, by="admin", now=NOW + dt.timedelta(hours=1))
            self.assertIn("nothing was restored", str(ctx.exception))
        self.assertEqual(self.beers("Alex"), 5)             # nothing was replaced

    def test_cli(self) -> None:
        def run(*argv):
            out, err = io.StringIO(), io.StringIO()
            code = kb.main(["--data-dir", str(self.data), *argv], out=out, err=err)
            return code, out.getvalue() + err.getvalue()

        code, text = run("--now")
        self.assertEqual(code, 0)
        self.assertIn("Backup made", text)
        self.assertIn("already exists", run()[1])
        code, text = run("--list")
        self.assertIn("1 backup(s)", text)
        self.assertEqual(run("--restore", "1999-01-01")[0], 1)


if __name__ == "__main__":
    unittest.main()
