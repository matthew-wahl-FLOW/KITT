"""Unit tests for the supervised drive (supervised_drive.py). No hardware and no device: the in-process
FakeCSB1 on a fake clock, scripted keys, a fake termios, and pipes for the key reader. Nothing here opens
a serial port or a terminal device.
"""

import ast
import contextlib
import dataclasses
import functools
import io
import logging
import os
import pathlib
import signal
import sys
import tempfile
import termios
import threading
import time
import unittest
from unittest import mock

from services.pi_services import dccex_serial as dcc
from services.pi_services import lap_scheduler as ls
from services.pi_services import link_decode as ld
from services.pi_services import supervised_drive as sd
from services.pi_services import supervised_lap as sl
from services.pi_services import throttle_modes as tm   # read-only import: the speed format must match

REPO = pathlib.Path(__file__).resolve().parents[2]
PI = REPO / "services" / "pi_services"
EXAMPLE_MAP = REPO / "services" / "dispatch" / "map.example.toml"

QUIET = logging.getLogger("kitt.test.supervised_drive")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False

PLAN = sd.DRIVE_PLAN

# Approved by the owner on 2026-12-11: every command the supervised drive may send to the CSB1, exactly.
# Loco 6313 only; <t 6313 N 1> for N = 0, 4, ..., 24 and <m 6313 120 56> are new, the rest is the lap's set for
# 6313 without its start. Any change to this set needs the owner's say-so (and a new approval date).
APPROVED_DRIVE_COMMANDS = frozenset({
    "<t 6313 0 1>", "<t 6313 4 1>", "<t 6313 8 1>", "<t 6313 12 1>", "<t 6313 16 1>", "<t 6313 20 1>",
    "<t 6313 24 1>", "<m 6313 120 56>",
    "<1 MAIN>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>", "<m 6313 0 0>",
    "<F 6313 1 0>", "<F 6313 0 0>", "<F 6313 2 0>", "<F 6313 8 1>", "<F 6313 8 0>"})
# Approved by the owner on 2026-12-11 ("645 is on the track not 6313. allow for changing speed up to 60"): loco
# 645, <t 645 N 1> for N = 0, 4, ..., 60 and <m 645 120 56>; the rest is the lap's set for 645 (no mute: 645's
# mute function is not known) without its start or its </ RESERVE 1>. Any change needs the owner's say-so.
APPROVED_645_DRIVE_COMMANDS = frozenset(
    {f"<t 645 {n} 1>" for n in range(0, 61, 4)} | {
        "<m 645 120 56>",
        "<1 MAIN>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>", "<m 645 0 0>",
        "<F 645 1 0>", "<F 645 0 0>", "<F 645 2 0>"})
PLAN_645 = sd.DRIVE_PLANS[645]
STOP_645 = [c for c in PLAN_645.lap.stop_sequence if c is not None]
CLEAR = list(sl.CLEAR_SEQUENCE)
STOP = [c for c in sl.STOP_SEQUENCE if c is not None]
T0, T4, T8, T12, T24 = (PLAN.speed(n) for n in (0, 4, 8, 12, 24))
TO_24 = [(float(n), sd.KEY_UP) for n in range(6)]     # six Up presses, one a second: step 24 at 5 s


def loco_line(step, forward=True, estop=False, functions=0):
    raw = 1 if estop else (step + 1 if step else 0)
    return f"<l 6313 0 {(0x80 if forward else 0) | raw} {functions}>"


class FakeClock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeKeys:
    """Keys at set times after the first read (the first drive tick, right after GO). A callable entry is
    called instead (it may raise, like a signal handler would, or inject a CSB1 line)."""

    def __init__(self, clock, schedule=()) -> None:
        self.clock = clock
        self.schedule = sorted(schedule, key=lambda item: item[0])
        self.t0 = None

    def read(self):
        if self.t0 is None:
            self.t0 = self.clock.now
        keys = []
        while self.schedule and self.schedule[0][0] <= self.clock.now - self.t0 + 1e-9:
            _, key = self.schedule.pop(0)
            if callable(key):
                key()
            else:
                keys.append(key)
        return keys


def every(key, start, stop, step):
    out, t = [], start
    while t < stop:
        out.append((t, key))
        t += step
    return out


class RecordingTerminal:
    """A stand-in for TerminalMode that records what had been sent when it was entered and left."""

    def __init__(self, transport) -> None:
        self.t = transport
        self.entered_at = self.left_at = None

    def __enter__(self):
        self.entered_at = list(self.t.sent)
        return self

    def __exit__(self, *exc):
        self.left_at = list(self.t.sent)

    def restore(self):
        pass


class FakeControl:
    """KITT LINK's MUTE button: poll() returns the request once ``when()`` is true."""

    def __init__(self, when, request) -> None:
        self.when, self.request = when, request
        self.given = False

    def poll(self):
        if not self.given and self.when():
            self.given = True
            return self.request
        return None


