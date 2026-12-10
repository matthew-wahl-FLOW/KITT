"""Unit tests for the lap scheduler and the lap test in the EX-RAIL sketch.

No hardware, no network, no real serial port. Dispatcher runs use DryRunTransport. The live path is
tested only for refusal, with a port path that does not exist, so an attempted open would fail loudly.
"""

import contextlib
import datetime as dt
import io
import logging
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

from services.pi_services import dispatch_map as dm
from services.pi_services import dispatcher as dp
from services.pi_services import lap_scheduler as ls
from services.pi_services import supervised_lap as sl

REPO = pathlib.Path(__file__).resolve().parents[2]
SKETCH = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"
EXAMPLE_MAP = REPO / "services" / "dispatch" / "map.example.toml"

QUIET = logging.getLogger("kitt.test.lap")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False
# main() calls logging.basicConfig; a root handler makes that a no-op so tests stay quiet.
if not logging.getLogger().handlers:
    logging.getLogger().addHandler(logging.NullHandler())

TIMES = ls.parse_times(ls.DEFAULT_TIMES)


def at(hh: int, mm: int, ss: int = 0, day: int = 8) -> dt.datetime:
    return dt.datetime(2026, 12, day, hh, mm, ss)


class FakeClock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def sketch_code() -> str:
    text = SKETCH.read_text(encoding="utf-8")
    return "\n".join(line.split("//", 1)[0] for line in text.splitlines())


def body_of(header_regex: str) -> str:
    match = re.search(header_regex + r"(.*?)^DONE\b", sketch_code(), re.MULTILINE | re.DOTALL)
    assert match is not None, f"no body for {header_regex}"
    return match.group(1)


def steps(body: str):
    return re.findall(r"[A-Z]+\([^)]*\)|\b(?:STOP|ENDIF)\b", body)


class ParseTimesTests(unittest.TestCase):
    def test_default_times_sorted(self) -> None:
        self.assertEqual(TIMES, (dt.time(8, 0), dt.time(12, 0), dt.time(17, 0)))

    def test_string_spec_is_sorted(self) -> None:
        self.assertEqual(ls.parse_times("17:00, 08:00"), (dt.time(8, 0), dt.time(17, 0)))

    def test_bad_specs_refused(self) -> None:
        for spec in ["8:00", "24:00", "12:60", "", "noon", "12:00,12:00", "12:00:00", "08:00,"]:
            with self.subTest(spec=spec), self.assertRaises(ls.ScheduleError):
                ls.parse_times(spec)

    def test_grace_checks(self) -> None:
        for bad in [0, -1, float("nan"), float("inf"), 1e300, ls.MAX_GRACE_S + 1]:
            with self.subTest(grace=bad), self.assertRaises(ls.ScheduleError):
                ls.check_grace(bad)
        ls.check_grace(120, TIMES)
        self.assertEqual(ls.min_gap_s(ls.parse_times("23:58,00:01")), 180.0)  # gap wraps past midnight
        with self.assertRaises(ls.ScheduleError):
            ls.check_grace(180, ls.parse_times("23:58,00:01"))


class SlotTests(unittest.TestCase):
    def test_next_slot(self) -> None:
        self.assertEqual(ls.next_slot(at(7, 0), TIMES), at(8, 0))
        self.assertEqual(ls.next_slot(at(8, 0), TIMES), at(12, 0))  # strictly after now
        self.assertEqual(ls.next_slot(at(13, 0), TIMES), at(17, 0))
        self.assertEqual(ls.next_slot(at(18, 0), TIMES), at(8, 0, day=9))

    def test_due_from_slot_until_grace(self) -> None:
        self.assertIsNone(ls.due_slot(at(7, 59, 59), TIMES, None, 120))
        self.assertEqual(ls.due_slot(at(8, 0), TIMES, None, 120), at(8, 0))
        self.assertEqual(ls.due_slot(at(8, 2), TIMES, None, 120), at(8, 0))
        self.assertIsNone(ls.due_slot(at(8, 2, 1), TIMES, None, 120))

    def test_slot_already_run_is_not_due(self) -> None:
        self.assertIsNone(ls.due_slot(at(8, 1), TIMES, at(8, 0), 120))
        self.assertEqual(ls.due_slot(at(12, 0, 5), TIMES, at(8, 0), 120), at(12, 0))

    def test_upcoming_reports_a_due_slot(self) -> None:
        self.assertEqual(ls.upcoming(at(8, 1), TIMES, None, 120), (at(8, 0), True))
        self.assertEqual(ls.upcoming(at(8, 1), TIMES, at(8, 0), 120), (at(12, 0), False))

    def test_grace_crosses_midnight(self) -> None:
        late = ls.parse_times("23:59")
        self.assertEqual(ls.due_slot(at(0, 0, 30, day=9), late, None, 120), at(23, 59))

    def test_missed_slots_only_after_since(self) -> None:
        missed = ls.missed_slots(at(12, 10), TIMES, None, 120, since=at(9, 0))
        self.assertEqual(missed, [at(12, 0)])  # 08:00 was before `since`


