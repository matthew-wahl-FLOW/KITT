"""Tests for kitt_users.py: the user registry, orders from KITT LINK, corrections, totals and the
audit log. Temporary folders only; no hardware."""

import datetime as dt
import io
import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from services.orders.storage import OrderStorage
from services.pi_services import kitt_users as ku

THU = dt.datetime(2026, 12, 10, 9, 30).astimezone()          # a Thursday, local time
MONDAY = dt.datetime(2026, 12, 7, 0, 0).astimezone()


class Clock:
    def __init__(self, when: dt.datetime) -> None:
        self.when = when

    def __call__(self) -> dt.datetime:
        return self.when


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.data = self.root / "data"
        self.seed = self.root / "staff_roster.json"
        self.seed.write_text(json.dumps({"staff": ["Alex  Smith", "sam", "Sam", " Jordan ", "", 7]}))
        self.clock = Clock(THU)
        self.users = ku.Users(self.data, seed_file=self.seed, clock=self.clock)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def order_at(self, name: str, when: dt.datetime, beers=None, status: str = "requested") -> None:
        """Put an order in the database at a chosen time (the order service always uses now)."""
        OrderStorage(self.users.db_path)
        metadata = {} if beers is None else {"beers": beers}
        conn = sqlite3.connect(self.users.db_path)
        with conn:
            conn.execute("INSERT INTO orders (timestamp, user_id, status, metadata) VALUES (?, ?, ?, ?)",
                         (when.astimezone(dt.timezone.utc).isoformat(), name, status, json.dumps(metadata)))
        conn.close()

    def audit_lines(self):
        records, bad = ku.read_jsonl(self.data / ku.AUDIT_FILE)
        self.assertEqual(bad, 0)
        return records


