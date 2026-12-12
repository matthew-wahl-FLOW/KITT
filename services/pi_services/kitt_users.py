"""KITT's users, beer orders placed from KITT LINK, total corrections and the admin audit log.

Files (all in services/data, on the Pi only; none of them is in git):

- ``kitt_users.json``: the one user registry. If it does not exist yet, it starts from the web app's
  staff list (webapp/backend/data/staff_roster.json); the file is written on the first change.
- ``orders.db``: the order database of services/orders. An order placed here is recorded with
  ``OrderService.create_order(user_id=<name>, metadata={"beers": n, "source": "KITT LINK", "by": ...})``.
- ``kitt_adjustments.jsonl``: corrections to a user's total, one JSON object per line. An admin edit
  of a total is stored here as a correction; orders are never rewritten.
- ``admin_audit.jsonl``: every admin change (rename, delete, total correction, restore), with who,
  when, and the before and after values. If that line cannot be written, the change is undone and
  the caller is told nothing was changed.
- the web app's leaderboards (webapp/backend/data, read only): ``leaderboard_all_time.json`` and
  ``leaderboard_weekly.json``, written by the web app's POST /leaderboard/record with the real
  number of beers.

Categories (the owner, 2026-12-12): every saved user may have a ``category``: ``member`` (our
organisation), ``guest`` or ``special_guest`` (a client). It is an added field on each user in
kitt_users.json; a user without it (any user saved by an older KITT LINK, a name added while ordering
or from the terminal) is "not set" until an admin picks one. Only an admin sets it, on the Users &
totals tab, behind Edit; it is logged. A member may have an organisation ``email`` (also an added
field, on the Pi only); a user who stops being a member loses it. A special guest's beer orders are
served before everyone else's (beer_orders.py). Names on orders that are not saved users (web app
orders) count as "not set". Older KITT LINK versions ignore both fields and keep them when they save.

Names: spaces are trimmed and collapsed, and two names that differ only in capitals are the same name.
A rename keeps the old name (with the time it stopped being used), so orders recorded under the old
name still count for the same person. A deleted user is hidden from the name box and the leaderboards;
their orders stay in the database and still count in the grand totals.

Totals: beers on KITT LINK orders, plus the web app's beers, plus corrections. An order counts its
``metadata["beers"]``; a cancelled order counts only the beers it delivered before it was cancelled
(``metadata["delivered_beers"]``, written by the beer queue in beer_orders.py), usually none. The web
app's /order does not store how many beers were ordered, so an order without ``metadata["beers"]``
adds no beers: the web app's beers are taken from its leaderboards instead (this week's from
leaderboard_weekly.json, as the web app keeps it). Such orders are counted as web app orders. This
week starts on Monday at 00:00 local time. A correction counts in the week it was made, and a week
total never shows below 0. The leaderboards list every saved user, those with 0 beers too.

Nothing here opens a serial port or talks to a board. Python 3.11 compatible. Standard library only.

Command line (to add users from a terminal on the Pi)::

    python3 -m services.pi_services.kitt_users add "Name"
    python3 -m services.pi_services.kitt_users list
    python3 -m services.pi_services.kitt_users suggest text
    python3 -m services.pi_services.kitt_users category "Name" member|guest|special_guest
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import getpass
import json
import os
import pathlib
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

REPO = pathlib.Path(__file__).resolve().parents[2]
DATA_DIR = REPO / "services" / "data"
WEBAPP_DATA = REPO / "webapp" / "backend" / "data"
STAFF_ROSTER = WEBAPP_DATA / "staff_roster.json"
WEB_ALL_TIME = "leaderboard_all_time.json"
WEB_WEEKLY = "leaderboard_weekly.json"
USERS_FILE = "kitt_users.json"
ADJUSTMENTS_FILE = "kitt_adjustments.jsonl"
AUDIT_FILE = "admin_audit.jsonl"
ORDERS_DB = "orders.db"
SOURCE = "KITT LINK"
MIN_BEERS, MAX_BEERS = 1, 24
MAX_NAME = 60
MAX_REASON = 200
MAX_ADJUST = 1000
SUGGESTIONS = 8
MAX_EMAIL = 254

# People categories (the owner, 2026-12-12). NOT_SET is a user with no category yet.
MEMBER, GUEST, SPECIAL_GUEST, NOT_SET = "member", "guest", "special_guest", ""
CATEGORIES = (MEMBER, GUEST, SPECIAL_GUEST)
CATEGORY_LABELS = {MEMBER: "Our organisation", GUEST: "Guest", SPECIAL_GUEST: "Special guest (client)",
                   NOT_SET: "Not set"}
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s.]+")


class UserError(ValueError):
    """A request that cannot be done; the message is plain English for the screen."""


# --------------------------------------------------------------------------------------------
# Small helpers


def now_local() -> dt.datetime:
    return dt.datetime.now().astimezone()


def aware(when: dt.datetime) -> dt.datetime:
    """A naive time is local time."""
    return when if when.tzinfo is not None else when.astimezone()


def iso(when: dt.datetime) -> str:
    return aware(when).isoformat(timespec="seconds")


def parse_time(text: str) -> dt.datetime:
    """An ISO time; a naive one is UTC (that is how the order database stores times)."""
    when = dt.datetime.fromisoformat(str(text))
    return when if when.tzinfo is not None else when.replace(tzinfo=dt.timezone.utc)


def week_start(now: dt.datetime) -> dt.datetime:
    """Monday 00:00 local time of the week that contains ``now``."""
    local = aware(now).astimezone()
    monday = local.date() - dt.timedelta(days=local.weekday())
    return dt.datetime(monday.year, monday.month, monday.day).astimezone()


def normalize_name(text: object) -> str:
    """Trim and collapse spaces; refuse an empty, too long or unprintable name."""
    name = " ".join(str(text if text is not None else "").split())
    if not name:
        raise UserError("Type a name.")
    if len(name) > MAX_NAME:
        raise UserError(f"A name can be at most {MAX_NAME} characters.")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise UserError("A name cannot contain control characters.")
    return name


def key(name: str) -> str:
    return " ".join(str(name).split()).casefold()


def _tidy(text: object) -> str:
    return " ".join(str(text if text is not None else "").split())


def atomic_write_text(path: pathlib.Path, text: str) -> None:
    """Write the whole file or nothing: a temporary file in the same folder, fsync, then os.replace."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def append_jsonl(path: pathlib.Path, record: dict) -> None:
    """Append one JSON line and fsync it."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def append_jsonl_all(path: pathlib.Path, records: Sequence[dict]) -> None:
    """Append several JSON lines in one write and fsync them. On an error the file is cut back to the
    length it had, so it holds all of the lines or none of them. Raises OSError."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records).encode("utf-8")
    with open(path, "ab", buffering=0) as fh:          # unbuffered: nothing is left to write on close
        start = fh.seek(0, os.SEEK_END)
        try:
            view = memoryview(data)
            while view:
                view = view[fh.write(view) or 0:]
            os.fsync(fh.fileno())
        except OSError:
            try:
                fh.truncate(start)
                os.fsync(fh.fileno())
            except OSError:
                pass
            raise


