"""Track-power lamp: what the CSB1 believes about main-track power, as a letter for the Mega.

The CSB1 reports main-track power as ``<p1 MAIN>`` (on) and ``<p0 MAIN>`` (off). A bare ``<p1>`` or
``<p0>`` means the same. Lines for other outputs (``<p1 A>``) are not main-track power and are ignored.
Any other power line, such as an overload ``<p2 MAIN>``, is unknown. Unknown is never shown as on.

The letters are the ones the Mega's lamp understands (firmware/arduino/kitt_mega, and the older mega_io):
  G  track power on, no train known running    (solid green)
  B  track power on, a train known running     (green blinking, 0.5 s on and off)
  R  track power off                           (solid red)
  F  unknown, red flashing                     (the default; nothing heard yet, or the feed has stopped)

A train is known to be running from the moment the lap sees it start until its stop sequence's commands have
been sent (the lamp is told only then, so lamp traffic can never delay a stop command).

Yellow (short) is not produced: no short source is wired, and the CSB1's overload line is unverified.

Nothing here opens a serial port. The Mega's port has one owner, mega_feed (opening the port can reset the
Mega). FeedLamp connects to mega_feed's lamp socket, and only while a supervised lap runs (lap_scheduler
supervised); mega_feed forwards the letters to the Mega. LampTap sits in the lap's transport tap and passes
the CSB1's replies to the belief. Outside a lap nothing drives the lamp, and the end of the lap shows unknown.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import enum
import os
import re
import socket
import threading
import time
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


LAMP_LETTERS = "GBRFYO"   # every letter the Mega's lamp takes; mega_feed forwards nothing else
LAMP_SOCKET_ENV = "KITT_MEGA_LAMP_SOCKET"
LAMP_SOCKET_NAME = "kitt-mega-lamp.sock"
HEARTBEAT_S = 1.0   # the lamp repeats its letter this often; the Mega's watchdog trips after 3 s without one
SEND_TIMEOUT_S = 0.5   # a send to mega_feed that takes longer fails; the sender reconnects


def lamp_socket_path() -> str:
    """Where mega_feed listens for lamp letters. mega_feed and the lap both use this, so they agree."""
    override = os.environ.get(LAMP_SOCKET_ENV)
    if override:
        return override
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return os.path.join(runtime, LAMP_SOCKET_NAME)
    run_user = f"/run/user/{os.getuid()}"
    if os.path.isdir(run_user):
        return os.path.join(run_user, LAMP_SOCKET_NAME)
    return f"/tmp/kitt-mega-lamp-{os.getuid()}.sock"


def connect_feed(path: str) -> socket.socket:
    """Connect to mega_feed's lamp socket. Raises OSError if mega_feed is not running or refuses."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(1.0)
        sock.connect(path)
    except BaseException:
        sock.close()
        raise
    return sock


class FeedLamp:
    """The track-power lamp's link to the Mega, through mega_feed. Held only while a supervised lap runs.

    mega_feed is the only program that opens the Mega's port (opening it can reset the Mega). This class
    connects to mega_feed's lamp socket and sends it letters; mega_feed writes them to the Mega and sends
    the current letter again when the Mega restarts.

    show() and close() never block and never raise: they only note the letter and wake a sender thread,
    so lamp I/O can never delay the lap or its stop sequence. The sender writes each change at once and
    repeats the letter every second, so the Mega's watchdog shows red flashing within 3 s if the lap,
    mega_feed or the Mega stops. If the connection drops, the sender reconnects.
    """

    def __init__(self, path: Optional[str] = None, connect_fn: Callable[[str], socket.socket] = connect_feed,
                 heartbeat_s: float = HEARTBEAT_S) -> None:
        self._path = path or lamp_socket_path()
        self._connect_fn = connect_fn
        self._heartbeat_s = heartbeat_s
        self._letter = "F"   # unknown until the CSB1 says otherwise
        self._wake = threading.Event()
        self._stop = threading.Event()

    @property
    def path(self) -> str:
        return self._path

    def open(self) -> None:
        """Connect to mega_feed and start the sender. Raises OSError if mega_feed is not there."""
        sock = self._connect_fn(self._path)
        sock.settimeout(SEND_TIMEOUT_S)
        self._stop = threading.Event()
        self._wake = threading.Event()
        threading.Thread(target=self._run, args=(sock, self._stop, self._wake), name="power-lamp-sender",
                         daemon=True).start()
        self._wake.set()

    def show(self, letter: str) -> None:
        if len(letter) != 1 or letter not in LAMP_LETTERS:
            return
        self._letter = letter
        self._wake.set()

    def close(self) -> None:
        """Show unknown and disconnect: nothing is reading the CSB1 any more. The sender sends F and closes
        the socket; mega_feed also shows unknown when the connection closes, so a lap that dies without
        calling this still leaves red flashing."""
        self._letter = "F"
        self._stop.set()
        self._wake.set()

    def _run(self, sock: Optional[socket.socket], stop: threading.Event, wake: threading.Event) -> None:
        sent: Optional[str] = None
        sent_at = 0.0
        while True:
            wake.wait(self._heartbeat_s)
            wake.clear()
            stopping = stop.is_set()
            letter = self._letter
            if sock is None and not stopping:
                try:
                    sock = self._connect_fn(self._path)
                    sock.settimeout(SEND_TIMEOUT_S)
                    sent = None
                except OSError:
                    sock = None
            now = time.monotonic()
            if sock is not None and (letter != sent or now - sent_at >= self._heartbeat_s * 0.9 or stopping):
                try:
                    sock.sendall((letter + "\n").encode())
                    sent, sent_at = letter, now
                except OSError:
                    _close_quietly(sock)   # mega_feed went away: reconnect on the next beat
                    sock = None
            if stopping:
                if sock is not None:
                    _close_quietly(sock)
                return


def _close_quietly(sock: socket.socket) -> None:
    try:
        sock.close()
    except OSError:
        pass


class NullLamp:
    """Stands in for FeedLamp when the lamp is not wanted, or its port could not be opened."""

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
    """The lap's callback: True when its train starts, False once its stop sequence's commands have been sent.
    It shows the belief's letter on the lamp. Never raises, so a lamp fault cannot change the lap."""

    def report(running: bool) -> None:
        try:
            belief.set_running(running)
            lamp.show(belief.letter())
        except Exception:
            pass

    return report
