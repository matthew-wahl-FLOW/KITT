"""The one owner of the Arduino Mega's USB serial port: it feeds the Mega's lines to the KITT Link Monitor,
and relays the track-power lamp's letters to the Mega.

Reading: every line the Mega prints goes to the monitor as an "rx" event on the rfid link, and the port
opening, closing and failing are reported. The monitor reads the lines it needs: ``TAG <id>`` for RFID
reads, ``OCC <channel> OCCUPIED|CLEAR`` for block occupancy, ``READY <firmware> ...`` when the Mega starts.
The firmware is firmware/arduino/kitt_mega (all three jobs in one sketch); the single-purpose sketches
(mega_io, bd20_occupancy, rfid_reader_mega) print the same lines.

Writing: the only bytes ever sent to the Mega are the lamp letters G B R F Y O and the question ``?``
(kitt_mega answers it with its READY line). The letters come from one client at a time on a Unix socket
(``power_lamp.lamp_socket_path()``), which is the supervised lap's ``--lamp`` (power_lamp.FeedLamp).
Anything else a client sends is dropped. After the port opens, nothing at all is written until the Mega's
start-up line (READY) has been read, except one ``?`` 3 s later: the Mega's bootloader runs for about a
second after a reset, and a byte arriving then keeps it in the bootloader, so the sketch never starts
(seen on the bench, 2026-12-12: three resets during lamp traffic, three stuck bootloaders).

Recovery: kitt_mega reports every second. If it falls silent for 3 s (for example, it was reset while lamp
letters were flowing and is now stuck in its bootloader), mega_feed holds the lamp letters, drops anything
queued for the Mega, and resets it with a DTR pulse, with nothing else on the line. This Pi has HUPCL off,
so reopening the port would not reset the Mega. The next READY ends the hold. A reset is tried at most 3
times, 10 s apart, until a READY arrives. The lap repeats its letter every second; mega_feed forwards each one,
so the Mega's 3-second watchdog shows red flashing if the lap, this program or the USB link stops. When the
client disconnects, mega_feed sends F (red flashing, unknown) at once. When the Mega restarts (a READY line),
the client's current letter is sent again.

Run from the repo root:

    python3 -m services.pi_services.mega_feed [--port /dev/ttyACM0] [--baud 115200] [--socket PATH]
                                              [--lamp-socket PATH | --no-lamp]

Opening the port can reset the Mega. An exclusive lock stops a second program from opening the same port;
this program retries until the port is free. A second mega_feed also refuses to take over a lamp socket that
a running one is serving.

Standard library only (termios, fcntl, select, socket).
"""

from __future__ import annotations

import argparse
import fcntl
import os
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
from typing import Callable, Optional, Tuple

from services.pi_services import link_tap as lt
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
CLIENT_MAX_BYTES = 64      # a client line longer than this is not a letter: drop the client
SILENT_S = 3.0             # kitt_mega reports every second: this long with no line and it is not running
RESET_RETRY_S = 10.0       # after a DTR reset, wait this long for READY before trying again
RESET_TRIES = 3            # DTR resets without a READY before mega_feed stops trying
REPORTING_FIRMWARE = ("kitt_mega", "mega_io")   # sketches that print a line every second
DTR_LOW_S = 0.2


def pulse_dtr(fd: int) -> None:
    """Reset the Mega cleanly: drop anything queued for it, then pull DTR low briefly. Raises OSError."""
    termios.tcflush(fd, termios.TCOFLUSH)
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


class LampRelay:
    """Lamp letters from the one lamp client to the Mega, written on the port mega_feed holds.

    Never raises into the reader: a failed write is dropped, and the Mega's watchdog shows red flashing.
    """

    def __init__(self, tap, clock: Callable[[], float] = time.monotonic, hello_wait_s: float = HELLO_WAIT_S,
                 pulse_fn: Callable[[int], None] = pulse_dtr) -> None:
        self._tap = tap
        self._clock = clock
        self._hello_wait_s = hello_wait_s
        self._pulse_fn = pulse_fn
        self._last_rx = clock()               # when the Mega last printed a line
        self._resets = 0                      # DTR resets since the last READY
        self._reset_at: Optional[float] = None
        self._gave_up = False
        self._lock = threading.Lock()
        self._fd: Optional[int] = None
        self._letter: Optional[str] = None    # the client's current letter; None with no client
        self._letter_ts = 0.0
        self._tapped: Optional[str] = None    # the letter last shown on the monitor
        self._last_ok: Optional[str] = None   # the Mega's last "OK ..." reply, shown once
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
            self._last_ok = None
            self._tapped = None
            self._refused_for = None
            self._asked = False
            self._last_rx = self._clock()
            self._resets, self._reset_at, self._gave_up = 0, None, False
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
        """Note one line from the Mega. Returns True if it should go to the monitor."""
        with self._lock:
            self._last_rx = self._clock()
        ready = parse_ready(line)
        if ready is not None:
            with self._lock:
                self._resets, self._reset_at, self._gave_up = 0, None, False
                self.firmware = ready
                self._last_ok = None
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
        if line.startswith("OK "):
            with self._lock:
                if line == self._last_ok:
                    return False      # the reply to a heartbeat: shown once, not every second
                self._last_ok = line
        return True

    def tick(self) -> None:
        """Called by the reader at least twice a second. Resets a Mega that has gone silent (see the module
        notes). Never raises."""
        with self._lock:
            fd = self._fd
            if fd is None:
                return
            now = self._clock()
            if self._reset_at is not None:          # a reset was sent and no READY came yet
                if now - self._reset_at < RESET_RETRY_S:
                    return
                if self._resets >= RESET_TRIES:
                    if not self._gave_up:
                        self._gave_up = True
                        lt.safe_emit(self._tap, "linkdown", "",
                                     f"the Mega did not start after {RESET_TRIES} resets: lamp letters stay held; "
                                     "check the Mega, then restart mega_feed")
                    return
            else:
                name = self.firmware[0] if self.firmware else None
                if name not in REPORTING_FIRMWARE or now - self._last_rx < SILENT_S:
                    return
            self.firmware = None                    # from here every lamp letter is held until READY
            self._refused_for = None
            self._cancel_hello()                    # nothing at all may reach the Mega while it restarts
            self._resets += 1
            self._reset_at = now
            tries = self._resets
        lt.safe_emit(self._tap, "linkdown", "",
                     f"the Mega has been silent for {SILENT_S:.0f} s: lamp letters held, resetting it (DTR), "
                     f"try {tries} of {RESET_TRIES}")
        try:
            self._pulse_fn(fd)
        except (OSError, termios.error):
            pass   # the port is failing: the reader reports it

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
               on_tick: Optional[Callable[[], None]] = None) -> None:
    """Call ``on_line`` for each complete line on ``fd`` until ``stop`` is set. A line may arrive in
    pieces. ``on_tick`` is called at least every half second. Raises OSError when the port closes (end of file)."""
    pending = b""
    while not stop.is_set():
        ready, _, _ = select.select([fd], [], [], 0.5)
        if on_tick is not None:
            on_tick()
        if not ready:
            continue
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
    parser.add_argument("--duration", type=float, help="exit after this many seconds")
    args = parser.parse_args(argv)

    tap = lt.LinkTap("rfid", path=args.socket, program="mega_feed")
    stop = threading.Event()
    relay: Optional[LampRelay] = None
    server: Optional[LampServer] = None
    if not args.no_lamp:
        relay = LampRelay(tap)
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