def read_jsonl(path: pathlib.Path) -> Tuple[List[dict], int]:
    """Records, and how many lines could not be read. A missing file has no records."""
    out, bad = [], 0
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return out, 0
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(record, dict):
            out.append(record)
        else:
            bad += 1
    return out, bad


def audit(data_dir: pathlib.Path, action: str, by: str, before: object, after: object,
          when: Optional[dt.datetime] = None) -> dict:
    """Append one admin change to admin_audit.jsonl and return the record."""
    record = {"ts": iso(when or now_local()), "by": by, "action": action, "before": before, "after": after}
    append_jsonl(pathlib.Path(data_dir) / AUDIT_FILE, record)
    return record


def audit_failed(exc: OSError, undo: Callable[[], None]) -> UserError:
    """Every admin change is logged: when the audit line cannot be written, undo the change and return
    the error to raise. If the undo fails too, the message says the change was made."""
    try:
        undo()
    except OSError as undo_exc:
        return UserError(f"Cannot write the audit log ({exc}), and the change could not be undone "
                         f"({undo_exc}): the change WAS made but is not logged.")
    return UserError(f"Cannot write the audit log ({exc}), so nothing was changed.")


def file_snapshot(path: pathlib.Path) -> Optional[bytes]:
    """The file's bytes, or None if it does not exist (for undoing a change)."""
    try:
        return pathlib.Path(path).read_bytes()
    except FileNotFoundError:
        return None