class RegistryTests(Base):
    def test_seeded_from_the_staff_list_without_writing(self) -> None:
        self.assertEqual(self.users.names(), ["Alex Smith", "Jordan", "sam"])
        self.assertFalse((self.data / ku.USERS_FILE).exists())

    def test_add_trims_collapses_and_refuses_duplicates(self) -> None:
        self.assertEqual(self.users.add("  Kim   Lee ", by="KITT LINK"), "Kim Lee")
        self.assertTrue((self.data / ku.USERS_FILE).exists())
        with self.assertRaises(ku.UserError):
            self.users.add("kim lee")
        with self.assertRaises(ku.UserError):
            self.users.add("   ")
        with self.assertRaises(ku.UserError):
            self.users.add("x" * (ku.MAX_NAME + 1))
        self.assertIn("Kim Lee", self.users.names())
        self.assertFalse(list(self.data.glob(".*tmp*")))     # the atomic write left no temporary file

    def test_find_ignores_capitals_and_spaces(self) -> None:
        self.assertEqual(self.users.find("ALEX   smith"), "Alex Smith")
        self.assertIsNone(self.users.find("Alexa"))
        self.assertIsNone(self.users.find(""))

    def test_suggest_prefix_then_word_then_similar(self) -> None:
        self.users.add("Samantha Ray")
        self.assertEqual(self.users.suggest("sam"), ["sam", "Samantha Ray"])
        self.assertEqual(self.users.suggest("smith"), ["Alex Smith"])
        self.assertIn("Jordan", self.users.suggest("Jordon"))
        self.assertEqual(self.users.suggest(""), [])

    def test_rename_keeps_old_orders_and_is_audited(self) -> None:
        self.order_at("sam", THU - dt.timedelta(hours=1), beers=3)
        self.clock.when = THU
        self.users.rename("SAM", "Sam Taylor", by="admin")
        self.assertEqual(self.users.find("sam taylor"), "Sam Taylor")
        self.assertIsNone(self.users.find("sam"))
        self.assertEqual(self.users.totals(THU).row("Sam Taylor").all_time, 3)
        # A new person may now use the old name; old orders stay with the renamed user.
        self.users.add("Sam")
        self.order_at("Sam", THU + dt.timedelta(minutes=5), beers=1)
        totals = self.users.totals(THU + dt.timedelta(hours=1))
        self.assertEqual(totals.row("Sam Taylor").all_time, 3)
        self.assertEqual(totals.row("Sam").all_time, 1)
        rec = self.audit_lines()[-1]
        self.assertEqual((rec["action"], rec["by"], rec["before"], rec["after"]),
                         ("rename", "admin", {"name": "sam"}, {"name": "Sam Taylor"}))
        with self.assertRaises(ku.UserError):
            self.users.rename("Jordan", "alex smith", by="admin")
        with self.assertRaises(ku.UserError):
            self.users.rename("Nobody", "X", by="admin")
        with self.assertRaises(ku.UserError):
            self.users.rename("Jordan", "Jo", by="")

    def test_delete_hides_but_keeps_orders(self) -> None:
        self.order_at("Jordan", THU - dt.timedelta(hours=2), beers=4)
        self.order_at("Alex Smith", THU - dt.timedelta(hours=2), beers=1)
        self.users.delete("jordan", by="admin")
        self.assertNotIn("Jordan", self.users.names())
        self.assertEqual(self.users.suggest("jor"), [])
        totals = self.users.totals(THU)
        self.assertIsNone(totals.row("Jordan"))
        self.assertEqual(totals.leaderboard("all_time"), [("Alex Smith", 1), ("sam", 0)])   # every saved user
        self.assertEqual((totals.all_time, totals.deleted_all_time), (5, 4))
        self.assertEqual(len(ku.read_orders(self.users.db_path)[0]), 2)
        rec = self.audit_lines()[-1]
        self.assertEqual(rec["action"], "delete")
        self.assertEqual(rec["before"]["all_time"], 4)
        self.assertEqual(rec["after"]["status"], "deleted")
        # Adding the name again brings the user back, and that is audited too.
        self.assertEqual(self.users.add("JORDAN"), "Jordan")
        self.assertEqual(self.users.totals(THU).row("Jordan").all_time, 4)
        self.assertEqual(self.audit_lines()[-1]["action"], "undelete")

    def test_damaged_registry_is_a_problem_not_a_crash(self) -> None:
        self.data.mkdir()
        (self.data / ku.USERS_FILE).write_text("{oops")
        with self.assertRaises(ku.UserError):
            self.users.add("Kim")
        self.assertTrue(self.users.totals(THU).problems)


