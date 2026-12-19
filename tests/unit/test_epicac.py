"""Tests for EPICAC (services/pi_services/epicac.py).

No device is opened: usbmon records are built in memory, /sys is a temporary folder, and a guard
fails the test if anything tries to open a /dev path.
"""

import ast
import builtins
import os
import pathlib
import random
import tempfile
import unittest
from unittest import mock

from services.pi_services import epicac as ep
from services.pi_services import link_usbmon as um
from tests.unit import test_link_monitor as tlm

PI = pathlib.Path(ep.__file__).resolve().parent


def record(kind, endpoint, data=b"", dev=5, bus=1, xfer=um.XFER_BULK, status=0):
    return um.HEADER.pack(1, kind.encode(), xfer, endpoint, dev, bus, b"-", b"\0" if data else b"<",
                          100, 0, status, len(data), len(data), b"\0" * 8) + data


def config(extra: str = "") -> ep.Config:
    import tomllib
    return ep.parse_config(tomllib.loads("""
schema_version = 1
[[groups]]
id = "csb1"
usb = ["1a86:7523"]
leds = 4
[[groups]]
id = "mega"
usb = ["2341:0042"]
usb_serial = "AAA"
leds = 3
[[groups]]
id = "fridge"
usb = []
leds = 2
""" + extra))


def dev(port, vendor, product, bus, number, serial=""):
    return ep.UsbDevice(port, vendor, product, serial, bus, number)


DEVICES = [dev("1-1", "1a86", "7523", 1, 5), dev("3-1", "2341", "0042", 3, 12, "AAA"),
           dev("3-3", "2341", "0042", 3, 14, "BBB"), dev("3-2.1", "046d", "c52b", 3, 15)]


class FakeUsbmon:
    def __init__(self, records):
        self.records = list(records)
        self.opened = []

    def open(self, path):
        self.opened.append(path)
        return 7

    def read(self, fd, size):
        if not self.records:
            raise BlockingIOError()
        return self.records.pop(0)


class ConfigTests(unittest.TestCase):
    def test_the_repo_data_file_loads(self) -> None:
        cfg = ep.load_config()
        self.assertEqual([g.id for g in cfg.groups][:3], ["csb1", "mega", "huts"])
        self.assertIn(("1a86", "7523"), cfg.groups[0].usb)

    def test_config_path_never_opens_a_device(self) -> None:
        opened = []
        with mock.patch("builtins.open", lambda *a, **kw: opened.append(a) or (_ for _ in ()).throw(AssertionError)):
            for path in ("/dev/ttyACM0", "/dev/ttyUSB0", "/dev/null", "/dev", "/tmp/../dev/ttyACM0"):
                with self.assertRaises(ep.ConfigError):
                    ep.load_config(path)
            folder = tempfile.mkdtemp()
            self.addCleanup(os.rmdir, folder)
            with self.assertRaises(ep.ConfigError):
                ep.load_config(folder)                 # not a regular file
        self.assertEqual(opened, [])

    def test_wrong_types_give_a_clean_exit_not_a_traceback(self) -> None:
        folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder))
        base = 'schema_version = 1\n[[groups]]\nid = "a"\n'
        for extra, words in (('[activity]\nquiet_after_s = "soon"\n', "wrong type"),
                             ('[activity]\ndecay_s = [1]\n', "wrong type"),
                             ('beer_row = 3\n', "must be a table"),
                             ('[beer_row]\nwhole_row = "yes"\n', "true or false")):
            path = folder / "e.toml"
            text = (extra + base) if not extra.startswith("[") else (base + extra)
            path.write_text(text)
            with self.assertRaises(ep.ConfigError) as ctx:
                ep.load_config(path)
            self.assertIn(words, str(ctx.exception))
            with mock.patch("sys.stderr"):
                self.assertEqual(ep.main(["--status", "--config", str(path)]), 2)
        path = folder / "g.toml"
        path.write_text('schema_version = 1\ngroups = ["not a table"]\n')
        with self.assertRaises(ep.ConfigError):
            ep.load_config(path)

    def test_bad_files_are_refused(self) -> None:
        import tomllib
        for text, words in (("schema_version = 2", "schema_version"),
                            ("schema_version = 1", "at least one"),
                            ('schema_version = 1\n[[groups]]\nid = "a"\nusb = ["12:34"]', "not a USB id"),
                            ('schema_version = 1\n[[groups]]\nid = "a"\nleds = -1', "leds"),
                            ('schema_version = 1\n[[groups]]\nid = "a"\n[[groups]]\nid = "a"', "different")):
            with self.assertRaises(ep.ConfigError) as ctx:
                ep.parse_config(tomllib.loads(text))
            self.assertIn(words, str(ctx.exception))