class DriveCase(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(100.0)
        self.said = []
        self.asked = []

    def make(self, keys=(), replies=("ON", "GO"), mute=False, plan=None, **kw):
        if plan is not None:
            kw["plan"] = plan
        plan = PLAN if plan is None else plan
        t = sd.FakeCSB1(plan.commands, wait=self.clock.advance, loco=plan.loco)
        it = iter(replies)

        def ask(prompt, default=""):
            self.asked.append((prompt, default))
            return next(it)

        d = sd.SupervisedDrive(t, ask=ask, say=self.said.append, keys=FakeKeys(self.clock, keys), clock=self.clock,
                               sleep=lambda s: None, logger=QUIET, mute=mute, **kw)
        return d, t

    def speeds(self, t):
        return [c for c in t.sent if c.startswith("<t ")]

    def record(self, t):
        """Note (fake time, command) for every command sent, in self.times."""
        self.times = []
        orig = t.send_command

        def send(command):
            self.times.append((self.clock.now, command))
            orig(command)
        t.send_command = send

    def sent_at(self, command, nth=0):
        return [at for at, c in self.times if c == command][nth]

    def assert_stop_ran(self, t, d=None):
        self.assertEqual(t.sent[-len(STOP):], STOP)
        if d is not None:
            self.assertTrue(d.stop_ok)


# ---- the command list ------------------------------------------------------------------------------------


class DrivePlanTests(unittest.TestCase):
    def test_exact_command_set_approved_2026_12_11(self) -> None:
        # Approved by the owner on 2026-12-11: loco 6313 only, <t 6313 N 1> for N = 0, 4, ..., 24 and
        # <m 6313 120 56> are new; the rest is the lap's set for 6313 without its start. Any change needs the
        # owner's say-so.
        self.assertEqual(sd.APPROVED, "2026-12-11")
        self.assertEqual(PLAN.commands, APPROVED_DRIVE_COMMANDS)
        self.assertEqual(PLAN.lap.commands, PLAN.commands)
        self.assertEqual((PLAN.loco, PLAN.cap, PLAN.notch, PLAN.steps), (6313, 24, 4, (0, 4, 8, 12, 16, 20, 24)))

    def test_speed_format_is_throttle_modes_forward(self) -> None:
        for step in PLAN.steps:
            self.assertEqual(PLAN.speed(step), tm.cmd_speed(6313, step, True))

    def test_never_start_reserve_turnout_reverse_or_above_24(self) -> None:
        for command in PLAN.commands:
            self.assertFalse(command.startswith(("</ START", "</ RESERVE", "<T")), command)
            self.assertNotIn("-1", command)
            if command.startswith("<t "):
                cab, step, direction = command[3:-1].split()
                self.assertEqual((cab, direction), ("6313", "1"))
                self.assertLessEqual(int(step), 24)
        self.assertEqual(PLAN.lap.start, "")
        with self.assertRaises(ValueError):
            PLAN.speed(5)
        with self.assertRaises(ValueError):
            PLAN.speed(28)

    def test_step_24_is_the_laps_speed_byte(self) -> None:
        state = ld.parse_loco("<l 6313 0 153 0>")    # 0x80 | 25
        self.assertEqual((state.forward, state.speed_step), (True, 24))

    def test_only_6313_and_645(self) -> None:
        self.assertEqual(sorted(sd.DRIVE_LIMITS), [645, 6313])
        self.assertEqual(sorted(sd.DRIVE_PLANS), [645, 6313])
        for loco in (3176, 688, 0, True, "6313", "645", 645.0):
            with self.assertRaises(ValueError):
                sd.drive_plan(loco)

    def test_645_exact_command_set_approved_2026_12_11(self) -> None:
        # Approved by the owner on 2026-12-11, in their words below. Any change needs the owner's say-so.
        limits = sd.DRIVE_LIMITS[645]
        self.assertEqual((limits.cap, limits.notch, limits.mute_function, limits.approved), (60, 4, None, "2026-12-11"))
        self.assertEqual(limits.owner_words, "645 is on the track not 6313. allow for changing speed up to 60. shorts "
                                             "will be addressed. right now turnouts set to not short.")
        self.assertEqual(PLAN_645.commands, APPROVED_645_DRIVE_COMMANDS)
        self.assertEqual(PLAN_645.lap.commands, PLAN_645.commands)
        self.assertEqual((PLAN_645.loco, PLAN_645.cap, PLAN_645.notch), (645, 60, 4))
        self.assertEqual(PLAN_645.steps, tuple(range(0, 61, 4)))        # 15 notches of 4 to step 60
        self.assertEqual(PLAN_645.momentum, "<m 645 120 56>")
        self.assertIsNone(PLAN_645.lap.mute_function)
        self.assertEqual((PLAN_645.lap.mute_on, PLAN_645.lap.mute_off), (None, None))

    def test_6313_limits_unchanged(self) -> None:
        limits = sd.DRIVE_LIMITS[6313]
        self.assertEqual((limits.cap, limits.notch, limits.mute_function, limits.approved), (24, 4, 8, "2026-12-11"))
        self.assertEqual(sd.drive_plan(6313), PLAN)

    def test_645_never_start_reserve_turnout_reverse_or_above_60(self) -> None:
        for command in PLAN_645.commands:
            self.assertFalse(command.startswith(("</ START", "</ RESERVE", "<T")), command)
            self.assertNotIn("6313", command)
            if command.startswith("<t "):
                cab, step, direction = command[3:-1].split()
                self.assertEqual((cab, direction), ("645", "1"))
                self.assertLessEqual(int(step), 60)
        self.assertEqual(PLAN_645.lap.start, "")
        for step in (2, 62, 64, 126):
            with self.assertRaises(ValueError):
                PLAN_645.speed(step)

    def test_step_60_speed_byte(self) -> None:
        state = ld.parse_loco("<l 645 0 189 0>")    # 0x80 | 61
        self.assertEqual((state.forward, state.speed_step), (True, 60))

    def test_lap_lists_and_serial_allowlist_unchanged(self) -> None:
        self.assertEqual([p.pattern for p in dcc.ALLOWED_PATTERNS],
                         [r"^</ START [0-9]{1,5}>$", r"^<Q>$", r"^<S>$", r"^<R>$"])
        self.assertEqual(sl.SUPERVISED_COMMANDS, frozenset({
            "<1 MAIN>", "</ START 101>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>",
            "<F 6313 1 0>", "<F 6313 0 0>", "<F 6313 2 0>", "<m 6313 0 0>", "<F 6313 8 1>", "<F 6313 8 0>"}))
        self.assertEqual(PLAN.lap.stop_sequence, sl.STOP_SEQUENCE)
        self.assertEqual(PLAN.lap.clear_sequence, sl.CLEAR_SEQUENCE)

    def test_fake_csb1_takes_only_the_drive_commands(self) -> None:
        t = sd.FakeCSB1(PLAN.commands, wait=lambda s: None)
        t.open()
        for bad in ("</ START 101>", "<t 6313 28 1>", "<t 6313 4 0>", "<t 6313 -1 1>", "<T 1 1>", "</ RESERVE 1>"):
            with self.assertRaises(dcc.CommandRefused):
                t.send_command(bad)
        self.assertEqual(t.sent, [])
        t.send_command(T24)
        self.assertEqual(t.read_line(0), "<l 6313 0 153 0>")


# ---- refusals and the command line ----------------------------------------------------------------------


class FakeTty(io.StringIO):
    def isatty(self):
        return True

    def fileno(self):
        return -1


class BrokenTty(FakeTty):
    """A terminal whose window was closed: once ``broken``, every write fails with EIO."""

    broken = False

    def write(self, text):
        if self.broken:
            raise OSError(5, "Input/output error")
        return super().write(text)


class StallingTty(FakeTty):
    """A terminal that stopped reading: once ``stalled``, every write waits until released."""

    def __init__(self) -> None:
        super().__init__()
        self.stalled = False
        self.release = threading.Event()

    def write(self, text):
        if self.stalled:
            self.release.wait()
        return super().write(text)


class FakeWatchdog:
    def __init__(self, *a, **k):
        self.fired = False
        self.beats = 0
        self.started = self.stopped = 0

    def start(self):
        self.started += 1

    def beat(self):
        self.beats += 1

    def stop(self):
        self.stopped += 1


class FakeGuardianProc:
    """Stands in for the drive_guardian process in the command-line tests: nothing is started."""

    def __init__(self) -> None:
        self.returncode = None
        self.killed = False
        self.pid = -1          # no /proc entry: the stopped-state check finds nothing
        self.hangs = False     # wait() times out until killed (a stopped or stuck guardian)

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None and self.hangs:
            raise sd.subprocess.TimeoutExpired("drive_guardian", timeout)
        return self.returncode


class CommandLineTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "TMUX", "STY", "DISPATCH_MAP_FILE"):
            os.environ.pop(name, None)
        os.environ["KITT_OPERATOR"] = "Pat Example"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.drive_log = pathlib.Path(self.tmp.name) / "drives.log"
        self.lap_log = pathlib.Path(self.tmp.name) / "laps.log"
        self.mute_state = pathlib.Path(self.tmp.name) / "mute_state.json"
        os.environ["KITT_LAP_CONTROL_SOCKET"] = str(pathlib.Path(self.tmp.name) / "lap-control.sock")
        self.clock = FakeClock(0.0)
        self.fakes = []
        self.built = []       # (args, kwargs) of every real-transport construction (live tests: a fake stands in)
        self.prompts = []
        self.opened_paths = []
        self.holders_called = []
        self.remote_parent = None     # what the /proc parent-process check finds (patched: no /proc read)
        self.guardians = []           # (port_fd, loco, log_path, FakeGuardianProc, our copy of its control end)
        self.addCleanup(self._close_guardian_fds)

    def _close_guardian_fds(self) -> None:
        for *_, fd in self.guardians:
            try:
                os.close(fd)
            except OSError:
                pass

    def guardian_heard(self, index=0) -> bytes:
        """What the drive sent its (fake) guardian before closing the control socket."""
        fd = self.guardians[index][-1]
        data = b""
        while True:
            chunk = os.read(fd, 64)
            if not chunk:
                return data
            data += chunk

    def fake_spawn_guardian(self, port_fd, control_fd, loco, log_path):
        mine = os.dup(control_fd)
        os.write(mine, sd.dg.READY)
        proc = FakeGuardianProc()
        self.guardians.append((port_fd, loco, log_path, proc, mine))
        return proc

    def run_cli(self, replies=(), extra=(), stdin=None, stdout=None, keys=(), holders=(), live_fake=None):
        """live_fake: for a live drive, a class like FakeCSB1 built in place of SupervisedSerialTransport (the
        class is patched, so no device is ever opened). Without it, building a real transport fails the test."""
        out = stdout if stdout is not None else FakeTty()
        err = io.StringIO()
        it = iter(replies)

        def fake_input(prompt=""):
            self.prompts.append(prompt)
            return next(it)

        real_csb1 = sd.FakeCSB1

        def make_csb1(allowed, **kw):
            t = real_csb1(allowed, wait=self.clock.advance, loco=kw.get("loco", sd.DRIVE_LOCO))
            self.fakes.append(t)
            return t

        def forbidden(*a, **k):
            raise AssertionError("a real serial transport was built")

        def fake_supervised_transport(*a, **k):
            self.built.append((a, k))
            t = live_fake(k["allowed_commands"], wait=self.clock.advance)
            self.fakes.append(t)
            return t

        real_os_open = os.open

        def recording_open(path, *a, **k):
            self.opened_paths.append(str(path))
            if str(path).startswith("/dev"):
                raise AssertionError(f"a device was opened: {path}")
            return real_os_open(path, *a, **k)

        def fake_holders(port):
            self.holders_called.append(port)
            return list(holders(port) if callable(holders) else holders)

        remote_parent = self.remote_parent

        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            stack.enter_context(mock.patch.object(sys, "stdin", stdin if stdin is not None else FakeTty()))
            stack.enter_context(mock.patch("builtins.input", fake_input))
            stack.enter_context(mock.patch.object(ls, "ask_with_default", forbidden))
            stack.enter_context(mock.patch.object(dcc, "SupervisedSerialTransport",
                                                  forbidden if live_fake is None else fake_supervised_transport))
            stack.enter_context(mock.patch.object(dcc, "SerialTransport", forbidden))
            stack.enter_context(mock.patch.object(sd.os, "open", recording_open))
            stack.enter_context(mock.patch.object(sd.pr, "port_holders", fake_holders))
            stack.enter_context(mock.patch.object(sd, "remote_ancestor", lambda: remote_parent))
            stack.enter_context(mock.patch.object(sd, "FakeCSB1", make_csb1))
            stack.enter_context(mock.patch.object(sd, "spawn_guardian", self.fake_spawn_guardian))
            stack.enter_context(mock.patch.object(sd, "TerminalMode", lambda fd: contextlib.nullcontext()))
            stack.enter_context(mock.patch.object(sd, "TerminalKeys", lambda fd: FakeKeys(self.clock, keys)))
            stack.enter_context(mock.patch.object(sd, "StallWatchdog", FakeWatchdog))
            stack.enter_context(mock.patch.object(sd, "SupervisedDrive", functools.partial(
                sd.SupervisedDrive, clock=self.clock, sleep=lambda s: None, logger=QUIET)))
            code = ls.main(["supervised", "--map", str(EXAMPLE_MAP), "--log", str(self.lap_log),
                            "--drive-log", str(self.drive_log), "--mute-state", str(self.mute_state), *extra])
        return code, out.getvalue(), err.getvalue()

    def assert_nothing_opened(self):
        self.assertEqual(self.fakes, [])
        self.assertEqual(self.prompts, [])
        self.assertFalse(self.drive_log.exists())
        self.assertFalse(self.lap_log.exists())

    def test_live_drive_end_to_end_with_a_fake_transport(self) -> None:
        answers = ["N", "y", "y", "y", "y", "y", "y", "ON", "GO"]
        code, out, err = self.run_cli(answers, extra=("--drive", "--port", "/dev/ttyUSB0"), live_fake=sd.FakeCSB1,
                                      keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (3.0, sd.KEY_FINISH)])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.built), 1)
        args, kw = self.built[0]
        self.assertEqual(args[:2], ("/dev/ttyUSB0", 115200))
        self.assertEqual(kw["allowed_commands"], APPROVED_DRIVE_COMMANDS)
        self.assertIs(kw["arm_live"], True)
        self.assertIs(kw["exclusive"], True)
        self.assertEqual((kw["tap"]._link, kw["tap"]._program), ("csb1", "lap_scheduler supervised --drive"))
        t = self.fakes[0]
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sd.MOMENTUM, T0, T4, T8, T0] + STOP)
        self.assertTrue(t.opened and t.closed)
        self.assertEqual(self.holders_called, ["/dev/ttyUSB0", "/dev/ttyUSB0"])    # before the checklist, after open
        self.assertFalse(any(p.startswith("/dev") for p in self.opened_paths))
        self.assertIn("SUPERVISED DRIVE: this drives the real train", out)
        self.assertIn("CSB1 port: /dev/ttyUSB0 at 115200 baud", out)
        self.assertNotIn("SIMULATION", out)
        self.assertNotIn("(Simulated.)", out)
        self.assertIn("The CSB1 confirmed track power is off.", out)
        line = self.drive_log.read_text()
        self.assertIn("mode=live operators=Pat Example loco=6313 cap=24 top_step=8", line)
        self.assertIn("result=completed: finished with q power_off_confirmed=yes", line)
        self.assertFalse(self.lap_log.exists())
        self.assertEqual(len(self.prompts), len(answers))     # every answer typed, none pre-typed

    def test_live_drive_sends_the_same_bytes_as_the_simulation(self) -> None:
        keys = [(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (2.0, sd.KEY_DOWN), (3.0, sd.KEY_FINISH)]
        answers = ["Y", "y", "y", "y", "y", "y", "y", "ON", "GO"]
        self.run_cli(answers, extra=("--drive", "--simulate"), keys=keys)
        self.clock = FakeClock(0.0)
        self.run_cli(answers, extra=("--drive", "--port", "/dev/ttyUSB0"), keys=keys, live_fake=sd.FakeCSB1)
        self.assertEqual(len(self.fakes), 2)
        self.assertEqual(self.fakes[0].sent, self.fakes[1].sent)

    def test_live_drive_port_that_does_not_open(self) -> None:
        class NoPort(sd.FakeCSB1):
            def open(self):
                raise dcc.TransportError("cannot open /dev/ttyUSB0: device busy")

        code, out, _ = self.run_cli(["N", "y", "y", "y", "y", "y", "y"], extra=("--drive", "--port", "/dev/ttyUSB0"),
                                    live_fake=NoPort)
        self.assertEqual(code, 2)
        self.assertEqual(self.fakes[0].sent, [])
        self.assertIn("Link error: cannot open /dev/ttyUSB0: device busy", out)
        self.assertIn("The port was not opened; nothing was sent.", out)
        self.assertNotIn("STOP NOT CONFIRMED", out)
        self.assertIn("result=error: cannot open /dev/ttyUSB0: device busy power_off_confirmed=n/a",
                      self.drive_log.read_text())

    def test_live_stop_not_confirmed_says_pull_power(self) -> None:
        class NoPowerOff(sd.FakeCSB1):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.silent.add(sl.POWER_OFF)

        code, out, _ = self.run_cli(["N", "y", "y", "y", "y", "y", "y", "ON", "GO"],
                                    extra=("--drive", "--port", "/dev/ttyUSB0"), live_fake=NoPowerOff,
                                    keys=[(0.0, sd.KEY_UP), (2.0, sd.KEY_FINISH)])
        self.assertEqual(code, 2)
        self.assertIn("STOP NOT CONFIRMED: pull track power by hand and check the train.", out)
        self.assertIn("stop not confirmed", self.drive_log.read_text())
        self.assertIn("power_off_confirmed=no", self.drive_log.read_text())
        self.assertEqual(self.guardian_heard(), b"")    # never released: the guardian sends the stop again

    def test_live_drive_saves_the_mute_answer_and_the_simulation_does_not(self) -> None:
        self.run_cli(["Y", "y", "y", "y", "y", "y", "y", "ON", "GO"], extra=("--drive", "--simulate"),
                     keys=[(0.0, sd.KEY_FINISH)])
        self.assertFalse(self.mute_state.exists())
        code, _, _ = self.run_cli(["Y", "y", "y", "y", "y", "y", "y", "ON", "GO"],
                                  extra=("--drive", "--port", "/dev/ttyUSB0"), live_fake=sd.FakeCSB1,
                                  keys=[(0.0, sd.KEY_FINISH)])
        self.assertEqual(code, 0)
        state, problem = sd.km.read_state(self.mute_state)
        self.assertEqual(problem, "")
        self.assertTrue(state.muted)
        self.assertIn(sl.MUTE_ON, self.fakes[1].sent)
        self.assertFalse(os.path.exists(os.environ["KITT_LAP_CONTROL_SOCKET"]))   # closed after the drive

    def test_live_drive_cancelled_at_the_checklist_builds_no_transport(self) -> None:
        code, out, _ = self.run_cli(["N", "y", "n"], extra=("--drive", "--port", "/dev/ttyUSB0"),
                                    live_fake=sd.FakeCSB1)
        self.assertEqual(code, 1)
        self.assertIn("Cancelled before the drive started: checklist item 2 not confirmed. Nothing was opened "
                      "or sent.", out)
        self.assertEqual(self.built, [])
        self.assertFalse(self.drive_log.exists())

    def test_port_held_by_another_program_is_refused(self) -> None:
        code, _, err = self.run_cli(extra=("--drive", "--port", "/dev/ttyUSB0"), holders=["chromium"])
        self.assertEqual(code, 2)
        self.assertIn("/dev/ttyUSB0 is held by chromium", err)
        self.assertEqual(self.holders_called, ["/dev/ttyUSB0"])
        self.assert_nothing_opened()

    def test_port_opened_by_another_program_during_the_checklist_sends_nothing(self) -> None:
        # Free when checked before the checklist; another program (no flock) opens it before the drive does.
        # The check right after the exclusive open finds it: the port is closed again and nothing is sent.
        calls = []

        def holders(port):
            calls.append(port)
            if len(calls) == 1:
                return []
            self.assertTrue(self.fakes[0].opened)       # checked only once the port is held
            self.assertEqual(self.fakes[0].sent, [])
            return ["jmri"]

        code, out, _ = self.run_cli(["N", "y", "y", "y", "y", "y", "y"], extra=("--drive", "--port", "/dev/ttyUSB0"),
                                    live_fake=sd.FakeCSB1, holders=holders)
        self.assertEqual(code, 2)
        self.assertEqual(self.holders_called, ["/dev/ttyUSB0", "/dev/ttyUSB0"])
        t = self.fakes[0]
        self.assertEqual(t.sent, [])
        self.assertTrue(t.opened and t.closed)
        self.assertIn("Link error: /dev/ttyUSB0 is also held by jmri, so the drive closed it again: close that "
                      "program first.", out)
        self.assertIn("The port was not opened; nothing was sent.", out)
        self.assertFalse(any("Type ON" in p for p in self.prompts))
        self.assertNotIn("STOP NOT CONFIRMED", out)
        self.assertEqual(len(self.prompts), 7)          # mute, six checklist items: never asked for ON
        self.assertIn("power_off_confirmed=n/a", self.drive_log.read_text())

    def test_refusals_before_anything_opens(self) -> None:
        cases = [
            ((), {"SSH_CONNECTION": "192.0.2.1 5000 192.0.2.2 22"}, "SSH"),
            ((), {"SSH_TTY": "/dev/pts/3"}, "SSH"),
            ((), {"SSH_CLIENT": "192.0.2.1 5000 22"}, "SSH"),
            ((), {"TMUX": "/tmp/tmux-1000/default,1234,0"}, "inside tmux or screen (TMUX is set)"),
            ((), {"STY": "1234.pts-0.pi"}, "inside tmux or screen (STY is set)"),
            (("--layout", "full"), {}, "--layout full is refused"),
            (("--checked",), {}, "--checked is refused"),
            (("--loco", "3176"), {}, "loco 6313 (up to step 24) and 645 (up to step 60) only (not 3176)"),
        ]
        for extra, env, expected in cases:
            for mode in ((), ("--simulate",)):
                with self.subTest(extra=extra, env=env, mode=mode):
                    with mock.patch.dict(os.environ, env):
                        code, _, err = self.run_cli(extra=("--drive",) + mode + extra)
                    self.assertEqual(code, 2)
                    self.assertIn(expected, err)
                    self.assertIn("Nothing was opened", err)
                    self.assert_nothing_opened()
        self.assertEqual(self.holders_called, [])

    def test_ssh_or_tmux_parent_refused_without_ssh_variables(self) -> None:
        # tmux started at the Pi and attached over SSH, sudo, or env -u SSH_CONNECTION: no SSH_* variables,
        # but the parent processes show it.
        for parent in ("sshd-session", "sshd", "tmux: server", "unknown (could not read /proc)"):
            for mode in ((), ("--simulate",)):
                with self.subTest(parent=parent, mode=mode):
                    self.remote_parent = parent
                    code, _, err = self.run_cli(extra=("--drive",) + mode)
                    self.assertEqual(code, 2)
                    self.assertIn(f"({parent} among this program's parent processes)", err)
                    self.assertIn("Nothing was opened", err)
                    self.assert_nothing_opened()
        self.assertEqual(self.holders_called, [])

    def test_output_must_be_a_terminal(self) -> None:
        code, _, err = self.run_cli(extra=("--drive", "--simulate"), stdout=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("needs a terminal for both input and output", err)
        self.assert_nothing_opened()

    def test_input_must_be_a_terminal(self) -> None:
        code, _, err = self.run_cli(extra=("--drive", "--simulate"), stdin=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("needs a terminal", err)
        self.assert_nothing_opened()

    def test_simulate_needs_drive(self) -> None:
        code, _, err = self.run_cli(extra=("--simulate",))
        self.assertEqual(code, 2)
        self.assertIn("--simulate works only with --drive", err)
        self.assert_nothing_opened()

    def test_simulated_drive_end_to_end_opens_no_device(self) -> None:
        answers = ["N", "y", "y", "y", "y", "y", "y", "ON", "GO"]
        code, out, err = self.run_cli(answers, extra=("--drive", "--simulate"),
                                      keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (3.0, sd.KEY_FINISH)])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.fakes), 1)
        t = self.fakes[0]
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sd.MOMENTUM, T0, T4, T8, T0] + STOP)
        self.assertTrue(t.opened and t.closed)
        self.assertFalse(any(p.startswith("/dev") for p in self.opened_paths))
        self.assertEqual(self.holders_called, [])     # a simulation never looks at the port
        self.assertIn("SIMULATION", out)
        self.assertIn("confirmed track power is off. (Simulated.)", out)
        line = self.drive_log.read_text()
        self.assertIn("mode=simulate operators=Pat Example loco=6313 cap=24 top_step=8", line)
        self.assertIn("result=completed: finished with q power_off_confirmed=yes", line)
        self.assertFalse(self.lap_log.exists())      # never in the lap log: lap statistics stay right
        # Every prompt was answered from empty: input() directly, no pre-typed answer anywhere.
        self.assertEqual(len(self.prompts), len(answers))
        self.assertTrue(self.prompts[-2].startswith("Type ON") and self.prompts[-1].startswith("Type GO"))

    def test_simulated_drive_with_645_has_no_mute_and_logs_its_cap(self) -> None:
        answers = ["y", "y", "y", "y", "y", "y", "ON", "GO"]       # no mute question for 645
        code, out, err = self.run_cli(answers, extra=("--drive", "--simulate", "--loco", "645"),
                                      keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (3.0, sd.KEY_FINISH)])
        self.assertEqual(code, 0, err)
        t = self.fakes[0]
        self.assertEqual(t.loco, 645)
        self.assertEqual(t.sent, list(PLAN_645.lap.clear_sequence)
                         + [sl.POWER_ON, "<m 645 120 56>", "<t 645 0 1>", "<t 645 4 1>", "<t 645 8 1>", "<t 645 0 1>"]
                         + [c for c in PLAN_645.lap.stop_sequence if c is not None])
        self.assertFalse(any("6313" in c for c in t.sent))
        self.assertIn("SUPERVISED DRIVE: loco 645, forward only, top speed step 60 in notches of 4", out)
        self.assertIn("No mute function known for loco 645", out)
        self.assertIn("The turnouts are set so nothing shorts", out)
        self.assertFalse(self.mute_state.exists())                   # no mute answer to save
        line = self.drive_log.read_text()
        self.assertIn("mode=simulate operators=Pat Example loco=645 cap=60 top_step=8", line)
        self.assertEqual(len(self.prompts), len(answers))
        self.assertFalse(any("Mute" in prompt for prompt in self.prompts))

    def test_live_drive_with_645_uses_its_own_allowlist_and_its_guardian(self) -> None:
        answers = ["y", "y", "y", "y", "y", "y", "ON", "GO"]
        code, out, err = self.run_cli(answers, extra=("--drive", "--port", "/dev/ttyUSB0", "--loco", "645"),
                                      live_fake=functools.partial(sd.FakeCSB1, loco=645),
                                      keys=[(0.0, sd.KEY_UP), (2.0, sd.KEY_FINISH)])
        self.assertEqual(code, 0, err)
        _, kw = self.built[0]
        self.assertEqual(kw["allowed_commands"], APPROVED_645_DRIVE_COMMANDS)
        self.assertIn("Loco 645, forward only, top speed step 60 in notches of 4", out)
        self.assertIn("DRIVE GUARDIAN: if this program is killed or crashes, a separate guardian process sends "
                      "the stop sequence. It cannot help if the Pi loses power or hangs, the USB cable is pulled, "
                      "both programs are killed, or this program is frozen (SIGSTOP): then loco 645 keeps going at "
                      "up to step 60 until track power is cut.", out)
        self.assertIn("Nothing on the CSB1 stops the train if this Pi stops.", out)
        self.assertNotIn("this Pi or this program stops", out)
        self.assertEqual([(g[1], str(g[2])) for g in self.guardians], [(645, str(self.drive_log))])
        self.assertEqual(self.guardian_heard(), sd.dg.RELEASE)     # released only after the confirmed stop
        self.assertIn("mode=live operators=Pat Example loco=645 cap=60 top_step=4", self.drive_log.read_text())

    def test_live_banner_for_6313_names_the_guardian_and_step_24(self) -> None:
        code, out, _ = self.run_cli(["N", "n"], extra=("--drive", "--port", "/dev/ttyUSB0"), live_fake=sd.FakeCSB1)
        self.assertEqual(code, 1)
        self.assertEqual(self.fakes, [])
        self.assertIn("then loco 6313 keeps going at up to step 24 until track power is cut", out)
        self.assertEqual(self.guardians, [])            # cancelled at the checklist: no port, no guardian

    def test_simulated_drive_cancelled_at_the_checklist_sends_nothing(self) -> None:
        code, out, _ = self.run_cli(["N", "y", "n"], extra=("--drive", "--simulate"))
        self.assertEqual(code, 1)
        self.assertIn("Cancelled before the drive started: checklist item 2 not confirmed", out)
        self.assertEqual(self.fakes, [])

    def test_stop_trigger_is_logged(self) -> None:
        def short():
            self.fakes[0].inject("<* TRACK A POWER OVERLOAD 5668mA *>")

        code, out, _ = self.run_cli(["Y", "y", "y", "y", "y", "y", "y", "ON", "GO"], extra=("--drive", "--simulate"),
                                    keys=[(0.0, sd.KEY_UP), (2.0, short)])
        self.assertEqual(code, 1)
        self.assertIn("Drive stopped: the CSB1 reported a track fault", out)
        self.assertEqual(self.fakes[0].sent[-len(STOP):], STOP)
        self.assertIn("result=stopped: the CSB1 reported a track fault", self.drive_log.read_text())

    def test_closed_window_still_writes_the_drive_log(self) -> None:
        # SIGHUP: the window is gone, so every write to it fails (EIO). The log line must still be written.
        out = BrokenTty()

        def close_window():
            out.broken = True
            raise sl.Hangup("SIGHUP")

        code, _, _ = self.run_cli(["N", "y", "y", "y", "y", "y", "y", "ON", "GO"], extra=("--drive", "--simulate"),
                                  stdout=out, keys=[(0.0, sd.KEY_UP), (2.0, close_window)])
        self.assertEqual(code, 1)
        self.assertEqual(self.fakes[0].sent[-len(STOP):], STOP)
        line = self.drive_log.read_text()
        self.assertIn("result=stopped by operator (Hangup: SIGHUP) power_off_confirmed=yes", line)

    def test_stalled_terminal_still_writes_the_drive_log(self) -> None:
        out = StallingTty()
        self.addCleanup(out.release.set)

        def stall():
            out.stalled = True
            raise KeyboardInterrupt

        began = time.monotonic()
        code, _, _ = self.run_cli(["N", "y", "y", "y", "y", "y", "y", "ON", "GO"], extra=("--drive", "--simulate"),
                                  stdout=out, keys=[(0.0, sd.KEY_UP), (2.0, stall)])
        self.assertLess(time.monotonic() - began, 5.0)          # never waits on the terminal
        self.assertEqual(code, 1)
        self.assertIn("result=stopped by operator (KeyboardInterrupt) power_off_confirmed=yes",
                      self.drive_log.read_text())

    def test_lap_wiring_unchanged(self) -> None:
        tree = ast.parse((PI / "lap_scheduler.py").read_text())
        sites = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute) and node.func.attr == "SupervisedSerialTransport"]
        self.assertEqual(len(sites), 1)
        self.assertNotIn("exclusive", [k.arg for k in sites[0].keywords])   # the lap opens the port as before

    def test_drive_builds_its_real_transport_in_one_place_exclusive_with_a_link_tap(self) -> None:
        # The one construction site: exact allowlist (DRIVE_PLAN.commands), armed, exclusive=True (flock plus
        # TIOCEXCL), and a LinkTap so KITT LINK shows every command and reply. Nothing else opens a port.
        source = (PI / "supervised_drive.py").read_text()
        tree = ast.parse(source)

        def name(func):
            return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")

        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        self.assertFalse({name(c.func) for c in calls} & {"SerialTransport", "open_serial_lines"})
        sites = [c for c in calls if name(c.func) == "SupervisedSerialTransport"]
        self.assertEqual(len(sites), 1)
        site = sites[0]
        kw = {k.arg: k.value for k in site.keywords}
        self.assertNotIn(None, kw)                                     # no **kwargs that could override
        self.assertIsInstance(kw["exclusive"], ast.Constant)
        self.assertIs(kw["exclusive"].value, True)
        self.assertIsInstance(kw["arm_live"], ast.Constant)
        self.assertIs(kw["arm_live"].value, True)
        self.assertEqual(ast.unparse(kw["allowed_commands"]), "plan.commands")
        # ... and that plan must be one of the approved ones (DRIVE_PLANS), checked just before it.
        self.assertIn("if DRIVE_PLANS.get(plan.loco) != plan:", source)
        with self.assertRaises(ValueError):
            sd.live_transport("/dev/null", 115200, 1.0, holders=lambda port: [],
                              plan=dataclasses.replace(PLAN_645, cap=64))
        tap = kw["tap"]
        self.assertIsInstance(tap, ast.Call)
        self.assertEqual(name(tap.func), "LinkTap")
        self.assertEqual([ast.literal_eval(a) for a in tap.args], ["csb1"])
        self.assertEqual({k.arg: ast.literal_eval(k.value) for k in tap.keywords},
                         {"program": "lap_scheduler supervised --drive"})
        # It sits in live_transport(), and only _drive() calls that, only for a live drive.
        owner = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
                 and any(c is site for c in ast.walk(f))]
        self.assertEqual([f.name for f in owner], ["live_transport"])
        callers = [c for c in calls if name(c.func) == "live_transport"]
        self.assertEqual(len(callers), 1)
        self.assertNotIn("/dev/tty", source)
        self.assertNotIn("live drive is not enabled yet", source)

    def test_live_transport_holds_the_approved_allowlist(self) -> None:
        # Built for real with a path that does not exist: building opens nothing.
        g = sd.live_transport("/nonexistent/ttyKITT", 115200, 2.0)
        self.assertIsInstance(g, sd.GuardedPort)
        self.assertIsNone(g.proc)                       # building starts no guardian
        w = g.inner
        self.assertIsInstance(w, sd.SoleOwnerPort)
        self.assertIs(w._holders, sd.pr.port_holders)
        t = w.inner
        self.assertIsInstance(t, dcc.SupervisedSerialTransport)
        self.assertEqual(t._allowed_commands, APPROVED_DRIVE_COMMANDS)
        self.assertTrue(t.armed)
        self.assertIs(t._exclusive, True)
        self.assertEqual((t._tap._link, t._tap._program), ("csb1", "lap_scheduler supervised --drive"))
        self.assertIsNone(t._fd)
        for refused in ("<t 6313 28 1>", "<t 6313 4 0>", "<t 6313 -1 1>", "</ START 101>", "</ RESERVE 1 6313>",
                        "<T 1 1>", "<t 645 4 1>", "<t 6313 5 1>"):
            with self.assertRaises(dcc.CommandRefused):
                t._check(refused)
        for command in APPROVED_DRIVE_COMMANDS:
            t._check(command)


