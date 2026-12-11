"""KITT Link Monitor, graphical window (GTK 3), in tabs. Shown to everyone:

- Monitor: the layout's track plan on the top half, the CSB1 and RFID link panes below; under the
  plan, the active locos with their train type, and their history as a tooltip;
- Sensors: every sensor, what it says now, its last report and the value before;
- System: the whole system (Pi, CSB1, Mega, sensors, track, power and logic links) coloured by
  what KITT LINK sees now. Click a device for details. View only;
- Wiring: the power and logic wiring drawings, a draft with placeholders;
- Schedule: every timed or automatic job and the train it drives;
- Statistics: beers, volume, delivery distance, the leaderboards (every saved user, 0 too) and the test
  laps, and a button that opens the Orders tab;
- Orders: the Order beer box (a saved name or a new one, 1 to 24 beers, recorded through the order
  service), the fridge line, the big-order question and the live beer queue with Cancel (OrdersTab,
  beer_orders.py). Delivery is not built yet, so orders wait in the queue;
- Console: a few KITT commands (kitt_admin.Console). It is not a shell. Typing ``sudo`` there (and
  nowhere else) asks for the Pi password: admin mode turns on only if the Pi accepts it (PAM service
  "sudo") and the user is in the Pi's "sudo" group.

Admin tabs, shown only in admin mode (a banner along the top says so, with a Leave button; it re-locks
after 15 min idle):

- Test & routes: every route under a descriptive name, the last one run and quick-access pins; the
  supervised lap in a terminal on the tab, with a Stop button; a live readout of both links and every
  sensor. While a lap runs, this tab stays shown even outside admin mode, so STOP LAP stays in view;
- Users & totals: Add user at the top; select a user, then "Edit <name>" to rename or delete them or
  correct a total (recorded as a correction, with a reason); backups (Backup now, Restore) and the
  newest admin changes. Every change goes to the audit log;
- Roster: the four locos with model, train type (changeable), priority and history.

"debug" means only the Throttle window's debug mode; there is no Debug tab.

Along the top, on every tab: the MUTE button (kitt_mute.py), one remembered on/off for the sound of
every loco with a checked mute function.

The plan is the layout's own SVG drawing (for example kitt/layouts/oval-4x8/track-plan.svg),
recoloured live by services/pi_services/link_plan.py from the same tapped lines the panes show.
Everything else (sources, log, port holders, decoding) is shared with link_monitor.py.

Read-only like the terminal monitor: it never opens a serial port and never writes to a board.
Two buttons reach other programs, and only them: the Test & routes tab starts the supervised lap as its own
program (which owns the CSB1 port, asks for the checklist, ON and GO, and runs its own stop sequence)
and can send that lap Ctrl-C; the MUTE button saves the setting and asks a running lap to apply it.
NOT A SAFETY DEVICE.

    python3 -m services.pi_services.link_monitor --gui          # live
    python3 -m services.pi_services.link_monitor --gui --demo   # scripted fake traffic

KITT LINK makes the daily backup of services/data (kitt_backup.py) at start and once a day while it
runs, in a background thread; a failure is shown on the Users & totals tab and never stops the window.

Keys: p pause, f filter, q quit, number keys for the tabs shown (1 is the first). Needs PyGObject with GTK 3 and the GdkPixbuf SVG loader
(python3-gi, gir1.2-gtk-3.0, librsvg2-common), all part of Raspberry Pi OS desktop.
"""

from __future__ import annotations

import datetime as dt
import getpass
import html
import pathlib
import re
from dataclasses import dataclass
import signal
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import beer_orders as bo
from services.pi_services import kitt_admin as ka
from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_mute as km
from services.pi_services import kitt_users as ku
from services.pi_services import link_admin as lad
from services.pi_services import link_debug as ldb
from services.pi_services import link_decode as ld
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm
from services.pi_services import link_plan as lp
from services.pi_services import link_routes as lro
from services.pi_services import link_schedule as lsc
from services.pi_services import link_stats as lst
from services.pi_services import link_sensors as lsn
from services.pi_services import link_system as ls
from services.pi_services import link_tap as lt

TICK_MS = 100
REFRESH_S = 0.5
PANE_LINES = 400
SIDE_WIDTH = 330
DEFAULT_SIZE = (1800, 1000)

# Colours for a light window background.
TEXT_COLOURS = {"tx": "#0B6E99", "rx": "#1A7F37", "refused": "#C62828", "open": "#9A6700",
                "close": "#9A6700", "linkdown": "#B45309"}
DIM = "#8A8A8A"
READER_COLOUR = "#7B3FA0"     # bytes the RFID reader sent to the Mega, forwarded by the Mega
EMPTY_NOTES = {
    "csb1": "no traffic seen",
    "rfid": ("no traffic seen. Pi ↔ Mega lines appear once the RFID bridge has the tap hook (PR 20);\n"
             "reader → Mega bytes also need the Mega sketch to forward them as BYTES: lines."),
}
HOLDER_COLOURS = {"green": "#1A7F37", "dim": DIM, "bold yellow": "#B45309"}
TABS = lad.TABS                 # the notebook's pages, in this order; admin tabs hidden outside admin mode
TAB_TITLES = lad.TAB_TITLES
ADMIN_PURPLE = "#6A1B9A"
ROUTE_COLOURS = {lro.LAP: "#1A7F37", lro.NEEDS_DEBUG: "#B45309", lro.BLOCKED: "#C62828"}
LAP_SCAN_S = 1.0          # how often the Test & routes tab and the MUTE button look for a running lap in /proc
STOP_RED = "#C62828"
CLOSE_WAIT_S = 30.0       # closing KITT LINK during a lap: wait this long for the lap's stop sequence
SLOW_REFRESH_S = 5.0      # Schedule and Statistics read files and /proc: not every half second
JOB_COLOURS = {lsc.RUNNING: "#1A7F37", lsc.STOPPED: "#B45309", lsc.ON_DEMAND: "#0B6E99", lsc.ON_CSB1: "#5F5F5F",
               lsc.PLACEHOLDER: ls.PLACEHOLDER_GREY, lsc.PROBLEM: "#C62828"}
DETAIL_WIDTH = 380
HEALTH_COLOURS = {ls.OK: "#1A7F37", ls.STALE: "#B45309", ls.FAULT: "#C62828", ls.WAITING: DIM,
                  ls.UNWATCHED: "#5F5F5F", ls.PLACEHOLDER: ls.PLACEHOLDER_GREY}


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _span(text: str, colour: Optional[str] = None, bold: bool = False, size: Optional[str] = None,
          background: Optional[str] = None) -> str:
    attrs = []
    if colour:
        attrs.append(f'foreground="{colour}"')
    if background:
        attrs.append(f'background="{background}"')
    if bold:
        attrs.append('weight="bold"')
    if size:
        attrs.append(f'size="{size}"')
    return f"<span {' '.join(attrs)}>{_esc(text)}</span>" if attrs else _esc(text)


def header_markup(state: lm.MonitorState, now: float) -> Tuple[str, str]:
    """(status line, facts line) as Pango markup."""
    status = _span(" KITT LINK ", "#FFFFFF", True, background="#0B6E99") + "  "
    colour = {"green": "#1A7F37", "bold yellow": "#B45309", "bold magenta": "#8E24AA"}.get(state.status_style, DIM)
    status += _span(state.status, colour, state.status_style.startswith("bold"))
    if state.paused:
        status += "   " + _span(f" PAUSED ({state.new_while_paused} new) ", "#000000", True, background="#FFD54F")
    status += "   " + _span(f"filter: {state.filter}", None if state.filter != "all" else DIM, state.filter != "all")
    if state.log_error:
        status += "   " + _span(state.log_error, "#B45309")

    last = state.last

    def fact(label: str, value: Optional[ld.Fact], colour_of: Callable[[str], str]) -> str:
        text = _span(f"{label}: ", DIM)
        if value is None:
            return text + _span("not seen", DIM)
        return text + _span(value.value, colour_of(value.value), True) + _span(f"  {lm.fmt_age(now - value.ts)}", DIM)

    def power_colour(v: str) -> str:
        """Track power: ON green, OFF red, anything else (unknown, mixed, restarted) yellow."""
        return "#1A7F37" if v.startswith("ON") else "#C62828" if v.startswith("OFF") else "#B45309"

    def board_fact(label: str, value: Optional[ld.Fact], colour_of: Callable[[str], str], why: bool) -> str:
        """Power and loco: shown while the CSB1 link is watched (usbmon, or a tapped program with the
        port open) and the board has reported since. Otherwise the board may have changed without
        the monitor seeing it, so say so and dim the old value."""
        view, reason = state.board_view("csb1", value)
        if view == "live":
            return fact(f"{label} (last seen)", value, colour_of)
        word = "NOT VISIBLE" if view == "blind" else "NOT REPORTED YET"
        text = _span(f"{label}: ", DIM) + _span(word, "#B45309", True)
        if why:
            text += _span(f" ({reason})", "#B45309")
        if value is not None:
            text += _span(f"  was {value.value} {lm.fmt_age(now - value.ts)}", DIM)
        return text

    facts = "     ".join((
        board_fact("TRACK POWER", last.power, power_colour, True),
        board_fact(f"LOCO {ld.WATCH_LOCO}", last.loco, lambda v: "#C62828" if "EMERGENCY" in v else "#0B6E99", False),
        fact("LAST RFID TAG", last.tag, lambda v: lp.TRAIN_MAGENTA),
        _span("CSB1 restart / e-stop sent: ", DIM)
        + _span(lm.fmt_age(now - last.csb1_restart.ts) if last.csb1_restart else "none seen",
                "#B45309" if last.csb1_restart else DIM)
        + _span(" / ", DIM)
        + _span(lm.fmt_age(now - last.estop_sent.ts) if last.estop_sent else "none seen",
                "#B45309" if last.estop_sent else DIM),
    ))
    return status, facts


def side_markup(state: lm.MonitorState, now: float) -> str:
    """The list beside the plan: block states, turnouts, signals, reader."""
    layout = state.layout
    if layout is None:
        return _span(f"layout not shown: {state.layout_error}", "#B45309")
    return "\n".join(_span(text, colour, bold) for text, colour, bold in lp.info_lines(layout, now, lm.fmt_age))


def key_markup(state: lm.MonitorState) -> str:
    """The colour key, in its own column beside the list. It never scrolls, so it is always in view."""
    layout = state.layout
    if layout is None:
        return ""
    lines = [_span("KEY", None, True)]
    for colour, meaning in lp.KEY:
        lines.append(_span("━━ ", colour, True) + _span(meaning, DIM))
    for colour, meaning in lp.FOCUS_KEY:
        lines.append(_span("━━ ", colour, True) + _span(meaning, DIM))
    return "\n".join(lines)


def sensor_detail_markup(row: lsn.SensorRow, now: float) -> str:
    """The panel beside the sensor table for the selected sensor."""
    colour = HEALTH_COLOURS[row.health]
    lines = [_span(row.name, None, True, "large"), _span(row.where, DIM), "",
             _span("NOW  ", DIM) + _span(ls.HEALTH_WORDS[row.health], colour, True),
             _span(row.now, colour, row.health != ls.PLACEHOLDER)]
    if row.last is not None:
        lines.append(_span("LAST REPORT  ", DIM) + _esc(f"{row.last.value}, {lm.fmt_age(now - row.last.ts)}"
                                                        f" (this value since {lm.fmt_age(now - row.last.since)})"))
    if row.previous is not None:
        lines.append(_span("BEFORE THAT  ", DIM) + _esc(f"{row.previous.value}, until {lm.fmt_age(now - row.previous.ts)}"))
    if row.last is not None and row.last.raw:
        lines.append(_span("RAW  ", DIM) + _span(row.last.raw, TEXT_COLOURS["rx"]))
    if row.details:
        lines += [""] + [_span(d, DIM) for d in row.details]
    return "\n".join(lines)


def device_detail_markup(lines: List[Tuple[str, str]]) -> str:
    """link_system.details() lines as markup."""
    out = []
    for style, text in lines:
        if style == "title":
            out.append(_span(text, None, True, "large"))
        elif style == "label":
            out.append("\n" + _span(text, DIM, True))
        elif style == "placeholder":
            out.append(_span(text, ls.PLACEHOLDER_GREY, True))
        else:
            out.append(_esc(text))
    return "\n".join(out)


def job_detail_markup(job: lsc.Job) -> str:
    """The panel beside the schedule table for the selected job."""
    colour = JOB_COLOURS[job.status]
    lines = [_span(job.name, None, True, "large"), _span(f"{job.kind} · train {job.train}", DIM), "",
             _span("STATUS  ", DIM) + _span(job.status, colour, True),
             _span("WHEN  ", DIM) + _esc(job.when), _span("NEXT  ", DIM) + _esc(job.next),
             _span("LAST  ", DIM) + _esc(job.last), ""]
    for line in job.details:
        lines.append(_span(line, ls.PLACEHOLDER_GREY if line.startswith("PLACEHOLDER") else
                           "#C62828" if line.startswith("PROBLEM") else None))
    return "\n".join(lines)


def stats_tiles(stats: lst.Stats) -> List[Tuple[str, str, str]]:
    """(title, big value, note) for the tiles across the top of the Statistics tab."""
    return [
        ("TOTAL BEERS", str(stats.beers), stats.beers_source),
        ("TOTAL VOLUME", f"{stats.volume_l:.1f} L" if stats.volume_l is not None else "—", stats.volume_note),
        ("DELIVERY DISTANCE", lst.fmt_distance(stats.distance_m), stats.distance_note),
        ("DELIVERIES", str(stats.deliveries),
         "from services/data/deliveries.jsonl" if stats.deliveries else "none yet: the delivery train is not built"),
        ("TEST LAPS", str(stats.laps_completed),
         f"completed (supervised); {stats.laps_stopped} cancelled or stopped"),
    ]


def leaderboard_rows(rows: List[Tuple[str, int]]) -> List[Tuple[str, str, str]]:
    """(place, name, beers) rows, ties sharing a place."""
    out, place, last = [], 0, None
    for i, (name, count) in enumerate(rows, 1):
        if count != last:
            place, last = i, count
        out.append((str(place), name, str(count)))
    return out


CONTROL_COLOURS = {llo.AUTOMATION: "#0B6E99", llo.MANUAL: "#1A7F37", llo.UNKNOWN_CONTROL: DIM}
LOCO_STRIP_HEIGHT = 86


@dataclass
class LocoRow:
    cab: int
    label: str
    picture: Optional[str]
    speed: str
    direction: str
    route: str
    control: str
    control_level: str
    where: str
    age: str
    kind: str = ""          # train type and priority, "beer train · 1"
    history: str = ""       # tooltip: model, type and history (link_locos.history_lines)


def loco_rows(state: lm.MonitorState, roster, now: float, names: Optional[Dict[int, str]] = None) -> List[LocoRow]:
    """One row per active loco for the table on the Monitor tab. ``names``: route id -> descriptive name
    (kitt/routes/routes.toml); a route without one shows the sketch's title."""
    book = state.locos
    active = book.active(now)
    holders = state.untapped.get("csb1", [])
    rows = []
    for seen in active:
        entry = roster.get(seen.cab)
        speed, direction = llo.speed_text(seen)
        auto = book.automation(seen, now)
        level, control = llo.control(seen, now, holders)
        where = llo.locate(seen, roster, state.layout, active)
        if where.block is not None and state.layout is not None:
            place = state.layout.diagram.blocks[where.block].title + ("" if where.how == "RFID tag" else " (assumed)")
        else:
            place = "unknown"
        last = max(t for t in (seen.ts, seen.commanded_ts, -1.0) if t is not None)
        label = f"{seen.cab}" + (f" · {entry.model}" if entry and entry.model else "")
        rows.append(LocoRow(seen.cab, label, str(entry.picture) if entry and entry.picture else None, speed, direction,
                            f"{auto.route} · {(names or {}).get(auto.route) or auto.name}" if auto else "—",
                            control, level, place,
                            lm.fmt_age(now - last) if last >= 0 else "",
                            lad.type_cell(entry), lad.history_tooltip(entry)))
    return rows


def loco_marks(state: lm.MonitorState, roster, now: float, picked: Optional[int] = None) -> Tuple[lp.LocoMark, ...]:
    """Every active loco with a known block, for its icon on the plan."""
    active = state.locos.active(now)
    marks = []
    for seen in active:
        where = llo.locate(seen, roster, state.layout, active)
        if where.block is None:
            continue
        entry = roster.get(seen.cab)
        marks.append(lp.LocoMark(str(seen.cab), where.block, llo.facing(seen, where),
                                 entry.colour if entry else "", seen.cab == picked))
    return tuple(marks)


