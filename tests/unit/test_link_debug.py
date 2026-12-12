"""Unit tests for KITT LINK's Test & routes tab and MUTE button: the route list and names, the route history, the
supervised-lap launcher and stop, the quick-access pins, the remembered MUTE setting and the request a
running lap receives. No hardware, no GTK window, no real process is signalled.
"""

import ast
import datetime as dt
import json
import os
import pathlib
import signal
import socket
import sys
import tempfile
import unittest

from services.pi_services import kitt_mute as km
from services.pi_services import link_debug as ldb
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm
from services.pi_services import link_monitor_gui as gui
from services.pi_services import link_routes as lro
from services.pi_services import link_schedule as lsc

REPO = pathlib.Path(__file__).resolve().parents[2]
PI = REPO / "services" / "pi_services"
SKETCH = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"

MINI_SKETCH = '''
ALIAS(BLOCK_MAIN_LOOP, 1)
ALIAS(SENSOR_LOOP_EXIT, 40)
TURNOUT(1, 100, 0, "Main loop to staging siding")
// ROUTE(99, "commented out") is not a route
ROUTE(1, "Route: Main loop")
  CLOSE(1)   // THROW(1) in a comment does not count
DONE
ROUTE(101, "Lap test (6313)")
  IFRESERVE(BLOCK_MAIN_LOOP)
    CLOSE(1)
    SENDLOCO(6313, 201)
  ENDIF
DONE
SEQUENCE(201)
  FWD(25)
DONE
AUTOMATION(10, "Interlock: main loop")
  RESERVE(BLOCK_MAIN_LOOP)
  AFTER(SENSOR_LOOP_EXIT)
  FREE(BLOCK_MAIN_LOOP)
DONE
'''


