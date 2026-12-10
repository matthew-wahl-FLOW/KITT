"""KITT Link Monitor, graphical window (GTK 3), in tabs:

- Monitor: the layout's track plan on the top half, the CSB1 and RFID link panes below;
- Sensors: every sensor, what it says now, its last report and the value before;
- System: the whole system (Pi, CSB1, Mega, sensors, track, power and logic links) coloured by
  what KITT LINK sees now. Click a device for details. View only;
- Wiring: the power and logic wiring drawings, a draft with placeholders;
- Schedule: every timed or automatic job and the train it drives;
- Statistics: beers, volume, delivery distance, the leaderboards and the test laps;
- Debug: every route under a descriptive name, the last one run and quick-access pins; the supervised
  lap in a terminal on the tab, with a Stop button; a live readout of both links and every sensor.

Along the top, on every tab: the MUTE button (kitt_mute.py), one remembered on/off for the sound of
every loco with a checked mute function.

The plan is the layout's own SVG drawing (for example kitt/layouts/oval-4x8/track-plan.svg),
recoloured live by services/pi_services/link_plan.py from the same tapped lines the panes show.
Everything else (sources, log, port holders, decoding) is shared with link_monitor.py.

Read-only like the terminal monitor: it never opens a serial port and never writes to a board.
Two buttons reach other programs, and only them: the Debug tab starts the supervised lap as its own
program (which owns the CSB1 port, asks for the checklist, ON and GO, and runs its own stop sequence)
and can send that lap Ctrl-C; the MUTE button saves the setting and asks a running lap to apply it.
NOT A SAFETY DEVICE.

    python3 -m services.pi_services.link_monitor --gui          # live
    python3 -m services.pi_services.link_monitor --gui --demo   # scripted fake traffic

Keys: p pause, f filter, q quit. Needs PyGObject with GTK 3 and the GdkPixbuf SVG loader
(python3-gi, gir1.2-gtk-3.0, librsvg2-common), all part of Raspberry Pi OS desktop.
"""

from __future__ import annotations

import datetime as dt
import html
import pathlib
import re
from dataclasses import dataclass
import signal
import sys
import time
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import kitt_mute as km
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
TABS = ("monitor", "sensors", "system", "wiring", "schedule", "statistics", "debug")
TAB_TITLES = {"monitor": "Monitor", "sensors": "Sensors", "system": "System", "wiring": "Wiring (draft)",
              "schedule": "Schedule", "statistics": "Statistics", "debug": "Debug"}
ROUTE_COLOURS = {lro.LAP: "#1A7F37", lro.NEEDS_DEBUG: "#B45309", lro.BLOCKED: "#C62828"}
LAP_SCAN_S = 1.0          # how often the Debug tab and the MUTE button look for a running lap in /proc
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
                            lm.fmt_age(now - last) if last >= 0 else ""))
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


# -- Debug tab and MUTE button (no GTK here, so they can be tested) ---------------------------------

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


