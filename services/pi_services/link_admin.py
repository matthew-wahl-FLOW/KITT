"""KITT LINK's tabs, admin mode view rules, and the text for the Console, Users & totals, Roster and
order-beer controls. No GTK here, so all of it can be tested; link_monitor_gui.py draws it.

Admin mode itself (the Pi's sudo check, the 15 min idle re-lock, the Console commands) is in
kitt_admin.py; the users, orders and totals in kitt_users.py; the backups in kitt_backup.py; the
roster, train types and history in link_locos.py.

Tabs: seven are always shown (Monitor to Statistics, and Console). Three are admin tabs, shown only
while admin mode is on: Test & routes, Users & totals and Roster. The number keys count only the
tabs that are shown. ``--tab`` may open on an admin tab only for an off-screen test snapshot
(``--snapshot`` together with ``--snapshot-admin``).

Nothing here opens a device or sends anything. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from collections import deque
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import kitt_admin as ka
from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_users as ku
from services.pi_services import link_locos as llo

TABS = ("monitor", "sensors", "system", "wiring", "schedule", "statistics", "console", "test", "users", "roster")
TAB_TITLES = {"monitor": "Monitor", "sensors": "Sensors", "system": "System", "wiring": "Wiring (draft)",
              "schedule": "Schedule", "statistics": "Statistics", "console": "Console",
              "test": "Test & routes", "users": "Users & totals", "roster": "Roster"}
ADMIN_TABS = ("test", "users", "roster")
TAB_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0")
ORDER_BY = "KITT LINK"          # who placed an order from KITT LINK (the Pi user is added in brackets)
MAX_ORDER_QTY = ka.MAX_ORDER_QTY
BACKUP_RETRY_S = 3600.0         # a failed daily backup is tried again after this long
AUDIT_SHOWN = 8


# -- tabs ------------------------------------------------------------------------------------------

def visible_tabs(admin: bool, lap_running: bool = False) -> Tuple[str, ...]:
    """The tabs shown, in order. Admin tabs only in admin mode. While a supervised lap runs, Test & routes
    stays shown even outside admin mode, so its STOP LAP button never disappears under a running lap."""
    return tuple(t for t in TABS if t not in ADMIN_TABS or admin or (t == "test" and lap_running))


LAP_KEY_TO_LAP, LAP_KEY_STOP, LAP_KEY_DROP = "to lap", "stop", "drop"


def lap_key(admin: bool, ctrl: bool, key: str) -> str:
    """What a key typed while the lap's terminal has focus does. In admin mode it goes to the lap (and
    counts as activity). Outside admin mode the lap's questions (checklist, ON, GO) cannot be answered:
    only Ctrl-C works, and it does what STOP LAP does."""
    if admin:
        return LAP_KEY_TO_LAP
    if ctrl and key.lower() == "c":
        return LAP_KEY_STOP
    return LAP_KEY_DROP


def tab_for_key(key: str, shown: Sequence[str]) -> Optional[str]:
    """The tab a number key opens: 1 is the first tab shown, 0 the tenth. None if no such tab is shown."""
    if key not in TAB_KEYS:
        return None
    index = TAB_KEYS.index(key)
    return shown[index] if index < len(shown) else None


def keys_text(shown: Sequence[str]) -> str:
    """'1-7' or '1-9, 0', for the footer."""
    count = min(len(shown), len(TAB_KEYS))
    if count <= 9:
        return f"1-{count}"
    return "1-9, 0"


def check_tab_arg(tab: str, snapshot: bool, snapshot_admin: bool) -> str:
    """'' if KITT LINK may open on ``tab``; otherwise why not. An admin tab needs admin mode, which is
    entered only in the Console; the one exception is an off-screen test snapshot."""
    if snapshot_admin and not snapshot:
        return "--snapshot-admin is for test snapshots only and needs --snapshot"
    if tab not in TABS:
        return f"there is no tab called {tab}"
    if tab in ADMIN_TABS and not snapshot_admin:
        return (f"the {TAB_TITLES[tab]} tab is shown only in admin mode: open KITT LINK, type sudo on the "
                "Console tab, then pick the tab")
    return ""


def banner_text(user: str, remaining_s: float, snapshot: bool = False) -> str:
    """The admin mode banner along the top."""
    if snapshot:
        return f"ADMIN MODE · {user} · test snapshot only: nothing here can be changed"
    minutes = max(0, int(remaining_s + 59) // 60)
    return f"ADMIN MODE · {user} · re-locks after {ka.IDLE_S // 60} min idle ({minutes} min left)"


# -- the Console's look: PyCharm's Darcula colours, its font, Markdown-style output ------------------

# PyCharm's Darcula editor colours (the owner's choice, 2026-12-11).
DARCULA = {"bg": "#2B2B2B", "fg": "#A9B7C6", "keyword": "#CC7832", "string": "#6A8759", "number": "#6897BB",
           "comment": "#808080", "error": "#FF6B68", "panel": "#3C3F41", "code_bg": "#353739",
           "admin": "#9876AA", "selection": "#214283"}
CONSOLE_FONTS = ("JetBrains Mono", "DejaVu Sans Mono")   # PyCharm's default font, then the Pi's own monospace
CONSOLE_FONT_FALLBACK = "Monospace"
CONSOLE_FONT_SIZE = 11

# Span tags console_spans returns; the GUI makes one GtkTextTag for each.
H1, H2, H3, BOLD, CODE, BULLET, QUOTE, NUMBER, STRING = ("h1", "h2", "h3", "bold", "code", "bullet", "quote",
                                                         "number", "string")
_HEADING = re.compile(r"^(#{1,3}) +(.*)$")
_BULLET = re.compile(r"^( *)[-*] +(.*)$")
_TINT = re.compile(r'"[^"\n]*"|\b\d+(?:\.\d+)?\b')

Span = Tuple[str, Tuple[str, ...]]


def console_font(families: Iterable[str]) -> str:
    """The Console's font family: JetBrains Mono when fontconfig has it (fc-list lists it), else DejaVu Sans
    Mono, else the desktop's monospace font. ``families``: the installed font family names."""
    have = {str(f).strip().lower() for f in families}
    return next((f for f in CONSOLE_FONTS if f.lower() in have), CONSOLE_FONT_FALLBACK)