class Tmp(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def write(self, name: str, text: str) -> pathlib.Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


# -- routes ---------------------------------------------------------------------------------------

class RouteCatalogueTests(Tmp):
    def test_sketch_is_read_for_what_each_entry_does(self) -> None:
        routes, problem = lro.read_sketch(self.write("s.ino", MINI_SKETCH))
        self.assertEqual(problem, "")
        self.assertEqual([r.key for r in routes], ["ROUTE:1", "ROUTE:101", "AUTOMATION:10"])  # no SEQUENCE, no comment
        one, lap, auto = routes
        self.assertEqual(one.turnouts, (("turnout 1 (Main loop to staging siding)", "closed"),))
        self.assertEqual((lap.loco, lap.sequence, lap.blocks), (6313, 201, ("main loop (block)",)))
        self.assertEqual(auto.waits_for, ("loop exit (sensor)",))

    def test_names_come_from_the_pi_file_and_titles_stay(self) -> None:
        names = self.write("routes.toml", '[[routes]]\nid = 1\nkind = "ROUTE"\nname = "Line up the main loop"\n'
                                          'pinned = true\n[[routes]]\nid = 7\nname = "Gone"\n')
        routes, problems = lro.load_routes(self.write("s.ino", MINI_SKETCH), names)
        self.assertEqual(problems, [])
        by_key = {r.key: r for r in routes}
        self.assertEqual(by_key["ROUTE:1"].name, "Line up the main loop")
        self.assertEqual(by_key["ROUTE:1"].title, "Route: Main loop")      # what the CSB1 and throttles show
        self.assertTrue(by_key["ROUTE:1"].pinned)
        self.assertEqual(by_key["ROUTE:101"].name, "Lap test (6313)")      # no name: the sketch's title
        self.assertFalse(by_key["ROUTE:7"].in_sketch)
        self.assertEqual(lro.run_rule(by_key["ROUTE:7"])[0], lro.BLOCKED)

    def test_bad_names_file_is_reported_not_fatal(self) -> None:
        names = self.write("routes.toml", '[[routes]]\nid = 1\nkind = "SEQUENCE"\nname = "x"\n')
        routes, problems = lro.load_routes(self.write("s.ino", MINI_SKETCH), names)
        self.assertEqual(len(routes), 3)
        self.assertIn("kind must be ROUTE or AUTOMATION", problems[0])

    def test_run_rules(self) -> None:
        routes, _ = lro.load_routes(self.write("s.ino", MINI_SKETCH), self.dir / "none.toml")
        rules = {r.key: lro.run_rule(r)[0] for r in routes}
        self.assertEqual(rules, {"ROUTE:1": lro.BLOCKED, "ROUTE:101": lro.LAP, "AUTOMATION:10": lro.BLOCKED})
        self.assertIn("IR foul check", lro.run_rule(routes[0])[1])     # turnouts need it, and it is not built

    def test_route_without_turnouts_or_sensors_needs_debug_mode(self) -> None:
        sketch = self.write("s.ino", 'ROUTE(5, "Bell")\n  SENDLOCO(6313, 205)\nDONE\nROUTE(6, "Nothing")\nDONE\n')
        routes, _ = lro.load_routes(sketch, self.dir / "none.toml")
        self.assertEqual([lro.run_rule(r)[0] for r in routes], [lro.NEEDS_DEBUG, lro.NEEDS_DEBUG])

    def test_repo_names_cover_every_entry_in_the_flashed_sketch(self) -> None:
        routes, problems = lro.load_routes()
        self.assertEqual(problems, [])
        self.assertTrue(routes)
        for route in routes:
            self.assertTrue(route.in_sketch, route.key)
            self.assertNotEqual(route.name, route.title, f"{route.key} has no descriptive name in routes.toml")
        self.assertIn("ROUTE:101", [r.key for r in routes if r.pinned])


class RouteHistoryTests(unittest.TestCase):
    def test_start_reply_and_result(self) -> None:
        h = lro.RouteHistory(locos={101: 6313})
        h.update("csb1", "tx", "</ START 101>", 10.0, "lap_scheduler supervised")
        h.update("csb1", "rx", "<l 6313 0 151 3>", 10.4)
        h.update("csb1", "tx", "</START 1>", 20.0, "")
        h.update("csb1", "rx", "<X>", 20.1)
        h.update("csb1", "refused", "</ START 2>", 30.0, "throttle")
        h.update("rfid", "tx", "</ START 3>", 40.0)                  # not the CSB1 link
        self.assertEqual([(r.id, r.result) for r in h.runs],
                         [(101, "started"), (1, "rejected by the CSB1 (<X>)"), (2, "refused by KITT")])
        self.assertEqual(h.last(1).by, "a program")
        self.assertEqual(h.last().id, 2)

    def test_another_command_to_the_loco_spoils_the_start_evidence(self) -> None:
        h = lro.RouteHistory(locos={101: 6313})
        h.update("csb1", "tx", "</ START 101>", 10.0, "lap")
        h.update("csb1", "tx", "<F 6313 8 1>", 10.1, "lap")
        h.update("csb1", "rx", "<l 6313 3 128 256>", 10.2)          # the answer to the mute, not to the START
        self.assertEqual(h.last().result, "sent")
        h.update("csb1", "rx", "<X>", 10.3)
        self.assertEqual(h.last().result, "rejected by the CSB1 (<X>)")

    def test_late_reply_is_not_the_answer(self) -> None:
        h = lro.RouteHistory(locos={101: 6313})
        h.update("csb1", "tx", "</ START 101>", 10.0)
        h.update("csb1", "rx", "<l 6313 0 151 3>", 10.0 + lro.REPLY_WINDOW_S + 1)
        self.assertEqual(h.last().result, "sent")

    def test_monitor_state_feeds_the_history(self) -> None:
        state = lm.MonitorState()
        state.ingest(lm.Event(ts=5.0, link="csb1", dir="tx", line="</ START 101>", prog="lap"))
        self.assertEqual(state.routes.last().id, 101)

    def test_last_run_prefers_the_newer_lap_log(self) -> None:
        now = dt.datetime(2026, 12, 10, 15, 0)
        routes, _ = lro.load_routes()
        run = lro.RouteRun(1, dt.datetime(2026, 12, 10, 14, 0).timestamp(), "throttle", "sent")
        lap = (dt.datetime(2026, 12, 10, 14, 30), "completed")
        self.assertEqual(lro.last_run(run, now, lap), (101, "today 14:30, completed (supervised lap)"))
        self.assertEqual(lro.last_run(run, now), (1, "today 14:00, sent (throttle)"))
        cancelled = (dt.datetime(2026, 12, 10, 14, 30), "cancelled: start not confirmed")
        self.assertEqual(lro.last_run(run, now, cancelled), (1, "today 14:00, sent (throttle)"))   # not a run
        start = lro.RouteRun(101, dt.datetime(2026, 12, 10, 14, 20).timestamp(), "lap_scheduler supervised")
        self.assertEqual(lro.last_run(start, now, cancelled),
                         (101, "today 14:20, cancelled: start not confirmed (supervised lap)"))    # pairs with START
        old_lap = (dt.datetime(2026, 12, 10, 13, 0), "completed")
        self.assertEqual(lro.last_run(run, now, old_lap)[0], 1)                                     # no slack
        text = lro.last_run_text(run, routes, now)
        self.assertTrue(text.startswith("1 · Line up the main loop — today 14:00"), text)
        self.assertEqual(lro.last_run_text(None, routes, now), "none seen")

    def test_route_rows_and_detail(self) -> None:
        routes, _ = lro.load_routes()
        h = lro.RouteHistory(locos={101: 6313})
        when = dt.datetime(2026, 12, 10, 14, 5)
        h.update("csb1", "tx", "</ START 101>", when.timestamp(), "lap")
        rows = {r.key: r for r in gui.route_rows(routes, h, [], dt.datetime(2026, 12, 10, 15, 0))}
        self.assertEqual(rows["ROUTE:101"].last, "today 14:05, sent (lap)")   # the name's colon does not cut it
        self.assertEqual(rows["ROUTE:101"].can, lro.LAP)
        self.assertEqual(rows["ROUTE:2"].last, "never seen")
        h.update("csb1", "tx", "</ START 10>", when.timestamp() + 60, "throttle")
        rows = {r.key: r for r in gui.route_rows(routes, h, [], dt.datetime(2026, 12, 10, 15, 0))}
        self.assertEqual(rows["AUTOMATION:10"].last, "today 14:06, sent (throttle)")   # automations too
        markup = gui.route_detail_markup(next(r for r in routes if r.key == "AUTOMATION:10"), "never seen")
        self.assertIn("BLOCKED", markup)
        self.assertIn("Interlock: main loop", markup)


class LapLogTests(Tmp):
    def test_lap_log_with_and_without_mute_is_read(self) -> None:
        path = self.write("laps.log",
                          "2026-12-09T10:00:00 layout=test operators=Matt checklist=typed result=completed "
                          "csb1_restart_on_open=no\n"
                          "2026-12-10T10:00:00 layout=test operators=Matt checklist=typed mute=Y "
                          "result=cancelled: start not confirmed csb1_restart_on_open=no\n")
        runs = lsc.read_supervised(path)
        self.assertEqual([(r.result, r.mute) for r in runs],
                         [("completed", ""), ("cancelled: start not confirmed", "Y")])


# -- the lap launcher -----------------------------------------------------------------------------

class LapLauncherTests(Tmp):
    def fake_proc(self, procs) -> str:
        root = self.dir / "proc"
        for pid, argv in procs.items():
            (root / str(pid)).mkdir(parents=True)
            (root / str(pid) / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
        (root / "self").mkdir(parents=True, exist_ok=True)
        return str(root)

    def test_lap_argv_is_the_terminal_command(self) -> None:
        self.assertEqual(ldb.lap_argv("/dev/ttyUSB0", python="python3"),
                         ["python3", "-m", "services.pi_services.lap_scheduler", "supervised", "--port", "/dev/ttyUSB0",
                          "--lamp"])
        for bad in ("ttyUSB0", "/dev/tty USB0", "/dev/ttyUSB0\n--checked"):
            with self.assertRaises(ValueError):
                ldb.lap_argv(bad)
        self.assertNotIn("--checked", ldb.lap_argv("/dev/ttyUSB0"))   # the person confirms the checklist
        argv = ldb.lap_argv("/dev/ttyUSB0", pathlib.Path("/data"), python="python3")
        self.assertEqual(argv[7:], ["--mute-state", "/data/mute_state.json", "--log", "/data/supervised_laps.log"])
        self.assertTrue(ldb.is_lap(argv))

    def test_lap_argv_passes_the_loco(self) -> None:
        argv = ldb.lap_argv("/dev/ttyUSB0", pathlib.Path("/data"), python="python3", loco=3176)
        self.assertEqual(argv, ["python3", "-m", "services.pi_services.lap_scheduler", "supervised",
                                "--port", "/dev/ttyUSB0", "--lamp", "--mute-state", "/data/mute_state.json",
                                "--log", "/data/supervised_laps.log", "--loco", "3176"])
        self.assertTrue(ldb.is_lap(argv))
        self.assertEqual(ldb.lap_argv("/dev/ttyUSB0", python="python3", loco=6313)[-2:], ["--loco", "6313"])
        self.assertNotIn("--loco", ldb.lap_argv("/dev/ttyUSB0", python="python3"))   # the lap's default, 6313
        for bad in (0, 10240, -5, True, "3176", "3176 --checked", 3176.0):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ldb.lap_argv("/dev/ttyUSB0", loco=bad)

    def test_selected_loco_is_the_one_the_lap_gets(self) -> None:
        # The owner chose 645: the lap must be started with --loco 645, never switched to 6313.
        for active_id, loco in (("645", 645), ("688", 688), ("3176", 3176), ("6313", 6313), (" 645 ", 645)):
            with self.subTest(active_id=active_id):
                self.assertEqual(ldb.selected_lap_loco(active_id), loco)
                argv = ldb.lap_argv("/dev/ttyUSB0", pathlib.Path("/d"), python="python3",
                                    loco=ldb.selected_lap_loco(active_id))
                self.assertEqual(argv[-2:], ["--loco", str(loco)])
        for active_id in (None, "", "  ", "abc", "0", "10240", "645 --checked"):
            with self.subTest(active_id=active_id), self.assertRaises(ValueError):
                ldb.selected_lap_loco(active_id)          # no choice: no lap (never the default 6313)

    def test_loco_choices_are_the_roster_with_6313_first(self) -> None:
        from services.pi_services import supervised_lap as sl
        self.assertEqual(ldb.LAP_DEFAULT_LOCO, sl.LAP_LOCO)
        roster, problem = llo.load_roster()
        self.assertEqual(problem, "")
        choices = ldb.lap_loco_choices(roster)
        self.assertEqual([c for c, _ in choices], [6313, 3176, 645, 688])
        self.assertEqual(choices[1], (3176, "3176  Kokanee Express 2"))
        self.assertEqual(set(c for c, _ in choices), set(sl.roster_locos()))   # every choice is a lap loco
        self.assertEqual(ldb.lap_loco_choices({645: llo.RosterLoco(645), 6313: llo.RosterLoco(6313)}),
                         [(6313, "6313"), (645, "645")])

    def test_terminal_fallback_quotes_and_keeps_the_window(self) -> None:
        argv = ldb.terminal_argv(["python3", "-m", "x", "--port", "/dev/ttyUSB0"], pathlib.Path("/home/a b/KITT"))
        self.assertEqual(argv[:4], ["lxterminal", "--no-remote", "--title=KITT supervised lap", "-e"])
        self.assertIn("'/home/a b/KITT'", argv[4])
        self.assertIn("read _", argv[4])

    def test_running_laps_finds_only_supervised_laps(self) -> None:
        root = self.fake_proc({
            10: ["python3", "-m", "services.pi_services.lap_scheduler", "supervised", "--port", "/dev/ttyUSB0"],
            11: ["python3", "-m", "services.pi_services.lap_scheduler", "serve"],
            12: ["python3", "-m", "services.pi_services.link_monitor", "--gui"],
            13: ["vim", "lap_scheduler supervised"],
        })
        self.assertEqual(ldb.running_laps(root), [10])

    def test_stop_sends_sigint_only_to_laps(self) -> None:
        root = self.fake_proc({
            10: ["python3", "-m", "services.pi_services.lap_scheduler", "supervised"],
            11: ["python3", "-m", "services.pi_services.lap_scheduler", "serve"],
        })
        sent = []
        self.assertEqual(ldb.stop_laps(root, kill=lambda pid, sig: sent.append((pid, sig))), ([10], []))
        self.assertEqual(sent, [(10, signal.SIGINT)])

    def test_stop_reports_a_lap_it_may_not_signal(self) -> None:
        root = self.fake_proc({10: ["python3", "-m", "services.pi_services.lap_scheduler", "supervised"]})

        def denied(pid, sig):
            raise PermissionError
        sent, failed = ldb.stop_laps(root, kill=denied)
        self.assertEqual(sent, [])
        self.assertEqual(failed[0][0], 10)
        self.assertIn("permission", failed[0][1])

    def test_stop_rechecks_before_signalling(self) -> None:
        root = self.fake_proc({10: ["python3", "-m", "services.pi_services.lap_scheduler", "supervised"]})
        original = ldb._read_argv
        calls = []

        def reread(pid, proc_root):
            calls.append(pid)
            return original(pid, proc_root) if len(calls) == 1 else ["bash"]   # the PID was recycled
        sent = []
        try:
            ldb._read_argv = reread
            self.assertEqual(ldb.stop_laps(root, kill=lambda pid, sig: sent.append(pid)), ([], []))
        finally:
            ldb._read_argv = original
        self.assertEqual(sent, [])

    def test_stop_survives_a_process_that_already_ended(self) -> None:
        root = self.fake_proc({10: ["python3", "-m", "services.pi_services.lap_scheduler", "supervised"]})

        def gone(pid, sig):
            raise ProcessLookupError
        self.assertEqual(ldb.stop_laps(root, kill=gone), ([], []))

    def test_start_check(self) -> None:
        self.assertEqual(ldb.start_check([], True, False, "free"), (True, ""))
        self.assertFalse(ldb.start_check([], True, True, "free")[0])          # demo or replay
        self.assertIn("already running", ldb.start_check([42], True, False, "")[1])
        why = ldb.start_check([], False, False, "/dev/ttyUSB0 held by DecoderPro (java) pid 7")[1]
        self.assertIn("held by DecoderPro", why)


class PinTests(Tmp):
    def test_pins_default_then_follow_the_person(self) -> None:
        path = self.dir / "link_debug.json"
        prefs, problem = ldb.load_prefs(path)
        self.assertEqual((prefs.pinned, problem), (None, ""))
        defaults = ["ROUTE:101", "ROUTE:1"]
        self.assertEqual(ldb.pinned_keys(prefs, defaults), defaults)
        prefs = ldb.toggle_pin(prefs, "ROUTE:1", defaults)
        prefs = ldb.toggle_pin(prefs, "ROUTE:3", defaults)
        ldb.save_prefs(prefs, path)
        again, problem = ldb.load_prefs(path)
        self.assertEqual((again.pinned, problem), (["ROUTE:101", "ROUTE:3"], ""))

    def test_damaged_prefs_are_reported(self) -> None:
        path = self.write("link_debug.json", '{"pinned": "ROUTE:1"}')
        prefs, problem = ldb.load_prefs(path)
        self.assertIsNone(prefs.pinned)
        self.assertIn("pinned", problem)


# -- MUTE -----------------------------------------------------------------------------------------

class MuteStateTests(Tmp):
    def test_no_file_is_sound_on(self) -> None:
        self.assertEqual(km.read_state(self.dir / "m.json"), (km.MuteState(False), ""))

    def test_roundtrip_is_remembered(self) -> None:
        path = self.dir / "sub" / "m.json"
        km.write_state(True, "KITT LINK", path, clock=lambda: 123.0)
        self.assertEqual(km.read_state(path), (km.MuteState(True, "KITT LINK", 123.0), ""))
        self.assertEqual([p.name for p in path.parent.iterdir()], ["m.json"])   # no temporary file left

    def test_damaged_file_is_sound_on_with_a_problem(self) -> None:
        for text in ("{", '{"muted": "yes"}', "[]"):
            state, problem = km.read_state(self.write("m.json", text))
            self.assertFalse(state.muted)
            self.assertTrue(problem)

    def test_reach_uses_only_checked_functions(self) -> None:
        roster, problem = llo.load_roster()
        self.assertEqual(problem, "")
        reach = ldb.mute_reach(roster, seen=[688])
        self.assertEqual(reach.muted_by, {6313: 8})
        self.assertEqual(reach.skipped, [645, 688, 3176])
        self.assertEqual((reach.not_reached, reach.problems), ([], []))

    def test_reach_names_only_what_the_lap_sends(self) -> None:
        from services.pi_services import supervised_lap as sl
        self.assertEqual(ldb.LAP_MUTE, {sl.LAP_LOCO: sl.MUTE_FUNCTION})
        self.assertIn(ldb.mute_command(sl.LAP_LOCO, sl.MUTE_FUNCTION, True), sl.SUPERVISED_COMMANDS)
        self.assertIn(ldb.mute_command(sl.LAP_LOCO, sl.MUTE_FUNCTION, False), sl.SUPERVISED_COMMANDS)
        roster = {6313: llo.RosterLoco(6313, mute=8), 645: llo.RosterLoco(645, mute=8)}
        reach = ldb.mute_reach(roster)
        self.assertEqual((reach.muted_by, reach.not_reached), ({6313: 8}, [645]))   # nothing sends to 645 yet
        reach = ldb.mute_reach({6313: llo.RosterLoco(6313, mute=7)})
        self.assertEqual(reach.muted_by, {})
        self.assertIn("F7", reach.problems[0])
        self.assertEqual(ldb.mute_command(6313, 8, True), "<F 6313 8 1>")

    def test_roster_mute_must_be_a_function_number(self) -> None:
        for bad in ("true", "69", '"8"'):
            path = self.write("roster.toml", f"[[locos]]\nid = 6313\nmute = {bad}\n")
            _, problem = llo.load_roster(path)
            self.assertIn("mute", problem)

    def test_mute_line_says_where_it_went(self) -> None:
        reach = ldb.MuteReach({6313: 8}, not_reached=[645], skipped=[3176])
        line, tip = gui.mute_markup(True, reach, [42], (True, True), None)
        self.assertIn("not reached yet: 645", line)
        self.assertIn("sent to the running lap", line)
        self.assertIn("3176", line)
        self.assertIn("Skipped", tip)
        line, _ = gui.mute_markup(True, reach, [], None, None)
        self.assertIn("next supervised lap applies it", line)
        line, _ = gui.mute_markup(False, reach, [42], (True, False), None)
        self.assertIn("not listening", line)
        line, _ = gui.mute_markup(True, ldb.MuteReach({}, skipped=[3176]), [], None, None)
        self.assertIn("no loco", line)

    def test_last_mute_command_seen(self) -> None:
        state = lm.MonitorState()
        reach = ldb.MuteReach({6313: 8})
        state.ingest(lm.Event(ts=1.0, link="csb1", dir="tx", line="<F 6313 2 1>", prog="lap"))
        self.assertIsNone(gui.last_mute_command(state, reach))
        state.ingest(lm.Event(ts=2.0, link="csb1", dir="tx", line="<F 6313 8 1>", prog="lap"))
        self.assertEqual(gui.last_mute_command(state, reach).line, "<F 6313 8 1>")


class MuteRequestTests(Tmp):
    def path(self) -> str:
        return str(self.dir / "lap.sock")

    def test_request_roundtrip(self) -> None:
        listener = km.ControlListener(self.path())
        listener.open()
        self.addCleanup(listener.close)
        self.assertIsNone(listener.poll())
        self.assertTrue(km.send_request(True, path=self.path()))
        self.assertTrue(km.send_request(False, path=self.path()))
        self.assertIs(listener.poll(), False)           # the newest request wins
        self.assertIsNone(listener.poll())

    def test_only_mute_on_or_off_is_read(self) -> None:
        for data in (b"junk", b'{"mute": "yes"}', b'{"speed": 50}', b"[]", b"x" * 2000,
                     json.dumps({"mute": True, "cmd": "<0>"}).encode()):
            expected = True if data.startswith(b'{"mute": true') else None
            self.assertEqual(km.decode_request(data), expected, data[:40])

    def test_junk_datagrams_are_dropped(self) -> None:
        listener = km.ControlListener(self.path())
        listener.open()
        self.addCleanup(listener.close)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.sendto(b'{"power": 1}', self.path())
        sock.close()
        self.assertIsNone(listener.poll())

    def test_no_lap_listening(self) -> None:
        self.assertFalse(km.send_request(True, path=self.path()))

    def test_second_lap_cannot_listen_and_stale_socket_is_replaced(self) -> None:
        first = km.ControlListener(self.path())
        first.open()
        with self.assertRaises(km.ControlError):
            km.ControlListener(self.path()).open()
        first._sock.close()                              # a lap that died without closing: the file stays
        first._sock = None
        self.assertTrue(os.path.exists(self.path()))
        second = km.ControlListener(self.path())
        second.open()
        self.addCleanup(second.close)
        self.assertTrue(km.send_request(True, path=self.path()))
        self.assertIs(second.poll(), True)

    def test_close_removes_the_socket(self) -> None:
        listener = km.ControlListener(self.path())
        listener.open()
        listener.close()
        self.assertFalse(os.path.exists(self.path()))

    def test_socket_path_follows_the_runtime_dir(self) -> None:
        old = dict(os.environ)
        try:
            os.environ.pop(km.SOCKET_ENV, None)
            os.environ["XDG_RUNTIME_DIR"] = "/run/user/1000"
            self.assertEqual(km.control_socket_path(), "/run/user/1000/kitt-lap-control.sock")
            os.environ[km.SOCKET_ENV] = "/tmp/x.sock"
            self.assertEqual(km.control_socket_path(), "/tmp/x.sock")
        finally:
            os.environ.clear()
            os.environ.update(old)


# -- what KITT LINK may start or signal -----------------------------------------------------------

class LaunchSafetyTests(unittest.TestCase):
    """KITT LINK reaches other programs in exactly these places; anything new here needs the owner's say-so.
    Every module the viewer is built from is checked (test_link_monitor.VIEWER_MODULES)."""

    # Names that start a program wherever they come from; plus subprocess's generic ones, matched qualified.
    QUALIFIED = {"subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
                 "subprocess.getoutput", "subprocess.getstatusoutput"}
    STARTERS = {"Popen", "system", "popen", "execv", "execve", "execvp", "execvpe", "execl", "execlp", "spawnv", "spawnvp", "spawnl",
                "posix_spawn", "posix_spawnp", "fork", "forkpty", "spawn_async", "spawn_sync",
                "spawn_command_line_async", "spawn_command_line_sync", "spawn_with_pipes"}
    SIGNALLERS = {"kill", "killpg", "pthread_kill", "pidfd_send_signal", "send_signal", "terminate"}
    ALLOWED_STARTS = {("link_monitor_gui.py", "open_throttle", "subprocess.Popen"),
                      ("link_monitor_gui.py", "start_lap", "subprocess.Popen"),
                      ("link_monitor_gui.py", "start_lap", "terminal.spawn_async")}
    ALLOWED_SIGNALS = {("link_debug.py", "stop_laps", "kill")}
    PROCESS_MODULES = {"subprocess", "multiprocessing", "pty", "asyncio.subprocess"}

    @staticmethod
    def modules():
        from tests.unit.test_link_monitor import VIEWER_MODULES
        return VIEWER_MODULES

    def calls(self, name: str):
        """(innermost enclosing function, called name, call node) for every call in the module."""
        found = []

        def visit(node, fn):
            for child in ast.iter_child_nodes(node):
                inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
                if isinstance(child, ast.Call):
                    found.append((inner, ast.unparse(child.func), child))
                visit(child, inner)
        visit(ast.parse((PI / name).read_text()), "<module>")
        return found

    @staticmethod
    def last_name(func: str) -> str:
        return func.rsplit(".", 1)[-1]

    def test_new_modules_are_in_the_viewer_checks(self) -> None:
        for name in ("link_routes.py", "link_debug.py", "kitt_mute.py", "link_monitor_gui.py", "link_monitor.py"):
            self.assertIn(name, self.modules())

    def test_process_starts_are_the_lap_and_the_throttle_only(self) -> None:
        starts = {(name, fn, func) for name in self.modules() for fn, func, _ in self.calls(name)
                  if self.last_name(func) in self.STARTERS or func in self.QUALIFIED}
        self.assertEqual(starts, self.ALLOWED_STARTS)

    def test_signals_are_sigint_from_stop_laps_only(self) -> None:
        signals = {(name, fn, func) for name in self.modules() for fn, func, _ in self.calls(name)
                   if self.last_name(func) in self.SIGNALLERS}
        self.assertEqual(signals, self.ALLOWED_SIGNALS)
        for fn, func, node in self.calls("link_debug.py"):
            if fn == "stop_laps" and func == "kill":
                self.assertEqual(ast.unparse(node.args[1]), "signal.SIGINT")

    def test_no_aliased_process_or_signal_imports(self) -> None:
        for name in self.modules():
            for node in ast.walk(ast.parse((PI / name).read_text())):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name in self.PROCESS_MODULES:
                            self.assertIsNone(alias.asname, f"{name}: import {alias.name} as {alias.asname}")
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if node.module in self.PROCESS_MODULES or node.module in ("os", "signal"):
                            self.assertNotIn(alias.name, self.STARTERS | self.SIGNALLERS
                                             | {q.rsplit(".", 1)[1] for q in self.QUALIFIED},
                                             f"{name}: from {node.module} import {alias.name}")
                if isinstance(node, ast.Call) and ast.unparse(node.func) in ("__import__", "importlib.import_module"):
                    self.assertNotIn("subprocess", ast.unparse(node), name)

    def start_lap(self) -> ast.FunctionDef:
        tree = ast.parse((PI / "link_monitor_gui.py").read_text())
        return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "start_lap")

    def gui_function(self, name: str) -> ast.FunctionDef:
        tree = ast.parse((PI / "link_monitor_gui.py").read_text())
        return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)

    def test_the_lap_is_started_with_the_one_fixed_command(self) -> None:
        fn = self.start_lap()
        assigns = [n for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))
                   and "argv" in ast.unparse(n.targets[0] if isinstance(n, ast.Assign) else n.target)]
        self.assertEqual([ast.unparse(a) for a in assigns],
                         ["argv = ldb.lap_argv(ports['csb1'], pathlib.Path(args.data_dir), loco=loco)"])
        locos = [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Assign)
                 and ast.unparse(n.targets[0]) == "loco"]
        self.assertEqual(locos, ["loco = lap_loco()"])
        self.assertEqual(ast.unparse(self.gui_function("lap_loco").body[-1]),
                         "return ldb.selected_lap_loco(lap_loco_combo.get_active_id())")
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                func = ast.unparse(node.func)
                if func == "terminal.spawn_async":
                    self.assertEqual(ast.unparse(node.args[2]), "argv")
                elif func == "subprocess.Popen":
                    self.assertEqual(ast.unparse(node.args[0]), "ldb.terminal_argv(argv)")

    def test_run_this_route_is_the_start_button_with_the_selected_loco(self) -> None:
        # The bug: "Run this route" set the selector to 6313 before starting, so a 645 lap ran 6313.
        fn = self.gui_function("run_selected")
        calls = [ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)]
        self.assertIn("start_lap", calls)
        self.assertEqual([ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Call)
                          and ast.unparse(n.func) == "start_lap"], ["start_lap(None)"])
        self.assertNotIn("lap_loco_combo", ast.unparse(fn))       # it never touches the Loco selector
        self.assertNotIn("LAP_DEFAULT_LOCO", ast.unparse(fn))

    def test_the_loco_selector_is_set_only_when_the_tab_is_built(self) -> None:
        # Refreshes, roster reloads and buttons never change the person's choice: the only call that sets the
        # selector is the one that builds it, outside every nested function (callbacks, refresh, reloads).
        tree = ast.parse((PI / "link_monitor_gui.py").read_text())
        setters = ("set_active_id", "set_active", "remove_all", "remove", "append", "insert", "prepend")
        found = []

        def visit(node, inside):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef):
                    visit(child, inside + [child.name])
                    continue
                if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                        and ast.unparse(child.func.value) == "lap_loco_combo" and child.func.attr in setters):
                    found.append((child.func.attr, len(inside)))
                visit(child, inside)
        visit(tree, [])
        self.assertTrue(found)
        depth = {d for _, d in found}
        self.assertEqual(len(depth), 1, found)                  # all at the same level: the tab's builder
        self.assertEqual(sorted(a for a, _ in found), ["append", "set_active", "set_active_id"])

    def test_lap_argv_is_fixed(self) -> None:
        argv = ldb.lap_argv("/dev/ttyUSB0", pathlib.Path("/d"), python="python3")
        self.assertEqual(argv, ["python3", "-m", "services.pi_services.lap_scheduler", "supervised",
                                "--port", "/dev/ttyUSB0", "--lamp", "--mute-state", "/d/mute_state.json",
                                "--log", "/d/supervised_laps.log"])