class RefusalFunctionTests(unittest.TestCase):
    class Args:
        layout, checked, loco = "test", False, 6313

    def test_no_refusal(self) -> None:
        self.assertIsNone(sd.refusal(self.Args(), {}, FakeTty(), FakeTty(), remote=lambda: None))

    def test_remote_parent_refused(self) -> None:
        why = sd.refusal(self.Args(), {}, FakeTty(), FakeTty(), remote=lambda: "sshd")
        self.assertIn("does not run over SSH", why)
        self.assertIn("sshd among this program's parent processes", why)
        # The environment is checked first: /proc is not read when it already says SSH.
        def never():
            raise AssertionError("/proc read")
        self.assertIn("SSH_TTY is set", sd.refusal(self.Args(), {"SSH_TTY": "/dev/pts/1"}, FakeTty(), FakeTty(),
                                                   remote=never))

    def write_proc(self, root, procs):
        for pid, (comm, ppid) in procs.items():
            d = pathlib.Path(root) / str(pid)
            d.mkdir()
            (d / "stat").write_text(f"{pid} ({comm}) S {ppid} {pid} {pid} 34816 {pid} 4194560 0 0 0 0\n")

    def test_remote_ancestor_walks_proc(self) -> None:
        cases = {
            "local terminal": ({500: ("python3", 400), 400: ("bash", 300), 300: ("lxterminal", 1),
                                1: ("systemd", 0)}, None),
            "ssh": ({500: ("python3", 400), 400: ("bash", 300), 300: ("sshd-session", 200), 200: ("sshd", 1)},
                    "sshd-session"),
            "sudo over ssh": ({500: ("python3", 450), 450: ("sudo", 400), 400: ("bash", 300),
                               300: ("sshd", 1)}, "sshd"),
            "tmux": ({500: ("python3", 400), 400: ("bash", 300), 300: ("tmux: server", 1)}, "tmux: server"),
            "screen": ({500: ("python3", 400), 400: ("bash", 300), 300: ("SCREEN", 1)}, "SCREEN"),
            "odd name": ({500: ("py) S 1 (x", 400), 400: ("bash", 1)}, None),
            "parent gone": ({500: ("python3", 400)}, None),
            "loop": ({500: ("python3", 400), 400: ("bash", 500)}, None),
            "own entry unreadable": ({}, "unknown (could not read /proc)"),
        }
        for name, (procs, expected) in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as root:
                self.write_proc(root, procs)
                self.assertEqual(sd.remote_ancestor(500, proc=root), expected)

    def test_remote_ancestor_of_this_test_reads_proc_only(self) -> None:
        if not pathlib.Path("/proc/self/stat").exists():
            self.skipTest("no /proc")
        result = sd.remote_ancestor()
        self.assertTrue(result is None or isinstance(result, str))

    def test_port_refusal_reads_holders_only(self) -> None:
        self.assertIsNone(sd.port_refusal("/dev/ttyUSB0", lambda port: []))
        self.assertIn("held by", sd.port_refusal("/dev/ttyUSB0", lambda port: ["python3", "python3"]))


