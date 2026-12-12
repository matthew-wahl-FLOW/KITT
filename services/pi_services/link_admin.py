"""KITT LINK's tabs, admin mode view rules, and the text for the Console, Users & totals, Roster and
order-beer controls. No GTK here, so all of it can be tested; link_monitor_gui.py draws it.

Admin mode itself (the Pi's sudo check, the 15 min idle re-lock, the Console commands) is in
kitt_admin.py; the users, orders and totals in kitt_users.py; the backups in kitt_backup.py; the
roster, train types and history in link_locos.py.

Tabs: eight are always shown (Monitor to Statistics, Orders and Console). Three are admin tabs, shown
only while admin mode is on: Test & routes, Users & totals and Roster. The number keys count only the
tabs that are shown (1 to 9, then 0, then - for the eleventh). ``--tab`` may open on an admin tab only
for an off-screen test snapshot (``--snapshot`` together with ``--snapshot-admin``).

Nothing here opens a device or sends anything. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from collections import deque
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import beer_orders as bo
from services.pi_services import kitt_admin as ka
from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_users as ku
from services.pi_services import link_locos as llo
from services.pi_services import link_roster as lr

TABS = ("monitor", "sensors", "system", "wiring", "schedule", "statistics", "orders", "console", "test", "users",
        "roster", "cirkitt")
TAB_TITLES = {"monitor": "Monitor", "sensors": "Sensors", "system": "System", "wiring": "Wiring (draft)",
              "schedule": "Schedule", "statistics": "Statistics", "orders": "Orders", "console": "Console",
              "test": "Test & routes", "users": "Users & totals", "roster": "Roster", "cirkitt": "Cirkitt Designer"}
ADMIN_TABS = ("test", "users", "roster")
# Developer-mode tabs (docs/permission-modes.md, row X10). Developer mode is not built yet: until
# kitt_modes.py exists, KITT LINK shows these only when started with --cirkitt-preview (a PLACEHOLDER gate).
# They are read only.
DEVELOPER_TABS = ("cirkitt",)
# Gdk key names: 1 is the first tab shown, 0 the tenth, - (minus) the eleventh.
TAB_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "minus")
ORDER_BY = "KITT LINK"          # who placed an order from KITT LINK (the Pi user is added in brackets)
MAX_ORDER_QTY = ka.MAX_ORDER_QTY
BACKUP_RETRY_S = 3600.0         # a failed daily backup is tried again after this long
AUDIT_SHOWN = 8


# -- tabs ------------------------------------------------------------------------------------------

def visible_tabs(admin: bool, lap_running: bool = False, developer: bool = False) -> Tuple[str, ...]:
    """The tabs shown, in order. Admin tabs only in admin mode. While a supervised lap runs, Test & routes
    stays shown even outside admin mode, so its STOP LAP button never disappears under a running lap.
    Developer tabs only with ``developer`` (today the --cirkitt-preview placeholder gate)."""
    return tuple(t for t in TABS if (t not in ADMIN_TABS or admin or (t == "test" and lap_running))
                 and (t not in DEVELOPER_TABS or developer))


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
    """The tab a key opens: 1 is the first tab shown, 0 the tenth, minus the eleventh. None if no such tab
    is shown."""
    if key not in TAB_KEYS:
        return None
    index = TAB_KEYS.index(key)
    return shown[index] if index < len(shown) else None


def keys_text(shown: Sequence[str]) -> str:
    """'1-8', '1-9, 0' or '1-9, 0, -', for the footer; '1-9, 0, - (first 11)' when more tabs are shown
    than there are number keys (the Cirkitt preview tab is then the twelfth)."""
    count = min(len(shown), len(TAB_KEYS))
    if count <= 9:
        return f"1-{count}"
    text = "1-9, 0" if count == 10 else "1-9, 0, -"
    return text + f" (first {len(TAB_KEYS)})" if len(shown) > len(TAB_KEYS) else text


def check_tab_arg(tab: str, snapshot: bool, snapshot_admin: bool, developer: bool = False) -> str:
    """'' if KITT LINK may open on ``tab``; otherwise why not. An admin tab needs admin mode, which is
    entered only in the Console; the one exception is an off-screen test snapshot."""
    if snapshot_admin and not snapshot:
        return "--snapshot-admin is for test snapshots only and needs --snapshot"
    if tab not in TABS:
        return f"there is no tab called {tab}"
    if tab in DEVELOPER_TABS and not developer:
        return (f"the {TAB_TITLES[tab]} tab is a developer-mode tab; until developer mode exists, start KITT "
                "LINK with --cirkitt-preview to see it")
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


# -- the Console's look: KITT LINK's own light colours, Markdown-style output ----------------------

# The Console uses the rest of KITT LINK's colours on its normal light background (owner, 2026-12-11:
# "back to how it was previously with colour matching the rest of LINK"). The lap terminal on the
# Test & routes tab stays dark.
LINK_CONSOLE = {"fg": "#202020", "keyword": "#0B6E99", "string": "#1A7F37", "number": "#0B6E99",
                "comment": "#8A8A8A", "error": "#C62828", "admin": "#6A1B9A", "code_bg": "#E8EEF2"}
# The lap terminal (Test & routes tab) stays dark: PyCharm's Darcula text and background.
LAP_TERMINAL = {"bg": "#2B2B2B", "fg": "#A9B7C6"}
CONSOLE_FONTS = ("JetBrains Mono", "DejaVu Sans Mono")   # the lap terminal's font (PyCharm's), then the Pi's monospace
CONSOLE_FONT_FALLBACK = "Monospace"
CONSOLE_FONT_SIZE = 11

# -- KITT LINK's font: D-DIN everywhere except terminal-type windows -----------------------------------

# Owner, 2026-12-11: "make the font of all of kitt-link except terminal type windows to be D-DIN".
# D-DIN (Datto, SIL Open Font License 1.1) is not part of Raspberry Pi OS: until it is installed
# (docs/link-monitor.md, "Font") KITT LINK keeps the desktop font, with no message.
UI_FONT = "D-DIN"
# Terminal-type views keep monospace: anything GTK marks .monospace (the CSB1/Mega link panes, the Console
# output, the throttle's "would send" list) and anything given the kitt-mono class (the Console prompt and
# input, the throttle's raw command box). The code views and the lap terminal set their own font.
MONO_CLASS = "kitt-mono"


def ui_font(families: Iterable[str]) -> Optional[str]:
    """UI_FONT when fontconfig has that exact family (not only D-DIN Condensed or Expanded), else None."""
    return UI_FONT if any(f.strip().lower() == UI_FONT.lower() for f in families) else None


def ui_font_css(family: str) -> bytes:
    """CSS that sets ``family`` on every widget and puts monospace back on terminal-type views. Apply it
    just below application priority, so a widget's own font rule (code views, the lap terminal) still wins."""
    return (f'* {{ font-family: "{family}"; }}'
            f" .monospace, .monospace *, textview.monospace text, .{MONO_CLASS}, .{MONO_CLASS} *"
            " { font-family: monospace; }").encode("utf-8")


