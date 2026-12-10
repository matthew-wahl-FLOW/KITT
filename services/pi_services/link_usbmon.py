"""Passive USB capture of the CSB1 link for the KITT Link Monitor (Linux usbmon).

Whatever program has the CSB1's serial port open (a KITT transport, JMRI, the DCC-EX WebThrottle in
Chromium over Web Serial), its bytes cross the USB cable to the CSB1's CH340 adapter. The kernel's
USB monitor (``usbmon``) hands a copy of every USB transfer to a reader of ``/dev/usbmonN`` (N = bus
number). This module reads those copies and turns the CH340's bulk data back into DCC-EX lines:

- bulk IN, completed: bytes the CSB1 sent to the Pi -> ``rx`` events
- bulk OUT, submitted: bytes a program on the Pi sent to the CSB1 -> ``tx`` events

It never opens ``/dev/tty*`` and never writes anything: ``/dev/usbmonN`` is opened read-only and
non-blocking, and the only other files read are in /sys. Capturing changes nothing on the link; if
this reader falls behind, usbmon drops copies for this reader only.

Setup (once, by the Pi's owner): the ``usbmon`` module loaded and ``/dev/usbmonN`` readable by the
desktop user. See deploy/link-monitor/setup-usbmon.sh and docs/link-monitor.md.

Binary record (Documentation/usb/usbmon.rst, "Raw binary format"): ``read()`` returns one event at
a time, a 48-byte header followed by ``len_cap`` captured data bytes.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import errno
import os
import pathlib
import re
import struct
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

CH340 = ("1a86", "7523")                     # the CSB1's USB serial adapter (QinHeng CH340)
SYS_USB = "/sys/bus/usb/devices"
USBMON_PATH = "/dev/usbmon{bus}"
_USBMON_RE = re.compile(r"^/dev/usbmon\d{1,3}$")

HEADER = struct.Struct("<QcBBBHccqiiII8s")   # 48 bytes, little-endian (the Pi is arm64)
XFER_BULK = 3
DIR_IN = 0x80
READ_SIZE = 65536
MAX_EVENTS_PER_DRAIN = 4000
RESCAN_S = 3.0


class Framer:
    """Splits a byte stream into complete '<...>' lines, as the CSB1 transports do. Bytes before
    '<' are dropped; a run of more than MAX_UNFRAMED bytes without '>' is dropped.

    The CSB1 sometimes starts a message, breaks off, and sends another one inside it, for example
    ``<* T<r 6313>`` or ``<* TRACK A FAULT PIN (100msec ignore) <@ 0 0 "Retry 17 2 Sum=1">``. A '<'
    before the closing '>' therefore starts a new line: the broken-off start is kept as a line of
    its own ending in CUT, and the inner message is read normally."""

    MAX_UNFRAMED = 4096
    CUT = "…"

    def __init__(self) -> None:
        self._buffer = b""

    def feed(self, data: bytes) -> List[str]:
        self._buffer += data
        lines: List[str] = []
        while True:
            start = self._buffer.find(b"<")
            if start < 0:
                self._buffer = b""
                return lines
            self._buffer = self._buffer[start:]
            end = self._buffer.find(b">")
            if end < 0:
                if len(self._buffer) > self.MAX_UNFRAMED:
                    self._buffer = b""
                return lines
            inner = self._buffer.rfind(b"<", 1, end)
            if inner > 0:
                cut = self._buffer[:inner].decode("ascii", errors="replace").rstrip()
                lines.append(cut + self.CUT)
                self._buffer = self._buffer[inner:]
                continue
            raw, self._buffer = self._buffer[:end + 1], self._buffer[end + 1:]
            lines.append(raw.decode("ascii", errors="replace"))


@dataclass(frozen=True)
class Packet:
    kind: str            # "S" submitted, "C" completed, "E" error
    xfer_type: int       # 0 iso, 1 interrupt, 2 control, 3 bulk
    endpoint: int        # with the direction bit (0x80 = IN, device to host)
    devnum: int
    busnum: int
    ts: float
    status: int
    data: bytes


def parse_packet(raw: bytes) -> Optional[Packet]:
    """One usbmon binary record, or None if it is too short or inconsistent."""
    if len(raw) < HEADER.size:
        return None
    (_id, kind, xfer, ep, dev, bus, _setup_flag, _data_flag, sec, usec, status, _length, len_cap,
     _setup) = HEADER.unpack_from(raw)
    data = raw[HEADER.size:HEADER.size + len_cap]
    if len(data) != len_cap:
        return None
    return Packet(kind=kind.decode("ascii", errors="replace"), xfer_type=xfer, endpoint=ep, devnum=dev,
                  busnum=bus, ts=sec + usec / 1e6, status=status, data=data)


def find_device(ids: Tuple[str, str] = CH340, sys_root: str = SYS_USB) -> Optional[Tuple[int, int, str]]:
    """(bus, device address, sysfs name) of the first USB device with these vendor/product IDs."""
    root = pathlib.Path(sys_root)
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return None
    for entry in entries:
        try:
            if (entry / "idVendor").read_text().strip() != ids[0]:
                continue
            if (entry / "idProduct").read_text().strip() != ids[1]:
                continue
            return int((entry / "busnum").read_text()), int((entry / "devnum").read_text()), entry.name
        except (OSError, ValueError):
            continue
    return None


class UsbmonCapture:
    """Reads the CSB1's USB traffic from usbmon. ``drain()`` returns (ts, direction, line) tuples."""

    def __init__(self, ids: Tuple[str, str] = CH340, sys_root: str = SYS_USB, path: str = USBMON_PATH,
                 opener: Optional[Callable[[str], int]] = None,
                 reader: Optional[Callable[[int, int], bytes]] = None) -> None:
        self.ids = ids
        self.sys_root = sys_root
        self.path_template = path
        self._open = opener or _open_readonly
        self._read = reader or os.read
        self.fd: Optional[int] = None
        self.node = ""
        self.device: Optional[Tuple[int, int, str]] = None
        self.error = "not started"
        self.since: Optional[float] = None       # wall-clock time continuous capture began
        self._next_scan = 0.0
        self._rx = Framer()
        self._tx = Framer()

    @property
    def healthy(self) -> bool:
        return self.fd is not None and self.device is not None and not self.error

    def _reset(self, error: str) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None
        self.since = None
        self.error = error
        self._rx, self._tx = Framer(), Framer()

    def _scan(self, now: float) -> None:
        self._next_scan = now + RESCAN_S
        device = find_device(self.ids, self.sys_root)
        if device is None:
            self.device = None
            self._reset(f"CSB1 USB adapter {self.ids[0]}:{self.ids[1]} not plugged in")
            return
        if self.device != device or self.fd is None:
            self._reset("")
            self.device = device
            node = self.path_template.format(bus=device[0])
            self.node = node
            try:
                self.fd = self._open(node)
            except FileNotFoundError:
                self._reset(f"{node} missing: the usbmon module is not loaded (run setup-usbmon.sh)")
                return
            except PermissionError:
                self._reset(f"no permission to read {node} (run setup-usbmon.sh)")
                return
            except OSError as exc:
                self._reset(f"cannot read {node}: {exc.strerror or exc}")
                return
            self.error = ""
            self.since = now

    def drain(self, now: float) -> List[Tuple[float, str, str]]:
        if now >= self._next_scan:
            self._scan(now)
        if self.fd is None or self.device is None:
            return []
        out: List[Tuple[float, str, str]] = []
        bus, dev, _ = self.device
        for _ in range(MAX_EVENTS_PER_DRAIN):
            try:
                raw = self._read(self.fd, READ_SIZE)
            except BlockingIOError:
                break
            except InterruptedError:
                continue
            except OSError as exc:
                if exc.errno == errno.EAGAIN:
                    break
                self._reset(f"usbmon read failed: {exc.strerror or exc}")
                break
            if not raw:
                break
            packet = parse_packet(raw)
            if packet is None or packet.busnum != bus or packet.devnum != dev or packet.xfer_type != XFER_BULK:
                continue
            if not packet.data or (packet.kind == "C" and packet.status != 0):
                continue
            if packet.endpoint & DIR_IN and packet.kind == "C":
                out.extend((packet.ts, "rx", line) for line in self._rx.feed(packet.data))
            elif not packet.endpoint & DIR_IN and packet.kind == "S":
                out.extend((packet.ts, "tx", line) for line in self._tx.feed(packet.data))
        return out

    def describe(self) -> str:
        if self.healthy:
            bus, dev, name = self.device
            return f"usbmon: CSB1 USB {name} (bus {bus} device {dev}) watched"
        return f"usbmon: {self.error}"

    def close(self) -> None:
        self._reset("closed")


def _open_readonly(path: str) -> int:
    """Open a usbmon node read-only. Refuses anything that is not /dev/usbmonN."""
    if not _USBMON_RE.match(path):
        raise PermissionError(f"refusing to open {path}: not a usbmon node")
    return os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