# ---- preflight ------------------------------------------------------------------------------------------


class SoleOwnerPortTests(unittest.TestCase):
    def make(self, holders):
        inner = sd.FakeCSB1(sd.DRIVE_PLAN.commands, wait=lambda s: None)
        seen = []

        def listed(port):
            seen.append((port, inner.opened))
            return holders(port)

        return sd.SoleOwnerPort(inner, "/dev/ttyKITT", listed), inner, seen

    def test_no_other_holder_passes_everything_through(self) -> None:
        port, inner, seen = self.make(lambda p: [])
        port.open()
        self.assertEqual(seen, [("/dev/ttyKITT", True)])       # checked after the open, not before
        self.assertFalse(inner.closed)
        port.send_command(sl.POWER_ON)
        self.assertEqual(inner.sent, [sl.POWER_ON])
        self.assertIsNotNone(port.read_line(0.1))
        port.close()
        self.assertTrue(inner.closed)

    def test_another_holder_closes_the_port_and_raises(self) -> None:
        port, inner, _ = self.make(lambda p: ["arduino", "jmri", "jmri"])
        with self.assertRaises(dcc.TransportError) as ctx:
            port.open()
        self.assertEqual(str(ctx.exception), "/dev/ttyKITT is also held by arduino, jmri, so the drive closed it "
                                             "again: close that program first")
        self.assertTrue(inner.closed)
        self.assertEqual(inner.sent, [])

    def test_a_failing_holder_check_closes_the_port(self) -> None:
        def broken(p):
            raise OSError("cannot read /proc")

        port, inner, _ = self.make(broken)
        with self.assertRaises(OSError):
            port.open()
        self.assertTrue(inner.closed)
        self.assertEqual(inner.sent, [])

    def test_a_port_that_does_not_open_is_not_checked(self) -> None:
        class NoPort(sd.FakeCSB1):
            def open(self):
                raise dcc.TransportError("device busy")

        seen = []
        port = sd.SoleOwnerPort(NoPort(sd.DRIVE_PLAN.commands), "/dev/ttyKITT", lambda p: seen.append(p) or [])
        with self.assertRaises(dcc.TransportError):
            port.open()
        self.assertEqual(seen, [])


class GuardedPortTests(unittest.TestCase):
    """The drive's side of the guardian, with a fake launcher: no process is started, no device opened."""

    def setUp(self) -> None:
        self.launched = []
        self.fds = []
        self.addCleanup(self._close)

    def _close(self):
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass

    def launcher(self, say_ready=True, fail=None):
        def launch(port_fd, control_fd, loco, log_path):
            if fail is not None:
                raise fail
            mine = os.dup(control_fd)
            self.fds.append(mine)
            if say_ready:
                os.write(mine, sd.dg.READY)
            proc = FakeGuardianProc()
            self.launched.append((port_fd, loco, log_path, proc, mine))
            return proc
        return launch

    def heard(self, fd):
        data = b""
        while True:
            chunk = os.read(fd, 64)
            if not chunk:
                return data
            data += chunk

    def test_open_starts_the_guardian_after_the_port_and_waits_for_ready(self) -> None:
        inner = sd.FakeCSB1(PLAN_645.commands, loco=645)
        g = sd.GuardedPort(inner, 645, "/tmp/x.log", launcher=self.launcher())
        with mock.patch.object(sd, "_raise_own_oom_score") as oom:
            g.open()
        self.assertTrue(inner.opened)
        self.assertEqual([(l[1], l[2]) for l in self.launched], [(645, "/tmp/x.log")])
        oom.assert_called_once()
        g.check()                                        # running: no error
        g.release()
        g.close()
        self.assertTrue(inner.closed)
        self.assertEqual(self.heard(self.launched[0][-1]), sd.dg.RELEASE)

    def test_close_without_release_leaves_the_stop_and_the_lock_to_the_guardian(self) -> None:
        inner = sd.FakeCSB1(PLAN.commands)
        g = sd.GuardedPort(inner, 6313, None, launcher=self.launcher())
        with mock.patch.object(sd, "_raise_own_oom_score"):
            g.open()
        g.close()
        self.assertEqual(self.heard(self.launched[0][-1]), b"")   # EOF with no RELEASE: the guardian takes over
        self.assertIs(inner.unlocked, False)                       # the shared flock stays for the guardian

    def test_close_unlocks_when_released_or_the_guardian_is_gone(self) -> None:
        for released in (True, False):
            with self.subTest(released=released):
                inner = sd.FakeCSB1(PLAN.commands)
                g = sd.GuardedPort(inner, 6313, None, launcher=self.launcher())
                with mock.patch.object(sd, "_raise_own_oom_score"):
                    g.open()
                if released:
                    g.release()
                else:
                    self.launched[-1][3].returncode = 1
                g.close()
                self.assertIs(inner.unlocked, True)

    def test_serial_close_without_unlock_keeps_the_flock(self) -> None:
        t = dcc.SupervisedSerialTransport("/nonexistent", allowed_commands={"<0>"}, arm_live=True)
        for unlock, calls in ((True, 1), (False, 0)):
            with self.subTest(unlock=unlock):
                t._fd = 99
                with mock.patch.object(dcc.fcntl, "flock") as flock, mock.patch.object(dcc.os, "close") as close:
                    t.close(unlock=unlock)
                self.assertEqual(flock.call_count, calls)
                close.assert_called_once_with(99)

    def test_a_stopped_guardian_counts_as_lost(self) -> None:
        with tempfile.TemporaryDirectory() as proc_root:
            g = sd.GuardedPort(sd.FakeCSB1(PLAN.commands), 6313, None, launcher=self.launcher(), proc_root=proc_root)
            with mock.patch.object(sd, "_raise_own_oom_score"):
                g.open()
            proc = self.launched[0][3]
            proc.pid = 4321
            stat = pathlib.Path(proc_root, "4321")
            stat.mkdir()
            for state, lost in (("S", False), ("R", False), ("T", True), ("t", True)):
                with self.subTest(state=state):
                    (stat / "stat").write_text(f"4321 (python3 (x)) {state} 1 4321 4321 0 -1")
                    if lost:
                        with self.assertRaisesRegex(sd.GuardianLost, "SIGSTOP"):
                            g.check()
                    else:
                        g.check()
            proc.hangs = True              # SIGSTOPped: it would never exit by itself
            inner = g.inner
            g.close()
            self.assertTrue(proc.killed)   # killed, so it no longer holds the CSB1 in exclusive mode
            self.assertIs(inner.unlocked, True)

    def test_a_released_guardian_that_does_not_exit_is_killed(self) -> None:
        g = sd.GuardedPort(sd.FakeCSB1(PLAN.commands), 6313, None, launcher=self.launcher())
        with mock.patch.object(sd, "_raise_own_oom_score"):
            g.open()
        proc = self.launched[0][3]
        g.release()
        proc.hangs = True
        g.close()
        self.assertTrue(proc.killed)

    def test_an_unreleased_running_guardian_is_left_to_stop_the_train(self) -> None:
        g = sd.GuardedPort(sd.FakeCSB1(PLAN.commands), 6313, None, launcher=self.launcher())
        with mock.patch.object(sd, "_raise_own_oom_score"):
            g.open()
        proc = self.launched[0][3]
        proc.hangs = True
        g.close()
        self.assertFalse(proc.killed)

    def test_no_ready_closes_the_port_and_sends_nothing(self) -> None:
        inner = sd.FakeCSB1(PLAN.commands)
        g = sd.GuardedPort(inner, 6313, None, launcher=self.launcher(say_ready=False), ready_s=0.05)
        with self.assertRaisesRegex(dcc.TransportError, "did not report ready"):
            g.open()
        self.assertTrue(inner.closed)
        self.assertEqual(inner.sent, [])
        self.assertTrue(self.launched[0][3].killed)

    def test_launch_failure_closes_the_port_and_sends_nothing(self) -> None:
        inner = sd.FakeCSB1(PLAN.commands)
        g = sd.GuardedPort(inner, 6313, None, launcher=self.launcher(fail=OSError("no python")))
        with self.assertRaisesRegex(dcc.TransportError, "could not start"):
            g.open()
        self.assertTrue(inner.closed)
        self.assertEqual(inner.sent, [])

    def test_check_raises_when_the_guardian_stopped(self) -> None:
        g = sd.GuardedPort(sd.FakeCSB1(PLAN.commands), 6313, None, launcher=self.launcher())
        with mock.patch.object(sd, "_raise_own_oom_score"):
            g.open()
        self.launched[0][3].returncode = 1
        with self.assertRaisesRegex(sd.GuardianLost, "guardian stopped"):
            g.check()
        g.close()

    def test_spawn_guardian_passes_only_the_two_fds_in_a_new_session(self) -> None:
        with mock.patch.object(sd.subprocess, "Popen") as popen:
            sd.spawn_guardian(7, 9, 645, "/tmp/d.log")
        args, kw = popen.call_args
        self.assertEqual(args[0][1:], ["-m", "services.pi_services.drive_guardian", "--port-fd", "7",
                                       "--control-fd", "9", "--loco", "645", "--log", "/tmp/d.log"])
        self.assertEqual(kw["pass_fds"], (7, 9))
        self.assertIs(kw["start_new_session"], True)
        self.assertIs(kw["close_fds"], True)
        self.assertEqual(kw["stdin"], sd.subprocess.DEVNULL)

    def test_oom_score_written_best_effort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "oom"
            sd._raise_own_oom_score(str(path))
            self.assertEqual(path.read_text(), sd.OOM_SCORE_ADJ)
            sd._raise_own_oom_score(str(pathlib.Path(tmp) / "missing" / "oom"))   # no error