def loco_focus(state: lm.MonitorState, roster, cab: int, now: float) -> Tuple[Optional[lp.Focus], str]:
    """The plan highlight for a picked loco, and a line saying what it shows."""
    seen = state.locos.locos.get(cab)
    if seen is None or state.layout is None:
        return None, ""
    where = llo.locate(seen, roster, state.layout, state.locos.active(now))
    if where.block is None:
        return lp.Focus(str(cab), None), f"{cab}: location {where.how}. Map an RFID tag to it in kitt/locos/roster.toml."
    found = llo.paths(state.layout, where)
    clear = [b for path in found.values() for b, kind in path if kind == llo.CLEAR]
    stop = [b for path in found.values() for b, kind in path if kind == llo.NOT_CLEAR]
    title = state.layout.diagram.blocks
    parts = []
    for end, path in found.items():
        ahead = [title[b].title for b, kind in path if kind == llo.CLEAR]
        tail = path[-1] if path else None
        stopper = (f"then {title[tail[0]].title} not clear" if tail and tail[1] == llo.NOT_CLEAR
                   else f"then {tail[0]}" if tail and tail[1] == llo.END else "")
        parts.append(("clear: " + ", ".join(ahead) if ahead else "no clear block") + (f"; {stopper}" if stopper else ""))
    way = "heading on from " + title[where.heading_from].title if len(found) == 1 and where.heading_from else \
        "direction of travel unknown, both ways shown"
    return (lp.Focus(str(cab), where.block, clear, stop),
            f"{cab} in {title[where.block].title} ({where.how}); {way}. " + " | ".join(parts))


def watch_markup(state: lm.MonitorState) -> str:
    layout = state.layout
    if layout is None:
        return ""
    if state.usb_watching("csb1"):
        return _span("CSB1 watched over USB (usbmon): detector and turnout replies are live", "#1A7F37")
    if state.untapped["csb1"]:
        return _span(f"CSB1: {state.blind_reason('csb1')}: showing LAST SEEN, may be stale", "#B45309", True)
    if layout.csb1_link == "open":
        return _span("CSB1 port open: detector and turnout replies are live", "#1A7F37")
    if layout.csb1_link is None:
        return _span("nothing seen from the CSB1 yet", "#B45309", True)
    return _span(f"CSB1 port {layout.csb1_link}: showing LAST SEEN, may be stale", "#B45309", True)


def event_runs(event: lm.Event) -> List[Tuple[str, str]]:
    """One pane line as (text, tag name) runs."""
    tag = "dim" if event.history or (event.dir in ("tx", "rx") and event.meaning.noise) else event.dir
    if tag == "rx" and event.meaning.kind == ld.READER:
        tag = "reader"
    runs = [(lm.fmt_ts(event.ts) + " ", "ts"), (f"{lm.ARROWS[event.dir]} ", tag)]
    if event.line:
        runs.append((event.line + "  ", tag))
    meaning = event.meaning.text
    if meaning:
        runs.append((meaning, "dim" if event.history or event.meaning.noise
                     else "refused" if event.dir == "refused" else "meaning"))
    return runs


def new_events(shown_key, last_seq: int, state: lm.MonitorState, link: str):
    """What a pane must do to catch up: ("same", []), ("append", events) or ("rebuild", events).

    The pane only appends lines it has not shown, so it never blanks and redraws (which made the
    view jump every time the port holders were rescanned). It rebuilds only when the filter or
    pause changes."""
    key = (state.filter, state.paused)
    events = state.visible(link, PANE_LINES)
    if key != shown_key:
        return "rebuild", events
    fresh = [e for e in events if e.seq > last_seq]
    return ("append", fresh) if fresh else ("same", [])


# -- Test & routes tab and MUTE button (no GTK here, so they can be tested) ---------------------------------

@dataclass
class RouteRow:
    key: str
    ident: str
    name: str
    about: str          # tooltip markup: kind, id, sketch title and what it does
    last: str
    can: str
    colour: str


def latest_lap(runs: List[lsc.LapRun]) -> Optional[Tuple[dt.datetime, str]]:
    return (runs[-1].when, runs[-1].result) if runs else None


def route_rows(routes: List[lro.Route], history: lro.RouteHistory, lap_runs: List[lsc.LapRun],
               now: dt.datetime) -> List[RouteRow]:
    rows = []
    lap = latest_lap(lap_runs)
    for route in routes:
        run = history.last(route.id)        # routes and automations share one </ START n> numbering
        found = lro.last_run(run, now, lap if route.kind == "ROUTE" and route.id == lro.LAP_ROUTE else None)
        last = found[1] if found is not None else "never seen"
        can, _ = lro.run_rule(route)
        about = _esc(f"EX-RAIL {route.kind.lower()} {route.id} ({route.title or 'not in the sketch'}): {route.does()}")
        rows.append(RouteRow(route.key, str(route.id), route.name, about, last, can, ROUTE_COLOURS[can]))
    return rows


def route_detail_markup(route: lro.Route, last: str) -> str:
    can, why = lro.run_rule(route)
    lines = [_span(f"{route.kind} {route.id}", DIM, True), _span(route.name, None, True, "large"), ""]
    if route.about:
        lines += [_esc(route.about), ""]
    lines.append(_span("Title on the CSB1: ", DIM) + _esc(route.title or "none (not in the sketch)"))
    lines.append(_span("What it does: ", DIM) + _esc(route.does()))
    lines.append(_span("Last run: ", DIM) + _esc(last))
    lines += ["", _span(can.upper(), ROUTE_COLOURS[can], True) + _span(": " + why, DIM)]
    lines += ["", _span("KITT LINK sees only routes the Pi starts. A route that another EX-RAIL task starts "
                        "inside the CSB1 never crosses the serial link.", DIM)]
    return "\n".join(lines)


_MUTE_RE = re.compile(r"^<F (\d{1,5}) (\d{1,2}) ([01])>$")


def last_mute_command(state: lm.MonitorState, reach: ldb.MuteReach) -> Optional[lm.Event]:
    """The newest mute or unmute command the Pi sent to the CSB1 for a loco the button reaches."""
    for event in reversed(state.panes["csb1"]):
        if event.dir != "tx":
            continue
        match = _MUTE_RE.match(event.line.strip())
        if match and reach.muted_by.get(int(match.group(1))) == int(match.group(2)):
            return event
    return None


def mute_markup(muted: bool, reach: ldb.MuteReach, laps: List[int], sent: Optional[Tuple[bool, bool]],
                last: Optional[lm.Event], problem: str = "") -> Tuple[str, str]:
    """(one line beside the MUTE button, its tooltip). ``sent`` is the last press: (muted, a lap took it)."""
    who = ", ".join(f"{cab} (F{fn})" for cab, fn in sorted(reach.muted_by.items())) or "no loco"
    head = _span("SOUND MUTED" if muted else "Sound on", "#C62828" if muted else "#1A7F37", True)
    if not reach.muted_by:
        where = "no loco in kitt/locos/roster.toml has a checked mute function"
    elif laps and sent is not None and sent[0] == muted and sent[1]:
        where = "sent to the running lap"
    elif laps:
        where = "saved; the running lap is not listening, so the next lap applies it"
    else:
        where = "saved; the next supervised lap applies it after power-on"
    line = head + _span(f" · {who} · {where}", DIM)
    if reach.not_reached:
        line += _span(" · not reached yet: " + ", ".join(map(str, reach.not_reached)), "#B45309")
    if reach.skipped:
        line += _span(" · skipped: " + ", ".join(map(str, reach.skipped)), "#B45309")
    for text in reach.problems + ([problem] if problem else []):
        line += _span(f" · {text}", "#C62828", True)
    tip = [("All sound muted" if muted else "Sound on") + f" for {who}. Nothing else changes: route, speed, "
           "direction, lights and turnouts carry on.",
           "Remembered (services/data/mute_state.json) until pressed again.",
           "KITT LINK never writes to the CSB1: a running supervised lap sends the command; with no lap running "
           "it is applied by the next one, right after track power goes on."]
    if reach.not_reached:
        tip.append("Not reached yet: " + ", ".join(map(str, reach.not_reached)) + ". Their mute function is "
                   "checked, but only the supervised lap sends a mute today, and only to loco 6313. The Throttle "
                   "window and the dispatch service will apply the same setting when they own the port.")
    if reach.skipped:
        tip.append("Skipped, no checked mute function: " + ", ".join(map(str, reach.skipped))
                   + ". Add 'mute = <function>' to kitt/locos/roster.toml once it has been read from the decoder.")
    if last is not None:
        tip.append(f"Last mute command seen on the CSB1 link: {last.line.strip()} at {lm.fmt_ts(last.ts)}"
                   + (f" ({last.prog})" if last.prog else ""))
    return line, "\n".join(tip)


# -- Orders tab (beer_orders.py): its own class, so it stays apart from the rest of the window ------------

OK_GREEN, BAD_RED, WARN_AMBER = "#1A7F37", "#C62828", "#B45309"


