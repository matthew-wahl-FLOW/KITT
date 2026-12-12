"""EX-CSB1 (DCC-EX CommandStation) serial command helpers.

Holds the command formatting, the allowlist, reply framing, reply parsing, and a
SerialTransport built on stdlib termios. Locomotive speed and direction, turnout,
power, and emergency-stop commands are never formatted or allowed here.

SupervisedSerialTransport is a separate subclass for the supervised live lap
(services/pi_services/supervised_lap.py). It allows only an exact list of command strings,
which includes track power on/off and stop commands, and the dispatcher refuses it.

SerialTransport sends nothing and does not open the device unless arm_live=True is
passed explicitly. Opening a USB serial device can reset an Arduino-based board, so the
open is gated as well as the writes. This module never touches hardware at import time.

Both transports take an optional ``tap`` (services/pi_services/link_tap.py) that receives a copy of
every line for the KITT Link Monitor. The tap is called only after each decision is made (a sent
line after its bytes are written, a refused command after the refusal) and through
link_tap.safe_emit, so a missing, slow or broken tap cannot change what the transport does.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import fcntl
import logging
import os
import re
import select
import time
from typing import Callable, List, Optional, Tuple

from services.pi_services.link_tap import safe_emit

ALLOWED_PATTERNS = (
    re.compile(r"^</ START [0-9]{1,5}>$"),  # route or sequence start, no cab argument
    re.compile(r"^<Q>$"),                    # sensor state list and heartbeat probe
    re.compile(r"^<S>$"),                    # defined-sensor list for the startup handshake
    re.compile(r"^<R>$"),                    # read the loco address on the PROG track (prog_reader); added 2026-12-09 at the owner's request
)
SUPPORTED_BAUDS = (9600, 115200)
MAX_UNFRAMED_BYTES = 256

ACTIVE = "ACTIVE"
INACTIVE = "INACTIVE"


class TransportError(Exception):
    """Base error for the command link."""


class LinkDown(TransportError):
    """The port is gone (EOF, EIO, or removed device). Nothing was written if raised from a write."""


class CommandRefused(TransportError):
    """The command is outside the allowlist. Nothing was written."""


class TransportNotArmed(CommandRefused):
    """Live serial access was not requested. Nothing was opened or written."""


def format_start(ex_id: int) -> str:
    """Format a route or sequence start. Route and sequence IDs are 1 to 5 digits."""
    if isinstance(ex_id, bool) or not isinstance(ex_id, int) or not 1 <= ex_id <= 99999:
        raise ValueError("EX-RAIL id must be an integer from 1 to 99999")
    return f"</ START {ex_id}>"


def format_query() -> str:
    return "<Q>"


def format_sensor_list() -> str:
    return "<S>"


def format_read_loco() -> str:
    """Ask the CSB1 which loco is on the programming track. It answers <r cab>, or <r -1>."""
    return "<R>"


def check_allowed(command: str) -> None:
    """Raise CommandRefused unless the whole command matches an allowlist pattern."""
    if not any(pattern.match(command) for pattern in ALLOWED_PATTERNS):
        raise CommandRefused(f"command not allowed: {command!r}")


class ReplyFramer:
    """Splits a byte stream into complete '<...>' replies. Bytes before '<' are dropped."""

    def __init__(self, logger: Optional[logging.Logger] = None) -> None:
        self._buffer = b""
        self._log = logger or logging.getLogger("kitt.dccex_serial")
        self.framing_errors = 0

    def feed(self, data: bytes) -> List[str]:
        self._buffer += data
        replies: List[str] = []
        while True:
            start = self._buffer.find(b"<")
            if start < 0:
                self._buffer = b""
                break
            if start > 0:
                self._buffer = self._buffer[start:]
            end = self._buffer.find(b">")
            if end < 0:
                if len(self._buffer) > MAX_UNFRAMED_BYTES:
                    self.framing_errors += 1
                    self._log.warning("reply framing error: %d bytes without '>'", len(self._buffer))
                    self._buffer = b""
                break
            raw, self._buffer = self._buffer[: end + 1], self._buffer[end + 1 :]
            replies.append(raw.decode("ascii", errors="replace"))
        return replies


def parse_power(reply: str) -> Optional[str]:
    """'<p1>' gives 'ON', '<p0>' gives 'OFF'. Anything else gives None."""
    if reply == "<p1>":
        return "ON"
    if reply == "<p0>":
        return "OFF"
    return None


_SENSOR_EVENT_RE = re.compile(r"^<([Qq]) (\d{1,5})>$")
_SENSOR_LIST_RE = re.compile(r"^<Q (\d{1,5}) (\d{1,5}) ([01])>$")


def parse_sensor_event(reply: str) -> Optional[Tuple[int, str]]:
    """'<Q 40>' gives (40, ACTIVE), '<q 40>' gives (40, INACTIVE). Anything else gives None."""
    match = _SENSOR_EVENT_RE.match(reply)
    if not match:
        return None
    return int(match.group(2)), ACTIVE if match.group(1) == "Q" else INACTIVE


def parse_sensor_list(reply: str) -> Optional[Tuple[int, int, int]]:
    """'<Q 40 40 1>' gives (id, vpin, pullup). The three-token form is not a two-token event."""
    match = _SENSOR_LIST_RE.match(reply)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


_NAMED_VPIN_RE = re.compile(r"^<[Qq] ([0-9]{1,5})(?![0-9])")


def sensor_vpin_named(reply: str) -> Optional[int]:
    """The VPIN a sensor-looking line names, such as 40 in '<Q 40 N/A>'. None if no VPIN can be read."""
    match = _NAMED_VPIN_RE.match(reply)
    return int(match.group(1)) if match else None


class SerialTransport:
    """Command link to the CSB1 over USB serial. Inert unless arm_live=True.

    Implements the CommandTransport protocol from services/pi_services/dispatcher.py.
    Writes are limited to ALLOWED_PATTERNS. Reads use select() with VMIN=0 and VTIME=0.
    """

    def __init__(
        self,
        path: str,
        baud: int = 115200,
        command_timeout_s: float = 5.0,
        *,
        arm_live: bool = False,
        clock: Callable[[], float] = time.monotonic,
        logger: Optional[logging.Logger] = None,
        tap=None,
        exclusive: bool = False,
    ) -> None:
        if baud not in SUPPORTED_BAUDS:
            raise ValueError(f"unsupported baud rate {baud}")
        self._path = path
        self._baud = baud
        self._timeout = command_timeout_s
        self._armed = arm_live
        self._clock = clock
        self._log = logger or logging.getLogger("kitt.dccex_serial")
        self._fd: Optional[int] = None
        self._framer = ReplyFramer(self._log)
        self._pending: List[str] = []
        self._tap = tap
        self._exclusive = exclusive       # TIOCEXCL: other programs' opens fail while this one holds it

    def _emit(self, direction: str, line: str = "", note: str = "") -> None:
        """Copy one event to the link monitor. Never raises, never blocks."""
        safe_emit(self._tap, direction, line, note)

    @property
    def armed(self) -> bool:
        return self._armed

    def fileno(self) -> Optional[int]:
        """The open port's file descriptor, or None. For the supervised drive's guardian, which shares the open
        port (subprocess pass_fds) and never opens it itself."""
        return self._fd

    def open(self) -> None:
        """Open and configure the device. Raises TransportNotArmed unless armed."""
        if not self._armed:
            self._emit("refused", "(open)", "not armed")
            raise TransportNotArmed("serial transport not armed; pass arm_live=True explicitly")
        if self._fd is not None:
            return
        try:
            self._open_device()
        except Exception as exc:
            self._emit("linkdown", "(open)", f"open failed: {exc}")
            raise
        self._emit("open", self._path, f"{self._baud} baud, flock held")

    def _open_device(self) -> None:
        import termios  # Unix only; imported here so the module imports on other platforms

        speeds = {9600: termios.B9600, 115200: termios.B115200}
        fd = os.open(self._path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self._exclusive:
                # flock only stops programs that also flock (KITT's). A browser's Web Serial does not;
                # exclusive mode makes its open fail with EBUSY instead of sharing the byte stream.
                fcntl.ioctl(fd, termios.TIOCEXCL)
            attrs = termios.tcgetattr(fd)
            attrs[0] = 0  # iflag: raw input
            attrs[1] = 0  # oflag: raw output
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag: 8N1
            attrs[3] = 0  # lflag: non-canonical, no echo
            attrs[4] = speeds[self._baud]
            attrs[5] = speeds[self._baud]
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIFLUSH)
        except termios.error as exc:
            os.close(fd)
            raise TransportError(f"{self._path} is not a usable serial port: {exc}") from exc
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd

    def _check(self, command: str) -> None:
        check_allowed(command)

    def send_command(self, command: str) -> None:
        """Write one allowlisted command. Raises CommandRefused (nothing written) or LinkDown."""
        try:
            self._check(command)
        except CommandRefused as exc:
            self._emit("refused", command, str(exc))
            raise
        if not self._armed:
            self._emit("refused", command, "not armed; nothing written")
            raise TransportNotArmed("serial transport not armed; nothing written")
        if self._fd is None:
            self._emit("linkdown", command, "port not open; nothing written")
            raise LinkDown("serial port is not open")
        try:
            self._write_all(command)
        except TransportError as exc:
            self._emit("linkdown", command, f"write failed: {exc}")
            raise
        self._emit("tx", command)

    def _write_all(self, command: str) -> None:
        data = command.encode("ascii")
        deadline = self._clock() + self._timeout
        written = 0
        while written < len(data):
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise TransportError(f"write timed out after {written} of {len(data)} bytes")
            _, writable, _ = select.select([], [self._fd], [], remaining)
            if not writable:
                continue
            try:
                written += os.write(self._fd, data[written:])
            except BlockingIOError:
                continue
            except OSError as exc:
                # LinkDown only when no byte left the port. After a partial write the outcome is unknown.
                if written == 0:
                    raise LinkDown(f"write failed before any byte: {exc}") from exc
                raise TransportError(f"write failed after {written} of {len(data)} bytes: {exc}") from exc
        if written != len(data):
            raise TransportError("partial write")

    def read_line(self, timeout: float) -> Optional[str]:
        """Return one complete '<...>' reply, or None if none arrives within timeout. Raises LinkDown on EOF or EIO.

        select() always runs, even when timeout is 0.0, so bytes already waiting on the port are read.
        """
        if self._pending:
            return self._pending.pop(0)
        if self._fd is None:
            raise LinkDown("serial port is not open")
        try:
            return self._read_line(timeout)
        except LinkDown as exc:
            self._emit("linkdown", "", str(exc))
            raise

    def _read_line(self, timeout: float) -> Optional[str]:
        deadline = self._clock() + max(0.0, float(timeout))
        while True:
            remaining = max(0.0, deadline - self._clock())
            readable, _, _ = select.select([self._fd], [], [], remaining)
            if not readable:
                return None
            try:
                chunk = os.read(self._fd, 256)
            except BlockingIOError:
                return None
            except OSError as exc:
                raise LinkDown(f"read failed: {exc}") from exc
            if not chunk:
                raise LinkDown("serial port closed (EOF)")
            replies = self._framer.feed(chunk)
            for reply in replies:
                self._emit("rx", reply)
            self._pending.extend(replies)
            if self._pending:
                return self._pending.pop(0)

    def close(self, unlock: bool = True) -> None:
        """Release the device. Idempotent. ``unlock=False`` closes without LOCK_UN: the flock belongs to the open
        file, so a program still sharing it (the supervised drive's guardian) keeps the lock."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        if unlock:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        finally:
            self._emit("close", self._path)


class SupervisedSerialTransport(SerialTransport):
    """Serial link for a supervised live run with a person watching. Allows only the exact command
    strings it was built with (no patterns). The dispatcher refuses this class, so these commands can
    never be sent by the unattended path.

    exclusive: passed to SerialTransport (TIOCEXCL after the flock). False by default, so the supervised lap
    opens the port exactly as before."""

    def __init__(self, path: str, baud: int = 115200, command_timeout_s: float = 5.0, *,
                 allowed_commands, arm_live: bool = False,
                 clock: Callable[[], float] = time.monotonic, logger: Optional[logging.Logger] = None,
                 tap=None, exclusive: bool = False) -> None:
        super().__init__(path, baud, command_timeout_s, arm_live=arm_live, clock=clock, logger=logger, tap=tap,
                         exclusive=exclusive)
        self._allowed_commands = frozenset(allowed_commands)
        if not self._allowed_commands or not all(isinstance(c, str) for c in self._allowed_commands):
            raise ValueError("allowed_commands must be a non-empty set of command strings")

    def _check(self, command: str) -> None:
        if command not in self._allowed_commands:
            raise CommandRefused(f"command not allowed in a supervised run: {command!r}")