class OrderTests(Base):
    def test_place_order_goes_through_the_order_service(self) -> None:
        record = self.users.place_order("alex SMITH", 2, by="KITT LINK (touch screen)")
        self.assertEqual(record.user_id, "Alex Smith")
        self.assertEqual(record.metadata, {"beers": 2, "source": "KITT LINK", "by": "KITT LINK (touch screen)"})
        from services.orders.api import OrderService

        history = OrderService(db_path=self.users.db_path).get_history()
        self.assertEqual([(o.user_id, o.metadata["beers"]) for o in history], [("Alex Smith", 2)])
        totals = self.users.totals(dt.datetime.now().astimezone())
        self.assertEqual((totals.row("Alex Smith").all_time, totals.row("Alex Smith").week), (2, 2))

    def test_unknown_name_and_bad_quantities_are_refused(self) -> None:
        with self.assertRaises(ku.UserError) as ctx:
            self.users.place_order("Stranger", 1)
        self.assertIn("Add the name first", str(ctx.exception))
        for beers in (0, 25, -1, 2.5, "3", True):
            with self.assertRaises(ku.UserError):
                self.users.place_order("Jordan", beers)
        self.assertFalse(self.users.db_path.exists())

    def test_week_starts_monday_and_cancelled_orders_do_not_count(self) -> None:
        self.order_at("Jordan", MONDAY - dt.timedelta(minutes=1), beers=5)   # Sunday night: last week
        self.order_at("Jordan", MONDAY, beers=2)
        self.order_at("Jordan", THU - dt.timedelta(hours=1))      # no beers given (web app): counted as an order only
        self.order_at("Jordan", THU - dt.timedelta(hours=1), beers=9, status="cancelled")
        self.order_at("Web Visitor", THU - dt.timedelta(hours=1), beers=1)   # not a saved name
        totals = self.users.totals(THU)
        self.assertEqual(totals.week_start, MONDAY)
        row = totals.row("Jordan")
        self.assertEqual((row.all_time, row.week, row.orders, row.web_orders), (7, 2, 2, 1))
        self.assertEqual((totals.orders, totals.web_orders), (3, 1))
        # every saved user is on the board, 0 too; a name that is not saved only with beers
        self.assertEqual(totals.leaderboard("week"), [("Jordan", 2), ("Web Visitor", 1), ("Alex Smith", 0), ("sam", 0)])
        self.assertEqual((totals.all_time, totals.week), (8, 3))

    def test_a_cancelled_order_counts_only_the_beers_it_delivered(self) -> None:
        OrderStorage(self.users.db_path)
        conn = sqlite3.connect(self.users.db_path)
        with conn:
            for delivered in (3, 0, None):
                metadata = {"beers": 9} if delivered is None else {"beers": 9, "delivered_beers": delivered}
                conn.execute("INSERT INTO orders (timestamp, user_id, status, metadata) VALUES (?, ?, ?, ?)",
                             ((THU - dt.timedelta(hours=1)).astimezone(dt.timezone.utc).isoformat(), "Jordan",
                              "cancelled", json.dumps(metadata)))
        conn.close()
        self.assertEqual(self.users.totals(THU).row("Jordan").all_time, 3)

    def test_leaderboards_list_every_saved_user_with_zero(self) -> None:
        totals = self.users.totals(THU)
        self.assertEqual(totals.leaderboard("all_time"), [("Alex Smith", 0), ("Jordan", 0), ("sam", 0)])
        self.assertEqual(totals.leaderboard("week"), [("Alex Smith", 0), ("Jordan", 0), ("sam", 0)])
        self.users.delete("sam", by="admin")
        self.assertNotIn("sam", [n for n, _ in self.users.totals(THU).leaderboard()])

    def test_web_app_leaderboards_add_their_beers(self) -> None:
        web = self.root / "web"
        web.mkdir()
        (web / ku.WEB_ALL_TIME).write_text(json.dumps({"leaderboard": [{"name": "jordan", "count": 40},
                                                                       {"name": "Old Hand", "count": 7}]}))
        (web / ku.WEB_WEEKLY).write_text(json.dumps({"leaderboard": [{"name": "Jordan", "count": 4}]}))
        self.order_at("Jordan", THU - dt.timedelta(hours=1), beers=2)
        users = ku.Users(self.data, seed_file=self.seed, clock=self.clock, webapp_data=web)
        totals = users.totals(THU)
        row = totals.row("Jordan")
        self.assertEqual((row.all_time, row.week, row.web, row.ordered), (42, 6, 40, 2))
        self.assertFalse(totals.row("Old Hand").registered)
        self.assertEqual((totals.all_time, totals.web_all_time, totals.web_week), (49, 47, 4))



