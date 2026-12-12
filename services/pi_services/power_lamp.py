"""Track-power lamp: what the CSB1 believes about main-track power, as a letter for the Mega.

The CSB1 reports main-track power as ``<p1 MAIN>`` (on) and ``<p0 MAIN>`` (off). A bare ``<p1>`` or
``<p0>`` means the same. Lines for other outputs (``<p1 A>``) are not main-track power and are ignored.
Any other power line, such as an overload ``<p2 MAIN>``, is unknown. Unknown is never shown as on.

The letters are the ones firmware/arduino/mega_io/mega_io.ino understands:
  G  track power on, no train known running    (solid green)
  B  track power on, a train known running     (green blinking, 0.5 s on and off)
  R  track power off                           (solid red)
  F  unknown, red flashing                     (the default; nothing heard yet, or the feed has stopped)

A train is known to be running from the moment the lap sees it start until its stop sequence begins.

Yellow (short) is not produced: no short source is wired, and the CSB1's overload line is unverified.

PowerBelief opens no port. MegaLamp opens the Mega's serial port, and only while a supervised lap runs
(lap_scheduler supervised). LampTap sits in the lap's transport tap and passes the CSB1's replies to the
belief. Outside a lap nothing drives the lamp, and the end of the lap shows unknown.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import enum
import fcntl
import os
import re
import select
import termios
import threading
import tty
from typing import Callable, Optional

POWER_LINE = re.compile(r"^<p([0-9])(?:\s+([^\s>]+))?\s*>$")


class Belief(enum.Enum):
    ON = "on"
    OFF = "off"
    UNKNOWN = "unknown"


LETTER = {Belief.ON: "G", Belief.OFF: "R", Belief.UNKNOWN: "F"}
BLINK_GREEN = "B"   # track on and a train known to be running


def main_track_power(line: str) -> Optional[Belief]:
    """The main-track power that a CSB1 line reports, or None if the line is not a main-track power line.

    A power line that is neither on (1) nor off (0), such as an overload (2), gives Belief.UNKNOWN.
    """
    match = POWER_LINE.match(line.strip())
    if match is None:
        return None
    output = match.group(2)
    if output not in (None, "MAIN"):
        return None
    state = match.group(1)
    if state == "1":
        return Belief.ON
    if state == "0":
        return Belief.OFF
    return Belief.UNKNOWN


class PowerBelief:
    """The last main-track power the CSB1 reported. Starts unknown, and goes back to unknown on reset()."""

    def __init__(self) -> None:
        self.belief = Belief.UNKNOWN
        self.running = False   # a train of this lap is known to be running

    def feed(self, line: str) -> bool:
        """Takes one CSB1 line. Returns True if the belief changed."""
        seen = main_track_power(line)
        if seen is None or seen is self.belief:
            return False
        self.belief = seen
        return True

    def reset(self) -> None:
        self.belief = Belief.UNKNOWN
        self.running = False

    def set_running(self, running: bool) -> None:
        """True while the lap's train is known to be running. It only changes the letter while track power is on."""
        self.running = running

    def letter(self) -> str:
        if self.belief is Belief.ON and self.running:
            return BLINK_GREEN
        return LETTER[self.belief]


MEGA_BAUD = termios.B115200
READY_PREFIX = "READY mega_io"
HEARTBEAT_S = 1.0   # the lamp repeats its letter this often; the Mega's watchdog trips after 3 s without one


def open_mega(path: str) -> int:
    """Open the Mega's port for reading and writing: raw, 115200 baud, with an exclusive lock. Returns the fd.

    Raises OSError if the port is missing, or another program (the link monitor's Mega feed) holds it.
    """
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[4] = attrs[5] = MEGA_BAUD
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except termios.error as exc:
        os.close(fd)
        raise OSError(f"{path} is not a usable serial port: {exc}") from exc
    except BaseException:
        os.close(fd)
        raise
    return fd


