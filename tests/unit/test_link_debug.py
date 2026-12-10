"""Unit tests for KITT LINK's Debug tab and MUTE button: the route list and names, the route history, the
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
                         ["python3", "-m", "services.pi_services.lap_scheduler", "supervised", "--port", "/dev/ttyUSB0"])
        for bad in ("ttyUSB0", "/dev/tty USB0", "/dev/ttyUSB0\n--checked"):
            with self.assertRaises(ValueError):
                ldb.lap_argv(bad)
        self.assertNotIn("--checked", ldb.lap_argv("/dev/ttyUSB0"))   # the person confirms the checklist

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
        self.assertEqual(ldb.stop_laps(root, kill=lambda pid, sig: sent.append((pid, sig))), [10])
        self.assertEqual(sent, [(10, signal.SIGINT)])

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
            self.assertEqual(ldb.stop_laps(root, kill=lambda pid, sig: sent.append(pid)), [])
        finally:
            ldb._read_argv = original
        self.assertEqual(sent, [])

    def test_stop_survives_a_process_that_already_ended(self) -> None:
        root = self.fake_proc({10: ["python3", "-m", "services.pi_services.lap_scheduler", "supervised"]})

        def gone(pid, sig):
            raise ProcessLookupError
        self.assertEqual(ldb.stop_laps(root, kill=gone), [])

    def test_start_check(self) -> None:
        self.assertEqual(ldb.start_check([], True, False, "free"), (True, ""))
        self.assertFalse(ldb.start_check([], True, True, "free")[0])          # demo or replay
        self.assertIn("already running", ldb.start_check([42], True, False, "")[1])
        why = ldb.start_check([], False, False, "/dev/ttyUSB0 held by java (JMRI) pid 7")[1]
        self.assertIn("held by java", why)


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
        self.assertEqual(reach.skipped, [688, 6303])
        self.assertEqual(ldb.mute_command(6313, 8, True), "<F 6313 8 1>")

    def test_roster_mute_must_be_a_function_number(self) -> None:
        for bad in ("true", "69", '"8"'):
            path = self.write("roster.toml", f"[[locos]]\nid = 6313\nmute = {bad}\n")
            _, problem = llo.load_roster(path)
            self.assertIn("mute", problem)

    def test_mute_line_says_where_it_went(self) -> None:
        reach = ldb.MuteReach({6313: 8}, [6303])
        line, tip = gui.mute_markup(True, reach, [42], (True, True), None)
        self.assertIn("sent to the running lap", line)
        self.assertIn("6303", line)
        self.assertIn("Skipped", tip)
        line, _ = gui.mute_markup(True, reach, [], None, None)
        self.assertIn("next supervised lap applies it", line)
        line, _ = gui.mute_markup(False, reach, [42], (True, False), None)
        self.assertIn("not listening", line)
        line, _ = gui.mute_markup(True, ldb.MuteReach({}, [6303]), [], None, None)
        self.assertIn("no loco", line)

    def test_last_mute_command_seen(self) -> None:
        state = lm.MonitorState()
        reach = ldb.MuteReach({6313: 8}, [])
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
    """KITT LINK reaches other programs in exactly these places; anything new here needs the owner's say-so."""

    STARTERS = {"subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_call",
                "subprocess.check_output", "os.system", "os.popen", "os.execv", "os.execvp", "os.execvpe",
                "os.spawnv", "os.spawnvp", "os.posix_spawn", "os.posix_spawnp", "os.fork"}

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

    def test_process_starts_are_the_lap_and_the_throttle_only(self) -> None:
        starts = sorted((fn, func) for fn, func, _ in self.calls("link_monitor_gui.py")
                        if func in self.STARTERS or func.endswith(".spawn_async") or func.endswith("spawn_sync"))
        self.assertEqual(starts, [("open_throttle", "subprocess.Popen"), ("start_lap", "subprocess.Popen"),
                                  ("start_lap", "terminal.spawn_async")])
        for fn, func, node in self.calls("link_monitor_gui.py"):
            if fn == "start_lap" and func in ("subprocess.Popen", "terminal.spawn_async"):
                text = ast.unparse(node)
                self.assertIn("argv", text)     # argv comes from ldb.lap_argv, the one fixed command

    def test_only_sigint_and_only_in_stop_laps(self) -> None:
        for name in ("link_monitor_gui.py", "link_debug.py", "kitt_mute.py", "link_routes.py"):
            for fn, func, node in self.calls(name):
                self.assertNotIn(func, self.STARTERS - {"subprocess.Popen"}, f"{name}:{fn}")
                if func in ("os.kill", "os.killpg", "kill", "signal.pthread_kill"):
                    self.assertEqual((name, fn), ("link_debug.py", "stop_laps"))
                    self.assertIn("SIGINT", ast.unparse(node))
        self.assertIn("os.kill", (PI / "link_debug.py").read_text())


if __name__ == "__main__":
    unittest.main()