class SchedulerTests(unittest.TestCase):
    def make(self, **kw):
        self.calls = []
        kw.setdefault("save", lambda slot: self.calls.append(("save", slot)))
        kw.setdefault("started", at(7, 0))

        def trigger(slot):
            self.calls.append(("trigger", slot))
            return len(self.calls)

        return ls.LapScheduler(TIMES, kw.pop("trigger", trigger), logger=QUIET, **kw)

    def test_fires_once_per_slot_and_saves_first(self) -> None:
        s = self.make()
        self.assertIsNone(s.tick(at(7, 59)))
        self.assertEqual(s.tick(at(8, 0, 1)), at(8, 0))
        self.assertIsNone(s.tick(at(8, 0, 2)))
        self.assertIsNone(s.tick(at(8, 1)))
        self.assertEqual(self.calls, [("save", at(8, 0)), ("trigger", at(8, 0))])

    def test_restart_with_state_does_not_repeat(self) -> None:
        s = self.make(last_fired=at(8, 0), started=at(8, 0, 30))
        self.assertIsNone(s.tick(at(8, 0, 31)))
        self.assertEqual(self.calls, [])

    def test_late_slot_is_skipped_not_run_late(self) -> None:
        s = self.make(started=at(7, 0))
        with self.assertLogs(QUIET, "WARNING") as logs:
            self.assertIsNone(s.tick(at(8, 5)))
            self.assertIsNone(s.tick(at(8, 6)))  # logged once only
        self.assertEqual(len(logs.records), 1)
        self.assertIn("skipped", logs.output[0])
        self.assertEqual(self.calls, [])

    def test_slots_missed_while_down_are_logged(self) -> None:
        # Ran 08:00, then the Pi was off until 13:00: the 12:00 lap must be reported as skipped.
        s = self.make(last_fired=at(8, 0), started=at(13, 0))
        with self.assertLogs(QUIET, "WARNING") as logs:
            self.assertIsNone(s.tick(at(13, 0)))
        self.assertTrue(any("12:00" in line and "skipped" in line for line in logs.output))

    def test_clock_behind_state_is_warned(self) -> None:
        s = self.make(last_fired=at(12, 0), started=at(11, 0))
        with self.assertLogs(QUIET, "WARNING") as logs:
            s.tick(at(11, 0))
        self.assertTrue(any("earlier than the last recorded lap" in line for line in logs.output))

    def test_save_failure_skips_the_lap(self) -> None:
        def bad_save(slot):
            raise OSError("disk full")

        s = self.make(save=bad_save)
        with self.assertLogs(QUIET, "ERROR"):
            self.assertIsNone(s.tick(at(8, 0)))
        self.assertIsNone(s.tick(at(8, 0, 5)))  # not retried every tick
        self.assertEqual(self.calls, [])

    def test_unsynced_clock_waits_then_runs_within_grace(self) -> None:
        synced = [False]
        s = self.make(require_sync=True, synced=lambda: synced[0])
        with self.assertLogs(QUIET, "WARNING"):
            self.assertIsNone(s.tick(at(8, 0)))
        self.assertEqual(self.calls, [])
        synced[0] = True
        self.assertEqual(s.tick(at(8, 1)), at(8, 0))

    def test_unsynced_clock_ignored_when_not_required(self) -> None:
        s = self.make(require_sync=False, synced=lambda: False)
        self.assertEqual(s.tick(at(8, 0)), at(8, 0))

    def test_dispatcher_refusal_is_logged_and_slot_consumed(self) -> None:
        def refuse(slot):
            raise dp.DispatchError("refused:unknown_target")

        s = self.make(trigger=refuse)
        with self.assertLogs(QUIET, "ERROR"):
            self.assertIsNone(s.tick(at(8, 0)))
        self.assertEqual(s.last_fired, at(8, 0))
        self.assertIsNone(s.tick(at(8, 0, 5)))


