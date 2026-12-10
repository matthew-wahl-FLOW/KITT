"""Tests for the passive USB capture of the CSB1 link (link_usbmon.py) and how the monitor uses it.

No hardware and no device is opened: usbmon records are built in memory and handed to the reader
one per read(), as the kernel does.
"""

import os
import pathlib
import tempfile
import unittest
from unittest import mock

from services.pi_services import link_monitor as lm
from services.pi_services import link_monitor_gui as gui
from services.pi_services import link_usbmon as um

BUS, DEV = 1, 2
BULK_IN, BULK_OUT = 0x82, 0x02


def record(kind, endpoint, data=b"", dev=DEV, bus=BUS, xfer=um.XFER_BULK, status=0, ts=100.0):
    sec = int(ts)
    usec = int(round((ts - sec) * 1e6))
    return um.HEADER.pack(1, kind.encode(), xfer, endpoint, dev, bus, b"-", b"\0" if data else b"<",
                          sec, usec, status, len(data), len(data), b"\0" * 8) + data


def fake_sys(test) -> str:
    root = pathlib.Path(tempfile.mkdtemp())
    test.addCleanup(lambda: __import__("shutil").rmtree(root))
    for name, vendor, product, dev in (("1-1", "046d", "c31c", 3), ("1-2", "1a86", "7523", DEV)):
        d = root / name
        d.mkdir()
        (d / "idVendor").write_text(vendor + "\n")
        (d / "idProduct").write_text(product + "\n")
        (d / "busnum").write_text(f"{BUS}\n")
        (d / "devnum").write_text(f"{dev}\n")
    return str(root)


class FakeUsbmon:
    """Stands in for /dev/usbmonN: one record per read, then EAGAIN."""

    def __init__(self) -> None:
        self.records = []
        self.opened = []

    def open(self, path: str) -> int:
        self.opened.append(path)
        return 10_000          # never a real descriptor; closing it fails quietly

    def read(self, fd: int, size: int) -> bytes:
        if not self.records:
            raise BlockingIOError
        return self.records.pop(0)


def capture(test):
    fake = FakeUsbmon()
    cap = um.UsbmonCapture(sys_root=fake_sys(test), opener=fake.open, reader=fake.read)
    return cap, fake


class PacketTests(unittest.TestCase):
    def test_header_is_the_kernel_size_and_round_trips(self) -> None:
        self.assertEqual(um.HEADER.size, 48)
        packet = um.parse_packet(record("C", BULK_IN, b"<p1>", ts=1234.5))
        self.assertEqual((packet.kind, packet.endpoint, packet.devnum, packet.busnum, packet.data),
                         ("C", BULK_IN, DEV, BUS, b"<p1>"))
        self.assertAlmostEqual(packet.ts, 1234.5)
        self.assertIsNone(um.parse_packet(b"short"))
        self.assertIsNone(um.parse_packet(record("C", BULK_IN, b"<p1>")[:-1]))   # data cut short

    def test_finds_the_ch340_in_sysfs(self) -> None:
        self.assertEqual(um.find_device(sys_root=fake_sys(self)), (BUS, DEV, "1-2"))
        self.assertIsNone(um.find_device(sys_root="/nonexistent/sys"))