class GuardianDuringDriveTests(DriveCase):
    def test_guardian_lost_mid_drive_runs_the_stop_sequence(self) -> None:
        launched = []

        def launch(port_fd, control_fd, loco, log_path):
            os.write(control_fd, sd.dg.READY)
            proc = FakeGuardianProc()
            launched.append(proc)
            return proc

        t = sd.FakeCSB1(PLAN.commands, wait=self.clock.advance)
        g = sd.GuardedPort(t, 6313, None, launcher=launch)
        it = iter(("ON", "GO"))
        d = sd.SupervisedDrive(g, ask=lambda p, default="": next(it), say=self.said.append,
                               keys=FakeKeys(self.clock, [(0.0, sd.KEY_UP),
                                                          (2.0, lambda: setattr(launched[0], "returncode", 1))]),
                               clock=self.clock, sleep=lambda s: None, logger=QUIET, mute=False)
        with mock.patch.object(sd, "_raise_own_oom_score"):
            with self.assertRaisesRegex(sd.GuardianLost, "guardian stopped"):
                d.run()
        self.assert_stop_ran(t, d)
        self.assertTrue(d.power_off_confirmed)
        self.assertFalse(g.released)         # the guardian is gone: there is nothing to release, and no error

    def test_guardian_checked_after_on_is_typed_before_power_on(self) -> None:
        launched = []

        def launch(port_fd, control_fd, loco, log_path):
            os.write(control_fd, sd.dg.READY)
            launched.append(FakeGuardianProc())
            return launched[-1]

        t = sd.FakeCSB1(PLAN.commands, wait=self.clock.advance)
        g = sd.GuardedPort(t, 6313, None, launcher=launch)

        def ask(prompt, default=""):
            launched[0].returncode = 1          # the guardian dies while ON is being typed
            return "ON"

        d = sd.SupervisedDrive(g, ask=ask, say=self.said.append, clock=self.clock, sleep=lambda s: None,
                               logger=QUIET, mute=False)
        with mock.patch.object(sd, "_raise_own_oom_score"):
            with self.assertRaises(sd.GuardianLost):
                d.run()
        self.assertNotIn(sl.POWER_ON, t.sent)  # power never came on
        self.assert_stop_ran(t, d)             # and the stop sequence still ran (not blocked by the check)


class PreflightTests(unittest.TestCase):
    def ask(self, *replies):
        it = iter(replies)
        self.asked = []

        def ask(prompt, default=""):
            self.asked.append((prompt, default))
            return next(it)
        return ask

    def test_every_item_typed_with_nothing_pre_typed(self) -> None:
        said = []
        names, mute = sd.drive_preflight(self.ask("Pat Example", "Y", "y", "y", "yes", "Y", "y", "y"), said.append,
                                         mute_saved=True)
        self.assertEqual((names, mute), (["Pat Example"], True))
        self.assertEqual([d for _, d in self.asked], [""] * 8)
        self.assertIn("(saved setting: Y)", self.asked[1][0])
        self.assertEqual(len(self.asked), 2 + len(sd.CHECKLIST))   # one question per item, one at a time
        for (prompt, _), item in zip(self.asked[2:], sd.CHECKLIST):
            self.assertIn(item, prompt)

    def test_645_has_no_mute_question_and_its_own_checklist(self) -> None:
        said = []
        names, mute = sd.drive_preflight(self.ask("y", "y", "y", "y", "y", "y"), said.append, name="Pat Example",
                                         mute_saved=True, plan=PLAN_645)
        self.assertEqual((names, mute), (["Pat Example"], None))
        self.assertEqual(len(self.asked), 6)
        self.assertFalse(any("Mute" in prompt for prompt, _ in self.asked))
        self.assertIn("Loco 645 is on the main loop", self.asked[0][0])
        self.assertIn("No mute function known for loco 645", " ".join(said))

    def test_checklist_items(self) -> None:
        text = " ".join(sd.CHECKLIST)
        self.assertEqual(len(sd.CHECKLIST), 6)
        self.assertEqual(sd.checklist(645)[1:], sd.CHECKLIST[1:])     # only the loco number differs
        for words in ("turnouts are set so nothing shorts", "B5/B6 shorts are not fixed yet",
                      "forward only", "Turnouts 1 and 2 are closed", "bypass pair matching",
                      "never sets or moves a turnout",
                      "clear of people", "whole oval", "press Ctrl-C before you restore it"):
            self.assertIn(words, text)

    def test_empty_or_no_answer_cancels(self) -> None:
        for bad in ("", "n", "N", "maybe"):
            with self.subTest(bad=bad):
                with self.assertRaises(sl.Aborted):
                    sd.drive_preflight(self.ask("N", "y", bad), lambda m: None, name="Pat Example")
        with self.assertRaisesRegex(sl.Aborted, "Y or N"):
            sd.drive_preflight(self.ask(""), lambda m: None, name="Pat Example")

    def test_name_from_the_command_line(self) -> None:
        names, mute = sd.drive_preflight(self.ask("N", "y", "y", "y", "y", "y", "y"), lambda m: None, name="Pat Example")
        self.assertEqual((names, mute), (["Pat Example"], False))


# ---- the run --------------------------------------------------------------------------------------------


class StartTests(DriveCase):
    def test_q_finishes_with_the_stop_sequence(self) -> None:
        d, t = self.make(keys=[(0.5, sd.KEY_FINISH)])
        self.assertEqual(d.run(), "completed: finished with q")
        self.assertEqual(t.sent, CLEAR + [sl.POWER_ON, sl.MUTE_OFF, sd.MOMENTUM, T0] + STOP)
        self.assertTrue(d.power_off_confirmed)
        self.assertTrue(t.opened and t.closed)

    def test_on_and_go_are_typed_from_empty(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_FINISH)])
        d.run()
        self.assertEqual(self.asked, [(sd.on_prompt(), ""), (sd.go_prompt(), "")])

    def test_typed_answer_wrapper_drops_any_default(self) -> None:
        seen = []
        d = sd.SupervisedDrive(sd.FakeCSB1(PLAN.commands), ask=lambda p, default="": seen.append(default) or "x",
                               say=lambda m: None)
        d._ask("question", "ON")
        self.assertEqual(seen, [""])

    def test_go_not_typed_sends_no_speed(self) -> None:
        d, t = self.make(replies=("ON", "go"))
        with self.assertRaisesRegex(sl.Aborted, "GO not typed"):
            d.run()
        self.assertEqual(self.speeds(t), [])
        self.assert_stop_ran(t, d)

    def test_on_not_typed_means_no_power(self) -> None:
        d, t = self.make(replies=("on",))
        with self.assertRaises(sl.Aborted):
            d.run()
        self.assertNotIn(sl.POWER_ON, t.sent)
        self.assertNotIn(sd.MOMENTUM, t.sent)

    def test_momentum_refused_stops_before_go(self) -> None:
        d, t = self.make()
        t.replies[sd.MOMENTUM] = ["<X>"]
        with self.assertRaisesRegex(sl.Aborted, "refused <m 6313 120 56>"):
            d.run()
        self.assertEqual(len(self.asked), 1)          # GO was never asked
        self.assertEqual(self.speeds(t), [])
        self.assert_stop_ran(t, d)

    def test_go_needs_forward_step_0_within_2_s(self) -> None:
        cases = {"silent": None, "reverse": [loco_line(0, forward=False)], "estop": [loco_line(0, estop=True)],
                 "moving": [loco_line(4)], "refused": ["<X>"]}
        for name, reply in cases.items():
            with self.subTest(name=name):
                self.setUp()
                d, t = self.make(keys=[(0.0, sd.KEY_UP)])
                if reply is None:
                    t.silent.add(T0)
                else:
                    t.replies[T0] = reply
                with self.assertRaises(sl.Aborted):
                    d.run()
                self.assertEqual(self.speeds(t), [T0])   # nothing after GO's speed 0
                self.assertFalse(d._live)
                self.assert_stop_ran(t, d)

    def test_the_stop_sequence_is_the_laps(self) -> None:
        self.assertEqual(PLAN.lap.stop_sequence, sl.DEFAULT_PLAN.stop_sequence)


