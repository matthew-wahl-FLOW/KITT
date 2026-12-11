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
from collections import deque
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import beer_orders as bo
from services.pi_services import kitt_admin as ka
from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_users as ku
from services.pi_services import link_locos as llo

TABS = ("monitor", "sensors", "system", "wiring", "schedule", "statistics", "orders", "console", "test", "users",
        "roster")
TAB_TITLES = {"monitor": "Monitor", "sensors": "Sensors", "system": "System", "wiring": "Wiring (draft)",
              "schedule": "Schedule", "statistics": "Statistics", "orders": "Orders", "console": "Console",
              "test": "Test & routes", "users": "Users & totals", "roster": "Roster"}
ADMIN_TABS = ("test", "users", "roster")
# Gdk key names: 1 is the first tab shown, 0 the tenth, - (minus) the eleventh.
TAB_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "minus")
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
    """The tab a key opens: 1 is the first tab shown, 0 the tenth, minus the eleventh. None if no such tab
    is shown."""
    if key not in TAB_KEYS:
        return None
    index = TAB_KEYS.index(key)
    return shown[index] if index < len(shown) else None


def keys_text(shown: Sequence[str]) -> str:
    """'1-8', '1-9, 0' or '1-9, 0, -', for the footer."""
    count = min(len(shown), len(TAB_KEYS))
    if count <= 9:
        return f"1-{count}"
    return "1-9, 0" if count == 10 else "1-9, 0, -"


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
    return ("First come, first served; one order at a time (one fridge, one elevator). The beer trains are "
            + (", ".join(map(str, queue.beer_trains)) or "none on the roster")
            + ": an order uses one that nobody is driving." + built)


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
    lines = [f"{len(roster)} locos (kitt/locos/roster.toml):"]
    for ident, name, model, kind, rank, _summary in roster_rows(roster):
        lines.append(f"  {ident:>5}  {name:<18} {model:<14} {kind}, priority {rank}")
    return lines
