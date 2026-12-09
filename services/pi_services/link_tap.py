"""Link tap: a copy of every serial line KITT sends or receives, for the KITT Link Monitor.

The serial transports call ``tap.emit(direction, line)`` after each decision is made: a sent line
after its bytes are written, a refused command after it was refused, a received line after it was
framed. The tap sends one small JSON datagram to a Unix datagram socket that the monitor
(services/pi_services/link_monitor.py) may be listening on, and returns.

Rules this module keeps, because it sits beside the code that stops the train:
- ``emit`` never blocks: the socket is non-blocking and nothing waits for the monitor.
- ``emit`` never raises: every ``Exception`` is swallowed (``KeyboardInterrupt`` is not, so Ctrl-C
  still reaches the stop sequence).
- ``emit`` never changes what the transport does. If nobody listens, the datagram is dropped.
- Nothing here opens a serial port or talks to a board.

Datagram fields: ``ts`` (Unix time, float), ``link`` (``csb1`` or ``rfid``), ``dir`` (one of
DIRECTIONS), ``line``, ``note`` (reason or extra text, may be empty), ``pid`` and ``prog``.

Socket path: ``$KITT_LINK_SOCKET`` if set, else ``$XDG_RUNTIME_DIR/kitt-link.sock``, else
``/run/user/<uid>/kitt-link.sock`` if that directory exists, else ``/tmp/kitt-link-<uid>.sock``.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from typing import Callable, Optional

LINKS = ("csb1", "rfid")
DIRECTIONS = ("tx", "rx", "refused", "open", "close", "linkdown")
SOCKET_ENV = "KITT_LINK_SOCKET"
SOCKET_NAME = "kitt-link.sock"
MAX_LINE_CHARS = 400   # keeps every datagram far below the Unix datagram size limit


def default_socket_path() -> str:
    """Where the monitor listens and the tap sends. Both sides use this, so they agree."""
    override = os.environ.get(SOCKET_ENV)
    if override:
        return override
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return os.path.join(runtime, SOCKET_NAME)
    uid = os.getuid()
    run_user = f"/run/user/{uid}"
    if os.path.isdir(run_user):
        return os.path.join(run_user, SOCKET_NAME)
    return f"/tmp/kitt-link-{uid}.sock"


def encode(link: str, direction: str, line: str, note: str = "", *, ts: float, pid: int, prog: str) -> bytes:
    """One datagram. Long lines are cut so a datagram stays small."""
    record = {
        "ts": ts,
        "link": link,
        "dir": direction,
        "line": str(line)[:MAX_LINE_CHARS],
        "note": str(note)[:MAX_LINE_CHARS],
        "pid": pid,
        "prog": prog,
    }
    return json.dumps(record, separators=(",", ":")).encode("utf-8", errors="replace")


class NullTap:
    """The default tap: does nothing."""

    def emit(self, direction: str, line: str = "", note: str = "") -> None:
        return None


NULL_TAP = NullTap()


class LinkTap:
    """Sends one datagram per emit to the monitor socket. Never blocks, never raises."""

    def __init__(self, link: str, path: Optional[str] = None, program: Optional[str] = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._link = link
        self._path = path
        self._program = program
        self._clock = clock
        self._sock: Optional[socket.socket] = None
        self.dropped = 0   # datagrams that could not be delivered (no monitor, buffer full, ...)

    def emit(self, direction: str, line: str = "", note: str = "") -> None:
        try:
            if self._path is None:
                self._path = default_socket_path()
            if self._program is None:
                self._program = os.path.basename(sys.argv[0] or "python") or "python"
            if self._sock is None:
                self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK
                                           | socket.SOCK_CLOEXEC)
            data = encode(self._link, direction, line, note, ts=self._clock(), pid=os.getpid(),
                          prog=self._program)
            self._sock.sendto(data, self._path)
        except Exception:
            try:
                self.dropped += 1
            except Exception:
                pass

    def close(self) -> None:
        try:
            sock, self._sock = self._sock, None
            if sock is not None:
                sock.close()
        except Exception:
            pass


def safe_emit(tap, direction: str, line: str = "", note: str = "") -> None:
    """Call ``tap.emit`` and swallow any ``Exception``. Used by the transports, so even a broken
    tap object cannot change what they do."""
    if tap is None:
        return
    try:
        tap.emit(direction, line, note)
    except Exception:
        pass