class KeyTests(DriveCase):
    def test_up_notches_one_per_second(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (2.0, sd.KEY_UP), (3.0, sd.KEY_FINISH)])
        self.assertEqual(d.run(), "completed: finished with q")
        self.assertEqual(self.speeds(t), [T0, T4, T8, T12, T0])
        self.assertEqual(d.top_step, 12)

    def test_extra_up_presses_are_dropped_not_queued(self) -> None:
        keys = every(sd.KEY_UP, 0.0, 0.95, 0.1) + [(1.5, sd.KEY_FINISH)]   # ten presses within 1 s
        d, t = self.make(keys=keys)
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T0])
        # A held key (autorepeat) climbs one notch a second, never faster.
        self.setUp()
        d, t = self.make(keys=every(sd.KEY_UP, 0.0, 3.05, 0.1) + [(3.5, sd.KEY_FINISH)])
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T8, T12, PLAN.speed(16), T0])

    def test_up_stops_at_24(self) -> None:
        d, t = self.make(keys=every(sd.KEY_UP, 0.0, 9.0, 1.0) + [(9.5, sd.KEY_FINISH)])
        d.run()
        self.assertEqual(self.speeds(t), [PLAN.speed(n) for n in (0, 4, 8, 12, 16, 20, 24, 0)])
        self.assertTrue(any("top speed" in m for m in self.said))

    def test_645_up_stops_at_60_in_15_notches(self) -> None:
        d, t = self.make(keys=every(sd.KEY_UP, 0.0, 17.0, 1.0) + [(17.5, sd.KEY_FINISH)], mute=None, plan=PLAN_645)
        self.assertEqual(d.run(), "completed: finished with q")
        self.assertEqual(self.speeds(t), [f"<t 645 {n} 1>" for n in range(0, 61, 4)] + ["<t 645 0 1>"])
        self.assertEqual(d.top_step, 60)
        self.assertTrue(any("top speed, step 60" in m for m in self.said))
        self.assertEqual(t.sent[-len(STOP_645):], STOP_645)
        self.assertTrue(d.stop_ok)

    def test_645_report_above_60_stops(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (2.0, lambda: t.inject("<l 645 0 193 0>")), (4.0, sd.KEY_FINISH)],
                         mute=None, plan=PLAN_645)     # 0x80 | 65: step 64
        with self.assertRaisesRegex(sl.Aborted, "above"):
            d.run()
        self.assertEqual(t.sent[-len(STOP_645):], STOP_645)
        self.assertTrue(d.stop_ok)

    def test_down_space_and_zero(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (1.2, sd.KEY_DOWN), (2.0, sd.KEY_STOP),
                               (2.5, sd.KEY_DOWN), (3.0, sd.KEY_FINISH)])
        d.run()
        # Down at 0 changes nothing, so nothing is sent for it.
        self.assertEqual(self.speeds(t), [T0, T4, T8, T4, T0])

    def test_enter_sends_nothing(self) -> None:
        d, t = self.make(keys=[(0.5, sd.KEY_ENTER), (1.0, sd.KEY_ENTER), (1.5, sd.KEY_FINISH)])
        d.run()
        self.assertEqual(self.speeds(t), [T0])

    def test_q_waits_for_step_0_plus_1_s(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (2.0, sd.KEY_FINISH)])
        self.record(t)
        self.assertEqual(d.run(), "completed: finished with q")
        zero = self.sent_at(T0, 1)                     # q's speed 0, answered at once with step 0
        kill = self.sent_at(sl.KILL_ALL, 1)
        self.assertGreaterEqual(kill - zero, sd.FINISH_SETTLE_S - 1e-9)
        self.assertLess(kill - zero, sd.FINISH_SETTLE_S + 0.5)
        self.assertEqual(t.sent[-len(STOP):], STOP)

    def test_q_finishes_even_if_step_0_is_never_reported(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (2.0, sd.KEY_FINISH)])
        orig = t.send_command
        count = []

        def send(command):
            if command == T0:
                count.append(command)
                if len(count) == 2:
                    t.replies[T0] = [loco_line(2)]     # the CSB1 reports the ramp once, never step 0
            orig(command)
        t.send_command = send
        self.record(t)
        self.assertEqual(d.run(), "completed: finished with q")
        wait = self.sent_at(sl.KILL_ALL, 1) - self.sent_at(T0, 1)
        self.assertGreaterEqual(wait, sd.FINISH_WAIT_S - 1e-9)
        self.assertLess(wait, sd.FINISH_WAIT_S + 0.5)


class ConfirmationTests(DriveCase):
    def run_with_reply(self, reply, keys=((0.0, sd.KEY_UP),)):
        d, t = self.make(keys=list(keys) + [(5.0, sd.KEY_FINISH)])
        if reply is None:
            t.silent.add(T4)
        else:
            t.replies[T4] = reply
        return d, t

    def test_no_answer_within_1_s_stops(self) -> None:
        d, t = self.run_with_reply(None)
        with self.assertRaisesRegex(sl.Aborted, "no answer from the CSB1 to <t 6313 4 1> within 1 s"):
            d.run()
        self.assert_stop_ran(t, d)
        self.assertEqual(self.speeds(t), [T0, T4])

    def test_wrong_answers_stop(self) -> None:
        cases = {"reverse": (loco_line(4, forward=False), "reverse"),
                 "estop": (loco_line(0, estop=True), "emergency"),
                 "too fast": (loco_line(8), "not 0 to 4"),
                 "above the cap": (loco_line(28), "above the cap")}
        for name, (reply, words) in cases.items():
            with self.subTest(name=name):
                self.setUp()
                d, t = self.run_with_reply([reply])
                with self.assertRaisesRegex(sl.Aborted, words):
                    d.run()
                self.assert_stop_ran(t, d)

    def test_ramp_value_is_accepted(self) -> None:
        d, t = self.run_with_reply([loco_line(2)])
        self.assertEqual(d.run(), "completed: finished with q")

    def test_report_faster_than_anything_sent_stops(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (2.0, lambda: t.inject(loco_line(8)))])
        with self.assertRaisesRegex(sl.Aborted, "faster than anything sent"):
            d.run()
        self.assert_stop_ran(t, d)

    def test_one_speed_command_at_a_time(self) -> None:
        # Up and Down in the same tick: the target is back where it was, so nothing is sent.
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (1.0, sd.KEY_DOWN), (3.0, sd.KEY_FINISH)])
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T0])
        # Down while <t 6313 8 1> waits for its answer: the next <t> goes only once that answer is in.
        self.setUp()
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (1.1, sd.KEY_DOWN),
                               (1.6, lambda: t.inject(loco_line(8))), (3.0, sd.KEY_FINISH)])
        t.silent.add(T8)
        self.record(t)
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T8, T4, T0])
        self.assertGreaterEqual(self.sent_at(T4, 1) - self.sent_at(T8), 0.6 - 1e-9)


class StopTriggerTests(DriveCase):
    def drive_then(self, action, at=2.0):
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (at, lambda: action(t))])
        return d, t

    def test_faults_stop_at_once_without_grace(self) -> None:
        for line in ("<* TRACK A POWER OVERLOAD 5668mA (max 4998mA) detected after  100msec. Pause   40msec *>",
                     "<* TRACK A FAULT PIN (100msec ignore) *>", "<* TRACK A ALERT FAULT *>"):
            with self.subTest(line=line):
                self.setUp()
                injected = []
                d, t = self.drive_then(lambda t: (injected.append(self.clock.now), t.inject(line)))
                self.record(t)
                with self.assertRaisesRegex(sl.Aborted, "track fault"):
                    d.run()
                self.assert_stop_ran(t, d)
                self.assertEqual(self.speeds(t), [T0, T4, T8])
                # No grace: the stop sequence starts on the next read, not after FaultWatch's 5 s.
                self.assertLessEqual(self.sent_at(sl.KILL_ALL, 1) - injected[0], sd.TICK_S + 1e-6)

    def test_power_off_restart_and_refusal_stop(self) -> None:
        cases = {"<p0>": "track power off", "<p0 MAIN>": "track power off",
                 "<* License GPLv3 fsf.org (c) dcc-ex.com *>": "restarted", "<iDCC-EX V-5.6.6 / ...>": "restarted",
                 "<X>": "refused"}
        for line, words in cases.items():
            with self.subTest(line=line):
                self.setUp()
                d, t = self.drive_then(lambda t: t.inject(line))
                with self.assertRaisesRegex(sl.Aborted, words):
                    d.run()
                self.assert_stop_ran(t, d)

    def test_link_down_runs_the_stop_sequence(self) -> None:
        d, t = self.drive_then(lambda t: setattr(t, "link_down", True))
        with self.assertRaises(dcc.LinkDown):
            d.run()
        self.assertEqual(t.sent[-len(STOP):], STOP)   # every stop command was still attempted

    def test_ctrl_c_runs_the_stop_sequence(self) -> None:
        def interrupt(t):
            raise KeyboardInterrupt
        d, t = self.drive_then(interrupt)
        with self.assertRaises(KeyboardInterrupt):
            d.run()
        self.assert_stop_ran(t, d)
        self.assertTrue(d.power_off_confirmed)

    def test_eof_on_the_terminal_runs_the_stop_sequence(self) -> None:
        def eof(t):
            raise EOFError("the terminal closed")
        d, t = self.drive_then(eof)
        with self.assertRaises(EOFError):
            d.run()
        self.assert_stop_ran(t, d)

    def test_sigquit_is_handled_like_ctrl_c(self) -> None:
        self.assertEqual(sl.SupervisedLap.HANDLED_SIGNALS, (signal.SIGINT, signal.SIGTERM, signal.SIGHUP))
        self.assertEqual(sd.SupervisedDrive.HANDLED_SIGNALS,
                         (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT))
        before = signal.getsignal(signal.SIGQUIT)
        during_stop = []
        d, t = self.drive_then(lambda t: signal.raise_signal(signal.SIGQUIT))
        orig = t.send_command

        def send(command):
            if command == sl.POWER_OFF and t.sent and t.sent[-1] == sl.ESTOP_ALL:
                during_stop.append(signal.getsignal(signal.SIGQUIT))
            orig(command)
        t.send_command = send
        with self.assertRaisesRegex(sl.Hangup, "SIGQUIT"):
            d.run()
        self.assert_stop_ran(t, d)
        self.assertEqual(during_stop[-1], signal.SIG_IGN)          # ignored while the stop sequence runs
        self.assertEqual(signal.getsignal(signal.SIGQUIT), before)  # and restored after

    def test_sigterm_and_sighup_still_stop(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sig=sig):
                self.setUp()
                d, t = self.drive_then(lambda t, sig=sig: signal.raise_signal(sig))
                with self.assertRaises(sl.Hangup):
                    d.run()
                self.assert_stop_ran(t, d)


class SignalDuringOutputTests(DriveCase):
    """A stop signal that lands while a line is written must never be lost (the handler ignores every later
    signal, so a dropped first one would leave Ctrl-C, STOP LAP and kill doing nothing)."""

    def run_signalled(self, sig, where, swallow):
        """Drive to step 8, then raise ``sig`` from inside say() or status(); ``swallow``: output code that
        catches and drops even KeyboardInterrupt (as a library deep in the output path might)."""
        fired = []
        sends_after = []

        def output(text):
            hit = ("8/24" in text) if where == "status" else ("sent <t 6313 8 1>" in text)
            if hit and not fired:
                fired.append(self.clock.now)
                if swallow:
                    try:
                        signal.raise_signal(sig)
                    except BaseException:
                        pass
                else:
                    signal.raise_signal(sig)

        kw = {"status": output} if where == "status" else {}
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (2.0, sd.KEY_UP), (9.0, sd.KEY_FINISH)], **kw)
        if where == "say":
            d._say_raw = lambda msg: (self.said.append(msg), output(msg))
        orig = t.send_command

        def send(command):
            if fired:
                sends_after.append((self.clock.now, command))
            orig(command)
        t.send_command = send
        before = {x: signal.getsignal(x) for x in sd.SupervisedDrive.HANDLED_SIGNALS}
        return d, t, fired, sends_after, before

    def check(self, d, t, fired, sends_after, before):
        self.assertEqual(len(fired), 1)
        self.assert_stop_ran(t, d)
        self.assertTrue(d.power_off_confirmed)
        # Nothing but the stop sequence after the signal, and it started within one tick.
        self.assertEqual([c for _, c in sends_after], STOP)
        self.assertLessEqual(sends_after[0][0] - fired[0], sd.TICK_S + 1e-6)
        self.assertNotIn(T12, t.sent)
        self.assertEqual({x: signal.getsignal(x) for x in before}, before)   # handlers restored afterwards

    def test_ctrl_c_inside_say_runs_the_stop_sequence(self) -> None:
        for swallow in (False, True):
            with self.subTest(swallow=swallow):
                self.setUp()
                d, t, fired, after, before = self.run_signalled(signal.SIGINT, "say", swallow)
                with self.assertRaises(KeyboardInterrupt):
                    d.run()
                self.check(d, t, fired, after, before)

    def test_stop_signals_inside_the_status_line_run_the_stop_sequence(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            for swallow in (False, True):
                with self.subTest(sig=sig, swallow=swallow):
                    self.setUp()
                    d, t, fired, after, before = self.run_signalled(sig, "status", swallow)
                    expected = KeyboardInterrupt if sig == signal.SIGINT else sl.Hangup
                    with self.assertRaises(expected):
                        d.run()
                    self.check(d, t, fired, after, before)

    def test_a_dropped_signal_is_raised_again_on_the_next_tick(self) -> None:
        # The backstop on its own: the handler ran but its exception went nowhere.
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (2.0, lambda: setattr(d._run_signals, "caught", signal.SIGTERM)),
                               (9.0, sd.KEY_FINISH)])
        self.record(t)
        with self.assertRaisesRegex(sl.Hangup, "SIGTERM"):
            d.run()
        self.assert_stop_ran(t, d)
        self.assertEqual(self.speeds(t), [T0, T4])

    def test_output_queue_survives_a_put_cut_short_by_a_signal(self) -> None:
        # A KeyboardInterrupt between Queue._put and unfinished_tasks += 1 leaves the count one short: the
        # writer's task_done() then raises ValueError. The writer thread must keep going.
        stream = io.StringIO()
        out = sd.OutputQueue(stream)
        with out._q.mutex:
            out._q._put("cut short\n")         # in the queue, but not counted
            out._q.not_empty.notify()
        out.start()
        out.say("after")
        deadline = time.monotonic() + 2.0
        while "after" not in stream.getvalue() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(stream.getvalue(), "cut short\nafter\n")
        self.assertTrue(out._thread.is_alive())
        out.close(1.0)