class StateFileTests(unittest.TestCase):
    def test_round_trip_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sub" / "state.json"
            self.assertIsNone(ls.load_last_fired(path))
            ls.save_last_fired(path, at(12, 0))
            self.assertEqual(ls.load_last_fired(path), at(12, 0))
            self.assertEqual([p.name for p in path.parent.iterdir()], ["state.json"])  # no temp file left

    def test_damaged_file_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "state.json"
            for text in ["", "{", '{"other": 1}', '{"last_fired": "noon"}', "[]",
                         '{"last_fired": "2026-12-08T12:00:00+00:00"}']:
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(ls.ScheduleError):
                    ls.load_last_fired(path)


class SketchTests(unittest.TestCase):
    """Static checks on the EX-RAIL lap test. They do not prove it compiles or runs on the CSB1."""

    def setUp(self) -> None:
        self.seq = body_of(r"^SEQUENCE\(201\)")
        self.s = steps(self.seq)

    def test_lap_settings_read_from_sketch(self) -> None:
        self.assertEqual(ls.read_lap_settings(SKETCH), (45000, 25))

    def test_route_101_takes_block_without_waiting(self) -> None:
        route = steps(body_of(r'^ROUTE\(101, "[^"]*"\)'))
        self.assertEqual(route, ["IFRESERVE(BLOCK_MAIN_LOOP)", "CLOSE(1)", "CLOSE(2)", "SENDLOCO(6313, 201)", "ENDIF"])
        manifest = dm.load_sketch_manifest(SKETCH)
        self.assertEqual(manifest.routes[101], frozenset({"BLOCK_MAIN_LOOP"}))

    def test_sequence_never_waits_for_the_block(self) -> None:
        self.assertNotIn("RESERVE(BLOCK_MAIN_LOOP)", self.s)  # would deadlock on the route's own IFRESERVE
        self.assertEqual(self.s[-1], "FREE(BLOCK_MAIN_LOOP)")

    def test_sequence_has_no_other_definition_inside(self) -> None:
        self.assertNotRegex(self.seq, r"\b(ROUTE|AUTOMATION|SEQUENCE)\(\s*\d+\s*,?")
        self.assertNotIn(";", self.seq)

    def test_no_one_argument_route_calls(self) -> None:
        # ROUTE takes an id and a description; ROUTE(1) inside a body does not compile.
        self.assertEqual(re.findall(r"\bROUTE\(\s*\d+\s*\)", sketch_code()), [])

    def test_sequence_order(self) -> None:
        s = self.s
        self.assertEqual(s[:2], ["FON(0)", "FON(1)"])
        self.assertFalse([x for x in s if x.startswith(("SETLOCO", "CLOSE", "THROW"))],
                         "a bare START 201 must not select a loco or move turnouts")
        self.assertEqual(s.count("FON(2)"), 6)
        self.assertEqual(s.count("FOFF(2)"), 6)
        for name in ["FON(0)", "FON(1)", "FWD(LAP_SPEED)", "DELAY(LAP_TIME_MS)", "STOP", "FOFF(1)", "FOFF(0)"]:
            self.assertIn(name, s)
        self.assertLess(s.index("FON(1)"), s.index("FON(2)"))
        horn_on = [i for i, x in enumerate(s) if x == "FON(2)"]
        horn_off = [i for i, x in enumerate(s) if x == "FOFF(2)"]
        # Three blasts before moving, three after the stop and its settle wait, before bell and lights off.
        self.assertTrue(all(i < s.index("FWD(LAP_SPEED)") for i in horn_on[:3] + horn_off[:3]))
        self.assertTrue(all(s.index("STOP") + 1 < i < s.index("FOFF(1)") for i in horn_on[3:] + horn_off[3:]))
        for on, off in zip(horn_on, horn_off):
            self.assertEqual(s[on + 1:off + 1], ["DELAY(HORN_ON_MS)", "FOFF(2)"])
        self.assertEqual(s.index("DELAY(LAP_TIME_MS)"), s.index("FWD(LAP_SPEED)") + 1)
        self.assertEqual(s.index("STOP"), s.index("DELAY(LAP_TIME_MS)") + 1)
        self.assertLess(s.index("STOP"), s.index("FOFF(1)"))

    def test_momentum_set_before_moving_and_reset_after_the_stop(self) -> None:
        s = self.s
        self.assertEqual(s.index("MOMENTUM(ACCEL_MS, LAP_DECEL_MS)"), s.index("FWD(LAP_SPEED)") - 1)
        stop = s.index("STOP")
        self.assertTrue(s[stop + 1].startswith("DELAY("))
        self.assertEqual(s[stop + 2], "MOMENTUM(ACCEL_MS, 0)")
        self.assertLess(s.index("MOMENTUM(ACCEL_MS, 0)"), s.index("FREE(BLOCK_MAIN_LOOP)"))
        self.assertFalse([x for x in s if re.fullmatch(r"MOMENTUM\([^,]*\)", x)],
                         "MOMENTUM with one value copies accel into decel")

    def test_lap_stop_ramp_fits_inside_the_wait_after_stop(self) -> None:
        code = sketch_code()
        val = lambda name: int(re.search(r"#define %s (\d+)" % name, code).group(1))
        s = self.s
        settle_ms = int(re.fullmatch(r"DELAY\((\d+)\)", s[s.index("STOP") + 1]).group(1))
        # Each speed step takes LAP_DECEL_MS plus up to one reminder cycle; allow 30 % on top.
        self.assertLessEqual(val("LAP_SPEED") * val("LAP_DECEL_MS") * 1.3, settle_ms)
        self.assertLessEqual(settle_ms / 1000.0, sl.STOP_SETTLE_S)
        for name in ("ACCEL_MS", "LAP_DECEL_MS"):
            self.assertLess(val(name), 255 * 7, f"{name}: MOMENTUM ignores 1785 ms or more")

    def test_supervised_timings_match_the_sketch(self) -> None:
        code = sketch_code()
        val = lambda name: int(re.search(r"#define %s (\d+)" % name, code).group(1))

        def delay_ms(steps_):
            total = 0
            for x in steps_:
                m = re.fullmatch(r"DELAY\((\w+)\)", x)
                if m:
                    total += int(m.group(1)) if m.group(1).isdigit() else val(m.group(1))
            return total

        s = self.s
        self.assertEqual(delay_ms(s[:s.index("FWD(LAP_SPEED)")]), round(sl.PRELUDE_S * 1000))
        settle = s.index("STOP") + 1
        self.assertEqual(delay_ms(s[settle + 1:s.index("FOFF(1)")]), round(sl.END_HORN_S * 1000))
        self.assertGreaterEqual(val("HORN_ON_MS"), 500, "shorter blasts may not start the horn on 6313")
        self.assertGreaterEqual(val("HORN_GAP_MS"), 1500, "gaps of 700 ms or less merged two blasts on 6313")

    def test_interlock_automations_keep_their_turnouts(self) -> None:
        expected = {10: ["CLOSE(1)", "CLOSE(2)"], 20: ["THROW(1)", "CLOSE(2)"], 30: ["THROW(1)", "THROW(2)"]}
        for ident, turnouts in expected.items():
            body = steps(body_of(rf'^AUTOMATION\({ident}, "[^"]*"\)'))
            with self.subTest(automation=ident):
                self.assertEqual([x for x in body if x.startswith(("CLOSE", "THROW"))], turnouts)

    def test_route_101_and_sequence_201_in_manifest(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        self.assertIn(201, manifest.sequences)
        self.assertIn(10, manifest.automations)


def write_map(tmp: str, signoff: str = "", port: str = "/nonexistent/kitt-test-port", enabled: bool = True) -> pathlib.Path:
    text = EXAMPLE_MAP.read_text(encoding="utf-8")
    text = text.replace('live_signoff = ""', f'live_signoff = "{signoff}"')
    text = text.replace('csb1_port = "/dev/kitt/csb1-serial"', f'csb1_port = "{port}"')
    if not enabled:
        before = text
        text = text.replace("enabled = true                        # dry-run", "enabled = false  # dry-run")
        assert text != before, "example map layout changed; update write_map"
    path = pathlib.Path(tmp) / "map.toml"
    path.write_text(text, encoding="utf-8")
    return path


def example_dispatcher():
    clock = FakeClock()
    dmap = dm.load_map(EXAMPLE_MAP, dm.load_sketch_manifest(SKETCH))
    transport = dp.DryRunTransport(logger=QUIET)
    d = dp.Dispatcher(dmap, transport, live=False, clock=clock, logger=QUIET)
    d.step()
    return d, transport, clock, dmap


def starts(transport):
    return [c for c in transport.sent if "START" in c]


class DispatcherWiringTests(unittest.TestCase):
    def test_dry_run_sends_one_route_101_start(self) -> None:
        d, transport = ls.build_dispatcher(EXAMPLE_MAP, live=False, logger=QUIET)
        d.step()
        rid = d.enqueue(ls.DEFAULT_TARGET, "terminal:test")
        state = ls.pump_until_settled(d, rid, sleep=lambda s: None)
        self.assertEqual(state, dp.RequestState.SENT)
        self.assertEqual(starts(transport), ["</ START 101>"])
        d.ack(rid, "tester")
        self.assertEqual(d.get(rid).state, dp.RequestState.CONFIRMED)

    def test_lap_target_claims_the_main_loop(self) -> None:
        dmap = dm.load_map(EXAMPLE_MAP, dm.load_sketch_manifest(SKETCH))
        self.assertEqual(list(dmap.targets["lap_test"].blocks), ["main_loop"])

    def test_live_lap_refused_without_occupancy_sensor(self) -> None:
        dmap = dm.load_map(EXAMPLE_MAP, dm.load_sketch_manifest(SKETCH))
        req = dp.DispatchRequest(1, "lap_test", "lap-scheduler 08:00", None, 0.0)
        snap = dp.DispatchSnapshot(now=1.0, live=True, halt=None, link="UP", handshake_done=True, power="ON",
                                   sensors={}, declared=frozenset(), active_holder=None,
                                   claimed_blocks=frozenset(), ttl_s=300.0)
        self.assertEqual(dp.evaluate(req, dmap, snap), dp.Refusal("refused:no_occupancy_sensor", True))

    def test_pump_cancels_a_request_not_sent_in_time(self) -> None:
        d, transport, clock, _ = example_dispatcher()
        first = d.enqueue("lap_test", "a")
        d.step()
        second = d.enqueue("lap_test", "b")
        ticks = iter(range(0, 1000))
        state = ls.pump_until_settled(d, second, timeout_s=3, sleep=lambda s: None, clock=lambda: next(ticks))
        self.assertEqual(state, dp.RequestState.CANCELLED)
        d.ack(first, "tester")
        for _ in range(3):
            clock.now += 5
            d.step()
        self.assertEqual(starts(transport), ["</ START 101>"])  # the cancelled lap never goes out


class NoTick:
    """Scheduler stand-in for serve_iteration tests that request laps by hand."""

    def tick(self, now):
        return None


class SendWindowTests(unittest.TestCase):
    """A lap held back past its deadline is cancelled before the step that would have released it.
    Each test drives ls.serve_iteration, the real serve-loop body."""

    def setUp(self) -> None:
        self.d, self.transport, self.clock, _ = example_dispatcher()
        self.mono = FakeClock(1000.0)
        self.window = ls.SendWindow(logger=QUIET, clock=self.mono)

    def iterate(self, advance: float = 1.0) -> None:
        self.mono.now += advance
        self.clock.now += advance
        ls.serve_iteration(at(3, 0), self.window, self.d, NoTick())

    def hold_behind_unacked_lap(self):
        first = self.d.enqueue("lap_test", "lap-scheduler 08:00")
        self.iterate()
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)
        return first

    def test_ack_after_deadline_does_not_release_queued_lap(self) -> None:
        first = self.hold_behind_unacked_lap()
        second = self.d.enqueue("lap_test", "lap-scheduler 12:00")
        self.window.add(second, "lap at 12:00", ls.SEND_WINDOW_S)
        self.iterate()
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)  # held: dispatch_active
        self.mono.now += 240
        self.d.ack(first, "alice")  # operator confirms the 08:00 lap four minutes later
        with self.assertLogs(QUIET, "WARNING") as logs:
            self.iterate()
        self.assertEqual(self.d.get(second).state, dp.RequestState.CANCELLED)
        self.assertIn("dispatch_active", logs.output[0])
        self.assertEqual(starts(self.transport), ["</ START 101>"])

    def test_power_on_after_deadline_does_not_release_queued_lap(self) -> None:
        self.transport.inject("<p0>")
        self.iterate()
        rid = self.d.enqueue("lap_test", "lap-scheduler 12:00")
        self.window.add(rid, "lap at 12:00", ls.SEND_WINDOW_S)
        self.iterate()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.REQUESTED)  # held: power off
        self.transport.inject("<p1>")  # someone switches track power on three minutes later
        self.mono.now += 180
        with self.assertLogs(QUIET, "WARNING"):
            self.iterate()
        self.iterate()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.CANCELLED)
        self.assertEqual(starts(self.transport), [])

    def test_resume_after_deadline_does_not_release_queued_lap(self) -> None:
        self.hold_behind_unacked_lap()
        self.transport.inject("<X>")  # EX-RAIL error while the first lap is sent: the dispatcher halts
        self.iterate()
        self.assertIsNotNone(self.d.status()["halt"])
        second = self.d.enqueue("lap_test", "lap-scheduler 12:00")
        self.window.add(second, "lap at 12:00", ls.SEND_WINDOW_S)
        self.iterate()
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)  # held: halted
        self.mono.now += 60
        self.d.resume()
        with self.assertLogs(QUIET, "WARNING"):
            self.iterate()
        self.assertEqual(self.d.get(second).state, dp.RequestState.CANCELLED)
        self.assertEqual(starts(self.transport), ["</ START 101>"])

    def test_lap_sent_in_time_is_left_alone(self) -> None:
        rid = self.d.enqueue("lap_test", "lap-scheduler 08:00")
        self.window.add(rid, "lap at 08:00", ls.SEND_WINDOW_S)
        self.iterate()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.iterate(advance=3600)  # long after the deadline: a sent lap is not cancelled
        self.assertEqual(self.window.pending(), [])
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)

    def test_trigger_window_is_capped_by_grace(self) -> None:
        self.hold_behind_unacked_lap()
        wall = [at(12, 1, 55)]  # requested 115 s into a 120 s grace window: 5 s left, not 10
        trigger = ls.make_trigger(self.d, self.window, 120, wall=lambda: wall[0])
        rid = trigger(at(12, 0))
        self.iterate(advance=4)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.REQUESTED)
        with self.assertLogs(QUIET, "WARNING"):
            self.iterate(advance=2)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.CANCELLED)

    def test_wall_clock_step_does_not_stretch_window(self) -> None:
        first = self.hold_behind_unacked_lap()
        wall = [at(12, 0, 3)]
        trigger = ls.make_trigger(self.d, self.window, 120, wall=lambda: wall[0])
        rid = trigger(at(12, 0))
        self.iterate()
        wall[0] = at(11, 0, 4)  # the wall clock steps back an hour (NTP, date -s)
        self.mono.now += 11     # monotonic time moves on regardless
        self.d.ack(first, "alice")
        with self.assertLogs(QUIET, "WARNING"):
            self.iterate(advance=0)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.CANCELLED)
        self.assertEqual(starts(self.transport), ["</ START 101>"])

    def test_second_lap_waits_while_first_unconfirmed_then_expires(self) -> None:
        # Without the send window, the dispatcher's own TTL is the backstop.
        d, transport, clock, dmap = example_dispatcher()
        first = d.enqueue("lap_test", "lap-scheduler 08:00")
        d.step()
        second = d.enqueue("lap_test", "lap-scheduler 12:00")
        for _ in range(4):
            clock.now += 5
            d.step()
        self.assertEqual(d.get(first).state, dp.RequestState.SENT)
        self.assertEqual(d.get(second).state, dp.RequestState.REQUESTED)
        clock.now += dmap.site.request_ttl_s + 1
        d.step()
        self.assertEqual((d.get(second).state, d.get(second).reason), (dp.RequestState.FAILED, "expired"))
        self.assertEqual(starts(transport), ["</ START 101>"])


