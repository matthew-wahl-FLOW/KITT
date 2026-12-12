"""Tests for drive_guardian.py. A socketpair stands in for the CSB1 port: no device is ever opened."""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from services.pi_services import drive_guardian as dg
from services.pi_services import link_monitor as lm
from services.pi_services import link_tap as lt
from services.pi_services import supervised_drive as sd
from services.pi_services import supervised_lap as sl

REPO = pathlib.Path(__file__).resolve().parents[2]
STOP_645 = [c for c in sd.DRIVE_PLANS[645].lap.stop_sequence if c is not None]
STOP_6313 = [c for c in sd.DRIVE_PLANS[6313].lap.stop_sequence if c is not None]
WALL = lambda: dt.datetime(2026, 12, 11, 23, 0, 0)   # noqa: E731


def read_all(sock: socket.socket, wait_s: float = 3.0, until: bytes = b"<F 645 2 0>") -> bytes:
    """Read what the guardian wrote to the fake port, until ``until`` has arrived or ``wait_s`` passed."""
    sock.settimeout(0.2)
    data = b""
    end = time.monotonic() + wait_s
    while time.monotonic() < end and until not in data:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            continue
        if not chunk:
            break
        data += chunk
    return data


class FakeTap:
    def __init__(self) -> None:
        self.events = []

    def emit(self, direction, line="", note=""):
        self.events.append((direction, line, note))


class GuardianInProcessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.port, self.csb1 = socket.socketpair()          # guardian's port end, the fake CSB1's end
        self.mine, self.theirs = socket.socketpair()        # the drive's control end, the guardian's
        self.tmp = tempfile.TemporaryDirectory()
        self.log = pathlib.Path(self.tmp.name) / "drives.log"
        self.said = []
        for s in (self.port, self.csb1, self.mine, self.theirs):
            self.addCleanup(s.close)
        self.addCleanup(self.tmp.cleanup)

    def guardian(self, loco=645):
        self.taps = FakeTap()
        # The guardian closes its port fd after a takeover: give it its own copy of the fake port.
        return dg.Guardian(os.dup(self.port.fileno()), self.theirs, loco, log_path=self.log, sleep=lambda s: None,
                           wall=WALL, say=self.said.append, tap=self.taps)

    def test_released_sends_nothing(self) -> None:
        g = self.guardian()
        self.mine.sendall(dg.RELEASE)
        self.assertEqual(g.run(), 0)
        self.assertEqual(g.sent, [])
        self.csb1.setblocking(False)
        with self.assertRaises(BlockingIOError):
            self.csb1.recv(64)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.said, [])

    def test_ready_is_sent_first(self) -> None:
        g = self.guardian()
        self.mine.sendall(dg.RELEASE)
        g.run()
        self.assertEqual(self.mine.recv(8), dg.READY)

    def test_tells_kitt_link_it_holds_the_port_before_ready(self) -> None:
        g = self.guardian()
        self.mine.sendall(dg.RELEASE)
        g.run()
        self.assertEqual(len(self.taps.events), 1)               # one harmless event; nothing sent
        direction, _, note = self.taps.events[0]
        self.assertEqual(direction, "open")
        self.assertIn("sends nothing unless the drive ends", note)

    def test_takeover_is_shown_in_kitt_link_and_the_port_closed_first(self) -> None:
        order = []
        g = self.guardian()
        g._say = lambda msg: order.append(("say", g._fd))
        real_log = dg.append_guardian_log
        with mock.patch.object(dg, "append_guardian_log",
                               lambda *a, **k: (order.append(("log", g._fd)), real_log(*a, **k))):
            self.mine.close()
            self.csb1.sendall(b"<p0>\n")
            g.run()
        self.assertEqual(order, [("log", -1), ("say", -1)])      # the port was closed before both
        directions = [d for d, _, _ in self.taps.events]
        self.assertEqual(directions[:2], ["open", "open"])
        self.assertIn("tx", directions)
        self.assertEqual(directions[-1], "close")

    def test_drive_gone_sends_the_exact_stop_sequence_and_confirms_power_off(self) -> None:
        g = self.guardian()
        self.mine.close()                                  # the drive died: its end closed, no RELEASE
        self.csb1.sendall(b"<p0>\n")                       # the CSB1's answer to <0> (queued in advance)
        self.assertEqual(g.run(), 0)
        self.assertEqual(g.sent, STOP_645)
        self.assertEqual(read_all(self.csb1), "".join(STOP_645).encode())
        self.assertIn("<p0>", g.replies)
        self.assertEqual(self.log.read_text(), "2026-12-11T23:00:00 mode=guardian loco=645 result=the drive ended "
                                               "without a confirmed stop; the guardian sent the stop sequence "
                                               "power_off_confirmed=yes\n")
        self.assertIn("the CSB1 confirmed track power is off", self.said[0])

    def test_no_power_off_reply_says_pull_power(self) -> None:
        g = self.guardian(6313)
        self.mine.close()
        self.assertEqual(g.run(), 2)
        self.assertEqual(g.sent, STOP_6313)
        self.assertIn("power_off_confirmed=no", self.log.read_text())
        self.assertIn("NOT confirmed: pull track power by hand", self.said[0])

    def test_only_stop_commands_can_be_written(self) -> None:
        g = self.guardian()
        for command in ("<1 MAIN>", "<t 645 4 1>", "</ START 101>", "<T 1 1>"):
            with self.assertRaises(OSError):
                g._write(command)
        self.assertEqual(set(STOP_645), g._allowed)
        self.assertNotIn(sl.POWER_ON, g._allowed)

    def test_only_approved_drive_locos(self) -> None:
        for loco in (3176, 688, True, "645"):
            with self.assertRaises(ValueError):
                dg.stop_sequence(loco)
        self.assertEqual(dg.stop_sequence(645), sd.DRIVE_PLANS[645].lap.stop_sequence)


