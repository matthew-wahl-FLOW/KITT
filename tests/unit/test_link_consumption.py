"""Tests for the Statistics tab's consumption peaks (link_stats.load_consumption): totals and the
busiest hour, day, month and year, for the whole office and per person, in local time. Made-up names,
temporary folders only; no GTK window, no hardware."""

import datetime as dt
import json
import pathlib
import sqlite3
import tempfile
import unittest

from services.orders.storage import OrderStorage
from services.pi_services import kitt_users as ku
from services.pi_services import link_stats as lst


def local(*args) -> dt.datetime:
    return dt.datetime(*args).astimezone()


NOW = local(2026, 12, 11, 17, 30)          # a Friday


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self._tmp.name)
        self.data, self.web = root / "data", root / "web"
        self.data.mkdir()
        self.web.mkdir()
        self.users = ku.Users(self.data, seed_file=root / "none.json", webapp_data=self.web)
        self.users.add("Pat Example", by="admin", category=ku.MEMBER)
        self.users.add("Sam Sample", by="admin", category=ku.GUEST)
        self.users.add("Alex Client", by="admin", category=ku.SPECIAL_GUEST)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def order(self, name: str, when: dt.datetime, beers=None, status: str = "requested", delivered=None) -> None:
        OrderStorage(self.users.db_path)
        metadata = {} if beers is None else {"beers": beers}
        if delivered is not None:
            metadata["delivered_beers"] = delivered
        conn = sqlite3.connect(self.users.db_path)
        with conn:
            conn.execute("INSERT INTO orders (timestamp, user_id, status, metadata) VALUES (?, ?, ?, ?)",
                         (when.astimezone(dt.timezone.utc).isoformat(), name, status, json.dumps(metadata)))
        conn.close()

    def load(self, category=None) -> lst.Consumption:
        return lst.load_consumption(self.data, self.web, now=NOW, category=category)


class PeakTests(Base):
    def test_office_and_person_peaks_with_when(self) -> None:
        self.order("Pat Example", local(2026, 12, 10, 10, 15), 2)
        self.order("Pat Example", local(2026, 12, 10, 10, 40), 3)
        self.order("Pat Example", local(2026, 12, 11, 17, 5), 1)
        self.order("Sam Sample", local(2026, 11, 20, 11, 0), 4)
        c = self.load()
        office = c.office.peaks
        self.assertEqual(c.office.beers, 10)
        self.assertEqual((office[lst.HOUR].start, office[lst.HOUR].beers), (local(2026, 12, 10, 10), 5))
        self.assertEqual((office[lst.DAY].start, office[lst.DAY].beers), (local(2026, 12, 10), 5))
        self.assertEqual((office[lst.MONTH].start, office[lst.MONTH].beers), (local(2026, 12, 1), 6))
        self.assertEqual((office[lst.YEAR].start, office[lst.YEAR].beers), (local(2026, 1, 1), 10))
        self.assertEqual([office[p].current for p in lst.PERIODS], [1, 1, 6, 10])   # this hour, today, ...
        self.assertEqual([(r.name, r.beers) for r in c.people], [("Pat Example", 6), ("Sam Sample", 4)])
        sam = c.people[1].peaks
        self.assertEqual(sam[lst.MONTH].text(lst.MONTH), "4 · Nov 2026")
        self.assertEqual(sam[lst.DAY].current, 0)
        self.assertEqual(office[lst.HOUR].text(lst.HOUR), "5 · 2026-12-10 10:00-11:00")
        self.assertEqual(lst.bucket_label(local(2026, 12, 10), lst.DAY), "Thu 2026-12-10")

    def test_ties_give_the_earliest_and_say_how_many(self) -> None:
        self.order("Pat Example", local(2026, 12, 9, 12, 0), 2)
        self.order("Pat Example", local(2026, 12, 10, 12, 0), 2)
        peak = self.load().office.peaks[lst.DAY]
        self.assertEqual((peak.start, peak.beers, peak.ties), (local(2026, 12, 9), 2, 1))
        self.assertEqual(peak.text(lst.DAY), "2 · Wed 2026-12-09 (+1 tied)")

    def test_a_change_of_utc_offset_never_splits_a_bucket(self) -> None:
        """Buckets go by the local calendar: January and December are one year even if the Pi's UTC
        offset differs between them (daylight time, or a time zone rule change)."""
        self.order("Pat Example", local(2026, 1, 15, 12, 0), 2)
        self.order("Pat Example", local(2026, 7, 15, 12, 0), 1)
        self.order("Pat Example", local(2026, 12, 10, 12, 0), 3)
        peak = self.load().office.peaks[lst.YEAR]
        self.assertEqual((peak.beers, peak.ties, peak.start.replace(tzinfo=None)), (6, 0, dt.datetime(2026, 1, 1)))
        self.assertEqual(peak.start.utcoffset(), local(2026, 1, 1).utcoffset())

    def test_nothing_recorded(self) -> None:
        c = self.load()
        self.assertEqual(c.office.beers, 0)
        self.assertEqual(c.people, [])
        self.assertEqual(lst.consumption_rows(c), [("Whole office", "", "0", "—", "—", "—", "—", "0", "0", "0", "0")])
        self.assertEqual(c.left_out(), "")

    def test_cancelled_orders_count_only_delivered_beers(self) -> None:
        self.order("Pat Example", local(2026, 12, 10, 9, 0), 5, status="cancelled", delivered=2)
        self.order("Pat Example", local(2026, 12, 10, 9, 0), 3, status="cancelled")
        self.assertEqual(self.load().office.beers, 2)

    def test_renamed_and_deleted_users(self) -> None:
        self.order("Pat Example", local(2026, 12, 10, 9, 0), 2)
        self.users.rename("Pat Example", "Pat Sample", by="admin")
        self.order("Pat Sample", local(2026, 12, 10, 9, 30), 1)
        self.order("Sam Sample", local(2026, 12, 10, 9, 45), 4)
        self.users.delete("Sam Sample", by="admin")
        c = self.load()
        self.assertEqual([(r.name, r.beers) for r in c.people], [("Pat Sample", 3)])   # deleted: no row
        self.assertEqual(c.office.beers, 7)                                            # ...but the office counts them
        self.assertEqual(c.office.peaks[lst.HOUR].beers, 7)