class CaptureTests(unittest.TestCase):
    def test_csb1_replies_and_commands_whoever_holds_the_port(self) -> None:
        cap, fake = capture(self)
        fake.records = [
            record("S", BULK_OUT, b"<s>", ts=10.0),          # a program (e.g. the WebThrottle) asks for status
            record("C", BULK_OUT, ts=10.0),                  # completion of the OUT: no data
            record("S", BULK_IN, ts=10.0),                   # IN submitted: no data yet
            record("C", BULK_IN, b"<p", ts=10.1),            # a reply split across two transfers
            record("C", BULK_IN, b"1 MAIN>\n<iDCC", ts=10.2),
            record("C", BULK_IN, b"<p0>", status=-71, ts=10.3),        # failed transfer: ignored
            record("C", BULK_IN, b"<p0>", dev=3, ts=10.3),             # another device: ignored
            record("C", 0x81, b"<p0>", xfer=1, ts=10.3),               # interrupt (modem status): ignored
        ]
        lines = cap.drain(10.0)
        self.assertEqual(fake.opened, ["/dev/usbmon1"])
        self.assertTrue(cap.healthy)
        self.assertEqual([(d, line) for _, d, line in lines], [("tx", "<s>"), ("rx", "<p1 MAIN>")])
        self.assertEqual(lines[1][0], 10.2)
        self.assertIn("watched", cap.describe())

    def test_a_message_cut_off_by_another_is_split(self) -> None:
        """As captured from the CSB1 on 2026-12-09: a diagnostic broken off by the address-read reply."""
        framer = um.Framer()
        self.assertEqual(framer.feed(b"<r -1>\n<* TRACK B ALERT  1140mA *>\n<* T"), ["<r -1>", "<* TRACK B ALERT  1140mA *>"])
        self.assertEqual(framer.feed(b"<r 6313>\nRACK B NORMAL 40mA *>\n<p1>"), ["<* T…", "<r 6313>", "<p1>"])
        self.assertEqual(um.Framer().feed(b'<* TRACK A FAULT PIN (100msec ignore) <@ 0 0 "Retry 17 2 Sum=1">\n'),
                         ["<* TRACK A FAULT PIN (100msec ignore)…", '<@ 0 0 "Retry 17 2 Sum=1">'])
        from services.pi_services import link_decode as ld

        meaning = ld.describe("csb1", "rx", "<* TRACK A FAULT PIN (100msec ignore)…")
        self.assertEqual((meaning.text, meaning.noise), ("cut off by the next message: TRACK A FAULT PIN (100msec ignore)", False))
        self.assertTrue(ld.describe("csb1", "rx", "<* T…").noise)     # too short to say anything

    def test_setup_problems_are_reported_not_raised(self) -> None:
        for error, words in ((FileNotFoundError, "module is not loaded"), (PermissionError, "no permission")):
            def opener(path, error=error):
                raise error(path)
            cap = um.UsbmonCapture(sys_root=fake_sys(self), opener=opener)
            self.assertEqual(cap.drain(0.0), [])
            self.assertFalse(cap.healthy)
            self.assertIn(words, cap.describe())
        cap = um.UsbmonCapture(sys_root="/nonexistent/sys", opener=FakeUsbmon().open)
        cap.drain(0.0)
        self.assertIn("not plugged in", cap.describe())

    def test_opens_only_usbmon_nodes_read_only(self) -> None:
        seen = []
        with mock.patch.object(um.os, "open", lambda path, flags: seen.append((path, flags)) or 5):
            for path in ("/dev/ttyUSB0", "/dev/ttyACM0", "/dev/usbmon1/../ttyUSB0", "/tmp/usbmon1"):
                with self.assertRaises(PermissionError):
                    um._open_readonly(path)
            um._open_readonly("/dev/usbmon1")
        self.assertEqual(len(seen), 1)
        path, flags = seen[0]
        self.assertEqual(path, "/dev/usbmon1")
        self.assertEqual(flags & (os.O_WRONLY | os.O_RDWR), 0)
        self.assertTrue(flags & os.O_NONBLOCK)


class MonitorWithUsbmonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = lm.MonitorState()
        self.state.usb, self.fake = capture(self)
        self.state.untapped["csb1"] = ["chromium"]       # the WebThrottle has the port, untapped

    class Source:
        def __init__(self, events):
            self.events = events

        def drain(self, now):
            out, self.events = self.events, []
            return out

        def describe(self):
            return "LIVE", "green"

    def test_power_shows_whoever_holds_the_port(self) -> None:
        state = self.state
        lm.pump(state, self.Source([]), None, 50.0)          # usbmon starts watching at 50
        self.assertEqual(state.blind_reason("csb1"), "")
        state.last.power = lm.ld.Fact("OFF", 10.0)           # from an old log: older than the watch
        facts = gui.header_markup(state, 60.0)[1]
        self.assertIn("NOT REPORTED YET", facts)
        self.assertIn("was OFF", facts)
        self.fake.records = [record("C", BULK_IN, b"<p1 MAIN>", ts=61.0)]
        lm.pump(state, self.Source([]), None, 61.5)
        facts = gui.header_markup(state, 62.0)[1]
        self.assertIn("TRACK POWER (last seen)", facts)
        self.assertIn("ON MAIN", facts)
        self.assertEqual(state.panes["csb1"][-1].prog, "usbmon")
        from services.pi_services import link_layout as lay

        state.layout = lay.LayoutState(lay.load_layout())
        self.assertIn("watched over USB (usbmon)", gui.watch_markup(state))

    def test_tap_copies_of_csb1_lines_are_dropped_while_usbmon_watches(self) -> None:
        state = self.state
        lm.pump(state, self.Source([]), None, 50.0)
        self.fake.records = [record("S", BULK_OUT, b"<0>", ts=70.0), record("C", BULK_IN, b"<p0>", ts=70.1)]
        tap = [lm.Event(ts=70.0, link="csb1", dir="tx", line="<0>", pid=42, prog="lap_scheduler"),
               lm.Event(ts=70.1, link="csb1", dir="rx", line="<p0>", pid=42),
               lm.Event(ts=70.2, link="csb1", dir="refused", line="<t 1 2 1>", pid=42),
               lm.Event(ts=70.3, link="rfid", dir="rx", line="TAG 0A1B2C3D4E", pid=43)]
        lm.pump(state, self.Source(tap), None, 71.0)
        csb1 = [(e.dir, e.line, e.prog) for e in state.panes["csb1"]]
        self.assertEqual(csb1, [("tx", "<0>", "usbmon"), ("rx", "<p0>", "usbmon"), ("refused", "<t 1 2 1>", "")])
        self.assertEqual(len(state.panes["rfid"]), 1)

    def test_without_usbmon_the_header_still_says_not_visible(self) -> None:
        state = self.state
        state.usb = um.UsbmonCapture(sys_root=fake_sys(self), opener=lambda p: (_ for _ in ()).throw(PermissionError(p)))
        lm.pump(state, self.Source([]), None, 50.0)
        self.assertEqual(state.blind_reason("csb1"), "chromium has the port, not tapped")


if __name__ == "__main__":
    unittest.main()
