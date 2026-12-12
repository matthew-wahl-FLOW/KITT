"""Unit tests for the supervised live lap. No hardware: a fake transport and a fake clock.

SupervisedSerialTransport is tested only for its command check, without opening a port.
"""

import collections
import contextlib
import functools
import io
import logging
import os
import pathlib
import signal
import sys
import tempfile
import unittest
from unittest import mock

from services.pi_services import dccex_serial as dcc
from services.pi_services import dispatch_map as dm
from services.pi_services import dispatcher as dp
from services.pi_services import lap_scheduler as ls
from services.pi_services import supervised_lap as sl

REPO = pathlib.Path(__file__).resolve().parents[2]
SKETCH = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"
EXAMPLE_MAP = REPO / "services" / "dispatch" / "map.example.toml"
LAP_MS = 45000

QUIET = logging.getLogger("kitt.test.supervised")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False
if not logging.getLogger().handlers:
    logging.getLogger().addHandler(logging.NullHandler())


class FakeClock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeTransport:
    """Records commands and answers like the CSB1: <p1 MAIN> to <1 MAIN>, <p0> to <0>, a loco broadcast
    to START. read_line advances the fake clock when nothing is queued."""

    def __init__(self, clock, *, power_reply=True, start_reply="<l 6313 0 128 1>", off_reply=True, boot=(),
                 fail_on=(), interrupt_after=None, after_power=(), during_lap=(), start_command=sl.START,
                 reserve_reply=None):
        self.clock = clock
        self.start_command = start_command      # what GO sends for the lap's loco
        self.reserve_reply = reserve_reply      # a line the CSB1 prints after </ RESERVE 1> (None: nothing)
        self.power_reply = power_reply
        self.start_reply = start_reply
        self.off_reply = off_reply
        self.after_power = list(after_power)
        self.queue = collections.deque(boot)
        self.fail_on = set(fail_on)
        self.interrupt_after = interrupt_after  # seconds after START at which read_line raises KeyboardInterrupt
        self.during_lap = sorted(during_lap)    # (seconds after START, line) the CSB1 prints during the lap
        self.started_at = None
        self.sent = []
        self.opened = self.closed = False

    def open(self):
        self.opened = True

    def send_command(self, command):
        if command in self.fail_on:
            raise dcc.LinkDown("simulated failure")
        self.sent.append(command)
        if command == sl.POWER_ON and self.power_reply:
            self.queue.append("<p1 MAIN>")
            self.queue.extend(self.after_power)
        if command == sl.POWER_OFF and self.off_reply:
            self.queue.append("<p0>")
        if command == sl.RESERVE_BLOCK and self.reserve_reply:
            self.queue.append(self.reserve_reply)
        if command == self.start_command:
            self.started_at = self.clock.now
            if self.start_reply:
                self.queue.append(self.start_reply)

    def read_line(self, timeout):
        if (self.interrupt_after is not None and self.started_at is not None
                and self.clock.now - self.started_at >= self.interrupt_after):
            self.interrupt_after = None
            raise KeyboardInterrupt
        if self.queue:
            return self.queue.popleft()
        if self.started_at is not None and self.during_lap:
            at, line = self.during_lap[0]
            due = self.started_at + at
            if due <= self.clock.now + timeout:
                self.during_lap.pop(0)
                self.clock.now = max(self.clock.now, due)
                return line
        self.clock.now += timeout
        return None

    def close(self):
        self.closed = True


CLEAR = list(sl.CLEAR_SEQUENCE)
STOP = [c for c in sl.STOP_SEQUENCE if c is not None]


def answers(*items):
    it = iter(items)
    return lambda prompt, default="": next(it)


def runner(transport, clock, *replies, say=lambda msg: None, on_running=None):
    return sl.SupervisedLap(transport, LAP_MS, ask=answers(*replies), say=say, clock=clock,
                            sleep=lambda s: None, logger=QUIET, on_running=on_running)


class RunningReportTests(unittest.TestCase):
    """The lamp is told when the lap's train is known to be running: from the start evidence until the stop."""

    def test_running_is_reported_from_start_until_stop(self) -> None:
        clock = FakeClock(100.0)
        reports = []
        r = runner(FakeTransport(clock), clock, "ON", "GO", on_running=reports.append)
        self.assertEqual(r.run(), "completed")
        self.assertEqual(reports, [True, False])

    def test_the_stop_report_comes_after_the_stop_commands(self) -> None:
        clock = FakeClock(100.0)
        transport = FakeTransport(clock)
        seen = []
        r = runner(transport, clock, "ON", "GO", on_running=lambda running: seen.append((running, list(transport.sent))))
        self.assertEqual(r.run(), "completed")
        stopped_with = seen[-1][1]
        self.assertFalse(seen[-1][0])
        self.assertEqual(stopped_with[-len(STOP):], STOP)   # every stop command was already sent

    def test_a_failing_report_does_not_stop_the_lap(self) -> None:
        clock = FakeClock(100.0)

        def broken(running):
            raise RuntimeError("lamp broke")

        r = runner(FakeTransport(clock), clock, "ON", "GO", on_running=broken)
        self.assertEqual(r.run(), "completed")


class PreflightTests(unittest.TestCase):
    def say(self, msg):
        pass

    def test_test_track_needs_one_person(self) -> None:
        layout, names, mute = sl.preflight(answers("test", "Matt", "N", "y"), self.say)
        self.assertEqual((layout, names, mute), ("test", ["Matt"], False))

    def test_test_track_checklist_is_one_question(self) -> None:
        said = []
        layout, names, mute = sl.preflight(answers("Y", "Y"), said.append, layout="test", name="Matt")
        self.assertEqual((layout, names, mute), ("test", ["Matt"], True))
        self.assertIn(sl.TEST_CHECKLIST, said)

    def test_checked_flag_asks_nothing_on_the_test_track(self) -> None:
        said = []
        layout, names, mute = sl.preflight(answers("N"), said.append, layout="test", name="Matt", checked=True)
        self.assertEqual((layout, names, mute), ("test", ["Matt"], False))   # only the mute question
        self.assertIn(sl.TEST_CHECKLIST, said)
        self.assertTrue(any("--checked" in line for line in said))

    def test_checked_flag_refused_on_the_full_layout(self) -> None:
        with self.assertRaisesRegex(sl.Aborted, "test track only"):
            sl.preflight(answers(), self.say, layout="full", name="Matt", checked=True)

    def test_full_layout_still_asks_every_item(self) -> None:
        asked = []

        def ask(prompt, default=""):
            asked.append(prompt)
            return {"Second person's name: ": "Sam"}.get(prompt, default or "y")

        self.assertEqual(sl.preflight(ask, self.say, layout="full", name="Matt"), ("full", ["Matt", "Sam"], False))
        self.assertEqual(len(asked), 7)   # second name, e-stop, loco, loop clear, watching, mute, open port

    def test_full_layout_needs_two_people_and_estop(self) -> None:
        layout, names, mute = sl.preflight(answers("full", "Matt", "Sam", "y", "y", "y", "y", "N", "y"), self.say)
        self.assertEqual((layout, names, mute), ("full", ["Matt", "Sam"], False))
        with self.assertRaises(sl.Aborted):
            sl.preflight(answers("full", "Matt", "matt"), self.say)          # same person twice
        with self.assertRaises(sl.Aborted):
            sl.preflight(answers("full", "Matt", "Sam", "n"), self.say)      # no e-stop in reach

    def test_bad_answers_abort(self) -> None:
        cases = [("maybe",), ("test", ""), ("test", "unknown"), ("test", "Matt", "maybe"), ("test", "Matt", ""),
                 ("test", "Matt", "N", "n"), ("test", "Matt", "N", "no"), ("test", "Matt", "N", "")]
        for case in cases:
            with self.subTest(answers=case), self.assertRaises(sl.Aborted):
                sl.preflight(answers(*case), self.say)


class RunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(100.0)

    def test_completed_lap(self) -> None:
        t = FakeTransport(self.clock)
        r = runner(t, self.clock, "ON", "GO")
        self.assertEqual(r.run(), "completed")
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.START] + STOP)
        self.assertTrue(t.opened and t.closed)
        self.assertFalse(r.restarted_on_open)
        self.assertTrue(r.stop_ok and r.power_off_confirmed)
        # The stop sequence waits for the whole expected run plus the margin.
        self.assertGreaterEqual(self.clock.now - t.started_at, sl.expected_run_s(LAP_MS) + sl.MARGIN_S)

    def test_leftover_state_is_cleared_with_power_off_before_power_on(self) -> None:
        t = FakeTransport(self.clock)
        runner(t, self.clock, "ON", "GO").run()
        on = t.sent.index(sl.POWER_ON)
        self.assertEqual(t.sent[:on], [sl.POWER_OFF, sl.KILL_ALL, sl.ESTOP_ALL, sl.MOMENTUM_RESET, sl.FREE_BLOCK])

    def test_failed_clear_means_no_power_on(self) -> None:
        t = FakeTransport(self.clock, fail_on={sl.ESTOP_ALL})
        with self.assertRaisesRegex(sl.Aborted, "leftover state"):
            runner(t, self.clock, "ON", "GO").run()
        self.assertNotIn(sl.POWER_ON, t.sent)
        self.assertNotIn(sl.START, t.sent)

    def test_stop_sends_estop_before_power_off(self) -> None:
        self.assertLess(sl.STOP_SEQUENCE.index(sl.ESTOP_ALL), sl.STOP_SEQUENCE.index(sl.POWER_OFF))
        self.assertLess(sl.STOP_SEQUENCE.index(sl.KILL_ALL), sl.STOP_SEQUENCE.index(sl.ESTOP_ALL))
        self.assertIn(sl.PAUSE, sl.STOP_SEQUENCE[sl.STOP_SEQUENCE.index(sl.ESTOP_ALL):sl.STOP_SEQUENCE.index(sl.POWER_OFF)])

    def test_momentum_reset_in_clear_and_stop(self) -> None:
        self.assertEqual(sl.MOMENTUM_RESET, "<m 6313 0 0>")
        self.assertIn(sl.MOMENTUM_RESET, sl.CLEAR_SEQUENCE)
        # In the stop sequence it comes after power-off, so it never delays the e-stop or power cut.
        self.assertGreater(sl.STOP_SEQUENCE.index(sl.MOMENTUM_RESET), sl.STOP_SEQUENCE.index(sl.POWER_OFF))

    def test_restart_on_open_is_waited_out(self) -> None:
        # Banner first; <p0> arrives only after STARTUP_DELAY, beyond the first read window.
        t = FakeTransport(self.clock, boot=["<* License GPLv3 fsf.org (c) dcc-ex.com *>"])
        late = {"done": False}
        orig = t.read_line

        def read_line(timeout):
            if not late["done"] and self.clock.now >= 104.0:
                late["done"] = True
                return "<p0>"
            return orig(timeout)

        t.read_line = read_line
        r = runner(t, self.clock, "ON", "GO")
        self.assertEqual(r.run(), "completed")
        self.assertTrue(r.restarted_on_open)

    def test_restart_without_ready_aborts(self) -> None:
        t = FakeTransport(self.clock, boot=["<iDCC-EX V-5.6.6 / ESP32 / EXCSB1>"])
        with self.assertRaisesRegex(sl.Aborted, "did not report ready"):
            runner(t, self.clock, "ON", "GO").run()
        self.assertNotIn(sl.POWER_ON, t.sent)

    def test_no_power_reply_means_no_start(self) -> None:
        t = FakeTransport(self.clock, power_reply=False)
        with self.assertRaisesRegex(sl.Aborted, "did not report track power on"):
            runner(t, self.clock, "ON").run()
        self.assertNotIn(sl.START, t.sent)
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON] + STOP)

    def test_overload_after_power_on_means_no_start(self) -> None:
        t = FakeTransport(self.clock, after_power=["<* TRACK A POWER OVERLOAD current=3000 max=2500 *>"])
        with self.assertRaisesRegex(sl.Aborted, "overload"):
            runner(t, self.clock, "ON", "GO").run()
        self.assertNotIn(sl.START, t.sent)

    def test_csb1_power_on_replies_start_the_lap(self) -> None:
        # The CSB1's real answer to <1 MAIN> (2026-12-10): per-output lines, then the summary and display.
        # <p0 B> arrives after the first <p1 ...> and only says output B stays off.
        t = FakeTransport(self.clock, power_reply=False)
        orig = t.send_command

        def send_command(command):
            orig(command)
            if command == sl.POWER_ON:
                t.queue.extend(["<p1 A>", "<p0 B>", "<p1 MAIN>", '<@ 0 2 "PWR Ab">'])

        t.send_command = send_command
        r = runner(t, self.clock, "ON", "GO")
        self.assertEqual(r.run(), "completed")
        self.assertIn(sl.START, t.sent)

    def test_main_power_off_after_power_on_means_no_start(self) -> None:
        for lines in (["<p0>"], ["<p0 A>"], ["<p0 MAIN>"]):
            with self.subTest(lines=lines):
                clock = FakeClock(100.0)
                t = FakeTransport(clock, after_power=lines)
                with self.assertRaisesRegex(sl.Aborted, "main-track power off"):
                    runner(t, clock, "ON", "GO").run()
                self.assertNotIn(sl.START, t.sent)


    def test_start_rejected_or_unconfirmed(self) -> None:
        for reply, pattern in [("<X>", "rejected"), (None, "no sign the lap started")]:
            with self.subTest(reply=reply):
                t = FakeTransport(self.clock, start_reply=reply)
                with self.assertRaisesRegex(sl.Aborted, pattern):
                    runner(t, self.clock, "ON", "GO").run()
                self.assertEqual(t.sent[-len(STOP):], STOP)

    def test_power_not_confirmed(self) -> None:
        t = FakeTransport(self.clock)
        with self.assertRaises(sl.Aborted):
            runner(t, self.clock, "on").run()  # must be exactly ON
        self.assertEqual(t.sent, CLEAR + STOP)

    def test_start_not_confirmed(self) -> None:
        t = FakeTransport(self.clock)
        with self.assertRaises(sl.Aborted):
            runner(t, self.clock, "ON", "go").run()  # must be exactly GO
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON] + STOP)

    def test_ctrl_c_mid_lap_runs_stop_sequence(self) -> None:
        t = FakeTransport(self.clock, interrupt_after=10.0)
        with self.assertRaises(KeyboardInterrupt):
            runner(t, self.clock, "ON", "GO").run()
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.START] + STOP)
        self.assertTrue(t.closed)

    def test_ctrl_c_at_a_prompt_runs_stop_sequence(self) -> None:
        def ask(prompt, default=""):
            raise KeyboardInterrupt

        t = FakeTransport(self.clock)
        r = sl.SupervisedLap(t, LAP_MS, ask=ask, say=lambda m: None, clock=self.clock, sleep=lambda s: None,
                             logger=QUIET)
        with self.assertRaises(KeyboardInterrupt):
            r.run()
        self.assertEqual(t.sent, CLEAR + STOP)

    def test_output_errors_do_not_stop_the_stop_sequence(self) -> None:
        def broken_say(msg):
            raise BrokenPipeError("stdout gone")

        t = FakeTransport(self.clock, interrupt_after=5.0)
        with self.assertRaises(KeyboardInterrupt):
            runner(t, self.clock, "ON", "GO", say=broken_say).run()
        self.assertEqual(t.sent[-len(STOP):], STOP)

    def test_stop_sequence_carries_on_past_a_failure(self) -> None:
        t = FakeTransport(self.clock, fail_on={sl.KILL_ALL})
        said = []
        r = runner(t, self.clock, say=said.append)
        with self.assertLogs(QUIET, "ERROR"):
            self.assertFalse(r.stop())
        self.assertEqual(t.sent, STOP[1:])
        self.assertTrue(any("NOT CONFIRMED" in m for m in said))

    def test_power_off_must_be_confirmed(self) -> None:
        t = FakeTransport(self.clock, off_reply=False)
        r = runner(t, self.clock, "ON", "GO")
        self.assertEqual(r.run(), "stop not confirmed")
        self.assertFalse(r.power_off_confirmed)

    def test_signal_handlers_restored(self) -> None:
        before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP)}
        runner(FakeTransport(self.clock), self.clock, "ON", "GO").run()
        runner(FakeTransport(self.clock), self.clock).stop()
        after = {s: signal.getsignal(s) for s in before}
        self.assertEqual(before, after)

    def test_signals_during_run(self) -> None:
        seen = {}

        def ask(prompt, default=""):
            seen["int"] = signal.getsignal(signal.SIGINT)
            seen["tstp"] = signal.getsignal(signal.SIGTSTP)
            seen["hup"] = signal.getsignal(signal.SIGHUP)
            return "no"

        t = FakeTransport(self.clock)
        r = sl.SupervisedLap(t, LAP_MS, ask=ask, say=lambda m: None, clock=self.clock, sleep=lambda s: None,
                             logger=QUIET)
        with self.assertRaises(sl.Aborted):
            r.run()
        self.assertIs(seen["tstp"], signal.SIG_IGN)       # Ctrl-Z ignored during the run
        self.assertTrue(callable(seen["int"]) and seen["int"] is not signal.default_int_handler)
        self.assertTrue(callable(seen["hup"]))            # SIGHUP is handled, not fatal

    def test_first_signal_handler_ignores_later_presses(self) -> None:
        rs = sl._RunSignals()
        before = signal.getsignal(signal.SIGINT)
        rs.install()
        try:
            with self.assertRaises(KeyboardInterrupt):
                rs._first(signal.SIGINT, None)
            self.assertIs(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
            with self.assertRaises(sl.Hangup):
                rs._first(signal.SIGHUP, None)
        finally:
            rs.restore()
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_first_signal_is_recorded(self) -> None:
        # The supervised drive reads this, so a stop signal whose exception was dropped still stops it.
        rs = sl._RunSignals()
        self.assertIsNone(rs.caught)
        rs.install()
        try:
            with self.assertRaises(sl.Hangup):
                rs._first(signal.SIGTERM, None)
            with self.assertRaises(KeyboardInterrupt):
                rs._first(signal.SIGINT, None)
        finally:
            rs.restore()
        self.assertEqual(rs.caught, signal.SIGTERM)
        r = runner(FakeTransport(self.clock), self.clock, "ON", "GO")
        self.assertIsNone(r._run_signals)
        r.run()
        self.assertIsNotNone(r._run_signals)
        self.assertIsNone(r._run_signals.caught)


# What the CSB1 printed on 2026-12-10 when the lap shorted: a fault, retries, one NORMAL, more faults.
SHORT_START = [
    "<* TRACK A ALERT FAULT *>",
    "<* TRACK A FAULT PIN (100msec ignore) *>",
    "<* TRACK A POWER OVERLOAD 5668mA (max 4998mA) detected after  100msec. Pause   40msec *>",
    "<* Calling EXRAIL *>",
    "<* TRACK A POWER RESTORE (after   40msec) *>",
]
NORMAL = "<* TRACK A NORMAL (after 20msec/20msec) 55mA *>"
FAULT_AGAIN = "<* TRACK A FAULT PIN detected after  100msec. Pause  160msec) *>"


class FaultDuringLapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(100.0)

    def lap(self, events):
        said = []
        t = FakeTransport(self.clock, during_lap=events)
        return t, runner(t, self.clock, "ON", "GO", say=said.append), said

    def test_short_that_does_not_clear_cuts_power_after_5_s(self) -> None:
        events = [(10.0 + i * 0.05, line) for i, line in enumerate(SHORT_START)]
        events += [(10.4, NORMAL), (10.6, FAULT_AGAIN)] + [(11.0 + i, FAULT_AGAIN) for i in range(10)]
        t, r, said = self.lap(events)
        with self.assertRaisesRegex(sl.Aborted, "did not clear within 5 s"):
            r.run()
        stop_at = t.sent.index(sl.KILL_ALL, len(CLEAR))
        self.assertEqual(t.sent[stop_at:], STOP)          # full stop sequence, power off
        self.assertTrue(r.power_off_confirmed)
        self.assertGreaterEqual(self.clock.now - t.started_at, 15.0)
        self.assertLess(self.clock.now - t.started_at, 17.0)   # 10 s + 5 s grace, not the whole lap
        self.assertTrue(any("TRACK FAULT" in line for line in said))

    def test_short_that_clears_lets_the_lap_finish(self) -> None:
        events = [(10.0 + i * 0.05, line) for i, line in enumerate(SHORT_START)] + [(10.4, NORMAL)]
        t, r, said = self.lap(events)
        self.assertEqual(r.run(), "completed after 1 track fault(s) that cleared")
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.START] + STOP)
        self.assertTrue(any("fault cleared" in line for line in said))

    def test_returning_short_does_not_restart_the_clock(self) -> None:
        # Fault, NORMAL, fault, NORMAL ... every second: never 5 s of normal, so it stops 5 s after the first.
        events = []
        for i in range(20):
            events += [(10.0 + i, SHORT_START[0]), (10.5 + i, NORMAL)]
        t, r, _ = self.lap(events)
        with self.assertRaisesRegex(sl.Aborted, "did not clear"):
            r.run()
        self.assertLess(self.clock.now - t.started_at, 17.0)

    def test_fault_watch_rules(self) -> None:
        w = sl.FaultWatch(5.0)
        self.assertIsNone(w.tick(0.0))
        self.assertEqual(w.feed("<* Calling EXRAIL *>", 0.0), None)
        self.assertEqual(w.feed(SHORT_START[2], 1.0), "fault")
        self.assertIsNone(w.feed(SHORT_START[1], 1.1))       # same episode
        self.assertIsNone(w.tick(5.9))
        self.assertEqual(w.tick(6.0), "expired")
        w = sl.FaultWatch(5.0)
        w.feed(SHORT_START[0], 0.0)
        w.feed(NORMAL, 0.5)
        self.assertIsNone(w.tick(5.4))
        self.assertEqual(w.tick(5.5), "cleared")
        self.assertEqual(w.episodes, 1)
        self.assertFalse(sl.FaultWatch.is_fault(NORMAL))
        self.assertFalse(sl.FaultWatch.is_normal("<* TRACK A POWER RESTORE (after   40msec) *>"))