class DeviceMapTests(unittest.TestCase):
    def test_devices_go_to_their_group(self) -> None:
        mapped = ep.map_devices(config(), DEVICES)
        self.assertEqual(mapped.by_device, {(1, 5): "csb1", (3, 12): "mega"})   # BBB is not this group's Mega
        self.assertEqual(mapped.found["fridge"], [])

    def test_the_panels_own_board_never_counts(self) -> None:
        cfg = config('[board]\nusb = ["2341:0042"]\nusb_serial = "AAA"\n')
        self.assertNotIn((3, 12), ep.map_devices(cfg, DEVICES).by_device)

    def test_scan_reads_sys_text_files(self) -> None:
        root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root))
        d = root / "3-1"
        d.mkdir()
        for name, text in (("idVendor", "2341"), ("idProduct", "0042"), ("busnum", "3"), ("devnum", "12"),
                           ("serial", "AAA")):
            (d / name).write_text(text + "\n")
        (root / "usb3").mkdir()                       # no idVendor: skipped
        self.assertEqual(ep.scan_usb(str(root)), [dev("3-1", "2341", "0042", 3, 12, "AAA")])


class CountingTests(unittest.TestCase):
    def packet(self, *a, **kw):
        return um.parse_packet(record(*a, **kw))

    def test_each_transfer_counts_once(self) -> None:
        self.assertEqual(ep.transfer_bytes(self.packet("C", 0x83, b"OCC B1 CLEAR\n")), 13)   # data in, completed
        self.assertEqual(ep.transfer_bytes(self.packet("S", 0x83)), 0)                       # a poll waiting for data
        self.assertEqual(ep.transfer_bytes(self.packet("S", 0x04, b"G")), 1)                 # data out, submitted
        self.assertEqual(ep.transfer_bytes(self.packet("C", 0x04)), 0)                       # its completion
        self.assertEqual(ep.transfer_bytes(self.packet("C", 0x83, b"x", status=-71)), 0)     # an error
        self.assertEqual(ep.transfer_bytes(self.packet("S", 0x00, xfer=2)), ep.SETUP_BYTES)  # a control request
        self.assertEqual(ep.transfer_bytes(self.packet("C", 0x80, b"ab", xfer=2)), 0)

    def test_drain_counts_bytes_per_group_and_ignores_others(self) -> None:
        fake = FakeUsbmon([record("C", 0x82, b"<p1>", dev=5, bus=1),
                           record("S", 0x02, b"<s>", dev=5, bus=1),
                           record("C", 0x83, b"OCC B1 CLEAR\n", dev=12, bus=3),
                           record("C", 0x83, b"zzzzzz", dev=14, bus=3),      # the other Mega: not mapped
                           record("C", 0x81, b"mouse", dev=15, bus=3, xfer=1)])
        source = ep.UsbActivity(config(), opener=fake.open, reader=fake.read, scanner=lambda root: DEVICES)
        self.assertEqual(source.drain(0.0), {"csb1": 7, "mega": 13})
        self.assertEqual(fake.opened, [ep.USBMON_ALL])

    def test_setup_problems_are_reported_not_raised(self) -> None:
        for error, words in ((FileNotFoundError, "not loaded"), (PermissionError, "no permission")):
            def opener(path, error=error):
                raise error(path)
            source = ep.UsbActivity(config(), opener=opener, scanner=lambda root: DEVICES)
            self.assertEqual(source.drain(0.0), {})
            self.assertIn(words, source.error)

    def test_default_opener_is_the_read_only_usbmon_one(self) -> None:
        source = ep.UsbActivity(config(), scanner=lambda root: [])
        self.assertIs(source._open, um._open_readonly)
        with mock.patch.object(um.os, "open", lambda path, flags: 5):
            with self.assertRaises(PermissionError):
                um._open_readonly("/dev/ttyACM0")


class LevelTests(unittest.TestCase):
    def test_rate_to_level(self) -> None:
        self.assertEqual([ep.level_for_rate(r) for r in (0, 1, 8, 16, 25, 64, 1024, 5000)], [0, 1, 1, 2, 2, 4, 8, 9])

    def test_meter_goes_quiet(self) -> None:
        meter = ep.Meter(quiet_after_s=1.5, decay_s=1.0)
        self.assertEqual(meter.level(0.0), 0)
        meter.add(0.0, 25)
        self.assertEqual(meter.level(0.0), 2)
        self.assertGreater(meter.level(1.0), 0)
        meter.add(1.0, 0)
        self.assertEqual(meter.level(1.6), 0)          # no traffic for 1.6 s

    def test_floor_hides_a_heartbeat(self) -> None:
        meter = ep.Meter(quiet_after_s=1.5, decay_s=1.0, min_bytes_per_s=100)
        meter.add(0.0, 25)
        self.assertEqual(meter.level(0.0), 0)
        meter.add(0.1, 500)
        self.assertGreater(meter.level(0.1), 0)