def svg_font_family(existing: Optional[str]) -> str:
    """An SVG's font-family with UI_FONT first; renderers fall back to the rest when it is missing."""
    rest = (existing or "sans-serif").strip()
    return rest if rest.split(",")[0].strip().strip("'\"").lower() == UI_FONT.lower() else f"{UI_FONT}, {rest}"


_SVG_OPEN = re.compile(r"<svg\b[^>]*>")
_FONT_ATTR = re.compile(r'font-family="([^"]*)"')


def svg_with_font(svg: str) -> str:
    """``svg`` with UI_FONT first in its root font-family (the track plan, System and Wiring drawings)."""
    opening = _SVG_OPEN.search(svg)
    if opening is None:
        return svg
    tag = opening.group(0)
    attr = _FONT_ATTR.search(tag)
    if attr is not None:
        tag = tag[:attr.start(1)] + svg_font_family(attr.group(1)).replace('"', "'") + tag[attr.end(1):]
    else:
        tag = tag[:-1] + f' font-family="{svg_font_family(None)}">'
    return svg[:opening.start()] + tag + svg[opening.end():]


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


# -- the beer queue (beer_orders.py): the Orders tab and the Console ------------------------------------

def name_check(users: ku.Users, text: str) -> Tuple[str, Optional[str], str]:
    """The Add step: (the name as it would be saved, the saved spelling if it is already saved in any
    capitals, a problem). The name keeps its capitals as typed; spaces are trimmed and collapsed."""
    try:
        name = ku.normalize_name(text)
    except ku.UserError as exc:
        return " ".join(str(text).split()), None, str(exc)
    try:
        return name, users.find(name), ""
    except ku.UserError as exc:
        return name, None, str(exc)


def duplicate_question(typed: str, saved: str) -> str:
    """Asked when a name being added is already saved (capitals ignored)."""
    return f"{typed} is already saved as {saved}. Assign the order to {saved}?"


def console_order_check(queue: bo.BeerQueue, qty: int) -> Optional[Tuple[str, int, str]]:
    """For the Console's order command (kitt_admin.ConsoleData.order_check): None if the order may go ahead,
    else (kind, beers allowed, message) for a partial or limited order. Same rules as the Orders tab."""
    check = queue.check(qty)
    if check.kind in (bo.CHECK_PARTIAL, bo.CHECK_LIMITED):
        return check.kind, check.allowed, check.message
    return None