def run_gui(args, clock: Callable[[], float] = time.time) -> int:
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
    css = Gtk.CssProvider()
    css.load_from_data(b"button.kitt-stop { background-image: none; background-color: #C62828; color: #FFFFFF; }"
                       b" button.kitt-stop:disabled { background-color: #E0B4B4; }"
                       b" button.kitt-muted { background-image: none; background-color: #B45309; color: #FFFFFF; }")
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
    roster, roster_problem = llo.load_roster()
    route_names: Dict[int, str] = {}      # route id -> descriptive name (filled with the Debug tab's routes)
    top_v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    top_v.pack_start(top_box, True, True, 0)
    loco_head = Gtk.Label(xalign=0)
    loco_head.set_markup(_span("LOCOMOTIVES", None, True) + "   "
                         + _span("click: show it and its clear path ahead · double-click: control it · Esc: clear",
                                 DIM))
    top_v.pack_start(loco_head, False, False, 0)
    # picture, cab, loco, speed, direction, route, control, control colour, where, last report
    loco_store = Gtk.ListStore(GdkPixbuf.Pixbuf, int, str, str, str, str, str, str, str, str)
    loco_table = Gtk.TreeView(model=loco_store)
    loco_table.set_tooltip_text("Click to show this loco and its clear path ahead on the plan.\n"
                                "Double-click to control it.")
    picture_column = Gtk.TreeViewColumn("", Gtk.CellRendererPixbuf(), pixbuf=0)
    loco_table.append_column(picture_column)
    for index, heading in ((2, "Loco"), (3, "Speed"), (4, "Dir"), (5, "Automated route"), (6, "Control"),
                           (8, "Where"), (9, "Last report")):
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
          "wiring": "power", "note": "", "route": None}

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

    # -- Statistics tab: tiles, leaderboards, deliveries per train --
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
    boards = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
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

    # -- Debug tab: routes on the left; the supervised lap's terminal and a live readout on the right --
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
    notebook.append_page(debug_page, Gtk.Label(label=TAB_TITLES["debug"]))
    debug = {"laps": [], "lap_scan": 0.0, "lap_pid": None, "lap_note": "", "closing": None, "lap_runs": [],
             "runs_read": 0.0, "pins": None, "mute_sent": None, "mute_problem": "", "mute_read": 0.0,
             "muted": False, "close_auto": False, "starting": 0.0}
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
        refresh(clock(), force=True)

    def run_selected(_button) -> None:
        route = route_by_key.get(ui["route"] or "")
        if route is not None and lro.run_rule(route)[0] == lro.LAP:
            start_lap(None)

    def pin_selected(_button) -> None:
        nonlocal prefs
        key = ui["route"]
        if key is None:
            return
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
        debug["lap_note"] = "The lap has ended: read its last lines in the terminal (power off confirmed or not)."
        if debug["closing"] is not None:
            if debug["close_auto"]:          # KITT LINK was told to quit (SIGTERM, logout): nobody is reading
                finish()
                return
            # Closed by a person: keep the window open on the lap's last lines (power off confirmed or not).
            debug["closing"] = None
            debug["lap_note"] = ("The lap has stopped. Read its last lines below (power off confirmed or not), "
                                 "then close KITT LINK again.")
            notebook.set_current_page(TABS.index("debug"))
        refresh(clock(), force=True)

    def stop_lap(_button) -> None:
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
        ui["tab"] = number
        timing["slow"] = 0.0
        GLib.idle_add(lambda: (refresh(clock(), force=True), False)[1])

    notebook.connect("switch-page", tab_switched)

    footer = Gtk.Label(xalign=0)
    footer.set_ellipsize(Pango.EllipsizeMode.END)
    footer.set_markup(_span(lm.DISCLAIMER, "#C62828", True) + "     "
                      + _span("p", None, True) + " pause   " + _span("f", None, True) + " filter   "
                      + _span("q", None, True) + " quit   " + _span("1-7", None, True) + " tabs     "
                      + _span("→ Pi to board  ", TEXT_COLOURS["tx"]) + _span("← board to Pi  ", TEXT_COLOURS["rx"])
                      + _span("✖ refused  ", TEXT_COLOURS["refused"]) + _span("◆◇⚠ link", TEXT_COLOURS["open"]))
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
        if state.version != timing["panes_version"]:
            timing["panes_version"] = state.version
            for pane in panes.values():
                pane.refresh(state)
            for pane in debug_panes.values():
                pane.refresh(state)
        tab = TABS[ui["tab"]]
        if tab == "debug":
            refresh_sensors(now)
            refresh_debug(now)
        elif tab == "sensors":
            refresh_sensors(now)
        elif tab == "system":
            refresh_system(now)
        elif tab in ("schedule", "statistics"):
            mono = time.monotonic()
            if force or mono >= timing["slow"]:
                timing["slow"] = mono + SLOW_REFRESH_S
                (refresh_schedule if tab == "schedule" else refresh_stats)()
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
            run_button.set_sensitive(can == lro.LAP)
            run_button.set_tooltip_text(why)
            pin_button.set_sensitive(True)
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
                  + _span("web app leaderboards (webapp/backend/data), services/data/deliveries.jsonl, "
                          "services/data/supervised_laps.log. Nothing here is estimated unless it says so.", DIM)]
        if stats.last_lap:
            footer.append(_span("Last supervised lap: ", DIM) + _esc(stats.last_lap))
        footer += [_span(p, "#C62828", True) for p in stats.problems]
        stats_footer.set_markup("\n".join(footer))

    def refresh_locos(now: float) -> None:
        rows = loco_rows(state, roster, now, route_names)
        values = [[picture(r.picture), r.cab, r.label, r.speed, r.direction, r.route, r.control,
                   CONTROL_COLOURS[r.control_level], r.where, r.age] for r in rows]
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
        refresh(now)
        if debug["closing"] is not None and mono - debug["closing"] >= CLOSE_WAIT_S:
            finish()        # the lap still gets SIGHUP when its terminal closes, which runs its stop sequence
            return False
        if args.duration is not None and mono - timing["start"] >= args.duration:
            finish()
            return False
        return True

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
                                   buttons=Gtk.ButtonsType.NONE, text="A supervised lap is running on the Debug tab")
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
        notebook.set_current_page(TABS.index("debug"))
        return False

    def on_delete(_widget, _event) -> bool:
        return not request_close()      # True keeps the window open

    def on_key(_widget, event) -> bool:
        if terminal is not None and terminal.has_focus():
            return False                 # every key goes to the lap's terminal, Ctrl-C included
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
        elif name in ("1", "2", "3", "4", "5", "6", "7"):
            notebook.set_current_page(int(name) - 1)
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
    notebook.set_current_page(TABS.index(args.tab))     # showing the notebook selects page 0 first
    if getattr(args, "pick_loco", None) is not None:     # snapshots: start with a loco picked
        ui["loco"] = args.pick_loco
    if getattr(args, "pick_route", None) is not None:    # snapshots: start with a route picked on the Debug tab
        refresh(clock(), force=True)
        select_route(args.pick_route)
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
