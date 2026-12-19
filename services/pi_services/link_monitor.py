"""KITT Link Monitor: a read-only window on the Pi's serial links.

Shows what KITT's own serial code sends to and receives from the EX-CSB1 command station (left
pane) and the Arduino Mega RFID reader (right pane), under a track diagram of which blocks were
last reported occupied (services/pi_services/link_layout.py). The serial transports send a copy of every
line to a Unix datagram socket (services/pi_services/link_tap.py); this program listens on that
socket and draws it. It never opens a serial port, never writes to a board and never changes
track power or motion. See docs/link-monitor.md.

THIS SCREEN IS NOT A SAFETY DEVICE. It shows what was last seen on a link, which can be stale or
missing. Never use it to decide that track power is off.

Run from the repo root:

    python3 -m services.pi_services.link_monitor            # live, full window
    python3 -m services.pi_services.link_monitor --compact  # one status line per link
    python3 -m services.pi_services.link_monitor --demo     # scripted fake traffic, no hardware
    python3 -m services.pi_services.link_monitor --replay services/data/link_monitor.jsonl

Keys: p pause, f filter, q quit.

Uses `rich` for the window when it is installed and stdout is a terminal; otherwise (or with
--headless) it prints one plain line per event. Python 3.11 compatible.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import pathlib
import select
import signal
import socket
import stat
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import link_admin as lad
from services.pi_services import link_decode as ld
from services.pi_services import link_firmware as lfw
from services.pi_services import link_layout as lay
from services.pi_services import link_locos as llo
from services.pi_services import link_routes as lro
from services.pi_services import link_sensors as lsn
from services.pi_services import link_tap as lt
from services.pi_services import link_usbmon as um

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_LOG = REPO / "services" / "data" / "link_monitor.jsonl"
LOG_MAX_BYTES = 5_000_000
RELOAD_EVENTS = 200
PANE_KEEP = 1000
HOLDER_SCAN_S = 2.0
TICK_S = 0.1

# Device names to look for in /proc/*/fd. These are only compared as strings; never opened.
DEFAULT_PORTS = {"csb1": "/dev/ttyUSB0", "rfid": "/dev/ttyACM0"}
TITLES = {"csb1": "CSB1  ·  DCC-EX command station",
          "rfid": "ARDUINO MEGA  ·  sensor link"}
SHORT = {"csb1": "CSB1", "rfid": "RFID"}
FILTERS = ("all", "no noise", "important")
DISCLAIMER = "NOT A SAFETY DEVICE: never use this screen to decide track power is off."

ARROWS = {"tx": "→", "rx": "←", "refused": "✖", "open": "◆", "close": "◇", "linkdown": "⚠"}
STYLES = {"tx": "cyan", "rx": "green", "refused": "bold red", "open": "yellow", "close": "yellow",
          "linkdown": "bold yellow"}
IMPORTANT_KINDS = {ld.POWER, ld.ESTOP, ld.RESTART, ld.ERROR, ld.TAG, ld.LOCO, ld.EXRAIL}


# --------------------------------------------------------------------------------------------
# Events and state


@dataclass
class Event:
    ts: float
    link: str
    dir: str
    line: str
    note: str = ""
    pid: int = 0
    prog: str = ""
    history: bool = False
    seq: int = 0
    _meaning: Optional[ld.Meaning] = field(default=None, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d) -> Optional["Event"]:
        """A validated event, or None for anything malformed."""
        try:
            if not isinstance(d, dict):
                return None
            link, direction = d.get("link"), d.get("dir")
            if link not in lt.LINKS or direction not in lt.DIRECTIONS:
                return None
            ts = float(d.get("ts"))
            pid = int(d.get("pid") or 0)
            return cls(ts=ts, link=link, dir=direction, line=str(d.get("line", ""))[:lt.MAX_LINE_CHARS],
                       note=str(d.get("note", ""))[:lt.MAX_LINE_CHARS], pid=pid,
                       prog=str(d.get("prog", ""))[:80])
        except (TypeError, ValueError):
            return None

    def to_dict(self) -> dict:
        return {"ts": self.ts, "link": self.link, "dir": self.dir, "line": self.line, "note": self.note,
                "pid": self.pid, "prog": self.prog}

    @property
    def meaning(self) -> ld.Meaning:
        if self._meaning is None:
            self._meaning = ld.describe(self.link, self.dir, self.line, self.note)
        return self._meaning


def keep(event: Event, mode: str) -> bool:
    if mode == "all":
        return True
    if mode == "no noise":
        return not event.meaning.noise
    return event.dir in ("refused", "open", "close", "linkdown") or event.meaning.kind in IMPORTANT_KINDS


class MonitorState:
    def __init__(self) -> None:
        self.panes: Dict[str, Deque[Event]] = {link: collections.deque(maxlen=PANE_KEEP) for link in lt.LINKS}
        self.last = ld.LastSeen()
        self.counts: Dict[str, collections.Counter] = {link: collections.Counter() for link in lt.LINKS}
        self.last_ts: Dict[str, float] = {}
        self.tapped_pids: Dict[str, Dict[int, str]] = {link: {} for link in lt.LINKS}
        self.holders: Dict[str, Tuple[str, str]] = {link: ("not scanned yet", "dim") for link in lt.LINKS}
        self.filter_index = 0
        self.paused = False
        self.frozen: Dict[str, List[Event]] = {}
        self.new_while_paused = 0
        self.status = ""            # source status (listening on ..., demo, replay ...)
        self.status_style = "dim"
        self.log_error = ""
        self.version = 0            # bumps on every change, so the window redraws only when needed
        self.seq = 0                # numbers every ingested event
        self.layout: Optional[lay.LayoutState] = None   # the track diagram, when a layout loaded
        self.layout_error = ""
        self.untapped: Dict[str, List[str]] = {link: [] for link in lt.LINKS}   # programs we cannot see
        self.port_free: Dict[str, bool] = {link: False for link in lt.LINKS}    # last scan: nobody has it
        self.usb: Optional[um.UsbmonCapture] = None    # passive USB capture of the CSB1 link, live mode
        self.sensors = lsn.SensorBook()                # newest and previous reading per sensor
        self.locos = llo.LocoBook()                    # every loco the CSB1 reported or was told about
        routes, _ = lro.load_routes()
        self.routes = lro.RouteHistory(locos={r.id: r.loco for r in routes   # every </ START n> the Pi sent
                                              if r.kind == "ROUTE" and r.loco is not None})
        self.firmware = lfw.FirmwareBook(r.id for r in routes)   # which sketch each board says it runs

    @property
    def filter(self) -> str:
        return FILTERS[self.filter_index]

    def ingest(self, event: Event) -> None:
        self.seq += 1
        event.seq = self.seq
        self.panes[event.link].append(event)
        self.last.update(event.link, event.dir, event.line, event.ts)
        self.sensors.update(event.link, event.dir, event.line, event.ts)
        self.locos.update(event.link, event.dir, event.line, event.ts, event.prog)
        self.routes.update(event.link, event.dir, event.line, event.ts, event.prog)
        self.firmware.update(event.link, event.dir, event.line, event.ts, event.history, event.note)
        if self.layout is not None:
            self.layout.update(event.link, event.dir, event.line, event.ts)
        if not event.history:
            self.counts[event.link][event.dir] += 1
            self.last_ts[event.link] = event.ts
            if event.pid:
                self.tapped_pids[event.link][event.pid] = event.prog
        if self.paused:
            self.new_while_paused += 1
        self.version += 1

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        self.frozen = {link: list(pane) for link, pane in self.panes.items()} if self.paused else {}
        self.new_while_paused = 0
        self.version += 1

    def cycle_filter(self) -> None:
        self.filter_index = (self.filter_index + 1) % len(FILTERS)
        self.version += 1

    def usb_watching(self, link: str) -> bool:
        """True while usbmon is copying this link's USB traffic, whichever program has the port."""
        return link == "csb1" and self.usb is not None and self.usb.healthy

    def blind_reason(self, link: str) -> str:
        """Why what the board says now cannot be seen, or "" while it can: usbmon is watching the
        CSB1's USB adapter, or a tapped program has the port open.

        A program that opens the port itself (DecoderPro while programming, a browser, a terminal)
        talks to the board without passing through KITT's tap. Without usbmon its traffic is not
        seen, so the header must not present the last value seen as current."""
        if self.usb_watching(link):
            return ""
        if self.untapped[link]:
            return f"{', '.join(self.untapped[link])} has the port, not tapped"
        if self.port_free[link]:
            return "no program has the port open"
        seen = self.last.links.get(link)
        if seen is None or seen.value != "open":
            return "port not open in a tapped program"
        return ""

    def visible_since(self, link: str) -> Optional[float]:
        """When the current unbroken view of the link began (usbmon start, or the tapped open)."""
        if self.usb_watching(link):
            return self.usb.since
        seen = self.last.links.get(link)
        return seen.ts if seen is not None and seen.value == "open" else None

    def board_view(self, link: str, fact: Optional[ld.Fact]) -> Tuple[str, str]:
        """How to show a fact from the board: ("live", ""), ("waiting", why) or ("blind", why).
        A value from before the current view began may be out of date, so it waits for a report."""
        reason = self.blind_reason(link)
        if reason:
            return "blind", reason
        since = self.visible_since(link)
        if fact is None or (since is not None and fact.ts < since):
            return "waiting", "no report since watching began"
        return "live", ""

    def visible(self, link: str, limit: int) -> List[Event]:
        source: Iterable[Event] = self.frozen[link] if self.paused else self.panes[link]
        shown = [e for e in source if keep(e, self.filter)]
        return shown[-limit:] if limit > 0 else []