def put_back(path: pathlib.Path, before: Optional[bytes]) -> None:
    """Undo a change to a file: write back ``before``, or remove the file if it did not exist."""
    path = pathlib.Path(path)
    if before is None:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_name(f".{path.name}.undo-{os.getpid()}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(before)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def read_leaderboard(path: pathlib.Path) -> Tuple[List[Tuple[str, int]], str]:
    """A web app leaderboard: (name, beers) highest first, and a problem ("" if none). A missing file
    is an empty board."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], ""
    except (OSError, ValueError) as exc:
        return [], f"{pathlib.Path(path).name}: {exc}"
    rows = []
    for item in data.get("leaderboard", []) if isinstance(data, dict) else []:
        try:
            name, count = str(item["name"]), int(item.get("count", 0))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if name and count > 0:
            rows.append((name, count))
    return sorted(rows, key=lambda r: (-r[1], r[0].lower())), ""


def category_of(user: Optional[dict]) -> str:
    """A saved user's category; NOT_SET when the user has none (or an unknown value, or no user)."""
    value = user.get("category") if isinstance(user, dict) else None
    return value if value in CATEGORIES else NOT_SET


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, CATEGORY_LABELS[NOT_SET])


def check_category(category: object) -> str:
    """A category to save: one of CATEGORIES (or its label, any capitals). Raises UserError."""
    text = _tidy(category).casefold().replace(" ", "_").replace("-", "_")
    for c in CATEGORIES:
        if text in (c, key(CATEGORY_LABELS[c]).replace(" ", "_")):
            return c
    if text in ("client", "special_guest_(client)"):
        return SPECIAL_GUEST
    if text in ("organisation", "organization", "our_organisation", "our_organization"):
        return MEMBER
    raise UserError("The category must be our organisation (member), guest or special guest (client).")


def check_email(text: object) -> str:
    """An organisation email to save ("" clears it). Raises UserError."""
    email = _tidy(text)
    if not email:
        return ""
    if len(email) > MAX_EMAIL or " " in email or not _EMAIL.fullmatch(email):
        raise UserError("That is not an email address (for example pat@example.org).")
    return email


# --------------------------------------------------------------------------------------------
# Orders (read only)


@dataclass(frozen=True)
class OrderLine:
    name: str
    ts: dt.datetime
    beers: Optional[int]      # None: the order does not say (a web app order; its beers are on the web leaderboard)


def read_orders(db_path: pathlib.Path) -> Tuple[List[OrderLine], str]:
    """Orders that count, and a problem ("" if none). A cancelled order counts only the beers it
    delivered before it was cancelled (``metadata["delivered_beers"]``); with none it is left out.
    Opens the database read-only, so reading never creates it. A missing database has no orders."""
    db_path = pathlib.Path(db_path)
    if not db_path.exists():
        return [], ""
    try:
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            rows = conn.execute("SELECT timestamp, user_id, status, metadata FROM orders").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return [], f"{db_path.name}: {exc}"
    out, bad = [], 0
    for ts_raw, user_id, status, metadata_raw in rows:
        try:
            when = parse_time(ts_raw)
            metadata = json.loads(metadata_raw) if metadata_raw else {}
        except (TypeError, ValueError):
            bad += 1
            continue
        if not isinstance(metadata, dict):
            metadata = {}
        if status == "cancelled":
            delivered = metadata.get("delivered_beers")
            if not isinstance(delivered, bool) and isinstance(delivered, int) and delivered >= 1:
                out.append(OrderLine(_tidy(user_id), when, delivered))
            continue
        beers = metadata.get("beers")
        if isinstance(beers, bool) or not isinstance(beers, int) or beers < 1:
            beers = None
        out.append(OrderLine(_tidy(user_id), when, beers))
    return out, (f"{db_path.name}: {bad} order(s) could not be read" if bad else "")


# --------------------------------------------------------------------------------------------
# Totals