def _merge(spans: List[Span]) -> List[Span]:
    out: List[Span] = []
    for text, tags in spans:
        if not text:
            continue
        if out and out[-1][1] == tags:
            out[-1] = (out[-1][0] + text, tags)
        else:
            out.append((text, tags))
    return out


def _tinted(text: str, tags: Tuple[str, ...], tint: bool) -> List[Span]:
    """Plain text, with numbers and "quoted strings" tinted as PyCharm does (only where ``tint``)."""
    if not tint:
        return [(text, tags)]
    out: List[Span] = []
    at = 0
    for match in _TINT.finditer(text):
        out.append((text[at:match.start()], tags))
        out.append((match.group(0), tags + ((STRING,) if match.group(0).startswith('"') else (NUMBER,))))
        at = match.end()
    out.append((text[at:], tags))
    return out


def _closing(text: str, marker: str, start: int) -> int:
    """Where the unescaped ``marker`` closing a span that opens before ``start`` is, or -1."""
    i = start
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text.startswith(marker, i):
            return i
        i += 1
    return -1


def _inline(text: str, tags: Tuple[str, ...], tint: bool) -> List[Span]:
    """**bold** and `code` spans; a backslash makes the next character plain. A marker that is not closed
    is shown as typed."""
    out: List[Span] = []
    plain = ""
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            plain += text[i + 1]
            i += 2
            continue
        if char == "`":
            end = text.find("`", i + 1)
            if end > i + 1:
                out += _tinted(plain, tags, tint)
                plain = ""
                out.append((text[i + 1:end], tags + (CODE,)))
                i = end + 1
                continue
        if text.startswith("**", i):
            end = _closing(text, "**", i + 2)
            inner = text[i + 2:end] if end > i + 2 else ""
            if inner and not inner[0].isspace() and not inner[-1].isspace():
                out += _tinted(plain, tags, tint)
                plain = ""
                out += _inline(inner, tags + (BOLD,), tint)
                i = end + 2
                continue
        plain += char
        i += 1
    out += _tinted(plain, tags, tint)
    return out