class LiveRefusalTests(unittest.TestCase):
    def test_live_refused_without_signoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(dp.DispatchError, "live_signoff"):
                ls.build_dispatcher(write_map(tmp), live=True, logger=QUIET)

    def test_live_refused_without_store_before_any_port_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_map(tmp, signoff="2026-12-08 Alice + Bob")
            # The port path does not exist: an open attempt would raise OSError, not DispatchError.
            with self.assertRaisesRegex(dp.DispatchError, "persistence store"):
                ls.build_dispatcher(path, live=True, logger=QUIET)

    def test_disabled_or_missing_target_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ls.ScheduleError, "disabled"):
                ls.build_dispatcher(write_map(tmp, enabled=False), live=False, logger=QUIET)
        with self.assertRaisesRegex(ls.ScheduleError, "not in the map"):
            ls.build_dispatcher(EXAMPLE_MAP, live=False, target="nope", logger=QUIET)


class CommandLineTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ)  # isolate from a real DISPATCH_MAP_FILE
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("DISPATCH_MAP_FILE", None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = pathlib.Path(self.tmp.name) / "state.json"

    def run_main(self, argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            if stdin is not None:
                stack.enter_context(mock.patch.object(sys, "stdin", stdin))
            code = ls.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_next(self) -> None:
        code, out, _ = self.run_main(["next", "--state-file", str(self.state)])
        self.assertEqual(code, 0)
        self.assertIn("Next runs:", out)
        self.assertIn("45 s", out)

    def test_next_shows_a_slot_due_now(self) -> None:
        now = dt.datetime.now()
        code, out, _ = self.run_main(["next", "--times", f"{now:%H:%M}", "--state-file", str(self.state)])
        self.assertEqual(code, 0)
        self.assertIn("DUE NOW", out)

    def test_run_now_dry_run(self) -> None:
        code, out, _ = self.run_main(["run-now", "--no-wait", "--by", "unit-test", "--map", str(EXAMPLE_MAP)])
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN", out)
        self.assertIn("-> sent", out)

    def test_bad_arguments_exit_2(self) -> None:
        self.assertEqual(self.run_main(["next", "--times", "25:00"])[0], 2)
        for grace in ["0", "nan", "inf", "1e300"]:
            with self.subTest(grace=grace):
                code, _, err = self.run_main(["serve", "--grace", grace, "--map", str(EXAMPLE_MAP),
                                              "--state-file", str(self.state)], stdin=io.StringIO())
                self.assertEqual(code, 2)
                self.assertIn("--grace", err)

    def test_run_now_live_refused(self) -> None:
        code, _, err = self.run_main(["run-now", "--live", "--no-wait", "--map", str(EXAMPLE_MAP)])
        self.assertEqual(code, 2)
        self.assertIn("not supported", err)

    def test_serve_live_refused_without_terminal(self) -> None:
        code, _, err = self.run_main(["serve", "--live", "--map", str(EXAMPLE_MAP), "--state-file",
                                      str(self.state)], stdin=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("needs a terminal", err)

    def test_serve_refuses_state_later_than_clock(self) -> None:
        future = dt.datetime.now() + dt.timedelta(days=1)
        ls.save_last_fired(self.state, future.replace(microsecond=0))
        code, _, err = self.run_main(["serve", "--map", str(EXAMPLE_MAP), "--state-file", str(self.state)],
                                     stdin=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("later than the clock", err)


    def test_next_grace_matches_serve(self) -> None:
        slot = dt.datetime.now() - dt.timedelta(seconds=150)
        args = ["next", "--times", f"{slot:%H:%M}", "--state-file", str(self.state)]
        self.assertNotIn("DUE NOW", self.run_main(args)[1])                     # default 120 s grace
        self.assertIn("DUE NOW", self.run_main(args + ["--grace", "300"])[1])  # serve --grace 300 would still run it

    def test_non_utf8_state_file_is_reported_as_damaged(self) -> None:
        self.state.write_bytes(b"\xff\xfe\x00garbage")
        code, _, err = self.run_main(["next", "--state-file", str(self.state)])
        self.assertEqual(code, 2)
        self.assertIn("damaged", err)

    def test_state_later_than_unsynced_clock_keeps_the_file(self) -> None:
        future = dt.datetime.now() + dt.timedelta(days=1)
        ls.save_last_fired(self.state, future.replace(microsecond=0))
        with mock.patch.object(ls, "clock_synced", return_value=False):
            code, _, err = self.run_main(["serve", "--map", str(EXAMPLE_MAP), "--state-file", str(self.state)],
                                         stdin=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("do not delete", err)
        self.assertTrue(self.state.exists())

if __name__ == "__main__":
    unittest.main()