class FakeControl:
    """KITT LINK's MUTE button, as the lap sees it: requests that arrive at set times on the fake clock."""

    def __init__(self, clock, requests=(), broken=False):
        self.clock = clock
        self.requests = sorted(requests)       # (clock time, True mute / False sound on)
        self.broken = broken
        self.polls = 0

    def poll(self):
        self.polls += 1
        if self.broken:
            raise OSError("socket gone")
        newest = None
        while self.requests and self.requests[0][0] <= self.clock.now:
            newest = self.requests.pop(0)[1]
        return newest


class MuteButtonTests(unittest.TestCase):
    """KITT LINK's MUTE button reaching a running lap (kitt_mute.ControlListener in real runs)."""

    def setUp(self) -> None:
        self.clock = FakeClock(100.0)

    def run_lap(self, control, mute=False, **kw):
        t = FakeTransport(self.clock, **kw)
        r = sl.SupervisedLap(t, LAP_MS, ask=answers("ON", "GO"), say=lambda m: None, clock=self.clock,
                             sleep=lambda s: None, logger=QUIET, mute=mute, control=control)
        return t, r, r.run()

    def test_request_before_power_on_changes_what_power_on_sends(self) -> None:
        t, r, result = self.run_lap(FakeControl(self.clock, [(100.0, True)]), mute=False)
        self.assertEqual(result, "completed")
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.MUTE_ON, sl.START] + STOP)
        self.assertTrue(r.mute)

    def test_request_during_the_lap_sends_only_f8_at_once(self) -> None:
        control = FakeControl(self.clock)
        t = FakeTransport(self.clock)
        control.requests = [(10_000.0, True)]       # placeholder: set once START time is known
        r = sl.SupervisedLap(t, LAP_MS, ask=answers("ON", "GO"), say=lambda m: None, clock=self.clock,
                             sleep=lambda s: None, logger=QUIET, mute=False, control=control)
        original = t.send_command

        def send(command):
            original(command)
            if command == sl.START:
                control.requests = [(self.clock.now + 10.0, True), (self.clock.now + 20.0, True),
                                    (self.clock.now + 30.0, False)]
        t.send_command = send
        self.assertEqual(r.run(), "completed")
        lap = t.sent[t.sent.index(sl.START) + 1: t.sent.index(sl.KILL_ALL, t.sent.index(sl.START))]
        self.assertEqual(lap, [sl.MUTE_ON, sl.MUTE_OFF])     # the repeated mute is not sent twice
        self.assertEqual(t.sent[:len(CLEAR) + 3], CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sl.START])
        self.assertEqual(t.sent[-len(STOP):], STOP)          # the stop sequence is unchanged
        self.assertFalse(r.mute)

    def test_request_during_stop_sequence_is_ignored(self) -> None:
        control = FakeControl(self.clock)
        t = FakeTransport(self.clock, interrupt_after=5.0)
        r = sl.SupervisedLap(t, LAP_MS, ask=answers("ON", "GO"), say=lambda m: None, clock=self.clock,
                             sleep=lambda s: None, logger=QUIET, mute=False, control=control)
        original = t.send_command

        def send(command):
            original(command)
            if command == sl.KILL_ALL and sl.START in t.sent:    # the stop sequence has begun
                control.requests = [(0.0, True)]
        t.send_command = send
        with self.assertRaises(KeyboardInterrupt):
            r.run()
        self.assertNotIn(sl.MUTE_ON, t.sent)                 # not sent during the stop sequence
        self.assertFalse(r.mute)                             # nor taken as the lap's mute
        self.assertEqual(t.sent[-len(STOP):], STOP)
        self.assertTrue(r.power_off_confirmed)

    def test_broken_control_socket_never_stops_the_lap(self) -> None:
        t, r, result = self.run_lap(FakeControl(self.clock, broken=True), mute=True)
        self.assertEqual(result, "completed")
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.MUTE_ON, sl.START] + STOP)

    def test_no_answer_and_a_request_after_power_on_is_sent(self) -> None:
        control = FakeControl(self.clock)
        t = FakeTransport(self.clock)
        r = sl.SupervisedLap(t, LAP_MS, ask=answers("ON", "GO"), say=lambda m: None, clock=self.clock,
                             sleep=lambda s: None, logger=QUIET, mute=None, control=control)
        original = t.send_command

        def send(command):
            original(command)
            if command == sl.START:
                control.requests = [(self.clock.now + 5.0, False)]
        t.send_command = send
        self.assertEqual(r.run(), "completed")
        self.assertIn(sl.MUTE_OFF, t.sent)

    def f8_transport(self, **kw):
        """A CSB1 that answers an F8 change with a loco broadcast, as DCC-EX does."""
        t = FakeTransport(self.clock, **kw)
        original = t.send_command

        def send(command):
            original(command)
            if command in (sl.MUTE_ON, sl.MUTE_OFF):
                t.queue.append("<l 6313 3 128 256>")
        t.send_command = send
        return t

    def test_f8_reply_after_power_on_is_not_taken_as_the_start(self) -> None:
        t = self.f8_transport(start_reply="<X>")
        r = sl.SupervisedLap(t, LAP_MS, ask=answers("ON", "GO"), say=lambda m: None, clock=self.clock,
                             sleep=lambda s: None, logger=QUIET, mute=True)
        with self.assertRaisesRegex(sl.Aborted, "rejected the start"):
            r.run()

    def test_button_press_at_the_go_prompt_cannot_fake_the_start(self) -> None:
        control = FakeControl(self.clock)
        t = self.f8_transport(start_reply=None)

        def ask(prompt, default=""):
            if "GO" in prompt:
                control.requests = [(0.0, True)]            # pressed while GO waits
            return default
        r = sl.SupervisedLap(t, LAP_MS, ask=ask, say=lambda m: None, clock=self.clock, sleep=lambda s: None,
                             logger=QUIET, mute=False, control=control)
        with self.assertRaisesRegex(sl.Aborted, "no sign the lap started"):
            r.run()
        self.assertNotIn(sl.MUTE_ON, t.sent)                 # nothing sent between GO and the start evidence

    def test_press_at_the_go_prompt_is_sent_once_the_lap_has_started(self) -> None:
        control = FakeControl(self.clock)
        t = self.f8_transport()

        def ask(prompt, default=""):
            if "GO" in prompt:
                control.requests = [(0.0, True)]
            return default
        r = sl.SupervisedLap(t, LAP_MS, ask=ask, say=lambda m: None, clock=self.clock, sleep=lambda s: None,
                             logger=QUIET, mute=False, control=control)
        self.assertEqual(r.run(), "completed")
        start = t.sent.index(sl.START)
        self.assertEqual(t.sent[start + 1], sl.MUTE_ON)
        self.assertTrue(r.mute)

    def test_failed_mute_send_is_not_recorded_as_muted(self) -> None:
        control = FakeControl(self.clock)
        t = FakeTransport(self.clock, fail_on={sl.MUTE_ON})
        r = sl.SupervisedLap(t, LAP_MS, ask=answers("ON", "GO"), say=lambda m: None, clock=self.clock,
                             sleep=lambda s: None, logger=QUIET, mute=False, control=control)
        original = t.send_command

        def send(command):
            original(command)
            if command == sl.START:
                control.requests = [(self.clock.now + 5.0, True)]
        t.send_command = send
        with self.assertRaises(dcc.TransportError):
            r.run()
        self.assertFalse(r.mute)
        self.assertEqual(t.sent[-len(STOP):], STOP)

    def test_mute_question_starts_at_the_saved_setting(self) -> None:
        seen = []

        def ask(prompt, default=""):
            seen.append(default)
            return default
        self.assertTrue(sl.ask_mute(ask, True))
        self.assertFalse(sl.ask_mute(ask, False))
        self.assertEqual(seen, ["Y", "N"])
        _, _, mute = sl.preflight(ask, lambda m: None, layout="test", name="Matt", checked=True, mute_default=True)
        self.assertTrue(mute)