def console_spans(line: str) -> List[Span]:
    """One line of Console output as (text, tags) spans, with the Markdown-style markers taken out:
    "# heading" (also ## and ###), "**bold**", "`code`", "- " or "* " bullets (shown as •) and "> " notes
    (dimmed). Numbers and "quoted strings" in plain text are tinted. A backslash shows the next character
    as typed. Pure: the GUI turns the tags into GtkTextTags."""
    line = str(line)
    if line.startswith("\\") and line[1:2] in ("#", "-", "*", ">"):
        return _merge(_inline(line, (), True))
    heading = _HEADING.match(line)
    if heading:
        level = (H1, H2, H3)[len(heading.group(1)) - 1]
        return _merge(_inline(heading.group(2), (level,), False))
    bullet = _BULLET.match(line)
    if bullet:
        return _merge([(bullet.group(1) + "• ", (BULLET,))] + _inline(bullet.group(2), (), True))
    if line.startswith("> "):
        return _merge(_inline(line[2:], (QUOTE,), False))
    return _merge(_inline(line, (), True))


def console_plain(line: str) -> str:
    """The text a Console line shows, without its markers (what console_spans renders)."""
    return "".join(text for text, _ in console_spans(line))


# -- ordering beer -----------------------------------------------------------------------------------

def order_by(pi_user: str, where: str) -> str:
    """The ``by`` recorded on an order: KITT LINK, where, and the Pi user it runs as."""
    return f"{ORDER_BY} {where} ({pi_user})" if pi_user else f"{ORDER_BY} {where}"


def lookup(users: ku.Users, text: str) -> Tuple[Optional[str], List[str]]:
    """(the saved spelling, or None; similar saved names to offer when it is not saved)."""
    name = " ".join(str(text).split())
    if not name:
        return None, []
    found = users.find(name)
    if found is not None:
        return found, []
    return None, users.suggest(name)


def place_order(users: ku.Users, qty: int, name: str, new: bool, by: str) -> Tuple[bool, str]:
    """Order ``qty`` beers for ``name`` (adding the name first when ``new``). (ok, message). Never raises
    for a refused order; the message says why."""
    try:
        qty = int(qty)
    except (TypeError, ValueError):
        return False, "The quantity must be a whole number."
    if not 1 <= qty <= MAX_ORDER_QTY:
        return False, f"The quantity must be 1 to {MAX_ORDER_QTY}."
    added = ""
    try:
        if new:
            name = users.add(name, by=by)
            added = f"Added {name}. "
        saved = users.find(name)
        if saved is None:
            return False, f"No saved name \"{' '.join(str(name).split())}\". Add it first."
        record = users.place_order(saved, qty, by=by)
    except ku.UserError as exc:
        return False, added + str(exc)
    except Exception as exc:          # the order database: report it, never break the window
        return False, added + f"The order was not recorded: {exc}"
    ident = getattr(record, "order_id", None) or getattr(record, "id", None)
    return True, (added + f"Ordered {qty} beer{'s' if qty != 1 else ''} for {saved}"
                  + (f" (order {ident})." if ident else "."))


# -- Users & totals ----------------------------------------------------------------------------------

def user_rows(totals: ku.Totals) -> List[Tuple[str, str, str, str, str, str, bool]]:
    """(name, this week, all time, on orders, corrections, note, registered) per row, most beers first."""
    rows = []
    for r in totals.rows:
        note = "" if r.registered else "not a saved user (web app order)"
        corrections = f"{r.adjusted:+d}" if r.adjusted else ""
        on_orders = f"{r.ordered} in {r.orders} order(s)"
        if r.web or r.web_orders:
            on_orders += f"; web app {r.web}" + (f" ({r.web_orders} order(s))" if r.web_orders else "")
        rows.append((r.name, str(r.week), str(r.all_time), on_orders, corrections, note, r.registered))
    return rows


def totals_line(totals: ku.Totals) -> str:
    text = f"Total: {totals.all_time} beers all time, {totals.week} this week, {totals.orders} KITT LINK order(s)"
    if totals.web_all_time or totals.web_orders:
        text += f", {totals.web_all_time} on the web app's leaderboard ({totals.web_orders} web app order(s))"
    if totals.adjustments:
        text += f", {totals.adjustments} correction(s)"
    if totals.deleted_all_time:
        text += f"; {totals.deleted_all_time} from deleted users (kept in the total, not listed)"
    return text + "."


def backup_rows(backups: Iterable[kb.Backup]) -> List[Tuple[str, str, str, str]]:
    """(name, kind, made, what it holds) per backup, newest first."""
    out = []
    for b in backups:
        made = b.made.replace("T", " ")[:19] if b.made else b.day.isoformat()
        what = b.problem or (", ".join(b.files) if b.files else "nothing yet (no data files existed)")
        out.append((b.name, b.kind, made, what))
    return out


