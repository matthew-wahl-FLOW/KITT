"""Admin mode for KITT LINK: the password check, the session, and the Console tab's commands.

Admin mode is the one privileged state in KITT. It shows the admin-only tabs (Test & routes,
Users & totals, Roster). It is entered only by typing ``admin`` in KITT LINK's Console tab (it was
``sudo`` until 2026-12-12); there is no button, and ``help`` does not list it. ``dev`` is reserved for
developer mode (docs/permission-modes.md), which is not built yet.

The Pi decides who may enter, exactly like the Pi's own ``sudo`` command:
- PAM service "sudo" must accept the password (the user's own Pi password), and
- the user must be in the Pi's "sudo" group (listed member or primary group).
KITT stores no password. The password is held only for the PAM call; it is never logged, printed,
echoed or written anywhere. After 3 wrong passwords the check locks for 60 s (throttle_auth.Gate).

Admin mode turns itself off after IDLE_S (15 min) without activity, on ``exit``/``leave`` in the
Console, or when the GUI's Leave button calls AdminSession.leave(). Every entry, failed attempt,
exit and admin edit is appended to services/data/admin_audit.jsonl (who, when, what; never the
password).

Throttle debug opens only from admin mode (owner, 2026-12-11). With ``token_path`` set, the session
keeps a proof of admin mode for the Throttle window (admin_token.py): a random token whose hash, user
and expiry are written to a 0600 file under $XDG_RUNTIME_DIR on entry, refreshed on activity and
deleted on leaving and on the idle re-lock. ``token()`` gives the token to pass in the Throttle
window's environment; it is never written, logged or shown.

Console output may use a few Markdown-style markers, which the GUI renders (link_admin.console_spans):
``# heading``, ``**bold**``, ```code``` and ``- `` bullets. ``md_escape`` protects data (names) from
being read as markers.

The Console is NOT a shell. It is a small command interpreter: nothing typed in it is passed to the
Pi's shell or to any program. The GUI supplies the data through callbacks (ConsoleData), shows the
lines and acts on the actions the Console returns (ConsoleResult). This module has no GTK.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import difflib
import getpass
import json
import pathlib
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple, Union

from services.pi_services import admin_token as at
from services.pi_services import kitt_users as ku
from services.pi_services import throttle_auth as ta

REPO = pathlib.Path(__file__).resolve().parents[2]
AUDIT = REPO / "services" / "data" / "admin_audit.jsonl"
PAM_SERVICE = "sudo"
ADMIN_GROUP = "sudo"
IDLE_S = 15 * 60
MAX_ORDER_QTY = ku.MAX_BEERS        # 24: the one limit, shared with kitt_users and beer_orders
# An audit record never carries a key containing one of these words, whatever a caller passes.
_SECRET_KEYS = ("password", "passwd", "secret", "token")
TRY_AGAIN = "Sorry, try again."

# Actions the Console returns for the GUI to carry out.
ACTION_PASSWORD = "password"    # show `prompt` and read the next line hidden (no echo, no history)
ACTION_ADMIN_ON = "admin_on"    # show the admin tabs and the banner
ACTION_ADMIN_OFF = "admin_off"  # hide the admin tabs and the banner
ACTION_CLEAR = "clear"          # clear the Console's output


def _group_message(user: str) -> str:
    return f"{user} is not in the Pi's \"{ADMIN_GROUP}\" group, so admin mode is not allowed."


def pi_admin_check(user: str, password: str,
                   pam: Callable[[str, str, str], bool] = ta.pam_check,
                   group: Callable[[str, str], bool] = ta.in_group) -> Tuple[bool, str]:
    """(ok, message): True only if ``user`` is in the "sudo" group AND PAM service "sudo" accepts
    ``password``. The group is checked first, so PAM is not asked for a user who may not enter.
    The password is never stored, logged or put in the message."""
    if not group(user, ADMIN_GROUP):
        return False, _group_message(user)
    try:
        ok = pam(user, password, PAM_SERVICE)
    except OSError as exc:
        return False, f"The password check is not available: {exc}"
    if ok:
        return True, f"Admin mode on for {user}."
    return False, TRY_AGAIN


class AdminSession:
    """Whether admin mode is on, for whom, and when it was last used.

    ``clock`` is monotonic (idle time and lockout); ``wall`` gives the audit's timestamps. ``pam`` and
    ``group`` are injectable so tests never use a real password."""

    def __init__(self, user: Optional[str] = None, audit: Optional[pathlib.Path] = AUDIT,
                 pam: Callable[[str, str, str], bool] = ta.pam_check,
                 group: Callable[[str, str], bool] = ta.in_group,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 token_path: Optional[pathlib.Path] = None) -> None:
        self.user = user or getpass.getuser()
        self.audit_path = audit
        self._pam = pam
        self._group = group
        self.clock = clock
        self._wall = wall
        # The Gate counts wrong passwords and locks after 3 for 60 s. Its check is pi_admin_check, but
        # the group is checked before the Gate is used, so a user outside it never uses up tries.
        self.gate = ta.Gate(check=self._check, clock=clock, user=self.user)
        self._on = False
        self.last_activity = 0.0
        self.since = 0.0
        # Proof of admin mode for the Throttle window (admin_token.py). None: no proof is kept (tests, and
        # snapshots), so throttle debug cannot be opened from this session.
        self.token_path = token_path
        self._token = ""
        self._token_written = 0.0          # clock() when the proof file was last written
        self.token_problem = ""            # why the proof file could not be written, if it could not

    def _check(self, user: str, password: str) -> bool:
        ok, message = pi_admin_check(user, password, self._pam, self._group)
        if not ok and message != TRY_AGAIN:
            raise OSError(message.replace("The password check is not available: ", ""))
        return ok

    def _now(self, now: Optional[float]) -> float:
        return self.clock() if now is None else now

    # -- state ------------------------------------------------------------------------------

    def allowed(self) -> bool:
        """True if this Pi user may enter admin mode at all (member of the "sudo" group)."""
        return bool(self._group(self.user, ADMIN_GROUP))

    def is_admin(self, now: Optional[float] = None) -> bool:
        """True while admin mode is on. Turns it off (and audits it) once IDLE_S has passed."""
        self.check_idle(now)
        return self._on

    def check_idle(self, now: Optional[float] = None) -> bool:
        """True if this call just turned admin mode off for being idle. The GUI calls it on a timer."""
        now = self._now(now)
        if self._on and now - self.last_activity >= IDLE_S:
            self._on = False
            self._drop_token()
            self.audit("admin_off", reason=f"idle {IDLE_S // 60} min")
            return True
        return False

    def remaining_s(self, now: Optional[float] = None) -> float:
        """Seconds left before the idle re-lock (0 when admin mode is off)."""
        now = self._now(now)
        if not self.is_admin(now):
            return 0.0
        return max(0.0, IDLE_S - (now - self.last_activity))

    def touch(self, now: Optional[float] = None) -> None:
        """Record activity: restarts the idle timer while admin mode is on."""
        now = self._now(now)
        if self.is_admin(now):
            self.last_activity = now
            if self._token and now - self._token_written >= at.REFRESH_S:
                self._write_token(now)

    def locked_for(self, now: Optional[float] = None) -> float:
        """Seconds left on the wrong-password lock (0 if not locked)."""
        return max(0.0, self.gate.locked_until - self._now(now))

    # -- entering and leaving ---------------------------------------------------------------

    def unlock(self, password: str, now: Optional[float] = None) -> Tuple[bool, str]:
        """Try ``password``: (ok, message). Needs the "sudo" group and PAM service "sudo"."""
        now = self._now(now)
        if not self.allowed():
            self.audit("admin_refused", reason="not in the sudo group")
            return False, _group_message(self.user)
        was_locked = self.locked_for(now) > 0
        ok, message = self.gate.try_password(password)
        if ok:
            self._on = True
            self.since = self.last_activity = now
            self._make_token(now)
            self.audit("admin_on")
            return True, (f"Admin mode on for {self.user}. It turns off after {IDLE_S // 60} min "
                          "without activity; type exit to leave.")
        if was_locked:
            self.audit("admin_refused", reason="locked after wrong passwords")
        elif message.startswith("The password check is not available"):
            self.audit("admin_refused", reason="password check not available")
        else:
            self.audit("admin_wrong_password", locked=self.locked_for(now) > 0)
            if message.startswith("Wrong password ("):
                message = TRY_AGAIN
        return False, message

    def leave(self, now: Optional[float] = None, reason: str = "left") -> bool:
        """Turn admin mode off (the Leave button, or exit in the Console). True if it was on."""
        if not self._on:
            return False
        self._on = False
        self._drop_token()
        self.audit("admin_off", reason=reason)
        return True

    # -- the proof of admin mode for the Throttle window (admin_token.py) -------------------

    def token(self, now: Optional[float] = None) -> str:
        """The token to hand to a Throttle window opened now, or "" when admin mode is off or no proof file
        is kept. Never write, log or show it."""
        now = self._now(now)
        if not self.is_admin(now) or not self._token:
            return ""
        self.touch(now)                    # opening the Throttle window counts as activity
        self._write_token(now)
        return self._token if not self.token_problem else ""

    def _make_token(self, now: float) -> None:
        self._drop_token()
        if self.token_path is None:
            return
        self._token = at.new_token()
        self._write_token(now)

    def _write_token(self, now: float) -> None:
        if not self._token or self.token_path is None:
            return
        expires = self._wall() + max(0.0, IDLE_S - (now - self.last_activity))
        try:
            at.write(self.token_path, self._token, self.user, expires)
            self.token_problem = ""
        except OSError as exc:
            self.token_problem = f"the admin proof for the Throttle window could not be written: {exc}"
        self._token_written = now

    def _drop_token(self) -> None:
        if self._token:
            at.remove(self.token_path, self._token)
        self._token = ""
        self._token_written = 0.0

    # -- audit ------------------------------------------------------------------------------

    def audit(self, event: str, strict: bool = False, **extra) -> None:
        """Append one line to the admin audit: when, who, the event, and ``extra`` (for admin edits:
        what, before, after). Keys that look like secrets are dropped. A write error is ignored, unless
        ``strict``: then it raises OSError, for a change that must be logged or not done."""
        if self.audit_path is None:
            return
        record = {"ts": dt.datetime.fromtimestamp(self._wall()).isoformat(timespec="seconds"),
                  "user": self.user, "event": event}
        for key, value in extra.items():
            if not any(word in key.lower() for word in _SECRET_KEYS):
                record[key] = value
        try:
            ku.append_jsonl_all(self.audit_path, [json.loads(json.dumps(record, default=str))])
        except OSError:
            if strict:
                raise


# --------------------------------------------------------------------------------------------
# The Console tab


Lines = Union[str, Iterable[str]]


@dataclass
class ConsoleData:
    """Callbacks the GUI supplies. Any may be None: the command then says it is not available.

    status, locos, stats: () -> text (one string or a list of lines).
    users: () -> the saved user names.
    order: (qty, name, new) -> text, or (ok, text) to colour the reply green or red. ``new`` is True when
    the name is to be added as a new user;
    otherwise ``name`` is the saved name, spelled as saved. It is called only once the fridge rules
    allow the order (or the person typed yes to a partial order).
    order_check: (qty) -> None if the order may go ahead, else (kind, allowed, message) from the beer
    queue's fridge rules: kind "partial" (fewer beers free than asked: yes orders them all, what is free
    now and the rest after a restock) or "limited" (nothing free: yes orders ``allowed`` = 1 beer)."""

    status: Optional[Callable[[], Lines]] = None
    locos: Optional[Callable[[], Lines]] = None
    users: Optional[Callable[[], Sequence[str]]] = None
    order: Optional[Callable[[int, str, bool], Union[Lines, Tuple[bool, Lines]]]] = None
    stats: Optional[Callable[[], Lines]] = None
    order_check: Optional[Callable[[int], Optional[Tuple[str, int, str]]]] = None


@dataclass
class ConsoleResult:
    """What the GUI shows and does after one line.

    ``lines``: output to append. ``action``: one of the ACTION_* values, or None. ``prompt``: the
    prompt to show next. ``hidden``: read the next line without echo and keep it out of history.
    ``kind``: KIND_ERROR or KIND_OK colours the lines (red, green); "" leaves them plain."""

    lines: List[str] = field(default_factory=list)
    action: Optional[str] = None
    prompt: str = "kitt> "
    hidden: bool = False
    kind: str = ""


KIND_ERROR, KIND_OK = "error", "ok"


def md_escape(text: str) -> str:
    """``text`` with the Console's Markdown markers escaped, so a name such as ``**Sam**`` shows as typed."""
    out = str(text).replace("\\", "\\\\")
    for char in ("`", "*"):
        out = out.replace(char, "\\" + char)
    if out.startswith(("#", "- ", "> ")):
        out = "\\" + out
    return out