# --------------------------------------------------------------------------------------------
# Who holds each port: read /proc/<pid>/fd symlinks. The device itself is never opened.


@dataclass(frozen=True)
class Holder:
    pid: int
    comm: str
    cmdline: str


def _read_small(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(4096).replace(b"\0", b" ").decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def find_port_holders(dev_path: str, proc_root: str = "/proc") -> Tuple[List[Holder], int]:
    """Processes with ``dev_path`` open, found from /proc/<pid>/fd symlinks. Returns
    (holders, number of processes whose fds could not be read)."""
    targets = {dev_path, os.path.realpath(dev_path)}
    holders: List[Holder] = []
    unreadable = 0
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return holders, 0
    for entry in entries:
        if not entry.isdigit():
            continue
        fd_dir = os.path.join(proc_root, entry, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            unreadable += 1
            continue
        for fd in fds:
            try:
                target = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            if target in targets:
                holders.append(Holder(int(entry), _read_small(os.path.join(proc_root, entry, "comm")),
                                      _read_small(os.path.join(proc_root, entry, "cmdline"))))
                break
    return holders, unreadable


def is_decoderpro(holder: Holder) -> bool:
    """DecoderPro (used on the Pi only for programming decoders) holds the port. It runs under Java
    from the JMRI install folder, so match the process name, the folder and the program name."""
    text = f"{holder.comm} {holder.cmdline}".lower()
    return "java" in holder.comm.lower() or "jmri" in text or "decoderpro" in text


DRIVE_GUARDIAN_MODULE = "services.pi_services.drive_guardian"


def is_drive_guardian(holder: Holder) -> bool:
    """The supervised drive's guardian (drive_guardian.py). It shares the drive's open CSB1 port and neither reads
    nor writes it while the drive runs, so it hides no traffic. If it takes over, its commands and replies come
    through the tap. It taps one event when it starts, which a KITT LINK started later never sees, so it is
    recognised from its command line."""
    return DRIVE_GUARDIAN_MODULE in holder.cmdline


def counts_as_tapped(link: str, holder: Holder, tapped: Dict[int, str]) -> bool:
    return holder.pid in tapped or (link == "csb1" and is_drive_guardian(holder))


def describe_holders(link: str, dev_path: str, holders: Sequence[Holder], unreadable: int,
                     tapped: Dict[int, str]) -> Tuple[str, str]:
    """(text, style) for the line under each pane title."""
    if not holders:
        hidden = f" ({unreadable} processes not readable)" if unreadable else ""
        return f"{dev_path}: no program has it open{hidden}", "dim"
    parts, style = [], "green"
    for h in holders:
        name = h.comm or "?"
        if is_decoderpro(h):
            parts.append(f"DecoderPro ({name}) pid {h.pid}: traffic not visible")
            style = "bold yellow"
        elif h.pid in tapped:
            parts.append(f"{tapped[h.pid] or name} pid {h.pid}: tapped")
        elif link == "csb1" and is_drive_guardian(h):
            parts.append(f"drive guardian pid {h.pid}: tapped (waits; sends only if the drive ends without a "
                         "confirmed stop)")
        elif link == "rfid" and "mega_feed" in h.cmdline:
            # mega_feed taps every line, but a holder counts as tapped only once a line arrives, and
            # the RFID sketch is silent between tags. Not an alarm: its next line will be seen.
            parts.append(f"mega_feed pid {h.pid}: no line received since KITT LINK started")
        else:
            hint = " (read the Mega with mega_feed instead)" if link == "rfid" else ""
            parts.append(f"{name} pid {h.pid}: not tapped, traffic not visible{hint}")
            style = "bold yellow"
    return f"{dev_path} held by " + "; ".join(parts), style


# --------------------------------------------------------------------------------------------
# Sources


class MonitorBusy(Exception):
    """Another monitor is already listening on the socket."""


class SocketSource:
    """Listens on the tap socket. If another monitor holds it, keeps retrying instead of exiting,
    so an autostart respawn loop cannot spin."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.sock: Optional[socket.socket] = None
        self._next_try = 0.0
        self.error = ""

    def _bind(self) -> None:
        if os.path.lexists(self.path):
            mode = os.lstat(self.path).st_mode
            if not stat.S_ISSOCK(mode):
                raise MonitorBusy(f"{self.path} exists and is not a socket")
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            try:
                probe.connect(self.path)
            except (ConnectionRefusedError, FileNotFoundError):
                os.unlink(self.path)      # stale socket left by a monitor that died
            else:
                raise MonitorBusy(f"another KITT Link Monitor is listening on {self.path}")
            finally:
                probe.close()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK | socket.SOCK_CLOEXEC)
        try:
            old = os.umask(0o077)
            try:
                sock.bind(self.path)
            finally:
                os.umask(old)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            except OSError:
                pass
        except BaseException:
            sock.close()
            raise
        self.sock = sock

    def poll(self, now: float) -> None:
        if self.sock is not None or now < self._next_try:
            return
        try:
            self._bind()
            self.error = ""
        except (OSError, MonitorBusy) as exc:
            self.error = str(exc)
            self._next_try = now + 5.0

    def fileno(self) -> Optional[int]:
        return self.sock.fileno() if self.sock is not None else None

    def drain(self, now: float) -> List[Event]:
        self.poll(now)
        events: List[Event] = []
        if self.sock is None:
            return events
        for _ in range(2000):
            try:
                data = self.sock.recv(65536)
            except (BlockingIOError, InterruptedError):
                break
            except OSError as exc:
                self.error = str(exc)
                break
            try:
                event = Event.from_dict(json.loads(data.decode("utf-8", errors="replace")))
            except ValueError:
                event = None
            if event is not None:
                events.append(event)
        return events

    def describe(self) -> Tuple[str, str]:
        if self.sock is not None:
            return f"LIVE · listening on {self.path}", "green"
        return f"NOT LISTENING · {self.error or 'starting'} (retrying)", "bold yellow"

    def close(self) -> None:
        sock, self.sock = self.sock, None
        if sock is None:
            return
        sock.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


# A short scripted session: open, clear, power on, a lap of the oval, RFID reads (with the reader's
# raw frames, as a Mega sketch that forwards them would show), a refusal, stop, restart. The sensor numbers (100 + block ID) and the tag's train come from
# Diagram.with_demo_wiring(); the real map has no detectors yet.
DEMO_SCRIPT: Tuple[Tuple[float, str, str, str, str], ...] = (
    (0.4, "rfid", "open", "/dev/ttyACM0", "115200 baud"),
    (0.2, "rfid", "rx", "READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5"
                               " lights 0x46:0,0x46:1,0x46:2,0x46:3,0x46:4,0x46:5,0x46:6,0x46:7,0x46:8,0x46:9,0x46:10,0x46:11 pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15 lights_oe 4", ""),
    (0.4, "csb1", "open", "/dev/ttyUSB0", "115200 baud, flock held"),
    (0.3, "csb1", "rx", "<iDCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z>", ""),
    (0.2, "csb1", "rx", "<* LCD3:Ready *>", ""),
    (0.6, "csb1", "tx", "<0>", ""),
    (0.1, "csb1", "rx", "<p0>", ""),
    (0.2, "csb1", "tx", "</ KILL ALL>", ""),
    (0.2, "csb1", "tx", "<!>", ""),
    (0.2, "csb1", "tx", "</ FREE 1>", ""),
    (0.3, "csb1", "rx", "<H 1 0>", ""),
    (0.1, "csb1", "rx", "<H 2 0>", ""),
    (0.1, "csb1", "rx", "<H 3 1>", ""),
    (0.1, "csb1", "rx", "<H 4 1>", ""),
    (0.2, "csb1", "rx", "<Q 101>", ""),
    (0.1, "csb1", "rx", "<q 102>", ""),
    (0.1, "csb1", "rx", "<q 103>", ""),
    (0.1, "csb1", "rx", "<q 104>", ""),
    (0.1, "csb1", "rx", "<q 105>", ""),
    (0.1, "csb1", "rx", "<q 106>", ""),
    (0.6, "csb1", "tx", "<1 MAIN>", ""),
    (0.1, "csb1", "rx", "<p1 MAIN>", ""),
    (0.1, "csb1", "rx", "<* TRACK B ALERT  803mA *>", ""),
    (0.05, "csb1", "rx", "<* TRACK B NORMAL (after 20msec/20msec) 41mA *>", ""),
    (0.4, "csb1", "tx", "<R>", ""),
    (0.3, "csb1", "rx", "<r 4014>", ""),
    (0.6, "csb1", "tx", "</ START 101>", ""),
    (0.2, "csb1", "rx", "<l 6313 0 128 1>", ""),
    (0.3, "csb1", "rx", "<l 6313 0 128 3>", ""),
    (0.6, "rfid", "rx", "BYTES: 02 30 41 31 42 32 43 33 44 34 45 34 45 03", ""),
    (0.05, "rfid", "rx", "TAG 0A1B2C3D4E", ""),
    (0.4, "csb1", "rx", "<l 6313 0 151 3>", ""),
    (1.0, "csb1", "rx", "<Q 103>", ""),
    (0.6, "csb1", "rx", "<q 101>", ""),
    (0.4, "csb1", "rx", "<* EXRAIL(201) horn *>", ""),
    (0.6, "csb1", "refused", "<t 6313 50 1>", "command not allowed in a supervised run: '<t 6313 50 1>'"),
    (0.8, "csb1", "rx", "<Q 102>", ""),
    (0.6, "csb1", "rx", "<q 103>", ""),
    (0.6, "rfid", "rx", "BYTES: 02 30 41 31 42 32 43 33 44 34 45 34 46 03", ""),
    (0.05, "rfid", "rx", "ERR checksum", ""),
    (0.8, "csb1", "rx", "<Q 106>", ""),
    (0.6, "csb1", "rx", "<q 102>", ""),
    (1.2, "csb1", "rx", "<Q 101>", ""),
    (0.6, "csb1", "rx", "<q 106>", ""),
    (0.3, "rfid", "rx", "BYTES: 02 30 41 31 42 32 43 33 44 34 45 34 45 03", ""),
    (0.05, "rfid", "rx", "TAG 0A1B2C3D4E", ""),
    (0.6, "csb1", "rx", "<l 6313 0 128 3>", ""),
    (0.3, "csb1", "tx", "</ KILL ALL>", ""),
    (0.1, "csb1", "tx", "<!>", ""),
    (0.1, "csb1", "rx", "<l 6313 0 129 3>", ""),
    (0.3, "csb1", "tx", "<0>", ""),
    (0.1, "csb1", "rx", "<p0>", ""),
    (0.1, "csb1", "tx", "</ FREE 1>", ""),
    (0.1, "csb1", "tx", "<F 6313 1 0>", ""),
    (0.1, "csb1", "tx", "<F 6313 0 0>", ""),
    (0.1, "csb1", "tx", "<F 6313 2 0>", ""),
    (0.1, "csb1", "rx", "<X>", ""),
    (0.6, "csb1", "close", "/dev/ttyUSB0", ""),
    (0.8, "rfid", "linkdown", "", "serial port closed (EOF)"),
)
DEMO_PID = 4242


class DemoSource:
    """Plays DEMO_SCRIPT in a loop as if it came from the socket. Fake data, labelled DEMO."""

    def __init__(self, clock: Callable[[], float] = time.time, speed: float = 1.0) -> None:
        self._clock = clock
        self._speed = max(0.05, speed)
        self._index = 0
        self._due = clock() + DEMO_SCRIPT[0][0] / self._speed

    def fileno(self) -> Optional[int]:
        return None

    def drain(self, now: float) -> List[Event]:
        events: List[Event] = []
        if now - self._due > 5.0:       # fell far behind (suspended?): skip ahead, do not flood
            self._due = now
        while now >= self._due and len(events) < 50:
            _, link, direction, line, note = DEMO_SCRIPT[self._index]
            prog = "lap_scheduler supervised (demo)" if link == "csb1" else "mega_feed (demo)"
            events.append(Event(ts=self._clock(), link=link, dir=direction, line=line, note=note,
                                pid=DEMO_PID if link == "csb1" else DEMO_PID + 1, prog=prog))
            self._index = (self._index + 1) % len(DEMO_SCRIPT)
            self._due += DEMO_SCRIPT[self._index][0] / self._speed
        return events

    def describe(self) -> Tuple[str, str]:
        return "DEMO · scripted fake traffic, no hardware", "bold magenta"

    def close(self) -> None:
        pass


def read_jsonl(path: pathlib.Path, limit: Optional[int] = None) -> List[Event]:
    """Events from a JSONL file (malformed lines skipped). With limit, only the last ``limit``."""
    out: Deque[Event] = collections.deque(maxlen=limit)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            try:
                event = Event.from_dict(json.loads(raw))
            except ValueError:
                continue
            if event is not None:
                out.append(event)
    return list(out)


class ReplaySource:
    def __init__(self, path: pathlib.Path) -> None:
        self.path = path
        self._events = read_jsonl(path)

    def fileno(self) -> Optional[int]:
        return None

    def drain(self, now: float) -> List[Event]:
        events, self._events = self._events, []
        return events

    @property
    def finished(self) -> bool:
        return not self._events

    def describe(self) -> Tuple[str, str]:
        return f"REPLAY · {self.path}", "bold magenta"

    def close(self) -> None:
        pass


class JsonlLog:
    """Appends live events to a JSONL file. Rotates to <name>.1 past LOG_MAX_BYTES. Never raises."""

    def __init__(self, path: pathlib.Path, max_bytes: int = LOG_MAX_BYTES) -> None:
        self.path = path
        self.max_bytes = max_bytes
        self.error = ""
        self._f = None

    def append(self, event: Event) -> None:
        try:
            if self._f is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._f = open(self.path, "a", encoding="utf-8")
            self._f.write(json.dumps(event.to_dict(), separators=(",", ":")) + "\n")
            self._f.flush()
            if self._f.tell() > self.max_bytes:
                self._f.close()
                self._f = None
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
        except OSError as exc:
            self.error = f"log not written: {exc}"

    def close(self) -> None:
        try:
            if self._f is not None:
                self._f.close()
        except OSError:
            pass
        self._f = None


# --------------------------------------------------------------------------------------------
# Formatting


def fmt_ts(ts: float) -> str:
    t = dt.datetime.fromtimestamp(ts)
    return t.strftime("%H:%M:%S.") + f"{t.microsecond // 1000:03d}"


def fmt_age(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    if seconds < 10:
        return f"{seconds:.1f} s ago"
    if seconds < 120:
        return f"{seconds:.0f} s ago"
    if seconds < 7200:
        return f"{seconds / 60:.0f} min ago"
    if seconds < 172800:
        return f"{seconds / 3600:.0f} h ago"
    return f"{seconds / 86400:.0f} days ago"


def event_style(event: Event) -> str:
    if event.dir in ("tx", "rx") and event.meaning.noise:
        return "dim"
    style = STYLES[event.dir]
    if event.dir == "rx" and event.meaning.kind in (ld.ERROR, ld.RESTART):
        style = "bold green"
    return style


def plain_line(event: Event) -> str:
    meaning = event.meaning.text
    tail = f"  {meaning}" if meaning else ""
    return f"{fmt_ts(event.ts)} {SHORT[event.link]:<4} {ARROWS[event.dir]} {event.line}{tail}"


def fact_text(fact: Optional[ld.Fact], now: float) -> str:
    return f"{fact.value} ({fmt_age(now - fact.ts)})" if fact else "not seen"


def compact_line(state: MonitorState, link: str, now: float) -> str:
    holder, _ = state.holders[link]
    counts = state.counts[link]
    last = state.panes[link][-1] if state.panes[link] else None
    last_text = f"last {ARROWS[last.dir]} {last.line or last.meaning.text} {fmt_age(now - last.ts)}" if last else "no traffic"
    if link == "csb1":
        seen = f"power {fact_text(state.last.power, now)} | loco {ld.WATCH_LOCO} {fact_text(state.last.loco, now)}"
        if state.blind_reason(link):
            seen = f"NOT VISIBLE ({state.blind_reason(link)}), was {seen}"
    else:
        seen = f"tag {fact_text(state.last.tag, now)}"
    return (f"{SHORT[link]} | {holder} | last seen: {seen} | {last_text} | "
            f"tx {counts['tx']} rx {counts['rx']} refused {counts['refused']}")


# --------------------------------------------------------------------------------------------
# Renderers


class PlainRenderer:
    """One line per event. Used headless, when stdout is not a terminal, or without rich."""

    def __init__(self, out, compact: bool = False) -> None:
        self.out = out
        self.compact = compact
        self.printed_seq = 0
        self._last_status = 0.0
        self._started = False
        self._last_layout = ""

    def start(self, state: MonitorState) -> None:
        self.out.write(f"KITT LINK MONITOR · {state.status}\n{DISCLAIMER}\n")
        if state.layout_error:
            self.out.write(f"layout not shown: {state.layout_error}\n")
        self.out.flush()

    def update(self, state: MonitorState, now: float, force: bool = False) -> None:
        if self.compact:
            if force or now - self._last_status >= 1.0:
                self._last_status = now
                for link in lt.LINKS:
                    self.out.write(compact_line(state, link, now) + "\n")
                if state.layout is not None:
                    self.out.write(state.layout.summary() + "\n")
                self.out.flush()
            return
        if state.paused:
            return
        pending = [e for link in lt.LINKS for e in state.panes[link]
                   if e.seq > self.printed_seq and keep(e, state.filter)]
        self.printed_seq = state.seq
        for event in sorted(pending, key=lambda e: e.seq):
            self.out.write(plain_line(event) + "\n")
        layout = state.layout.summary() if state.layout is not None else ""
        if layout and layout != self._last_layout:
            self._last_layout = layout
            self.out.write(layout + "\n")
            pending.append(None)
        if pending:
            self.out.flush()

    def stop(self) -> None:
        try:
            self.out.flush()
        except (OSError, ValueError):
            pass


class RichRenderer:
    def __init__(self, compact: bool = False, console=None) -> None:
        from rich.console import Console
        from rich.live import Live

        self.compact = compact
        self.console = console or Console()
        self.live = Live(console=self.console, screen=not compact, auto_refresh=False, transient=False,
                         redirect_stdout=False, redirect_stderr=False)
        self._drawn = (-1, -1.0)

    def start(self, state: MonitorState) -> None:
        self.live.start()

    def stop(self) -> None:
        self.live.stop()

    def update(self, state: MonitorState, now: float, force: bool = False) -> None:
        # Redraw on change, and twice a second so the "ago" times stay current.
        key = (state.version, round(now * 2))
        if not force and key == self._drawn:
            return
        self._drawn = key
        self.live.update(self.render(state, now), refresh=True)

    # -- building the picture --

    def render(self, state: MonitorState, now: float):
        if self.compact:
            return self._render_compact(state, now)
        return self._render_full(state, now)

    def _render_compact(self, state: MonitorState, now: float):
        from rich.text import Text

        lines = []
        for link in lt.LINKS:
            _, style = state.holders[link]
            text = Text(compact_line(state, link, now), style=style if style != "green" else "")
            text.no_wrap, text.overflow = True, "ellipsis"
            lines.append(text)
        if state.layout is not None:
            lines.append(Text(state.layout.summary()))
        joined = Text("\n").join(lines)
        joined.no_wrap, joined.overflow = True, "ellipsis"
        return joined

    def _header(self, state: MonitorState, now: float):
        from rich.table import Table
        from rich.text import Text

        grid = Table.grid(expand=True, padding=(0, 2))
        for _ in range(4):
            grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
        last = state.last

        def cell(label: str, fact: Optional[ld.Fact], hot: Callable[[str], str]) -> Text:
            text = Text(f"{label}\n", style="dim")
            if fact is None:
                text.append("not seen", style="dim")
            else:
                text.append(fact.value, style=hot(fact.value))
                text.append(f"  {fmt_age(now - fact.ts)}", style="dim")
            return text

        def power_style(v: str) -> str:
            """Track power: ON green, OFF red, anything else (unknown, mixed, restarted) yellow."""
            return "bold green" if v.startswith("ON") else "bold red" if v.startswith("OFF") else "bold yellow"

        restart = last.csb1_restart
        estop = last.estop_sent
        extra = Text("CSB1 restart / e-stop sent\n", style="dim")
        extra.append(fmt_age(now - restart.ts) if restart else "none seen", style="yellow" if restart else "dim")
        extra.append(" / ", style="dim")
        extra.append(fmt_age(now - estop.ts) if estop else "none seen", style="yellow" if estop else "dim")
        def board_cell(label: str, fact: Optional[ld.Fact], hot) -> Text:
            view, _ = state.board_view("csb1", fact)
            if view == "live":
                return cell(f"{label} (last seen)", fact, hot)
            text = Text(f"{label}\n", style="dim")
            text.append("NOT VISIBLE" if view == "blind" else "NOT REPORTED YET", style="bold yellow")
            if fact is not None:
                text.append(f"  was {fact.value} {fmt_age(now - fact.ts)}", style="dim")
            return text

        grid.add_row(board_cell("TRACK POWER", last.power, power_style),
                     board_cell(f"LOCO {ld.WATCH_LOCO}", last.loco,
                                lambda v: "bold red" if "EMERGENCY" in v else "bold cyan"),
                     cell("LAST RFID TAG (last seen)", last.tag, lambda v: "bold magenta"),
                     extra)
        status = Text()
        status.append(" KITT LINK ", style="bold black on cyan")
        status.append("  ")
        status.append(state.status, style=state.status_style)
        if state.paused:
            status.append(f"   ⏸ PAUSED ({state.new_while_paused} new)", style="bold black on yellow")
        status.append(f"   filter: {state.filter}", style="bold" if state.filter != "all" else "dim")
        if state.log_error:
            status.append(f"   {state.log_error}", style="yellow")
        outer = Table.grid(expand=True)
        outer.add_column(no_wrap=True, overflow="ellipsis")
        outer.add_row(status)
        outer.add_row(grid)
        return outer

    def _pane(self, state: MonitorState, link: str, rows: int, now: float):
        from rich.panel import Panel
        from rich.text import Text

        holder_text, holder_style = state.holders[link]
        body = Text(no_wrap=True, overflow="ellipsis")
        body.append(holder_text + "\n", style=holder_style)
        events = state.visible(link, max(0, rows - 1))
        if not events:
            body.append("no traffic seen" if link == "csb1" else
                        "no line seen since KITT LINK started (mega_feed reads the Mega; the RFID sketch is quiet between tags)", style="dim")
        for i, event in enumerate(events):
            style = "dim" if event.history else event_style(event)
            line = Text(no_wrap=True, overflow="ellipsis")
            line.append(fmt_ts(event.ts), style="dim")
            line.append(f" {ARROWS[event.dir]} ", style=style)
            if event.line:
                line.append(event.line + "  ", style=style if not event.history else "dim")
            meaning = event.meaning.text
            if meaning:
                line.append(meaning, style="dim" if event.history or event.meaning.noise else
                            ("bold red" if event.dir == "refused" else "white"))
            body.append_text(line)
            if i < len(events) - 1:
                body.append("\n")
        counts = state.counts[link]
        subtitle = f"tx {counts['tx']} · rx {counts['rx']} · refused {counts['refused']}"
        border = "red" if counts["refused"] and events and events[-1].dir == "refused" else "bright_black"
        return Panel(body, title=f"[bold]{TITLES[link]}[/]", subtitle=subtitle, border_style=border,
                     title_align="left", subtitle_align="right")

    def _layout_panel(self, state: MonitorState, rows: int, now: float):
        """The track diagram, with each block's last-seen state beside it (or under it when the
        window is narrow)."""
        from rich.align import Align
        from rich.panel import Panel
        from rich.table import Table
        from rich.text import Text

        layout = state.layout
        if layout is None:
            body = Text(f"layout not shown: {state.layout_error}", style="yellow")
            return Panel(body, title="[bold]LAYOUT[/]", title_align="left", border_style="bright_black")

        diagram = layout.diagram
        inner_width = self.console.size.width - 4
        inner_rows = max(1, rows - 2)
        side_width = 40                 # 3 columns of padding + 37 of block states
        view = diagram.view_for(inner_width - side_width, inner_rows)
        if view.width + side_width > inner_width:
            view = diagram.view_for(inner_width, inner_rows)
        art = Text(no_wrap=True, overflow="crop")
        for i, row in enumerate(layout.rows(view)):
            if i:
                art.append("\n")
            for text, style in row:
                art.append(text, style=style)

        info: List[Text] = []
        for title, block_state, ts, train in layout.block_lines():
            line = Text(no_wrap=True, overflow="ellipsis")
            line.append(f"{title:<16}", style=lay.LABEL_STYLE[block_state] if block_state == lay.OCCUPIED else "")
            line.append(f" {block_state}", style=lay.STATE_STYLE[block_state])
            if train:
                line.append(f" {train}", style="bold magenta")
            if ts is not None:
                line.append(f" {fmt_age(now - ts).replace(' ago', '')}", style="dim")
            info.append(line)
        names = list(layout.turnouts)
        for i in range(0, len(names), 2):
            pair = names[i:i + 2]
            info.append(Text("  ".join(layout.turnout_word(n) for n in pair),
                             style="bold" if any(layout.turnouts[n] for n in pair) else "dim",
                             no_wrap=True, overflow="ellipsis"))
        reader = layout.diagram.rfid_block
        reader_text = (f"RFID reader in {layout.diagram.blocks[reader].title}" if reader
                       else "RFID reader: not placed ([rfid] block in diagram.toml)")
        info.append(Text(reader_text, style="dim", no_wrap=True, overflow="ellipsis"))

        if inner_width >= view.width + side_width:
            grid = Table.grid(padding=(0, 3))
            grid.add_column(no_wrap=True, width=view.width)
            grid.add_column(no_wrap=True, overflow="ellipsis")
            side = Text("\n").join(info[:inner_rows])
            grid.add_row(art, side)
            body = Align.center(grid, vertical="middle")
        else:
            spare = max(0, inner_rows - view.height)
            below = [Text(layout.summary(), no_wrap=True, overflow="ellipsis")] if spare == 1 else info[:spare]
            parts = [Align.center(art)] + [Align.center(t) for t in below]
            from rich.console import Group
            body = Group(*parts)

        if layout.csb1_link == "open":
            watch, watch_style = "CSB1 port open: detector and turnout replies are live", "green"
        elif layout.csb1_link is None:
            watch, watch_style = "nothing seen from the CSB1 yet", "bold yellow"
        else:
            watch, watch_style = f"CSB1 port {layout.csb1_link}: showing LAST SEEN, may be stale", "bold yellow"
        return Panel(body, title=f"[bold]LAYOUT · {diagram.title}[/]", title_align="left",
                     subtitle=f"[{watch_style}]{watch}[/]", subtitle_align="right", border_style="bright_black")

    def _render_full(self, state: MonitorState, now: float):
        from rich.layout import Layout
        from rich.text import Text

        height = self.console.size.height
        header_rows, footer_rows = 3, 1
        body_rows = max(2, height - header_rows - footer_rows)
        show_layout = state.layout is not None or bool(state.layout_error)
        layout_rows = 0
        if show_layout:
            wanted = state.layout.diagram.views[0].height + 2 if state.layout is not None else 3
            layout_rows = max(body_rows // 2, min(wanted, body_rows - 6))
        pane_rows = max(1, body_rows - layout_rows - 2)
        layout = Layout()
        parts = [Layout(name="header", size=header_rows)]
        if show_layout:
            parts.append(Layout(name="layout", size=layout_rows))
        parts += [Layout(name="body"), Layout(name="footer", size=footer_rows)]
        layout.split_column(*parts)
        layout["header"].update(self._header(state, now))
        if show_layout:
            layout["layout"].update(self._layout_panel(state, layout_rows, now))
        layout["body"].split_row(Layout(self._pane(state, "csb1", pane_rows, now)),
                                 Layout(self._pane(state, "rfid", pane_rows, now)))
        footer = Text(no_wrap=True, overflow="ellipsis")
        footer.append(DISCLAIMER, style="bold red")      # first, so a narrow window never cuts it off
        footer.append("   ")
        footer.append(" p ", style="bold black on white")
        footer.append(" pause  ")
        footer.append(" f ", style="bold black on white")
        footer.append(" filter  ")
        footer.append(" q ", style="bold black on white")
        footer.append(" quit   ")
        footer.append("→ Pi to board  ", style="cyan")
        footer.append("← board to Pi  ", style="green")
        footer.append("✖ refused  ", style="red")
        footer.append("◆◇⚠ link  ", style="yellow")
        if show_layout:
            footer.append("━ occupied  ", style="bold red")
            footer.append("┄ unknown / no detector  ", style="dim")
        layout["footer"].update(footer)
        return layout


# --------------------------------------------------------------------------------------------
# Keyboard: only the monitor's own terminal (stdin), in cbreak mode, restored on exit.


class Keys:
    def __init__(self) -> None:
        self.fd: Optional[int] = None
        self._saved = None

    def start(self) -> None:
        if not sys.stdin.isatty():
            return
        import termios
        import tty

        self.fd = sys.stdin.fileno()
        self._saved = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())

    def read(self) -> str:
        if self.fd is None:
            return ""
        try:
            readable, _, _ = select.select([self.fd], [], [], 0)
            return os.read(self.fd, 32).decode("utf-8", errors="ignore") if readable else ""
        except OSError:
            return ""

    def stop(self) -> None:
        if self.fd is None or self._saved is None:
            return
        import termios

        try:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._saved)
        except termios.error:
            pass
        self.fd = None


# --------------------------------------------------------------------------------------------
# Main loop


def scan_holders(state: MonitorState, ports: Dict[str, str], proc_root: str = "/proc") -> None:
    for link, dev in ports.items():
        holders, unreadable = find_port_holders(dev, proc_root)
        state.holders[link] = describe_holders(link, dev, holders, unreadable, state.tapped_pids[link])
        state.untapped[link] = sorted({"DecoderPro" if is_decoderpro(h) else (h.comm or f"pid {h.pid}")
                                       for h in holders
                                       if not counts_as_tapped(link, h, state.tapped_pids[link])})
        state.port_free[link] = not holders
        if link == "csb1" and state.usb is not None:
            text, style = state.holders[link]
            if state.usb.healthy:
                state.holders[link] = (f"{text} · traffic seen over USB (usbmon)",
                                       "green" if holders else style)
            else:
                state.holders[link] = (f"{text} · {state.usb.describe()}", style)
    state.version += 1


def demo_holders(state: MonitorState) -> None:
    state.holders["csb1"] = (f"/dev/ttyUSB0 held by lap_scheduler supervised (demo) pid {DEMO_PID}: tapped", "green")
    state.holders["rfid"] = (f"/dev/ttyACM0 held by mega_feed (demo) pid {DEMO_PID + 1}: tapped", "green")


class _Stop(Exception):
    pass


def _on_signal(signum, frame):
    raise _Stop()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="KITT Link Monitor: read-only view of the Pi's serial links. "
                                            "Not a safety device.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="show scripted fake traffic (no hardware, no socket)")
    mode.add_argument("--replay", type=pathlib.Path, metavar="FILE", help="show a saved JSONL log")
    p.add_argument("--gui", action="store_true",
                   help="graphical window: the layout's track plan above the two link panes")
    p.add_argument("--compact", action="store_true", help="one status line per link")
    p.add_argument("--headless", action="store_true", help="plain text lines, no window (also used without rich)")
    p.add_argument("--duration", type=float, help="exit after this many seconds")
    p.add_argument("--socket", default=None, help="tap socket path (default: as link_tap.default_socket_path)")
    p.add_argument("--log", type=pathlib.Path, default=DEFAULT_LOG, help="JSONL log of live events")
    p.add_argument("--no-log", action="store_true", help="do not write or reload the JSONL log")
    p.add_argument("--no-usbmon", action="store_true",
                   help="do not read the CSB1's USB traffic from /dev/usbmonN (live mode)")
    p.add_argument("--csb1-port", default=DEFAULT_PORTS["csb1"], help="CSB1 device name to look for in /proc")
    p.add_argument("--rfid-port", default=DEFAULT_PORTS["rfid"], help="RFID Mega device name to look for in /proc")
    p.add_argument("--layout", type=pathlib.Path, default=lay.DEFAULT_LAYOUT, metavar="DIR",
                   help="layout folder with map.toml and diagram.toml (default: the 4x8 oval)")
    p.add_argument("--no-layout", action="store_true", help="do not draw the track diagram")
    p.add_argument("--system", type=pathlib.Path, default=lsn.ls.DEFAULT_SYSTEM, metavar="FILE",
                   help="--gui: the system description for the System and Wiring tabs")
    p.add_argument("--data-dir", type=pathlib.Path, default=lsn.lsc.DATA_DIR, metavar="DIR",
                   help="--gui: services/data folder read by the Schedule and Statistics tabs")
    p.add_argument("--webapp-data", type=pathlib.Path, default=lsn.lst.WEBAPP_DATA, metavar="DIR",
                   help="--gui: the web app's data folder (leaderboards) for the Statistics and Users & totals tabs")
    p.add_argument("--cirkitt-preview", action="store_true",
                   help="show the Cirkitt Designer tab (a placeholder gate until developer mode exists)")
    p.add_argument("--cirkitt-panel", help=argparse.SUPPRESS)        # --snapshot: open a Cirkitt panel (Build, ...)
    p.add_argument("--tab", choices=lad.TABS, default="monitor",
                   help="--gui: the tab to open on (test, users and roster are admin tabs: shown only in "
                        "admin mode, which is entered on the Console tab)")
    p.add_argument("--demo-speed", type=float, default=1.0, help=argparse.SUPPRESS)
    p.add_argument("--snapshot", type=pathlib.Path, help=argparse.SUPPRESS)
    p.add_argument("--pick-route", help=argparse.SUPPRESS)                 # --snapshot: a route picked, "ROUTE:101"
    p.add_argument("--pick-loco", type=int, help=argparse.SUPPRESS)        # --snapshot: a loco picked   # --gui: save a PNG, off screen
    # TEST ONLY, honoured only with --snapshot: a sensor picked (Monitor: its info popover; Sensors: selected, its
    # group expanded), the Sensors tab focused on one sensor, the "Where this sensor is used" window for the picked
    # sensor (saved as a second picture, <snapshot>-where-used.png), a Schedule job picked, and its code shown.
    p.add_argument("--pick-sensor", help=argparse.SUPPRESS)
    p.add_argument("--focus-sensor", help=argparse.SUPPRESS)
    p.add_argument("--where-used", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--pick-job", help=argparse.SUPPRESS)
    p.add_argument("--show-code", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--go-ref", type=int, help=argparse.SUPPRESS)            # with --where-used: press Go on reference N
    # TEST ONLY, with --snapshot: the roster views in a picture. --card-loco N: N's info card on the plan, as if
    # its ID were clicked; --roster-window: save the read-only Roster window instead of the main window;
    # --pick-roster N: N picked in the roster views; --writeup KEY: that write-up opened in them.
    p.add_argument("--card-loco", type=int, help=argparse.SUPPRESS)
    p.add_argument("--roster-window", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--pick-roster", type=int, help=argparse.SUPPRESS)
    p.add_argument("--writeup", help=argparse.SUPPRESS)
    # TEST ONLY, for screenshots: with --snapshot (off screen), draw the window as in admin mode so the admin
    # tabs can be checked. Refused without --snapshot. It never turns admin mode on: nothing can be changed.
    p.add_argument("--snapshot-admin", action="store_true", help=argparse.SUPPRESS)
    # TEST ONLY, with --snapshot: lines typed into the Console before the picture (never admin, dev or a password).
    p.add_argument("--console-input", action="append", default=[], help=argparse.SUPPRESS)
    # TEST ONLY, with --snapshot --snapshot-admin: a user selected on the Users & totals tab, and with
    # --edit-user its edit controls opened (drawn only; nothing can be changed in a snapshot).
    p.add_argument("--pick-user", help=argparse.SUPPRESS)
    p.add_argument("--edit-user", action="store_true", help=argparse.SUPPRESS)
    # TEST ONLY, with --snapshot: the picture's size as WIDTHxHEIGHT (e.g. 1920x1040, the Pi's screen less
    # its panel), instead of the window's default size.
    p.add_argument("--snapshot-size", help=argparse.SUPPRESS)
    return p


def _rich_available() -> bool:
    try:
        import rich  # noqa: F401
    except ImportError:
        return False
    return True


class SetupError(Exception):
    """The monitor cannot start (for example, a replay file cannot be read)."""


def prepare(args, clock: Callable[[], float] = time.time):
    """State, source, log and port names for either window. Raises SetupError."""
    state = MonitorState()
    ports = {"csb1": args.csb1_port, "rfid": args.rfid_port}
    log: Optional[JsonlLog] = None
    if not args.no_layout:
        try:
            diagram = lay.load_layout(args.layout)
            state.layout = lay.LayoutState(diagram.with_demo_wiring() if args.demo else diagram)
        except lay.LayoutError as exc:     # a bad layout file must not stop the monitor
            state.layout_error = str(exc)

    if args.demo:
        source = DemoSource(clock, speed=args.demo_speed)
        demo_holders(state)
    elif args.replay is not None:
        try:
            source = ReplaySource(args.replay)
        except OSError as exc:
            raise SetupError(f"cannot read {args.replay}: {exc}") from exc
        for link in lt.LINKS:
            state.holders[link] = ("replay: port holders not shown", "dim")
    else:
        source = SocketSource(args.socket or lt.default_socket_path())
        if not args.no_usbmon:
            state.usb = um.UsbmonCapture()
        if not args.no_log:
            log = JsonlLog(args.log)
            if args.log.exists():
                try:
                    for event in read_jsonl(args.log, RELOAD_EVENTS):
                        event.history = True
                        state.ingest(event)
                except OSError:
                    pass
    if isinstance(source, SocketSource):
        source.poll(clock())
    state.status, state.status_style = source.describe()
    return state, source, log, ports


def pump(state: MonitorState, source, log: Optional[JsonlLog], now: float) -> None:
    """Move new events from the source (and from usbmon) into the state and the log.

    While usbmon is watching the CSB1 it is the one record of that link's bytes, so the tap's copies
    of the same CSB1 lines are dropped; the tap still adds what only it knows (refusals, port
    open/close, link down)."""
    events = source.drain(now)
    usb = state.usb
    if usb is not None:
        watching_before = usb.healthy
        captured = usb.drain(now)
        if watching_before or usb.healthy:
            events = [e for e in events if not (e.link == "csb1" and e.dir in ("tx", "rx"))]
        events += [Event(ts=ts, link="csb1", dir=direction, line=line, prog="usbmon")
                   for ts, direction, line in captured]
        events.sort(key=lambda e: e.ts)
    for event in events:
        state.ingest(event)
        if log is not None:
            log.append(event)
    if log is not None and log.error:
        state.log_error = log.error
    state.status, state.status_style = source.describe()


def run(args, out=None, clock: Callable[[], float] = time.time) -> int:
    if getattr(args, "gui", False):
        from services.pi_services import link_monitor_gui

        return link_monitor_gui.run_gui(args, clock)
    out = out or sys.stdout
    try:
        state, source, log, ports = prepare(args, clock)
    except SetupError as exc:
        print(exc, file=sys.stderr)
        return 1

    interactive = out is sys.stdout and sys.stdout.isatty() and not args.headless
    if interactive and _rich_available():
        renderer = RichRenderer(compact=args.compact)
    else:
        renderer = PlainRenderer(out, compact=args.compact)
        renderer.printed_seq = state.seq     # do not reprint reloaded history in plain mode

    keys = Keys()
    old_handlers = {}
    if threading_is_main():
        for sig in (signal.SIGTERM, signal.SIGHUP):
            try:
                old_handlers[sig] = signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass

    start = time.monotonic()
    next_scan = 0.0
    try:
        if interactive:
            keys.start()
        renderer.start(state)
        while True:
            now_mono = time.monotonic()
            now = clock()
            pump(state, source, log, now)
            if isinstance(source, SocketSource) and now_mono >= next_scan:
                scan_holders(state, ports)
                next_scan = now_mono + HOLDER_SCAN_S
            for ch in keys.read():
                if ch in "qQ":
                    return 0
                if ch in "pP ":
                    state.toggle_pause()
                elif ch in "fF":
                    state.cycle_filter()
            renderer.update(state, now)
            if isinstance(source, ReplaySource) and not interactive and source.finished:
                renderer.update(state, now, force=True)
                return 0
            if args.duration is not None and now_mono - start >= args.duration:
                renderer.update(state, now, force=True)
                return 0
            fds = [fd for fd in (source.fileno(), keys.fd) if fd is not None]
            try:
                select.select(fds, [], [], TICK_S)
            except (OSError, ValueError):
                time.sleep(TICK_S)
    except (KeyboardInterrupt, _Stop):
        return 0
    finally:
        keys.stop()
        try:
            renderer.stop()
        finally:
            source.close()
            if state.usb is not None:
                state.usb.close()
            if log is not None:
                log.close()
            for sig, handler in old_handlers.items():
                try:
                    signal.signal(sig, handler)
                except (ValueError, OSError):
                    pass


def threading_is_main() -> bool:
    import threading

    return threading.current_thread() is threading.main_thread()


def main(argv: Optional[list] = None) -> int:
    args = build_parser().parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