class NoDeviceAtRuntimeTests(Tmp):
    """The new viewer code paths, run with every way of opening a file watched: none touches /dev."""

    def test_new_viewer_code_opens_no_device(self) -> None:
        import builtins
        import io
        from unittest import mock
        opened = []
        real_open, real_os_open = builtins.open, os.open

        def watch(path, *a, **k):
            opened.append(str(path))
            self.assertFalse(str(path).startswith("/dev"), path)
            return real_open(path, *a, **k)

        def watch_os(path, *a, **k):
            opened.append(str(path))
            self.assertFalse(str(path).startswith("/dev"), path)
            return real_os_open(path, *a, **k)

        with mock.patch.object(builtins, "open", watch), mock.patch.object(io, "open", watch), \
                mock.patch.object(os, "open", watch_os):
            lro.load_routes()
            km.write_state(True, "test", self.dir / "m.json")
            km.read_state(self.dir / "m.json")
            ldb.save_prefs(ldb.Prefs(["ROUTE:1"]), self.dir / "p.json")
            ldb.load_prefs(self.dir / "p.json")
            ldb.running_laps()
            ldb.mute_reach(llo.load_roster()[0])
            listener = km.ControlListener(str(self.dir / "c.sock"))
            listener.open()
            km.send_request(True, path=str(self.dir / "c.sock"))
            listener.poll()
            listener.close()
        self.assertTrue(opened)


if __name__ == "__main__":
    unittest.main()
