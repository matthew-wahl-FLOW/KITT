"""Tap-only reader for an Arduino Mega's USB serial port, for the KITT Link Monitor.

It holds the Mega's port, sends every line it reads to the monitor as an "rx" event on the rfid link,
and reports the port opening, closing and failing. It sends nothing to the board and drives nothing.
The monitor reads the lines it needs: ``TAG <id>`` for RFID reads and ``OCC <channel> OCCUPIED|CLEAR``
for block occupancy from firmware/arduino/bd20_occupancy.

Run from the repo root:

    python3 -m services.pi_services.mega_feed [--port /dev/ttyACM0] [--baud 115200] [--socket PATH]

Opening the port can reset the Mega. An exclusive lock stops a second reader of the same port (such as
the lamp controller) from opening it at the same time; this program retries until the port is free.

Standard library only (termios, fcntl, select).
"""

from __future__ import annotations

import argparse
import fcntl
import os
import select
import signal
import sys
import threading
import termios
import tty
from typing import Callable, Optional

from services.pi_services import link_tap as lt

BAUDS = {9600: termios.B9600, 115200: termios.B115200}
MAX_LINE_BYTES = 256  # without a newline for this long, the bytes are not a line: start again
DEFAULT_PORT = "/dev/ttyACM0"
RETRY_S = 2.0


def open_port(path: str, baud: int) -> int:
    """Open a serial port for reading: raw, at ``baud``, with an exclusive lock. Returns the fd."""
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY)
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


def read_lines(fd: int, stop: threading.Event, on_line: Callable[[str], None]) -> None:
    """Call ``on_line`` for each complete line on ``fd`` until ``stop`` is set. A line may arrive in
    pieces. Raises OSError when the port closes (end of file)."""
    pending = b""
    while not stop.is_set():
        ready, _, _ = select.select([fd], [], [], 0.5)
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
        retry_s: float = RETRY_S) -> None:
    """Keep the port open and tapped until ``stop`` is set, reopening it after a failure."""
    while not stop.is_set():
        try:
            fd = open_fn(path, baud)
        except OSError as exc:
            lt.safe_emit(tap, "linkdown", "", f"cannot open {path}: {exc}; retrying")
            stop.wait(retry_s)
            continue
        lt.safe_emit(tap, "open", path, f"{baud} baud")
        try:
            read_lines(fd, stop, lambda line: lt.safe_emit(tap, "rx", line))
        except OSError as exc:
            lt.safe_emit(tap, "linkdown", "", str(exc))
        finally:
            os.close(fd)
            lt.safe_emit(tap, "close", path)
        stop.wait(retry_s)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m services.pi_services.mega_feed",
                                     description="Send an Arduino Mega's serial lines to the KITT Link Monitor.")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"the Mega's serial device (default {DEFAULT_PORT})")
    parser.add_argument("--baud", type=int, default=115200, choices=sorted(BAUDS))
    parser.add_argument("--socket", default=None, help="tap socket path (default: as link_tap.default_socket_path)")
    parser.add_argument("--duration", type=float, help="exit after this many seconds")
    args = parser.parse_args(argv)

    tap = lt.LinkTap("rfid", path=args.socket, program="mega_feed")
    stop = threading.Event()

    def request_stop(signum: int, frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    if args.duration is not None:
        timer = threading.Timer(args.duration, stop.set)
        timer.daemon = True
        timer.start()
    try:
        run(args.port, args.baud, tap, stop)
    finally:
        tap.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
