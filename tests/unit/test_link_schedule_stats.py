"""Tests for KITT LINK's Schedule and Statistics tabs (link_schedule.py, link_stats.py, and the
GUI's helpers for them). Files only, in a temporary folder; no GTK window, no hardware."""

import datetime as dt
import json
import pathlib
import tempfile
import unittest

from services.pi_services import link_schedule as lsc
from services.pi_services import link_stats as lst

REPO = pathlib.Path(__file__).resolve().parents[2]
NOW = dt.datetime(2026, 12, 10, 9, 30)


class Folder:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.data = self.root / "data"
        self.web = self.root / "web"
        self.proc = self.root / "proc"
        for d in (self.data, self.web, self.proc):
            d.mkdir()

    def process(self, pid: int, *argv: str) -> None:
        (self.proc / str(pid)).mkdir()
        (self.proc / str(pid) / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")

    def close(self) -> None:
        self._tmp.cleanup()


class ScheduleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.f = Folder()

    def tearDown(self) -> None:
        self.f.close()

    def jobs(self):
        return {j.key: j for j in lsc.jobs(NOW, self.f.data, lsc.SKETCH, str(self.f.proc))}

    def test_timed_lap_not_running_shows_default_times(self) -> None:
        job = self.jobs()["lap_timed"]
        self.assertEqual(job.status, lsc.STOPPED)
        self.assertEqual(job.when, "08:00, 12:00, 17:00")
        self.assertEqual(job.next, "today 12:00 (if started)")
        self.assertEqual(job.last, "never")
        self.assertEqual(job.train, "6313")

    def test_timed_lap_running_uses_its_own_times_and_state(self) -> None:
        state = self.f.root / "state.json"
        state.write_text(json.dumps({"last_fired": "2026-12-10T08:00:00"}))
        self.f.process(4242, "python3", "-m", "services.pi_services.lap_scheduler", "serve",
                       "--times", "09:00,18:30", "--state-file", str(state))
        job = self.jobs()["lap_timed"]
        self.assertEqual(job.status, lsc.RUNNING)
        self.assertEqual(job.when, "09:00, 18:30")
        self.assertEqual(job.next, "today 18:30")
        self.assertEqual(job.last, "today 08:00")
        self.assertIn("Mode: dry run (nothing sent)", job.details)

    def test_damaged_state_file_is_a_problem(self) -> None:
        (self.f.data / lsc.STATE_FILE).write_text("{not json")
        job = self.jobs()["lap_timed"]
        self.assertEqual(job.status, lsc.PROBLEM)
        self.assertTrue(job.details[0].startswith("PROBLEM"))

    def test_supervised_laps_from_the_log(self) -> None:
        (self.f.data / lsc.SUPERVISED_LOG).write_text(
            "2026-12-10T04:31:39 layout=test operators=Matthew result=cancelled: power-on not confirmed "
            "csb1_restart_on_open=no\n"
            "garbage line\n"
            "2026-12-10T05:48:46 layout=test operators=A+B checklist=typed result=completed csb1_restart_on_open=no\n")
        job = self.jobs()["lap_supervised"]
        self.assertEqual(job.last, "today 05:48: completed")
        self.assertIn("Runs logged: 2, completed: 1, cancelled or stopped: 1.", job.details)
        self.assertTrue(any("A, B" in d for d in job.details))

    def test_prog_reader_and_placeholder_delivery(self) -> None:
        self.f.process(77, "python3", "-m", "services.pi_services.prog_reader", "--arm-live")
        (self.f.data / lsc.PROG_LOG).write_text("05:56:37 read: loco 6313 is on the programming track\n")
        jobs = self.jobs()
        self.assertEqual(jobs["prog_reader"].status, lsc.RUNNING)
        self.assertIn("6313", jobs["prog_reader"].last)
        self.assertEqual(jobs["delivery"].status, lsc.PLACEHOLDER)

    def test_flashed_sketch_routes_and_automations(self) -> None:
        entries = lsc.sketch_entries(lsc.SKETCH)
        self.assertIn(("ROUTE", 101, "Lap test (6313)", "6313"), entries)
        self.assertIn(("AUTOMATION", 10, "Interlock: main loop", ""), entries)
        self.assertFalse(any(kind == "SEQUENCE" for kind, *_ in entries))
        self.assertEqual(self.jobs()["exrail:ROUTE:101"].status, lsc.ON_CSB1)

    def test_lap_settings_match_the_sketch(self) -> None:
        lap_ms, speed = lsc.read_lap_settings(lsc.SKETCH)
        text = lsc.SKETCH.read_text()
        self.assertIn(f"#define LAP_TIME_MS {lap_ms}", text)
        self.assertIn(f"#define LAP_SPEED {speed}", text)

    def test_next_slot_wraps_to_tomorrow(self) -> None:
        times = lsc.parse_times("08:00,17:00")
        self.assertEqual(lsc.next_slot(dt.datetime(2026, 12, 10, 17, 0), times), dt.datetime(2026, 12, 11, 8, 0))
        with self.assertRaises(ValueError):
            lsc.parse_times("25:00")


class StatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.f = Folder()

    def tearDown(self) -> None:
        self.f.close()

    def board(self, name: str, rows) -> None:
        (self.f.web / name).write_text(json.dumps({"leaderboard": [{"name": n, "count": c} for n, c in rows]}))

    def stats(self):
        return lst.load_stats(self.f.data, self.f.web, lsc.SKETCH)

    def test_nothing_recorded_says_so(self) -> None:
        stats = self.stats()
        self.assertEqual((stats.beers, stats.deliveries), (0, 0))
        self.assertIsNone(stats.volume_l)
        self.assertIsNone(stats.distance_m)
        self.assertIn("not built", stats.distance_note)

    def test_leaderboard_only_estimates_volume_and_says_so(self) -> None:
        self.board("leaderboard_all_time.json", [("Sam", 2), ("Alex", 5), ("Bad", 0)])
        stats = self.stats()
        self.assertEqual(stats.all_time, [("Alex", 5), ("Sam", 2)])
        self.assertEqual(stats.beers, 7)
        self.assertAlmostEqual(stats.volume_l, 7 * lst.BEER_ML / 1000)
        self.assertIn("estimated", stats.volume_note)

    def test_deliveries_give_beers_volume_and_distance(self) -> None:
        self.board("leaderboard_all_time.json", [("Alex", 4)])
        lines = [{"ts": "2026-12-10T17:05:00", "train": "6313", "beers": 2, "volume_ml": 710, "distance_m": 11.6},
                 {"ts": "2026-12-10T17:40:00", "train": "6313", "beers": 1, "distance_m": 11.6},
                 {"ts": "2026-12-10T18:00:00", "train": "7000", "beers": 1}]
        (self.f.data / lst.DELIVERIES).write_text("\n".join(json.dumps(l) for l in lines) + "\nnot json\n")
        stats = self.stats()
        self.assertEqual((stats.beers, stats.deliveries), (4, 3))
        self.assertAlmostEqual(stats.volume_l, (710 + 2 * lst.BEER_ML) / 1000)
        self.assertAlmostEqual(stats.distance_m, 23.2)
        self.assertIn("1 delivery(ies) without a distance", stats.distance_note)
        self.assertEqual(stats.by_train[0][:2], ("6313", 2))
        self.assertEqual(stats.problems, [f"{lst.DELIVERIES}: 1 line(s) could not be read"])

    def kitt_users(self):
        from services.pi_services import kitt_users as ku

        seed = self.f.root / "staff.json"
        seed.write_text(json.dumps({"staff": ["Alex", "Sam", "Kim"]}))
        return ku.Users(self.f.data, seed_file=seed)

    def test_orders_database_and_corrections_give_the_leaderboards(self) -> None:
        users = self.kitt_users()
        users.place_order("alex", 3, by="test")
        users.place_order("Sam", 1, by="test")
        users.place_order("Kim", 2, by="test")
        users.adjust_total("Sam", 4, "paper tally", by="admin")
        users.delete("Kim", by="admin")
        stats = lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=dt.datetime.now().astimezone())
        self.assertEqual(stats.all_time, [("Sam", 5), ("Alex", 3)])
        self.assertEqual(stats.weekly, stats.all_time)          # everything was recorded just now
        self.assertEqual(stats.beers, 10)
        self.assertIn("6 on KITT LINK orders", stats.beers_source)
        self.assertIn("+4 in corrections", stats.beers_source)
        self.assertIn("2 from deleted users", stats.beers_source)
        self.assertAlmostEqual(stats.volume_l, 10 * lst.BEER_ML / 1000)

    def test_leaderboards_list_every_registered_user_with_zero(self) -> None:
        users = self.kitt_users()
        users.add("Pat Example")              # the registry file is written on its first change
        users.place_order("alex", 2, by="test")
        stats = lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=dt.datetime.now().astimezone())
        everyone = [("Alex", 2), ("Kim", 0), ("Pat Example", 0), ("Sam", 0)]
        self.assertEqual(stats.all_time, everyone)
        self.assertEqual(stats.weekly, everyone)
        self.assertEqual(stats.beers, 2)
        self.board("leaderboard_all_time.json", [("Web Only", 1)])     # not saved: listed only with beers
        stats = lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=dt.datetime.now().astimezone())
        self.assertEqual(stats.all_time, [("Alex", 2), ("Web Only", 1), ("Kim", 0), ("Pat Example", 0), ("Sam", 0)])

    def test_leaderboards_filtered_by_people_category(self) -> None:
        from services.pi_services import kitt_users as ku

        users = self.kitt_users()
        users.set_category("Alex", ku.SPECIAL_GUEST, by="admin")
        users.set_category("Sam", ku.MEMBER, by="admin")
        users.place_order("Alex", 2, by="test")
        users.place_order("Sam", 1, by="test")
        now = dt.datetime.now().astimezone()
        stats = lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=now, category=ku.SPECIAL_GUEST)
        self.assertEqual((stats.all_time, stats.weekly), ([("Alex", 2)], [("Alex", 2)]))
        self.assertEqual(stats.beers, 3)                      # the tiles still count everyone
        self.assertEqual(stats.category, ku.SPECIAL_GUEST)
        self.assertEqual(lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=now, category=ku.GUEST).all_time, [])
        self.assertEqual(lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=now,
                                        category=ku.NOT_SET).all_time, [("Kim", 0)])
        by = {c: all_time for c, _people, _week, all_time in stats.by_category}
        self.assertEqual(by, {ku.MEMBER: 1, ku.GUEST: 0, ku.SPECIAL_GUEST: 2, ku.NOT_SET: 0})

    def test_web_app_beers_still_count_once_orders_exist(self) -> None:
        """The web app's /order keeps no quantity: its beers come from its leaderboards, never as 1 per order."""
        from services.orders.api import OrderService

        users = self.kitt_users()
        self.board("leaderboard_all_time.json", [("Alex", 40)])
        self.board("leaderboard_weekly.json", [("Alex", 5)])
        OrderService(db_path=self.f.data / "orders.db").create_order("Alex", {})      # as api.py stores it
        users.place_order("Sam", 3, by="test")
        stats = lst.load_stats(self.f.data, self.f.web, lsc.SKETCH, now=dt.datetime.now().astimezone())
        self.assertEqual(stats.all_time, [("Alex", 40), ("Sam", 3)])
        self.assertEqual(stats.weekly, [("Alex", 5), ("Sam", 3)])
        self.assertEqual(stats.beers, 43)
        self.assertIn("3 on KITT LINK orders", stats.beers_source)
        self.assertIn("40 on the web app's leaderboard", stats.beers_source)
        totals = users.totals()
        self.assertEqual((totals.orders, totals.web_orders, totals.row("Alex").all_time), (1, 1, 0))
        web = ku_users(self.f.data, self.f.root / "staff.json", self.f.web).totals()
        self.assertEqual((web.all_time, web.row("Alex").web, web.row("Alex").web_orders), (43, 40, 1))

    def test_deliveries_still_win_over_orders_for_total_beers(self) -> None:
        users = self.kitt_users()
        users.place_order("Alex", 2, by="test")
        (self.f.data / lst.DELIVERIES).write_text(json.dumps({"ts": "2026-12-10T17:05:00", "train": "6313",
                                                              "beers": 1, "distance_m": 11.6}) + "\n")
        stats = self.stats()
        self.assertEqual(stats.beers, 1)
        self.assertIn("2 ordered (2 on KITT LINK orders)", stats.beers_source)
        self.assertEqual(stats.all_time, [("Alex", 2)])

    def test_reading_stats_creates_no_files(self) -> None:
        self.stats()
        self.assertEqual(list(self.f.data.iterdir()), [])

    def test_damaged_leaderboard_is_a_problem_not_a_crash(self) -> None:
        (self.f.web / "leaderboard_weekly.json").write_text("{")
        self.assertTrue(self.stats().problems)

    def test_the_web_apps_files_are_the_format_read(self) -> None:
        for name in ("leaderboard_weekly.json", "leaderboard_all_time.json"):
            rows, problem = lst.read_leaderboard(lst.WEBAPP_DATA / name)
            self.assertEqual(problem, "")


def ku_users(data, seed, web):
    from services.pi_services import kitt_users as ku

    return ku.Users(data, seed_file=seed, webapp_data=web)


class GuiHelperTests(unittest.TestCase):
    def test_leaderboard_ties_share_a_place(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        rows = gui.leaderboard_rows([("Alex", 14), ("Jordan", 9), ("Sam", 9), ("Kim", 2)])
        self.assertEqual([r[0] for r in rows], ["1", "2", "2", "4"])

    def test_job_markup_escapes_and_marks_placeholders(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        job = lsc.Job("k", "a <b>", "timed", "6313", "x", "y", "z", lsc.PLACEHOLDER, ["PLACEHOLDER: <later>"])
        markup = gui.job_detail_markup(job)
        self.assertIn("a &lt;b&gt;", markup)
        self.assertIn("PLACEHOLDER: &lt;later&gt;", markup)
        tiles = gui.stats_tiles(lst.Stats())
        self.assertEqual([t[0] for t in tiles][:3], ["TOTAL BEERS", "TOTAL VOLUME", "DELIVERY DISTANCE"])


if __name__ == "__main__":
    unittest.main()