class MainPowerLostTests(unittest.TestCase):
    def test_other_output_off_is_not_a_loss(self) -> None:
        for lines in (["<p1 A>", "<p0 B>", "<p1 MAIN>"], ["<p1>"],
                      ['<@ 0 2 "PWR Ab">', "<* New DCC queue slot *>", "<l 6313 0 129 0>"], []):
            with self.subTest(lines=lines):
                self.assertFalse(sl.main_power_lost(lines))

    def test_main_off_is_a_loss(self) -> None:
        for lines in (["<p1 A>", "<p0 B>", "<p1 MAIN>", "<p0 A>"], ["<p1 MAIN>", "<p0>"], ["<p0 MAIN>"],
                      ["<p0 JOIN>"], ["<p1 MAIN>", "<p0 PROG>"], ["<p0 B>"], ["<p1 a>", "<p0 A>"], ["<p2>"], ["<p1 A>", "<p2 A>"]):
            with self.subTest(lines=lines):
                self.assertTrue(sl.main_power_lost(lines))


class CommandListTests(unittest.TestCase):
    def test_exact_command_list(self) -> None:
        self.assertEqual(sl.SUPERVISED_COMMANDS, frozenset({
            "<1 MAIN>", "</ START 101>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>",
            "<F 6313 1 0>", "<F 6313 0 0>", "<F 6313 2 0>", "<m 6313 0 0>", "<F 6313 8 1>", "<F 6313 8 0>"}))

    def test_supervised_transport_refuses_anything_else(self) -> None:
        t = dcc.SupervisedSerialTransport("/nonexistent/port", allowed_commands=sl.SUPERVISED_COMMANDS,
                                          arm_live=True)
        for command in ["<t 1 6313 25 1>", "</ START 102>", "<1>", "<1 PROG>", "<F 6313 1 1>", "<Q>",
                        "</ START 101> ", "<0 MAIN>"]:
            with self.subTest(command=command), self.assertRaises(dcc.CommandRefused):
                t.send_command(command)
        with self.assertRaises(dcc.LinkDown):  # allowed, so it got past the check to the closed port
            t.send_command("</ START 101>")

    def test_supervised_transport_unarmed_writes_nothing(self) -> None:
        t = dcc.SupervisedSerialTransport("/nonexistent/port", allowed_commands=sl.SUPERVISED_COMMANDS)
        with self.assertRaises(dcc.TransportNotArmed):
            t.send_command("<0>")
        with self.assertRaises(dcc.TransportNotArmed):
            t.open()
        with self.assertRaises(ValueError):
            dcc.SupervisedSerialTransport("/nonexistent/port", allowed_commands=set())

    def test_dispatcher_refuses_supervised_transport(self) -> None:
        # A signed-off map, so live mode gets past the sign-off check to the transport check.
        text = EXAMPLE_MAP.read_text(encoding="utf-8").replace(
            'live_signoff = ""', 'live_signoff = "2026-12-08 Alice + Bob"')
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "map.toml"
            path.write_text(text, encoding="utf-8")
            dmap = dm.load_map(path, dm.load_sketch_manifest(SKETCH))
        self.assertTrue(dmap.site.live_signoff)
        t = dcc.SupervisedSerialTransport("/nonexistent/port", allowed_commands=sl.SUPERVISED_COMMANDS,
                                          arm_live=True)
        for live in (False, True):
            with self.subTest(live=live), self.assertRaisesRegex(dp.DispatchError, "supervised"):
                dp.Dispatcher(dmap, t, live=live, store=object(), logger=QUIET)


class TargetAndLogTests(unittest.TestCase):
    def test_example_map_passes(self) -> None:
        sl.check_lap_target(dm.load_map(EXAMPLE_MAP, dm.load_sketch_manifest(SKETCH)))

    def test_disabled_target_refused(self) -> None:
        text = EXAMPLE_MAP.read_text(encoding="utf-8").replace(
            "enabled = true                        # dry-run", "enabled = false  # dry-run")
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "map.toml"
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(sl.Aborted):
                sl.check_lap_target(dm.load_map(path, dm.load_sketch_manifest(SKETCH)))

    def test_log_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sub" / "laps.log"
            sl.append_log(path, "test", ["Matt"], "completed", False,
                          wall=lambda: __import__("datetime").datetime(2026, 12, 8, 19, 0))
            sl.append_log(path, "full", ["Matt", "Sam"], "cancelled: x", None,
                          wall=lambda: __import__("datetime").datetime(2026, 12, 8, 19, 5))
            lines = path.read_text().splitlines()
        self.assertEqual(lines[0], "2026-12-08T19:00:00 layout=test operators=Matt checklist=typed mute=unknown "
                                   "result=completed csb1_restart_on_open=no")
        self.assertIn("operators=Matt+Sam", lines[1])
        self.assertIn("csb1_restart_on_open=unknown", lines[1])


