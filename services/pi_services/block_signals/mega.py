"""Block occupancy from an Arduino Mega over USB serial.

A Mega running firmware/arduino/bd20_occupancy reports each block it watches, one line per report:

    OCC B1 OCCUPIED
    OCC B1 CLEAR

Any other line from the Mega (READY, ERR, ...) is ignored. This module takes those lines, keeps the
latest report for each channel, and treats a channel as unknown when it has no fresh report. A silent
detector is never reported as clear.

Standard library only (Linux termios, fcntl and select).
"""

from __future__ import annotations

import fcntl
import logging
import os
import re
import select
import termios
import threading
import time
import tty
from typing import Callable, Dict, Set, Tuple

LOG = logging.getLogger("kitt.block_signals")

OCC_LINE_RE = re.compile(r"^OCC ([A-Za-z][A-Za-z0-9_-]{0,31}) (OCCUPIED|CLEAR)$")
MAX_LINE_BYTES = 256  # without a newline for this long, the bytes are not a report: start again
MEGA_BAUD = termios.B115200


class SensorUnavailable(Exception):
    """A channel has no fresh report. It is read as unknown, never as clear."""


class MegaOccupancy:
    """The latest report for each channel of one Mega. Thread-safe: the serial thread feeds it and the
    controller reads it."""

    def __init__(self, port: str, stale_after: float = 3.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.port = port
        self._stale_after = stale_after
        self._clock = clock
        self._lock = threading.Lock()
        self._reports: Dict[str, Tuple[bool, float]] = {}  # channel -> (occupied, when it was reported)
        self._problems: Set[str] = set()  # channels currently unknown, so each change is logged once

    def feed(self, line: str) -> bool:
        """Take one line from the Mega. Returns True when it was an OCC report."""
        match = OCC_LINE_RE.match(line.strip())
        if match is None:
            return False
        name, state = match.group(1), match.group(2)
        with self._lock:
            self._reports[name] = (state == "OCCUPIED", self._clock())
        return True

    def condition(self, name: str) -> bool:
        """True when the block is occupied, False when clear. Raises SensorUnavailable when there is no
        report yet, or the last one is older than stale_after seconds."""
        now = self._clock()
        with self._lock:
            report = self._reports.get(name)
            if report is not None and now - report[1] <= self._stale_after:
                if name in self._problems:
                    self._problems.discard(name)
                    LOG.info("reports for %s from %s are back", name, self.port)
                return report[0]
            if report is None:
                problem = f"no report for {name} from {self.port} yet"
            else:
                problem = f"no report for {name} from {self.port} for {now - report[1]:.1f} s"
            if name not in self._problems:
                self._problems.add(name)
                LOG.warning("%s; showing unknown", problem)
        raise SensorUnavailable(problem)

    def channel(self, name: str) -> "MegaChannel":
        return MegaChannel(self, name)


class MegaChannel:
    """One channel of a MegaOccupancy, read like a pin. read() returns the occupancy itself (True means
    occupied), so the sensor is wired with active = "high"."""

    def __init__(self, source: MegaOccupancy, name: str) -> None:
        self._source = source
        self._name = name

    def read(self) -> bool:
        return self._source.condition(self._name)

    def close(self) -> None:
        pass


def open_mega_port(port: str) -> int:
    """Open a Mega's USB serial port for reading: raw, 115200 baud, with an exclusive lock. Returns the
    file descriptor.

    Opening the port can reset the Mega. The lock keeps a second reader (such as the RFID bridge) from
    reading the same port at the same time: the second open fails with BlockingIOError and retries.
    """
    fd = os.open(port, os.O_RDONLY | os.O_NOCTTY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[4] = MEGA_BAUD  # input speed
        attrs[5] = MEGA_BAUD  # output speed
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except BaseException:
        os.close(fd)
        raise
    return fd


class MegaSerialReader:
    """Reads one Mega's serial port in a background thread and feeds each line to its MegaOccupancy.

    If the port cannot be opened (missing, busy or unplugged) it retries every retry_s seconds. Meanwhile
    the channels go unknown, because their reports stop being fresh.
    """

    def __init__(
        self,
        state: MegaOccupancy,
        open_port: Callable[[str], int] = open_mega_port,
        retry_s: float = 2.0,
    ) -> None:
        self._state = state
        self._open_port = open_port
        self._retry_s = retry_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"mega {state.port}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._thread.join(timeout)

    def _run(self) -> None:
        port = self._state.port
        while not self._stop.is_set():
            try:
                fd = self._open_port(port)
            except OSError as exc:
                LOG.warning("cannot open %s: %s; retrying in %.0f s", port, exc, self._retry_s)
                self._stop.wait(self._retry_s)
                continue
            LOG.info("reading block occupancy from %s", port)
            try:
                self._read(fd)
            except OSError as exc:
                LOG.warning("lost %s: %s; retrying in %.0f s", port, exc, self._retry_s)
            finally:
                os.close(fd)
            self._stop.wait(self._retry_s)

    def _read(self, fd: int) -> None:
        pending = b""
        while not self._stop.is_set():
            ready, _, _ = select.select([fd], [], [], 0.5)
            if not ready:
                continue
            chunk = os.read(fd, 256)
            if not chunk:
                raise OSError("port closed (end of file)")
            pending += chunk
            *lines, pending = pending.split(b"\n")
            for raw in lines:
                self._state.feed(raw.decode("ascii", errors="replace").strip())
            if len(pending) > MAX_LINE_BYTES:
                pending = b""