@dataclass
class UserTotal:
    name: str
    all_time: int = 0
    week: int = 0
    ordered: int = 0          # beers on orders that say how many (KITT LINK orders), all time
    adjusted: int = 0         # sum of corrections, all time
    orders: int = 0           # orders that say how many beers
    web: int = 0              # beers on the web app's all-time leaderboard
    web_orders: int = 0       # orders that do not say how many beers (web app orders)
    registered: bool = True   # False: a name on orders (for example from the web app) not in the registry
    user_id: str = ""
    category: str = NOT_SET   # member, guest, special_guest, or NOT_SET (an unsaved name is NOT_SET too)
    email: str = ""           # a member's organisation email, if an admin saved one


@dataclass
class Totals:
    rows: List[UserTotal] = field(default_factory=list)   # saved users and unregistered names, not deleted
    all_time: int = 0         # every counted beer, deleted users included
    week: int = 0
    week_start: Optional[dt.datetime] = None
    orders: int = 0           # orders that say how many beers
    ordered: int = 0          # beers on those orders
    web_orders: int = 0       # orders that do not say (web app orders: their beers are in web_all_time)
    web_all_time: int = 0     # beers on the web app's all-time leaderboard
    web_week: int = 0         # beers on the web app's weekly leaderboard
    deleted_all_time: int = 0  # the part of all_time that belongs to deleted users (hidden from the boards)
    adjustments: int = 0
    problems: List[str] = field(default_factory=list)

    @property
    def has_data(self) -> bool:
        return bool(self.orders or self.adjustments or self.web_orders or self.web_all_time or self.web_week)

    def leaderboard(self, which: str = "all_time", category: Optional[str] = None) -> List[Tuple[str, int]]:
        """(name, beers) highest first, for "all_time" or "week". Every saved user is listed, 0 too (the
        owner's live record); a name that is not saved (a web app order) only with beers. ``category``:
        only the people in it (None: everyone)."""
        rows = [(r.name, getattr(r, which)) for r in self.rows
                if (r.registered or getattr(r, which) > 0) and (category is None or r.category == category)]
        return sorted(rows, key=lambda r: (-r[1], r[0].casefold()))

    def by_category(self) -> List[Tuple[str, int, int, int]]:
        """(category, people, beers this week, beers all time) for each category and NOT_SET, in that
        order, over the listed rows (deleted users are not listed; their beers are in deleted_all_time)."""
        out = []
        for c in CATEGORIES + (NOT_SET,):
            rows = [r for r in self.rows if r.category == c]
            out.append((c, sum(1 for r in rows if r.registered), sum(r.week for r in rows),
                        sum(r.all_time for r in rows)))
        return out

    def row(self, name: str) -> Optional[UserTotal]:
        for r in self.rows:
            if key(r.name) == key(name):
                return r
        return None


class _Resolver:
    """Which registry user an order name meant at the time of the order."""

    def __init__(self, users: List[dict]) -> None:
        self.current: Dict[str, dict] = {}
        self.former: Dict[str, List[Tuple[dt.datetime, dict]]] = {}
        for u in users:
            self.current.setdefault(key(u["name"]), u)
            for old in u.get("former_names") or []:
                try:
                    until = parse_time(old["until"])
                except (KeyError, TypeError, ValueError):
                    continue
                self.former.setdefault(key(old["name"]), []).append((until, u))
        for entries in self.former.values():
            entries.sort(key=lambda e: e[0])

    def user(self, name: str, when: dt.datetime) -> Optional[dict]:
        for until, u in self.former.get(key(name), []):
            if when < until:
                return u
        return self.current.get(key(name))


# --------------------------------------------------------------------------------------------
# The registry