class OtherLocoPlanTests(unittest.TestCase):
    """The lap with any roster loco (owner request 2026-12-11): exact per-loco commands, 6313 unchanged."""

    def test_6313_is_unchanged_byte_for_byte(self) -> None:
        plan = sl.lap_plan(6313, 8)
        self.assertEqual(plan, sl.DEFAULT_PLAN)
        self.assertEqual(plan.commands, sl.SUPERVISED_COMMANDS)
        self.assertEqual(sl.supervised_commands(6313, 8), frozenset({
            "<1 MAIN>", "</ START 101>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>",
            "<F 6313 1 0>", "<F 6313 0 0>", "<F 6313 2 0>", "<m 6313 0 0>", "<F 6313 8 1>", "<F 6313 8 0>"}))
        self.assertEqual((plan.reserve, plan.start), (None, "</ START 101>"))
        self.assertTrue(plan.via_route)
        self.assertEqual(sl.CLEAR_SEQUENCE, ("<0>", "</ KILL ALL>", "<!>", "<m 6313 0 0>", "</ FREE 1>"))
        self.assertEqual(sl.STOP_SEQUENCE, ("</ KILL ALL>", "<!>", None, "<0>", "</ FREE 1>", "<m 6313 0 0>",
                                            "<F 6313 1 0>", "<F 6313 0 0>", "<F 6313 2 0>"))
        self.assertEqual((sl.MUTE_ON, sl.MUTE_OFF, sl.START), ("<F 6313 8 1>", "<F 6313 8 0>", "</ START 101>"))
        # The roster's checked mute for 6313 is the F8 the lap has always sent.
        self.assertEqual(sl.plan_for(6313, sl.roster_locos()), sl.DEFAULT_PLAN)

    def test_other_locos_get_exact_commands_for_their_cab(self) -> None:
        roster = sl.roster_locos()
        self.assertEqual(sorted(roster), [645, 688, 3176, 6313])
        for cab in (3176, 645, 688):
            with self.subTest(cab=cab):
                plan = sl.plan_for(cab, roster)
                self.assertEqual(plan.commands, frozenset({
                    "<1 MAIN>", "</ RESERVE 1>", f"</ START {cab} 201>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>",
                    f"<F {cab} 1 0>", f"<F {cab} 0 0>", f"<F {cab} 2 0>", f"<m {cab} 0 0>"}))
                self.assertEqual((plan.reserve, plan.start), ("</ RESERVE 1>", f"</ START {cab} 201>"))
                self.assertFalse(plan.via_route)
                self.assertIsNone(plan.mute_on)
                self.assertNotIn("</ START 101>", plan.commands)       # never route 101 (it sends 6313)
                # The stop and clear sequences are 6313's, in the same order, with this cab.
                swap = lambda c: c if c is None else c.replace("6313", str(cab))
                self.assertEqual(plan.stop_sequence, tuple(swap(c) for c in sl.STOP_SEQUENCE))
                self.assertEqual(plan.clear_sequence, tuple(swap(c) for c in sl.CLEAR_SEQUENCE))
                self.assertFalse(any("6313" in c for c in plan.commands))

    def test_no_turnout_or_throttle_command_in_any_plan(self) -> None:
        roster = sl.roster_locos()
        for cab in roster:
            for command in sl.plan_for(cab, roster).commands:
                with self.subTest(cab=cab, command=command):
                    self.assertFalse(command.startswith(("<T", "<t", "</ THROW", "</ CLOSE")))

    def test_mute_only_where_the_roster_has_one(self) -> None:
        plan = sl.lap_plan(645, 7)
        self.assertEqual((plan.mute_on, plan.mute_off), ("<F 645 7 1>", "<F 645 7 0>"))
        self.assertIn("<F 645 7 1>", plan.commands)
        self.assertFalse(any(c.startswith("<F 6313 8") for c in sl.lap_plan(6313, None).commands))

    def test_bad_cabs_refused(self) -> None:
        for bad in (0, 10240, -1, True, "3176", 3176.0):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sl.lap_plan(bad)
        for bad in (-1, 69, True, "8"):
            with self.subTest(mute=bad), self.assertRaises(ValueError):
                sl.lap_plan(3176, bad)

    def test_loco_not_in_the_roster_is_refused(self) -> None:
        roster = sl.roster_locos()
        for bad in (1234, 3, 10239, True, "3176", None):
            with self.subTest(bad=bad), self.assertRaisesRegex(sl.Aborted, "not in kitt/locos/roster.toml"):
                sl.plan_for(bad, roster)

    def test_unusable_roster_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = pathlib.Path(tmp) / "roster.toml"
            with self.assertRaisesRegex(sl.Aborted, "no locos"):
                sl.roster_locos(missing)
            missing.write_text('[[locos]]\nid = 3176\nmute = "F8"\n', encoding="utf-8")
            with self.assertRaisesRegex(sl.Aborted, "cannot be used"):
                sl.roster_locos(missing)

    def test_supervised_transport_takes_only_the_chosen_locos_commands(self) -> None:
        plan = sl.plan_for(3176, sl.roster_locos())
        t = dcc.SupervisedSerialTransport("/nonexistent/port", allowed_commands=plan.commands, arm_live=True)
        for command in ["</ START 101>", "</ START 201>", "</ START 645 201>", "</ START 3176 202>",
                        "<F 6313 8 1>", "<F 3176 8 1>", "<F 3176 1 1>", "<t 1 3176 25 1>", "</ RESERVE 2>",
                        "<T 1 1>", "</ START 3176 201> ", "</ RESERVE 1 >"]:
            with self.subTest(command=command), self.assertRaises(dcc.CommandRefused):
                t.send_command(command)
        for command in ("</ RESERVE 1>", "</ START 3176 201>"):
            with self.subTest(command=command), self.assertRaises(dcc.LinkDown):   # past the check, port closed
                t.send_command(command)

    def test_the_serial_allowlist_is_not_used_or_changed(self) -> None:
        # SupervisedSerialTransport checks only its exact commands, so ALLOWED_PATTERNS needs nothing new.
        self.assertEqual([p.pattern for p in dcc.ALLOWED_PATTERNS],
                         [r"^</ START [0-9]{1,5}>$", r"^<Q>$", r"^<S>$", r"^<R>$"])
        for command in ("</ RESERVE 1>", "</ START 3176 201>"):
            with self.subTest(command=command), self.assertRaises(dcc.CommandRefused):
                dcc.check_allowed(command)


class OtherLocoRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(100.0)
        self.plan = sl.plan_for(3176, sl.roster_locos())
        self.stop = [c for c in self.plan.stop_sequence if c is not None]

    def transport(self, **kw):
        kw.setdefault("start_reply", "<l 3176 0 128 1>")
        return FakeTransport(self.clock, start_command=self.plan.start, **kw)

    def lap(self, t, *replies, **kw):
        return sl.SupervisedLap(t, LAP_MS, ask=answers(*replies), say=kw.pop("say", lambda m: None),
                                clock=self.clock, sleep=lambda s: None, logger=QUIET, plan=self.plan, **kw)

    def test_start_is_reserve_then_start_cab_201(self) -> None:
        t = self.transport()
        self.assertEqual(self.lap(t, "ON", "GO").run(), "completed")
        self.assertEqual(t.sent, list(self.plan.clear_sequence) + ["<1 MAIN>", "</ RESERVE 1>", "</ START 3176 201>"]
                         + self.stop)
        self.assertGreaterEqual(self.clock.now - t.started_at, sl.expected_run_s(LAP_MS) + sl.MARGIN_S)

    def test_start_evidence_is_the_chosen_cab(self) -> None:
        # A report for another loco (6313) is not the sign that 3176's lap started.
        t = self.transport(start_reply="<l 6313 0 128 1>")
        with self.assertRaisesRegex(sl.Aborted, "no <l 3176"):
            self.lap(t, "ON", "GO").run()
        self.assertEqual(t.sent[-len(self.stop):], self.stop)

    def test_refused_reserve_means_no_start(self) -> None:
        t = self.transport(reserve_reply="<X>")
        with self.assertRaisesRegex(sl.Aborted, r"refused </ RESERVE 1>"):
            self.lap(t, "ON", "GO").run()
        self.assertNotIn(self.plan.start, t.sent)
        self.assertEqual(t.sent[-len(self.stop):], self.stop)          # FREE 1 and power off on the way out
        self.assertIn("</ FREE 1>", t.sent[-len(self.stop):])

    def test_rejected_start(self) -> None:
        t = self.transport(start_reply="<X>")
        with self.assertRaisesRegex(sl.Aborted, "SEQUENCE 201"):
            self.lap(t, "ON", "GO").run()
        self.assertEqual(t.sent[-len(self.stop):], self.stop)

    def test_ctrl_c_runs_this_locos_stop_sequence(self) -> None:
        t = self.transport(interrupt_after=10.0)
        with self.assertRaises(KeyboardInterrupt):
            self.lap(t, "ON", "GO").run()
        self.assertEqual(t.sent[-len(self.stop):], self.stop)
        self.assertIn("<m 3176 0 0>", self.stop)

    def test_no_mute_function_means_no_mute_commands(self) -> None:
        with self.assertRaises(ValueError):
            self.lap(self.transport(), "ON", "GO", mute=True)
        control = FakeControl(self.clock, [(0.0, True), (150.0, False), (170.0, True)])
        t = self.transport()
        r = self.lap(t, "ON", "GO", control=control)
        self.assertEqual(r.run(), "completed")
        self.assertFalse(any(c.startswith("<F 3176 8") or c.startswith("<F 6313") for c in t.sent))
        self.assertIsNone(r.mute)

    def test_preflight_has_no_mute_question_and_checks_turnouts(self) -> None:
        said, muted = [], []
        layout, names, mute = sl.preflight(answers("Y"), said.append, layout="test", name="Matt",
                                           on_mute=muted.append, plan=self.plan)
        self.assertEqual((layout, names, mute, muted), ("test", ["Matt"], None, []))
        self.assertIn(sl.no_mute_note(3176), said)
        self.assertIn("No mute function known for 3176", sl.no_mute_note(3176))
        checklist = sl.checklist_text(3176)
        self.assertIn(checklist, said)
        self.assertIn("Loco 3176 is on the main loop", checklist)
        self.assertIn("Turnouts 1 and 2 are closed", checklist)
        self.assertNotIn("Turnouts", sl.TEST_CHECKLIST)                   # 6313: ROUTE 101 closes them

    def test_full_layout_asks_the_turnout_check(self) -> None:
        asked = []

        def ask(prompt, default=""):
            asked.append(prompt)
            return {"Second person's name: ": "Sam"}.get(prompt, default or "y")

        self.assertEqual(sl.preflight(ask, lambda m: None, layout="full", name="Matt", plan=self.plan),
                         ("full", ["Matt", "Sam"], None))
        self.assertTrue(any("turnouts 1 and 2 closed" in p for p in asked))
        self.assertFalse(any("Mute" in p for p in asked))
        self.assertEqual(len(asked), 7)   # second name, e-stop, loco, turnouts, loop clear, watching, open port
        with self.assertRaises(sl.Aborted):
            sl.preflight(answers("Sam", "y", "y", "n"), lambda m: None, layout="full", name="Matt", plan=self.plan)


class LapLocoWordingTests(unittest.TestCase):
    """The lap terminal names the loco it drives, and says that another loco's <l N ...> report is ignored."""

    def test_first_line(self) -> None:
        self.assertEqual(sl.lap_loco_line(645, "BC Rail 645"), "LAP LOCO: 645 (BC Rail 645)")
        self.assertEqual(sl.lap_loco_line(645), "LAP LOCO: 645")

    def test_roster_names(self) -> None:
        self.assertEqual(sl.roster_name(645), "BC Rail 645")
        self.assertEqual(sl.roster_name(6313), "Kokanee Express 1")
        self.assertEqual(sl.roster_name(1234), "")
        self.assertEqual(sl.roster_name(645, path=REPO / "no-such-roster.toml"), "")

    def test_on_and_go_prompts_name_the_loco(self) -> None:
        self.assertIn("Type ON to switch on track power for the lap with loco 645", sl.on_prompt(645))
        self.assertIn("Type GO to start the lap with loco 645", sl.go_prompt(645))
        self.assertNotIn("GO", sl.on_prompt(645))       # tests and people tell the two prompts apart

    def test_other_locos_reports_are_marked_ignored(self) -> None:
        self.assertIn("not the lap loco 645: ignored", sl.other_loco_note("<l 6313 0 128 1>", 645))
        self.assertEqual(sl.other_loco_note("<l 645 0 128 1>", 645), "")
        self.assertEqual(sl.other_loco_note("<p1 MAIN>", 645), "")

    def test_run_asks_with_the_plans_loco(self) -> None:
        clock = FakeClock(100.0)
        plan = sl.plan_for(645, sl.roster_locos())
        t = FakeTransport(clock, start_command=plan.start, start_reply="<l 645 0 128 1>")
        asked = []

        def ask(prompt, default=""):
            asked.append(prompt)
            return default
        r = sl.SupervisedLap(t, LAP_MS, ask=ask, say=lambda m: None, clock=clock, sleep=lambda s: None,
                             logger=QUIET, plan=plan)
        self.assertEqual(r.run(), "completed")
        self.assertEqual(asked, [sl.on_prompt(645), sl.go_prompt(645)])


class SharedStartTests(unittest.TestCase):
    """The boot/restart-wait/clear/ON block moved into SupervisedLap._power_on (shared with the supervised drive,
    2026-12-11). The lap must send exactly the same bytes, at the same times, as before the move."""

    def run_lap(self, transport_kw=None, replies=("ON", "GO"), **kw):
        clock = FakeClock(100.0)
        t = FakeTransport(clock, **(transport_kw or {}))
        asked = []
        it = iter(replies)

        def ask(prompt, default=""):
            asked.append((prompt, default))
            return next(it)
        r = sl.SupervisedLap(t, LAP_MS, ask=ask, say=lambda m: None, clock=clock, sleep=lambda s: None,
                             logger=QUIET, **kw)
        return r, t, clock, asked

    def test_lap_sent_sequence_is_byte_identical(self) -> None:
        r, t, clock, asked = self.run_lap(mute=True)
        self.assertEqual(r.run(), "completed")
        self.assertEqual(t.sent, [
            "<0>", "</ KILL ALL>", "<!>", "<m 6313 0 0>", "</ FREE 1>", "<1 MAIN>", "<F 6313 8 1>", "</ START 101>",
            "</ KILL ALL>", "<!>", "<0>", "</ FREE 1>", "<m 6313 0 0>", "<F 6313 1 0>", "<F 6313 0 0>",
            "<F 6313 2 0>"])
        self.assertEqual("".join(t.sent).encode("ascii"),
                         b"<0></ KILL ALL><!><m 6313 0 0></ FREE 1><1 MAIN><F 6313 8 1></ START 101></ KILL ALL>"
                         b"<!><0></ FREE 1><m 6313 0 0><F 6313 1 0><F 6313 0 0><F 6313 2 0>")
        self.assertAlmostEqual(clock.now, 169.5)    # same timing as before the move
        self.assertEqual(asked, [(sl.on_prompt(6313), "ON"), (sl.go_prompt(6313), "GO")])   # same prompts

    def test_restart_and_other_loco_sequences_are_byte_identical(self) -> None:
        r, t, clock, _ = self.run_lap({"boot": ["<* License GPLv3 fsf.org (c) dcc-ex.com *>", "<p0>"]})
        self.assertEqual(r.run(), "completed")
        self.assertTrue(r.restarted_on_open)
        self.assertEqual(t.sent, [
            "<0>", "</ KILL ALL>", "<!>", "<m 6313 0 0>", "</ FREE 1>", "<1 MAIN>", "</ START 101>",
            "</ KILL ALL>", "<!>", "<0>", "</ FREE 1>", "<m 6313 0 0>", "<F 6313 1 0>", "<F 6313 0 0>",
            "<F 6313 2 0>"])
        self.assertAlmostEqual(clock.now, 168.5)
        plan = sl.lap_plan(645, None)
        r, t, clock, _ = self.run_lap({"start_command": plan.start, "start_reply": "<l 645 0 128 1>"}, plan=plan)
        self.assertEqual(r.run(), "completed")
        self.assertEqual(t.sent, [
            "<0>", "</ KILL ALL>", "<!>", "<m 645 0 0>", "</ FREE 1>", "<1 MAIN>", "</ RESERVE 1>", "</ START 645 201>",
            "</ KILL ALL>", "<!>", "<0>", "</ FREE 1>", "<m 645 0 0>", "<F 645 1 0>", "<F 645 0 0>", "<F 645 2 0>"])
        self.assertAlmostEqual(clock.now, 169.5)

    def test_cancel_and_overload_at_power_on_unchanged(self) -> None:
        r, t, clock, _ = self.run_lap(replies=("no",))
        with self.assertRaisesRegex(sl.Aborted, "power-on not confirmed"):
            r.run()
        self.assertEqual(t.sent, CLEAR + STOP)
        self.assertAlmostEqual(clock.now, 104.0)
        r, t, clock, _ = self.run_lap({"after_power": ["<* TRACK A POWER OVERLOAD *>"]})
        with self.assertRaisesRegex(sl.Aborted, "overload or fault after power-on"):
            r.run()
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON] + STOP)
        self.assertAlmostEqual(clock.now, 105.0)

    def test_lap_handles_the_same_signals(self) -> None:
        self.assertEqual(sl.RUN_SIGNALS, (signal.SIGINT, signal.SIGTERM, signal.SIGHUP))
        self.assertEqual(sl.SupervisedLap.HANDLED_SIGNALS, sl.RUN_SIGNALS)
        self.assertNotIn(signal.SIGQUIT, sl.SupervisedLap.HANDLED_SIGNALS)

    def test_exclusive_defaults_to_false(self) -> None:
        import inspect

        self.assertIs(inspect.signature(dcc.SupervisedSerialTransport).parameters["exclusive"].default, False)
        t = dcc.SupervisedSerialTransport("/nonexistent/ttyKITT", allowed_commands=sl.SUPERVISED_COMMANDS)
        self.assertIs(t._exclusive, False)      # nothing is opened: the transport is not armed
        t = dcc.SupervisedSerialTransport("/nonexistent/ttyKITT", allowed_commands=sl.SUPERVISED_COMMANDS,
                                          exclusive=True)
        self.assertIs(t._exclusive, True)