class MegaLamp:
    """The track-power lamp's link to the Mega. Held only while a supervised lap runs.

    show() writes a letter only when it differs from the one last written. The Mega restarts when its
    port opens, so the current letter is sent again when its READY line arrives. A reader thread drains
    the Mega's output, because the Mega blocks if nothing reads it. Nothing here raises into the caller,
    so a missing or busy Mega cannot change what the transport does.
    """

    def __init__(self, path: str, open_fn: Callable[[str], int] = open_mega, heartbeat_s: float = HEARTBEAT_S) -> None:
        self._path = path
        self._open_fn = open_fn
        self._heartbeat_s = heartbeat_s
        self._fd: Optional[int] = None
        self._letter = "F"   # unknown until the CSB1 says otherwise
        self._sent: Optional[str] = None
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def open(self) -> None:
        """Open the port and start the reader and the heartbeat. Raises OSError if the port is missing or busy."""
        fd = self._open_fn(self._path)
        stop = threading.Event()
        self._fd = fd
        self._stop = stop
        threading.Thread(target=self._drain, args=(fd, stop), name="power-lamp-drain", daemon=True).start()
        threading.Thread(target=self._beat, args=(stop,), name="power-lamp-beat", daemon=True).start()
        self._write(self._letter)

    def show(self, letter: str) -> None:
        self._letter = letter
        self._write(letter)

    def close(self) -> None:
        """Show unknown and release the port: nothing is reading the CSB1 any more."""
        self._letter = "F"
        self._write("F")
        self._stop.set()
        with self._lock:
            fd, self._fd = self._fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def _write(self, letter: str, force: bool = False) -> None:
        with self._lock:
            fd = self._fd
            if fd is None or (letter == self._sent and not force):
                return
            try:
                os.write(fd, (letter + "\n").encode())
                self._sent = letter
            except OSError:
                pass   # the Mega is gone or busy: nothing new shows, and the lap goes on

    def _beat(self, stop: threading.Event) -> None:
        """Repeat the current letter, so the Mega's watchdog sees the Pi is still there."""
        while not stop.wait(self._heartbeat_s):
            self._write(self._letter, force=True)

    def _drain(self, fd: int, stop: threading.Event) -> None:
        buf = b""
        while not stop.is_set():
            try:
                ready, _, _ = select.select([fd], [], [], 0.2)
                if not ready:
                    continue
                chunk = os.read(fd, 256)
            except BlockingIOError:
                continue
            except (OSError, ValueError):
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if line.strip().decode(errors="replace").startswith(READY_PREFIX):
                    with self._lock:
                        self._sent = None   # the Mega restarted, so its lamps are dark: send the letter again
                    self._write(self._letter)


class NullLamp:
    """Stands in for MegaLamp when the lamp is not wanted, or its port could not be opened."""

    def show(self, letter: str) -> None:
        return None

    def close(self) -> None:
        return None


class LampTap:
    """A transport tap that passes every event on, and drives the lamp from the CSB1's power replies.

    The transport reports each line it reads as "rx". A change in belief is shown on the lamp. Opening
    or closing the CSB1 port, or losing the link, leaves the belief unknown.
    """

    def __init__(self, inner, lamp, belief: Optional[PowerBelief] = None) -> None:
        self._inner = inner
        self._lamp = lamp
        self.belief = belief if belief is not None else PowerBelief()

    def emit(self, direction: str, line: str = "", note: str = "") -> None:
        try:
            self._inner.emit(direction, line, note)
        except Exception:
            pass
        try:
            if direction == "rx":
                if self.belief.feed(line):
                    self._lamp.show(self.belief.letter())
            elif direction in ("open", "linkdown", "close"):
                self.belief.reset()
                self._lamp.show(self.belief.letter())
        except Exception:
            pass


def running_reporter(belief: PowerBelief, lamp) -> Callable[[bool], None]:
    """The lap's callback: True when its train starts, False when its stop sequence begins. It shows the
    belief's letter on the lamp. Never raises, so a lamp fault cannot change the lap."""

    def report(running: bool) -> None:
        try:
            belief.set_running(running)
            lamp.show(belief.letter())
        except Exception:
            pass

    return report