def audit_lines(path: pathlib.Path, count: int = AUDIT_SHOWN) -> List[str]:
    """The newest admin audit records as one line each, newest first. The audit log is written by three
    modules with slightly different keys; every one is shown the same way."""
    try:
        with open(pathlib.Path(path), encoding="utf-8") as handle:
            tail = deque(handle, maxlen=count)
    except OSError:
        return []
    out = []
    for raw in reversed(tail):
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        when = rec.get("when") or rec.get("ts")
        if isinstance(when, (int, float)):
            when = dt.datetime.fromtimestamp(when).isoformat(timespec="seconds")
        when = str(when or "?").replace("T", " ")[:19]
        who = rec.get("by") or rec.get("user") or "?"
        what = str(rec.get("action") or rec.get("event") or rec.get("what") or "?")
        if "loco" in rec:
            what = f"{what} {rec['loco']}"
        line = f"{when}  {who}  {what}"
        if "before" in rec or "after" in rec:
            line += f": {_short(rec.get('before'))} → {_short(rec.get('after'))}"
        elif rec.get("reason"):
            line += f" ({rec['reason']})"
        out.append(line)
    return out


def _short(value) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items())
    return "none" if value in (None, "") else str(value)


def daily_backup(data_dir: pathlib.Path, now: Optional[dt.datetime] = None) -> Tuple[bool, str]:
    """Today's backup, if not made yet. (ok, message); never raises, so a full disk or a damaged file
    cannot stop KITT LINK."""
    try:
        made = kb.daily_backup(pathlib.Path(data_dir), now)
    except Exception as exc:
        return False, f"daily backup failed: {exc}"
    return True, (f"daily backup made: {made.name}" if made is not None else "today's backup was already made")


# -- Roster ------------------------------------------------------------------------------------------

def roster_rows(roster: Dict[int, llo.RosterLoco]) -> List[Tuple[int, str, str, str, str, str]]:
    """(id, name, model, type, priority, history in one line) per loco, by priority then id."""
    rows = []
    for entry in sorted(roster.values(), key=lambda e: (llo.priority(e), e.id)):
        rank = llo.priority(entry)
        kind = llo.TYPE_LABELS.get(entry.type, entry.type)
        if entry.type_changed_by:
            kind += f" (changed by {entry.type_changed_by})"
        h = entry.history
        parts = []
        if h is not None:
            parts = [x for x in (f"built {h.built}" if h.built else "", f"as {h.built_as}" if h.built_as else "",
                                 h.notes) if x]
        summary = "; ".join(parts) if parts and (h.built or h.built_as) else "history not known yet"
        rows.append((entry.id, entry.name or str(entry.id), entry.model or "not known yet", kind,
                     str(rank) + (" (lowest)" if rank == llo.NO_TYPE_PRIORITY else ""), summary))
    return rows


def type_choices() -> List[Tuple[str, str]]:
    """(type, label) for the Roster tab's selector: the types by priority, then no type."""
    ranked = sorted(llo.TYPES.items(), key=lambda item: item[1])
    return ([(k, f"{llo.TYPE_LABELS[k]} (priority {p})") for k, p in ranked]
            + [("", f"no type (priority {llo.NO_TYPE_PRIORITY}, lowest)")])


def type_cell(entry: Optional[llo.RosterLoco]) -> str:
    """The loco table's Type column: 'beer train · 1'."""
    if entry is None:
        return f"not on the roster · {llo.NO_TYPE_PRIORITY}"
    return f"{llo.TYPE_LABELS.get(entry.type, entry.type)} · {llo.priority(entry)}"


def history_tooltip(entry: Optional[llo.RosterLoco]) -> str:
    """The loco table's tooltip: model, type and history as plain lines."""
    return "\n".join(llo.history_lines(entry))


def loco_lines(roster: Dict[int, llo.RosterLoco]) -> List[str]:
    """The Console's locos command."""
    if not roster:
        return ["No locos in kitt/locos/roster.toml."]
    lines = [f"# {len(roster)} locos", "From `kitt/locos/roster.toml`:"]
    for ident, name, model, kind, rank, _summary in roster_rows(roster):
        lines.append(ka.md_escape(f"  {ident:>5}  {name:<18} {model:<14} {kind}, priority {rank}"))
    return lines