def beer_trains(roster: Dict[int, llo.RosterLoco]) -> Tuple[int, ...]:
    """The locos whose train type is beer, in roster order (6313 and 3176). The roster's default when the
    roster cannot be read."""
    trains = tuple(ident for ident, entry in roster.items() if entry.type == "beer")
    return trains if roster else bo.DEFAULT_BEER_TRAINS


def queue_heading(queue: bo.BeerQueue) -> str:
    """The line above the live queue."""
    built = "" if queue.delivery_built else " Delivery is not built yet, so orders wait in the queue."
    return ("Special guests' (clients') orders first, then first come, first served; one order at a time (one fridge, one elevator). The beer trains are "
            + (", ".join(map(str, queue.beer_trains)) or "none on the roster")
            + ": an order uses one that nobody is driving." + built)


# -- Users & totals ----------------------------------------------------------------------------------

# The category filter on Users & totals and Statistics: (value, label). ALL_CATEGORIES shows everyone.
ALL_CATEGORIES = "all"
CATEGORY_FILTERS = ((ALL_CATEGORIES, "Everyone"), (ku.MEMBER, "Our organisation"), (ku.GUEST, "Guests"),
                    (ku.SPECIAL_GUEST, "Special guests (clients)"), (ku.NOT_SET, "Category not set"))


def category_filter(value: Optional[str]) -> Optional[str]:
    """The category to filter on for a CATEGORY_FILTERS value: None for everyone (or an unknown value)."""
    return value if value in ku.CATEGORIES + (ku.NOT_SET,) else None


def category_choices() -> List[Tuple[str, str]]:
    """(value, label) for the admin's category picker (Add user, Edit): the three categories."""
    return [(c, ku.category_label(c)) for c in ku.CATEGORIES]


def user_rows(totals: ku.Totals, category: Optional[str] = None
              ) -> List[Tuple[str, str, str, str, str, str, str, str, bool]]:
    """(name, category, this week, all time, on orders, corrections, email, note, registered) per row,
    most beers first. ``category``: only that category (None: everyone)."""
    rows = []
    for r in totals.rows:
        if category is not None and r.category != category:
            continue
        note = "" if r.registered else "not a saved user (web app order)"
        corrections = f"{r.adjusted:+d}" if r.adjusted else ""
        on_orders = f"{r.ordered} in {r.orders} order(s)"
        if r.web or r.web_orders:
            on_orders += f"; web app {r.web}" + (f" ({r.web_orders} order(s))" if r.web_orders else "")
        label = ku.category_label(r.category) if r.registered else ""
        rows.append((r.name, label, str(r.week), str(r.all_time), on_orders, corrections, r.email, note,
                     r.registered))
    return rows


def category_line(by_category: Iterable[Tuple[str, int, int, int]]) -> str:
    """Beers per category (kitt_users.Totals.by_category), for Users & totals, Statistics and the Console:
    "Our organisation: 3 people, 12 beers (2 this week) · ..."; categories nobody is in are left out."""
    parts = []
    for category, people, week, all_time in by_category:
        if not people and not all_time:
            continue
        who = f"{people} {'person' if people == 1 else 'people'}, " if people else ""
        parts.append(f"{ku.category_label(category)}: {who}{all_time} beer{'' if all_time == 1 else 's'} "
                     f"({week} this week)")
    return "By category: " + (" · ".join(parts) if parts else "nobody saved yet") + "."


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
        elif rec.get("what") == "type priority" and "type" in rec:
            what = f"{what} {llo.type_name(str(rec['type']))}"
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
    """(id, name, model, road, TYPE, priority) per loco, by priority then id (link_roster.table_rows)."""
    return lr.table_rows(roster)


def type_choices() -> List[Tuple[str, str]]:
    """(type, label) for the Roster's type selector: the types in capitals, then NO TYPE."""
    return lr.type_choices()


def type_cell(entry: Optional[llo.RosterLoco]) -> str:
    """The loco table's Type column: 'PRECIOUS CARGO · 1 (highest)'."""
    if entry is None:
        return f"not on the roster · {llo.priority_text(None)}"
    return f"{llo.type_name(entry.type)} · {llo.priority_text(llo.priority(entry))}"


def history_tooltip(entry: Optional[llo.RosterLoco], admin: bool = False) -> str:
    """The loco table's tooltip: model, type and history as plain lines (the source only in admin mode)."""
    return "\n".join(llo.history_lines(entry, admin))


def loco_lines(roster: Dict[int, llo.RosterLoco]) -> List[str]:
    """The Console's locos command."""
    if not roster:
        return ["No locos in kitt/locos/roster.toml."]
    lines = [f"# {len(roster)} locos", f"From `kitt/locos/roster.toml`. {llo.PRIORITY_KEY}."]
    for ident, name, model, _road, kind, rank in roster_rows(roster):
        lines.append(ka.md_escape(f"  {ident:>5}  {name:<18} {model:<14} {kind}, priority {rank}"))
    return lines
