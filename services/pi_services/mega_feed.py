"""The one owner of the Arduino Mega's USB serial port: it feeds the Mega's lines to the KITT Link Monitor,
and relays the track-power lamp's letters to the Mega.

Reading: every line the Mega prints goes to the monitor as an "rx" event on the rfid link, and the port
opening, closing and failing are reported. The monitor reads the lines it needs: ``TAG <id>`` for RFID
reads, ``OCC <channel> OCCUPIED|CLEAR`` for block occupancy, ``READY <firmware> ...`` when the Mega starts.
The firmware is firmware/arduino/kitt_mega (all three jobs in one sketch); the single-purpose sketches
(mega_io, bd20_occupancy, rfid_reader_mega) print the same lines.

Writing: the only bytes ever sent to the Mega are the lamp letters G B R F Y O, the question ``?``
(kitt_mega answers it with its READY line) and, for kitt_mega 2, the Pi temperature bar's letters a..z
(BarFeed, from pi_temp_bar.BarSource; ``--no-bar`` turns it off) and the block lights' line "L" + 12 digits
(LightsFeed, from block_lights.LightsSource and KITT LINK's occupancy report in ``--data-dir``; ``--no-lights``
turns it off). The lamp letters come from one client at a
time on a Unix socket (``power_lamp.lamp_socket_path()``), which is the supervised lap's ``--lamp``
(power_lamp.FeedLamp). Anything else a client sends is dropped. A feed's command goes out at most once a second,
only right after a line from the Mega, only to firmware whose READY lists that feed ("bar" / "lights"), and
under the same holds as the lamp letters. After the port opens, nothing at all is written until the Mega's
start-up line (READY) has been read, except one ``?`` 3 s later: the Mega's bootloader runs for about a
second after a reset, and a byte arriving then keeps it in the bootloader, so the sketch never starts
(seen on the bench, 2026-12-11: three resets during lamp traffic, three stuck bootloaders).

Recovery: kitt_mega reports every second. After 2 s with no line mega_feed holds the lamp letters, so none
is in flight when it resets the Mega. After 3 s (for example, it was reset while lamp letters were flowing
and is now stuck in its bootloader), it drops anything queued for the Mega and resets it with a DTR pulse,
with nothing else on the line. This Pi has HUPCL off,
so reopening the port would not reset the Mega. The next READY ends the hold. If the Mega talks again after
a reset without a READY (the READY was lost in a half-read line), it is asked ``?`` (2 s after the reset,
then at most every 10 s) rather than reset again. Each reset follows at least 3 s of silence (10 s after a
reset that brought no READY), and there are at most 3 in any 60 s; then mega_feed gives up and says so (again
for each new silence after a READY). Only a READY ends the hold: the older mega_io answers ``?`` with a bare
ERR, which does not. A reset stops counting 60 s after it was sent; a READY and 10 s of normal reporting end a
give-up. The lap repeats its letter every second; mega_feed forwards each one,
so the Mega's 3-second watchdog shows red flashing if the lap, this program or the USB link stops. When the
client disconnects, mega_feed sends F (red flashing, unknown) at once. When the Mega restarts (a READY line),
the client's current letter is sent again.

Run from the repo root:

    python3 -m services.pi_services.mega_feed [--port /dev/ttyACM0] [--baud 115200] [--socket PATH]
                                              [--lamp-socket PATH | --no-lamp]

Opening the port can reset the Mega where HUPCL is on (it is off on KITT's Pi). An exclusive lock stops a second program from opening the same port;
this program retries until the port is free. A second mega_feed also refuses to take over a lamp socket that
a running one is serving.

Standard library only (termios, fcntl, select, socket).
"""

from __future__ import annotations

import argparse
import fcntl
import os
import pathlib
import re
import select
import signal
import socket
import stat
import struct
import sys
import threading
import termios
import time
import tty
from typing import Callable, Optional, Sequence, Tuple

from services.pi_services import link_tap as lt
from services.pi_services import block_lights as bl
from services.pi_services import pi_temp_bar as ptb
from services.pi_services import power_lamp as pl

BAUDS = {9600: termios.B9600, 115200: termios.B115200}
MAX_LINE_BYTES = 256  # without a newline for this long, the bytes are not a line: start again
DEFAULT_PORT = "/dev/ttyACM0"
RETRY_S = 2.0

