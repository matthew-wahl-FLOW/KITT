"""KITT's MUTE setting: one remembered on/off for the sound of every train, and the request KITT LINK
sends to a running supervised lap.

The setting lives in services/data/mute_state.json. KITT LINK's MUTE button writes it; the supervised
lap reads it (its Mute question starts with the saved answer) and writes back what the person answers.
It is remembered across restarts of KITT LINK, the lap and the CSB1.

KITT LINK never writes to the CSB1, so the button cannot send the mute itself. While a supervised lap
is running, the lap owns the CSB1 port, so KITT LINK asks the lap: it sends one small datagram to the
lap's control socket, and the lap sends the F8 command through its own allowlist. With no lap running,
the setting is only saved; the lap applies it right after it turns track power on.

What a request can say: mute on or mute off. Nothing else is read from the socket. A request that is
not exactly that is dropped.

Socket path: ``$KITT_LAP_CONTROL_SOCKET`` if set, else ``$XDG_RUNTIME_DIR/kitt-lap-control.sock``, else
``/run/user/<uid>/kitt-lap-control.sock`` if that directory exists, else
``/tmp/kitt-lap-control-<uid>.sock``. Only the user who runs the lap can send to it (the runtime
directory is private to that user).

Nothing here opens a serial port or talks to a board. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import json
import os
import pathlib
import socket
import tempfile
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

REPO = pathlib.Path(__file__).resolve().parents[2]
STATE_FILE = REPO / "services" / "data" / "mute_state.json"
SOCKET_ENV = "KITT_LAP_CONTROL_SOCKET"
SOCKET_NAME = "kitt-lap-control.sock"
MAX_REQUEST_BYTES = 512


@dataclass(frozen=True)
class MuteState:
    muted: bool
    by: str = ""                 # who set it last: "KITT LINK", "supervised lap (Matt)", ...
    ts: Optional[float] = None   # Unix time it was set


def read_state(path: pathlib.Path = STATE_FILE) -> Tuple[MuteState, str]:
    """(state, problem). No file yet means sound on and no problem. An unreadable file means sound on
    and a problem to show, so a damaged file never mutes or unmutes anything by surprise silently."""
    path = pathlib.Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return MuteState(False), ""
    except (OSError, ValueError) as exc:
        return MuteState(False), f"cannot read {path.name}: {exc}"
    if not isinstance(data, dict) or not isinstance(data.get("muted"), bool):
        return MuteState(False), f"{path.name}: 'muted' must be true or false"
    ts = data.get("ts")
    return MuteState(data["muted"], str(data.get("by", ""))[:80],
                     float(ts) if isinstance(ts, (int, float)) else None), ""


def write_state(muted: bool, by: str, path: pathlib.Path = STATE_FILE,
                clock: Callable[[], float] = time.time) -> MuteState:
    """Save the setting atomically (a whole new file replaces the old one). Raises OSError."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = MuteState(bool(muted), by[:80], clock())
    fd, tmp = tempfile.mkstemp(prefix=".mute_state.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"muted": state.muted, "by": state.by, "ts": state.ts}, fh)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return state


def control_socket_path() -> str:
    """Where a running supervised lap listens for mute requests. Both sides use this, so they agree."""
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
    return f"/tmp/kitt-lap-control-{uid}.sock"


def encode_request(muted: bool, by: str = "KITT LINK", ts: Optional[float] = None) -> bytes:
    return json.dumps({"mute": bool(muted), "by": by[:80], "ts": time.time() if ts is None else ts}).encode()


def decode_request(data: bytes) -> Optional[bool]:
    """True (mute) or False (sound on) for a valid request; None for anything else."""
    if len(data) > MAX_REQUEST_BYTES:
        return None
    try:
        msg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(msg, dict) or not isinstance(msg.get("mute"), bool):
        return None
    return msg["mute"]


def send_request(muted: bool, by: str = "KITT LINK", path: Optional[str] = None) -> bool:
    """Ask a running supervised lap to mute (True) or unmute (False). Never blocks, never raises.
    True when a lap's socket took the request; False when no lap is listening."""
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    except OSError:
        return False
    try:
        sock.setblocking(False)
        sock.sendto(encode_request(muted, by), path or control_socket_path())
        return True
    except OSError:
        return False
    finally:
        sock.close()


class ControlListener:
    """The lap's side: a non-blocking datagram socket. ``poll()`` returns the newest valid request, or None.

    Opening fails (ControlError) when another lap is already listening, so two laps never both answer the
    button. A socket file left behind by a lap that died is replaced."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or control_socket_path()
        self._sock: Optional[socket.socket] = None

    def open(self) -> None:
        if os.path.exists(self.path):
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            try:
                probe.connect(self.path)
            except (ConnectionRefusedError, FileNotFoundError):
                try:
                    os.unlink(self.path)        # left behind by a lap that ended without closing it
                except FileNotFoundError:
                    pass
            except OSError as exc:
                raise ControlError(f"cannot check {self.path}: {exc}") from exc
            else:
                raise ControlError("another supervised lap is already listening for KITT LINK's MUTE button")
            finally:
                probe.close()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            sock.bind(self.path)
            os.chmod(self.path, 0o600)
            sock.setblocking(False)
        except OSError as exc:
            sock.close()
            raise ControlError(f"cannot listen on {self.path}: {exc}") from exc
        self._sock = sock

    def poll(self) -> Optional[bool]:
        """Newest valid request since the last poll (True mute, False sound on), or None. Never raises."""
        newest = None
        if self._sock is None:
            return None
        for _ in range(64):
            try:
                data = self._sock.recv(MAX_REQUEST_BYTES + 1)
            except BlockingIOError:
                break
            except OSError:
                break
            request = decode_request(data)
            if request is not None:
                newest = request
        return newest

    def close(self) -> None:
        if self._sock is None:
            return
        try:
            self._sock.close()
        finally:
            self._sock = None
            try:
                os.unlink(self.path)
            except OSError:
                pass


class ControlError(Exception):
    """The lap could not listen for the MUTE button. The lap still runs; the button only saves the setting."""