class Users:
    """The user registry and everything that changes it. Every change re-reads the file first."""

    def __init__(self, data_dir: pathlib.Path = DATA_DIR, seed_file: pathlib.Path = STAFF_ROSTER,
                 db_path: Optional[pathlib.Path] = None, clock: Optional[Callable[[], dt.datetime]] = None,
                 webapp_data: Optional[pathlib.Path] = None) -> None:
        self.data_dir = pathlib.Path(data_dir)
        self.path = self.data_dir / USERS_FILE
        self.adjustments_path = self.data_dir / ADJUSTMENTS_FILE
        self.audit_path = self.data_dir / AUDIT_FILE
        self.db_path = pathlib.Path(db_path) if db_path is not None else self.data_dir / ORDERS_DB
        self.seed_file = pathlib.Path(seed_file)
        # the web app's data folder (its leaderboards); by default the folder of its staff list
        self.webapp_data = pathlib.Path(webapp_data) if webapp_data is not None else self.seed_file.parent
        self._clock = clock or now_local

    # -- file

    def load(self) -> dict:
        """The registry. If the file does not exist yet, the staff list (not written until a change)."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return self._seeded()
        except (OSError, ValueError) as exc:
            raise UserError(f"Cannot read {self.path.name}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("users"), list):
            raise UserError(f"{self.path.name} is not a user registry.")
        users = [u for u in data["users"] if isinstance(u, dict) and isinstance(u.get("name"), str) and u.get("id")]
        try:
            next_id = int(data.get("next_id", 0))
        except (TypeError, ValueError):
            next_id = 0
        return {"version": 1, "next_id": max(next_id, len(users) + 1), "users": users}

    def _seeded(self) -> dict:
        data = {"version": 1, "next_id": 1, "users": []}
        try:
            staff = json.loads(self.seed_file.read_text(encoding="utf-8")).get("staff", [])
        except (OSError, ValueError, AttributeError):
            staff = []
        when = iso(self._clock())
        seen = set()
        for raw in staff if isinstance(staff, list) else []:
            if not isinstance(raw, str):
                continue
            try:
                name = normalize_name(raw)
            except UserError:
                continue
            if key(name) in seen:
                continue
            seen.add(key(name))
            data["users"].append({"id": f"u{data['next_id']}", "name": name, "added": when,
                                  "added_by": self.seed_file.name, "former_names": [], "deleted": None})
            data["next_id"] += 1
        return data

    def _save(self, data: dict) -> None:
        atomic_write_text(self.path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def _audit(self, action: str, by: str, before: object, after: object) -> None:
        audit(self.data_dir, action, by, before, after, self._clock())

    def _save_audited(self, data: dict, action: str, by: str, before: object, after: object) -> None:
        """Save an admin change and log it. If the log line cannot be written, the file is put back and
        UserError says nothing was changed."""
        old = file_snapshot(self.path)
        self._save(data)
        try:
            self._audit(action, by, before, after)
        except OSError as exc:
            raise audit_failed(exc, lambda: put_back(self.path, old)) from exc

    @staticmethod
    def _active(data: dict) -> List[dict]:
        return [u for u in data["users"] if not u.get("deleted")]

    def _saved_user(self, data: dict, name: str) -> dict:
        user = next((u for u in self._active(data) if key(u["name"]) == key(name)), None)
        if user is None:
            raise UserError(f"{_tidy(name) or 'That name'} is not a saved name.")
        return user

    @staticmethod
    def _need_by(by: str) -> str:
        by = _tidy(by)
        if not by:
            raise UserError("Say who is making the change.")
        return by

    # -- reading

    def names(self) -> List[str]:
        """Saved (not deleted) names, A to Z."""
        return sorted((u["name"] for u in self._active(self.load())), key=str.casefold)

    def find(self, name: str) -> Optional[str]:
        """The saved spelling of ``name`` (capitals and extra spaces ignored), or None. This is the exact
        match checked before a name is added: "pat EXAMPLE" finds "Pat Example"."""
        wanted = key(name)
        if not wanted:
            return None
        for u in self._active(self.load()):
            if key(u["name"]) == wanted:
                return u["name"]
        return None

    def suggest(self, text: str, limit: int = SUGGESTIONS) -> List[str]:
        """Saved names for a name box: names starting with the text, then names with a word starting
        with it, then similar names (difflib) for typing mistakes."""
        wanted = key(text)
        if not wanted:
            return []
        names = self.names()
        out: List[str] = []

        def take(candidates) -> None:
            for n in candidates:
                if n not in out:
                    out.append(n)

        take(n for n in names if key(n).startswith(wanted))
        take(n for n in names if any(w.startswith(wanted) for w in key(n).split()))
        by_key = {key(n): n for n in names}
        take(by_key[k] for k in difflib.get_close_matches(wanted, list(by_key), n=limit, cutoff=0.6))
        take(n for n in names if difflib.get_close_matches(wanted, key(n).split(), n=1, cutoff=0.75))
        return out[:limit]

    # -- changes

    def add(self, name: str, by: str = SOURCE, audited: bool = False, category: str = NOT_SET) -> str:
        """Save a new name, with the capitals as typed (spaces trimmed and collapsed), and return it. A name
        already saved in any capitals is refused, giving its saved spelling. A name that was deleted comes
        back (with its orders and its old category); that is written to the audit log. ``audited``: log a
        new name too (an admin adding it on the Users & totals tab). ``category``: the admin's choice for
        a new name; NOT_SET (the default: a name added while ordering or from the terminal) saves none."""
        name = normalize_name(name)
        by = self._need_by(by)
        category = check_category(category) if category else NOT_SET
        data = self.load()
        for u in data["users"]:
            if key(u["name"]) != key(name):
                continue
            if not u.get("deleted"):
                raise UserError(f"{u['name']} is already saved.")
            u["deleted"] = None
            self._save_audited(data, "undelete", by, {"name": u["name"], "status": "deleted"},
                               {"name": u["name"], "status": "active"})
            return u["name"]
        user = {"id": f"u{data['next_id']}", "name": name, "added": iso(self._clock()),
                "added_by": by, "former_names": [], "deleted": None}
        if category:
            user["category"] = category
        data["users"].append(user)
        data["next_id"] += 1
        if audited:
            self._save_audited(data, "add_user", by, None,
                               {"name": name, **({"category": category} if category else {})})
        else:
            self._save(data)
        return name

    def rename(self, old: str, new: str, by: str) -> str:
        """Admin: change a saved name. Orders recorded under the old name still count for this user."""
        by = self._need_by(by)
        new = normalize_name(new)
        data = self.load()
        user = self._saved_user(data, old)
        if new == user["name"]:
            raise UserError("The new name is the same as the old one.")
        clash = next((u for u in data["users"] if u is not user and key(u["name"]) == key(new)), None)
        if clash is not None:
            state = " (deleted)" if clash.get("deleted") else ""
            raise UserError(f"{clash['name']}{state} already uses that name.")
        before = user["name"]
        if key(before) != key(new):
            user.setdefault("former_names", []).append({"name": before, "until": iso(self._clock())})
        user["name"] = new
        self._save_audited(data, "rename", by, {"name": before}, {"name": new})
        return new

    def delete(self, name: str, by: str) -> None:
        """Admin: hide a user from the name box and the leaderboards. Their orders are kept."""
        by = self._need_by(by)
        data = self.load()
        user = self._saved_user(data, name)
        row = self.totals().row(user["name"])
        before = {"name": user["name"], "status": "active"}
        if row is not None:
            before.update(all_time=row.all_time, week=row.week)
        user["deleted"] = {"ts": iso(self._clock()), "by": by}
        self._save_audited(data, "delete", by, before, {"name": user["name"], "status": "deleted", "orders": "kept"})

    def category(self, name: str) -> str:
        """The category of a saved (not deleted) name; NOT_SET for an unknown name."""
        wanted = key(name)
        return category_of(next((u for u in self._active(self.load()) if key(u["name"]) == wanted), None))

    def email(self, name: str) -> str:
        """A member's organisation email ("" if none, or not a member)."""
        wanted = key(name)
        user = next((u for u in self._active(self.load()) if key(u["name"]) == wanted), None)
        return _tidy(user.get("email")) if category_of(user) == MEMBER else ""

    def set_category(self, name: str, category: str, by: str) -> str:
        """Admin: set a saved user's category; returns it. A user who stops being a member loses their
        organisation email (the audit line keeps what it was)."""
        by = self._need_by(by)
        category = check_category(category)
        data = self.load()
        user = self._saved_user(data, name)
        old = category_of(user)
        if category == old:
            raise UserError(f"{user['name']} is already {category_label(category).lower()}.")
        before = {"name": user["name"], "category": old or "not set"}
        after = {"name": user["name"], "category": category}
        user["category"] = category
        if category != MEMBER and user.get("email"):
            before["email"] = user.pop("email")
            after["email"] = "removed (not a member)"
        self._save_audited(data, "set_category", by, before, after)
        return category

    def set_email(self, name: str, email: str, by: str) -> str:
        """Admin: save (or, with "", remove) a member's organisation email; returns it. Only members."""
        by = self._need_by(by)
        email = check_email(email)
        data = self.load()
        user = self._saved_user(data, name)
        if category_of(user) != MEMBER:
            raise UserError(f"Only a member of our organisation has an organisation email; {user['name']} is "
                            f"{category_label(category_of(user)).lower()}.")
        old = _tidy(user.get("email"))
        if email == old:
            raise UserError("That email is already saved." if email else f"{user['name']} has no email saved.")
        if email:
            user["email"] = email
        else:
            user.pop("email", None)
        self._save_audited(data, "set_email", by, {"name": user["name"], "email": old or "none"},
                           {"name": user["name"], "email": email or "none"})
        return email

    def place_order(self, name: str, beers: int, by: str = SOURCE):
        """Record an order for a saved name through the order service; returns the OrderRecord.
        An unknown name is refused: add it first."""
        canonical = self.find(name)
        if canonical is None:
            raise UserError(f"{_tidy(name) or 'That name'} is not saved yet. Add the name first.")
        if isinstance(beers, bool) or not isinstance(beers, int) or not MIN_BEERS <= beers <= MAX_BEERS:
            raise UserError(f"Beers must be a whole number from {MIN_BEERS} to {MAX_BEERS}.")
        by = self._need_by(by)
        from services.orders.api import OrderService

        return OrderService(db_path=self.db_path).create_order(
            user_id=canonical, metadata={"beers": beers, "source": SOURCE, "by": by})

    def adjust_total(self, name: str, delta: int, reason: str, by: str) -> dict:
        """Admin: correct a user's total by ``delta`` beers. Stored as a correction record, never by
        changing orders. Returns the record."""
        by = self._need_by(by)
        if isinstance(delta, bool) or not isinstance(delta, int) or delta == 0 or abs(delta) > MAX_ADJUST:
            raise UserError(f"The correction must be a whole number from -{MAX_ADJUST} to {MAX_ADJUST}, not 0.")
        reason = _tidy(reason)
        if not reason:
            raise UserError("Give a reason for the correction.")
        if len(reason) > MAX_REASON:
            raise UserError(f"A reason can be at most {MAX_REASON} characters.")
        user = self._saved_user(self.load(), name)
        before = self.totals().row(user["name"]) or UserTotal(user["name"])
        if before.all_time + delta < 0:
            raise UserError(f"That would make the total for {user['name']} less than 0 (it is {before.all_time}).")
        record = {"ts": iso(self._clock()), "user_id": user["id"], "name": user["name"], "delta": delta,
                  "reason": reason, "by": by}
        old = file_snapshot(self.adjustments_path)
        append_jsonl(self.adjustments_path, record)
        after = self.totals().row(user["name"]) or UserTotal(user["name"])
        try:
            self._audit("adjust_total", by,
                        {"name": user["name"], "all_time": before.all_time, "week": before.week},
                        {"name": user["name"], "all_time": after.all_time, "week": after.week,
                         "delta": delta, "reason": reason})
        except OSError as exc:
            raise audit_failed(exc, lambda: put_back(self.adjustments_path, old)) from exc
        return record

    # -- totals

    def totals(self, now: Optional[dt.datetime] = None) -> Totals:
        """Per-user and grand totals: beers on orders plus corrections. Reads only."""
        now = aware(now or self._clock())
        out = Totals(week_start=week_start(now))
        try:
            users = self.load()["users"]
        except UserError as exc:
            users = []
            out.problems.append(str(exc))
        resolver = _Resolver(users)
        rows: Dict[str, UserTotal] = {}
        deleted = set()
        for u in users:
            rows[u["id"]] = UserTotal(u["name"], user_id=u["id"], category=category_of(u),
                                      email=_tidy(u.get("email")) if category_of(u) == MEMBER else "")
            if u.get("deleted"):
                deleted.add(u["id"])

        def row_for(name: str, when: dt.datetime) -> UserTotal:
            user = resolver.user(name, when)
            if user is not None:
                return rows[user["id"]]
            row_key = "?" + key(name)
            if row_key not in rows:
                rows[row_key] = UserTotal(_tidy(name) or "(no name)", registered=False)
            return rows[row_key]

        def count(row: UserTotal, beers: int, when: dt.datetime) -> None:
            row.all_time += beers
            if out.week_start <= when <= now:
                row.week += beers

        orders, problem = read_orders(self.db_path)
        if problem:
            out.problems.append(problem)
        for order in orders:
            row = row_for(order.name, order.ts)
            if order.beers is None:         # a web app order: its beers come from the web leaderboards
                row.web_orders += 1
                out.web_orders += 1
                continue
            row.ordered += order.beers
            row.orders += 1
            out.orders += 1
            out.ordered += order.beers
            count(row, order.beers, order.ts)

        early = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)   # a name on a board: whoever used it first
        for board, weekly in ((WEB_ALL_TIME, False), (WEB_WEEKLY, True)):
            entries, problem = read_leaderboard(self.webapp_data / board)
            if problem:
                out.problems.append(f"web app {problem}")
            for name, beers in entries:
                row = row_for(name, early)
                if weekly:
                    row.week += beers
                    out.web_week += beers
                else:
                    row.web += beers
                    row.all_time += beers
                    out.web_all_time += beers

        records, bad = read_jsonl(self.adjustments_path)
        unreadable = bad
        for rec in records:
            try:
                when = parse_time(rec["ts"])
                delta = rec["delta"]
                if isinstance(delta, bool) or not isinstance(delta, int):
                    raise TypeError("delta")
            except (KeyError, TypeError, ValueError):
                unreadable += 1
                continue
            user_id = rec.get("user_id")
            row = rows[user_id] if isinstance(user_id, str) and user_id in rows else row_for(str(rec.get("name", "")), when)
            row.adjusted += delta
            count(row, delta, when)
            out.adjustments += 1
        if unreadable:
            out.problems.append(f"{ADJUSTMENTS_FILE}: {unreadable} line(s) could not be read")

        for row_key, row in rows.items():
            row.week = max(0, row.week)     # a correction of older beers never shows a negative week
            out.all_time += row.all_time
            out.week += row.week
            if row_key in deleted:
                out.deleted_all_time += row.all_time
        out.rows = sorted((r for k, r in rows.items() if k not in deleted and (r.registered or r.all_time)),
                          key=lambda r: (-r.all_time, r.name.casefold()))
        return out


