"""Tests for the KITT Link Monitor: the tap, the transport hooks, the decoder and the viewer.

No hardware. No test opens /dev/tty* or any real serial device: the transport tests use an
os.openpty() pair (a pseudo-terminal, as in test_dispatch.py), the monitor tests use --demo, a
temporary socket and a fake /proc tree.
"""

import ast
import builtins
import io
import json
import os
import pathlib
import select
import shutil
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from services.pi_services import dccex_serial as dcc
from services.pi_services import link_decode as ld
from services.pi_services import link_monitor as lm
from services.pi_services import link_tap as lt

REPO = pathlib.Path(__file__).resolve().parents[2]
PI = REPO / "services" / "pi_services"
QUIET = __import__("logging").getLogger("kitt.test.link_monitor")


def short_tmpdir(test: unittest.TestCase) -> str:
    """A short temporary directory: Unix socket paths are limited to about 100 bytes."""
    path = tempfile.mkdtemp(prefix="kl", dir="/tmp" if os.path.isdir("/tmp") else None)
    test.addCleanup(shutil.rmtree, path, True)
    return path


class Receiver:
    """Stands in for the monitor: a bound datagram socket that collects tap datagrams."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(path)
        self.sock.setblocking(False)

    def records(self):
        out = []
        while True:
            try:
                out.append(json.loads(self.sock.recv(65536)))
            except BlockingIOError:
                return out

    def close(self) -> None:
        self.sock.close()


class BrokenTap:
    def __init__(self) -> None:
        self.calls = 0

    def emit(self, direction, line="", note=""):
        self.calls += 1
        raise RuntimeError("tap is broken")


class NotATap:
    """Has no emit at all."""


# --------------------------------------------------------------------------------------------
# link_tap


class LinkTapTests(unittest.TestCase):
    def test_default_tap_is_a_noop(self) -> None:
        self.assertIsNone(lt.NULL_TAP.emit("tx", "<Q>"))
        lt.safe_emit(None, "tx", "<Q>")

    def test_safe_emit_swallows_errors(self) -> None:
        lt.safe_emit(BrokenTap(), "tx", "<Q>")
        lt.safe_emit(NotATap(), "tx", "<Q>")

    def test_emit_with_no_listener_does_not_raise(self) -> None:
        tap = lt.LinkTap("csb1", path=os.path.join(short_tmpdir(self), "nobody.sock"))
        tap.emit("tx", "<Q>")
        self.assertEqual(tap.dropped, 1)
        tap.close()

    def test_datagram_fields(self) -> None:
        path = os.path.join(short_tmpdir(self), "t.sock")
        rx = Receiver(path)
        self.addCleanup(rx.close)
        tap = lt.LinkTap("csb1", path=path, program="unit", clock=lambda: 123.25)
        tap.emit("refused", "<1 MAIN>", "not allowed")
        tap.close()
        (record,) = rx.records()
        self.assertEqual(record, {"ts": 123.25, "link": "csb1", "dir": "refused", "line": "<1 MAIN>",
                                  "note": "not allowed", "pid": os.getpid(), "prog": "unit"})

    def test_long_lines_are_cut(self) -> None:
        data = lt.encode("csb1", "rx", "<" + "x" * 5000 + ">", ts=0.0, pid=1, prog="p")
        self.assertLess(len(data), 1200)

    def test_never_blocks_when_nobody_reads(self) -> None:
        path = os.path.join(short_tmpdir(self), "full.sock")
        rx = Receiver(path)            # bound, never read: its buffer fills up
        self.addCleanup(rx.close)
        tap = lt.LinkTap("csb1", path=path)
        start = time.monotonic()
        for _ in range(20000):
            tap.emit("rx", "<l 6313 0 128 1>")
        self.assertLess(time.monotonic() - start, 10.0)
        self.assertGreater(tap.dropped, 0)
        tap.close()

    def test_socket_path_rule(self) -> None:
        with mock.patch.dict(os.environ, {"KITT_LINK_SOCKET": "/x/y.sock"}):
            self.assertEqual(lt.default_socket_path(), "/x/y.sock")
        env = {k: v for k, v in os.environ.items() if k != "KITT_LINK_SOCKET"}
        env["XDG_RUNTIME_DIR"] = "/run/user/77"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(lt.default_socket_path(), "/run/user/77/kitt-link.sock")


# --------------------------------------------------------------------------------------------
# Transports with no tap, a broken tap and a real tap must behave identically.


@unittest.skipUnless(hasattr(os, "openpty"), "needs POSIX pseudo-terminals")
class TransportTapTests(unittest.TestCase):
    def _pty(self):
        try:
            master, slave = os.openpty()
        except OSError as exc:
            self.skipTest(f"no pseudo-terminal available: {exc}")
        return master, slave, os.ttyname(slave)

    @staticmethod
    def _drain_master(master: int, wait: float = 0.5) -> bytes:
        data = b""
        end = time.monotonic() + wait
        while time.monotonic() < end:
            readable, _, _ = select.select([master], [], [], 0.05)
            if not readable:
                if data:
                    break
                continue
            try:
                data += os.read(master, 1024)
            except OSError:
                break
        return data

    def scenario(self, tap, cls=dcc.SerialTransport, **kw):
        """Run one fixed sequence and return everything observable about it."""
        master, slave, path = self._pty()
        trace = []
        t = cls(path, 115200, 2.0, arm_live=True, logger=QUIET, tap=tap, **kw)
        try:
            t.open()
            os.close(slave)
            for command in ("<Q>", "<1 MAIN>", "<0>"):
                try:
                    t.send_command(command)
                    trace.append(("sent", command, self._drain_master(master)))
                except dcc.TransportError as exc:
                    trace.append(("raised", command, type(exc).__name__, self._drain_master(master, 0.1)))
            os.write(master, b"junk<p1>\r\n<Q 40>")
            time.sleep(0.05)
            trace.append(("read", t.read_line(1.0), t.read_line(1.0), t.read_line(0.0)))
            os.close(master)
            master = None
            try:
                t.read_line(0.5)
                trace.append(("read after hangup", "no error"))
            except dcc.LinkDown:
                trace.append(("read after hangup", "LinkDown"))
        finally:
            t.close()
            if master is not None:
                os.close(master)
        try:
            t.send_command("<Q>" if cls is dcc.SerialTransport else "<0>")
        except dcc.TransportError as exc:
            trace.append(("send after close", type(exc).__name__))
        return trace

    def _variants(self, cls=dcc.SerialTransport, **kw):
        path = os.path.join(short_tmpdir(self), "m.sock")
        rx = Receiver(path)
        self.addCleanup(rx.close)
        broken = BrokenTap()
        real = lt.LinkTap("csb1", path=path, program="unit")
        traces = {
            "none": self.scenario(None, cls, **kw),
            "broken": self.scenario(broken, cls, **kw),
            "not a tap": self.scenario(NotATap(), cls, **kw),
            "real": self.scenario(real, cls, **kw),
        }
        real.close()
        return traces, rx.records(), broken

    def test_serial_transport_identical_with_any_tap(self) -> None:
        traces, records, broken = self._variants()
        self.assertEqual(traces["none"][0], ("sent", "<Q>", b"<Q>"))
        self.assertEqual(traces["none"][1][:3], ("raised", "<1 MAIN>", "CommandRefused"))
        self.assertEqual(traces["none"][1][3], b"")
        self.assertEqual(traces["none"][3], ("read", "<p1>", "<Q 40>", None))
        for name in ("broken", "not a tap", "real"):
            self.assertEqual(traces[name], traces["none"], name)
        self.assertGreater(broken.calls, 5)
        self.assertEqual([(r["dir"], r["line"]) for r in records], [
            ("open", path_of(records[0])), ("tx", "<Q>"), ("refused", "<1 MAIN>"), ("refused", "<0>"),
            ("rx", "<p1>"), ("rx", "<Q 40>"), ("linkdown", ""), ("close", path_of(records[0])),
            ("linkdown", "<Q>")])
        self.assertTrue(all(r["link"] == "csb1" and r["prog"] == "unit" for r in records))

    def test_supervised_transport_identical_with_any_tap(self) -> None:
        traces, records, _ = self._variants(dcc.SupervisedSerialTransport, allowed_commands={"<0>", "<1 MAIN>"})
        self.assertEqual(traces["none"][0][:3], ("raised", "<Q>", "CommandRefused"))
        self.assertEqual(traces["none"][1], ("sent", "<1 MAIN>", b"<1 MAIN>"))
        for name in ("broken", "not a tap", "real"):
            self.assertEqual(traces[name], traces["none"], name)
        dirs = [(r["dir"], r["line"]) for r in records]
        self.assertIn(("refused", "<Q>"), dirs)
        self.assertIn(("tx", "<1 MAIN>"), dirs)
        self.assertIn(("tx", "<0>"), dirs)

    def test_tx_is_emitted_only_after_the_bytes_are_written(self) -> None:
        master, slave, path = self._pty()
        seen = []

        class Spy:
            def emit(_self, direction, line="", note=""):
                if direction == "tx":
                    seen.append(self._drain_master(master, 0.5))

        t = dcc.SerialTransport(path, 115200, arm_live=True, logger=QUIET, tap=Spy())
        t.open()
        os.close(slave)
        try:
            t.send_command("</ START 101>")
        finally:
            t.close()
            os.close(master)
        self.assertEqual(seen, [b"</ START 101>"])

    def test_unarmed_transport_with_tap_opens_nothing(self) -> None:
        path = os.path.join(short_tmpdir(self), "u.sock")
        rx = Receiver(path)
        self.addCleanup(rx.close)
        tap = lt.LinkTap("csb1", path=path)
        self.addCleanup(tap.close)
        t = dcc.SerialTransport("/nonexistent/port", tap=tap)
        with mock.patch.object(dcc.os, "open", side_effect=AssertionError("must not open")):
            with self.assertRaises(dcc.TransportNotArmed):
                t.open()
            with self.assertRaises(dcc.TransportNotArmed):
                t.send_command("<Q>")
            with self.assertRaises(dcc.CommandRefused):
                t.send_command("<1 MAIN>")
        self.assertEqual([r["dir"] for r in rx.records()], ["refused", "refused", "refused"])

    def test_failed_open_is_emitted_and_still_raises(self) -> None:
        path = os.path.join(short_tmpdir(self), "f.sock")
        rx = Receiver(path)
        self.addCleanup(rx.close)
        tap = lt.LinkTap("csb1", path=path)
        self.addCleanup(tap.close)
        t = dcc.SerialTransport("/nonexistent/port", arm_live=True, tap=tap)
        with self.assertRaises(FileNotFoundError):
            t.open()
        self.assertEqual([r["dir"] for r in rx.records()], ["linkdown"])

    def test_keyboard_interrupt_from_a_tap_is_not_swallowed_by_safe_emit(self) -> None:
        class Interrupting:
            def emit(self, *a):
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            lt.safe_emit(Interrupting(), "tx", "<0>")


def path_of(record) -> str:
    return record["line"]


class LapSchedulerWiringTests(unittest.TestCase):
    def test_both_construction_sites_pass_a_link_tap(self) -> None:
        tree = ast.parse((PI / "lap_scheduler.py").read_text())
        sites = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in ("SerialTransport", "SupervisedSerialTransport"):
                kw = {k.arg: ast.unparse(k.value) for k in node.keywords}
                sites.append((node.func.attr, kw.get("tap", "")))
        self.assertEqual(sorted(s for s, _ in sites), ["SerialTransport", "SupervisedSerialTransport"])
        for name, tap in sites:
            self.assertIn("LinkTap('csb1'", tap, name)

    def test_allowlists_unchanged(self) -> None:
        from services.pi_services import supervised_lap as sl

        # <R> (read the PROG track loco address) was added on 2026-12-09 at the owner's request, for
        # prog_reader. Any other change needs the owner's say-so as well.
        self.assertEqual([p.pattern for p in dcc.ALLOWED_PATTERNS],
                         [r"^</ START [0-9]{1,5}>$", r"^<Q>$", r"^<S>$", r"^<R>$"])
        # <F 6313 8 1> / <F 6313 8 0> (mute / unmute 6313's sound, F8) were added to the supervised lap on
        # 2026-12-10 at the owner's request ("ask mute Y/N" before every test lap).
        self.assertEqual(sl.SUPERVISED_COMMANDS, frozenset({
            "<1 MAIN>", "</ START 101>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>",
            "<F 6313 1 0>", "<F 6313 0 0>", "<F 6313 2 0>", "<m 6313 0 0>", "<F 6313 8 1>", "<F 6313 8 0>"}))
        # Owner-authorised 2026-12-11: the supervised lap for any roster loco. Another loco gets the same
        # commands with its own cab, and "</ RESERVE 1>" + "</ START <cab> 201>" instead of "</ START 101>".
        # Exact strings, no patterns; ALLOWED_PATTERNS above is not used by the supervised transport.
        roster = sl.roster_locos()
        for cab in (3176, 645, 688):
            self.assertEqual(sl.plan_for(cab, roster).commands, frozenset({
                "<1 MAIN>", "</ RESERVE 1>", f"</ START {cab} 201>", "<0>", "</ KILL ALL>", "<!>", "</ FREE 1>",
                f"<F {cab} 1 0>", f"<F {cab} 0 0>", f"<F {cab} 2 0>", f"<m {cab} 0 0>"}))


# --------------------------------------------------------------------------------------------
# link_decode


class DecodeTableTests(unittest.TestCase):
    CASES = (
        # link, dir, line, expected text (substring), kind, noise
        ("csb1", "rx", "<p0>", "track power is OFF", ld.POWER, False),
        ("csb1", "rx", "<p1>", "track power is ON", ld.POWER, False),
        ("csb1", "rx", "<p1 MAIN>", "track power ON: MAIN", ld.POWER, False),
        ("csb1", "rx", "<p0 PROG>", "track power OFF: PROG", ld.POWER, False),
        ("csb1", "tx", "<1 MAIN>", "turn track power ON (MAIN)", ld.POWER, False),
        ("csb1", "tx", "<0>", "turn track power OFF (all tracks)", ld.POWER, False),
        ("csb1", "rx", "<l 6313 0 128 1>", "status of loco 6313 (CSB1 report): FWD stopped, F0", ld.LOCO, False),
        ("csb1", "rx", "<l 6313 0 0 0>", "status of loco 6313 (CSB1 report): REV stopped, no functions",
         ld.LOCO, False),
        ("csb1", "rx", "<l 6313 0 129 5>", "status of loco 6313 (CSB1 report): FWD EMERGENCY STOPPED, F0 F2",
         ld.LOCO, False),
        ("csb1", "rx", "<l 6313 0 151 0>", "status of loco 6313 (CSB1 report): FWD speed 22/126", ld.LOCO, False),
        ("csb1", "tx", "<!>", "EMERGENCY STOP all locos", ld.ESTOP, False),
        ("csb1", "tx", "</ KILL ALL>", "kill all running tasks", ld.EXRAIL, False),
        ("csb1", "tx", "</ START 101>", "start route/sequence 101", ld.EXRAIL, False),
        ("csb1", "tx", "</ FREE 1>", "free block 1", ld.EXRAIL, False),
        ("csb1", "tx", "<F 6313 1 0>", "loco 6313 F1 OFF", ld.FUNCTION, False),
        ("csb1", "rx", "<H 7 1>", "turnout 7 THROWN", ld.TURNOUT, False),
        ("csb1", "rx", "<H 7 0>", "turnout 7 CLOSED", ld.TURNOUT, False),
        ("csb1", "rx", "<iDCC-EX V-5.6.6 / MEGA / EX-CSB1 G-c389fe9>", "CSB1 started/restarted", ld.RESTART, False),
        ("csb1", "rx", "<X>", "CSB1 error", ld.ERROR, False),
        ("csb1", "rx", "<* LCD3:Ready *>", "diagnostic: LCD3:Ready", ld.DIAG, True),
        ("csb1", "rx", "<Q 40>", "sensor 40 ACTIVE", ld.SENSOR, False),
        ("csb1", "rx", "<q 40>", "sensor 40 INACTIVE", ld.SENSOR, False),
        ("csb1", "rx", "<Q 40 40 1>", "sensor 40 defined on vpin 40", ld.SENSOR, True),
        ("csb1", "tx", "<Q>", "ask for all sensor states", ld.SENSOR, True),
        ("csb1", "refused", "<t 6313 50 1>", "REFUSED, not sent: throttle loco 6313", ld.LOCO, False),
        ("csb1", "refused", "<zzz>", "REFUSED, not sent: command", ld.OTHER, False),
        ("csb1", "rx", "<zzz>", "", ld.OTHER, False),
        ("csb1", "open", "/dev/ttyUSB0", "port opened /dev/ttyUSB0", ld.LINK, False),
        ("csb1", "close", "/dev/ttyUSB0", "port closed", ld.LINK, False),
        ("csb1", "linkdown", "<0>", "LINK DOWN while sending <0>", ld.LINK, False),
        ("rfid", "rx", "TAG 0a1b2c3d4e", "tag 0A1B2C3D4E read", ld.TAG, False),
        ("rfid", "rx", "READY rfid_reader_mega", "Mega started/restarted", ld.RESTART, False),
        ("rfid", "rx", "ERR checksum", "failed its checksum", ld.ERROR, False),
        ("rfid", "rx", "ERR something_new", "reader error: something_new", ld.ERROR, False),
        ("rfid", "rx", "hello", "", ld.OTHER, False),
        ("csb1", "tx", "<R>", "read the loco address on the PROG track", ld.LOCO, False),
        ("csb1", "rx", "<r 6313>", "PROG track loco address: 6313", ld.LOCO, False),
        ("csb1", "rx", "<r -1>", "PROG track: no loco answered", ld.LOCO, False),
        # Raw reader bytes, forwarded by a Mega sketch as BYTES: lines (rfid_raw_dump format).
        ("rfid", "rx", "BYTES: 02 30 41 31 42 32 43 33 44 34 45 34 45 03",
         "reader → Mega: tag frame 0A1B2C3D4E, checksum ok", ld.READER, False),
        ("rfid", "rx", "BYTES: 02 30 41 31 42 32 43 33 44 34 45 34 46 03",
         "checksum BAD (sent 4F, expected 4E)", ld.READER, False),
        ("rfid", "rx", "BYTES: 02 30 41 31 0D 0A", "6 byte(s), no complete tag frame", ld.READER, False),
        ("rfid", "rx", "BYTES: 02 30 41 03", "tag frame with a bad payload", ld.READER, False),
        ("rfid", "tx", "BYTES: 02 03", "", ld.OTHER, False),
    )

    def test_case_table(self) -> None:
        for link, direction, line, text, kind, noise in self.CASES:
            with self.subTest(line=line, direction=direction):
                meaning = ld.describe(link, direction, line)
                self.assertIn(text, meaning.text)
                if not text:
                    self.assertEqual(meaning.text, "")
                self.assertEqual(meaning.kind, kind)
                self.assertEqual(meaning.noise, noise)

    def test_power_burst_reads_as_one_word(self) -> None:
        """What the CSB1 sent when a program switched power (captured over usbmon)."""
        cases = (
            (["<p1 A>", "<p1 B>", "<p1>", "<p1 MAIN>", "<p1 PROG>"], "ON"),
            (["<p0 A>", "<p0 B>", "<p0>"], "OFF"),
            (["<p1 MAIN>"], "ON MAIN"),
            (["<p1>", "<p0 PROG>"], "ON, PROG OFF"),
            (["<p1 MAIN>", "<p0 PROG>"], "MAIN ON, PROG OFF"),
            (["<p1>", "<iDCC-EX V-5.6.6>", "<p0 A>"], "OFF A"),
        )
        for lines, expected in cases:
            last = ld.LastSeen()
            for line in lines:
                last.update("csb1", "rx", line, 1.0)
            self.assertEqual(last.power.value, expected, lines)

    def test_last_seen_uses_board_replies(self) -> None:
        last = ld.LastSeen()
        last.update("csb1", "tx", "<1 MAIN>", 1.0)          # a command is not what the board said
        self.assertIsNone(last.power)
        last.update("csb1", "rx", "<p1 MAIN>", 2.0)
        self.assertEqual(last.power.value, "ON MAIN")
        last.update("csb1", "rx", "<l 6313 0 128 1>", 3.0)
        last.update("csb1", "rx", "<l 99 0 200 0>", 3.5)    # other locos do not change the header
        self.assertEqual(last.loco.value, "FWD stopped, F0")
        last.update("csb1", "rx", "<iDCC-EX V-5.6.6>", 4.0)
        self.assertTrue(last.power.value.startswith("unknown"))
        last.update("csb1", "tx", "<!>", 5.0)
        self.assertEqual(last.estop_sent.ts, 5.0)
        last.update("rfid", "rx", "TAG 0A1B2C3D4E", 6.0)
        self.assertEqual(last.tag.value, "0A1B2C3D4E")
        last.update("csb1", "linkdown", "", 7.0)
        self.assertEqual(last.links["csb1"].value, "LINK DOWN")


# --------------------------------------------------------------------------------------------
# Static safety check: the viewer side never opens a tty and never imports a write path.


VIEWER_MODULES = ("link_monitor.py", "link_decode.py", "link_tap.py", "link_layout.py", "link_plan.py",
                  "link_monitor_gui.py", "link_signals.py", "link_usbmon.py", "link_sensors.py", "link_system.py",
                  "link_schedule.py", "link_stats.py", "link_locos.py", "link_routes.py", "link_debug.py",
                  "kitt_mute.py", "kitt_admin.py", "throttle_auth.py", "kitt_users.py", "kitt_backup.py",
                  "link_admin.py", "link_xref.py", "admin_token.py", "link_roster.py", "link_roster_view.py",
                  "beer_orders.py", "link_occupancy.py", "occupancy.py", "dispatch_map.py", "link_firmware.py",
                  "link_bms.py", "kitt_inventory.py", "cirkitt_wire.py")
# The one device the viewer may open: a usbmon node, read-only, in this one function.
USBMON_OPEN = ("link_usbmon.py", "_open_readonly")
FORBIDDEN_IMPORTS = {"serial", "pty", "services.pi_services.lap_scheduler", "services.pi_services.supervised_lap",
                     "services.pi_services.dispatcher", "services.pi_services.mega_feed",
                     "services.pi_services.train_orchestrator", "fcntl", "services.pi_services.power_lamp"}
# The Mega's write path (lamp letters through mega_feed) is as forbidden to the viewer as the CSB1's.
FORBIDDEN_NAMES = {"send_command", "SerialTransport", "SupervisedSerialTransport", "open_serial_lines",
                   "DryRunTransport", "Dispatcher", "_write_all", "openpty",
                   "FeedLamp", "connect_feed", "LampRelay", "LampServer"}


# Modules a viewer module may import although they are not viewer modules themselves, and why.
VIEWER_IMPORTS_OUTSIDE = {
    "dccex_serial.py": "parse helpers only (names checked below); the port code is forbidden by name",
    "cirkitt_gui.py": "the developer-gated Cirkitt tab; tests/unit/test_cirkitt_checks.py CirkittStaticSafetyTests",
}
DCCEX_PARSE_ONLY = {"parse_power", "parse_sensor_event", "parse_sensor_list"}


def _pi_imports(tree):
    """(module file, imported names) for every services.pi_services import, function-local ones too."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "services.pi_services":
                for alias in node.names:
                    yield f"{alias.name}.py", ()
            elif node.module.startswith("services.pi_services."):
                yield f"{node.module.split('.')[2]}.py", tuple(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("services.pi_services."):
                    yield f"{alias.name.split('.')[2]}.py", ()


class ViewerImportTests(unittest.TestCase):
    """What KITT LINK runs is checked: every services.pi_services module a viewer module imports is a viewer
    module too (so the static checks above cover it), or is named in VIEWER_IMPORTS_OUTSIDE with the reason.
    A module that does not exist yet (Equipment Tags' kitt_tags) must join VIEWER_MODULES when it lands."""

    def test_every_imported_module_is_checked(self) -> None:
        for name in VIEWER_MODULES:
            tree = ast.parse((PI / name).read_text())
            for module, names in _pi_imports(tree):
                if module in VIEWER_MODULES or not (PI / module).exists():
                    continue
                self.assertIn(module, VIEWER_IMPORTS_OUTSIDE, f"{name} imports {module}: add it to VIEWER_MODULES")
                if module == "dccex_serial.py":
                    self.assertTrue(names and set(names) <= DCCEX_PARSE_ONLY, f"{name} imports {names} from {module}")

    def test_the_whole_import_closure_is_checked(self) -> None:
        """Follow every import from the viewer modules, through the gated Cirkitt tab too: each module KITT
        LINK can load is on VIEWER_MODULES or on Cirkitt's checked list (CirkittStaticSafetyTests.MODULES), so a
        new module pulled in later (Cirkitt's LIVE or Test panels) can't slip past both. dccex_serial is not
        followed: only its parse helpers are imported (checked above)."""
        from tests.unit import test_cirkitt_checks as tcc

        checked = set(VIEWER_MODULES) | set(tcc.CirkittStaticSafetyTests.MODULES)
        seen, todo = set(), list(VIEWER_MODULES)
        while todo:
            name = todo.pop()
            if name in seen or not (PI / name).exists():
                continue
            seen.add(name)
            for module, _names in _pi_imports(ast.parse((PI / name).read_text())):
                if module != "dccex_serial.py":
                    todo.append(module)
        self.assertIn("cirkitt_editor_gui.py", seen)       # reached through cirkitt_gui
        self.assertEqual(sorted(m for m in seen if m not in checked), [])

    def test_the_walk_sees_function_local_imports(self) -> None:
        found = dict(_pi_imports(ast.parse((PI / "link_bms.py").read_text())))
        self.assertIn("kitt_inventory.py", found)        # imported inside load_groups()
        self.assertIn("kitt_tags.py", found)


class StaticSafetyTests(unittest.TestCase):
    def _trees(self):
        for name in VIEWER_MODULES:
            source = (PI / name).read_text()
            yield name, source, ast.parse(source)

    def test_no_forbidden_imports(self) -> None:
        for name, _, tree in self._trees():
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name, FORBIDDEN_IMPORTS, name)
                        self.assertNotEqual(alias.name, "services.pi_services.dccex_serial", name)
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    self.assertNotIn(module, FORBIDDEN_IMPORTS, name)
                    for alias in node.names:
                        self.assertNotIn(f"{module}.{alias.name}", FORBIDDEN_IMPORTS, name)
                        if module == "services.pi_services.dccex_serial":
                            self.assertTrue(alias.name.startswith("parse_"),
                                            f"{name} may import only parsers from dccex_serial, not {alias.name}")

    def test_no_write_path_names(self) -> None:
        for name, _, tree in self._trees():
            allowed = set()
            for fn in ast.walk(tree):
                if isinstance(fn, ast.FunctionDef) and (name, fn.name) == USBMON_OPEN:
                    allowed = {id(n) for n in ast.walk(fn)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, FORBIDDEN_NAMES, name)
                    if isinstance(node.value, ast.Name) and node.value.id == "os":
                        if node.attr == "open" and id(node) in allowed:
                            continue
                        self.assertNotIn(node.attr, ("open", "write", "openpty"), f"{name} uses os.{node.attr}")
                elif isinstance(node, ast.Name):
                    self.assertNotIn(node.id, FORBIDDEN_NAMES, name)

    def test_no_open_of_a_device(self) -> None:
        for name, _, tree in self._trees():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = ast.unparse(node.func)
                if func in ("open", "io.open", "builtins.open") or func.endswith(".open"):
                    for arg in node.args:
                        text = ast.unparse(arg)
                        self.assertNotIn("/dev", text, f"{name}: {ast.unparse(node)}")
                        self.assertNotIn("port", text.lower(), f"{name}: {ast.unparse(node)}")

    def test_terminal_settings_touch_only_stdin(self) -> None:
        for name, _, tree in self._trees():
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = ast.unparse(node.func)
                    if func.startswith(("termios.", "tty.")):
                        self.assertTrue(node.args and "sys.stdin" in ast.unparse(node.args[0]),
                                        f"{name}: {ast.unparse(node)}")