class AdjustmentTests(Base):
    def test_corrections_are_records_and_audited(self) -> None:
        self.order_at("Jordan", THU - dt.timedelta(days=10), beers=6)
        record = self.users.adjust_total("jordan", -2, "  counted   twice ", by="admin")
        self.assertEqual((record["name"], record["delta"], record["reason"]), ("Jordan", -2, "counted twice"))
        totals = self.users.totals(THU)
        row = totals.row("Jordan")
        self.assertEqual((row.all_time, row.ordered, row.adjusted), (4, 6, -2))
        self.assertEqual(row.week, 0)                       # never below 0
        self.assertEqual(len(ku.read_orders(self.users.db_path)[0]), 1)   # the order is untouched
        rec = self.audit_lines()[-1]
        self.assertEqual(rec["action"], "adjust_total")
        self.assertEqual((rec["before"]["all_time"], rec["after"]["all_time"]), (6, 4))
        self.assertEqual(rec["by"], "admin")
        self.assertEqual(rec["ts"], ku.iso(THU))

    def test_corrections_follow_a_rename(self) -> None:
        self.users.adjust_total("sam", 3, "paper tally", by="admin")
        self.users.rename("sam", "Sam Taylor", by="admin")
        self.assertEqual(self.users.totals(THU).row("Sam Taylor").all_time, 3)

    def test_bad_corrections_are_refused(self) -> None:
        for delta in (0, True, 1.5, ku.MAX_ADJUST + 1):
            with self.assertRaises(ku.UserError):
                self.users.adjust_total("Jordan", delta, "x", by="admin")
        with self.assertRaises(ku.UserError):
            self.users.adjust_total("Jordan", 1, "  ", by="admin")
        with self.assertRaises(ku.UserError):
            self.users.adjust_total("Jordan", -1, "below zero", by="admin")
        with self.assertRaises(ku.UserError):
            self.users.adjust_total("Nobody", 1, "x", by="admin")
        self.assertFalse((self.data / ku.ADJUSTMENTS_FILE).exists())


class AuditFailureTests(Base):
    """Every admin change is logged: if the audit line cannot be written, the change is undone."""

    def no_audit(self):
        return mock.patch.object(ku, "audit", side_effect=OSError("disk full"))

    def test_rename_delete_undelete_are_undone(self) -> None:
        self.users.add("Kim", by="test")
        saved = (self.data / ku.USERS_FILE).read_bytes()
        for change in (lambda: self.users.rename("Kim", "Kim Lee", by="admin"),
                       lambda: self.users.delete("Kim", by="admin")):
            with self.no_audit(), self.assertRaises(ku.UserError) as ctx:
                change()
            self.assertIn("nothing was changed", str(ctx.exception))
            self.assertEqual((self.data / ku.USERS_FILE).read_bytes(), saved)
        self.users.delete("Kim", by="admin")
        saved = (self.data / ku.USERS_FILE).read_bytes()
        with self.no_audit(), self.assertRaises(ku.UserError):
            self.users.add("Kim", by="admin")
        self.assertEqual((self.data / ku.USERS_FILE).read_bytes(), saved)
        self.assertNotIn("Kim", self.users.names())

    def test_first_change_to_the_seeded_registry_leaves_no_file(self) -> None:
        with self.no_audit(), self.assertRaises(ku.UserError):
            self.users.rename("Jordan", "Jordan B", by="admin")
        self.assertFalse((self.data / ku.USERS_FILE).exists())
        self.assertIn("Jordan", self.users.names())

    def test_correction_is_undone(self) -> None:
        self.users.adjust_total("Jordan", 2, "first", by="admin")
        saved = (self.data / ku.ADJUSTMENTS_FILE).read_bytes()
        with self.no_audit(), self.assertRaises(ku.UserError):
            self.users.adjust_total("Jordan", 5, "second", by="admin")
        self.assertEqual((self.data / ku.ADJUSTMENTS_FILE).read_bytes(), saved)
        self.assertEqual(self.users.totals(THU).row("Jordan").all_time, 2)

    def test_real_audit_file_failure(self) -> None:
        (self.data / ku.AUDIT_FILE).mkdir(parents=True)        # appending to it fails
        with self.assertRaises(ku.UserError):
            self.users.adjust_total("Jordan", 3, "tally", by="admin")
        self.assertFalse((self.data / ku.ADJUSTMENTS_FILE).exists())
        self.assertEqual(self.users.totals(THU).row("Jordan").all_time, 0)