class PanelTests(unittest.TestCase):
    def test_quiet_groups_are_dark_and_busy_ones_blink(self) -> None:
        panel = ep.Panel(config(), random.Random(1))
        changes = 0
        before = list(panel.lights["csb1"])
        for _ in range(50):
            lights = panel.step({"csb1": 9, "mega": 0})
            changes += sum(a != b for a, b in zip(before, lights["csb1"]))
            before = list(lights["csb1"])
            self.assertEqual(lights["mega"], [False] * 3)
            self.assertEqual(lights["fridge"], [False] * 2)
        self.assertGreater(changes, 40)
        self.assertEqual(panel.step({})["csb1"], [False] * 4)

    def test_busier_is_faster(self) -> None:
        self.assertEqual(ep.flip_chance(0), 0.0)
        self.assertLess(ep.flip_chance(1), ep.flip_chance(5))
        self.assertLessEqual(ep.flip_chance(9), 0.6)

    def test_frame(self) -> None:
        self.assertEqual(ep.encode_frame(config(), {"csb1": 5, "mega": 12, "other": 3}), b"E590\n")


class CommandLineTests(unittest.TestCase):
    def test_status_and_preview_open_no_device(self) -> None:
        real_open, real_os_open = builtins.open, os.open

        def guarded_open(file, *a, **kw):
            if os.fspath(file).startswith("/dev"):
                raise AssertionError(f"tried to open {file}")
            return real_open(file, *a, **kw)

        def guarded_os_open(path, *a, **kw):
            if os.fspath(path).startswith("/dev"):
                raise AssertionError(f"tried to open {path}")
            return real_os_open(path, *a, **kw)

        usbmon = []

        def fake_usbmon(path):
            usbmon.append(path)
            raise PermissionError(path)

        with mock.patch("builtins.open", guarded_open), mock.patch.object(os, "open", guarded_os_open), \
                mock.patch.object(um, "_open_readonly", fake_usbmon), \
                mock.patch("sys.stdout"), mock.patch.object(ep.time, "sleep"):
            self.assertEqual(ep.main(["--preview", "--simulate", "--duration", "0.01"]), 0)
            self.assertEqual(ep.main(["--simulate"]), 0)
            self.assertEqual(ep.main(["--status"]), 0)
            self.assertEqual(ep.main(["--preview", "--duration", "0.01"]), 0)
            self.assertEqual(ep.main(["--status", "--config", "/dev/ttyACM0"]), 2)
        self.assertTrue(usbmon)
        self.assertEqual(set(usbmon), {ep.USBMON_ALL})   # the only device, and only through the read-only opener


class StaticSafetyTests(unittest.TestCase):
    """EPICAC watches; it never opens a port, never writes to a device and never imports a sender."""

    def test_no_port_or_sender(self) -> None:
        source = (PI / "epicac.py").read_text()
        tree = ast.parse(source)
        forbidden_modules = {"serial", "termios", "tty", "fcntl", "pty", "socket",
                             "services.pi_services.dccex_serial", "services.pi_services.mega_feed",
                             "services.pi_services.supervised_lap", "services.pi_services.supervised_drive"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name, forbidden_modules)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, forbidden_modules)
                for alias in node.names:
                    self.assertNotIn(f"{node.module}.{alias.name}", forbidden_modules)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                self.assertNotIn(node.attr, ("open", "write", "openpty"), f"epicac uses os.{node.attr}")
        devices = {node.value for node in ast.walk(tree)
                   if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("/dev")}
        self.assertEqual(devices - {"/dev", "/dev/"}, {"/dev/usbmon0"})   # "/dev" only in load_config's refusal


class ViewerRulesTests(tlm.StaticSafetyTests):
    """KITT LINK's viewer rules (no forbidden imports or write-path names, no os.open/os.write, no open()
    of /dev or a port), applied to epicac.py."""

    def _trees(self):
        source = (PI / "epicac.py").read_text()
        yield "epicac.py", source, ast.parse(source)


if __name__ == "__main__":
    unittest.main()