# --------------------------------------------------------------------------------------------
# The viewer


def no_device_open_guard(test: unittest.TestCase):
    """Patch os.open and builtins.open so any attempt to open a /dev path fails the test."""
    real_open, real_os_open = builtins.open, os.open

    def guarded_open(file, *a, **kw):
        if isinstance(file, (str, os.PathLike)) and os.fspath(file).startswith("/dev"):
            raise AssertionError(f"viewer tried to open {file}")
        return real_open(file, *a, **kw)

    def guarded_os_open(path, *a, **kw):
        if os.fspath(path).startswith("/dev"):
            raise AssertionError(f"viewer tried to os.open {path}")
        return real_os_open(path, *a, **kw)

    for target, replacement in ((builtins, guarded_open), (os, guarded_os_open)):
        patcher = mock.patch.object(target, "open", replacement)
        patcher.start()
        test.addCleanup(patcher.stop)


def run_monitor(argv, out=None) -> str:
    out = out or io.StringIO()
    code = lm.run(lm.build_parser().parse_args(argv), out=out)
    assert code == 0, code
    return out.getvalue()


class ViewerTests(unittest.TestCase):
    def test_demo_runs_headless(self) -> None:
        no_device_open_guard(self)
        text = run_monitor(["--demo", "--headless", "--duration", "1.2", "--demo-speed", "20"])
        self.assertIn("DEMO", text)
        self.assertIn(lm.DISCLAIMER, text)
        self.assertIn("EMERGENCY STOP all locos", text)
        self.assertIn("REFUSED", text)
        self.assertRegex(text, r"\d\d:\d\d:\d\d\.\d{3} CSB1 → <0>")

    def test_demo_compact_headless(self) -> None:
        text = run_monitor(["--demo", "--compact", "--headless", "--duration", "0.5", "--demo-speed", "8"])
        self.assertIn("CSB1 |", text)
        self.assertIn("RFID |", text)

    def test_filter_and_pause(self) -> None:
        state = lm.MonitorState()
        for line in ("<* noise *>", "<p0>", "<Q 40 40 1>", "<Q 40>"):
            state.ingest(lm.Event(ts=1.0, link="csb1", dir="rx", line=line))
        self.assertEqual(len(state.visible("csb1", 10)), 4)
        state.cycle_filter()
        self.assertEqual([e.line for e in state.visible("csb1", 10)], ["<p0>", "<Q 40>"])
        state.cycle_filter()
        self.assertEqual([e.line for e in state.visible("csb1", 10)], ["<p0>"])
        state.cycle_filter()
        state.toggle_pause()
        state.ingest(lm.Event(ts=2.0, link="csb1", dir="rx", line="<p1>"))
        self.assertEqual(len(state.visible("csb1", 10)), 4)
        self.assertEqual(state.new_while_paused, 1)
        self.assertEqual(state.last.power.value, "ON")      # header keeps updating while paused
        state.toggle_pause()
        self.assertEqual(len(state.visible("csb1", 10)), 5)

    def test_malformed_datagrams_are_ignored(self) -> None:
        self.assertIsNone(lm.Event.from_dict({"link": "csb1", "dir": "write", "ts": 1, "line": "x"}))
        self.assertIsNone(lm.Event.from_dict({"link": "nolink", "dir": "rx", "ts": 1, "line": "x"}))
        self.assertIsNone(lm.Event.from_dict({"link": "csb1", "dir": "rx", "ts": "soon"}))
        self.assertIsNone(lm.Event.from_dict(["csb1"]))

    def test_live_from_socket_then_log_and_replay(self) -> None:
        no_device_open_guard(self)
        tmp = short_tmpdir(self)
        sock_path = os.path.join(tmp, "live.sock")
        log = pathlib.Path(tmp) / "data" / "link_monitor.jsonl"
        out = io.StringIO()
        result = {}

        def target():
            result["out"] = run_monitor(["--socket", sock_path, "--log", str(log), "--headless", "--duration", "1.5",
                                         "--no-usbmon",
                                         "--csb1-port", "/nonexistent/kitt-csb1", "--rfid-port",
                                         "/nonexistent/kitt-rfid"], out)

        thread = threading.Thread(target=target)
        thread.start()
        deadline = time.monotonic() + 3
        while not os.path.exists(sock_path) and time.monotonic() < deadline:
            time.sleep(0.02)
        tap = lt.LinkTap("csb1", path=sock_path, program="unit")
        tap.emit("tx", "<1 MAIN>")
        tap.emit("rx", "<p1 MAIN>")
        tap.close()
        rfid = lt.LinkTap("rfid", path=sock_path)
        rfid.emit("rx", "TAG 0A1B2C3D4E")
        rfid.close()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        text = result["out"]
        self.assertIn("LIVE", text)
        self.assertIn("CSB1 → <1 MAIN>  turn track power ON (MAIN)", text)
        self.assertIn("RFID ← TAG 0A1B2C3D4E", text)
        self.assertFalse(os.path.exists(sock_path), "socket is removed on exit")
        logged = lm.read_jsonl(log)
        self.assertEqual([e.line for e in logged], ["<1 MAIN>", "<p1 MAIN>", "TAG 0A1B2C3D4E"])
        replay = run_monitor(["--replay", str(log), "--headless"])
        self.assertIn("REPLAY", replay)
        self.assertIn("CSB1 ← <p1 MAIN>", replay)

    def test_stale_socket_is_replaced_and_live_one_is_not_stolen(self) -> None:
        tmp = short_tmpdir(self)
        stale = os.path.join(tmp, "stale.sock")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        s.bind(stale)
        s.close()                                   # file left behind, nobody listening
        source = lm.SocketSource(stale)
        source.poll(0.0)
        self.assertIsNotNone(source.sock)
        source.close()

        live = os.path.join(tmp, "live.sock")
        other = Receiver(live)
        self.addCleanup(other.close)
        source = lm.SocketSource(live)
        source.poll(0.0)
        self.assertIsNone(source.sock)
        self.assertIn("another KITT Link Monitor", source.error)
        self.assertTrue(os.path.exists(live))

    def test_reload_keeps_only_recent_events(self) -> None:
        path = pathlib.Path(short_tmpdir(self)) / "l.jsonl"
        log = lm.JsonlLog(path)
        for i in range(300):
            log.append(lm.Event(ts=float(i), link="csb1", dir="rx", line=f"<Q {i}>"))
        log.close()
        with open(path, "a") as f:
            f.write("not json\n")
        events = lm.read_jsonl(path, lm.RELOAD_EVENTS)
        self.assertEqual(len(events), lm.RELOAD_EVENTS)
        self.assertEqual(events[-1].line, "<Q 299>")

    def test_log_rotates(self) -> None:
        path = pathlib.Path(short_tmpdir(self)) / "r.jsonl"
        log = lm.JsonlLog(path, max_bytes=500)
        for i in range(20):
            log.append(lm.Event(ts=float(i), link="csb1", dir="rx", line="<p0>"))
        log.close()
        self.assertTrue(path.with_name("r.jsonl.1").exists())

    def test_port_holders_from_fake_proc(self) -> None:
        no_device_open_guard(self)
        proc = pathlib.Path(short_tmpdir(self))
        dev = "/nonexistent/ttyKITT9"

        def make(pid, comm, cmdline, target):
            (proc / str(pid) / "fd").mkdir(parents=True)
            (proc / str(pid) / "comm").write_text(comm + "\n")
            (proc / str(pid) / "cmdline").write_bytes(cmdline.replace(" ", "\0").encode())
            os.symlink(target, proc / str(pid) / "fd" / "3")

        make(100, "python3", "python3 -m services.pi_services.lap_scheduler supervised", dev)
        make(200, "java", "java apps.gui3.dp3.DecoderPro3", "/nonexistent/other")
        (proc / "self").mkdir()
        holders, _ = lm.find_port_holders(dev, str(proc))
        self.assertEqual([h.pid for h in holders], [100])

        text, style = lm.describe_holders("csb1", dev, holders, 0, {100: "lap_scheduler supervised"})
        self.assertIn("lap_scheduler supervised pid 100: tapped", text)
        self.assertEqual(style, "green")
        text, _ = lm.describe_holders("csb1", dev, holders, 0, {})
        self.assertIn("not tapped, traffic not visible", text)
        dp, _ = lm.find_port_holders("/nonexistent/other", str(proc))
        text, style = lm.describe_holders("csb1", "/nonexistent/other", dp, 0, {})
        self.assertIn("DecoderPro (java) pid 200: traffic not visible", text)
        text, _ = lm.describe_holders("csb1", dev, [], 3, {})
        self.assertIn("no program has it open", text)

    def test_mega_feed_waiting_for_a_line_is_not_told_to_start_mega_feed(self) -> None:
        """mega_feed counts as tapped only once a line arrives, and the RFID sketch is silent between
        tags: before that, its holder line must not tell the owner to start mega_feed."""
        feed = lm.Holder(300, "python3", "python3 -m services.pi_services.mega_feed --port /dev/ttyACM0")
        text, style = lm.describe_holders("rfid", "/dev/ttyACM0", [feed], 0, {})
        self.assertIn("mega_feed pid 300: no line received since KITT LINK started", text)
        self.assertNotIn("read the Mega with mega_feed", text)
        self.assertNotIn("not tapped", text)
        self.assertEqual(style, "green")
        text, _ = lm.describe_holders("rfid", "/dev/ttyACM0", [feed], 0, {300: "mega_feed"})
        self.assertIn("mega_feed pid 300: tapped", text)

    def test_other_mega_holder_is_told_to_use_mega_feed(self) -> None:
        """Another program on the Mega's port (a serial monitor, arduino-cli) is not seen."""
        other = lm.Holder(301, "screen", "screen /dev/ttyACM0 115200")
        text, style = lm.describe_holders("rfid", "/dev/ttyACM0", [other], 0, {})
        self.assertIn("screen pid 301: not tapped, traffic not visible (read the Mega with mega_feed instead)", text)
        self.assertEqual(style, "bold yellow")
        text, _ = lm.describe_holders("csb1", "/dev/ttyUSB0", [other], 0, {})
        self.assertNotIn("mega_feed", text)                # the hint is for the Mega's port only

    def test_power_is_not_visible_unless_a_tapped_program_has_the_port(self) -> None:
        """Another program (DecoderPro, a browser) talks to the CSB1 without the tap: the header must
        not show the old power state as current."""
        no_device_open_guard(self)
        from services.pi_services import link_monitor_gui as gui

        proc = pathlib.Path(short_tmpdir(self))
        dev = "/nonexistent/ttyKITT8"
        (proc / "300" / "fd").mkdir(parents=True)
        (proc / "300" / "comm").write_text("chromium\n")
        (proc / "300" / "cmdline").write_bytes(b"/usr/lib/chromium/chromium")
        os.symlink(dev, proc / "300" / "fd" / "7")
        state = lm.MonitorState()
        self.assertEqual(state.blind_reason("csb1"), "port not open in a tapped program")
        state.ingest(lm.Event(ts=1.0, link="csb1", dir="open", line=dev, pid=42, prog="lap_scheduler"))
        state.ingest(lm.Event(ts=2.0, link="csb1", dir="rx", line="<p0>", pid=42))
        self.assertEqual(state.blind_reason("csb1"), "")
        self.assertIn("TRACK POWER (last seen)", gui.header_markup(state, 3.0)[1])
        state.ingest(lm.Event(ts=4.0, link="csb1", dir="close", line=dev, pid=42))
        lm.scan_holders(state, {"csb1": dev, "rfid": "/nonexistent/b"}, str(proc))
        self.assertEqual(state.blind_reason("csb1"), "chromium has the port, not tapped")
        facts = gui.header_markup(state, 7205.0)[1]
        self.assertIn("NOT VISIBLE", facts)
        self.assertIn("chromium has the port, not tapped", facts)
        self.assertIn("was OFF 2 h ago", facts)
        self.assertIn("NOT VISIBLE (chromium", lm.compact_line(state, "csb1", 7205.0))
        os.unlink(proc / "300" / "fd" / "7")
        lm.scan_holders(state, {"csb1": dev, "rfid": "/nonexistent/b"}, str(proc))
        self.assertEqual(state.blind_reason("csb1"), "no program has the port open")

    def test_track_power_colours(self) -> None:
        """Track power in the GUI header: ON green, OFF red, unknown yellow."""
        no_device_open_guard(self)
        from services.pi_services import link_monitor_gui as gui

        dev = "/nonexistent/ttyKITT9"
        cases = (
            ("<p1>", '<span foreground="#1A7F37" weight="bold">ON</span>'),
            ("<p0>", '<span foreground="#C62828" weight="bold">OFF</span>'),
            ("<iDCC-EX V-5.6.6>", '<span foreground="#B45309" weight="bold">unknown (CSB1 restarted)</span>'),
        )
        for line, expected in cases:
            state = lm.MonitorState()
            state.ingest(lm.Event(ts=1.0, link="csb1", dir="open", line=dev, pid=42, prog="lap_scheduler"))
            state.ingest(lm.Event(ts=2.0, link="csb1", dir="rx", line=line, pid=42))
            self.assertIn(expected, gui.header_markup(state, 3.0)[1], line)

    def test_real_proc_scan_opens_no_device(self) -> None:
        no_device_open_guard(self)
        state = lm.MonitorState()
        lm.scan_holders(state, {"csb1": "/nonexistent/a", "rfid": "/nonexistent/b"})
        self.assertIn("no program has it open", state.holders["csb1"][0])