class OrdersTab:
    """The Orders tab, for everyone: the Order beer box, the fridge line, the big-order question and the
    live beer queue with a Cancel button per open order. ``Gtk`` and ``Pango`` are passed in because
    GTK is imported only when the window opens. ``changed`` is called after anything was ordered or
    cancelled (the Statistics tab and the Console's name list then update). ``admin`` says whether admin
    mode is on (only then can a released order be put back in the queue)."""

    COLUMNS = ("#", "Name", "Ordered", "Delivered", "Outstanding", "State", "Train", "Note", "")

    def __init__(self, Gtk, Pango, window, users: ku.Users, queue: bo.BeerQueue, pi_user: str, snapshot: bool,
                 changed: Callable[[], None], admin: Callable[[], bool]) -> None:
        self.Gtk, self.Pango, self.window = Gtk, Pango, window
        self.users, self.queue, self.pi_user = users, queue, pi_user
        self.snapshot, self.changed, self.admin = snapshot, changed, admin
        self.by = lad.order_by(pi_user, "Orders tab")
        self.shown_rows: Optional[list] = None
        self.pending: Dict[str, object] = {}       # the Add step: {"qty": n, "typed": text, "saved": name}
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_border_width(10)
        self.page = page
        head = Gtk.Label(xalign=0)
        head.set_markup(_span("ORDERS", None, True) + "   "
                        + _span("beer orders and the live queue, for everyone. Cancelling asks first.", DIM))
        page.pack_start(head, False, False, 0)
        page.pack_start(self._order_box(), False, False, 0)
        self.fridge_label = Gtk.Label(xalign=0)
        self.fridge_label.set_line_wrap(True)
        page.pack_start(self.fridge_label, False, False, 0)
        page.pack_start(self._prompt_box(), False, False, 0)
        queue_title = Gtk.Label(xalign=0)
        queue_title.set_markup(_span("LIVE QUEUE", None, True))
        page.pack_start(queue_title, False, False, 0)
        self.queue_note = Gtk.Label(xalign=0)
        self.queue_note.set_line_wrap(True)
        page.pack_start(self.queue_note, False, False, 0)
        self.grid = Gtk.Grid(column_spacing=14, row_spacing=4)
        self.grid.set_border_width(4)
        grid_scroll = Gtk.ScrolledWindow()
        grid_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        grid_scroll.add(self.grid)
        page.pack_start(grid_scroll, True, True, 0)
        self.result = Gtk.Label(xalign=0)
        self.result.set_line_wrap(True)
        page.pack_start(self.result, False, False, 0)
        self.finished = Gtk.Label(xalign=0, yalign=0)
        self.finished.set_line_wrap(True)
        page.pack_start(self.finished, False, False, 0)
        foot = Gtk.Label(xalign=0)
        foot.set_line_wrap(True)
        foot.set_markup(_span("The queue is kept in services/data/beer_queue.json and every change is logged to "
                              "services/data/beer_queue_log.jsonl; each order is also recorded in "
                              "services/data/orders.db. Orders placed before the queue existed, and web app "
                              "orders, are not in this queue (they still count on the Statistics tab).", DIM))
        page.pack_start(foot, False, False, 0)

    # -- building ------------------------------------------------------------------------------

    def _order_box(self):
        Gtk = self.Gtk
        frame = Gtk.Frame()
        title = Gtk.Label(xalign=0)
        title.set_markup(_span("ORDER BEER", None, True) + "  "
                         + _span(f"a saved name (or add a new one), 1 to {bo.MAX_ORDER_QTY} beers per order", DIM))
        frame.set_label_widget(title)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Label(label="Name"), False, False, 0)
        self.name_entry = Gtk.Entry()
        self.name_entry.set_width_chars(28)
        self.name_entry.set_placeholder_text("type a name")
        self.name_store = Gtk.ListStore(str)
        completion = Gtk.EntryCompletion()
        completion.set_model(self.name_store)
        completion.set_text_column(0)
        completion.set_minimum_key_length(1)
        completion.set_match_func(self._name_matches, None)
        if not self.snapshot:           # an off-screen window has no screen for the completion's popup
            self.name_entry.set_completion(completion)
        row.pack_start(self.name_entry, False, False, 0)
        row.pack_start(Gtk.Label(label="Beers"), False, False, 6)
        self.qty_spin = Gtk.SpinButton.new_with_range(1, bo.MAX_ORDER_QTY, 1)
        self.qty_spin.set_value(1)
        row.pack_start(self.qty_spin, False, False, 0)
        order_button = Gtk.Button(label="Order")
        row.pack_start(order_button, False, False, 0)
        self.note = Gtk.Label(xalign=0)
        self.note.set_line_wrap(True)
        row.pack_start(self.note, True, True, 8)
        box.pack_start(row, False, False, 0)
        # "No saved name ...": Did you mean buttons, and Add
        self.suggest_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(self.suggest_row, False, False, 0)
        # the Add step: an editable box with what was typed, and Save
        self.add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.add_row.pack_start(Gtk.Label(label="New name"), False, False, 0)
        self.add_entry = Gtk.Entry()
        self.add_entry.set_width_chars(28)
        self.add_row.pack_start(self.add_entry, False, False, 0)
        self.add_save = Gtk.Button(label="Save and order")
        self.add_row.pack_start(self.add_save, False, False, 0)
        add_cancel = Gtk.Button(label="Cancel")
        self.add_row.pack_start(add_cancel, False, False, 0)
        add_hint = Gtk.Label(xalign=0)
        add_hint.set_markup(_span("Fix the spelling or add a last name. Capitals are kept as typed.", DIM))
        self.add_row.pack_start(add_hint, False, False, 8)
        self.add_row.set_no_show_all(True)
        for child in self.add_row.get_children():
            child.show()
        box.pack_start(self.add_row, False, False, 0)
        # the name is already saved (capitals ignored): assign the order to the saved name?
        self.dup_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.dup_label = Gtk.Label(xalign=0)
        self.dup_row.pack_start(self.dup_label, False, False, 0)
        dup_yes = Gtk.Button(label="Yes")
        dup_no = Gtk.Button(label="No")
        self.dup_row.pack_start(dup_yes, False, False, 0)
        self.dup_row.pack_start(dup_no, False, False, 0)
        self.dup_row.set_no_show_all(True)
        for child in self.dup_row.get_children():
            child.show()
        box.pack_start(self.dup_row, False, False, 0)
        frame.add(box)
        order_button.connect("clicked", self.order_clicked)
        self.name_entry.connect("activate", self.order_clicked)
        self.name_entry.connect("changed", lambda _e: self._reset_steps())
        self.add_save.connect("clicked", self.add_saved)
        self.add_entry.connect("activate", self.add_saved)
        add_cancel.connect("clicked", lambda _b: self._reset_steps())
        dup_yes.connect("clicked", self.dup_yes)
        dup_no.connect("clicked", self.dup_no)
        return frame

    def _prompt_box(self):
        Gtk = self.Gtk
        self.prompt_frame = Gtk.Frame()
        title = Gtk.Label(xalign=0)
        title.set_markup(_span("BIG ORDER: SERVE THE ORDERS BEHIND IT FIRST?", WARN_AMBER, True))
        self.prompt_frame.set_label_widget(title)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        self.prompt_label = Gtk.Label(xalign=0)
        self.prompt_label.set_line_wrap(True)
        box.pack_start(self.prompt_label, False, False, 0)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        accept = Gtk.Button(label="Serve the orders behind it first")
        decline = Gtk.Button(label="Keep first come, first served")
        buttons.pack_start(accept, False, False, 0)
        buttons.pack_start(decline, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        hint = Gtk.Label(xalign=0)
        hint.set_line_wrap(True)
        hint.set_markup(_span("Delivery does not wait for an answer: until someone answers, orders are served first "
                              "come, first served. This goes away once it no longer applies.", DIM))
        box.pack_start(hint, False, False, 0)
        self.prompt_frame.add(box)
        self.prompt_frame.set_no_show_all(True)
        box.show_all()
        title.show()
        accept.connect("clicked", lambda _b: self.answer(True))
        decline.connect("clicked", lambda _b: self.answer(False))
        self.prompt_order: Optional[int] = None
        return self.prompt_frame

    # -- small helpers -----------------------------------------------------------------------------

    def _name_matches(self, _completion, key: str, it, _data=None) -> bool:
        """A saved name matches when it, or one of its words, starts with what was typed (any capitals)."""
        name = (self.name_store[it][0] or "").casefold()
        key = key.casefold().strip()
        return bool(key) and (name.startswith(key) or any(w.startswith(key) for w in name.split()))

    def say(self, text: str, colour: Optional[str] = None, bold: bool = False) -> None:
        self.note.set_markup(_span(text, colour, bold) if text else "")

    def tell(self, ok: bool, text: str) -> None:
        """The line under the queue: the result of a cancel or an answer."""
        self.result.set_markup(_span(text, OK_GREEN if ok else BAD_RED, True))

    def _clear_suggestions(self) -> None:
        for child in self.suggest_row.get_children():
            self.suggest_row.remove(child)

    def _reset_steps(self) -> None:
        self._clear_suggestions()
        self.add_row.hide()
        self.dup_row.hide()
        self.pending = {}

    def ask(self, title: str, detail: str, buttons) -> int:
        """A question in a dialog; ``buttons`` is a list of (label, response id). Returns the response id."""
        Gtk = self.Gtk
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE, text=title)
        dialog.format_secondary_text(detail)
        for label, response in buttons:
            dialog.add_button(label, response)
        dialog.set_default_response(buttons[0][1])
        response = dialog.run()
        dialog.destroy()
        return response

    def refresh_names(self) -> List[str]:
        try:
            names = self.users.names()
        except ku.UserError as exc:
            names = []
            self.say(str(exc), BAD_RED, True)
        if [r[0] for r in self.name_store] != names:
            self.name_store.clear()
            for name in names:
                self.name_store.append([name])
        return names

    # -- ordering -----------------------------------------------------------------------------------

    def order_clicked(self, _widget=None) -> None:
        typed = " ".join(self.name_entry.get_text().split())
        qty = self.qty_spin.get_value_as_int()
        self._reset_steps()
        if not typed:
            self.say("Type a name first.", WARN_AMBER, True)
            return
        found, similar = lad.lookup(self.users, typed)
        if found is not None:
            self.place(found, qty, False)
            return
        Gtk = self.Gtk
        head = Gtk.Label(xalign=0)
        head.set_markup(_span(f"No saved name “{typed}”.", WARN_AMBER, True)
                        + (_span("  Did you mean:", DIM) if similar else ""))
        self.suggest_row.pack_start(head, False, False, 0)
        for name in similar:
            button = Gtk.Button(label=f"{name}?")
            button.set_tooltip_text(f"Put {name} in the name box; then press Order.")
            button.connect("clicked", lambda _b, n=name: self.pick(n))
            self.suggest_row.pack_start(button, False, False, 0)
        add_button = Gtk.Button(label=f"Add {typed}…")
        add_button.set_tooltip_text("Opens a box with the name as typed, to check it before it is saved.")
        add_button.connect("clicked", lambda _b, t=typed, q=qty: self.start_add(t, q))
        self.suggest_row.pack_start(add_button, False, False, 12)
        self.suggest_row.show_all()
        self.say("")

    def pick(self, name: str) -> None:
        self.name_entry.set_text(name)
        self._reset_steps()
        self.say(f"Press Order to order for {name}.", DIM)

    def start_add(self, typed: str, qty: int) -> None:
        """The Add step: an editable box prefilled with what was typed."""
        self._clear_suggestions()
        self.pending = {"qty": qty, "typed": typed}
        self.add_entry.set_text(typed)
        self.add_save.set_label(f"Save and order {qty}")
        self.dup_row.hide()
        self.add_row.show()
        self.add_entry.grab_focus()
        self.add_entry.set_position(-1)
        self.say("")

    def add_saved(self, _widget=None) -> None:
        if not self.pending:
            return
        name, saved, problem = lad.name_check(self.users, self.add_entry.get_text())
        if problem:
            self.say(problem, BAD_RED, True)
            return
        if saved is not None:       # already saved in other capitals: ask before using it
            self.pending["saved"] = saved
            self.dup_label.set_markup(_span(lad.duplicate_question(name, saved), WARN_AMBER, True))
            self.add_row.hide()
            self.dup_row.show()
            return
        qty = int(self.pending["qty"])
        self.place(name, qty, True)

    def dup_yes(self, _button=None) -> None:
        saved, qty = self.pending.get("saved"), self.pending.get("qty")
        if saved is None or qty is None:
            return
        self.place(str(saved), int(qty), False)

    def dup_no(self, _button=None) -> None:
        """No: back to the text box to change the name."""
        self.pending.pop("saved", None)
        self.dup_row.hide()
        self.add_row.show()
        self.add_entry.grab_focus()

    def place(self, name: str, qty: int, new: bool, choice: str = "") -> None:
        result = self.queue.place(self.users, name, qty, self.by, new=new, choice=choice)
        if result.needs == bo.CHECK_PARTIAL and result.check is not None:
            free = result.check.free
            response = self.ask(f"Only {free} of {qty} beers are free in the fridge now",
                                f"Order all {qty}: {free} now and the other {qty - free} when the fridge is "
                                f"restocked. Or order only {free}.",
                                [("Cancel", self.Gtk.ResponseType.CANCEL), (f"Order only {free}", 2),
                                 (f"Order {free} now, the rest later", 1)])
            if response == 1:
                result = self.queue.place(self.users, name, qty, self.by, new=new, choice=bo.CHOICE_PARTIAL)
            elif response == 2:
                result = self.queue.place(self.users, name, free, self.by, new=new)
            else:
                self.say("Not ordered.", DIM)
                return
        if result.needs == bo.CHECK_LIMITED:
            response = self.ask("No beer in the fridge is free for new orders", result.message,
                                [("Cancel", self.Gtk.ResponseType.CANCEL), ("Order 1 beer", 1)])
            if response != 1:
                self.say("Not ordered.", DIM)
                return
            result = self.queue.place(self.users, name, 1, self.by, new=new)
        if result.needs:            # the fridge changed while the question was open
            self.say(result.message + " Press Order again.", WARN_AMBER, True)
            return
        self.say(result.message, OK_GREEN if result.ok else BAD_RED, True)
        if result.ok:
            self.name_entry.set_text("")
            self.qty_spin.set_value(1)
            self._reset_steps()
            self.changed()
        self.refresh(force=True)

    # -- the queue ----------------------------------------------------------------------------------

    def cancel(self, row: bo.Row) -> None:
        detail = (f"{row.delivered} of {row.ordered} delivered. If a beer is being dispensed it finishes first; "
                  "then the order is cancelled and the beer train released.")
        if self.ask(f"Cancel order {row.id} for {row.name}?", detail,
                    [("Keep the order", self.Gtk.ResponseType.CANCEL), ("Cancel the order", 1)]) != 1:
            return
        try:
            self.tell(True, self.queue.cancel(row.id, self.by))
        except (ku.UserError, OSError) as exc:
            self.tell(False, f"Not cancelled: {exc}")
        self.changed()
        self.refresh(force=True)

    def requeue(self, row: bo.Row) -> None:
        if not self.admin():
            self.tell(False, "Admin mode is off: nothing was changed.")
            return
        if self.ask(f"Put order {row.id} back in the queue?",
                    "Only after the beer train and the elevator were checked for beer.",
                    [("Not yet", self.Gtk.ResponseType.CANCEL), ("Put it back", 1)]) != 1:
            return
        if not self.admin():       # the question may have been open past the idle re-lock
            self.tell(False, "Admin mode is off: nothing was changed.")
            return
        try:
            self.tell(True, self.queue.requeue(row.id, lad.order_by(self.pi_user, "Orders tab, admin mode")))
        except (ku.UserError, OSError) as exc:
            self.tell(False, f"Not changed: {exc}")
        self.refresh(force=True)

    def answer(self, accept: bool) -> None:
        if self.prompt_order is None:
            return
        try:
            self.tell(True, self.queue.answer_big_order(self.prompt_order, accept, self.by))
        except (ku.UserError, OSError) as exc:
            self.tell(False, str(exc))
        self.refresh(force=True)

    def _cell(self, text: str, column: int, row: int, colour: Optional[str] = None, bold: bool = False,
              xalign: float = 0.0) -> None:
        label = self.Gtk.Label(xalign=xalign)
        label.set_markup(_span(text, colour, bold))
        if column == 7:
            label.set_line_wrap(True)
            label.set_max_width_chars(60)
        self.grid.attach(label, column, row, 1, 1)

    def refresh(self, force: bool = False) -> None:
        try:
            state = self.queue.load()
        except ku.UserError as exc:
            self.fridge_label.set_markup(_span(str(exc), BAD_RED, True))
            return
        fridge = self.queue.fridge_line()
        colour = DIM if not state.fridge.known else (BAD_RED if (state.available() or 0) <= 0 else None)
        self.fridge_label.set_markup(_span("FRIDGE: ", None, True) + _span(fridge, colour, not state.fridge.known))
        self.queue_note.set_markup(_span(lad.queue_heading(self.queue), DIM))
        prompt = bo.big_order_prompt(state)
        self.prompt_order = prompt.order if prompt is not None else None
        if prompt is not None:
            self.prompt_label.set_markup(_esc(prompt.text()))
        self.prompt_frame.set_visible(prompt is not None)
        rows = bo.rows(state, self.queue.delivery_built)
        admin = self.admin()
        key = [r for r in rows] + [admin]
        if force or key != self.shown_rows:
            self.shown_rows = key
            self._draw(rows, admin)
        done = bo.finished_rows(state)
        if done:
            lines = [f"{o.id} {o.name}: {o.state}, {o.delivered} of {o.ordered}" for o in done]
            self.finished.set_markup(_span("RECENTLY FINISHED: ", DIM, True) + _span(" · ".join(lines), DIM))
        else:
            self.finished.set_markup("")
        if self.queue.problems:
            self.tell(False, "; ".join(self.queue.problems))
            self.queue.problems.clear()

    def _draw(self, rows: List[bo.Row], admin: bool) -> None:
        Gtk = self.Gtk
        for child in self.grid.get_children():
            self.grid.remove(child)
        for column, heading in enumerate(self.COLUMNS):
            self._cell(heading, column, 0, DIM, True, 1.0 if column in (2, 3, 4) else 0.0)
        if not rows:
            self._cell("No open orders.", 1, 1, DIM)
        for index, row in enumerate(rows, 1):
            colour = BAD_RED if row.attention else (OK_GREEN if row.state in (bo.IN_PROGRESS,) or
                                                   row.state.startswith("dispensing") else None)
            self._cell(row.position, 0, index, None, True)
            self._cell(row.name, 1, index, None, True)
            self._cell(str(row.ordered), 2, index, xalign=1.0)
            self._cell(str(row.delivered), 3, index, xalign=1.0)
            self._cell(str(row.outstanding), 4, index, None, True, 1.0)
            self._cell(row.state, 5, index, colour, row.attention)
            self._cell(row.train, 6, index)
            self._cell(row.note, 7, index, BAD_RED if row.attention else DIM)
            buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            if row.can_cancel:
                cancel = Gtk.Button(label="Cancel…")
                cancel.set_tooltip_text("Asks first. A beer being dispensed finishes before the cancel takes effect.")
                cancel.connect("clicked", lambda _b, r=row: self.cancel(r))
                buttons.pack_start(cancel, False, False, 0)
            if row.can_requeue and admin:
                back = Gtk.Button(label="Put back in queue…")
                back.connect("clicked", lambda _b, r=row: self.requeue(r))
                buttons.pack_start(back, False, False, 0)
            self.grid.attach(buttons, 8, index, 1, 1)
        self.grid.show_all()


def add_user_dialog(Gtk, window, users: ku.Users, by: str, allowed: Callable[[], bool]) -> Tuple[bool, str]:
    """Users & totals tab, admin mode: ask for a new name and save it (audited). The same check as ordering:
    a name already saved in other capitals is refused with its saved spelling. (ok, message)."""
    dialog = Gtk.Dialog(title="Add user", transient_for=window, modal=True)
    dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)
    box = dialog.get_content_area()
    box.set_spacing(6)
    box.set_border_width(10)
    box.pack_start(Gtk.Label(label="Name (capitals are kept as typed):", xalign=0), False, False, 0)
    entry = Gtk.Entry()
    entry.set_width_chars(36)
    entry.set_activates_default(True)
    box.pack_start(entry, False, False, 0)
    note = Gtk.Label(xalign=0)
    note.set_line_wrap(True)
    box.pack_start(note, False, False, 0)
    dialog.show_all()
    try:
        while True:
            if dialog.run() != Gtk.ResponseType.OK:
                return False, ""
            name, saved, problem = lad.name_check(users, entry.get_text())
            if problem:
                note.set_markup(_span(problem, BAD_RED, True))
                continue
            if saved is not None:
                note.set_markup(_span(f"{name} is already saved as {saved}. Type a different name.", BAD_RED, True))
                continue
            if not allowed():          # admin mode may have re-locked while the dialog was open
                return False, "Admin mode is off: nothing was changed. Type sudo on the Console tab."
            try:
                return True, f"Added {users.add(name, by=by, audited=True)}."
            except (ku.UserError, OSError) as exc:
                note.set_markup(_span(str(exc), BAD_RED, True))
    finally:
        dialog.destroy()