class ReportRangeTests(DriveCase):
    """Once a speed is confirmed, a report may only come down towards the speed sent, never go back up."""

    def test_unrequested_speed_up_after_a_stop_runs_the_stop_sequence(self) -> None:
        d, t = self.make(keys=TO_24 + [(6.0, sd.KEY_STOP), (8.0, lambda: t.inject(loco_line(20))),
                                       (12.0, sd.KEY_FINISH)])
        with self.assertRaisesRegex(sl.Aborted, "step 20, faster than anything sent"):
            d.run()
        self.assert_stop_ran(t, d)
        self.assertEqual(self.speeds(t)[-1], T0)

    def test_unrequested_speed_up_after_a_slow_down_runs_the_stop_sequence(self) -> None:
        d, t = self.make(keys=TO_24 + [(6.0, sd.KEY_DOWN), (8.0, lambda: t.inject(loco_line(24))),
                                       (12.0, sd.KEY_FINISH)])
        with self.assertRaisesRegex(sl.Aborted, "step 24, faster than anything sent"):
            d.run()
        self.assert_stop_ran(t, d)

    def test_ramp_reports_coming_down_are_accepted(self) -> None:
        ramp = [loco_line(n) for n in (20, 16, 9, 4, 0)]
        d, t = self.make(keys=TO_24 + [(5.5, lambda: t.replies.__setitem__(T0, ramp)), (6.0, sd.KEY_STOP),
                                       (8.0, sd.KEY_FINISH)])
        self.assertEqual(d.run(), "completed: finished with q")
        self.assertEqual(d.step, 0)
        self.assertEqual(d.top_step, 24)

    def test_ramp_going_back_up_runs_the_stop_sequence(self) -> None:
        ramp = [loco_line(n) for n in (20, 12, 16)]
        d, t = self.make(keys=TO_24 + [(5.5, lambda: t.replies.__setitem__(T0, ramp)), (6.0, sd.KEY_STOP),
                                       (8.0, sd.KEY_FINISH)])
        with self.assertRaisesRegex(sl.Aborted, "step 16, faster than anything sent"):
            d.run()
        self.assert_stop_ran(t, d)

    def test_report_up_to_the_speed_sent_is_accepted(self) -> None:
        # Speeding up, a ramp report at or below the speed sent is fine at any time.
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, sd.KEY_UP), (1.2, lambda: t.inject(loco_line(6))),
                               (1.5, lambda: t.inject(loco_line(8))), (3.0, sd.KEY_FINISH)])
        t.replies[T8] = [loco_line(5)]
        self.assertEqual(d.run(), "completed: finished with q")

    def test_still_reported_moving_after_speed_0_counts_as_moving(self) -> None:
        # SPACE from 24; the CSB1 reports step 20 once and never 0. No key: beep at 15 s, then the stop
        # sequence at 25 s, not the 5 min idle finish.
        d, t = self.make(keys=TO_24 + [(5.5, lambda: t.replies.__setitem__(T0, [loco_line(20)])),
                                       (6.0, sd.KEY_STOP)])
        self.record(t)
        with self.assertRaisesRegex(sl.Aborted, "still reports loco 6313 at step 20"):
            d.run()
        self.assert_stop_ran(t, d)
        space = self.sent_at(T0, 1)
        self.assertAlmostEqual(self.sent_at(sl.KILL_ALL, 1) - space, sd.ATTENTION_ABORT_S, delta=0.3)
        beeps = [m for m in self.said if m.startswith("\a")]
        self.assertEqual(len(beeps), 1)
        self.assertIn("last reported loco 6313 at step 20", beeps[0])

    def test_enter_keeps_a_stale_report_from_stopping_the_drive(self) -> None:
        d, t = self.make(keys=TO_24 + [(5.5, lambda: t.replies.__setitem__(T0, [loco_line(20)])),
                                       (6.0, sd.KEY_STOP)] + every(sd.KEY_ENTER, 16.0, 60.0, 10.0)
                         + [(60.0, sd.KEY_FINISH)])
        self.assertEqual(d.run(), "completed: finished with q")


class StopLoggingTests(DriveCase):
    def test_default_logger_never_writes_to_the_terminal(self) -> None:
        d = sd.SupervisedDrive(sd.FakeCSB1(PLAN.commands), ask=lambda p, default="": "", say=lambda m: None)
        self.assertIs(d._log, sd.quiet_log)
        self.assertFalse(sd.quiet_log.propagate)
        self.assertTrue(all(isinstance(h, logging.NullHandler) for h in sd.quiet_log.handlers))

    def test_failed_stop_command_goes_to_the_output_queue_not_stderr(self) -> None:
        seen = []

        class Recorder(logging.Handler):
            def emit(self, record):
                seen.append(record.getMessage())

        root = logging.getLogger()
        handler = Recorder()
        root.addHandler(handler)
        self.addCleanup(root.removeHandler, handler)

        def fail_then_stop():
            t.fail_on.add(sl.KILL_ALL)
            raise KeyboardInterrupt

        t = sd.FakeCSB1(PLAN.commands, wait=self.clock.advance)
        it = iter(("ON", "GO"))
        d = sd.SupervisedDrive(t, ask=lambda p, default="": next(it), say=self.said.append, clock=self.clock,
                               sleep=lambda s: None, mute=False,
                               keys=FakeKeys(self.clock, [(0.0, sd.KEY_UP), (1.0, fail_then_stop)]))
        with self.assertRaises(KeyboardInterrupt):
            d.run()
        self.assertEqual(seen, [])                       # nothing reached the root logger (stderr)
        self.assertTrue(any(m.startswith("  could not send </ KILL ALL>") for m in self.said))
        self.assertEqual(t.sent[-len(STOP) + 1:], STOP[1:])  # the rest of the stop sequence still went out
        self.assertTrue(d.power_off_confirmed)
        self.assertFalse(d.stop_ok)


class TimerTests(DriveCase):
    def test_attention_beeps_at_15_s_and_eases_to_0_at_20_s(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (25.0, sd.KEY_UP), (27.0, sd.KEY_FINISH)])
        self.record(t)
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T0, T4, T0])
        up = self.sent_at(T4)
        self.assertAlmostEqual(self.sent_at(T0, 1) - up, sd.ATTENTION_STOP_S, delta=0.3)
        self.assertGreater(self.sent_at(T4, 1), self.sent_at(T0, 1))       # Up carries on
        self.assertEqual([c for at, c in self.times if c == sl.POWER_OFF and at < self.sent_at(T4, 1)], [sl.POWER_OFF])  # power stays on: only the clear step's <0>
        beeps = [m for m in self.said if m.startswith("\a")]
        self.assertEqual(len(beeps), 1)
        self.assertTrue(any("Press Up to carry on" in m for m in self.said))

    def test_enter_and_speed_keys_keep_it_going(self) -> None:
        keys = [(0.0, sd.KEY_UP)] + every(sd.KEY_ENTER, 10.0, 60.0, 10.0) + [(60.0, sd.KEY_FINISH)]
        d, t = self.make(keys=keys)
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T0])
        self.assertFalse(any(m.startswith("\a") for m in self.said))

    def test_idle_5_min_at_0_finishes(self) -> None:
        d, t = self.make()
        self.record(t)
        self.assertEqual(d.run(), "completed: finished after 5 min at speed 0")
        self.assertGreaterEqual(self.sent_at(sl.KILL_ALL, 1) - self.sent_at(T0), sd.IDLE_LIMIT_S)
        self.assertEqual(self.speeds(t), [T0])
        self.assertEqual(t.sent[-len(STOP):], STOP)

    def test_session_capped_at_10_min_with_no_speed_ups_in_the_last_30_s(self) -> None:
        keys = [(0.0, sd.KEY_UP)] + every(sd.KEY_ENTER, 10.0, 700.0, 10.0) + [(575.0, sd.KEY_UP)]
        d, t = self.make(keys=keys)
        self.assertEqual(d.run(), "completed: finished: the 10 min session limit")
        self.assertEqual(self.speeds(t), [T0, T4, T0])
        self.assertTrue(any("No speed-ups in the last 30 s" in m for m in self.said))

    def test_idle_clock_restarts_after_moving(self) -> None:
        keys = [(200.0, sd.KEY_UP), (201.0, sd.KEY_STOP)]
        d, t = self.make(keys=keys)
        self.record(t)
        d.run()
        self.assertEqual(self.speeds(t), [T0, T4, T0])
        self.assertTrue(d.ended_by.startswith("finished after 5 min"))
        self.assertGreaterEqual(self.sent_at(sl.KILL_ALL, 1) - self.sent_at(T0, 1), sd.IDLE_LIMIT_S)


class MuteTests(DriveCase):
    def test_mute_press_waits_for_the_speed_answer(self) -> None:
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (0.5, lambda: t.inject(loco_line(4))), (3.0, sd.KEY_FINISH)])
        t.silent.add(T4)                 # its answer comes 0.5 s later
        d._control = FakeControl(lambda: T4 in t.sent, True)
        order = []
        orig_read = t.read_line

        def read_line(timeout):
            line = orig_read(timeout)
            if line:
                order.append(("rx", line))
            return line
        t.read_line = read_line
        orig = t.send_command

        def send(command):
            order.append(("tx", command))
            orig(command)
        t.send_command = send
        self.assertEqual(d.run(), "completed: finished with q")
        t4, mute = order.index(("tx", T4)), order.index(("tx", sl.MUTE_ON))
        answer = order.index(("rx", loco_line(4)))
        self.assertLess(t4, answer)
        self.assertLess(answer, mute)    # F8 only after the speed answer was read
        self.assertTrue(d.mute)

    def test_speed_change_waits_after_a_mute_change(self) -> None:
        d, t = self.make(keys=[(0.3, sd.KEY_UP), (3.0, sd.KEY_FINISH)])
        d._control = FakeControl(lambda: T0 in t.sent, True)
        t.silent.add(sl.MUTE_ON)         # its answer never comes: the quiet time runs out instead
        self.record(t)
        self.assertEqual(d.run(), "completed: finished with q")
        self.assertGreaterEqual(self.sent_at(T4) - self.sent_at(sl.MUTE_ON), sd.CONFIRM_S - 1e-9)
        self.assertTrue(d.mute)


# ---- output, watchdog and terminal ----------------------------------------------------------------------