@unittest.skipUnless(lm._rich_available(), "rich is not installed")
class RichRenderTests(unittest.TestCase):
    def _state(self):
        state = lm.MonitorState()
        lm.demo_holders(state)
        source = lm.DemoSource(speed=50)
        for _ in range(5):
            for event in source.drain(time.time() + 4):
                state.ingest(event)
        state.status, state.status_style = source.describe()
        return state

    def test_full_and_compact_render(self) -> None:
        from rich.console import Console

        state = self._state()
        for compact in (False, True):
            console = Console(file=io.StringIO(), width=150, height=30, color_system=None)
            renderer = lm.RichRenderer(compact=compact, console=console)
            console.print(renderer.render(state, time.time()))
            text = console.file.getvalue()
            self.assertIn("CSB1", text)
            if not compact:
                self.assertIn("TRACK POWER (last seen)", text)
                self.assertIn("NOT A SAFETY DEVICE", text)
                self.assertIn("ARDUINO MEGA  ·  sensor link", text)

    def test_track_power_colours_in_terminal(self) -> None:
        """Terminal header: ON green, OFF red, unknown yellow (the same rule as the GUI)."""
        from rich.console import Console

        dev = "/nonexistent/ttyKITT9"
        # Rich adds dim/bold codes before the colour code, so match the colour code and the word.
        cases = (("<p1>", "32mON\x1b[0m"), ("<p0>", "31mOFF\x1b[0m"), ("<iDCC-EX V-5.6.6>", "33munknown"))
        for line, expected in cases:
            state = lm.MonitorState()
            state.ingest(lm.Event(ts=1.0, link="csb1", dir="open", line=dev, pid=42, prog="lap_scheduler"))
            state.ingest(lm.Event(ts=2.0, link="csb1", dir="rx", line=line, pid=42))
            console = Console(file=io.StringIO(), width=150, height=30, color_system="standard")
            console.print(lm.RichRenderer(compact=False, console=console).render(state, 3.0))
            self.assertIn(expected, console.file.getvalue(), line)


if __name__ == "__main__":
    unittest.main()