def run_gui(args, clock: Callable[[], float] = time.time) -> int:
    snapshot_admin = bool(getattr(args, "snapshot_admin", False))
    refused = lad.check_tab_arg(args.tab, args.snapshot is not None, snapshot_admin)
    if refused:
        print(f"KITT Link Monitor: {refused}", file=sys.stderr)
        return 2
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
    except (ImportError, ValueError) as exc:
        print(f"KITT Link Monitor: the graphical window needs GTK 3 (python3-gi): {exc}", file=sys.stderr)
        return 1
    try:    # the terminal widget for the supervised lap (gir1.2-vte-2.91); lxterminal is used without it
        gi.require_version("Vte", "2.91")
        from gi.repository import Vte
    except (ImportError, ValueError):
        Vte = None
    if args.snapshot is None and not Gtk.init_check(sys.argv)[0]:
        print("KITT Link Monitor: no display for the graphical window", file=sys.stderr)
        return 1
    try:
        state, source, log, ports = lm.prepare(args, clock)
    except lm.SetupError as exc:
        print(exc, file=sys.stderr)
        return 1

    plan_text = ""
    if state.layout is not None:
        diagram = state.layout.diagram
        try:
            if diagram.plan is None:
                raise lp.PlanError("diagram.toml names no plan SVG")
            plan_text = lp.load_plan(diagram.plan, diagram)
        except lp.PlanError as exc:
            state.layout_error = f"plan not drawn: {exc}"

    class PlanView(Gtk.ScrolledWindow):
        """Shows the recoloured SVG, rendered to fit the space it is given and centred. A scrolled
        window with external scrolling lets the space shrink as well as grow (the picture never
        asks for more room than it has)."""

        def __init__(self, on_click: Optional[Callable[[float, float], None]] = None) -> None:
            super().__init__()
            self.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
            self.set_shadow_type(Gtk.ShadowType.NONE)
            self.image = Gtk.Image()
            box = Gtk.EventBox()
            box.add(self.image)
            self.add(box)
            self.svg = ""
            self._size = (0, 0)
            self._shown: Tuple[str, Tuple[int, int]] = ("", (0, 0))
            self._scale = 1.0
            self._drawn = (0, 0)       # pixel size of the picture as drawn
            self._on_click = on_click
            if on_click is not None:
                box.connect("button-press-event", self._clicked)
            self.connect("size-allocate", self._on_size)

        def _clicked(self, widget, event) -> bool:
            """Turn a click into drawing units (the picture is centred in the box)."""
            alloc = widget.get_allocation()
            left = (alloc.width - self._drawn[0]) / 2
            top = (alloc.height - self._drawn[1]) / 2
            if self._scale > 0:
                self._on_click((event.x - left) / self._scale, (event.y - top) / self._scale)
            return True

        def set_svg(self, svg: str) -> None:
            self.svg = svg
            self._render()

        def _on_size(self, _widget, alloc) -> None:
            size = (alloc.width, alloc.height)
            if size != self._size:
                self._size = size
                GLib.idle_add(self._render)

        def _render(self) -> bool:
            width, height = self._size
            if not self.svg or width < 10 or height < 10 or self._shown == (self.svg, self._size):
                return False
            self._shown = (self.svg, self._size)
            loader = GdkPixbuf.PixbufLoader.new_with_type("svg")

            def size_prepared(_loader, w, h):
                scale = min((width - 2) / max(w, 1), (height - 2) / max(h, 1))
                self._scale = scale
                self._drawn = (max(1, int(w * scale)), max(1, int(h * scale)))
                _loader.set_size(*self._drawn)

            loader.connect("size-prepared", size_prepared)
            try:
                loader.write(self.svg.encode("utf-8"))
                loader.close()
                self.image.set_from_pixbuf(loader.get_pixbuf())
            except GLib.Error:
                pass
            return False

    class Pane(Gtk.Frame):
        def __init__(self, link: str) -> None:
            super().__init__()
            self.link = link
            title = Gtk.Label(xalign=0)
            title.set_markup(_span(lm.TITLES[link], None, True))
            self.set_label_widget(title)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_border_width(4)
            self.holder = Gtk.Label(xalign=0)
            self.holder.set_ellipsize(Pango.EllipsizeMode.END)
            box.pack_start(self.holder, False, False, 0)
            self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
            # Long lines wrap, indented under the line text, so nothing needs sideways scrolling.
            self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            layout = self.view.create_pango_layout(lm.fmt_ts(0.0) + " → ")
            indent = layout.get_pixel_size()[0]
            self.view.set_left_margin(4)
            self.view.set_indent(-indent)
            buf = self.view.get_buffer()
            for name, colour in TEXT_COLOURS.items():
                buf.create_tag(name, foreground=colour, weight=Pango.Weight.BOLD if name == "refused" else Pango.Weight.NORMAL)
            buf.create_tag("ts", foreground=DIM)
            buf.create_tag("dim", foreground=DIM)
            buf.create_tag("meaning", foreground="#202020")
            buf.create_tag("reader", foreground=READER_COLOUR)
            self.end = buf.create_mark("end", buf.get_end_iter(), False)
            self.scroll = Gtk.ScrolledWindow()
            self.scroll.add(self.view)
            box.pack_start(self.scroll, True, True, 0)
            self.shown_key = None       # (filter, paused) the text was built for
            self.last_seq = 0           # newest event shown
            self.lines = 0              # event lines in the buffer (0: the "no traffic" note)
            self.unseen = 0             # lines added while scrolled up
            self.marks = ("", "")
            self.counts = Gtk.Label(xalign=1)
            box.pack_start(self.counts, False, False, 0)
            self.add(box)

        def following(self) -> bool:
            """True while the view is at (or near) the newest line, so new lines should keep it there."""
            adj = self.scroll.get_vadjustment()
            return adj.get_value() >= adj.get_upper() - adj.get_page_size() - 40

        def refresh(self, state: lm.MonitorState) -> None:
            text, style = state.holders[self.link]
            counts = state.counts[self.link]
            count_text = f"tx {counts['tx']} · rx {counts['rx']} · refused {counts['refused']}"
            action, events = new_events(self.shown_key, self.last_seq, state, self.link)
            buf = self.view.get_buffer()
            follow = action == "rebuild" or self.following()
            if action == "rebuild" or (action == "append" and self.lines == 0):
                self.shown_key = (state.filter, state.paused)
                buf.set_text("")
                self.lines = 0
                self.unseen = 0
                if not events:
                    buf.insert_with_tags_by_name(buf.get_end_iter(), EMPTY_NOTES[self.link], "dim")
            for event in events:
                if self.lines:
                    buf.insert(buf.get_end_iter(), "\n")
                for run, tag in event_runs(event):
                    buf.insert_with_tags_by_name(buf.get_end_iter(), run, tag)
                self.lines += 1
                self.last_seq = max(self.last_seq, event.seq)
            if events and not follow:
                self.unseen += len(events)
            elif follow:
                self.unseen = 0
            # Trim the oldest lines, but not while someone is reading back (the text would shift).
            extra = self.lines - PANE_LINES
            if extra > 0 and (follow or extra > PANE_LINES):
                buf.delete(buf.get_start_iter(), buf.get_iter_at_line(extra))
                self.lines -= extra
            if events and follow:
                buf.move_mark(self.end, buf.get_end_iter())
                # Newest line at the bottom (once the view has laid it out).
                GLib.idle_add(lambda: (self.view.scroll_to_mark(self.end, 0.0, True, 0.0, 1.0), False)[1])
            if self.unseen and not self.following():
                count_text = f"↓ {self.unseen} newer line(s) below · " + count_text
            else:
                self.unseen = 0
            marks = (_span(text, HOLDER_COLOURS.get(style, DIM), style.startswith("bold")), _span(count_text, DIM))
            if marks != self.marks:     # relabel only on change
                self.marks = marks
                self.holder.set_markup(marks[0])
                self.counts.set_markup(marks[1])

    # -- the window --
    window = Gtk.OffscreenWindow() if args.snapshot is not None else Gtk.Window(title="KITT LINK")
    if args.snapshot is not None:
        window.set_size_request(*DEFAULT_SIZE)
    else:
        window.set_default_size(*DEFAULT_SIZE)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    outer.set_border_width(6)
    window.add(outer)

    status_label = Gtk.Label(xalign=0)
    facts_label = Gtk.Label(xalign=0)
    facts_label.set_ellipsize(Pango.EllipsizeMode.END)
    # Along the top, on every tab: the status line, and the MUTE button with what it reaches.
    top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    top_bar.pack_start(status_label, True, True, 0)
    mute_label = Gtk.Label(xalign=1)
    mute_label.set_ellipsize(Pango.EllipsizeMode.START)
    top_bar.pack_start(mute_label, False, False, 0)
    mute_button = Gtk.ToggleButton()
    mute_button_label = Gtk.Label()
    mute_button.add(mute_button_label)
    top_bar.pack_start(mute_button, False, False, 0)
    outer.pack_start(top_bar, False, False, 0)
    outer.pack_start(facts_label, False, False, 0)
    # The admin mode banner: shown only while admin mode is on, with the way out.
    banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    banner.get_style_context().add_class("kitt-admin")
    banner.set_border_width(0)
    banner_label = Gtk.Label(xalign=0)
    banner_label.set_margin_start(10)
    banner.pack_start(banner_label, True, True, 0)
    leave_button = Gtk.Button(label="Leave admin mode")
    leave_button.set_tooltip_text("Turns admin mode off now and hides the admin tabs (same as exit in the Console).")
    leave_button.set_margin_top(3)
    leave_button.set_margin_bottom(3)
    leave_button.set_margin_end(6)
    banner.pack_start(leave_button, False, False, 0)
    banner.set_no_show_all(True)
    banner_label.show()
    leave_button.show()
    outer.pack_start(banner, False, False, 0)
    css = Gtk.CssProvider()
    css.load_from_data(b"button.kitt-stop { background-image: none; background-color: #C62828; color: #FFFFFF; }"
                       b" button.kitt-stop:disabled { background-color: #E0B4B4; }"
                       b" button.kitt-muted { background-image: none; background-color: #B45309; color: #FFFFFF; }"
                       b" box.kitt-admin { background-color: #6A1B9A; border-radius: 4px; }")
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    notebook = Gtk.Notebook()
    outer.pack_start(notebook, True, True, 0)
    halves = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, homogeneous=True)
    halves.set_border_width(4)
    notebook.append_page(halves, Gtk.Label(label=TAB_TITLES["monitor"]))

    top = Gtk.Frame()
    top_title = Gtk.Label(xalign=0)
    top.set_label_widget(top_title)
    top_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    top_box.set_border_width(4)
    plan_view = PlanView()
    top_box.pack_start(plan_view, True, True, 0)
    side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    side.set_size_request(SIDE_WIDTH, -1)
    side_label = Gtk.Label(xalign=0, yalign=0)
    side_label.set_line_wrap(True)
    side_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    side_scroll = Gtk.ScrolledWindow()      # so the list never makes the window taller than the screen
    side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    side_scroll.set_shadow_type(Gtk.ShadowType.NONE)
    side_scroll.add(side_label)
    side.pack_start(side_scroll, True, True, 0)
    watch_label = Gtk.Label(xalign=0)
    watch_label.set_line_wrap(True)
    side.pack_end(watch_label, False, False, 0)
    top_box.pack_start(side, False, False, 0)
    # The key: a column of its own beside the list, outside any scrolled window, so the window
    # cannot hide it at any size (it is part of the window's minimum size).
    key_label = Gtk.Label(xalign=0, yalign=0)
    key_label.set_markup(key_markup(state))
    top_box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
    top_box.pack_start(key_label, False, False, 0)
    # -- the locomotives under the plan: single click highlights, double click controls --
    data_dir = pathlib.Path(args.data_dir)
    overrides_path = data_dir / llo.OVERRIDES.name
    roster, roster_problem = llo.load_roster(overrides=overrides_path)
    route_names: Dict[int, str] = {}      # route id -> descriptive name (filled with the Test & routes tab's routes)
    top_v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    top_v.pack_start(top_box, True, True, 0)
    loco_head = Gtk.Label(xalign=0)
    loco_head.set_markup(_span("LOCOMOTIVES", None, True) + "   "
                         + _span("click: show it and its clear path ahead · double-click: control it · Esc: clear"
                                 " · point at a row: its history", DIM))
    top_v.pack_start(loco_head, False, False, 0)
    # picture, cab, loco, speed, direction, route, control, control colour, where, last report, type,
    # history tooltip (markup)
    loco_store = Gtk.ListStore(GdkPixbuf.Pixbuf, int, str, str, str, str, str, str, str, str, str, str)
    loco_table = Gtk.TreeView(model=loco_store)
    loco_table.set_tooltip_column(11)       # each row: the loco's model, train type and history
    picture_column = Gtk.TreeViewColumn("", Gtk.CellRendererPixbuf(), pixbuf=0)
    loco_table.append_column(picture_column)
    for index, heading in ((2, "Loco"), (10, "Type · priority"), (3, "Speed"), (4, "Dir"), (5, "Automated route"),
                           (6, "Control"), (8, "Where"), (9, "Last report")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index == 6:
            column.add_attribute(renderer, "foreground", 7)
            renderer.set_property("weight", Pango.Weight.BOLD)
        column.set_resizable(True)
        column.set_expand(index in (5, 6))
        loco_table.append_column(column)
    loco_scroll = Gtk.ScrolledWindow()
    loco_scroll.set_size_request(-1, LOCO_STRIP_HEIGHT)
    loco_scroll.add(loco_table)
    top_v.pack_start(loco_scroll, False, False, 0)
    loco_info = Gtk.Label(xalign=0)
    loco_info.set_line_wrap(True)
    loco_info.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    top_v.pack_start(loco_info, False, False, 0)
    top.add(top_v)
    pictures: Dict[str, Optional[object]] = {}

    def picture(path: Optional[str]):
        if path is None:
            return None
        if path not in pictures:
            try:
                pictures[path] = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 84, 24)
            except GLib.Error:
                pictures[path] = None
        return pictures[path]

    def loco_selected(selection) -> None:
        model, it = selection.get_selected()
        ui["loco"] = model[it][1] if it is not None else None
        ui["note"] = ""
        refresh(clock(), force=True)

    def loco_activated(_view, path, _column) -> None:
        open_throttle(loco_store[path][1])

    loco_table.get_selection().connect("changed", loco_selected)
    loco_table.connect("row-activated", loco_activated)
    halves.pack_start(top, True, True, 0)

    bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
    panes: Dict[str, Pane] = {link: Pane(link) for link in lt.LINKS}
    for link in lt.LINKS:
        bottom.pack_start(panes[link], True, True, 0)
    halves.pack_start(bottom, True, True, 0)

    ui = {"sensor": None, "device": None, "job": None, "loco": None, "tab": TABS.index(args.tab),
          "wiring": "power", "note": "", "route": None, "user": None, "editing": None}

    def open_throttle(cab: int) -> None:
        """The Throttle window is its own program: KITT LINK only starts it and never sends anything."""
        import importlib.util
        import subprocess

        if importlib.util.find_spec("services.pi_services.throttle_gui") is None:
            ui["note"] = (f"Control {cab}: the Throttle window is not built yet (next update; it starts in dry "
                          "run, sending nothing until it is armed).")
        else:
            subprocess.Popen([sys.executable, "-m", "services.pi_services.throttle_gui", "--loco", str(cab)],
                             cwd=str(lm.REPO), start_new_session=True)
            ui["note"] = f"Opening the Throttle window for {cab}."
        refresh(clock(), force=True)
    system: Optional[ls.System] = None
    system_error = ""
    try:
        system = ls.load_system(args.system)
    except ls.SystemError_ as exc:
        system_error = f"system drawing not shown: {exc}"

    def detail_panel() -> Tuple[Gtk.Widget, Gtk.Label]:
        label = Gtk.Label(xalign=0, yalign=0)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_selectable(True)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_size_request(DETAIL_WIDTH, -1)
        scroll.add(label)
        frame = Gtk.Frame()
        frame.add(scroll)
        label.set_margin_start(8)
        label.set_margin_end(8)
        label.set_margin_top(6)
        return frame, label

    # -- Sensors tab: a table, and the selected sensor's details beside it --
    sensors_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    sensors_page.set_border_width(6)
    # key, name, where, status, now, last report, before that, status colour
    sensor_store = Gtk.ListStore(str, str, str, str, str, str, str, str)
    sensor_table = Gtk.TreeView(model=sensor_store)
    for index, heading in enumerate(("Sensor", "Where", "Status", "Now", "Last report", "Before that"), 1):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index in (3, 4):
            column.add_attribute(renderer, "foreground", 7)
            renderer.set_property("weight", Pango.Weight.BOLD)
        if index == 4:
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column.set_expand(True)
        column.set_resizable(True)
        sensor_table.append_column(column)
    table_scroll = Gtk.ScrolledWindow()
    table_scroll.add(sensor_table)
    sensors_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    sensors_note = Gtk.Label(xalign=0)
    sensors_note.set_markup(_span("Every sensor KITT knows about. Grey = PLACEHOLDER (not wired yet). "
                                  "Select a row for details. View only.", DIM))
    sensors_left.pack_start(sensors_note, False, False, 0)
    sensors_left.pack_start(table_scroll, True, True, 0)
    sensors_page.pack_start(sensors_left, True, True, 0)
    sensor_frame, sensor_detail = detail_panel()
    sensors_page.pack_start(sensor_frame, False, False, 0)
    notebook.append_page(sensors_page, Gtk.Label(label=TAB_TITLES["sensors"]))

    def sensor_selected(selection) -> None:
        model, it = selection.get_selected()
        ui["sensor"] = model[it][0] if it is not None else None
        refresh(clock(), force=True)

    sensor_table.get_selection().connect("changed", sensor_selected)

    # -- System tab: the drawing, and the clicked device's details beside it --
    def system_clicked(x: float, y: float) -> None:
        if system is not None:
            ui["device"] = ls.device_at(system, x, y)
            refresh(clock(), force=True)

    system_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    system_page.set_border_width(6)
    system_view = PlanView(on_click=system_clicked)
    system_page.pack_start(system_view, True, True, 0)
    system_frame, system_detail = detail_panel()
    system_page.pack_start(system_frame, False, False, 0)
    notebook.append_page(system_page, Gtk.Label(label=TAB_TITLES["system"]))

    # -- Wiring tab: power or logic, static drawings from the system description --
    wiring_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    wiring_page.set_border_width(6)
    wiring_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    power_button = Gtk.RadioButton.new_with_label(None, "Power wiring")
    logic_button = Gtk.RadioButton.new_with_label_from_widget(power_button, "Logic wiring")
    wiring_bar.pack_start(power_button, False, False, 0)
    wiring_bar.pack_start(logic_button, False, False, 0)
    wiring_note = Gtk.Label(xalign=0)
    wiring_note.set_markup(_span("DRAFT WITH PLACEHOLDERS: do not wire from this. ", "#B45309", True)
                           + _span(f"Fill it in: {ls.DEFAULT_SYSTEM.relative_to(ls.REPO)}", DIM))
    wiring_bar.pack_start(wiring_note, False, False, 12)
    wiring_page.pack_start(wiring_bar, False, False, 0)
    wiring_view = PlanView()
    wiring_page.pack_start(wiring_view, True, True, 0)
    # number, from, to, what, status, colour
    wire_store = Gtk.ListStore(str, str, str, str, str, str)
    wire_table = Gtk.TreeView(model=wire_store)
    for index, heading in enumerate(("No.", "From", "To", "What (pins, voltage, wire)", "Status")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index, foreground=5)
        column.set_resizable(True)
        column.set_expand(index == 3)
        wire_table.append_column(column)
    wire_scroll = Gtk.ScrolledWindow()
    wire_scroll.set_size_request(-1, 230)
    wire_scroll.add(wire_table)
    wiring_page.pack_start(wire_scroll, False, False, 0)
    notebook.append_page(wiring_page, Gtk.Label(label=TAB_TITLES["wiring"]))

    def wiring_toggled(button) -> None:
        if button.get_active():
            ui["wiring"] = "power" if button is power_button else "logic"
            refresh(clock(), force=True)

    power_button.connect("toggled", wiring_toggled)
    logic_button.connect("toggled", wiring_toggled)

    # -- Schedule tab: every timed or automatic job, and the train it drives --
    schedule_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    schedule_page.set_border_width(6)
    # key, name, kind, train, when, next, last, status, status colour
    job_store = Gtk.ListStore(str, str, str, str, str, str, str, str, str)
    job_table = Gtk.TreeView(model=job_store)
    for index, heading in enumerate(("Job", "Kind", "Train", "When", "Next", "Last run", "Status"), 1):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index == 7:
            column.add_attribute(renderer, "foreground", 8)
            renderer.set_property("weight", Pango.Weight.BOLD)
        if index in (4, 6):
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column.set_expand(True)
        column.set_resizable(True)
        job_table.append_column(column)
    job_scroll = Gtk.ScrolledWindow()
    job_scroll.add(job_table)
    schedule_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    schedule_note = Gtk.Label(xalign=0)
    schedule_note.set_markup(_span("Every timed or automatic job KITT has, and the train it drives. "
                                   "Select a row for details. View only.", DIM))
    schedule_left.pack_start(schedule_note, False, False, 0)
    schedule_left.pack_start(job_scroll, True, True, 0)
    schedule_page.pack_start(schedule_left, True, True, 0)
    job_frame, job_detail = detail_panel()
    schedule_page.pack_start(job_frame, False, False, 0)
    notebook.append_page(schedule_page, Gtk.Label(label=TAB_TITLES["schedule"]))

    def job_selected(selection) -> None:
        model, it = selection.get_selected()
        ui["job"] = model[it][0] if it is not None else None
        timing["slow"] = 0.0
        refresh(clock(), force=True)

    job_table.get_selection().connect("changed", job_selected)

    # -- users, orders and admin mode (kitt_users, kitt_admin): shared by Statistics, Console and the admin tabs --
    pi_user = getpass.getuser()
    users = ku.Users(data_dir, webapp_data=pathlib.Path(args.webapp_data))
    session = ka.AdminSession(user=pi_user, audit=data_dir / ku.AUDIT_FILE)
    snapshot_admin = snapshot_admin and args.snapshot is not None     # test snapshots only: never admin mode
    admin_ui = {"shown": None, "checking": False, "history": [], "back": 0, "banner": "", "was_on": False,
                "off_said": False}

    def admin_view() -> bool:
        """The admin tabs and banner are shown: admin mode is on (or a --snapshot-admin test picture)."""
        return snapshot_admin or session.is_admin()

    # -- Statistics tab: tiles, order beer, leaderboards, deliveries per train --
    stats_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    stats_page.set_border_width(10)
    tiles_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
    tile_labels = []
    for _ in range(5):
        frame = Gtk.Frame()
        label = Gtk.Label(xalign=0, yalign=0)
        label.set_line_wrap(True)
        label.set_margin_start(10)
        label.set_margin_end(10)
        label.set_margin_top(8)
        label.set_margin_bottom(8)
        frame.add(label)
        tiles_box.pack_start(frame, True, True, 0)
        tile_labels.append(label)
    stats_page.pack_start(tiles_box, False, False, 0)
    # Ordering moved to the Orders tab; this button takes you there.
    to_orders_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    to_orders_button = Gtk.Button(label="Order beer… (Orders tab)")
    to_orders_button.set_tooltip_text("Opens the Orders tab: the Order beer box and the live queue.")
    to_orders_button.connect("clicked", lambda _b: notebook.set_current_page(TABS.index("orders")))
    to_orders_row.pack_start(to_orders_button, False, False, 0)
    to_orders_note = Gtk.Label(xalign=0)
    to_orders_note.set_markup(_span("Orders are placed and followed on the Orders tab; they are counted here.", DIM))
    to_orders_row.pack_start(to_orders_note, False, False, 0)
    stats_page.pack_start(to_orders_row, False, False, 0)
    boards =Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
    board_stores = {}
    for key, heading in (("weekly", "LEADERBOARD · THIS WEEK"), ("all_time", "LEADERBOARD · ALL TIME"),
                         ("trains", "DELIVERIES BY TRAIN")):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title = Gtk.Label(xalign=0)
        title.set_markup(_span(heading, None, True))
        box.pack_start(title, False, False, 0)
        store = Gtk.ListStore(str, str, str)
        table = Gtk.TreeView(model=store)
        names = ("#", "Name", "Beers") if key != "trains" else ("Train", "Deliveries", "Distance")
        for index, name in enumerate(names):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(name, renderer, text=index)
            column.set_expand(index == 1)
            table.append_column(column)
        scroll = Gtk.ScrolledWindow()
        scroll.add(table)
        box.pack_start(scroll, True, True, 0)
        empty = Gtk.Label(xalign=0)
        box.pack_start(empty, False, False, 0)
        boards.pack_start(box, True, True, 0)
        board_stores[key] = (store, empty)
    stats_page.pack_start(boards, True, True, 0)
    stats_footer = Gtk.Label(xalign=0)
    stats_footer.set_line_wrap(True)
    stats_page.pack_start(stats_footer, False, False, 0)
    notebook.append_page(stats_page, Gtk.Label(label=TAB_TITLES["statistics"]))

    # -- Orders tab (everyone): the Order beer box and the live beer queue (OrdersTab, beer_orders.py) --
    queue = bo.BeerQueue(data_dir, beer_trains=lad.beer_trains(roster))

    def orders_changed() -> None:
        timing["slow"] = 0.0          # the Statistics tab counts the new order at its next refresh
        refresh_names()

    orders_tab = OrdersTab(Gtk, Pango, window, users, queue, pi_user, args.snapshot is not None,
                           orders_changed, lambda: session.is_admin())
    notebook.append_page(orders_tab.page, Gtk.Label(label=TAB_TITLES["orders"]))

    def refresh_names() -> None:
        orders_tab.refresh_names()

    # -- Console tab: kitt_admin's few commands; sudo here (and only here) turns admin mode on --
    console_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    console_page.set_border_width(8)
    console_head = Gtk.Label(xalign=0)
    console_head.set_markup(_span("CONSOLE", None, True) + "   "
                            + _span("a few KITT commands: type help. It is not a shell: nothing typed here runs "
                                    "on the Pi.", DIM))
    console_page.pack_start(console_head, False, False, 0)
    console_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
    console_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    console_view.set_left_margin(6)
    console_buf = console_view.get_buffer()
    console_buf.create_tag("cmd", weight=Pango.Weight.BOLD)
    console_buf.create_tag("dim", foreground=DIM)
    console_buf.create_tag("admin", foreground=ADMIN_PURPLE, weight=Pango.Weight.BOLD)
    console_end = console_buf.create_mark("end", console_buf.get_end_iter(), False)
    console_scroll = Gtk.ScrolledWindow()
    console_scroll.add(console_view)
    console_page.pack_start(console_scroll, True, True, 0)
    console_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    console_prompt = Gtk.Label(xalign=0)
    console_entry = Gtk.Entry()
    console_entry.set_has_frame(True)
    console_row.pack_start(console_prompt, False, False, 0)
    console_row.pack_start(console_entry, True, True, 0)
    console_page.pack_start(console_row, False, False, 0)
    console_note = Gtk.Label(xalign=0)
    console_page.pack_start(console_note, False, False, 0)
    notebook.append_page(console_page, Gtk.Label(label=TAB_TITLES["console"]))

    def console_write(lines, tag: Optional[str] = None) -> None:
        for line in lines:
            if console_buf.get_char_count():
                console_buf.insert(console_buf.get_end_iter(), "\n")
            if tag:
                console_buf.insert_with_tags_by_name(console_buf.get_end_iter(), line, tag)
            else:
                console_buf.insert(console_buf.get_end_iter(), line)
        console_buf.move_mark(console_end, console_buf.get_end_iter())
        GLib.idle_add(lambda: (console_view.scroll_to_mark(console_end, 0.0, True, 0.0, 1.0), False)[1])

    def console_prompt_set(prompt: str, hidden: bool) -> None:
        colour = ADMIN_PURPLE if prompt.startswith(ka.Console.ADMIN_PROMPT) else "#202020"
        console_prompt.set_markup(f'<span font_family="monospace" weight="bold" foreground="{colour}">'
                                  f"{_esc(prompt)}</span>")
        console_entry.set_visibility(not hidden)          # the password is never shown
        console_entry.set_input_purpose(Gtk.InputPurpose.PASSWORD if hidden else Gtk.InputPurpose.FREE_FORM)

    def console_show(result: ka.ConsoleResult) -> None:
        if result.action == ka.ACTION_CLEAR:
            console_buf.set_text("")
        tag = "admin" if result.action in (ka.ACTION_ADMIN_ON, ka.ACTION_ADMIN_OFF) else None
        console_write(result.lines, tag)
        console_prompt_set(result.prompt, result.hidden)
        if result.action in (ka.ACTION_ADMIN_ON, ka.ACTION_ADMIN_OFF):
            admin_ui["off_said"] = result.action == ka.ACTION_ADMIN_OFF
            apply_admin_view()
            refresh(clock(), force=True)

    def console_status() -> List[str]:
        now = clock()
        power = state.last.power
        active = state.locos.active(now)
        laps = scan_laps()
        return [f"KITT LINK: {state.status}",
                "Track power, last seen: " + (f"{power.value}, {lm.fmt_age(now - power.ts)}" if power else "not seen"),
                "Locos reported in the last 30 min: " + (", ".join(str(s.cab) for s in active) or "none"),
                "Supervised lap: " + (f"running (pid {', '.join(map(str, laps))})" if laps else "not running"),
                "KITT LINK is not a safety device: look at the layout."]

    def console_order(qty: int, name: str, new: bool) -> str:
        """The Console calls this only once the fridge rules allow the order or the person typed yes to a
        partial order (kitt_admin.Console), so a partial order is accepted here."""
        result = queue.place(users, name, qty, lad.order_by(pi_user, "Console"), new=new, choice=bo.CHOICE_PARTIAL)
        if result.ok:
            orders_changed()
        return result.message

    def console_stats() -> List[str]:
        stats = lst.load_stats(args.data_dir, args.webapp_data)
        lines = [f"Beers: {stats.beers} ({stats.beers_source})"]
        for title, board in (("This week", stats.weekly), ("All time", stats.all_time)):
            top = ", ".join(f"{name} {count}" for name, count in board[:5])
            lines.append(f"{title}: {top or 'none yet'}")
        lines.append(f"Test laps: {stats.laps_completed} completed, {stats.laps_stopped} cancelled or stopped")
        return lines + stats.problems

    console = ka.Console(session, ka.ConsoleData(status=console_status, locos=lambda: lad.loco_lines(roster),
                                                 users=users.names, order=console_order, stats=console_stats,
                                                 order_check=lambda qty: lad.console_order_check(queue, qty)))

    def password_checked(result: ka.ConsoleResult) -> bool:
        admin_ui["checking"] = False
        console_note.set_text("")
        console_entry.set_sensitive(True)
        console_entry.grab_focus()
        console_show(result)
        return False

    def check_password(password: str) -> None:
        """The Pi's check (PAM pauses about 3 s after a wrong password) runs in a thread, so the window keeps
        updating. The password goes to the check once and is not kept, shown or logged."""
        admin_ui["checking"] = True
        console_entry.set_sensitive(False)
        console_note.set_markup(_span("Checking the password with the Pi…", DIM))

        def work(secret: str = password) -> None:
            try:
                result = console.feed(secret)
            except Exception as exc:       # never leave the console waiting
                result = ka.ConsoleResult([f"The password check failed: {exc}"], None, console.prompt())
            GLib.idle_add(password_checked, result)

        threading.Thread(target=work, name="kitt-admin-check", daemon=True).start()

    def console_activate(entry) -> None:
        if admin_ui["checking"]:
            return
        text = entry.get_text()
        entry.set_text("")
        if console.awaiting_password:
            console_write([console.password_prompt()], "dim")       # the prompt only, never what was typed
            check_password(text)
            return
        console_write([console.prompt() + text], "cmd")
        if text.strip():
            admin_ui["history"] = (admin_ui["history"] + [text])[-50:]
        admin_ui["back"] = 0
        console_show(console.feed(text))

    def console_key(entry, event) -> bool:
        name = (Gdk.keyval_name(event.keyval) or "").lower()
        ctrl_c = name == "c" and event.state & Gdk.ModifierType.CONTROL_MASK
        if console.awaiting_password and (name == "escape" or ctrl_c):
            entry.set_text("")
            console_show(console.cancel_password())
            return True
        if console.awaiting_password or name not in ("up", "down"):
            return False
        history = admin_ui["history"]
        if not history:
            return True
        back = admin_ui["back"] + (1 if name == "up" else -1)
        back = max(0, min(len(history), back))
        admin_ui["back"] = back
        entry.set_text(history[-back] if back else "")
        entry.set_position(-1)
        return True

    console_entry.connect("activate", console_activate)
    console_entry.connect("key-press-event", console_key)
    console_write(["KITT LINK console. Type help for the commands.",
                   "It is not a shell: it runs only its own commands, and nothing on the Pi."], "dim")
    console_prompt_set(console.prompt(), False)

    # -- Test & routes tab (admin): routes on the left; the supervised lap's terminal and a live readout on the right --
    routes, route_problems = lro.load_routes()
    route_by_key = {r.key: r for r in routes}
    route_names.update({r.id: r.name for r in routes if r.kind == "ROUTE" and r.in_sketch})
    default_pins = [r.key for r in routes if r.pinned]
    prefs, prefs_problem = ldb.load_prefs(pathlib.Path(args.data_dir) / ldb.PREFS.name)
    debug_page = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
    debug_page.set_border_width(6)
    routes_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    routes_box.set_size_request(580, -1)
    routes_head = Gtk.Label(xalign=0)
    routes_head.set_markup(_span("ROUTES", None, True) + "   "
                           + _span("names: kitt/routes/routes.toml (Pi only, not sent to the CSB1)", DIM))
    routes_box.pack_start(routes_head, False, False, 0)
    pins_bar = Gtk.FlowBox()
    pins_bar.set_selection_mode(Gtk.SelectionMode.NONE)
    pins_bar.set_min_children_per_line(2)
    pins_bar.set_max_children_per_line(3)
    pins_bar.set_homogeneous(True)
    pins_bar.set_column_spacing(6)
    pins_bar.set_row_spacing(4)
    routes_box.pack_start(pins_bar, False, False, 0)
    last_route_label = Gtk.Label(xalign=0)
    last_route_label.set_line_wrap(True)
    last_route_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    routes_box.pack_start(last_route_label, False, False, 0)
    # key, id, name, tooltip, last run, start, start colour
    route_store = Gtk.ListStore(str, str, str, str, str, str, str)
    route_table = Gtk.TreeView(model=route_store)
    route_table.set_tooltip_column(3)
    for index, heading in ((1, "ID"), (2, "Name"), (4, "Last run"), (5, "Start")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index == 5:
            column.add_attribute(renderer, "foreground", 6)
            renderer.set_property("weight", Pango.Weight.BOLD)
        if index in (2, 4):
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column.set_expand(True)
        if index == 2:
            column.set_min_width(250)
        column.set_resizable(True)
        route_table.append_column(column)
    route_scroll = Gtk.ScrolledWindow()
    route_scroll.add(route_table)
    routes_box.pack_start(route_scroll, True, True, 0)
    route_buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    run_button = Gtk.Button(label="Run this route")
    pin_button = Gtk.Button(label="Pin")
    route_buttons.pack_start(run_button, False, False, 0)
    route_buttons.pack_start(pin_button, False, False, 0)
    routes_box.pack_start(route_buttons, False, False, 0)
    route_detail = Gtk.Label(xalign=0, yalign=0)
    route_detail.set_line_wrap(True)
    route_detail.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    route_detail.set_selectable(True)
    detail_scroll = Gtk.ScrolledWindow()
    detail_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    detail_scroll.set_size_request(-1, 220)
    detail_scroll.add(route_detail)
    routes_box.pack_start(detail_scroll, False, False, 0)
    debug_page.pack1(routes_box, False, False)

    debug_right = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
    lap_frame = Gtk.Frame()
    lap_title = Gtk.Label(xalign=0)
    lap_title.set_markup(_span("SUPERVISED TEST LAP", None, True))
    lap_frame.set_label_widget(lap_title)
    lap_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    lap_box.set_border_width(4)
    lap_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    start_lap_button = Gtk.Button(label="▶  Run supervised test lap")
    stop_lap_button = Gtk.Button()
    stop_lap_label = Gtk.Label()
    stop_lap_label.set_markup(_span("■  STOP LAP", None, True, "large"))
    stop_lap_button.add(stop_lap_label)
    stop_lap_button.get_style_context().add_class("kitt-stop")
    stop_lap_button.set_tooltip_text("Sends the lap Ctrl-C: it kills its EX-RAIL tasks, e-stops, turns track power "
                                     "off and reports whether the CSB1 confirmed power off.")
    lap_status = Gtk.Label(xalign=0)
    lap_status.set_line_wrap(True)
    lap_bar.pack_start(start_lap_button, False, False, 0)
    lap_bar.pack_start(stop_lap_button, False, False, 0)
    lap_bar.pack_start(lap_status, True, True, 0)
    lap_box.pack_start(lap_bar, False, False, 0)
    lap_about = Gtk.Label(xalign=0)
    lap_about.set_line_wrap(True)
    lap_about.set_markup(_span("The lap is its own program: it owns the CSB1 port, asks for the checklist, ON and "
                               "GO, and runs its own stop sequence. KITT LINK only starts it and can send it Ctrl-C.",
                               DIM))
    lap_box.pack_start(lap_about, False, False, 0)
    terminal = None
    if Vte is not None and args.snapshot is None:
        terminal = Vte.Terminal()
        terminal.set_scrollback_lines(5000)
        terminal.set_font(Pango.FontDescription("Monospace 11"))
        term_scroll = Gtk.ScrolledWindow()
        term_scroll.add(terminal)
        lap_box.pack_start(term_scroll, True, True, 0)
    else:
        no_term = Gtk.Label(xalign=0, yalign=0)
        no_term.set_line_wrap(True)
        no_term.set_markup(_span("The lap opens in its own terminal window (lxterminal). ", None, True)
                           + _span("To have it here instead, install the terminal widget once:\n"
                                   "    sudo apt install gir1.2-vte-2.91\nthen reopen KITT LINK.", DIM))
        lap_box.pack_start(no_term, True, True, 0)
    lap_frame.add(lap_box)
    debug_right.pack1(lap_frame, True, True)
    # The readout: the CSB1 link on the left; the Mega link over the sensor list on the right. Panes that
    # may shrink, so the long pane titles never make the window wider than the other tabs.
    readout = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
    readout_right = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
    debug_panes: Dict[str, Pane] = {link: Pane(link) for link in lt.LINKS}
    readout.pack1(debug_panes["csb1"], True, True)
    readout_right.pack1(debug_panes["rfid"], True, True)
    sensor_frame_small = Gtk.Frame()
    sensors_title = Gtk.Label(xalign=0)
    sensors_title.set_markup(_span("SENSORS", None, True) + "  " + _span("live; details on the Sensors tab", DIM))
    sensor_frame_small.set_label_widget(sensors_title)
    sensor_mini = Gtk.TreeView(model=sensor_store)    # the same rows as the Sensors tab
    for index, heading in ((1, "Sensor"), (3, "Status"), (4, "Now"), (5, "Last report")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index in (3, 4):
            column.add_attribute(renderer, "foreground", 7)
            renderer.set_property("weight", Pango.Weight.BOLD)
        renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
        column.set_resizable(True)
        column.set_expand(index == 4)
        sensor_mini.append_column(column)
    sensor_mini_scroll = Gtk.ScrolledWindow()
    sensor_mini_scroll.add(sensor_mini)
    sensor_frame_small.add(sensor_mini_scroll)
    readout_right.pack2(sensor_frame_small, True, True)
    readout.pack2(readout_right, True, True)
    debug_right.pack2(readout, True, True)
    debug_page.pack2(debug_right, True, True)

    def split_once(paned, fraction: float) -> None:
        """Put a divider at `fraction` of the space the first time the pane is laid out; then it is the user's."""
        def place(widget, alloc) -> None:
            size = alloc.width if widget.get_orientation() == Gtk.Orientation.HORIZONTAL else alloc.height
            if size > 50:
                widget.set_position(int(size * fraction))
                widget.disconnect(handler[0])
        handler = [paned.connect("size-allocate", place)]

    split_once(readout, 0.5)
    split_once(readout_right, 0.45)
    split_once(debug_right, 0.55)
    notebook.append_page(debug_page, Gtk.Label(label=TAB_TITLES["test"]))

    # -- Users & totals tab (admin): users and totals on the left; backups and the audit log on the right --
    users_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    users_page.set_border_width(6)
    users_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    users_head = Gtk.Label(xalign=0)
    users_head.set_markup(_span("USERS & TOTALS", None, True) + "   "
                          + _span("every change is logged to services/data/admin_audit.jsonl (who, when, before, "
                                  "after); orders are never rewritten", DIM))
    users_head.set_line_wrap(True)
    users_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    add_user_button = Gtk.Button(label="Add user…")
    add_user_button.set_tooltip_text("Save a new name (capitals kept as typed). A name already saved in other "
                                     "capitals is refused. Logged.")
    users_top.pack_start(add_user_button, False, False, 0)
    users_top.pack_start(users_head, True, True, 0)
    users_left.pack_start(users_top, False, False, 0)
    # name, this week, all time, on orders, corrections, note, registered
    user_store = Gtk.ListStore(str, str, str, str, str, str, bool)
    user_table = Gtk.TreeView(model=user_store)
    for index, heading in enumerate(("Name", "This week", "All time", "On orders", "Corrections", "Note")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        column.set_resizable(True)
        column.set_expand(index in (0, 5))
        if index in (1, 2, 4):
            renderer.set_property("xalign", 1.0)
        user_table.append_column(column)
    user_scroll = Gtk.ScrolledWindow()
    user_scroll.add(user_table)
    users_left.pack_start(user_scroll, True, True, 0)
    users_total = Gtk.Label(xalign=0)
    users_left.pack_start(users_total, False, False, 0)
    # Selecting a name shows only "Edit <name>"; rename, correction and delete appear after it is clicked.
    selected_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    edit_title = Gtk.Label(xalign=0)
    selected_bar.pack_start(edit_title, False, False, 0)
    edit_user_button = Gtk.Button(label="Edit")
    edit_user_button.set_tooltip_text("Shows rename, record a correction and delete for this user.")
    edit_user_button.set_no_show_all(True)
    selected_bar.pack_start(edit_user_button, False, False, 0)
    users_left.pack_start(selected_bar, False, False, 0)
    edit_frame = Gtk.Frame()
    edit_frame_title = Gtk.Label(xalign=0)
    edit_frame.set_label_widget(edit_frame_title)
    edit_grid = Gtk.Grid(column_spacing=8, row_spacing=6)
    edit_grid.set_border_width(8)
    rename_entry = Gtk.Entry()
    rename_entry.set_placeholder_text("new name")
    rename_entry.set_hexpand(True)
    rename_button = Gtk.Button(label="Rename")
    delete_button = Gtk.Button(label="Delete user…")
    edit_grid.attach(Gtk.Label(label="Rename to", xalign=0), 0, 0, 1, 1)
    edit_grid.attach(rename_entry, 1, 0, 2, 1)
    edit_grid.attach(rename_button, 3, 0, 1, 1)
    edit_grid.attach(delete_button, 4, 0, 1, 1)
    adjust_spin = Gtk.SpinButton.new_with_range(-ku.MAX_ADJUST, ku.MAX_ADJUST, 1)
    adjust_spin.set_value(0)
    reason_entry = Gtk.Entry()
    reason_entry.set_placeholder_text("reason (required), for example: two beers missed on 9 Dec")
    reason_entry.set_hexpand(True)
    adjust_button = Gtk.Button(label="Record correction")
    edit_grid.attach(Gtk.Label(label="Correct total by", xalign=0), 0, 1, 1, 1)
    edit_grid.attach(adjust_spin, 1, 1, 1, 1)
    edit_grid.attach(reason_entry, 2, 1, 1, 1)
    edit_grid.attach(adjust_button, 3, 1, 2, 1)
    edit_done_button = Gtk.Button(label="Done")
    edit_done_button.set_tooltip_text("Hides these controls again.")
    edit_grid.attach(edit_done_button, 4, 2, 1, 1)
    edit_frame.add(edit_grid)
    edit_frame.set_no_show_all(True)        # shown only after "Edit <name>" is clicked
    edit_grid.show_all()
    edit_frame_title.show()
    users_left.pack_start(edit_frame, False, False, 0)
    users_result = Gtk.Label(xalign=0)
    users_result.set_line_wrap(True)
    users_left.pack_start(users_result, False, False, 0)
    users_page.pack_start(users_left, True, True, 0)

    users_right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    users_right.set_size_request(560, -1)
    backups_head = Gtk.Label(xalign=0)
    backups_head.set_markup(_span("BACKUPS", None, True) + "   "
                            + _span(f"on the Pi, services/data/backups: one a day, kept {kb.KEEP_DAYS} days", DIM))
    users_right.pack_start(backups_head, False, False, 0)
    # name, kind, made, what it holds
    backup_store = Gtk.ListStore(str, str, str, str)
    backup_table = Gtk.TreeView(model=backup_store)
    for index, heading in enumerate(("Backup", "Kind", "Made", "Holds")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        column.set_resizable(True)
        if index == 3:
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column.set_expand(True)
        backup_table.append_column(column)
    backup_table.set_tooltip_column(3)
    backup_scroll = Gtk.ScrolledWindow()
    backup_scroll.add(backup_table)
    users_right.pack_start(backup_scroll, True, True, 0)
    backup_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    backup_now_button = Gtk.Button(label="Backup now")
    restore_button = Gtk.Button(label="Restore selected…")
    backup_bar.pack_start(backup_now_button, False, False, 0)
    backup_bar.pack_start(restore_button, False, False, 0)
    users_right.pack_start(backup_bar, False, False, 0)
    backup_daily = Gtk.Label(xalign=0)
    backup_daily.set_line_wrap(True)
    users_right.pack_start(backup_daily, False, False, 0)
    backup_note = Gtk.Label(xalign=0)
    backup_note.set_line_wrap(True)
    users_right.pack_start(backup_note, False, False, 0)
    audit_head = Gtk.Label(xalign=0)
    audit_head.set_markup(_span("NEWEST ADMIN CHANGES", None, True) + "   "
                          + _span("services/data/admin_audit.jsonl", DIM))
    users_right.pack_start(audit_head, False, False, 6)
    audit_label = Gtk.Label(xalign=0, yalign=0)
    audit_label.set_line_wrap(True)
    audit_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    audit_label.set_selectable(True)
    audit_scroll = Gtk.ScrolledWindow()
    audit_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    audit_scroll.set_size_request(-1, 190)
    audit_scroll.add(audit_label)
    users_right.pack_start(audit_scroll, False, False, 0)
    users_page.pack_start(users_right, False, False, 0)
    notebook.append_page(users_page, Gtk.Label(label=TAB_TITLES["users"]))
    backup_state = {"day": None, "retry": 0.0, "running": False, "note": ""}

    def admin_allowed(result: Gtk.Label) -> bool:
        """Every admin edit first checks that admin mode is still on (it may have re-locked)."""
        if session.is_admin():
            session.touch()
            return True
        result.set_markup(_span("Admin mode is off: nothing was changed. Type sudo on the Console tab.",
                                "#C62828", True))
        apply_admin_view()
        return False

    def users_done(ok: bool, message: str) -> None:
        users_result.set_markup(_span(message, "#1A7F37" if ok else "#C62828", True))
        timing["slow"] = 0.0
        refresh_names()
        refresh(clock(), force=True)

    def confirm(title: str, detail: str, yes: str) -> bool:
        dialog = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE, text=title)
        dialog.format_secondary_text(detail)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, yes, Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    def chosen_user() -> Optional[str]:
        name = ui.get("user")
        row = next((r for r in user_store if r[0] == name), None)
        return name if row is not None and row[6] else None

    def rename_clicked(_button) -> None:
        old = chosen_user()
        if old is None or not admin_allowed(users_result):
            return
        try:
            new = users.rename(old, rename_entry.get_text(), by=session.user)
        except (ku.UserError, OSError) as exc:
            users_done(False, f"Not renamed: {exc}")
            return
        ui["user"] = ui["editing"] = new
        rename_entry.set_text("")
        users_done(True, f"Renamed {old} to {new}. Orders under the old name still count for {new}.")

    def delete_clicked(_button) -> None:
        name = chosen_user()
        if name is None or not admin_allowed(users_result):
            return
        if not confirm(f"Delete {name}?", f"{name} leaves the name box and the leaderboards. Their orders are "
                       "kept and still count in the grand total. Adding the same name again brings them back.",
                       "Delete user"):
            return
        if not admin_allowed(users_result):    # the question may have been open past the idle re-lock
            return
        try:
            users.delete(name, by=session.user)
        except (ku.UserError, OSError) as exc:
            users_done(False, f"Not deleted: {exc}")
            return
        ui["user"] = ui["editing"] = None
        users_done(True, f"Deleted {name} (orders kept).")

    def adjust_clicked(_button) -> None:
        name = chosen_user()
        if name is None or not admin_allowed(users_result):
            return
        delta = adjust_spin.get_value_as_int()
        try:
            record = users.adjust_total(name, delta, reason_entry.get_text(), by=session.user)
        except (ku.UserError, OSError) as exc:
            users_done(False, f"Not recorded: {exc}")
            return
        adjust_spin.set_value(0)
        reason_entry.set_text("")
        users_done(True, f"Correction {record['delta']:+d} for {name} recorded ({record['reason']}).")

    def backup_now_clicked(_button) -> None:
        if not admin_allowed(backup_note):
            return
        try:
            made = kb.backup_now(data_dir, by=session.user)
        except (kb.BackupError, OSError, ValueError) as exc:
            backup_note.set_markup(_span(f"Backup not made: {exc}", "#C62828", True))
            return
        backup_note.set_markup(_span(f"Backup made: {made.name}.", "#1A7F37", True))
        refresh(clock(), force=True)

    def restore_clicked(_button) -> None:
        model, it = backup_table.get_selection().get_selected()
        if it is None or not admin_allowed(backup_note):
            return
        name = model[it][0]
        if not confirm(f"Restore backup {name}?", "The current users, orders, corrections and roster type changes "
                       f"are saved first as a pre-restore backup, then replaced by those in {name}. The audit "
                       "log is never rolled back.", f"Restore {name}"):
            return
        if not admin_allowed(backup_note):     # the question may have been open past the idle re-lock
            return
        try:
            result = kb.restore(name, data_dir, by=session.user)
        except (kb.BackupError, OSError, ValueError) as exc:
            backup_note.set_markup(_span(f"Not restored: {exc}", "#C62828", True))
            return
        text = (f"Restored {result.restored_from} ({', '.join(result.restored) or 'nothing'}). "
                f"The state before is saved as {result.pre_restore.name}.")
        if result.removed:
            text += f" Removed, not in that backup: {', '.join(result.removed)}."
        backup_note.set_markup(_span(text, "#1A7F37", True))
        reload_roster()
        users_done(True, "Users and totals reloaded after the restore.")

    def user_selected(selection) -> None:
        model, it = selection.get_selected()
        ui["user"] = model[it][0] if it is not None else None
        if ui.get("editing") != ui["user"]:
            ui["editing"] = None            # another name: the edit controls hide again
        if session.is_admin():
            session.touch()
        refresh_users_edit()

    def edit_user_clicked(_button) -> None:
        name = chosen_user()
        if name is None or not admin_allowed(users_result):
            return
        ui["editing"] = name
        rename_entry.set_text(name)
        refresh_users_edit()

    def edit_done_clicked(_button) -> None:
        ui["editing"] = None
        refresh_users_edit()

    def add_user_clicked(_button) -> None:
        if not admin_allowed(users_result):
            return
        ok, message = add_user_dialog(Gtk, window, users, session.user, admin_allowed_quiet)
        if message:
            users_done(ok, message)

    def admin_allowed_quiet() -> bool:
        return admin_allowed(users_result)

    def refresh_users_edit() -> None:
        name = chosen_user()
        admin_on = session.is_admin()
        can = name is not None and admin_on
        for widget in (rename_entry, rename_button, delete_button, adjust_spin, reason_entry, adjust_button,
                       edit_user_button):
            widget.set_sensitive(can)
        add_user_button.set_sensitive(admin_on)
        # shown in admin mode (a --snapshot-admin picture draws them too, never usable); usable only in admin mode
        show = name is not None and admin_view()
        editing = show and ui.get("editing") == name
        edit_frame.set_visible(editing)
        edit_user_button.set_visible(show and not editing)
        if show:
            edit_user_button.set_label(f"Edit {name}")
            edit_frame_title.set_markup(_span("EDIT ", None, True) + _span(name, ADMIN_PURPLE, True)
                                        + _span("   every change is logged; Done hides these again", DIM))
        selected = ui.get("user")
        if selected is None:
            edit_title.set_markup(_span("SELECTED USER: ", None, True) + _span("none: select a row", DIM))
        elif name is None:
            edit_title.set_markup(_span("SELECTED: ", None, True) + _esc(selected)
                                  + _span("  not a saved user (a web app order): it cannot be edited here", DIM))
        else:
            edit_title.set_markup(_span("SELECTED USER: ", None, True) + _span(name, ADMIN_PURPLE, True))

    def refresh_users() -> None:
        totals = users.totals()
        rows = lad.user_rows(totals)
        if [list(r) for r in user_store] != [list(r) for r in rows]:
            selection = user_table.get_selection()
            selection.handler_block(user_handler)       # rebuilding must not look like a new pick
            try:
                user_store.clear()
                for row in rows:
                    user_store.append(list(row))
                for row in user_store:
                    if row[0] == ui.get("user"):
                        selection.select_iter(row.iter)
            finally:
                selection.handler_unblock(user_handler)
        users_total.set_markup(_span(lad.totals_line(totals), None, True)
                               + "".join("\n" + _span(p, "#C62828", True) for p in totals.problems))
        backups = lad.backup_rows(kb.list_backups(data_dir))
        if [list(r) for r in backup_store] != [list(r) for r in backups]:
            backup_store.clear()
            for row in backups:
                backup_store.append(list(row))
        daily = backup_state["note"] or ("Daily backup: not made in a test snapshot." if args.snapshot is not None
                                         else "Daily backup: starting.")
        backup_daily.set_markup(_span(daily, "#C62828" if backup_state["retry"] else DIM))
        lines = lad.audit_lines(data_dir / ku.AUDIT_FILE)
        audit_label.set_markup(_span("\n".join(lines), None, size="small") if lines
                               else _span("No admin changes logged yet.", DIM))
        can = session.is_admin()
        backup_now_button.set_sensitive(can)
        restore_button.set_sensitive(can)
        refresh_users_edit()

    user_handler = user_table.get_selection().connect("changed", user_selected)
    edit_user_button.connect("clicked", edit_user_clicked)
    edit_done_button.connect("clicked", edit_done_clicked)
    add_user_button.connect("clicked", add_user_clicked)
    rename_button.connect("clicked", rename_clicked)
    delete_button.connect("clicked", delete_clicked)
    adjust_button.connect("clicked", adjust_clicked)
    backup_now_button.connect("clicked", backup_now_clicked)
    restore_button.connect("clicked", restore_clicked)

    # -- Roster tab (admin): the four locos, their type (changeable), priority and history --
    roster_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    roster_page.set_border_width(6)
    roster_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    roster_head = Gtk.Label(xalign=0)
    roster_head.set_markup(_span("ROSTER", None, True) + "   "
                           + _span("kitt/locos/roster.toml; a type changed here is kept on the Pi in "
                                   "services/data/roster_overrides.json and logged", DIM))
    roster_left.pack_start(roster_head, False, False, 0)
    # picture, id, name, model, type, priority, history (one line)
    roster_store = Gtk.ListStore(GdkPixbuf.Pixbuf, int, str, str, str, str, str)
    roster_table = Gtk.TreeView(model=roster_store)
    roster_table.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererPixbuf(), pixbuf=0))
    for index, heading in ((1, "ID"), (2, "Name"), (3, "Model"), (4, "Type"), (5, "Priority"), (6, "History")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        column.set_resizable(True)
        if index == 6:
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column.set_expand(True)
        roster_table.append_column(column)
    roster_scroll = Gtk.ScrolledWindow()
    roster_scroll.add(roster_table)
    roster_left.pack_start(roster_scroll, True, True, 0)
    roster_rule = Gtk.Label(xalign=0)
    roster_rule.set_line_wrap(True)
    roster_rule.set_markup(_span("Right of way: beer 1 (highest), freight 2, passenger 3, no type last. Two trains "
                                 "head-on: the lower one waits in a bypass. Same direction: no overtaking.", DIM))
    roster_left.pack_start(roster_rule, False, False, 0)
    roster_page.pack_start(roster_left, True, True, 0)
    roster_right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    roster_frame, roster_detail = detail_panel()
    roster_right.pack_start(roster_frame, True, True, 0)
    type_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    type_bar.pack_start(Gtk.Label(label="Train type"), False, False, 0)
    type_combo = Gtk.ComboBoxText()
    for kind, label in lad.type_choices():
        type_combo.append(kind or "none", label)
    type_bar.pack_start(type_combo, True, True, 0)
    type_button = Gtk.Button(label="Change type")
    type_bar.pack_start(type_button, False, False, 0)
    roster_right.pack_start(type_bar, False, False, 0)
    roster_result = Gtk.Label(xalign=0)
    roster_result.set_line_wrap(True)
    roster_result.set_max_width_chars(48)
    roster_right.pack_start(roster_result, False, False, 0)
    roster_page.pack_start(roster_right, False, False, 0)
    notebook.append_page(roster_page, Gtk.Label(label=TAB_TITLES["roster"]))

    def reload_roster() -> None:
        nonlocal roster, roster_problem
        roster, roster_problem = llo.load_roster(overrides=overrides_path)
        queue.beer_trains = lad.beer_trains(roster)      # a type change can add or remove a beer train

    def roster_selected(selection) -> None:
        model, it = selection.get_selected()
        ui["roster"] = model[it][1] if it is not None else None
        if session.is_admin():
            session.touch()
        refresh_roster(pick_type=True)

    def type_clicked(_button) -> None:
        cab = ui.get("roster")
        if cab is None or not admin_allowed(roster_result):
            return
        kind = type_combo.get_active_id()
        kind = "" if kind in (None, "none") else kind
        ok, message = llo.set_type(cab, kind, by=session.user, overrides_path=overrides_path,
                                   audit_path=data_dir / ku.AUDIT_FILE)
        roster_result.set_markup(_span(message[:1].upper() + message[1:], "#1A7F37" if ok else "#C62828", True))
        reload_roster()
        refresh_roster(pick_type=True)

    def refresh_roster(pick_type: bool = False) -> None:
        rows = lad.roster_rows(roster)
        values = [[picture(str(roster[r[0]].picture) if roster[r[0]].picture else None), *r] for r in rows]
        selection = roster_table.get_selection()
        if [list(v)[1:] for v in roster_store] != [v[1:] for v in values]:
            selection.handler_block(roster_handler)     # rebuilding must not look like a new pick
            try:
                roster_store.clear()
                for v in values:
                    roster_store.append(v)
                for row in roster_store:
                    if row[1] == ui.get("roster"):
                        selection.select_iter(row.iter)
            finally:
                selection.handler_unblock(roster_handler)
        if (ui.get("roster") not in roster) and len(roster_store):
            ui["roster"] = roster_store[0][1]           # nothing picked yet: the first loco
            selection.handler_block(roster_handler)
            selection.select_iter(roster_store[0].iter)
            selection.handler_unblock(roster_handler)
            pick_type = True
        entry = roster.get(ui.get("roster"))
        if entry is None:
            roster_detail.set_markup(_span(roster_problem or "Select a loco to see its history.", DIM))
        else:
            lines = llo.history_lines(entry)
            text = [_span(lines[0], None, True, "large"), ""]
            for line in lines[1:]:
                label, _, value = line.partition(": ")
                text.append(_span(f"{label.upper()}  ", DIM) + _esc(value) if value else _esc(line))
            if roster_problem:
                text += ["", _span(roster_problem, "#C62828", True)]
            roster_detail.set_markup("\n".join(text))
            if pick_type:
                type_combo.set_active_id(entry.type or "none")
        can = entry is not None and session.is_admin()
        type_combo.set_sensitive(can)
        type_button.set_sensitive(can)

    roster_handler = roster_table.get_selection().connect("changed", roster_selected)
    type_button.connect("clicked", type_clicked)

    # -- admin mode: which tabs are shown, and the banner --
    pages = {"test": debug_page, "users": users_page, "roster": roster_page}

    def lap_active() -> bool:
        """A lap runs, or has just ended and its last lines have not been looked at yet: Test & routes
        stays shown (outside admin mode too) so STOP LAP and the lap's result never disappear."""
        return (bool(debug["laps"]) or debug["lap_pid"] is not None or debug["closing"] is not None
                or debug["show_result"])

    def apply_admin_view() -> None:
        """Show the admin tabs only in admin mode (Test & routes also while a lap runs), and the banner."""
        real = session.is_admin()
        if real != admin_ui["was_on"]:
            if not real and not admin_ui["off_said"]:     # re-locked while nobody was typing in the Console
                console_write([f"Admin mode off: no activity for {ka.IDLE_S // 60} min."], "admin")
            admin_ui["was_on"], admin_ui["off_said"] = real, False
            console_prompt_set(console.prompt(), console.awaiting_password)
        on = admin_view()
        shown = lad.visible_tabs(on, lap_active())
        if on:
            text = lad.banner_text(session.user, session.remaining_s(), snapshot_admin and not session.is_admin())
        else:
            text = ""
        if text != admin_ui["banner"]:
            admin_ui["banner"] = text
            banner_label.set_markup(_span(text, "#FFFFFF", True))
        banner.set_visible(on)
        if terminal is not None and hasattr(terminal, "set_input_enabled"):
            terminal.set_input_enabled(real)     # outside admin mode nobody answers the lap's questions
        if shown == admin_ui["shown"]:
            return
        admin_ui["shown"] = shown
        for key, page in pages.items():
            page.set_visible(key in shown)
        current = notebook.get_current_page()
        if 0 <= current < len(TABS) and TABS[current] not in shown:
            notebook.set_current_page(TABS.index("console"))
        footer.set_markup(footer_markup(shown))

    def leave_clicked(_button) -> None:
        if session.leave(reason="Leave button"):
            admin_ui["off_said"] = True
            console_write(["Admin mode off (Leave button)."], "admin")
        console_prompt_set(console.prompt(), console.awaiting_password)
        apply_admin_view()
        refresh(clock(), force=True)

    leave_button.connect("clicked", leave_clicked)
    debug = {"laps": [], "lap_scan": 0.0, "lap_pid": None, "lap_note": "", "closing": None, "lap_runs": [],
             "runs_read": 0.0, "pins": None, "mute_sent": None, "mute_problem": "", "mute_read": 0.0,
             "muted": False, "close_auto": False, "starting": 0.0, "show_result": False}
    STARTING_S = 5.0        # after a start, the button stays off this long while the lap appears in /proc

    def rebuild_pins() -> None:
        keys = [k for k in ldb.pinned_keys(prefs, default_pins) if k in route_by_key]
        if keys == debug["pins"]:
            return
        debug["pins"] = keys
        for child in pins_bar.get_children():
            pins_bar.remove(child)
        for key in keys:
            route = route_by_key[key]
            button = Gtk.Button(label=f"★ {route.id} · {route.name}")
            button.set_tooltip_text(f"{route.title or route.name}: {route.does()}")
            button.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            button.connect("clicked", lambda _b, k=key: select_route(k))
            pins_bar.add(button)
        if not keys:
            empty = Gtk.Label(xalign=0)
            empty.set_markup(_span("No pinned routes. Select one and press Pin.", DIM))
            pins_bar.add(empty)
        pins_bar.show_all()

    def select_route(key: str) -> None:
        for row in route_store:
            if row[0] == key:
                route_table.get_selection().select_iter(row.iter)
                route_table.scroll_to_cell(row.path, None, False, 0, 0)
                return

    def route_selected(selection) -> None:
        model, it = selection.get_selected()
        ui["route"] = model[it][0] if it is not None else None
        if session.is_admin():
            session.touch()
        refresh(clock(), force=True)

    def run_selected(_button) -> None:
        route = route_by_key.get(ui["route"] or "")
        if route is not None and lro.run_rule(route)[0] == lro.LAP:
            start_lap(None)

    def pin_selected(_button) -> None:
        nonlocal prefs
        key = ui["route"]
        if key is None or not session.is_admin():
            return
        session.touch()
        changed = ldb.toggle_pin(prefs, key, default_pins)
        try:
            ldb.save_prefs(changed, pathlib.Path(args.data_dir) / ldb.PREFS.name)
        except OSError as exc:
            debug["lap_note"] = f"pins not saved: {exc}"
        prefs = changed
        rebuild_pins()
        refresh(clock(), force=True)

    def demo_or_replay() -> bool:
        return bool(args.demo) or args.replay is not None

    def scan_laps(force: bool = False) -> List[int]:
        mono = time.monotonic()
        if force or mono >= debug["lap_scan"]:
            debug["lap_scan"] = mono + LAP_SCAN_S
            debug["laps"] = [] if demo_or_replay() else ldb.running_laps()
        return debug["laps"]

    def start_lap(_button) -> None:
        if time.monotonic() < debug["starting"]:
            return                          # a second click while the first lap is still starting
        if not session.is_admin():
            debug["lap_note"] = "Not started: admin mode is off (type sudo on the Console tab)."
            refresh(clock(), force=True)
            return
        session.touch()
        laps = scan_laps(force=True)
        if not demo_or_replay():
            lm.scan_holders(state, ports)
        holder, _ = state.holders["csb1"]
        ok, why = ldb.start_check(laps, state.port_free["csb1"], demo_or_replay(), holder)
        if not ok:
            debug["lap_note"] = f"Not started: {why}."
            refresh(clock(), force=True)
            return
        try:
            argv = ldb.lap_argv(ports["csb1"], pathlib.Path(args.data_dir))
        except ValueError as exc:
            debug["lap_note"] = f"Not started: {exc}."
            refresh(clock(), force=True)
            return
        if terminal is not None:
            terminal.reset(True, True)
            terminal.spawn_async(Vte.PtyFlags.DEFAULT, str(lm.REPO), argv, None, GLib.SpawnFlags.DEFAULT,
                                 None, None, -1, None, lap_spawned, None)
            terminal.grab_focus()
            debug["lap_note"] = "Starting the lap here: answer its questions in the terminal below."
        else:
            import subprocess

            try:
                subprocess.Popen(ldb.terminal_argv(argv), cwd=str(lm.REPO), start_new_session=True)
                debug["lap_note"] = "Started the lap in its own terminal window: answer its questions there."
            except OSError as exc:
                debug["lap_note"] = f"Could not open a terminal for the lap: {exc}."
        debug["starting"] = time.monotonic() + STARTING_S
        debug["lap_scan"] = 0.0
        refresh(clock(), force=True)

    def lap_spawned(_terminal, pid, error, _data=None) -> None:
        if error is not None or pid is None or pid < 0:
            debug["lap_note"] = f"The lap did not start: {error.message if error is not None else 'unknown error'}."
        else:
            debug["lap_pid"] = pid
        debug["starting"] = 0.0
        debug["lap_scan"] = 0.0
        refresh(clock(), force=True)

    def lap_exited(_terminal, status) -> None:
        debug["lap_pid"] = None
        debug["lap_scan"] = 0.0
        debug["starting"] = 0.0
        debug["show_result"] = True       # Test & routes stays shown until the person leaves the tab
        debug["lap_note"] = "The lap has ended: read its last lines in the terminal (power off confirmed or not)."
        if debug["closing"] is not None:
            if debug["close_auto"]:          # KITT LINK was told to quit (SIGTERM, logout): nobody is reading
                finish()
                return
            # Closed by a person: keep the window open on the lap's last lines (power off confirmed or not).
            debug["closing"] = None
            debug["lap_note"] = ("The lap has stopped. Read its last lines below (power off confirmed or not), "
                                 "then close KITT LINK again.")
            apply_admin_view()
            notebook.set_current_page(TABS.index("test"))
        refresh(clock(), force=True)

    def stop_lap(_button) -> None:
        if session.is_admin():
            session.touch()
        sent, failed = ldb.stop_laps()
        notes = []
        if sent:
            notes.append(f"Ctrl-C sent to the lap (pid {', '.join(map(str, sent))}). It runs the stop sequence "
                         "now: check that it reports track power off.")
        for pid, why in failed:
            notes.append(f"COULD NOT STOP pid {pid}: {why}. Press Ctrl-C in its own terminal, or pull track power.")
        debug["lap_note"] = " ".join(notes) or "No supervised lap is running."
        debug["lap_scan"] = 0.0
        refresh(clock(), force=True)

    route_table.get_selection().connect("changed", route_selected)
    run_button.connect("clicked", run_selected)
    pin_button.connect("clicked", pin_selected)
    start_lap_button.connect("clicked", start_lap)
    stop_lap_button.connect("clicked", stop_lap)
    if terminal is not None:
        terminal.connect("child-exited", lap_exited)

    # -- the MUTE button --
    mute_state_path = pathlib.Path(args.data_dir) / km.STATE_FILE.name

    def show_mute(muted: bool) -> None:
        debug["muted"] = muted
        mute_button.handler_block(mute_handler)
        mute_button.set_active(muted)
        mute_button.handler_unblock(mute_handler)
        mute_button_label.set_markup(_span("🔇  MUTED" if muted else "🔊  MUTE", None, True))
        context = mute_button.get_style_context()
        (context.add_class if muted else context.remove_class)("kitt-muted")

    def mute_toggled(button) -> None:
        want = button.get_active()
        try:
            km.write_state(want, "KITT LINK", mute_state_path)
        except OSError as exc:
            show_mute(not want)
            debug["mute_problem"] = f"not saved: {exc}"
            refresh(clock(), force=True)
            return
        debug["mute_problem"] = ""
        laps = scan_laps(force=True)
        debug["mute_sent"] = (want, km.send_request(want) if laps else False)
        show_mute(want)
        refresh(clock(), force=True)

    mute_handler = mute_button.connect("toggled", mute_toggled)

    def refresh_mute(now: float) -> None:
        mono = time.monotonic()
        if mono >= debug["mute_read"]:
            debug["mute_read"] = mono + LAP_SCAN_S
            saved, problem = km.read_state(mute_state_path)
            if saved.muted != debug["muted"] or not mute_button_label.get_text():
                show_mute(saved.muted)
            debug["mute_problem"] = problem or (debug["mute_problem"] if debug["mute_problem"].startswith("not saved")
                                                else "")
        reach = ldb.mute_reach(roster, [seen.cab for seen in state.locos.active(now)])
        line, tip = mute_markup(debug["muted"], reach, scan_laps(), debug["mute_sent"],
                                last_mute_command(state, reach), debug["mute_problem"])
        mute_label.set_markup(line)
        mute_label.set_tooltip_text(tip)
        mute_button.set_tooltip_text(tip)

    def tab_switched(_notebook, _page, number: int) -> None:
        left = ui["tab"]
        ui["tab"] = number
        if debug["show_result"] and isinstance(left, int) and 0 <= left < len(TABS) and TABS[left] == "test" \
                and TABS[number] != "test":
            debug["show_result"] = False      # the lap's last lines have been seen
        if TABS[number] in lad.ADMIN_TABS and session.is_admin():
            session.touch()
        if TABS[number] == "console" and args.snapshot is None:
            GLib.idle_add(lambda: (console_entry.grab_focus(), False)[1])
        timing["slow"] = 0.0
        GLib.idle_add(lambda: (refresh(clock(), force=True), False)[1])

    notebook.connect("switch-page", tab_switched)

    footer = Gtk.Label(xalign=0)
    footer.set_ellipsize(Pango.EllipsizeMode.END)

    def footer_markup(shown) -> str:
        return (_span(lm.DISCLAIMER, "#C62828", True) + "     "
                + _span("p", None, True) + " pause   " + _span("f", None, True) + " filter   "
                + _span("q", None, True) + " quit   " + _span(lad.keys_text(shown), None, True) + " tabs     "
                + _span("→ Pi to board  ", TEXT_COLOURS["tx"]) + _span("← board to Pi  ", TEXT_COLOURS["rx"])
                + _span("✖ refused  ", TEXT_COLOURS["refused"]) + _span("◆◇⚠ link", TEXT_COLOURS["open"]))

    footer.set_markup(footer_markup(lad.visible_tabs(False)))
    outer.pack_start(footer, False, False, 0)

    # -- updating --
    timing = {"start": time.monotonic(), "next_scan": 0.0, "refreshed": -1.0, "panes_version": -1, "slow": 0.0}

    def refresh(now: float, force: bool = False) -> None:
        mono = time.monotonic()
        if not force and state.version == timing["panes_version"] and mono - timing["refreshed"] < REFRESH_S:
            return
        timing["refreshed"] = mono
        status, facts = header_markup(state, now)
        status_label.set_markup(status)
        facts_label.set_markup(facts)
        title = state.layout.diagram.title if state.layout is not None else "no layout"
        top_title.set_markup(_span(f"LAYOUT · {title}", None, True))
        side_label.set_markup(side_markup(state, now))
        watch_label.set_markup(watch_markup(state))
        if state.layout is not None and plan_text:
            focus, note = (None, "")
            if ui["loco"] is not None:
                focus, note = loco_focus(state, roster, ui["loco"], now)
            plan_view.set_svg(lp.styled_svg(plan_text, state.layout, focus,
                                            loco_marks(state, roster, now, ui["loco"])))
            loco_info.set_markup(_span(ui["note"] or note, "#8E24AA" if note and not ui["note"] else DIM)
                                 if (ui["note"] or note) else
                                 _span(roster_problem, "#B45309") if roster_problem else "")
        refresh_locos(now)
        refresh_mute(now)
        apply_admin_view()
        if state.version != timing["panes_version"]:
            timing["panes_version"] = state.version
            for pane in panes.values():
                pane.refresh(state)
            for pane in debug_panes.values():
                pane.refresh(state)
        tab = TABS[ui["tab"]]
        if tab == "test":
            refresh_sensors(now)
            refresh_debug(now)
        elif tab == "sensors":
            refresh_sensors(now)
        elif tab == "orders":
            orders_tab.refresh()           # the live queue: redrawn only when it changes
        elif tab == "system":
            refresh_system(now)
        elif tab in ("schedule", "statistics", "users", "roster"):
            mono = time.monotonic()
            if force or mono >= timing["slow"]:
                timing["slow"] = mono + SLOW_REFRESH_S
                {"schedule": refresh_schedule, "statistics": refresh_stats, "users": refresh_users,
                 "roster": refresh_roster}[tab]()
        elif tab == "wiring":
            if system is None:
                wiring_view.set_svg("")
                wiring_note.set_markup(_span(system_error, "#B45309", True))
            else:
                wiring_view.set_svg(ls.render_svg(system, ui["wiring"], schedule=False))
                rows = ls.schedule_rows(system, ui["wiring"])
                if [r[0] for r in wire_store] != [r[0] for r in rows]:
                    wire_store.clear()
                    for number, src, dst, what, status, placeholder in rows:
                        colour = ls.PLACEHOLDER_GREY if placeholder else ls.INK
                        wire_store.append([number, src, dst, what, status, colour])

    def refresh_debug(now: float) -> None:
        mono = time.monotonic()
        if mono >= debug["runs_read"]:
            debug["runs_read"] = mono + SLOW_REFRESH_S
            debug["lap_runs"] = lsc.read_supervised(pathlib.Path(args.data_dir) / lsc.SUPERVISED_LOG)
        rebuild_pins()
        wall = dt.datetime.fromtimestamp(now)
        rows = route_rows(routes, state.routes, debug["lap_runs"], wall)
        values = [[r.key, r.ident, r.name, r.about, r.last, r.can, r.colour] for r in rows]
        if [v[0] for v in values] != [row[0] for row in route_store]:
            route_store.clear()
            for v in values:
                route_store.append(v)
        else:
            for row, v in zip(route_store, values):
                if list(row) != v:
                    route_store[row.iter] = v
        overall = lro.last_run_text(state.routes.last(), routes, wall, latest_lap(debug["lap_runs"]))
        problems = route_problems + ([prefs_problem] if prefs_problem else [])
        last_route_label.set_markup(_span("LAST ROUTE RUN: ", None, True) + _esc(overall)
                                    + "".join("\n" + _span(p, "#C62828", True) for p in problems))
        chosen = route_by_key.get(ui["route"] or "")
        if chosen is None:
            route_detail.set_markup(_span("Select a route (or a ★ pin) to see what it does and how to start it.", DIM))
            run_button.set_sensitive(False)
            run_button.set_tooltip_text("Select a route first.")
            pin_button.set_sensitive(False)
        else:
            row = next(r for r in rows if r.key == chosen.key)
            route_detail.set_markup(route_detail_markup(chosen, row.last))
            can, why = lro.run_rule(chosen)
            run_button.set_sensitive(can == lro.LAP and session.is_admin())
            run_button.set_tooltip_text(why if session.is_admin() else "Admin mode is off.")
            pin_button.set_sensitive(session.is_admin())
            pin_button.set_label("Unpin" if chosen.key in (debug["pins"] or []) else "Pin")
        laps = scan_laps()
        here = debug["lap_pid"] is not None
        holder, _ = state.holders["csb1"]
        ok, why = ldb.start_check(laps, state.port_free["csb1"], demo_or_replay(), holder)
        try:
            tip = "Starts: " + " ".join(ldb.lap_argv(ports["csb1"], pathlib.Path(args.data_dir))[1:])
        except ValueError as exc:
            ok, why = False, str(exc)
        if ok and time.monotonic() < debug["starting"]:
            ok, why = False, "the lap is starting"
        if ok and not session.is_admin():
            ok, why = False, "admin mode is off: STOP LAP still works"
        start_lap_button.set_sensitive(ok and debug["closing"] is None)
        start_lap_button.set_tooltip_text(tip if ok else why)
        stop_lap_button.set_sensitive(bool(laps))
        if laps:
            running = (f"LAP RUNNING (pid {', '.join(map(str, laps))})" + (" in the terminal below" if here
                                                                          else " in another terminal"))
            status = _span(running, "#C62828", True)
        else:
            status = _span("No lap running.", DIM)
        if debug["closing"] is not None:
            status += "  " + _span("Closing KITT LINK once the lap has stopped…", "#B45309", True)
        note = debug["lap_note"]
        lap_status.set_markup(status + ("\n" + _span(note, DIM) if note else ""))

    def refresh_schedule() -> None:
        found = lsc.jobs(dt.datetime.now(), args.data_dir)
        values = [[j.key, j.name, j.kind, j.train, j.when, j.next, j.last, j.status, JOB_COLOURS[j.status]]
                  for j in found]
        if [v[0] for v in values] != [r[0] for r in job_store]:
            job_store.clear()
            for v in values:
                job_store.append(v)
        else:
            for row, v in zip(job_store, values):
                if list(row) != v:
                    job_store[row.iter] = v
        chosen = next((j for j in found if j.key == ui["job"]), None)
        job_detail.set_markup(job_detail_markup(chosen) if chosen is not None
                              else _span("Select a job to see its details.", DIM))

    def refresh_stats() -> None:
        refresh_names()
        stats = lst.load_stats(args.data_dir, args.webapp_data)
        for label, (title, value, note) in zip(tile_labels, stats_tiles(stats)):
            empty = value in ("0", "—")
            label.set_markup(_span(title, DIM, True) + "\n" + _span(value, DIM if empty else "#0B6E99", True, "xx-large")
                             + "\n" + _span(note, DIM))
        for key, rows, empty_text in (("weekly", leaderboard_rows(stats.weekly), "No beers recorded this week."),
                                      ("all_time", leaderboard_rows(stats.all_time), "No beers recorded yet."),
                                      ("trains", [(t, str(c), lst.fmt_distance(m)) for t, c, m in stats.by_train],
                                       "No deliveries yet: the delivery train is not built.")):
            store, empty = board_stores[key]
            if [list(r) for r in store] != [list(r) for r in rows]:
                store.clear()
                for row in rows:
                    store.append(list(row))
            empty.set_markup("" if rows else _span(empty_text, DIM))
        footer = [_span("Sources: ", DIM, True)
                  + _span("beers ordered on the Orders tab or in the Console (services/data/orders.db), plus the "
                          "web app's leaderboards, plus admin corrections, added up per person; the leaderboards "
                          "list every saved user, 0 too; "
                          "services/data/deliveries.jsonl; services/data/supervised_laps.log. Nothing here is "
                          "estimated unless it says so.", DIM)]
        if stats.last_lap:
            footer.append(_span("Last supervised lap: ", DIM) + _esc(stats.last_lap))
        footer += [_span(p, "#C62828", True) for p in stats.problems]
        stats_footer.set_markup("\n".join(footer))

    def refresh_locos(now: float) -> None:
        rows = loco_rows(state, roster, now, route_names)
        values = [[picture(r.picture), r.cab, r.label, r.speed, r.direction, r.route, r.control,
                   CONTROL_COLOURS[r.control_level], r.where, r.age, r.kind, _esc(r.history)] for r in rows]
        if [v[1] for v in values] != [row[1] for row in loco_store]:
            selected = ui["loco"]
            loco_store.clear()
            for v in values:
                loco_store.append(v)
            for row in loco_store:              # keep the picked loco picked
                if row[1] == selected:
                    loco_table.get_selection().select_iter(row.iter)
        else:
            for row, v in zip(loco_store, values):
                if list(row)[1:] != v[1:]:
                    loco_store[row.iter] = v
        if not rows:
            loco_info.set_markup(_span("No locomotive reported yet. The CSB1 reports a loco when a throttle or "
                                       "an automation drives it.", DIM))

    def refresh_sensors(now: float) -> None:
        rows = lsn.sensor_rows(state, now, lm.fmt_age, system)
        values = []
        for row in rows:
            cells = lsn.row_cells(row, now, lm.fmt_age)
            values.append([row.key, *cells, HEALTH_COLOURS[row.health]])
        keys = [v[0] for v in values]
        if keys != [r[0] for r in sensor_store]:
            sensor_store.clear()
            for v in values:
                sensor_store.append(v)
        else:
            for it_row, v in zip(sensor_store, values):
                if list(it_row) != v:
                    sensor_store[it_row.iter] = v
        chosen = next((r for r in rows if r.key == ui["sensor"]), None)
        sensor_detail.set_markup(sensor_detail_markup(chosen, now) if chosen is not None
                                 else _span("Select a sensor to see its details.", DIM))

    def refresh_system(now: float) -> None:
        if system is None:
            system_detail.set_markup(_span(system_error, "#B45309", True))
            return
        live = ls.live_health(state, now, lm.fmt_age)
        health = ls.device_health(system, live)
        system_view.set_svg(ls.render_svg(system, "system", health, live, ui["device"]))
        if ui["device"] is None:
            system_detail.set_markup(_span("Click a device for details.", DIM) + "\n\n"
                                     + _span("Grey dashed boxes are PLACEHOLDERS: not known yet.", ls.PLACEHOLDER_GREY))
        else:
            system_detail.set_markup(device_detail_markup(ls.details(system, ui["device"], health[ui["device"]])))

    def tick() -> bool:
        now = clock()
        lm.pump(state, source, log, now)
        mono = time.monotonic()
        if isinstance(source, lm.SocketSource) and mono >= timing["next_scan"]:
            lm.scan_holders(state, ports)
            timing["next_scan"] = mono + lm.HOLDER_SCAN_S
        if not admin_ui["checking"]:
            timed_out = console.poll()          # the 15 min idle re-lock
            if timed_out is not None:
                console_show(timed_out)
        daily_backup_due()
        refresh(now)
        if debug["closing"] is not None and mono - debug["closing"] >= CLOSE_WAIT_S:
            finish()        # the lap still gets SIGHUP when its terminal closes, which runs its stop sequence
            return False
        if args.duration is not None and mono - timing["start"] >= args.duration:
            finish()
            return False
        return True

    def daily_backup_due() -> None:
        """Today's backup of services/data, at start and then once a day, in a thread so the window never
        waits. Never in a test snapshot. A failure is shown on Users & totals and tried again in an hour."""
        if args.snapshot is not None or backup_state["running"]:
            return
        today = dt.date.today()
        if backup_state["day"] == today or time.monotonic() < backup_state["retry"]:
            return
        backup_state["running"] = True

        def work() -> None:
            ok, message = lad.daily_backup(data_dir)
            GLib.idle_add(backup_done, ok, message, today)

        threading.Thread(target=work, name="kitt-daily-backup", daemon=True).start()

    def backup_done(ok: bool, message: str, day) -> bool:
        backup_state["running"] = False
        backup_state["note"] = f"{dt.datetime.now().strftime('%H:%M')}: {message}"
        if ok:
            backup_state["day"], backup_state["retry"] = day, 0.0
        else:
            backup_state["retry"] = time.monotonic() + lad.BACKUP_RETRY_S
        return False

    result = {"code": 0, "done": False}

    def finish() -> None:
        if result["done"]:
            return
        result["done"] = True
        try:
            refresh(clock(), force=True)
            if args.snapshot is not None:
                while Gtk.events_pending():
                    Gtk.main_iteration_do(False)
                pixbuf = window.get_pixbuf()
                if pixbuf is None:
                    result["code"] = 1
                else:
                    pixbuf.savev(str(args.snapshot), "png", [], [])
        finally:
            Gtk.main_quit()             # quits even if the last refresh fails

    def lap_here() -> bool:
        return debug["lap_pid"] is not None

    def request_close() -> bool:
        """Close KITT LINK, unless a lap runs in its terminal and the person keeps it open. True: closing now."""
        if not lap_here():
            finish()
            return True
        if debug["closing"] is not None:
            return False
        dialog = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.WARNING,
                                   buttons=Gtk.ButtonsType.NONE, text="A supervised lap is running on the Test & routes tab")
        dialog.format_secondary_text("Closing KITT LINK stops it: the lap runs its stop sequence (kill tasks, "
                                     "e-stop, track power off) before KITT LINK closes.")
        dialog.add_buttons("Keep KITT LINK open", Gtk.ResponseType.CANCEL, "Stop the lap and close", Gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return False
        if not lap_here():                  # it ended while the question was open
            finish()
            return True
        debug["closing"] = time.monotonic()
        debug["close_auto"] = False
        stop_lap(None)
        apply_admin_view()
        notebook.set_current_page(TABS.index("test"))
        return False

    def on_delete(_widget, _event) -> bool:
        return not request_close()      # True keeps the window open

    def on_key(_widget, event) -> bool:
        if terminal is not None and terminal.has_focus():
            ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
            what = lad.lap_key(session.is_admin(), ctrl, Gdk.keyval_name(event.keyval) or "")
            if what == lad.LAP_KEY_TO_LAP:
                session.touch()          # typing into the lap counts as activity in admin mode
                return False             # every key goes to the lap's terminal, Ctrl-C included
            if what == lad.LAP_KEY_STOP:
                stop_lap(None)           # outside admin mode Ctrl-C does what STOP LAP does
            return True                  # outside admin mode nothing else reaches the lap
        if session.is_admin():
            session.touch()              # any key in KITT LINK counts as activity in admin mode
        focus = window.get_focus()
        if isinstance(focus, Gtk.Entry) and focus.get_mapped():
            return False                 # typing in the Console, a name box or a number box on the tab shown
        name = (Gdk.keyval_name(event.keyval) or "").lower()
        if name == "q":
            request_close()
        elif name in ("p", "space"):
            state.toggle_pause()
            refresh(clock(), force=True)
        elif name == "f":
            state.cycle_filter()
            refresh(clock(), force=True)
        elif name == "escape":
            loco_table.get_selection().unselect_all()
            ui["loco"], ui["note"] = None, ""
            refresh(clock(), force=True)
        elif name in lad.TAB_KEYS:
            tab = lad.tab_for_key(name, admin_ui["shown"] or lad.visible_tabs(False))
            if tab is not None:          # only tabs that are shown: never an admin tab outside admin mode
                notebook.set_current_page(TABS.index(tab))
        return True

    window.connect("key-press-event", on_key)
    window.connect("delete-event", on_delete)
    window.connect("destroy", lambda *_: finish())
    def on_signal(*_args) -> bool:
        """SIGTERM, SIGHUP or SIGINT to KITT LINK. With a lap in its terminal: stop the lap first and quit when
        its stop sequence has run (or after CLOSE_WAIT_S). A second signal quits at once."""
        if lap_here() and debug["closing"] is None:
            debug["closing"] = time.monotonic()
            debug["close_auto"] = True
            stop_lap(None)
            return True
        finish()
        return False

    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, on_signal)
    GLib.timeout_add(TICK_MS, tick)

    window.show_all()
    apply_admin_view()                                   # hides the admin tabs (show_all showed every page)
    notebook.set_current_page(TABS.index(args.tab))     # showing the notebook selects page 0 first
    if args.snapshot is not None:                        # TEST ONLY: lines typed into the Console for a picture
        for line in getattr(args, "console_input", None) or []:
            if (line.split() or [""])[0].lower() == "sudo":
                console_write(["(sudo is not run in a test snapshot)"], "dim")
                continue
            console_write([console.prompt() + line], "cmd")
            console_show(console.feed(line))
            if console.awaiting_password:
                console_show(console.cancel_password())
    if getattr(args, "pick_loco", None) is not None:     # snapshots: start with a loco picked
        ui["loco"] = args.pick_loco
    if getattr(args, "pick_route", None) is not None:    # snapshots: start with a route picked on the Test & routes tab
        refresh(clock(), force=True)
        select_route(args.pick_route)
    if args.snapshot is not None and getattr(args, "pick_user", None):   # snapshots: a user picked on Users & totals
        ui["user"] = args.pick_user
        ui["editing"] = args.pick_user if getattr(args, "edit_user", False) else None
    refresh(clock(), force=True)
    try:
        Gtk.main()
    finally:
        source.close()
        if state.usb is not None:
            state.usb.close()
        if log is not None:
            log.close()
    return result["code"]