READY_RE = re.compile(r"^READY\s+(\S+)(?:\s+(\d+)\b)?")
LAMP_FIRMWARE = ("kitt_mega", "mega_io")   # sketches with the track-power lamp
HELLO_QUERY = "?"          # kitt_mega answers with its READY line
HELLO_WAIT_S = 3.0         # no READY this long after opening the port: ask once
FRESH_S = 3 * pl.HEARTBEAT_S   # a client letter older than this is not sent again after a Mega restart
NO_READY = "(no READY yet)"    # why a letter is held: the firmware has not said what it is since the port opened
QUIET = "(quiet)"              # why a letter is held: the Mega has printed nothing for HOLD_S
CLIENT_MAX_BYTES = 64      # a client line longer than this is not a letter: drop the client
FEED_EVERY_S = 1.0         # a feed (the temperature bar) sends at most this often, right after a Mega line
HOLD_S = 2.0               # this long with no line: lamp letters are held, so none is in flight at a reset
SILENT_S = 3.0             # kitt_mega reports every second: this long with no line and it is not running
RESET_RETRY_S = 10.0       # after a DTR reset, wait this long for READY before trying again
RESET_TRIES = 3            # at most this many DTR resets ...
RESET_WINDOW_S = 60.0      # ... in this long; then mega_feed gives up and says so once
STABLE_S = 10.0            # READY and this long of normal reporting clear the reset count
HELLO_AFTER_RESET_S = 2.0  # a Mega talking again after a reset without a READY is asked "?" (after its bootloader)
REPORTING_FIRMWARE = ("kitt_mega", "mega_io")   # sketches that print a line every second
DTR_LOW_S = 0.2


def pulse_dtr(fd: int) -> None:
    """Reset the Mega cleanly: drop anything queued either way, then pull DTR low briefly. Raises OSError."""
    termios.tcflush(fd, termios.TCIOFLUSH)
    bit = struct.pack("I", termios.TIOCM_DTR)
    fcntl.ioctl(fd, termios.TIOCMBIC, bit)
    time.sleep(DTR_LOW_S)
    fcntl.ioctl(fd, termios.TIOCMBIS, bit)


def open_port(path: str, baud: int) -> int:
    """Open a serial port for reading and writing: raw, at ``baud``, with an exclusive lock. Returns the fd."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[4] = attrs[5] = BAUDS[baud]
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except BaseException:
        os.close(fd)
        raise
    return fd


def parse_ready(line: str) -> Optional[Tuple[str, Optional[int]]]:
    """(firmware name, version or None) from a Mega start-up line, or None if it is not one.

    ``READY kitt_mega 1 occ B1:24 ...`` gives ("kitt_mega", 1); ``READY mega_io B1 pin 24 ...`` gives
    ("mega_io", None)."""
    match = READY_RE.match(line.strip())
    if match is None:
        return None
    return match.group(1), int(match.group(2)) if match.group(2) else None


class BarFeed:
    """The Pi temperature bar as mega_feed sees it (docs/pi-temp-bar.md): one letter a..z, worked out by
    pi_temp_bar.BarSource, for firmware whose READY line lists bar pins (kitt_mega 2)."""

    kind = "bar"

    def __init__(self, source: Optional[ptb.BarSource] = None) -> None:
        self.source = source if source is not None else ptb.BarSource()

    def capability(self, ready_line: str):
        """What the firmware offers for this feed (the bar pins), or None if it has no bar."""
        return ptb.parse_bar_pins(ready_line)

    def next_command(self, capability) -> Optional[str]:
        """The command to send now, or None. Never raises."""
        try:
            letter = self.source.next_letter(capability)
        except Exception:
            return None
        return letter if letter in ptb.BAR_LETTERS else None

    def problem(self) -> str:
        """Why the last command shows unknown, or "" (a change of this is shown on the monitor)."""
        return getattr(self.source, "problem", "") or ""

    def describe(self) -> str:
        """A short note for KITT LINK about the last command."""
        problem = getattr(self.source, "problem", "")
        if problem:
            return f"temperature bar unknown: {problem}"
        temp = getattr(self.source, "temp_c", None)
        return f"temperature bar: Pi at {temp:.1f} °C" if temp is not None else "temperature bar"


class LightsFeed:
    """The block occupancy lights as mega_feed sees it (docs/block-lights.md): one line "L" + two digits per
    block, worked out by block_lights.LightsSource from KITT LINK's occupancy report, for firmware whose READY
    line lists "lights" channels (kitt_mega 2)."""

    kind = "lights"
    _COMMAND = re.compile(r"^L[0-3]{2,32}$")

    def __init__(self, source: Optional[bl.LightsSource] = None) -> None:
        self.source = source if source is not None else bl.LightsSource()

    def capability(self, ready_line: str):
        """The light channels the firmware lists, or None if it has no block lights."""
        return bl.parse_light_pins(ready_line)

    def next_command(self, capability) -> Optional[str]:
        """The line to send now (without its line end; mega_feed adds it), or None. Never raises."""
        try:
            line = self.source.next_command(capability)
        except Exception:
            return None
        line = (line or "").strip()
        return line if self._COMMAND.match(line) else None

    def problem(self) -> str:
        return getattr(self.source, "problem", "") or ""

    def describe(self) -> str:
        problem = getattr(self.source, "problem", "")
        return f"block lights unknown: {problem}" if problem else "block lights"


def ok_kind(line: str) -> str:
    """Which command an "OK ..." reply answers, so each kind's repeats are shown once."""
    rest = line[3:]
    for kind in ("bar", "lights"):
        if rest == kind or rest.startswith(kind + " "):
            return kind
    return "lamp"