HELP = (
    ("help", "this list"),
    ("status", "what KITT LINK sees now"),
    ("locos", "the locos on the roster"),
    ("users", "the saved names for beer orders"),
    ("order <qty> <name>", "order beer for a name (asks before adding a new name)"),
    ("stats", "order and lap totals"),
    ("whoami", "the Pi user KITT LINK runs as"),
    ("clear", "clear this console"),
)
HELP_ADMIN = (("exit", "leave admin mode (also: leave)"),)


def _as_lines(text: Optional[Lines]) -> List[str]:
    if text is None:
        return []
    if isinstance(text, str):
        return text.splitlines() or [""]
    return [str(line) for line in text]


class Console:
    """A limited command interpreter for KITT LINK's Console tab. Not a shell: it runs no program
    and hands nothing to the Pi's shell. The GUI calls ``feed(line)`` for every line entered and
    ``poll()`` on a timer (idle re-lock)."""

    PROMPT = "kitt> "
    ADMIN_PROMPT = "kitt# "

    def __init__(self, session: AdminSession, data: Optional[ConsoleData] = None) -> None:
        self.session = session
        self.data = data or ConsoleData()
        self.awaiting_password = False
        # What "yes" confirms: ("name", qty, name, True) adds a new name; ("fridge", qty, name, new)
        # accepts the fridge rule's offer (a partial order, or 1 beer when nothing is free).
        self._pending_new: Optional[Tuple[str, int, str, bool]] = None

    # -- helpers ----------------------------------------------------------------------------

    def _now(self, now: Optional[float]) -> float:
        return self.session.clock() if now is None else now

    def prompt(self, now: Optional[float] = None) -> str:
        if self.awaiting_password:
            return self.password_prompt()
        return self.ADMIN_PROMPT if self.session.is_admin(self._now(now)) else self.PROMPT

    def password_prompt(self) -> str:
        """Like the Pi's own sudo prompt; the password is the same (PAM service "sudo")."""
        return f"[admin] password for {self.session.user}: "

    def _result(self, lines: Optional[Lines], now: float, action: Optional[str] = None,
                kind: str = "") -> ConsoleResult:
        return ConsoleResult(_as_lines(lines), action, self.prompt(now), kind=kind)

    def _error(self, lines: Optional[Lines], now: float) -> ConsoleResult:
        return self._result(lines, now, kind=KIND_ERROR)

    def _ask_password(self, lines: Optional[Lines] = None, kind: str = "") -> ConsoleResult:
        self.awaiting_password = True
        return ConsoleResult(_as_lines(lines), ACTION_PASSWORD, self.password_prompt(), hidden=True, kind=kind)

    def poll(self, now: Optional[float] = None) -> Optional[ConsoleResult]:
        """For the GUI's timer: a result with ACTION_ADMIN_OFF if admin mode just timed out."""
        now = self._now(now)
        if self.session.check_idle(now):
            return self._result(f"Admin mode off: no activity for {IDLE_S // 60} min.", now, ACTION_ADMIN_OFF)
        return None

    def cancel_password(self, now: Optional[float] = None) -> ConsoleResult:
        """The user pressed Escape or Ctrl+C at the password prompt."""
        self.awaiting_password = False
        return self._result("Cancelled. Admin mode stays off.", self._now(now))

    # -- input ------------------------------------------------------------------------------

    def feed(self, line: str, now: Optional[float] = None) -> ConsoleResult:
        """Handle one entered line. At the password prompt the line is the password: it goes to the
        check once and is not kept, echoed or logged."""
        now = self._now(now)
        if self.awaiting_password:
            self.awaiting_password = False
            return self._password(line, now)
        timed_out = self.poll(now)
        self.session.touch(now)
        result = self._command(line, now)
        if timed_out is not None:
            # Say so first, then the command's own output, run as a normal user.
            result.lines = timed_out.lines + result.lines
            result.action = result.action or ACTION_ADMIN_OFF
        return result

    def _password(self, password: str, now: float) -> ConsoleResult:
        if password == "":
            return self._result("No password given. Admin mode stays off.", now)
        ok, message = self.session.unlock(password, now)
        if ok:
            return self._result(message, now, ACTION_ADMIN_ON, KIND_OK)
        if message == TRY_AGAIN:
            return self._ask_password(message, KIND_ERROR)    # like the Pi's sudo: ask again until the lock
        return self._error(message, now)

    def _command(self, line: str, now: float) -> ConsoleResult:
        words = line.strip().split()
        if not words:
            return self._result(None, now)
        name, args = words[0].lower(), words[1:]
        if name not in ("yes", "y"):
            self._pending_new = None
        handler = {
            "help": self._help, "?": self._help, "status": self._status, "locos": self._locos,
            "users": self._users, "order": self._order, "stats": self._stats, "clear": self._clear,
            "whoami": self._whoami, "admin": self._admin, "dev": self._dev, "exit": self._exit, "leave": self._exit,
            "yes": self._yes, "y": self._yes,
        }.get(name)
        if handler is None:
            return self._error(f"{md_escape(words[0])}: unknown command. Type `help` for the list.", now)
        return handler(args, now)

    # -- commands ---------------------------------------------------------------------------

    def _help(self, _args: List[str], now: float) -> ConsoleResult:
        rows = list(HELP) + (list(HELP_ADMIN) if self.session.is_admin(now) else [])
        width = max(len(cmd) for cmd, _ in rows)
        lines = ["# Commands"] + [f"- `{cmd}`{' ' * (width - len(cmd))}  {text}" for cmd, text in rows]
        lines.append("This console is **not a shell**: it runs only these commands.")
        return self._result(lines, now)

    def _call(self, callback: Optional[Callable[[], Lines]], what: str, now: float) -> ConsoleResult:
        if callback is None:
            return self._error(f"{what} is not available here.", now)
        try:
            return self._result(callback(), now)
        except Exception as exc:  # a failing data callback must not break the console
            return self._error(f"{what} failed: {md_escape(exc)}", now)

    def _status(self, _args: List[str], now: float) -> ConsoleResult:
        result = self._call(self.data.status, "Status", now)
        if self.session.is_admin(now):
            minutes = self.session.remaining_s(now) / 60
            line = (f"- Admin mode: **on** for {md_escape(self.session.user)}, turns off in {minutes:.0f} min "
                    "without activity.")
        else:
            line = "- Admin mode: off."
        # After the last bullet of the status (before any closing note), or at the end.
        bullets = [i for i, text in enumerate(result.lines) if text.startswith("- ")]
        result.lines.insert(bullets[-1] + 1 if bullets else len(result.lines), line)
        return result

    def _locos(self, _args: List[str], now: float) -> ConsoleResult:
        return self._call(self.data.locos, "The loco list", now)

    def _stats(self, _args: List[str], now: float) -> ConsoleResult:
        return self._call(self.data.stats, "Statistics", now)

    def _saved_names(self) -> List[str]:
        return [str(n) for n in self.data.users()] if self.data.users is not None else []

    def _users(self, _args: List[str], now: float) -> ConsoleResult:
        if self.data.users is None:
            return self._error("The user list is not available here.", now)
        try:
            names = sorted(self._saved_names(), key=str.lower)
        except Exception as exc:
            return self._error(f"The user list failed: {md_escape(exc)}", now)
        if not names:
            return self._result("No saved names yet. Order with a new name to add one.", now)
        title = "1 saved name" if len(names) == 1 else f"{len(names)} saved names"
        return self._result([f"# {title}"] + [f"- {md_escape(n)}" for n in names], now)

    def _order(self, args: List[str], now: float) -> ConsoleResult:
        usage = "Usage: `order <qty> <name>`, for example: `order 2 Sam Lee`"
        if len(args) < 2:
            return self._error(usage, now)
        try:
            qty = int(args[0])
        except ValueError:
            return self._error(f"{md_escape(args[0])} is not a number. {usage}", now)
        if not 1 <= qty <= MAX_ORDER_QTY:
            return self._error(f"The quantity must be 1 to {MAX_ORDER_QTY}.", now)
        if self.data.order is None:
            return self._error("Ordering is not available here.", now)
        name = " ".join(args[1:])
        try:
            saved = self._saved_names()
        except Exception as exc:
            return self._error(f"The user list failed: {md_escape(exc)}", now)
        match = next((n for n in saved if n.casefold() == name.casefold()), None)
        if match is not None:
            return self._after_name(qty, match, False, now)
        by_lower = {n.casefold(): n for n in saved}
        similar = difflib.get_close_matches(name.casefold(), list(by_lower), n=3, cutoff=0.6)
        lines = [f"No saved name \"{md_escape(name)}\"."]
        if similar:
            lines.append("Did you mean: " + ", ".join(md_escape(by_lower[s]) for s in similar) + "?")
        lines.append(f"Type `yes` to add \"{md_escape(name)}\" and order {qty}, or type the order again with a "
                     "saved name.")
        self._pending_new = ("name", qty, name, True)
        return self._result(lines, now)

    def _after_name(self, qty: int, name: str, new: bool, now: float) -> ConsoleResult:
        """The name is settled: apply the beer queue's fridge rules, then place the order."""
        if self.data.order_check is not None:
            try:
                issue = self.data.order_check(qty)
            except Exception as exc:
                return self._error(f"The fridge check failed: {md_escape(exc)}", now)
            if issue is not None:
                kind, allowed, message = issue
                who = md_escape(name)
                if kind == "limited":
                    self._pending_new = ("fridge", int(allowed), name, new)
                    return self._result([md_escape(message),
                                         f"Type `yes` to order {allowed} beer for {who} instead."], now)
                self._pending_new = ("fridge", qty, name, new)
                return self._result([md_escape(message), f"Type `yes` to order all {qty} for {who} that way, "
                                     "or type the order again with fewer beers."], now)
        return self._place(qty, name, new, now)

    def _yes(self, _args: List[str], now: float) -> ConsoleResult:
        if self._pending_new is None:
            return self._result("Nothing to confirm.", now)
        stage, qty, name, new = self._pending_new
        self._pending_new = None
        if stage == "name":
            return self._after_name(qty, name, True, now)
        return self._place(qty, name, new, now)

    def _place(self, qty: int, name: str, new: bool, now: float) -> ConsoleResult:
        try:
            reply = self.data.order(qty, name, new)
        except Exception as exc:
            return self._error(f"The order failed: {md_escape(exc)}", now)
        if isinstance(reply, tuple) and len(reply) == 2 and isinstance(reply[0], bool):
            return self._result(reply[1], now, kind=KIND_OK if reply[0] else KIND_ERROR)
        return self._result(reply, now)

    def _clear(self, _args: List[str], now: float) -> ConsoleResult:
        return self._result(None, now, ACTION_CLEAR)

    def _whoami(self, _args: List[str], now: float) -> ConsoleResult:
        mode = " (admin mode)" if self.session.is_admin(now) else ""
        return self._result(f"{self.session.user}{mode}", now)

    def _dev(self, _args: List[str], now: float) -> ConsoleResult:
        """Developer mode (owner, 2026-12-12: ``dev`` from normal or admin mode). Not built yet."""
        return self._result("Developer mode is not built yet.", now)

    def _admin(self, _args: List[str], now: float) -> ConsoleResult:
        if self.session.is_admin(now):
            return self._result("Admin mode is already on.", now)
        if not self.session.allowed():
            self.session.audit("admin_refused", reason="not in the sudo group")
            return self._error(_group_message(self.session.user), now)
        wait = self.session.locked_for(now)
        if wait > 0:
            return self._error(f"Locked after {ta.MAX_FAILURES} wrong passwords: try again in {wait:.0f} s.", now)
        return self._ask_password()

    def _exit(self, _args: List[str], now: float) -> ConsoleResult:
        if self.session.leave(now, reason="exit typed"):
            return self._result("Admin mode off.", now, ACTION_ADMIN_OFF, KIND_OK)
        return self._result("Admin mode is not on.", now)