class GuardianProcessTests(unittest.TestCase):
    """The real guardian program, started the way the drive starts it (spawn_guardian), on a fake port."""

    def setUp(self) -> None:
        self.port, self.csb1 = socket.socketpair()
        self.mine, self.theirs = socket.socketpair()
        self.tmp = tempfile.TemporaryDirectory()
        self.log = pathlib.Path(self.tmp.name) / "drives.log"
        self.addCleanup(self.tmp.cleanup)
        for s in (self.port, self.csb1, self.mine, self.theirs):
            self.addCleanup(s.close)
        # The guardian's KITT LINK events go to a socket of this test, never to a running KITT LINK.
        self.link_path = os.path.join(self.tmp.name, "link.sock")
        self.link = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.link.bind(self.link_path)
        self.addCleanup(self.link.close)
        env = mock.patch.dict(os.environ, {lt.SOCKET_ENV: self.link_path})
        env.start()
        self.addCleanup(env.stop)
        self.proc = sd.spawn_guardian(self.port.fileno(), self.theirs.fileno(), 645, self.log)
        self.addCleanup(self._reap)
        self.theirs.close()
        self.port.close()                                 # only the guardian holds the port end now
        self.mine.settimeout(15.0)
        self.assertEqual(self.mine.recv(8), dg.READY)

    def _reap(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)

    def test_survives_the_signals_that_stop_the_drive(self) -> None:
        for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM, signal.SIGQUIT, signal.SIGTSTP):
            os.kill(self.proc.pid, sig)
        time.sleep(0.3)
        self.assertIsNone(self.proc.poll())
        self.mine.sendall(dg.RELEASE)
        self.assertEqual(self.proc.wait(timeout=10), 0)
        self.csb1.setblocking(False)
        self.assertEqual(self.csb1.recv(64), b"")         # EOF: it wrote nothing and closed the port

    def link_events(self):
        self.link.settimeout(2.0)
        events = []
        while True:
            try:
                data = self.link.recv(65536)
            except socket.timeout:
                return events
            events.append(lm.Event.from_dict(__import__("json").loads(data.decode())))
            self.link.settimeout(0.3)

    def test_kitt_link_counts_the_guardian_as_tapped(self) -> None:
        events = self.link_events()
        self.assertEqual([(e.link, e.dir) for e in events], [("csb1", "open")])
        state = lm.MonitorState()
        for event in events:
            state.ingest(event)
        self.assertIn(self.proc.pid, state.tapped_pids["csb1"])
        self.assertIn("drive_guardian", state.tapped_pids["csb1"][self.proc.pid])
        self.mine.sendall(dg.RELEASE)
        self.proc.wait(timeout=10)

    def test_own_session(self) -> None:
        self.assertEqual(os.getsid(self.proc.pid), self.proc.pid)
        self.mine.sendall(dg.RELEASE)
        self.proc.wait(timeout=10)

    def test_a_killed_drive_is_stopped(self) -> None:
        # A stand-in drive holds the control end; SIGKILL it, as the out-of-memory killer would.
        drive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 pass_fds=(self.mine.fileno(),), close_fds=True)
        self.addCleanup(lambda: drive.poll() is None and drive.kill())
        self.mine.close()
        time.sleep(0.2)
        self.assertIsNone(self.proc.poll())               # still waiting: the drive is alive
        drive.kill()
        drive.wait(timeout=5)
        self.assertEqual(read_all(self.csb1), "".join(STOP_645).encode())
        self.csb1.sendall(b"<p0>\n")
        self.assertEqual(self.proc.wait(timeout=10), 0)
        self.assertIn("mode=guardian loco=645", self.log.read_text())
        self.assertIn("power_off_confirmed=yes", self.log.read_text())


if __name__ == "__main__":
    unittest.main()