class LampRelay:
    """Lamp letters from the one lamp client to the Mega, written on the port mega_feed holds.

    Never raises into the reader: a failed write is dropped, and the Mega's watchdog shows red flashing.
    """

    def __init__(self, tap, clock: Callable[[], float] = time.monotonic, hello_wait_s: float = HELLO_WAIT_S,
                 pulse_fn: Callable[[int], None] = pulse_dtr, feeds: Sequence = ()) -> None:
        self._tap = tap
        self._clock = clock
        self._hello_wait_s = hello_wait_s
        self._pulse_fn = pulse_fn
        self._last_rx = clock()               # when the Mega last printed a line
        self._reset_times: list = []          # when each recent DTR reset was sent
        self._reset_at: Optional[float] = None   # the last reset, while no READY has followed it
        self._asked_at: Optional[float] = None   # "?" sent after that reset
        self._ready_at: Optional[float] = None   # the last READY
        self._gave_up = False
        self._note_due = False                # a READY since the give-up note: a fresh silence is said again
        self._quiet = False                   # HOLD_S without a line: lamp letters held
        self._lock = threading.Lock()
        self._fd: Optional[int] = None
        self._letter: Optional[str] = None    # the client's current letter; None with no client
        self._letter_ts = 0.0
        self._tapped: Optional[str] = None    # the letter last shown on the monitor
        self._last_ok: dict = {}              # the Mega's last "OK ..." reply of each kind, shown once
        self._feeds = list(feeds)             # periodic senders (the temperature bar)
        self._caps: dict = {}                 # feed kind -> what the firmware's READY offers it
        self._feed_sent_at: dict = {}         # feed kind -> when it last sent
        self._feed_tapped: dict = {}          # feed kind -> (command, note) last shown on the monitor
        self._refused_for: Optional[str] = None
        self._asked = False                   # "?" sent since the port opened, and no READY yet
        self._generation = 0                  # counts port openings and closings: an old timer cannot match
        self._hello_timer: Optional[threading.Timer] = None
        self.firmware: Optional[Tuple[str, Optional[int]]] = None

    # ---- the port -----------------------------------------------------------------------------
    def port_open(self, fd: int) -> None:
        timer = None
        with self._lock:
            self._cancel_hello()
            self._generation += 1
            self._fd = fd
            self.firmware = None
            self._last_ok = {}
            self._caps, self._feed_sent_at, self._feed_tapped = {}, {}, {}
            self._tapped = None
            self._refused_for = None
            self._asked = False
            self._last_rx = self._clock()
            self._reset_times, self._reset_at, self._asked_at = [], None, None
            self._ready_at, self._gave_up = None, False
            self._note_due, self._quiet = False, False
            # The fd number is reused when the port is reopened, so the timer is tied to this opening.
            timer = threading.Timer(self._hello_wait_s, self._ask_hello, args=(self._generation,))
            timer.daemon = True
            self._hello_timer = timer
        timer.start()

    def port_closed(self) -> None:
        with self._lock:
            self._cancel_hello()
            self._generation += 1
            self._fd = None

    def _cancel_hello(self) -> None:
        """Call with the lock held."""
        if self._hello_timer is not None:
            self._hello_timer.cancel()
            self._hello_timer = None

    def mega_line(self, line: str) -> bool:
        """Note one line from the Mega, then let the feeds send (each at most once a second, and only right
        after a line, so never into a silent Mega). Returns True if the line should go to the monitor."""
        show = self._note_line(line)
        self._run_feeds()
        return show

    def _note_line(self, line: str) -> bool:
        with self._lock:
            self._last_rx = self._clock()
            self._quiet = False
            if self._refused_for == QUIET:
                self._refused_for = None            # the next quiet spell is said again
        ready = parse_ready(line)
        if ready is not None:
            with self._lock:
                # The reset count is not cleared here: only after STABLE_S of normal reporting (tick).
                self._reset_at, self._asked_at, self._ready_at = None, None, self._clock()
                self._note_due = self._gave_up
                self.firmware = ready
                self._last_ok = {}
                self._caps = {feed.kind: feed.capability(line) for feed in self._feeds}
                self._feed_sent_at, self._feed_tapped = {}, {}
                self._tapped = None
                self._refused_for = None
                self._asked = False
                fresh = self._letter is not None and self._clock() - self._letter_ts <= FRESH_S
                letter = self._letter
            if fresh:
                self._write(letter)   # the Mega (re)started with its lamp at red flashing: show the letter now
            return True
        if line == "ERR":
            with self._lock:
                if self._asked:
                    return False      # an older sketch (mega_io) answering "?": not an RFID reader error
        if line.startswith("OK ") and " i2c 0x" not in line:   # an LED board's recovery is news every time
            kind = ok_kind(line)
            with self._lock:
                if line == self._last_ok.get(kind):
                    return False      # the reply to a repeat: shown once, not every second
                self._last_ok[kind] = line
        return True

    # ---- feeds --------------------------------------------------------------------------------
    def _feed_allowed(self, kind: str, generation: int) -> bool:
        """Call with the lock held. A feed may write only what a lamp letter could: the port is the one this
        generation opened, the firmware has said what it is (so not before READY, nor while a silent Mega
        is being reset), the Mega is not quiet, and the firmware offers this feed."""
        return (self._fd is not None and generation == self._generation and self.firmware is not None
                and not self._quiet and self._caps.get(kind) is not None)

    def _run_feeds(self) -> None:
        for feed in self._feeds:
            with self._lock:
                generation = self._generation
                if not self._feed_allowed(feed.kind, generation):
                    continue
                now = self._clock()
                last = self._feed_sent_at.get(feed.kind)
                if last is not None and now - last < FEED_EVERY_S:
                    continue
                self._feed_sent_at[feed.kind] = now
                capability = self._caps[feed.kind]
            command = feed.next_command(capability)   # outside the lock: it may read files
            if command:
                self._write_feed(feed, command, generation)

    def _write_feed(self, feed, command: str, generation: int) -> None:
        try:
            note = feed.describe()
            problem = feed.problem() if hasattr(feed, "problem") else note
        except Exception:
            note, problem = feed.kind, ""
        with self._lock:
            if not self._feed_allowed(feed.kind, generation):
                return
            try:
                os.write(self._fd, (command + "\n").encode("ascii"))
            except (OSError, UnicodeEncodeError):
                return
            # Shown when the command or its problem changes, not every second as the temperature moves.
            show = self._feed_tapped.get(feed.kind) != (command, problem)
            self._feed_tapped[feed.kind] = (command, problem)
        if show:
            lt.safe_emit(self._tap, "tx", command, note)

    def tick(self) -> bool:
        """Called by the reader after it has handled the lines it read, and at least twice a second. Resets a
        Mega that has gone silent (see the module notes). Returns True if it reset the Mega, so the reader drops
        any half-read line. Never raises."""
        ask = False
        note = None
        with self._lock:
            fd = self._fd
            if fd is None:
                return False
            now = self._clock()
            generation = self._generation
            name = self.firmware[0] if self.firmware else None
            silent = now - self._last_rx >= SILENT_S
            if name in REPORTING_FIRMWARE and now - self._last_rx >= HOLD_S:
                self._quiet = True                  # hold lamp letters a second before any reset
            if name in REPORTING_FIRMWARE:
                if not silent:
                    if self._ready_at is not None and now - self._ready_at >= STABLE_S and self._gave_up:
                        # Running normally again: resets may be tried again, but the resets of the last
                        # RESET_WINDOW_S still count (pruned in the reset branch), so the bound holds.
                        self._gave_up, self._note_due = False, False
                    return False
                self.firmware = None                # from here every lamp letter is held until READY
                self._refused_for = None
                self._cancel_hello()                # nothing at all may reach the Mega while it restarts
            elif self._reset_at is None:
                return False                        # no READY since the port opened: not a known sketch
            elif not silent:
                # Talking again after the reset, but no READY was read (it can be lost in a half line): ask.
                if now - self._reset_at < HELLO_AFTER_RESET_S or (
                        self._asked_at is not None and now - self._asked_at < RESET_RETRY_S):
                    return False
                self._asked_at = now
                ask = True
            elif now - self._reset_at < RESET_RETRY_S:
                return False
            if not ask:
                self._reset_times = [t for t in self._reset_times if now - t < RESET_WINDOW_S]
                if self._gave_up or len(self._reset_times) >= RESET_TRIES:
                    # Hold as after a reset, so a Mega that talks again without a READY is still asked "?".
                    if self._reset_at is None:
                        self._reset_at, self._asked_at = now, None
                    if not self._gave_up or self._note_due:
                        self._gave_up, self._note_due = True, False
                        note = (f"the Mega did not keep running after {RESET_TRIES} resets in "
                                f"{RESET_WINDOW_S:.0f} s: lamp letters stay held. With no lap running, press the "
                                "Mega's RESET button or replug its USB cable; mega_feed picks it up when it starts")
                    reset = False
                else:
                    self._reset_times.append(now)
                    self._reset_at, self._asked_at = now, None
                    note = (f"the Mega has been silent for {SILENT_S:.0f} s: lamp letters held, resetting it "
                            f"(DTR), reset {len(self._reset_times)} of at most {RESET_TRIES} in "
                            f"{RESET_WINDOW_S:.0f} s")
                    reset = True
        if ask:
            self._write(HELLO_QUERY, generation)
            return False
        if note is not None:
            lt.safe_emit(self._tap, "linkdown", "", note)
        if not reset:
            return False
        try:
            self._pulse_fn(fd)
        except (OSError, termios.error):
            pass   # the port is failing: the reader reports it
        return True

    # ---- the client ---------------------------------------------------------------------------
    def letter(self, letter: str) -> bool:
        """A letter from the lamp client. Returns False (and sends nothing) if it is not a lamp letter."""
        if len(letter) != 1 or letter not in pl.LAMP_LETTERS:
            return False
        with self._lock:
            self._letter = letter
            self._letter_ts = self._clock()
        self._write(letter)
        return True

    def client_gone(self) -> None:
        """The lamp client disconnected: nothing reads the CSB1 for the lamp now, so show unknown."""
        with self._lock:
            had = self._letter is not None
            self._letter = None
        if had:
            self._write("F")

    # ---- writing ------------------------------------------------------------------------------
    def _write(self, text: str, generation: Optional[int] = None) -> None:
        """Write one command. With ``generation``, only if the port is still the one opened then."""
        with self._lock:
            fd = self._fd
            if fd is None or (generation is not None and generation != self._generation):
                return
            name = self.firmware[0] if self.firmware else None
            if text in pl.LAMP_LETTERS:
                if name is None:
                    # Nothing but "?" before the READY line: a byte during the bootloader's wait can stop the
                    # sketch from starting. The letter is kept and sent when READY arrives (mega_line).
                    if self._refused_for != NO_READY:
                        self._refused_for = NO_READY
                        lt.safe_emit(self._tap, "refused", text, "held until the Mega's start-up line (READY)")
                    return
                if self._quiet:
                    # The Mega has been quiet for HOLD_S: it may be about to be reset. The lap repeats its
                    # letter every second, so the next one goes out once the Mega reports again.
                    if self._refused_for != QUIET:
                        self._refused_for = QUIET
                        lt.safe_emit(self._tap, "refused", text,
                                     f"held: the Mega has been quiet for {HOLD_S:.0f} s")
                    return
                if name not in LAMP_FIRMWARE:
                    if self._refused_for != name:
                        self._refused_for = name
                        lt.safe_emit(self._tap, "refused", text, f"the Mega runs {name}, which has no lamp")
                    return
            try:
                os.write(fd, (text + "\n").encode("ascii"))
            except OSError:
                return   # the port is failing: the reader reports it, and the Mega's watchdog shows unknown
            show = text != self._tapped
            self._tapped = text
            if text == HELLO_QUERY:
                self._asked = True
        if show:
            note = "ask which firmware runs" if text == HELLO_QUERY else "track-power lamp"
            lt.safe_emit(self._tap, "tx", text, note)

    def _ask_hello(self, generation: int) -> None:
        with self._lock:
            ask = self._generation == generation and self.firmware is None
        if ask:
            self._write(HELLO_QUERY, generation)   # checked again under the lock, as it writes