class CategoryTests(Base):
    """People categories (the owner, 2026-12-12): member, guest, special guest (client); not set by default."""

    def test_existing_users_are_not_set_and_the_file_stays_readable(self) -> None:
        self.users.add("Pat Example")              # writes the file the way an older KITT LINK does
        raw = json.loads((self.data / ku.USERS_FILE).read_text())
        self.assertTrue(all("category" not in u for u in raw["users"]))
        self.assertEqual(self.users.category("Pat Example"), ku.NOT_SET)
        self.assertEqual(self.users.totals().row("Pat Example").category, ku.NOT_SET)

    def test_set_category_is_audited_and_only_adds_a_field(self) -> None:
        self.users.add("Pat Example")
        before = json.loads((self.data / ku.USERS_FILE).read_text())
        self.assertEqual(self.users.set_category("pat example", "special guest (client)", by="admin"),
                         ku.SPECIAL_GUEST)
        after = json.loads((self.data / ku.USERS_FILE).read_text())
        self.assertEqual(after["version"], before["version"])
        for old, new in zip(before["users"], after["users"]):
            self.assertEqual({k: v for k, v in new.items() if k != "category"}, old)
        self.assertEqual(self.users.category("Pat Example"), ku.SPECIAL_GUEST)
        rec = self.audit_lines()[-1]
        self.assertEqual((rec["action"], rec["before"]["category"], rec["after"]["category"]),
                         ("set_category", "not set", ku.SPECIAL_GUEST))
        with self.assertRaises(ku.UserError):
            self.users.set_category("Pat Example", ku.SPECIAL_GUEST, by="admin")     # already
        with self.assertRaises(ku.UserError):
            self.users.set_category("Pat Example", "boss", by="admin")
        with self.assertRaises(ku.UserError):
            self.users.set_category("Nobody Here", ku.GUEST, by="admin")
        with self.assertRaises(ku.UserError):
            self.users.set_category("Pat Example", ku.GUEST, by=" ")

    def test_an_unreadable_category_is_not_set(self) -> None:
        self.assertEqual(ku.category_of({"category": "vip"}), ku.NOT_SET)
        self.assertEqual(ku.category_of(None), ku.NOT_SET)
        self.assertEqual(ku.check_category("Client"), ku.SPECIAL_GUEST)
        self.assertEqual(ku.check_category("Our organisation"), ku.MEMBER)
        self.assertEqual(ku.check_category("GUEST"), ku.GUEST)

    def test_add_with_a_category(self) -> None:
        self.users.add("Pat Example", by="admin", audited=True, category=ku.GUEST)
        self.assertEqual(self.users.category("Pat Example"), ku.GUEST)
        self.assertEqual(self.audit_lines()[-1]["after"], {"name": "Pat Example", "category": ku.GUEST})
        self.users.add("Sam Sample")                # ordering or the terminal: not set
        self.assertEqual(self.users.category("Sam Sample"), ku.NOT_SET)

    def test_a_category_survives_rename_and_undelete(self) -> None:
        self.users.add("Pat Example", by="admin", category=ku.MEMBER)
        self.users.rename("Pat Example", "Pat Sample", by="admin")
        self.assertEqual(self.users.category("Pat Sample"), ku.MEMBER)
        self.users.delete("Pat Sample", by="admin")
        self.users.add("pat sample", by="admin")
        self.assertEqual(self.users.category("Pat Sample"), ku.MEMBER)

    def test_organisation_email_is_for_members_only(self) -> None:
        self.users.add("Pat Example", by="admin", category=ku.GUEST)
        with self.assertRaises(ku.UserError):
            self.users.set_email("Pat Example", "pat@example.org", by="admin")
        self.users.set_category("Pat Example", ku.MEMBER, by="admin")
        for bad in ("pat", "pat@example", "pat @example.org", "a@b@example.org"):
            with self.assertRaises(ku.UserError):
                self.users.set_email("Pat Example", bad, by="admin")
        self.assertEqual(self.users.set_email("Pat Example", " pat@example.org ", by="admin"), "pat@example.org")
        self.assertEqual(self.users.email("Pat Example"), "pat@example.org")
        self.assertEqual(self.users.totals().row("Pat Example").email, "pat@example.org")
        self.assertEqual(self.audit_lines()[-1]["action"], "set_email")
        # no longer a member: the email goes, and the audit line keeps what it was
        self.users.set_category("Pat Example", ku.SPECIAL_GUEST, by="admin")
        self.assertEqual(self.users.email("Pat Example"), "")
        raw = json.loads((self.data / ku.USERS_FILE).read_text())
        self.assertNotIn("email", next(u for u in raw["users"] if u["name"] == "Pat Example"))
        self.assertEqual(self.audit_lines()[-1]["before"]["email"], "pat@example.org")

    def test_removing_an_email(self) -> None:
        self.users.add("Pat Example", by="admin", category=ku.MEMBER)
        with self.assertRaises(ku.UserError):
            self.users.set_email("Pat Example", "", by="admin")          # nothing to remove
        self.users.set_email("Pat Example", "pat@example.org", by="admin")
        self.assertEqual(self.users.set_email("Pat Example", "", by="admin"), "")
        self.assertEqual(self.users.email("Pat Example"), "")

    def test_leaderboards_and_totals_by_category(self) -> None:
        self.users.add("Pat Example", by="admin", category=ku.SPECIAL_GUEST)
        self.users.add("Sam Sample", by="admin", category=ku.MEMBER)
        self.order_at("Pat Example", THU, beers=3)
        self.order_at("Sam Sample", THU, beers=1)
        self.order_at("Web Only", THU, beers=2)          # a name on orders that is not saved: not set
        totals = self.users.totals()
        self.assertEqual(totals.leaderboard("all_time", ku.SPECIAL_GUEST), [("Pat Example", 3)])
        self.assertEqual(totals.leaderboard("week", ku.MEMBER), [("Sam Sample", 1)])
        not_set = dict(totals.leaderboard("all_time", ku.NOT_SET))
        self.assertEqual(not_set["Web Only"], 2)
        self.assertNotIn("Pat Example", not_set)
        by = {c: (people, week, all_time) for c, people, week, all_time in totals.by_category()}
        self.assertEqual(by[ku.SPECIAL_GUEST], (1, 3, 3))
        self.assertEqual(by[ku.MEMBER], (1, 1, 1))
        self.assertEqual(by[ku.GUEST], (0, 0, 0))
        self.assertEqual(by[ku.NOT_SET][2], 2)          # seeded users (0 beers) and the web-only name
        self.assertEqual(sum(v[2] for v in by.values()), totals.all_time)


class CliTests(Base):
    def test_add_list_suggest(self) -> None:
        def run(*argv):
            out, err = io.StringIO(), io.StringIO()
            code = ku.main(["--data-dir", str(self.data), *argv], out=out, err=err)
            return code, out.getvalue() + err.getvalue()

        code, text = run("add", "Kim  Lee")
        self.assertEqual((code, text.strip()), (0, "Saved: Kim Lee"))
        self.assertEqual(run("add", "kim lee")[0], 1)
        code, text = run("list")
        self.assertIn("Kim Lee", text)
        code, text = run("suggest", "ki")
        self.assertEqual(text.strip(), "Kim Lee")
        code, text = run("category", "kim lee", "special_guest")
        self.assertEqual((code, text.strip()), (0, "Kim Lee: special guest (client)"))
        self.assertIn("Kim Lee  (special guest (client))", run("list")[1])
        self.assertEqual(run("category", "Kim Lee", "boss")[0], 1)
        self.assertEqual(self.audit_lines()[-1]["action"], "set_category")


if __name__ == "__main__":
    unittest.main()
