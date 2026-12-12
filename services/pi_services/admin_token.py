"""Proof of KITT LINK's admin mode for the Throttle window, without a password (owner, 2026-12-11).

Throttle debug opens only from KITT LINK in admin mode: one ``admin`` in the Console covers it, and the
Throttle window then asks only for typed CONFIRM. To prove admin mode to the Throttle window (its own
program), KITT LINK hands it a token:

- On entering admin mode, kitt_admin.AdminSession makes a random token (``secrets``) and writes only
  its SHA-256 hash, the Pi user, KITT LINK's process id and an expiry to ``kitt-admin-token.json`` in
  ``$XDG_RUNTIME_DIR`` (``/run/user/<uid>``: a RAM folder only this user can open). The file is made
  with mode 0600 and replaced atomically. The token itself is never written anywhere.
- Activity in admin mode moves the expiry on (at most every REFRESH_S); leaving admin mode, the
  15 min idle re-lock and KITT LINK closing delete the file.
- When KITT LINK in admin mode opens the Throttle window, it passes the token in the child's
  environment (``KITT_ADMIN_TOKEN``), never on the command line (``ps`` shows command lines to every
  user). The Throttle window takes it out of its environment at once, so nothing it starts inherits it.
- The Throttle window checks the token against the file when debug is chosen and every few seconds
  while it is in debug. It is accepted only if: the file is a regular file owned by this user, readable
  and writable by nobody else; it names this user; it has not expired; the KITT LINK process that wrote
  it is still running; and the token's hash matches. Anything else refuses, with the reason.

Nothing here opens a device or sends anything. No password is ever handled here. Python 3.11
compatible. Standard library only.
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import os
import pathlib
import secrets
import stat
import tempfile
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

ENV = "KITT_ADMIN_TOKEN"          # the child's environment variable that carries the token
FILE_NAME = "kitt-admin-token.json"
REFRESH_S = 30.0                  # activity moves the expiry on at most this often
CHECK_S = 2.0                     # the Throttle window re-checks this often while in debug
VERSION = 1


def default_path() -> Optional[pathlib.Path]:
    """$XDG_RUNTIME_DIR/kitt-admin-token.json, or None when the runtime folder is not set or is not a
    private folder of this user (then no proof can be made, and throttle debug stays greyed)."""
    folder = os.environ.get("XDG_RUNTIME_DIR", "")
    if not folder:
        return None
    path = pathlib.Path(folder)
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    return path / FILE_NAME


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def _pid_running(pid: int) -> bool:
    """True if process ``pid`` exists (read from /proc; no signal is sent)."""
    return pid > 0 and pathlib.Path(f"/proc/{pid}").exists()


@dataclass
class Record:
    digest: str
    user: str
    pid: int
    expires: float


def write(path: pathlib.Path, token: str, user: str, expires: float, pid: Optional[int] = None) -> None:
    """Write the proof file: the token's hash (never the token), the user, KITT LINK's pid and the expiry.
    Made with mode 0600 in the same folder, then moved over the old one, so a reader never sees half a
    file. Raises OSError when it cannot be written."""
    path = pathlib.Path(path)
    record = {"version": VERSION, "hash": token_hash(token), "user": user,
              "pid": os.getpid() if pid is None else int(pid), "expires": float(expires)}
    fd, temp = tempfile.mkstemp(prefix=".kitt-admin-", suffix=".tmp", dir=str(path.parent))   # mode 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def read(path: pathlib.Path) -> Tuple[Optional[Record], str]:
    """(record, "") or (None, why not). Refuses a file that is not a regular file of this user with mode
    0600 (no access for the group or others)."""
    path = pathlib.Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None, "admin mode is not on in KITT LINK"
    except OSError as exc:
        return None, f"the admin proof cannot be read: {exc.strerror or exc}"
    if not stat.S_ISREG(info.st_mode):
        return None, "the admin proof is not a plain file"
    if info.st_uid != os.getuid():
        return None, "the admin proof belongs to another user"
    if info.st_mode & 0o077:
        return None, "the admin proof can be read by other users, so it is not trusted"
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        record = Record(str(raw["hash"]), str(raw["user"]), int(raw["pid"]), float(raw["expires"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None, "the admin proof is damaged"
    return record, ""


def check(token: str, path: Optional[pathlib.Path], user: Optional[str] = None,
          now: Optional[float] = None, pid_running: Callable[[int], bool] = _pid_running) -> Tuple[bool, str]:
    """(ok, why not): does ``token`` prove KITT LINK is in admin mode for ``user`` now?"""
    if not token:
        return False, "it was not opened from KITT LINK in admin mode"
    if path is None:
        return False, "there is no private runtime folder ($XDG_RUNTIME_DIR) for the admin proof"
    record, why = read(path)
    if record is None:
        return False, why
    user = user or getpass.getuser()
    now = time.time() if now is None else now
    if not hmac.compare_digest(record.digest, token_hash(token)):
        return False, "admin mode in KITT LINK has ended or was entered again (the proof does not match)"
    if record.user != user:
        return False, f"admin mode is on for {record.user}, not {user}"
    if now >= record.expires:
        return False, "admin mode in KITT LINK has timed out"
    if not pid_running(record.pid):
        return False, "KITT LINK is no longer running"
    return True, ""


def remove(path: Optional[pathlib.Path], token: str) -> bool:
    """Delete the proof file if it is ours (its hash matches ``token``). True if it was deleted."""
    if path is None or not token:
        return False
    record, _ = read(path)
    if record is None or not hmac.compare_digest(record.digest, token_hash(token)):
        return False
    try:
        pathlib.Path(path).unlink()
    except OSError:
        return False
    return True


def take_from_environment(environ=None) -> str:
    """The token handed over by KITT LINK, removed from the environment so no program started from here
    inherits it. "" when there is none."""
    environ = os.environ if environ is None else environ
    return environ.pop(ENV, "") or ""


def child_environment(token: str, environ=None) -> dict:
    """A copy of the environment for the Throttle window, with the token added (never on argv)."""
    env = dict(os.environ if environ is None else environ)
    env.pop(ENV, None)
    if token:
        env[ENV] = token
    return env