class BlockedStream:
    """A terminal that stopped reading: every write waits until released."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.written = []

    def write(self, text):
        self.release.wait()
        self.written.append(text)

    def flush(self):
        pass


class OutputTests(DriveCase):
    def test_blocked_output_still_lets_the_stop_sequence_go_out(self) -> None:
        stream = BlockedStream()
        self.addCleanup(stream.release.set)
        out = sd.OutputQueue(stream, maxsize=8)
        out.start()

        def interrupt(t):
            raise KeyboardInterrupt
        t = sd.FakeCSB1(PLAN.commands, wait=self.clock.advance)
        it = iter(("ON", "GO"))
        d = sd.SupervisedDrive(t, ask=lambda p, default="": next(it), say=out.say, status=out.status,
                               keys=FakeKeys(self.clock, [(0.0, sd.KEY_UP), (1.0, sd.KEY_UP),
                                                          (2.0, lambda: interrupt(t))]),
                               clock=self.clock, sleep=lambda s: None, logger=QUIET, mute=False)
        began = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            d.run()
        self.assertLess(time.monotonic() - began, 5.0)
        self.assertEqual(t.sent[-len(STOP):], STOP)
        self.assertTrue(d.power_off_confirmed)
        self.assertGreater(out.dropped, 0)
        closed = time.monotonic()
        out.close(0.2)                     # never waits long for a stuck terminal
        self.assertLess(time.monotonic() - closed, 1.0)

    def test_output_queue_writes_in_order_and_redraws_status_in_place(self) -> None:
        stream = io.StringIO()
        out = sd.OutputQueue(stream)
        out.start()
        out.say("one")
        out.status("6313 speed 0/24")
        out.say("two")
        self.assertTrue(out.wait_written(2.0))
        out.close(1.0)
        self.assertEqual(stream.getvalue(), f"one\n{sd.CLEAR_LINE}6313 speed 0/24{sd.CLEAR_LINE}two\n")

    def test_status_redrawn_only_when_it_changes(self) -> None:
        drawn = []
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (5.0, sd.KEY_FINISH)], status=drawn.append, columns=lambda: 200)
        d.run()
        self.assertTrue(drawn)
        self.assertLess(len(drawn), 5 / sd.TICK_S)   # not every tick
        self.assertTrue(all("Enter still-watching  q finish  Ctrl-C EMERGENCY" in line for line in drawn))
        self.assertTrue(any("6313 speed 4/24 FWD" in line for line in drawn))

    def test_status_line_fits_the_terminal(self) -> None:
        # On the Pi's 80-column terminal the in-place redraw must never wrap (it would scroll every second).
        for columns in (80, 60, 40):
            with self.subTest(columns=columns):
                self.setUp()
                drawn = []
                d, t = self.make(keys=TO_24 + [(6.0, sd.KEY_STOP), (8.0, sd.KEY_FINISH)], status=drawn.append,
                                 columns=lambda: columns)
                d.run()
                self.assertTrue(drawn)
                self.assertTrue(all(len(line) <= columns - 1 for line in drawn), max(drawn, key=len))
                self.assertTrue(any("6313 speed 24/24 FWD" in line for line in drawn))
        drawn = []
        self.setUp()
        d, t = self.make(keys=[(0.5, sd.KEY_FINISH)], status=drawn.append, columns=lambda: 80)
        d.run()
        self.assertTrue(all(line.endswith(" | Ctrl-C EMERGENCY") and "left" in line for line in drawn))


class WatchdogTests(DriveCase):
    def test_fires_once_when_beats_stop(self) -> None:
        clock = FakeClock(0.0)
        fired = []
        w = sd.StallWatchdog(2.0, clock=clock, fire=lambda: fired.append(clock.now), poll_s=0.01)
        w.start()
        try:
            for _ in range(20):
                clock.now += 0.5
                w.beat()
                time.sleep(0.005)
            self.assertEqual(fired, [])
            clock.now += 2.5
            deadline = time.monotonic() + 2.0
            while not fired and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.05)
            self.assertEqual(len(fired), 1)
            self.assertTrue(w.fired)
        finally:
            w.stop()

    def test_stopped_watchdog_never_fires(self) -> None:
        clock = FakeClock(0.0)
        fired = []
        w = sd.StallWatchdog(1.0, clock=clock, fire=lambda: fired.append(1), poll_s=0.01)
        w.start()
        w.stop()
        clock.now += 10
        time.sleep(0.05)
        self.assertEqual(fired, [])

    def test_stalled_loop_is_interrupted_and_the_stop_sequence_runs(self) -> None:
        # Real thread, real SIGINT to the main thread: a read that hangs for 5 s is cut after about 0.3 s.
        w = sd.StallWatchdog(0.3, poll_s=0.02)
        d, t = self.make(keys=[(0.0, sd.KEY_UP), (1.0, lambda: setattr(t, "hang", True))], watchdog=w)
        orig_read = t.read_line

        def read_line(timeout):
            if getattr(t, "hang", False):
                t.hang = False
                time.sleep(5.0)          # the loop is stuck here
            return orig_read(timeout)
        t.read_line = read_line
        before = signal.getsignal(signal.SIGINT)
        began = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            d.run()
        self.assertLess(time.monotonic() - began, 3.0)
        self.assertTrue(w.fired)
        self.assert_stop_ran(t, d)
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_watchdog_runs_only_while_driving(self) -> None:
        w = FakeWatchdog()
        d, t = self.make(keys=[(1.0, sd.KEY_FINISH)], watchdog=w)
        d.run()
        self.assertEqual((w.started, w.stopped), (1, 1))
        self.assertGreater(w.beats, 5)


class FakeTermios:
    """Records termios calls. Constants are the real ones."""

    def __init__(self, attrs=None, interrupt_restore=0, fail_flush=False, on_flush=None) -> None:
        for name in ("IXON", "IXOFF", "ICANON", "ECHO", "ISIG", "VMIN", "VTIME", "VQUIT", "VSUSP", "TCSANOW",
                     "TCIFLUSH", "ICRNL", "OPOST", "VINTR"):
            setattr(self, name, getattr(termios, name))
        cc = [b"\x03", b"\x1c", b"\x7f", b"\x15", b"\x04", 0, 1, b"\x00", b"\x11", b"\x13", b"\x1a"] + [b"\x00"] * 21
        self.attrs = attrs or [termios.ICRNL | termios.IXON | termios.IXOFF, termios.OPOST, 0,
                               termios.ICANON | termios.ECHO | termios.ISIG, 15, 15, cc]
        self.calls = []
        self.interrupt_restore = interrupt_restore
        self.fail_flush = fail_flush
        self.on_flush = on_flush

    def tcgetattr(self, fd):
        self.calls.append(("get", fd))
        return [self.attrs[0], self.attrs[1], self.attrs[2], self.attrs[3], self.attrs[4], self.attrs[5],
                list(self.attrs[6])]

    def tcsetattr(self, fd, when, attrs):
        if attrs == self.attrs and self.interrupt_restore:
            self.interrupt_restore -= 1
            raise KeyboardInterrupt
        self.calls.append(("set", when, attrs))

    def tcflush(self, fd, queue):
        if self.fail_flush:
            raise termios.error("flush failed")
        if self.on_flush:
            self.on_flush()
        self.calls.append(("flush", queue))


class TerminalTests(unittest.TestCase):
    def test_drive_mode_flags(self) -> None:
        t = FakeTermios()
        new = sd.drive_termios(t.attrs, t)
        self.assertFalse(new[0] & termios.IXON)
        self.assertFalse(new[0] & termios.IXOFF)
        self.assertTrue(new[0] & termios.ICRNL)              # the rest of the input flags are kept
        self.assertFalse(new[3] & termios.ICANON)
        self.assertFalse(new[3] & termios.ECHO)
        self.assertTrue(new[3] & termios.ISIG)               # Ctrl-C still sends SIGINT
        self.assertEqual(new[1], t.attrs[1])                 # output processing unchanged
        self.assertEqual(new[6][termios.VQUIT], sd.VDISABLE)
        self.assertEqual(new[6][termios.VSUSP], sd.VDISABLE)
        self.assertEqual(new[6][termios.VINTR], b"\x03")
        self.assertEqual((new[6][termios.VMIN], new[6][termios.VTIME]), (1, 0))
        self.assertEqual(t.attrs[6][termios.VQUIT], b"\x1c")  # the saved mode is not changed

    def test_mode_set_then_type_ahead_flushed_then_restored(self) -> None:
        t = FakeTermios()
        with sd.TerminalMode(0, t):
            pass
        kinds = [c[0] for c in t.calls]
        self.assertEqual(kinds, ["get", "set", "flush", "set"])
        self.assertEqual(t.calls[2], ("flush", termios.TCIFLUSH))
        self.assertEqual(t.calls[1][2], sd.drive_termios(t.attrs, t))
        self.assertEqual(t.calls[3][2], t.attrs)

    def test_restored_when_the_loop_raises(self) -> None:
        t = FakeTermios()
        with self.assertRaises(sl.Aborted):
            with sd.TerminalMode(0, t):
                raise sl.Aborted("fault")
        self.assertEqual(t.calls[-1], ("set", termios.TCSANOW, t.attrs))

    def test_restore_survives_a_signal_and_passes_it_on(self) -> None:
        t = FakeTermios(interrupt_restore=1)
        mode = sd.TerminalMode(0, t)
        mode.__enter__()
        with self.assertRaises(KeyboardInterrupt):
            mode.__exit__(None, None, None)
        self.assertEqual(t.calls[-1], ("set", termios.TCSANOW, t.attrs))
        mode.restore()                                          # idempotent
        self.assertEqual(sum(1 for c in t.calls if c[0] == "set"), 2)

    def test_failed_flush_restores_the_mode(self) -> None:
        t = FakeTermios(fail_flush=True)
        with self.assertRaises(termios.error):
            with sd.TerminalMode(0, t):
                self.fail("entered")
        self.assertEqual(t.calls[-1], ("set", termios.TCSANOW, t.attrs))

    def test_terminal_mode_only_while_driving(self) -> None:
        clock = FakeClock(0.0)
        t = sd.FakeCSB1(PLAN.commands, wait=clock.advance)
        term = RecordingTerminal(t)
        it = iter(("ON", "GO"))
        d = sd.SupervisedDrive(t, ask=lambda p, default="": next(it), say=lambda m: None, terminal=term,
                               keys=FakeKeys(clock, [(0.0, sd.KEY_UP), (1.0, lambda: t.inject("<p0>"))]),
                               clock=clock, sleep=lambda s: None, logger=QUIET, mute=False)
        with self.assertRaises(sl.Aborted):
            d.run()
        self.assertEqual(term.entered_at[-1], T0)          # after GO's speed 0 ...
        self.assertNotIn(sl.KILL_ALL, term.left_at[len(CLEAR):])   # ... and left before the stop sequence

    def test_type_ahead_is_thrown_away(self) -> None:
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(lambda: os.close(w) if w is not None else None)
        keys = sd.TerminalKeys(r)

        def drain():
            while True:
                import select
                ready, _, _ = select.select([r], [], [], 0)
                if not ready:
                    return
                os.read(r, 1024)
        os.write(w, b"\x1b[A\x1b[A+++")            # typed before GO
        with sd.TerminalMode(r, FakeTermios(on_flush=drain)):
            self.assertEqual(keys.read(), [])
            os.write(w, b"+")
            self.assertEqual(keys.read(), [sd.KEY_UP])

    def test_key_reader_eof(self) -> None:
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        keys = sd.TerminalKeys(r)
        os.write(w, b"q")
        os.close(w)
        with self.assertRaises(EOFError):
            keys.read()

    def test_parse_keys(self) -> None:
        keys, rest = sd.parse_keys(b"\x1b[A\x1bOA+\x1b[B\x1bOB- 0\r\nqQx\x1b[C")
        self.assertEqual(keys, ["up", "up", "up", "down", "down", "down", "stop", "stop", "enter", "enter",
                                "finish", "finish"])
        self.assertEqual(rest, b"")
        keys, rest = sd.parse_keys(b"+\x1b[")
        self.assertEqual((keys, rest), (["up"], b"\x1b["))
        self.assertEqual(sd.parse_keys(rest + b"A"), (["up"], b""))
        self.assertEqual(sd.parse_keys(b"\x1b"), ([], b"\x1b"))
        self.assertEqual(sd.parse_keys(b"\x1bx+"), (["up"], b""))


class LogTests(unittest.TestCase):
    def test_log_line(self) -> None:
        import datetime as dt
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "data" / "drives.log"
            sd.append_drive_log(path, mode="simulate", names=["Pat Example"], result="completed: finished with q",
                                top_step=12, duration_s=95.4, power_off_confirmed=True,
                                wall=lambda: dt.datetime(2026, 12, 11, 20, 0, 0))
            self.assertEqual(path.read_text(), "2026-12-11T20:00:00 mode=simulate operators=Pat Example loco=6313 "
                                               "cap=24 top_step=12 duration_s=95 result=completed: finished with q "
                                               "power_off_confirmed=yes\n")

    def test_own_log_file(self) -> None:
        self.assertEqual(sd.DEFAULT_LOG.name, "supervised_drives.log")
        self.assertNotEqual(sd.DEFAULT_LOG, sl.DEFAULT_LOG)


if __name__ == "__main__":
    unittest.main()