class UntimedTests(Base):
    """The web app's beers, its orders without a beer count and corrections are never put in a bucket."""

    def test_untimed_beers_are_said_not_bucketed(self) -> None:
        self.order("Pat Example", local(2026, 12, 10, 9, 0), 2)
        self.order("Sam Sample", local(2026, 12, 10, 9, 0))                 # a web app order: no beers
        (self.web / ku.WEB_ALL_TIME).write_text(json.dumps({"leaderboard": [{"name": "Sam Sample", "count": 40}]}))
        self.users.adjust_total("Pat Example", 4, "paper tally", by="admin")
        c = self.load()
        self.assertEqual(c.office.beers, 2)
        self.assertEqual((c.untimed_web_beers, c.untimed_web_orders, c.corrections, c.corrections_beers),
                         (40, 1, 1, 4))
        text = c.left_out()
        self.assertIn("40 web app beer(s)", text)
        self.assertIn("1 web app order(s)", text)
        self.assertIn("+4 beers", text)

    def test_category_filter_splits_the_untimed_figures_too(self) -> None:
        self.order("Pat Example", local(2026, 12, 10, 9, 0), 2)
        self.order("Alex Client", local(2026, 12, 10, 9, 10), 6)
        self.order("Sam Sample", local(2026, 12, 10, 9, 0))
        (self.web / ku.WEB_ALL_TIME).write_text(json.dumps({"leaderboard": [{"name": "Sam Sample", "count": 3}]}))
        members = self.load(ku.MEMBER)
        self.assertEqual((members.office.beers, [r.name for r in members.people]), (2, ["Pat Example"]))
        self.assertEqual(members.left_out(), "")
        guests = self.load(ku.GUEST)
        self.assertEqual((guests.office.beers, guests.untimed_web_beers, guests.untimed_web_orders), (0, 3, 1))
        clients = self.load(ku.SPECIAL_GUEST)
        self.assertEqual(clients.office.peaks[lst.HOUR].beers, 6)
        rows = lst.consumption_rows(clients)
        self.assertEqual(rows[1][:3], ("Alex Client", "Special guest (client)", "6"))

    def test_reading_creates_no_files(self) -> None:
        before = sorted(p.name for p in self.data.iterdir())
        self.load()
        self.assertEqual(sorted(p.name for p in self.data.iterdir()), before)


if __name__ == "__main__":
    unittest.main()