def bind_lamp_socket(path: str) -> socket.socket:
    """Listen for the lamp client on ``path`` (mode 0600). A stale socket file is replaced; a live one
    (another mega_feed) raises OSError."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        mode = None
    if mode is not None:
        if not stat.S_ISSOCK(mode):
            raise OSError(f"{path} exists and is not a socket")
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.settimeout(0.5)
            probe.connect(path)
        except OSError:
            os.unlink(path)   # nobody listening: a socket left by a mega_feed that stopped
        else:
            raise OSError(f"another mega_feed is serving the lamp on {path}")
        finally:
            probe.close()
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        old_umask = os.umask(0o177)
        try:
            listener.bind(path)
        finally:
            os.umask(old_umask)
        os.chmod(path, 0o600)
        listener.listen(2)
    except BaseException:
        listener.close()
        raise
    return listener


class LampServer:
    """Accepts one lamp client at a time on a Unix socket and passes its letters to a LampRelay.

    The client sends one letter per line. A second client while one is connected gets ``BUSY`` and is
    closed. A line that is not a lamp letter is dropped (nothing reaches the Mega).
    """

    def __init__(self, path: str, relay: LampRelay) -> None:
        self.path = path
        self._relay = relay
        self._listener: Optional[socket.socket] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Bind the socket and serve it in a background thread. Raises OSError if it cannot bind."""
        self._listener = bind_lamp_socket(self.path)
        self._thread = threading.Thread(target=self._serve, name="mega-lamp-server", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        if self._listener is not None:
            try:
                self._listener.close()
            except OSError:
                pass
            try:
                os.unlink(self.path)
            except OSError:
                pass

    def _serve(self) -> None:
        listener = self._listener
        client: Optional[socket.socket] = None
        pending = b""
        try:
            while not self._stop.is_set():
                watch = [listener] + ([client] if client is not None else [])
                try:
                    ready, _, _ = select.select(watch, [], [], 0.5)
                except (OSError, ValueError):
                    return
                if listener in ready:
                    try:
                        conn, _ = listener.accept()
                    except OSError:
                        conn = None
                    if conn is not None:
                        if client is None:
                            client, pending = conn, b""
                        else:
                            self._turn_away(conn)
                if client is not None and client in ready:
                    try:
                        chunk = client.recv(256)
                    except OSError:
                        chunk = b""
                    pending += chunk
                    *lines, pending = pending.split(b"\n")
                    for raw in lines:
                        self._relay.letter(raw.decode("ascii", errors="replace").strip())
                    if not chunk or len(pending) > CLIENT_MAX_BYTES:
                        client.close()
                        client = None
                        self._relay.client_gone()
        finally:
            if client is not None:
                client.close()
                self._relay.client_gone()

    @staticmethod
    def _turn_away(conn: socket.socket) -> None:
        try:
            conn.sendall(b"BUSY\n")
        except OSError:
            pass
        conn.close()


def read_lines(fd: int, stop: threading.Event, on_line: Callable[[str], None],
               on_tick: Optional[Callable[[], Optional[bool]]] = None) -> None:
    """Call ``on_line`` for each complete line on ``fd`` until ``stop`` is set. A line may arrive in
    pieces. ``on_tick`` is called after the lines just read have gone to ``on_line``, and at least every half
    second; if it returns True (it reset the board), a half-read line is dropped, so it cannot glue onto the
    board's first line after the reset. Raises OSError when the port closes (end of file)."""
    pending = b""
    while not stop.is_set():
        ready, _, _ = select.select([fd], [], [], 0.5)
        if ready:
            chunk = os.read(fd, 256)
            if not chunk:
                raise OSError("port closed (end of file)")
            pending += chunk
            *lines, pending = pending.split(b"\n")
            for raw in lines:
                line = raw.decode("ascii", errors="replace").strip()
                if line:
                    on_line(line)
            if len(pending) > MAX_LINE_BYTES:
                pending = b""
        if on_tick is not None and on_tick():
            pending = b""


def run(path: str, baud: int, tap, stop: threading.Event, open_fn: Callable[[str, int], int] = open_port,
        retry_s: float = RETRY_S, relay: Optional[LampRelay] = None) -> None:
    """Keep the port open and tapped until ``stop`` is set, reopening it after a failure. With a relay,
    lamp letters are written on the same port."""

    def on_line(line: str) -> None:
        if relay is None or relay.mega_line(line):
            lt.safe_emit(tap, "rx", line)

    while not stop.is_set():
        try:
            fd = open_fn(path, baud)
        except OSError as exc:
            lt.safe_emit(tap, "linkdown", "", f"cannot open {path}: {exc}; retrying")
            stop.wait(retry_s)
            continue
        lt.safe_emit(tap, "open", path, f"{baud} baud")
        if relay is not None:
            relay.port_open(fd)
        try:
            read_lines(fd, stop, on_line, relay.tick if relay is not None else None)
        except OSError as exc:
            lt.safe_emit(tap, "linkdown", "", str(exc))
        finally:
            if relay is not None:
                relay.port_closed()
            os.close(fd)
            lt.safe_emit(tap, "close", path)
        stop.wait(retry_s)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m services.pi_services.mega_feed",
                                     description="Hold the Arduino Mega's port: send its lines to the KITT Link "
                                                 "Monitor and relay the track-power lamp's letters to it.")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"the Mega's serial device (default {DEFAULT_PORT})")
    parser.add_argument("--baud", type=int, default=115200, choices=sorted(BAUDS))
    parser.add_argument("--socket", default=None, help="tap socket path (default: as link_tap.default_socket_path)")
    parser.add_argument("--lamp-socket", default=None,
                        help="where the supervised lap's --lamp connects (default: as power_lamp.lamp_socket_path)")
    parser.add_argument("--no-lamp", action="store_true", help="read only: serve no lamp socket, write nothing")
    parser.add_argument("--no-lights", action="store_true",
                        help="send no block occupancy lights (kitt_mega 2 then shows them as unknown)")
    parser.add_argument("--data-dir", default=str(bl.DATA_DIR),
                        help="KITT LINK's data folder, where it writes the occupancy report the block lights "
                             "follow (default: %(default)s)")
    parser.add_argument("--no-bar", action="store_true",
                        help="send no Pi temperature bar letters (kitt_mega 2 then shows the bar as unknown)")
    parser.add_argument("--duration", type=float, help="exit after this many seconds")
    args = parser.parse_args(argv)

    tap = lt.LinkTap("rfid", path=args.socket, program="mega_feed")
    stop = threading.Event()
    relay: Optional[LampRelay] = None
    server: Optional[LampServer] = None
    if not args.no_lamp:
        feeds = [] if args.no_bar else [BarFeed()]
        if not args.no_lights:
            feeds.append(LightsFeed(bl.LightsSource(data_dir=pathlib.Path(args.data_dir))))
        relay = LampRelay(tap, feeds=feeds)
        server = LampServer(args.lamp_socket or pl.lamp_socket_path(), relay)
        try:
            server.start()
        except OSError as exc:
            # The sensors matter more than the lamp: keep reading the Mega, write nothing to it.
            print(f"mega_feed: lamp socket {server.path} not served ({exc}); running without the lamp",
                  file=sys.stderr)
            lt.safe_emit(tap, "refused", "", f"lamp socket not served: {exc}")
            relay, server = None, None

    def request_stop(signum: int, frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    if args.duration is not None:
        timer = threading.Timer(args.duration, stop.set)
        timer.daemon = True
        timer.start()
    try:
        run(args.port, args.baud, tap, stop, relay=relay)
    finally:
        if server is not None:
            server.close()
        tap.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
