"""Tests for prog_reader: when it reads the programming track, and that it sends only <R>.

No CSB1 and no serial port: the transport, the port holders and usbmon are fakes.
"""

import os
import tempfile
import unittest

from services.pi_services import dccex_serial as dcc
from services.pi_services import link_layout as lay
from services.pi_services import prog_reader as pr


class FakeTransport:
    def __init__(self, replies, busy=False):
        self.replies = list(replies)
        self.busy = busy
        self.sent, self.opened, self.closed = [], 0, 0

    def open(self):
        if self.busy:
            raise BlockingIOError(11, "Resource temporarily unavailable")
        self.opened += 1

    def send_command(self, command):
        dcc.check_allowed(command)
        self.sent.append(command)

    def read_line(self, timeout):
        return self.replies.pop(0) if self.replies else None

    def close(self):
        self.closed += 1


class FakeUsb:
    def __init__(self):
        self.lines = []

    def drain(self, now):
        out, self.lines = [(now, "rx", line) for line in self.lines], []
        return out


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class ReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.holders = []
        self.drivers = False
        self.transports = []
        self.replies = ["<p1>", "<r 6313>"]
        self.busy = False
        self.usb = FakeUsb()
        self.clock = Clock()
        self.said = []
        self.reader = pr.ProgReader(lay.ProgConfig("B", 10), self.make, lambda: list(self.holders),
                                    lambda: self.drivers, usb=self.usb, clock=self.clock, say=self.said.append)

    def make(self):
        t = FakeTransport(self.replies, self.busy)
        self.transports.append(t)
        return t

    def tick(self, seconds=1.0):
        self.clock.t += seconds
        return self.reader.tick()

    def test_reads_once_at_start_when_the_port_is_free_and_not_again(self) -> None:
        result = self.tick()
        self.assertEqual((result.cab, result.why), (6313, "start-up, port free"))
        self.assertEqual(self.transports[0].sent, ["<R>"])
        self.assertEqual((self.transports[0].opened, self.transports[0].closed), (1, 1))
        for _ in range(30):                      # no timer: nothing more while nothing changes
            self.assertIsNone(self.tick())
        self.assertEqual(len(self.transports), 1)

    def test_never_while_another_program_or_a_kitt_lap_has_the_port(self) -> None:
        self.holders = ["chromium"]
        for _ in range(5):
            self.assertIsNone(self.tick())
        self.holders, self.drivers = [], True
        self.assertIsNone(self.tick())
        self.assertEqual(self.transports, [])
        self.drivers = False
        self.assertEqual(self.tick().why, "the port became free")    # the throttle disconnected

    def test_power_on_current_while_the_throttle_holds_the_port_makes_a_read_due(self) -> None:
        self.tick()                               # start-up read
        self.holders = ["chromium"]
        self.tick()
        self.usb.lines = ["<= B PROG>", "<* TRACK B ALERT  803mA *>", "<* TRACK B NORMAL (after 20msec/20msec) 41mA *>"]
        self.assertIsNone(self.tick())            # due, but the port is held
        self.assertEqual(self.reader.pending, "track B drew 41 mA at power-on")
        self.replies[:] = ["<r 4014>"]
        self.holders = []
        result = self.tick()
        self.assertEqual(result.cab, 4014)
        self.assertIn("41 mA", result.why)
        self.assertEqual(self.reader.pending, "")

    def test_low_current_or_another_track_or_someone_elses_read_is_not_a_reason(self) -> None:
        self.tick()
        self.usb.lines = ["<* TRACK B NORMAL (after 20msec/20msec) 3mA *>", "<* TRACK A NORMAL (after 20msec/20msec) 80mA *>"]
        self.assertIsNone(self.tick())
        self.usb.lines = ["<* TRACK B NORMAL (after 20msec/20msec) 41mA *>", "<r 6313>"]
        self.holders = ["chromium"]
        self.tick()
        self.assertEqual(self.reader.pending, "")

    def test_busy_port_backs_off_and_no_answer_is_reported(self) -> None:
        self.busy = True
        self.assertIsNone(self.tick())
        self.assertIn("port busy", self.said[-1])
        self.busy = False
        for _ in range(10):
            self.assertIsNone(self.tick())        # waits BUSY_RETRY_S before trying again
        self.replies[:] = []
        result = self.tick(pr.BUSY_RETRY_S)
        self.assertIsNone(result.cab)
        self.assertIn("no answer", self.said[-1])

    def test_dry_run_opens_nothing(self) -> None:
        import contextlib
        import io

        real_open = os.open

        def guarded(path, *a, **kw):
            if str(path).startswith("/dev"):
                raise AssertionError(f"dry run opened {path}")
            return real_open(path, *a, **kw)

        out = io.StringIO()
        with unittest.mock.patch.object(os, "open", guarded), contextlib.redirect_stdout(out):
            self.assertEqual(pr.main(["--port", "/nonexistent/ttyKITT"]), 0)
        self.assertIn("Nothing was opened", out.getvalue())


class HelperTests(unittest.TestCase):
    def test_holders_and_drivers_from_a_fake_proc(self) -> None:
        with tempfile.TemporaryDirectory() as proc:
            os.makedirs(f"{proc}/300/fd")
            with open(f"{proc}/300/comm", "w") as f:
                f.write("chromium\n")
            os.symlink("/nonexistent/ttyKITT", f"{proc}/300/fd/7")
            os.makedirs(f"{proc}/400/fd")
            with open(f"{proc}/400/cmdline", "wb") as f:
                f.write(b"nano\0services/pi_services/lap_scheduler.py\0")     # an editor: not a lap
            self.assertEqual(pr.port_holders("/nonexistent/ttyKITT", proc), ["chromium"])
            self.assertFalse(pr.kitt_driver_running(proc))
            with open(f"{proc}/400/cmdline", "wb") as f:
                f.write(b"python3\0-m\0services.pi_services.lap_scheduler\0supervised\0")
            self.assertTrue(pr.kitt_driver_running(proc))


import unittest.mock  # noqa: E402  (used by the dry-run test)

if __name__ == "__main__":
    unittest.main()


class ExclusiveOpenTests(unittest.TestCase):
    """SerialTransport(exclusive=True) sets TIOCEXCL after the flock; the default does not. Mocked: no device."""

    def _open(self, exclusive):
        import termios

        calls = []
        attrs = [0, 0, 0, 0, 0, 0, [0] * 32]
        with unittest.mock.patch.object(dcc.os, "open", lambda *a, **k: 99), \
                unittest.mock.patch.object(dcc.fcntl, "flock", lambda *a: calls.append("flock")), \
                unittest.mock.patch.object(dcc.fcntl, "ioctl", lambda fd, req, *a: calls.append(("ioctl", req))), \
                unittest.mock.patch.object(termios, "tcgetattr", lambda fd: attrs), \
                unittest.mock.patch.object(termios, "tcsetattr", lambda *a: None), \
                unittest.mock.patch.object(termios, "tcflush", lambda *a: None):
            t = dcc.SerialTransport("/nonexistent/ttyKITT", arm_live=True, exclusive=exclusive)
            t._open_device()
        return calls

    def test_exclusive_only_when_asked(self) -> None:
        import termios

        self.assertEqual(self._open(True), ["flock", ("ioctl", termios.TIOCEXCL)])
        self.assertEqual(self._open(False), ["flock"])