# --------------------------------------------------------------------------------------------
# Command line


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m services.pi_services.kitt_users",
                                     description="KITT users: add a name, list saved names, or find similar names.")
    parser.add_argument("--data-dir", type=pathlib.Path, default=DATA_DIR,
                        help="folder of kitt_users.json (default: services/data)")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="save a new name")
    add.add_argument("name")
    sub.add_parser("list", help="list saved names")
    suggest = sub.add_parser("suggest", help="saved names that match or look like the text")
    suggest.add_argument("text")
    cat = sub.add_parser("category", help="set a saved user's category (logged to admin_audit.jsonl)")
    cat.add_argument("name")
    cat.add_argument("category", help="member (our organisation), guest or special_guest (client)")
    return parser


def main(argv: Optional[list] = None, out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    args = build_parser().parse_args(argv)
    users = Users(args.data_dir)
    try:
        if args.command == "add":
            name = users.add(args.name, by=f"terminal ({getpass.getuser()})")
            print(f"Saved: {name}", file=out)
        elif args.command == "list":
            names = users.names()
            for name in names:
                print(f"{name}  ({category_label(users.category(name)).lower()})", file=out)
            print(f"{len(names)} saved name(s).", file=out)
        elif args.command == "category":
            saved = users.find(args.name) or args.name
            category = users.set_category(saved, args.category, by=f"terminal ({getpass.getuser()})")
            print(f"{saved}: {category_label(category).lower()}", file=out)
        else:
            matches = users.suggest(args.text)
            for name in matches:
                print(name, file=out)
            if not matches:
                print("No saved name matches.", file=out)
    except UserError as exc:
        print(f"Not done: {exc}", file=err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