class FakeTty(io.StringIO):
    def isatty(self):
        return True


class CommandLineTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("DISPATCH_MAP_FILE", None)
        os.environ["KITT_OPERATOR"] = "Matt"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = pathlib.Path(self.tmp.name) / "laps.log"
        self.mute_state = pathlib.Path(self.tmp.name) / "mute_state.json"
        os.environ["KITT_LAP_CONTROL_SOCKET"] = str(pathlib.Path(self.tmp.name) / "lap-control.sock")
        self.clock = FakeClock(0.0)
        self.transport = FakeTransport(self.clock)

    def run_cli(self, replies, stdin=None, extra=(), lamp=False):
        out, err = io.StringIO(), io.StringIO()
        made = []

        def fake_transport(port, baud, timeout, **kw):
            made.append((port, baud, kw))
            return self.transport

        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            stack.enter_context(mock.patch.object(sys, "stdin", stdin if stdin is not None else FakeTty()))
            stack.enter_context(mock.patch("builtins.input", answers(*replies)))
            stack.enter_context(mock.patch.object(ls.dcc, "SupervisedSerialTransport", fake_transport))
            stack.enter_context(mock.patch.object(ls.sl, "SupervisedLap",
                                                  functools.partial(sl.SupervisedLap, clock=self.clock,
                                                                    sleep=lambda s: None)))
            argv = ["supervised", "--map", str(EXAMPLE_MAP), "--port", "/dev/ttyUSB0",
                    "--log", str(self.log), "--mute-state", str(self.mute_state), *extra]
            if lamp:
                argv.append("--lamp")      # FeedLamp is mocked in every test that asks for the lamp
            code = ls.main(argv)
        return code, out.getvalue(), err.getvalue(), made

    def test_lamp_failure_does_not_stop_the_lap(self) -> None:
        with mock.patch.object(ls.pl, "FeedLamp") as lamp_cls:
            lamp_cls.return_value.open.side_effect = ConnectionRefusedError("mega_feed is not running")
            code, out, _, _ = self.run_cli(["N", "y", "ON", "GO"], lamp=True)
        self.assertEqual(code, 0)
        self.assertIn("Track-power lamp not running", out)
        self.assertEqual(self.transport.sent, CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sl.START] + STOP)

    def test_no_lamp_unless_asked(self) -> None:
        with mock.patch.object(ls.pl, "FeedLamp") as lamp_cls:
            code, out, _, _ = self.run_cli(["N", "y", "ON", "GO"])
        self.assertEqual(code, 0)
        lamp_cls.assert_not_called()                 # the Mega's port stays with the sensor feed
        self.assertNotIn("Track-power lamp", out)

    def test_lamp_is_released_at_the_end_of_the_lap(self) -> None:
        with mock.patch.object(ls.pl, "FeedLamp") as lamp_cls:
            code, _, _, _ = self.run_cli(["N", "y", "ON", "GO"], lamp=True)
        self.assertEqual(code, 0)
        lamp_cls.assert_called_once_with(None)         # mega_feed's default lamp socket, never the Mega's port
        lamp_cls.return_value.open.assert_called_once()
        lamp_cls.return_value.close.assert_called_once()

    def test_lamp_socket_can_be_chosen(self) -> None:
        with mock.patch.object(ls.pl, "FeedLamp") as lamp_cls:
            code, _, _, _ = self.run_cli(["N", "y", "ON", "GO"], extra=("--lamp-socket", "/tmp/x.sock"), lamp=True)
        self.assertEqual(code, 0)
        lamp_cls.assert_called_once_with("/tmp/x.sock")

    def test_full_supervised_run(self) -> None:
        code, out, _, made = self.run_cli(["N", "y", "ON", "GO"])
        self.assertEqual(code, 0)
        self.assertEqual(made[0][0], "/dev/ttyUSB0")
        self.assertEqual(made[0][2]["allowed_commands"], sl.SUPERVISED_COMMANDS)
        self.assertTrue(made[0][2]["arm_live"])
        self.assertEqual(self.transport.sent, CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sl.START] + STOP)
        self.assertIn("confirmed track power is off", out)
        self.assertIn("layout=test operators=Matt checklist=typed mute=N result=completed", self.log.read_text())

    def test_mute_sends_f8_on_after_power_on_and_before_start(self) -> None:
        code, out, _, _ = self.run_cli(["Y", "y", "ON", "GO"])
        self.assertEqual(code, 0)
        self.assertEqual(self.transport.sent, CLEAR + [sl.POWER_ON, sl.MUTE_ON, sl.START] + STOP)
        self.assertNotIn(sl.MUTE_OFF, self.transport.sent)   # the stop sequence leaves the mute as chosen
        self.assertIn("mute=Y", self.log.read_text())

    def test_saved_mute_is_the_default_and_the_answer_is_saved(self) -> None:
        from services.pi_services import kitt_mute as km
        km.write_state(True, "KITT LINK", self.mute_state)
        seen = []

        def fake_ask(prompt, default=""):
            seen.append(default)
            return default or "Matt"

        with mock.patch.object(ls, "ask_with_default", fake_ask):
            code, out, _, _ = self.run_cli([])
        self.assertEqual(code, 0)
        self.assertEqual(seen[0], "Y")                       # the Mute question starts at the saved setting
        self.assertIn(sl.MUTE_ON, self.transport.sent)
        saved, problem = km.read_state(self.mute_state)
        self.assertEqual((saved.muted, saved.by, problem), (True, "supervised lap (Matt)", ""))
        self.assertIn("mute=Y", self.log.read_text())

    def test_typed_answer_is_saved_for_the_mute_button(self) -> None:
        from services.pi_services import kitt_mute as km
        code, _, _, _ = self.run_cli(["N", "y", "ON", "GO"])
        self.assertEqual(code, 0)
        self.assertFalse(km.read_state(self.mute_state)[0].muted)

    def test_mute_button_reaches_the_running_lap(self) -> None:
        from services.pi_services import kitt_mute as km
        original = self.transport.send_command

        def send(command):
            original(command)
            if command == sl.START:      # KITT LINK's button, pressed while the lap runs
                self.assertTrue(km.send_request(True))
        self.transport.send_command = send
        code, out, _, _ = self.run_cli(["N", "y", "ON", "GO"])
        self.assertEqual(code, 0)
        start = self.transport.sent.index(sl.START)
        self.assertEqual(self.transport.sent[start + 1], sl.MUTE_ON)
        self.assertIn("mute=Y", self.log.read_text())       # the log records the mute as it ended
        self.assertFalse(os.path.exists(os.environ["KITT_LAP_CONTROL_SOCKET"]))   # closed after the lap
        self.assertFalse(km.send_request(False))            # nobody listening any more

    def test_button_press_before_the_typed_answer_is_dropped(self) -> None:
        from services.pi_services import kitt_mute as km
        sent_early = []

        def fake_ask(prompt, default=""):
            if "Mute" in prompt:
                sent_early.append(km.send_request(True))      # pressed while the question is on screen
                return "N"                                    # ...but the person then types N
            return default or "Matt"

        with mock.patch.object(ls, "ask_with_default", fake_ask):
            code, _, _, _ = self.run_cli([])
        self.assertEqual((code, sent_early), (0, [True]))
        self.assertNotIn(sl.MUTE_ON, self.transport.sent)

    def test_button_press_after_the_answer_reaches_the_lap(self) -> None:
        from services.pi_services import kitt_mute as km

        def fake_ask(prompt, default=""):
            if "Open the port" in prompt:                     # the Mute question was already answered N
                km.write_state(True, "KITT LINK", self.mute_state)   # what KITT LINK's button does
                self.assertTrue(km.send_request(True))
            return default or "Matt"

        with mock.patch.object(ls, "ask_with_default", fake_ask):
            code, _, _, _ = self.run_cli([])
        self.assertEqual(code, 0)
        power = self.transport.sent.index(sl.POWER_ON)
        self.assertEqual(self.transport.sent[power + 1], sl.MUTE_ON)     # applied at power-on
        self.assertTrue(km.read_state(self.mute_state)[0].muted)          # and the button's setting stands
        self.assertIn("mute=Y", self.log.read_text())

    def test_second_lap_does_not_overwrite_the_setting(self) -> None:
        from services.pi_services import kitt_mute as km
        km.write_state(True, "KITT LINK", self.mute_state)
        first = km.ControlListener()                          # another lap is already listening
        first.open()
        self.addCleanup(first.close)
        code, out, _, _ = self.run_cli(["N", "y", "ON", "GO"])
        self.assertIn("cannot reach this lap", out)
        self.assertTrue(km.read_state(self.mute_state)[0].muted)          # this lap's N was not saved

    def test_prompts_have_their_defaults_pre_typed(self) -> None:
        seen = []

        def fake_ask(prompt, default=""):
            seen.append((prompt.strip(), default))
            return default or "Matt"

        with mock.patch.object(ls, "ask_with_default", fake_ask):
            code, out, _, _ = self.run_cli([])
        self.assertEqual(code, 0)
        self.assertEqual([d for _, d in seen], ["N", "Y", "ON", "GO"])   # mute, checklist, ON, GO
        self.assertTrue(all("(Y/N)" in p for p, d in seen if d in ("Y", "N")))

    def test_short_during_lap_is_logged_as_cancelled(self) -> None:
        self.transport.during_lap = [(10.0, SHORT_START[2])] + [(10.5 + i, FAULT_AGAIN) for i in range(8)]
        code, out, _, _ = self.run_cli(["N", "y", "ON", "GO"])
        self.assertEqual(code, 1)
        self.assertIn("Lap cancelled: a short or overload on the track did not clear within 5 s", out)
        self.assertIn("confirmed track power is off", out)
        self.assertIn("result=cancelled: a short or overload", self.log.read_text())

    def test_checked_run_asks_only_mute_on_and_go(self) -> None:
        code, out, _, _ = self.run_cli(["N", "ON", "GO"], extra=["--checked"])
        self.assertEqual(code, 0)
        self.assertEqual(self.transport.sent, CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sl.START] + STOP)
        self.assertIn(sl.TEST_CHECKLIST, out)
        self.assertIn("checklist=flag mute=N result=completed", self.log.read_text())

    def test_name_flag_overrides_kitt_operator(self) -> None:
        code, _, _, _ = self.run_cli(["N", "ON", "GO"], extra=["--checked", "--name", "Sam"])
        self.assertEqual(code, 0)
        self.assertIn("operators=Sam ", self.log.read_text())

    def test_full_layout_refuses_checked(self) -> None:
        code, out, _, made = self.run_cli([], extra=["--layout", "full", "--checked"])
        self.assertEqual(code, 1)
        self.assertEqual(made, [])
        self.assertIn("Nothing was sent", out)

    def test_cancel_before_open_sends_nothing(self) -> None:
        code, out, _, made = self.run_cli(["N", "n"])
        self.assertEqual(code, 1)
        self.assertEqual(made, [])
        self.assertFalse(self.transport.opened)
        self.assertIn("Nothing was sent", out)
        self.assertFalse(self.log.exists())

    def test_cancel_after_open_is_logged(self) -> None:
        code, out, _, _ = self.run_cli(["N", "y", "no"])
        self.assertEqual(code, 1)
        self.assertEqual(self.transport.sent, CLEAR + STOP)
        self.assertIn("result=cancelled", self.log.read_text())

    def test_other_loco_from_the_command_line(self) -> None:
        from services.pi_services import kitt_mute as km
        from services.pi_services import link_schedule as lsc
        plan = sl.plan_for(3176, sl.roster_locos())
        stop = [c for c in plan.stop_sequence if c is not None]
        self.transport = FakeTransport(self.clock, start_command=plan.start, start_reply="<l 3176 0 128 1>")
        listening = []
        original = self.transport.send_command

        def send(command):
            original(command)
            if command == plan.start:           # KITT LINK's MUTE button, pressed while the lap runs
                listening.append(km.send_request(True))
        self.transport.send_command = send
        code, out, _, made = self.run_cli(["y", "ON", "GO"], extra=["--loco", "3176"])   # no Mute question
        self.assertEqual(code, 0)
        self.assertEqual(made[0][2]["allowed_commands"], plan.commands)
        self.assertEqual(self.transport.sent, list(plan.clear_sequence)
                         + ["<1 MAIN>", "</ RESERVE 1>", "</ START 3176 201>"] + stop)
        self.assertEqual(listening, [False])     # no MUTE button listener: 3176 has no checked mute function
        self.assertIn("No mute function known for 3176", out)
        self.assertIn("Turnouts 1 and 2 are closed", out)
        self.assertIn("started for loco 3176 after the Pi reserves block 1", out)
        self.assertFalse(self.mute_state.exists())
        self.assertIn("operators=Matt loco=3176 checklist=typed mute=unknown result=completed", self.log.read_text())
        runs = lsc.read_supervised(self.log)     # KITT LINK still reads the line
        self.assertEqual((len(runs), runs[0].completed, runs[0].operators), (1, True, "Matt"))

    def test_loco_not_in_the_roster_is_refused_before_anything_opens(self) -> None:
        for loco in ("1234", "0"):
            with self.subTest(loco=loco):
                code, out, err, made = self.run_cli([], extra=["--loco", loco])
                self.assertEqual(code, 2)
                self.assertEqual(made, [])
                self.assertFalse(self.transport.opened)
                self.assertEqual(self.transport.sent, [])
                self.assertIn("not in kitt/locos/roster.toml", err)
                self.assertIn("Nothing was opened or sent", err)
                self.assertFalse(self.log.exists())
                self.assertFalse(os.path.exists(os.environ["KITT_LAP_CONTROL_SOCKET"]))

    def test_lap_loco_is_the_first_line_and_named_in_on_and_go(self) -> None:
        # The owner chose 645 and only 645 was on the track: the terminal must say 645 before anything else.
        plan = sl.plan_for(645, sl.roster_locos())
        self.transport = FakeTransport(self.clock, start_command=plan.start, start_reply="<l 645 0 128 1>")
        original = self.transport.send_command

        def send(command):
            original(command)
            if command == sl.ESTOP_ALL:         # the CSB1 reports the locos it already knows after <!>
                self.transport.queue.extend(["<l 6313 0 128 1>", "<l 645 0 128 0>"])
        self.transport.send_command = send
        seen = []

        def fake_ask(prompt, default=""):
            seen.append(prompt)
            return default or "Matt"

        with mock.patch.object(ls, "ask_with_default", fake_ask):
            code, out, _, made = self.run_cli([], extra=["--loco", "645"])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "LAP LOCO: 645 (BC Rail 645)")
        self.assertLess(out.index("LAP LOCO: 645"), out.index("Route Overview"))
        self.assertEqual(made[0][2]["allowed_commands"], plan.commands)
        self.assertEqual(self.transport.sent, list(plan.clear_sequence)
                         + ["<1 MAIN>", "</ RESERVE 1>", "</ START 645 201>"] + [c for c in plan.stop_sequence if c])
        self.assertNotIn("6313", " ".join(self.transport.sent))
        self.assertIn(sl.on_prompt(645), seen)
        self.assertIn(sl.go_prompt(645), seen)
        self.assertIn("CSB1: <l 6313 0 128 1>  (the CSB1's status of loco 6313, not the lap loco 645: ignored)", out)
        self.assertIn("CSB1: <l 645 0 128 0>\n", out)              # the lap loco's own report: no note
        self.assertIn("loco=645 ", self.log.read_text())

    def test_default_lap_names_6313_first(self) -> None:
        code, out, _, _ = self.run_cli(["N", "y", "ON", "GO"])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "LAP LOCO: 6313 (Kokanee Express 1)")

    def test_needs_a_terminal(self) -> None:
        code, _, err, made = self.run_cli([], stdin=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("needs a terminal", err)
        self.assertEqual(made, [])


if __name__ == "__main__":
    unittest.main()
