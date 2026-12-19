"""KITT Link Monitor, graphical window (GTK 3), in tabs. Shown to everyone:

- Monitor: in quarters. The layout's track plan always holds the top-left quarter, with the active locos
  (train type, and their history as a tooltip) in a panel at its side that folds away; clicking a
  train's ID on the plan shows a small info card (id, name, TYPE, priority, model, road, where, speed)
  with a "View entire roster" button, which opens the read-only Roster window (link_roster_view.py);
  blocks, turnouts and a SENSORS table top right (click a sensor: an info popover; double-click: the Sensors tab); the
  CSB1 and Mega link panes across the bottom half;
- Sensors: every sensor grouped by type (groups open on a click), what it says now, its last report and
  the value before; double-click a sensor for "Where this sensor is used" (link_xref.py), with Go buttons
  to the Wiring tab (device highlighted), the Schedule tab (code line highlighted) or a read-only file;
- System: the whole system (Pi, CSB1, Mega, sensors, track, power and logic links) coloured by
  what KITT LINK sees now. Click a device for details. View only;
- Wiring: the power and logic wiring drawings, a draft with placeholders;
- Schedule: every timed or automatic job and the train it drives; a job opens a side panel with its
  description and, behind "Show code", its EX-RAIL code read-only, sensor and turnout ids clickable;
- Statistics: beers, volume, delivery distance, consumption totals and peaks (busiest hour, day,
  month and year, for the whole office and each person), the leaderboards (every saved user, 0 too;
  one people category only if picked) with the beers per category, the test laps, and a button that opens the
  Orders tab;
- Orders: the Order beer box (a saved name or a new one, 1 to 24 beers, recorded through the order
  service), the fridge line, the big-order question and the live beer queue with Cancel (OrdersTab,
  beer_orders.py). Each order says who it is for and their category; a special guest's (client's)
  order is served before the others. Delivery is not built yet, so orders wait in the queue;
- Console: a few KITT commands (kitt_admin.Console). It is not a shell. Typing ``admin`` there (and
  nowhere else) asks for the Pi password: admin mode turns on only if the Pi accepts it (PAM service
  "sudo") and the user is in the Pi's "sudo" group. KITT LINK's own light look and colours, with
  Markdown-style output (link_admin.console_spans).

A Throttle window opened (loco double-click) while admin mode is on gets proof of it in its
environment (admin_token.py: a token, never a password), so its throttle debug needs only CONFIRM.

Admin tabs, shown only in admin mode (a banner along the top says so, with a Leave button; it re-locks
after 15 min idle). Developer mode (``dev`` in the Console) includes admin mode and adds the Test &
routes tab (owner, 2026-12-12):

- Test & routes (developer mode): every route under a descriptive name, the last one run and
  quick-access pins; the supervised lap in a terminal on the tab, with a Stop button; a live readout of
  both links and every sensor. While a lap runs, this tab stays shown in every mode, so STOP LAP stays
  in view;
- Users & totals: Add user at the top (it asks for a category); a Show filter by people category; select
  a user, then "Edit <name>" to rename or delete them, set their category (our organisation, guest,
  special guest (client)), save a member's organisation email, or correct a total (recorded as a
  correction, with a reason); backups (Backup now, Restore) and the
  newest admin changes. Every change goes to the audit log;
- Roster: the same roster view as the read-only Roster window, with edit controls: a loco's train
  type, its own priority, and the priority of each type (each change logged). The source of each
  loco's history (a web address) is shown only in admin mode, everywhere.

"debug" means only the Throttle window's debug mode; there is no Debug tab.

Along the top, on every tab: the MUTE button (kitt_mute.py), one remembered on/off for the sound of
every loco with a checked mute function; and, while KITT is halted, a red HALT banner from the
occupancy engine (occupancy.py through link_occupancy.py) with the reason. In admin mode only, the
banner has an Acknowledge halt button (audited), and the Monitor tab's BLOCKS & TURNOUTS panel a
Checked by eye… button (a block empty, a loco placed, an unidentified train gone; audited first). The
plan marks where each block's occupancy comes from ([S], [L], [S+L], [?] with amber hatching).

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
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from services.pi_services import admin_token as at
from services.pi_services import beer_orders as bo
from services.pi_services import cirkitt_gui as cgui
from services.pi_services import kitt_admin as ka
from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_mute as km
from services.pi_services import kitt_users as ku
from services.pi_services import link_admin as lad
from services.pi_services import link_debug as ldb
from services.pi_services import link_decode as ld
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm
from services.pi_services import link_occupancy as lo
from services.pi_services import link_firmware as lfw
from services.pi_services import link_plan as lp
from services.pi_services import link_roster as lr
from services.pi_services import link_roster_view as lrv
from services.pi_services import link_routes as lro
from services.pi_services import link_schedule as lsc
from services.pi_services import link_stats as lst
from services.pi_services import link_sensors as lsn
from services.pi_services import link_system as ls
from services.pi_services import link_tap as lt
from services.pi_services import link_xref as lx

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
    "rfid": ("no line seen since KITT LINK started. Pi ↔ Mega lines appear while mega_feed holds the Mega's port;\n"
             "the RFID sketch prints only when a tag is read.\n"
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
WHERE_USED_SIZE = (820, 600)
JOB_PANEL_WIDTH = 660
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
    firmware = lfw.top_bar_text(state.firmware.attention(now))     # KITT LINK checks the firmware (view only)
    if firmware:
        status += "   " + _span(firmware, "#B45309", True)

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
    """The colour key: one short wrapped line under the plan, outside any scrolled window, so it is always
    in view and leaves the plan as much height as possible."""
    layout = state.layout
    if layout is None:
        return ""
    parts = [_span("KEY", None, True, "small")]
    for colour, meaning in lp.KEY + lp.FOCUS_KEY:
        parts.append(_span("━━\u00a0", colour, True, "small") + _span(_nowrap(meaning), DIM, size="small"))
    return "  ".join(parts) + "\n" + occupancy_key_markup()


def _nowrap(text: str) -> str:
    """No line break inside one key entry: the key wraps only between entries."""
    return text.replace(" ", "\u00a0")


def occupancy_key_markup() -> str:
    """The occupancy source tags drawn after each block's label (link_plan.OCCUPANCY_KEY), one short line."""
    parts = [_span("OCCUPANCY\u00a0FROM", None, True, "small")]
    for tag, colour, meaning in lp.OCCUPANCY_KEY:
        parts.append(_span(tag, colour, True, "small") + "\u00a0" + _span(_nowrap(meaning), DIM, size="small"))
    return "  ".join(parts)


def halt_markup(text: str) -> str:
    """The red HALT banner's text (occupancy.py)."""
    text = text[len("HALT: "):] if text.startswith("HALT: ") else text
    return _span(" HALT ", "#FFFFFF", True, background="#7F0000") + "  " + _span(text, "#FFFFFF", True)


def sensor_detail_markup(row: lsn.SensorRow, now: float) -> str:
    """The panel beside the sensor table for the selected sensor."""
    colour = HEALTH_COLOURS[row.health]
    lines = [_span(row.name, None, True, "large"), _span(row.where, DIM), "",
             _span("NOW  ", DIM) + _span(ls.HEALTH_WORDS[row.health], colour, True)]
    if row.now != ls.HEALTH_WORDS[row.health]:       # the reading, unless it only repeats the status
        lines.append(_span(row.now, colour, row.health != ls.PLACEHOLDER))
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


def wire_values(system: ls.System, mode: str, device: Optional[str] = None) -> List[list]:
    """Rows of the wire table: number, from, to, what, status, colour, weight. The wires of ``device`` (the one
    highlighted from "Where this sensor is used") are bold and blue."""
    out = []
    links = dict(ls.wire_numbers(system, mode))
    for number, src, dst, what, status, placeholder in ls.schedule_rows(system, mode):
        link = links.get(number)
        mine = device is not None and link is not None and device in (link.src, link.dst)
        colour = ls.LOGIC_BLUE if mine else ls.PLACEHOLDER_GREY if placeholder else ls.INK
        out.append([number, src, dst, what, status, colour, 700 if mine else 400])
    return out


def code_link_markup(code: lx.CodeView, shown: bool) -> str:
    """The "Show code" link in a job's description (empty when the job has no code)."""
    if not code.sections:
        return ""
    return (f'<a href="kitt:code">{"Hide code" if shown else "Show code"}</a>'
            + _span(f"  {code.title}, read-only", DIM))


def job_detail_markup(job: lsc.Job, code_link: str = "") -> str:
    """The panel beside the schedule table for the selected job. ``code_link``: the Show code link, under
    the job's name."""
    colour = JOB_COLOURS[job.status]
    lines = [_span(job.name, None, True, "large"), _span(f"{job.kind} · train {job.train}", DIM)]
    if code_link:
        lines.append(code_link)
    lines += ["",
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
LOCO_PANEL_WIDTH = 110
def snapshot_size(text: Optional[str]) -> Tuple[int, int]:
    """--snapshot-size WIDTHxHEIGHT (test only), else DEFAULT_SIZE; a bad or silly value also gives the default."""
    try:
        width, height = (int(v) for v in (text or "").lower().split("x"))
    except ValueError:
        return DEFAULT_SIZE
    return (width, height) if 640 <= width <= 4000 and 400 <= height <= 3000 else DEFAULT_SIZE


def svg_origin(svg: str) -> Tuple[float, float]:
    """The top-left of an SVG's viewBox (0, 0 when it has none): a cropped plan's drawing units start there."""
    match = re.search(r'viewBox="\s*(-?[0-9.]+)[ ,]+(-?[0-9.]+)', svg[:2000])
    try:
        return (float(match.group(1)), float(match.group(2))) if match else (0.0, 0.0)
    except ValueError:
        return (0.0, 0.0)


UI_FONT_ACTIVE = [False]        # set once D-DIN is found (apply_ui_font); the drawings then use it too


def apply_ui_font(window, Gtk) -> Optional[str]:
    """D-DIN on every KITT LINK widget except terminal-type views (link_admin.ui_font_css), when the Pi has
    it; otherwise nothing changes. Returns the family used, or None. ``Gtk``: the caller's gi module (this
    file imports GTK only inside run_gui). Shared with the Throttle window."""
    family = lad.ui_font(f.get_name() for f in window.get_pango_context().list_families())
    if family is None:
        return None
    css = Gtk.CssProvider()
    css.load_from_data(lad.ui_font_css(family))
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION - 1)
    UI_FONT_ACTIVE[0] = True
    return family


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


def loco_rows(state: lm.MonitorState, roster, now: float, names: Optional[Dict[int, str]] = None,
              admin: bool = False) -> List[LocoRow]:
    """One row per active loco for the table on the Monitor tab. ``names``: route id -> descriptive name
    (kitt/routes/routes.toml); a route without one shows the sketch's title. ``admin``: admin mode is
    on, so the tooltip may show where the history came from."""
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
                            lad.type_cell(entry), lad.history_tooltip(entry, admin)))
    return rows


def loco_cell_markup(row: LocoRow) -> str:
    """One loco in the tiny panel beside the plan: its number in its control colour, then speed and
    direction. Everything else is in the row's tooltip and on the train's card."""
    first = _span(str(row.cab), CONTROL_COLOURS.get(row.control_level, None), True)
    second = _span(f"{row.speed} {row.direction}".strip() or "—", DIM, size="small")
    return first + "\n" + second


def loco_tooltip(row: LocoRow) -> str:
    """The tiny panel's row tooltip (markup): what the three-line row used to say, then the history."""
    lines = [_span(row.label, None, True) + (_span(" · " + row.kind, DIM) if row.kind else ""),
             _esc(" · ".join(p for p in (f"{row.speed} {row.direction}".strip(), row.control, row.where, row.age) if p))]
    if row.route and row.route != "—":
        lines.append(_span(row.route, "#0B6E99"))
    if row.history:
        lines += ["", _esc(row.history)]
    return "\n".join(lines)


# -- Sensors: groups, the info popover, the where-used window (no GTK here, so they can be tested) ---------

WORST = (ls.FAULT, ls.STALE, ls.WAITING, ls.OK, ls.UNWATCHED, ls.PLACEHOLDER)


def sensor_groups(rows: List[lsn.SensorRow]) -> List[Tuple[str, str, str, str, List[lsn.SensorRow]]]:
    """(group key, title with count, summary, summary colour, rows) per group of the Sensors tab, in order."""
    by_key = {r.key: r for r in rows}
    out = []
    for group, title, keys in lx.groups_in(by_key):
        members = [by_key[k] for k in keys]
        counts: Dict[str, int] = {}
        for r in members:
            counts[r.health] = counts.get(r.health, 0) + 1
        summary = " · ".join(f"{counts[h]} {ls.HEALTH_WORDS[h]}" for h in WORST if counts.get(h))
        worst = next(h for h in WORST if counts.get(h))
        out.append((group, f"{title} ({len(members)})", summary, HEALTH_COLOURS[worst], members))
    return out


def sensor_xref_markup(spec: Optional[lx.SensorSpec]) -> str:
    """What a sensor is and where it is wired, for the Sensors tab details."""
    if spec is None:
        return ""
    lines = [_span("WIRED TO  ", DIM) + _esc(lx.wired_to(spec)), _span("SERVES  ", DIM) + _esc(spec.serves)]
    if spec.placeholder:
        lines.append(_span("PLACEHOLDER: not wired, or not known yet.", ls.PLACEHOLDER_GREY, True))
    lines.append(_span("Double-click the row to see where this sensor is used.", DIM))
    return "\n".join(lines)


def sensor_popover_markup(row: Optional[lsn.SensorRow], spec: Optional[lx.SensorSpec], refs: List[lx.Ref],
                          now: float) -> str:
    """The small info popover for a sensor clicked on the Monitor tab."""
    name = row.name if row is not None else spec.name if spec is not None else "?"
    lines = [_span(name, None, True)]
    for label, value in lx.popover_lines(spec, refs):
        colour = ls.PLACEHOLDER_GREY if value.startswith("PLACEHOLDER") else None
        lines.append(_span(f"{label}: ", DIM) + _span(value, colour, bool(colour)))
    if row is not None:
        lines.append(_span("Now: ", DIM) + _span(row.now, HEALTH_COLOURS[row.health], True))
        if row.last is not None:
            lines.append(_span("Last report: ", DIM) + _esc(f"{row.last.value}, {lm.fmt_age(now - row.last.ts)}"))
        lines.append(_span("Before that: ", DIM) + _esc(
            f"{row.previous.value}, until {lm.fmt_age(now - row.previous.ts)}" if row.previous is not None
            else "none seen"))
    lines.append(_span("Double-click the row to open it on the Sensors tab.", DIM))
    return "\n".join(lines)


def ref_go_label(ref: lx.Ref) -> str:
    """The Go button's label for one reference."""
    return {"wiring": "Go to Wiring", "schedule": "Go to Schedule"}.get(ref.tab or "", "Open file")


def ref_markup(ref: lx.Ref) -> str:
    """One reference line in the where-used window."""
    head = _span(f"{ref.source}:{ref.line}", "#0B6E99", True)
    if ref.note:
        head += _span(f"  {ref.note}", ls.PLACEHOLDER_GREY if ref.note == "PLACEHOLDER" else DIM)
    return head + "\n" + f'<span font_family="monospace">{_esc(ref.text)}</span>'


def card_rows(cab: int, roster, rows: List[LocoRow], admin: bool) -> List[Tuple[str, str]]:
    """The info card of a train clicked on the plan (link_roster.card_lines): (label, value) markup."""
    row = next((r for r in rows if r.cab == cab), None)
    entry = roster.get(cab)
    speed = f"{row.speed} {row.direction}".strip() if row is not None else ""
    lines = lr.card_lines(cab, entry, row.where if row is not None else "", speed, admin)
    return [(_span(label.upper(), ADMIN_PURPLE if label == "Source" else DIM, True),
             _span(value, None, label in ("ID", "TYPE", "Priority"))) for label, value in lines]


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


def pending_blocks(state: lm.MonitorState, roster, now: float) -> Tuple[str, ...]:
    """The next block ahead of each active train, where nothing is guessed (link_locos.next_block)."""
    if state.layout is None:
        return ()
    active = state.locos.active(now)
    found = {llo.next_block(state.layout, llo.locate(seen, roster, state.layout, active)) for seen in active}
    return tuple(sorted(b for b in found if b))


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
SPECIAL_GOLD = "#8A6100"        # a special guest's (client's) order on the Orders tab: served first


class OrdersTab:
    """The Orders tab, for everyone: the Order beer box, the fridge line, the big-order question and the
    live beer queue with a Cancel button per open order. ``Gtk`` and ``Pango`` are passed in because
    GTK is imported only when the window opens. ``changed`` is called after anything was ordered or
    cancelled (the Statistics tab and the Console's name list then update). ``admin`` says whether admin
    mode is on (only then can a released order be put back in the queue). ``session`` (KITT LINK's
    AdminSession, or None): putting an order back in the queue counts as admin activity and goes in the
    admin audit first (logged or not done)."""

    COLUMNS = ("#", "Name", "Ordered", "Delivered", "Outstanding", "State", "Train", "Note", "")

    NAMES_EVERY_S = 5.0             # the saved names for the completion are read again this often

    def __init__(self, Gtk, Pango, window, users: ku.Users, queue: bo.BeerQueue, pi_user: str, snapshot: bool,
                 changed: Callable[[], None], admin: Callable[[], bool], session=None,
                 admin_shown: Optional[Callable[[], bool]] = None) -> None:
        self.Gtk, self.Pango, self.window = Gtk, Pango, window
        self.users, self.queue, self.pi_user = users, queue, pi_user
        self.snapshot, self.changed, self.admin = snapshot, changed, admin
        self.session = session
        self.admin_shown = admin_shown or admin     # the admin buttons are drawn (a --snapshot-admin picture too)
        self._names_at: Optional[float] = None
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
        self._names_at = time.monotonic()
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
        if self.session is not None:
            self.session.touch()
            try:               # logged or not done: the admin audit line first
                self.session.audit("order put back in queue", strict=True, order=row.id, name=row.name,
                                   before=bo.RELEASED, after=bo.QUEUED)
            except OSError as exc:
                self.tell(False, f"Cannot write the admin audit log ({exc}), so nothing was changed.")
                return
        try:
            self.tell(True, self.queue.requeue(row.id, lad.order_by(self.pi_user, "Orders tab, admin mode")))
        except (ku.UserError, OSError) as exc:
            self.tell(False, f"Not changed: {exc}")
            if self.session is not None:
                self.session.audit("order put back in queue: not done", order=row.id, reason=str(exc))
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
        if force or self._names_at is None or time.monotonic() - self._names_at >= self.NAMES_EVERY_S:
            self.refresh_names()       # the name box completes saved names from the start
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
        admin = self.admin_shown()
        key = [r for r in rows] + [admin]
        if force or key != self.shown_rows:
            self.shown_rows = key
            self._draw(rows, admin)
        done = bo.finished_rows(state)
        if done:
            lines = [_span(f"{o.id} {o.name}: {o.state}, {o.delivered} of {o.ordered}", DIM)
                     + (_span(f" ({o.attention})", BAD_RED, True) if o.attention else "") for o in done]
            self.finished.set_markup(_span("RECENTLY FINISHED: ", DIM, True) + _span(" · ", DIM).join(lines))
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
            self._cell(row.for_whom, 1, index, SPECIAL_GOLD if row.category == ku.SPECIAL_GUEST else None, True)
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
    box.pack_start(Gtk.Label(label="Category:", xalign=0), False, False, 0)
    category = Gtk.ComboBoxText()
    for value, label in lad.category_choices():
        category.append(value, label)
    box.pack_start(category, False, False, 0)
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
            chosen = category.get_active_id()
            if not chosen:
                note.set_markup(_span("Pick a category: our organisation, guest or special guest (client).",
                                      BAD_RED, True))
                continue
            if not allowed():          # admin mode may have re-locked while the dialog was open
                return False, "Admin mode is off: nothing was changed. Type admin on the Console tab."
            try:
                added = users.add(name, by=by, audited=True, category=chosen)
                return True, f"Added {added} ({ku.category_label(users.category(added)).lower()})."
            except (ku.UserError, OSError) as exc:
                note.set_markup(_span(str(exc), BAD_RED, True))
    finally:
        dialog.destroy()


def build_halt_banner(Gtk, Pango):
    """The red HALT banner under the header (occupancy.py), hidden until KITT halts: the reason, and an
    Acknowledge button that only admin mode shows. Returns (box, label, button, note label)."""
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    box.get_style_context().add_class("kitt-halt")
    label = Gtk.Label(xalign=0)
    label.set_line_wrap(True)
    label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    label.set_margin_start(10)
    label.set_margin_top(4)
    label.set_margin_bottom(4)
    box.pack_start(label, True, True, 0)
    note = Gtk.Label(xalign=1)
    box.pack_start(note, False, False, 0)
    button = Gtk.Button(label="Acknowledge halt")
    button.set_tooltip_text("Admin mode only. Clears the HALT once you have checked the track. The blocks behind "
                            "it stay occupied until their detectors read clear. Written to the audit log.")
    button.set_margin_top(3)
    button.set_margin_bottom(3)
    button.set_margin_end(6)
    button.set_no_show_all(True)
    box.pack_start(button, False, False, 0)
    box.set_no_show_all(True)
    label.show()
    note.show()
    return box, label, button, note


EYE_CLEAR, EYE_PLACE, EYE_DROP = "clear", "place", "drop"


def checked_by_eye_dialog(Gtk, window, blocks: Sequence[Tuple[str, str]], locos: Sequence[Tuple[int, str]],
                          unidentified: Sequence[Tuple[str, Sequence[str]]],
                          apply: Callable[[tuple], Tuple[bool, str]]) -> Tuple[bool, str]:
    """Monitor tab, admin mode: record what an admin has checked by eye on the layout, for the occupancy
    engine. One of: a block is empty (EYE_CLEAR, block), a loco is in a block (EYE_PLACE, cab, block,
    direction or ""), an unidentified train is not on the track (EYE_DROP, key). ``blocks``: (name, title);
    ``locos``: (cab, label); ``unidentified``: (key, blocks). ``apply`` records the choice and returns
    (ok, message); a refusal keeps the dialog open with the reason. Returns (ok, message)."""
    dialog = Gtk.Dialog(title="Checked by eye", transient_for=window, modal=True)
    dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Record", Gtk.ResponseType.OK)
    box = dialog.get_content_area()
    box.set_spacing(6)
    box.set_border_width(10)
    intro = Gtk.Label(xalign=0)
    intro.set_line_wrap(True)
    intro.set_max_width_chars(60)
    intro.set_markup(_span("Record only what you have just looked at on the layout. KITT never guesses: what "
                           "you record here is written to the admin audit log with your name.", DIM))
    box.pack_start(intro, False, False, 0)

    def combo(rows):
        widget = Gtk.ComboBoxText()
        for ident, text in rows:
            widget.append(str(ident), text)
        if rows:
            widget.set_active(0)
        return widget

    clear_radio = Gtk.RadioButton.new_with_label(None, "This block is empty:")
    clear_block = combo(blocks)
    place_radio = Gtk.RadioButton.new_with_label_from_widget(clear_radio, "This loco is in this block:")
    place_loco = combo(locos)
    place_block = combo(blocks)
    place_dir = combo([("", "direction not known"), ("CW", "heading CW (clockwise on the plan)"),
                       ("CCW", "heading CCW (anticlockwise on the plan)")])
    drop_radio = Gtk.RadioButton.new_with_label_from_widget(clear_radio,
                                                             "This unidentified train is not on the track:")
    drop_train = combo([(key, f"{key} (may be in {', '.join(where) or 'no block'})") for key, where in unidentified])
    if not unidentified:
        drop_radio.set_sensitive(False)
        drop_radio.set_tooltip_text("KITT tracks no unidentified train now.")
    grid = Gtk.Grid(column_spacing=8, row_spacing=6)
    grid.attach(clear_radio, 0, 0, 1, 1)
    grid.attach(clear_block, 1, 0, 2, 1)
    grid.attach(place_radio, 0, 1, 1, 1)
    grid.attach(place_loco, 1, 1, 1, 1)
    grid.attach(place_block, 2, 1, 1, 1)
    grid.attach(place_dir, 1, 2, 2, 1)
    grid.attach(drop_radio, 0, 3, 1, 1)
    grid.attach(drop_train, 1, 3, 2, 1)
    box.pack_start(grid, False, False, 0)

    def sensitive(*_args) -> None:
        clear_block.set_sensitive(clear_radio.get_active())
        for widget in (place_loco, place_block, place_dir):
            widget.set_sensitive(place_radio.get_active())
        drop_train.set_sensitive(drop_radio.get_active() and bool(unidentified))

    for radio in (clear_radio, place_radio, drop_radio):
        radio.connect("toggled", sensitive)
    sensitive()
    note = Gtk.Label(xalign=0)
    note.set_line_wrap(True)
    note.set_max_width_chars(60)
    box.pack_start(note, False, False, 0)
    dialog.show_all()
    try:
        while True:
            if dialog.run() != Gtk.ResponseType.OK:
                return False, ""
            if clear_radio.get_active():
                choice = (EYE_CLEAR, clear_block.get_active_id())
            elif place_radio.get_active():
                loco = place_loco.get_active_id()
                choice = (EYE_PLACE, int(loco) if loco else None, place_block.get_active_id(),
                          place_dir.get_active_id() or "")
            else:
                choice = (EYE_DROP, drop_train.get_active_id())
            if any(part is None for part in choice):
                note.set_markup(_span("Choose a block, a loco or a train first.", BAD_RED, True))
                continue
            ok, message = apply(choice)
            if ok:
                return True, message
            note.set_markup(_span(message, BAD_RED, True))
            if message.startswith("Admin mode is off"):
                return False, message
    finally:
        dialog.destroy()


def run_gui(args, clock: Callable[[], float] = time.time) -> int:
    snapshot_admin = bool(getattr(args, "snapshot_admin", False))
    # PLACEHOLDER gate kept from before developer mode existed: --cirkitt-preview also shows the Cirkitt
    # Designer tab (only that one). Developer mode itself is entered with dev in the Console.
    developer_preview = bool(getattr(args, "cirkitt_preview", False))
    refused = lad.check_tab_arg(args.tab, args.snapshot is not None, snapshot_admin, developer_preview)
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
            self._origin = (0.0, 0.0)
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
                self._on_click((event.x - left) / self._scale + self._origin[0],
                               (event.y - top) / self._scale + self._origin[1])
            return True

        def to_widget(self, x: float, y: float) -> Optional[Tuple[float, float]]:
            """A point in drawing units as a position in this widget (None until drawn)."""
            if self._scale <= 0 or self._drawn == (0, 0):
                return None
            width, height = self._size
            x, y = x - self._origin[0], y - self._origin[1]
            return ((width - self._drawn[0]) / 2 + x * self._scale, (height - self._drawn[1]) / 2 + y * self._scale)

        def set_svg(self, svg: str) -> None:
            self.svg = lad.svg_with_font(svg) if UI_FONT_ACTIVE[0] and svg else svg
            self._origin = svg_origin(svg)          # a cropped viewBox (lp.panel_svg) starts here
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
        window.set_size_request(*snapshot_size(getattr(args, "snapshot_size", None)))
    else:
        window.set_default_size(*DEFAULT_SIZE)
    apply_ui_font(window, Gtk)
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
    leave_button.set_tooltip_text("Turns admin mode (and developer mode) off now and hides their tabs.")
    leave_button.set_margin_top(3)
    leave_button.set_margin_bottom(3)
    leave_button.set_margin_end(6)
    banner.pack_start(leave_button, False, False, 0)
    banner.set_no_show_all(True)
    banner_label.show()
    leave_button.show()
    outer.pack_start(banner, False, False, 0)
    halt_box, halt_label, halt_ack, halt_note = build_halt_banner(Gtk, Pango)
    outer.pack_start(halt_box, False, False, 0)
    css = Gtk.CssProvider()
    css.load_from_data(b"button.kitt-stop { background-image: none; background-color: #C62828; color: #FFFFFF; }"
                       b" button.kitt-stop:disabled { background-color: #E0B4B4; }"
                       b" button.kitt-muted { background-image: none; background-color: #B45309; color: #FFFFFF; }"
                       b" box.kitt-admin { background-color: #6A1B9A; border-radius: 4px; }"
                       b" box.kitt-focus { background-color: #FFF3C4; border-radius: 4px; }"
                       b" treeview.kitt-locos:selected { background-color: #F1E1F7; color: #202020; }"
                       b" frame.kitt-card { background-color: #FFFFFF; border: 2px solid #8E24AA;"
                       b" border-radius: 6px; }"
                       b" box.kitt-halt { background-color: #C62828; border-radius: 4px; }")
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    notebook = Gtk.Notebook()
    outer.pack_start(notebook, True, True, 0)
    # The Monitor tab in quarters: the layout always holds the top-left quarter (homogeneous rows and columns,
    # so it keeps a quarter at every window size), blocks, turnouts and sensors the top-right, the two link
    # panes the bottom half.
    quarters = Gtk.Grid(row_homogeneous=True, column_homogeneous=True, row_spacing=6, column_spacing=6)
    quarters.set_border_width(4)
    notebook.append_page(quarters, Gtk.Label(label=TAB_TITLES["monitor"]))

    top = Gtk.Frame()
    top_title = Gtk.Label(xalign=0)
    top_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    top_head.pack_start(top_title, False, False, 0)
    top.set_label_widget(top_head)
    top_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    top_box.set_border_width(0)
    # Clicking a train's ID on the plan shows its info card beside it, over the top half (Gtk.Overlay).
    plan_overlay = Gtk.Overlay()
    card = Gtk.Frame()
    card.get_style_context().add_class("kitt-card")
    card.set_halign(Gtk.Align.END)          # over the locomotives side, so the track plan stays in view
    card.set_valign(Gtk.Align.START)
    card_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    card_box.set_border_width(8)
    card_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    card_title = Gtk.Label(xalign=0)
    card_head.pack_start(card_title, True, True, 0)
    card_close = Gtk.Button(label="×")
    card_close.set_relief(Gtk.ReliefStyle.NONE)
    card_close.set_tooltip_text("Close this card (Esc)")
    card_head.pack_start(card_close, False, False, 0)
    card_box.pack_start(card_head, False, False, 0)
    card_grid = Gtk.Grid(column_spacing=10, row_spacing=1)
    card_box.pack_start(card_grid, False, False, 0)
    card_foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    card_key = Gtk.Label(xalign=0)
    card_key.set_markup(_span(llo.PRIORITY_KEY, DIM))
    card_foot.pack_start(card_key, True, True, 0)
    card_roster = Gtk.Button(label="View entire roster")
    card_roster.set_tooltip_text("Opens the roster in its own window: view only.")
    card_foot.pack_start(card_roster, False, False, 0)
    card_box.pack_start(card_foot, False, False, 0)
    card.add(card_box)
    card.set_no_show_all(True)
    card_box.show_all()
    plan_overlay.add_overlay(card)
    # The track plan fills the quadrant: nothing sits under it. The key opens from a button in the panel's
    # title line; the occupancy and picked-loco lines float over the plan's bottom edge.
    plan_stack = Gtk.Overlay()
    plan_view = PlanView(on_click=lambda x, y: plan_clicked(x, y))
    plan_stack.add(plan_view)
    key_label = Gtk.Label(xalign=0)
    key_label.set_line_wrap(True)
    key_label.set_line_wrap_mode(Pango.WrapMode.WORD)
    key_label.set_max_width_chars(70)
    key_label.set_markup(key_markup(state))
    key_label.set_margin_start(8)
    key_label.set_margin_end(8)
    key_label.set_margin_top(6)
    key_label.set_margin_bottom(6)
    key_button = Gtk.MenuButton(label="Key")
    key_button.set_relief(Gtk.ReliefStyle.NONE)
    key_button.set_tooltip_text("What the colours and [S] [L] [?] tags on the plan mean")
    key_popover = Gtk.Popover()
    key_popover.add(key_label)
    key_label.show()
    key_button.set_popover(key_popover)
    top_head.pack_start(key_button, False, False, 0)
    # The occupancy and picked-loco notes sit in the title line, one line each (full text on hover), so
    # nothing covers the plan.
    occ_label = Gtk.Label(xalign=0)       # "Occupancy unknown in N blocks"
    loco_info = Gtk.Label(xalign=0)
    for note_label in (occ_label, loco_info):
        note_label.set_ellipsize(Pango.EllipsizeMode.END)
        note_label.set_single_line_mode(True)
        note_label.connect("notify::label", lambda lab, _p: lab.set_tooltip_markup(lab.get_label() or None))
        top_head.pack_start(note_label, True, True, 0)
    top_box.pack_start(plan_stack, True, True, 0)
    # -- the locomotives, in a panel at the plan's side that folds away: click highlights, double click controls --
    data_dir = pathlib.Path(args.data_dir)
    overrides_path = data_dir / llo.OVERRIDES.name
    roster, roster_problem = llo.load_roster(overrides=overrides_path)
    type_ranks = llo.type_priorities(overrides_path)       # each type's priority in force
    writeups, writeups_problem = lr.load_writeups()
    # The occupancy engine (occupancy.py): fed in tick(), drawn on the plan, HALT banner above. It shares
    # its report and HALT latch through files in data_dir, but never from a demo, a replay or a snapshot.
    # On a live tap, the CSB1's detectors count as UNKNOWN while the CSB1 link cannot be seen.
    occ, occ_problem = lo.Tracker.build(state.layout.diagram if state.layout is not None else None, args.layout,
                                        bool(args.demo), data_dir, roster,
                                        persist=args.snapshot is None and not args.demo and args.replay is None,
                                        watch_csb1=isinstance(source, lm.SocketSource))
    RosterView = lrv.roster_view_class()
    route_names: Dict[int, str] = {}      # route id -> descriptive name (filled with the Test & routes tab's routes)
    loco_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    loco_panel.set_size_request(LOCO_PANEL_WIDTH, -1)
    loco_head = Gtk.Label(xalign=0)
    loco_head.set_line_wrap(True)
    loco_head.set_max_width_chars(12)
    loco_head.set_markup(_span("LOCOS", None, True, "small"))
    loco_head.set_tooltip_text("Click: show it and its clear path. Double-click: control it. Esc: clear. "
                               "Point at a row: its history. Click a train on the plan: its card.")
    loco_panel.pack_start(loco_head, False, False, 0)
    roster_open_button = Gtk.Button(label="Roster")
    roster_open_button.set_tooltip_text("Opens the roster in its own window: view only.")
    roster_open_button.set_halign(Gtk.Align.START)
    loco_panel.pack_start(roster_open_button, False, False, 0)
    # picture, cab, loco, speed, direction, route, control, control colour, where, last report, type,
    # history tooltip (markup), the row as three short lines (markup)
    loco_store = Gtk.ListStore(GdkPixbuf.Pixbuf, int, str, str, str, str, str, str, str, str, str, str, str)
    loco_table = Gtk.TreeView(model=loco_store)
    loco_table.set_headers_visible(False)
    loco_table.get_style_context().add_class("kitt-locos")     # a light pick colour, so the dim text stays readable
    loco_table.set_tooltip_column(11)       # each row: the loco's model, train type and history
    picture_column = Gtk.TreeViewColumn("", Gtk.CellRendererPixbuf(), pixbuf=0)
    picture_column.set_visible(False)       # the panel is tiny: number and speed only (details in the tooltip)
    loco_table.append_column(picture_column)
    loco_renderer = Gtk.CellRendererText()
    loco_renderer.set_property("wrap-mode", Pango.WrapMode.WORD_CHAR)
    loco_renderer.set_property("wrap-width", LOCO_PANEL_WIDTH - 12)
    loco_table.append_column(Gtk.TreeViewColumn("Loco", loco_renderer, markup=12))
    loco_scroll = Gtk.ScrolledWindow()
    loco_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    loco_scroll.add(loco_table)
    loco_panel.pack_start(loco_scroll, True, True, 0)
    loco_empty = Gtk.Label(xalign=0, yalign=0)
    loco_empty.set_line_wrap(True)
    loco_empty.set_max_width_chars(12)
    loco_empty.set_markup(_span("none reported yet", DIM, size="small"))
    loco_empty.set_tooltip_text("No locomotive reported yet. The CSB1 reports a loco when a throttle or an "
                                "automation drives it.")
    loco_panel.pack_start(loco_empty, False, False, 0)
    top_box.pack_start(loco_panel, False, False, 0)     # always shown: tiny, no fold-away bar (owner, 2026-12-11)
    plan_overlay.add(top_box)
    top.add(plan_overlay)
    pictures: Dict[str, Optional[object]] = {}


    def picture(path: Optional[str]):
        if path is None:
            return None
        if path not in pictures:
            try:
                pictures[path] = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 60, 18)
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
    quarters.attach(top, 0, 0, 1, 1)

    # -- top right: blocks and turnouts, and the sensors (click: what it is; double-click: the Sensors tab) --
    right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    blocks_frame = Gtk.Frame()
    blocks_title = Gtk.Label(xalign=0)
    blocks_title.set_markup(_span("BLOCKS & TURNOUTS", None, True))
    blocks_frame.set_label_widget(blocks_title)
    side_label = Gtk.Label(xalign=0, yalign=0)
    side_label.set_line_wrap(True)
    side_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    side_label.set_margin_start(6)
    side_label.set_margin_top(4)
    side_scroll = Gtk.ScrolledWindow()      # so the list never makes the window taller than the screen
    side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    side_scroll.set_shadow_type(Gtk.ShadowType.NONE)
    side_scroll.add(side_label)
    side_scroll.set_size_request(SIDE_WIDTH, -1)
    blocks_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    blocks_box.pack_start(side_scroll, True, True, 0)
    watch_label = Gtk.Label(xalign=0)
    watch_label.set_line_wrap(True)
    watch_label.set_max_width_chars(40)
    watch_label.set_margin_start(6)
    watch_label.set_margin_bottom(4)
    blocks_box.pack_start(watch_label, False, False, 0)
    # Admin mode only: record what an admin has checked by eye (a block empty, a loco placed, an
    # unidentified train gone), for the occupancy engine. Behind a button and a dialog, audited.
    eye_button = Gtk.Button(label="Checked by eye…")
    eye_button.set_tooltip_text("Admin mode only. Tell KITT what you have just checked on the layout: a block is "
                                "empty, a loco is in a block, or an unidentified train is not on the track. "
                                "Written to the audit log; forgotten when KITT LINK closes.")
    eye_button.set_halign(Gtk.Align.START)
    eye_button.set_margin_start(6)
    eye_button.set_margin_bottom(4)
    eye_button.set_no_show_all(True)
    blocks_box.pack_start(eye_button, False, False, 0)
    blocks_frame.add(blocks_box)
    right.pack_start(blocks_frame, False, False, 0)
    monitor_sensors_frame = Gtk.Frame()
    monitor_sensors_title = Gtk.Label(xalign=0)
    monitor_sensors_title.set_markup(_span("SENSORS", None, True))
    monitor_sensors_frame.set_label_widget(monitor_sensors_title)
    # key, name, where, status, now, last report, before that, status colour (shared with the Test & routes tab)
    sensor_store = Gtk.ListStore(str, str, str, str, str, str, str, str)
    monitor_sensors = Gtk.TreeView(model=sensor_store)
    monitor_sensors.set_tooltip_text("Click a sensor: what it is and where it is wired. "
                                     "Double-click: open it on the Sensors tab.")
    for index, heading in ((1, "Sensor"), (3, "Status"), (4, "Now")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index in (3, 4):
            column.add_attribute(renderer, "foreground", 7)
            renderer.set_property("weight", Pango.Weight.BOLD)
        if index != 3:
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
        column.set_resizable(True)
        column.set_expand(index in (1, 4))
        monitor_sensors.append_column(column)
    monitor_sensors_scroll = Gtk.ScrolledWindow()
    monitor_sensors_scroll.add(monitor_sensors)
    monitor_sensors_frame.add(monitor_sensors_scroll)
    right.pack_start(monitor_sensors_frame, True, True, 0)
    quarters.attach(right, 1, 0, 1, 1)
    sensor_popover = Gtk.Popover()
    sensor_popover.set_relative_to(monitor_sensors)
    sensor_popover.set_position(Gtk.PositionType.LEFT)
    popover_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    popover_box.set_border_width(8)
    popover_label = Gtk.Label(xalign=0)
    popover_label.set_line_wrap(True)
    popover_label.set_width_chars(46)
    popover_label.set_max_width_chars(52)
    popover_box.pack_start(popover_label, False, False, 0)
    popover_button = Gtk.Button(label="Open on the Sensors tab")
    popover_box.pack_start(popover_button, False, False, 0)
    popover_box.show_all()
    sensor_popover.add(popover_box)

    # -- bottom half: the two link panes --
    bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
    panes: Dict[str, Pane] = {link: Pane(link) for link in lt.LINKS}
    for link in lt.LINKS:
        bottom.pack_start(panes[link], True, True, 0)
    quarters.attach(bottom, 0, 1, 2, 1)

    ui = {"sensor": None, "device": None, "job": None, "loco": None, "tab": TABS.index(args.tab),
          "wiring": "power", "note": "", "route": None, "sensor_focus": None, "expanded": set(),
          "wiring_device": None, "wiring_for": None, "code_shown": False, "code_hl": None, "code_key": None,
          "card": None, "marks": {}, "user": None, "editing": None}
    roster_window: Dict[str, object] = {"window": None, "view": None}

    def plan_clicked(x: float, y: float) -> None:
        """A click on the plan: on a train's ID, pick it and show its info card; elsewhere, close the card."""
        hit = lp.hit_mark(ui["marks"], x, y)
        if hit is None:
            ui["card"] = None
        else:
            ui["card"] = int(hit)
            ui["loco"], ui["note"] = int(hit), ""
            for row in loco_store:              # the table follows the pick
                if row[1] == ui["loco"]:
                    loco_table.get_selection().select_iter(row.iter)
        refresh(clock(), force=True)

    def refresh_card(rows: List[LocoRow]) -> None:
        cab = ui["card"]
        if cab is not None and not any(r.cab == cab for r in rows):
            ui["card"] = cab = None              # no longer active: the card closes
        if cab is None:
            card.hide()
            return
        entry = roster.get(cab)
        content = card_rows(cab, roster, rows, admin_view())
        if content != ui.get("card_content"):
            ui["card_content"] = content
            card_title.set_markup(_span(f"{cab}" + (f" · {entry.name}" if entry is not None and entry.name else ""),
                                        None, True, "large"))
            for child in card_grid.get_children():
                card_grid.remove(child)
            for i, (label, value) in enumerate(content):   # two columns of four; the source (admin) below
                column, row = (0, 4 + i - 8) if i >= 8 else (2 * (i // 4), i % 4)
                name = Gtk.Label(xalign=0, yalign=0)
                name.set_markup(label)
                text = Gtk.Label(xalign=0)     # no wrapping: the card keeps its natural height
                text.set_markup(value)
                text.set_ellipsize(Pango.EllipsizeMode.END)
                text.set_max_width_chars(30 if i < 8 else 64)
                card_grid.attach(name, column, row, 1, 1)
                card_grid.attach(text, column + 1, row, 1 if i < 8 else 3, 1)
            card_grid.show_all()
        mark = ui["marks"].get(str(cab))
        at = plan_view.to_widget(*mark) if mark is not None else None
        at = plan_view.translate_coordinates(plan_overlay, int(at[0]), int(at[1])) if at is not None else None
        if at is not None:                       # beside the train's ID, kept inside the top half
            alloc = plan_overlay.get_allocation()
            width, height = card.get_preferred_width()[1], card.get_preferred_height()[1]
            x = at[0] + 24 if at[0] + 24 + width <= alloc.width else at[0] - 24 - width
            y = min(max(0, at[1] - 20), max(0, alloc.height - height))
            card.set_margin_start(int(max(0, x)))
            card.set_margin_top(int(y))
        card.show()

    def roster_type_ranks() -> Dict[str, int]:
        return type_ranks

    def open_roster_window(_button=None) -> None:
        """The read-only Roster window: the same view as the Roster tab, without edit controls."""
        win = roster_window["window"]
        if win is not None:
            win.present()
            return
        offscreen = args.snapshot is not None
        win = Gtk.OffscreenWindow() if offscreen else Gtk.Window(title="KITT LINK · Roster (view only)")
        if offscreen:
            win.set_size_request(1400, 720)
        else:
            win.set_transient_for(window)
            win.set_default_size(1400, 720)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(6)
        view = RosterView(editable=False)
        box.pack_start(view, True, True, 0)
        if not offscreen:
            close = Gtk.Button(label="Close")
            close.set_halign(Gtk.Align.END)
            close.connect("clicked", lambda _b: win.destroy())
            box.pack_start(close, False, False, 0)
        win.add(box)

        def gone(*_args) -> None:
            roster_window["window"], roster_window["view"] = None, None

        win.connect("destroy", gone)
        roster_window["window"], roster_window["view"] = win, view
        view.update(roster, roster_problem, writeups, writeups_problem, roster_type_ranks(), admin_view())
        if ui["card"] is not None:
            view.select(ui["card"])
        win.show_all()

    card_close.connect("clicked", lambda _b: (ui.__setitem__("card", None), refresh(clock(), force=True)))
    card_roster.connect("clicked", open_roster_window)
    roster_open_button.connect("clicked", open_roster_window)

    def open_throttle(cab: int) -> None:
        """The Throttle window is its own program: KITT LINK only starts it and never sends anything."""
        import importlib.util
        import subprocess

        if importlib.util.find_spec("services.pi_services.throttle_gui") is None:
            ui["note"] = (f"Control {cab}: the Throttle window is not built yet (next update; it starts in dry "
                          "run, sending nothing until it is armed).")
        else:
            # In admin mode the window gets the proof of it (a token, in its environment and never on the
            # command line), so throttle debug can open with CONFIRM alone. Otherwise debug stays greyed.
            token = session.token()
            subprocess.Popen([sys.executable, "-m", "services.pi_services.throttle_gui", "--loco", str(cab),
                              "--data-dir", str(data_dir)],          # where the occupancy report is shared
                             cwd=str(lm.REPO), start_new_session=True, env=at.child_environment(token))
            if token:
                ui["note"] = f"Opening the Throttle window for {cab}: throttle debug available (admin mode)."
            elif session.is_admin():
                ui["note"] = (f"Opening the Throttle window for {cab}; throttle debug is not available: "
                              f"{session.token_problem or 'no private runtime folder for the admin proof'}.")
            else:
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

    # -- where each sensor is used (link_xref): built once; a problem is shown, never fatal --
    try:
        xref = lx.build(diagram=state.layout.diagram if state.layout is not None else None, system=system,
                        layout_dir=args.layout, system_path=args.system)
    except Exception as exc:       # a damaged file must not stop KITT LINK
        xref = lx.Index(problems=[f"where-used index not built: {exc}"])
    xref_vpins = [(int(k[5:]), s.name, s.serves) for k, s in xref.specs.items() if k.startswith("vpin:")]
    xref_planned = lx.occupancy_rows(xref)        # occupancy.toml's RFID readers and IR sensors
    code_css = Gtk.CssProvider()
    code_css.load_from_data(b"textview.kitt-code, textview.kitt-code text { font-family: 'JetBrains Mono', "
                            b"'DejaVu Sans Mono', monospace; font-size: 10pt; }")
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(), code_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    # -- Sensors tab: the sensors grouped by type (click a group to open it), and the selected one's details --
    sensors_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    sensors_page.set_border_width(6)
    # key, name, where, status, now, last report, before that, status colour, weight, background
    sensor_tree_store = Gtk.TreeStore(str, str, str, str, str, str, str, str, int, str)
    sensor_filter = sensor_tree_store.filter_new()
    sensor_table = Gtk.TreeView(model=sensor_filter)
    for index, heading in enumerate(("Sensor", "Where", "Status", "Now", "Last report", "Before that"), 1):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index, weight=8, cell_background=9)
        if index in (3, 4):
            column.add_attribute(renderer, "foreground", 7)
        if index == 4:
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column.set_expand(True)
        column.set_resizable(True)
        sensor_table.append_column(column)
    table_scroll = Gtk.ScrolledWindow()
    table_scroll.add(sensor_table)
    sensors_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    sensors_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    sensors_note = Gtk.Label(xalign=0)
    sensors_note.set_line_wrap(True)
    sensors_note.set_markup(_span("Every sensor KITT knows about, by type. Click a group to open it. Grey = "
                                  "PLACEHOLDER (not wired yet). Double-click a sensor: where it is used. View only.",
                                  DIM))
    sensors_bar.pack_start(sensors_note, True, True, 0)
    expand_button = Gtk.Button(label="Expand all")
    collapse_button = Gtk.Button(label="Collapse all")
    sensors_bar.pack_start(expand_button, False, False, 0)
    sensors_bar.pack_start(collapse_button, False, False, 0)
    sensors_left.pack_start(sensors_bar, False, False, 0)
    # The focus bar: shown while the tab shows one sensor only (from the Monitor tab or a code link).
    focus_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    focus_bar.get_style_context().add_class("kitt-focus")
    focus_label = Gtk.Label(xalign=0)
    focus_label.set_margin_start(8)
    focus_bar.pack_start(focus_label, True, True, 0)
    focus_all = Gtk.Button(label="Show all")
    focus_all.set_margin_top(2)
    focus_all.set_margin_bottom(2)
    focus_all.set_margin_end(4)
    focus_bar.pack_start(focus_all, False, False, 0)
    focus_bar.set_no_show_all(True)
    focus_label.show()
    focus_all.show()
    sensors_left.pack_start(focus_bar, False, False, 0)
    sensors_left.pack_start(table_scroll, True, True, 0)
    if xref.problems:
        xref_note = Gtk.Label(xalign=0)
        xref_note.set_line_wrap(True)
        xref_note.set_markup(_span("Where-used index: " + "; ".join(xref.problems), "#B45309"))
        sensors_left.pack_start(xref_note, False, False, 0)
    sensors_page.pack_start(sensors_left, True, True, 0)
    sensor_frame, sensor_detail = detail_panel()
    sensors_page.pack_start(sensor_frame, False, False, 0)
    notebook.append_page(sensors_page, Gtk.Label(label=TAB_TITLES["sensors"]))
    tree = {"shape": None, "rows": {}}      # the groups and keys the tree was built for; key -> row (last refresh)

    def sensor_visible(model, it, _data=None) -> bool:
        """While focused on one sensor, only that sensor and its group are shown."""
        focus = ui["sensor_focus"]
        key = model[it][0]
        if not focus or key is None:
            return True
        return key == focus or key == f"group:{lx.group_for(focus)}"

    sensor_filter.set_visible_func(sensor_visible)

    def tree_iter(key: str):
        """The filter-model iter of a sensor or group row, or None (also while it is filtered out)."""
        found = []

        def look(model, _path, it, _data=None) -> bool:
            if model[it][0] == key:
                found.append(it.copy())
                return True
            return False

        sensor_tree_store.foreach(look)
        if not found:
            return None
        ok, it = sensor_filter.convert_child_iter_to_iter(found[0])
        return it if ok else None

    def show_sensor(key: str) -> None:
        """Open the sensor's group, select the sensor and scroll to it."""
        group = f"group:{lx.group_for(key)}"
        ui["expanded"].add(group)
        group_it = tree_iter(group)
        if group_it is not None:
            sensor_table.expand_row(sensor_filter.get_path(group_it), False)
        it = tree_iter(key)
        if it is None:
            return
        path = sensor_filter.get_path(it)
        sensor_table.get_selection().select_path(path)
        sensor_table.scroll_to_cell(path, None, True, 0.3, 0.0)

    def go_to_sensor(key: Optional[str], focus: bool = True) -> None:
        """The Sensors tab with this sensor highlighted (selected and scrolled to); ``focus`` shows only it."""
        if not key or (key not in tree["rows"] and key not in xref.specs):
            return
        ui["sensor"] = key
        ui["sensor_focus"] = key if focus else None
        sensor_popover.popdown()
        notebook.set_current_page(TABS.index("sensors"))
        refresh(clock(), force=True)
        sensor_filter.refilter()
        show_sensor(key)

    def leave_focus(_button=None) -> None:
        key = ui["sensor_focus"]
        ui["sensor_focus"] = None
        sensor_filter.refilter()
        for group in list(ui["expanded"]):
            it = tree_iter(group)
            if it is not None:
                sensor_table.expand_row(sensor_filter.get_path(it), False)
        if key:
            show_sensor(key)
        refresh(clock(), force=True)

    def sensor_selected(selection) -> None:
        model, it = selection.get_selected()
        key = model[it][0] if it is not None else None
        if key is not None and key.startswith("group:"):
            return
        ui["sensor"] = key
        refresh(clock(), force=True)

    def sensor_clicked(view, event) -> bool:
        """A single click on a group row opens or closes it."""
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 1:
            return False
        hit = view.get_path_at_pos(int(event.x), int(event.y))
        if hit is None:
            return False
        path = hit[0]
        key = sensor_filter[path][0]
        if key and key.startswith("group:"):
            if view.row_expanded(path):
                view.collapse_row(path)
            else:
                view.expand_row(path, False)
            return True
        return False

    def sensor_activated(_view, path, _column) -> None:
        key = sensor_filter[path][0]
        if key and not key.startswith("group:"):
            open_where_used(key)

    def row_toggled(it, opened: bool) -> None:
        key = sensor_filter[it][0]
        if key:
            (ui["expanded"].add if opened else ui["expanded"].discard)(key)

    def expand_all(_button=None) -> None:
        sensor_table.expand_all()

    def collapse_all(_button=None) -> None:
        sensor_table.collapse_all()
        ui["expanded"].clear()

    sensor_select_handler = sensor_table.get_selection().connect("changed", sensor_selected)
    sensor_table.connect("button-press-event", sensor_clicked)
    sensor_table.connect("row-activated", sensor_activated)
    sensor_table.connect("row-expanded", lambda _v, it, _p: row_toggled(it, True))
    sensor_table.connect("row-collapsed", lambda _v, it, _p: row_toggled(it, False))
    expand_button.connect("clicked", expand_all)
    collapse_button.connect("clicked", collapse_all)
    focus_all.connect("clicked", leave_focus)

    # -- the Monitor tab's SENSORS panel: a single click shows the info popover (after the double-click time,
    # so a double click does not flash it); a double click opens the sensor on the Sensors tab --
    popover_wait = {"id": 0, "key": None}

    def show_popover(key: str, path=None) -> bool:
        popover_wait["id"] = 0
        rows = {r[0]: r for r in sensor_store}
        if key not in rows:
            return False
        popover_wait["key"] = key
        markup = sensor_popover_markup(tree["rows"].get(key), xref.specs.get(key), xref.where_used(key), clock())
        popover_label.set_markup(markup)
        if args.snapshot is not None:
            # TEST ONLY: an off-screen window cannot show a popover, so its content is drawn on its own and
            # saved beside the main picture (<snapshot>-popover.png).
            snap = Gtk.OffscreenWindow()
            frame = Gtk.Frame()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.set_border_width(8)
            label = Gtk.Label(xalign=0)
            label.set_line_wrap(True)
            label.set_width_chars(46)
            label.set_max_width_chars(52)
            label.set_markup(markup)
            box.pack_start(label, False, False, 0)
            box.pack_start(Gtk.Button(label=popover_button.get_label()), False, False, 0)
            frame.add(box)
            snap.add(frame)
            snap.show_all()
            where["popover"] = snap
            return False
        if path is None:
            path = rows[key].path
        area = monitor_sensors.get_cell_area(path, monitor_sensors.get_column(0))
        x, y = monitor_sensors.convert_bin_window_to_widget_coords(area.x, area.y)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = x, y, max(area.width, 40), max(area.height, 10)
        sensor_popover.set_pointing_to(rect)
        sensor_popover.popup()
        return False

    def monitor_sensor_pressed(view, event) -> bool:
        if event.button != 1:
            return False
        hit = view.get_path_at_pos(int(event.x), int(event.y))
        if hit is None:
            return False
        key = sensor_store[hit[0]][0]
        if popover_wait["id"]:
            GLib.source_remove(popover_wait["id"])
            popover_wait["id"] = 0
        if event.type == Gdk.EventType._2BUTTON_PRESS:
            go_to_sensor(key)
            return True
        if event.type == Gdk.EventType.BUTTON_PRESS:
            wait = Gtk.Settings.get_default().get_property("gtk-double-click-time") or 400
            popover_wait["id"] = GLib.timeout_add(wait, show_popover, key, hit[0].copy())
        return False

    monitor_sensors.connect("button-press-event", monitor_sensor_pressed)
    popover_button.connect("clicked", lambda _b: go_to_sensor(popover_wait["key"]))

    # -- "Where this sensor is used": every reference, each with a Go button --
    where = {"window": None}

    def open_where_used(key: str) -> None:
        spec = xref.specs.get(key)
        refs = xref.where_used(key)
        if where["window"] is not None:
            where["window"].destroy()
        if args.snapshot is not None:
            win = Gtk.OffscreenWindow()
            win.set_size_request(*WHERE_USED_SIZE)
        else:
            win = Gtk.Window(title="Where this sensor is used")
            win.set_transient_for(window)
            win.set_default_size(*WHERE_USED_SIZE)
        where["window"] = win
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(10)
        head = Gtk.Label(xalign=0)
        head.set_line_wrap(True)
        name = spec.name if spec is not None else key
        lines = [_span("WHERE THIS SENSOR IS USED", DIM, True), _span(name, None, True, "large")]
        if spec is not None:
            lines.append(_esc(f"{spec.what[:1].upper()}{spec.what[1:]}. Wired to {lx.wired_to(spec)}. "
                              f"Serves {spec.serves}."))
            if spec.placeholder:
                lines.append(_span("PLACEHOLDER: not wired, or not known yet.", ls.PLACEHOLDER_GREY, True))
        lines.append(_span("Go opens that tab with this sensor's place highlighted. A file with no tab opens "
                           "read-only. Nothing here can change a file or a board.", DIM))
        head.set_markup("\n".join(lines))
        box.pack_start(head, False, False, 0)
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        listing.set_border_width(4)
        if not refs:
            empty = Gtk.Label(xalign=0)
            empty.set_markup(_span("No reference found in the wiring, logic, route or firmware files.", DIM))
            listing.pack_start(empty, False, False, 0)
        for category in lx.CATEGORIES:
            found = [r for r in refs if r.category == category]
            if not found:
                continue
            title = Gtk.Label(xalign=0)
            title.set_markup(_span(f"{lx.CATEGORY_TITLES[category].upper()} ({len(found)})", None, True))
            title.set_margin_top(6)
            listing.pack_start(title, False, False, 0)
            for ref in found:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                text = Gtk.Label(xalign=0)
                text.set_line_wrap(True)
                text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                text.set_markup(ref_markup(ref))
                row.pack_start(text, True, True, 0)
                go = Gtk.Button(label=ref_go_label(ref))
                go.set_valign(Gtk.Align.CENTER)
                go.connect("clicked", lambda _b, r=ref: go_to_ref(r))
                row.pack_start(go, False, False, 0)
                listing.pack_start(row, False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(listing)
        box.pack_start(scroll, True, True, 0)
        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.END)
        close.connect("clicked", lambda _b: win.destroy())
        box.pack_start(close, False, False, 0)
        win.add(box)
        win.connect("destroy", lambda _w: where.update(window=None) if where["window"] is win else None)
        win.show_all()

    def go_to_ref(ref: lx.Ref) -> None:
        if ref.tab == "wiring" and system is not None:
            ui["wiring_device"] = ref.target
            ui["wiring_for"] = ref.key
            ui["wiring"] = ref.mode or "logic"
            (power_button if ui["wiring"] == "power" else logic_button).set_active(True)
            notebook.set_current_page(TABS.index("wiring"))
        elif ref.tab == "schedule":
            notebook.set_current_page(TABS.index("schedule"))
            open_job(ref.target, (ref.source, ref.line))
        else:
            open_file_view(ref.source, ref.line)
        refresh(clock(), force=True)

    def open_file_view(source: str, line: int) -> None:
        """A read-only view of a file the index has read, with the line highlighted."""
        lines = xref.texts.get(source)
        if lines is None:
            return
        win = Gtk.Window(title=f"{source} (read-only)")
        win.set_transient_for(window)
        win.set_default_size(900, 560)
        view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        view.get_style_context().add_class("kitt-code")
        buf = view.get_buffer()
        buf.create_tag("num", foreground=DIM)
        buf.create_tag("hl", background="#FFF3C4", weight=Pango.Weight.BOLD)
        width = len(str(len(lines)))
        for number, text in enumerate(lines, 1):
            start = buf.get_end_iter().get_offset()
            buf.insert_with_tags_by_name(buf.get_end_iter(), f"{number:>{width}}  ", "num")
            buf.insert(buf.get_end_iter(), text + ("\n" if number < len(lines) else ""))
            if number == line:
                buf.apply_tag_by_name("hl", buf.get_iter_at_offset(start), buf.get_end_iter())
        mark = buf.create_mark("hl", buf.get_iter_at_line(max(0, line - 1)), True)
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        win.add(scroll)
        win.show_all()
        GLib.idle_add(lambda: (view.scroll_to_mark(mark, 0.0, True, 0.0, 0.3), False)[1])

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
    # Shown while a device is highlighted (a Go button in "Where this sensor is used").
    wiring_focus = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    wiring_focus.get_style_context().add_class("kitt-focus")
    wiring_focus_label = Gtk.Label(xalign=0)
    wiring_focus_label.set_margin_start(8)
    wiring_focus.pack_start(wiring_focus_label, True, True, 0)
    wiring_all = Gtk.Button(label="Show all")
    wiring_all.set_margin_top(2)
    wiring_all.set_margin_bottom(2)
    wiring_all.set_margin_end(4)
    wiring_focus.pack_start(wiring_all, False, False, 0)
    wiring_focus.set_no_show_all(True)
    wiring_focus_label.show()
    wiring_all.show()
    wiring_page.pack_start(wiring_focus, False, False, 0)
    wiring_view = PlanView()
    wiring_page.pack_start(wiring_view, True, True, 0)
    # number, from, to, what, status, colour, weight
    wire_store = Gtk.ListStore(str, str, str, str, str, str, int)
    wire_table = Gtk.TreeView(model=wire_store)
    for index, heading in enumerate(("No.", "From", "To", "What (pins, voltage, wire)", "Status")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index, foreground=5, weight=6)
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

    def wiring_show_all(_button=None) -> None:
        ui["wiring_device"], ui["wiring_for"] = None, None
        refresh(clock(), force=True)

    power_button.connect("toggled", wiring_toggled)
    logic_button.connect("toggled", wiring_toggled)
    wiring_all.connect("clicked", wiring_show_all)

    # -- Schedule tab: every timed or automatic job and the train it drives; a job's side panel with its
    # written description and, behind "Show code", its EX-RAIL code (read-only, ids clickable) --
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
                                   "Click a job to open its panel. View only.", DIM))
    schedule_left.pack_start(schedule_note, False, False, 0)
    schedule_left.pack_start(job_scroll, True, True, 0)
    schedule_page.pack_start(schedule_left, True, True, 0)
    job_revealer = Gtk.Revealer()
    job_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
    job_side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    job_side.set_size_request(JOB_PANEL_WIDTH, -1)
    job_side_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    job_side_title = Gtk.Label(xalign=0)
    job_side_title.set_markup(_span("JOB", DIM, True))
    job_side_bar.pack_start(job_side_title, True, True, 0)
    job_close = Gtk.Button(label="Close ✕")
    job_close.set_relief(Gtk.ReliefStyle.NONE)
    job_side_bar.pack_start(job_close, False, False, 0)
    job_side.pack_start(job_side_bar, False, False, 0)
    job_split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
    job_frame, job_detail = detail_panel()
    job_frame.get_child().set_size_request(-1, 120)
    job_split.pack1(job_frame, True, False)
    code_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    code_note = Gtk.Label(xalign=0)
    code_note.set_line_wrap(True)
    code_box.pack_start(code_note, False, False, 0)
    code_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
    code_view.get_style_context().add_class("kitt-code")
    code_view.set_left_margin(6)
    code_buf = code_view.get_buffer()
    code_buf.create_tag("head", foreground=DIM, weight=Pango.Weight.BOLD)
    code_buf.create_tag("comment", foreground="#6A737D")
    code_buf.create_tag("link", foreground="#0B6E99", underline=Pango.Underline.SINGLE, weight=Pango.Weight.BOLD)
    code_buf.create_tag("hl", paragraph_background="#FFF3C4")
    code_scroll = Gtk.ScrolledWindow()
    code_scroll.add(code_view)
    code_box.pack_start(code_scroll, True, True, 0)
    code_box.set_no_show_all(True)
    code_note.show()
    code_view.show()
    code_scroll.show()
    job_split.pack2(code_box, True, False)
    job_side.pack_start(job_split, True, True, 0)
    job_revealer.add(job_side)
    schedule_page.pack_start(job_revealer, False, False, 0)
    notebook.append_page(schedule_page, Gtk.Label(label=TAB_TITLES["schedule"]))
    code_links: List[Tuple[int, int, str]] = []      # (start, end offset, sensor key) in the code view

    def job_selected(selection) -> None:
        model, it = selection.get_selected()
        key = model[it][0] if it is not None else None
        if key != ui["job"]:
            ui["code_shown"], ui["code_hl"], ui["code_key"] = False, None, None
        ui["job"] = key
        timing["slow"] = 0.0
        refresh(clock(), force=True)

    def open_job(key: str, highlight: Optional[Tuple[str, int]] = None) -> None:
        """The Schedule tab's side panel for a job, its code shown and ``highlight`` (source, line) marked."""
        refresh_schedule()
        for row in job_store:
            if row[0] == key:
                job_table.get_selection().select_iter(row.iter)
                job_table.scroll_to_cell(row.path, None, False, 0, 0)
        ui["job"] = key
        ui["code_shown"] = True
        ui["code_hl"] = highlight
        ui["code_key"] = None
        refresh_schedule()

    def job_link(_label, uri: str) -> bool:
        if uri == "kitt:code":
            ui["code_shown"] = not ui["code_shown"]
            ui["code_hl"] = None if not ui["code_shown"] else ui["code_hl"]
            ui["code_key"] = None
            refresh_schedule()
        return True

    def render_code(key: str) -> None:
        """Fill the code view for a job (read-only), with sensor and turnout ids as links."""
        view = lx.job_code(xref, key)
        code_buf.set_text("")
        code_links.clear()
        code_note.set_markup(_span(view.note, DIM) + ("\n" + _span("Underlined ids open that sensor on the Sensors "
                                                                     "tab.", DIM) if view.sections else ""))
        hl_mark = None
        for row, (text, source, number) in enumerate(view.text_lines()):
            if row:
                code_buf.insert(code_buf.get_end_iter(), "\n")
            start = code_buf.get_end_iter().get_offset()
            if not source:
                code_buf.insert_with_tags_by_name(code_buf.get_end_iter(), text, "head")
                continue
            links = xref.line_links(source, text) if source == xref.flashed else []
            comment = text.find("//") if source.endswith(".ino") else -1
            if source.endswith(".toml"):
                comment = text.find("#")
            pos = 0
            for left, right, sensor in links:
                code_buf.insert(code_buf.get_end_iter(), text[pos:left])
                code_buf.insert_with_tags_by_name(code_buf.get_end_iter(), text[left:right], "link")
                code_links.append((start + left, start + right, sensor))
                pos = right
            code_buf.insert(code_buf.get_end_iter(), text[pos:])
            if comment >= 0:
                code_buf.apply_tag_by_name("comment", code_buf.get_iter_at_offset(start + comment),
                                           code_buf.get_end_iter())
            if ui["code_hl"] == (source, number):
                code_buf.apply_tag_by_name("hl", code_buf.get_iter_at_offset(start), code_buf.get_end_iter())
                hl_mark = code_buf.create_mark(None, code_buf.get_iter_at_offset(start), True)
        if hl_mark is not None:
            GLib.idle_add(lambda: (code_view.scroll_to_mark(hl_mark, 0.0, True, 0.0, 0.3), False)[1])

    def code_clicked(view, event) -> bool:
        if event.button != 1:
            return False
        x, y = view.window_to_buffer_coords(Gtk.TextWindowType.TEXT, int(event.x), int(event.y))
        found, it = view.get_iter_at_location(x, y)
        if not found:
            return False
        offset = it.get_offset()
        for left, right, sensor in code_links:
            if left <= offset < right:
                go_to_sensor(sensor)
                return True
        return False

    def code_motion(view, event) -> bool:
        x, y = view.window_to_buffer_coords(Gtk.TextWindowType.TEXT, int(event.x), int(event.y))
        found, it = view.get_iter_at_location(x, y)
        over = found and any(l <= it.get_offset() < r for l, r, _ in code_links)
        target = view.get_window(Gtk.TextWindowType.TEXT)
        if target is not None:
            target.set_cursor(Gdk.Cursor.new_from_name(view.get_display(), "pointer" if over else "text"))
        return False

    job_table.get_selection().connect("changed", job_selected)
    job_detail.connect("activate-link", job_link)
    job_close.connect("clicked", lambda _b: job_table.get_selection().unselect_all())
    code_view.connect("button-release-event", code_clicked)
    code_view.connect("motion-notify-event", code_motion)

    # -- users, orders and admin mode (kitt_users, kitt_admin): shared by Statistics, Console and the admin tabs --
    pi_user = getpass.getuser()
    users = ku.Users(data_dir, webapp_data=pathlib.Path(args.webapp_data))
    # The proof of admin mode for the Throttle window (admin_token.py) lives in $XDG_RUNTIME_DIR; a test
    # snapshot keeps none.
    session = ka.AdminSession(user=pi_user, audit=data_dir / ku.AUDIT_FILE,
                              token_path=at.default_path() if args.snapshot is None else None)
    snapshot_admin = snapshot_admin and args.snapshot is not None     # test snapshots only: never admin mode
    admin_ui = {"shown": None, "checking": False, "history": [], "back": 0, "banner": "", "was_on": False,
                "was_dev": False, "off_said": False}

    def admin_view() -> bool:
        """The admin tabs and banner are shown: admin mode is on (or a --snapshot-admin test picture)."""
        return snapshot_admin or session.is_admin()

    def dev_view() -> bool:
        """The developer tabs are shown: developer mode is on (or a --snapshot-admin test picture)."""
        return snapshot_admin or session.is_developer()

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
    stats_filter_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    stats_filter_row.pack_start(Gtk.Label(label="Show"), False, False, 0)
    stats_filter = Gtk.ComboBoxText()
    for value, label in lad.CATEGORY_FILTERS:
        stats_filter.append(value, label)
    stats_filter.set_active_id(lad.ALL_CATEGORIES)
    stats_filter.set_tooltip_text("One people category only: our organisation, guests, special guests (clients), "
                                  "for the consumption peaks and the leaderboards. The tiles always count everyone.")
    stats_filter_row.pack_start(stats_filter, False, False, 0)
    stats_categories = Gtk.Label(xalign=0)
    stats_categories.set_line_wrap(True)
    stats_filter_row.pack_start(stats_categories, True, True, 8)
    stats_page.pack_start(stats_filter_row, False, False, 0)
    # Consumption peaks (link_stats.load_consumption): the whole office, then each person
    peaks_title = Gtk.Label(xalign=0)
    peaks_title.set_markup(_span("CONSUMPTION · TOTALS AND PEAKS", None, True) + "   "
                           + _span("busiest hour, day, month and year in the Pi's local time, with when; KITT LINK "
                                   "orders only (the only beers with a time)", DIM))
    stats_page.pack_start(peaks_title, False, False, 0)
    # who, category, beers, 4 busiest, 4 current, weight (bold for the office row)
    peaks_store = Gtk.ListStore(*([str] * 11), int)
    peaks_table = Gtk.TreeView(model=peaks_store)
    for index, heading in enumerate(("Who", "Category", "Beers")
                                    + tuple(lst.PERIOD_TITLES[p] for p in lst.PERIODS)
                                    + tuple(lst.CURRENT_TITLES[p] for p in lst.PERIODS)):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index, weight=11)
        column.set_resizable(True)
        column.set_expand(index == 0)
        if index == 2 or index >= 7:
            renderer.set_property("xalign", 1.0)
        peaks_table.append_column(column)
    peaks_scroll = Gtk.ScrolledWindow()
    peaks_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    peaks_scroll.set_size_request(-1, 150)
    peaks_scroll.add(peaks_table)
    stats_page.pack_start(peaks_scroll, False, False, 0)
    peaks_note = Gtk.Label(xalign=0)
    peaks_note.set_line_wrap(True)
    stats_page.pack_start(peaks_note, False, False, 0)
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
                           orders_changed, lambda: session.is_admin(), session, admin_view)
    orders_tab.refresh_names()        # the name box completes saved names even before the tab is shown
    notebook.append_page(orders_tab.page, Gtk.Label(label=TAB_TITLES["orders"]))

    def refresh_names() -> None:
        orders_tab.refresh_names()

    # -- Console tab: kitt_admin's few commands; admin here (and only here) turns admin mode on --
    console_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    console_page.set_border_width(8)
    console_head = Gtk.Label(xalign=0)
    console_head.set_markup(_span("CONSOLE", None, True) + "   "
                            + _span("a few KITT commands: type help. It is not a shell: nothing typed here runs "
                                    "on the Pi.", DIM))
    console_page.pack_start(console_head, False, False, 0)
    # KITT LINK's own light look and colours, in the same monospace as the link panes; Markdown-style
    # output is drawn with text tags (link_admin.console_spans); what a person types is never read as markers.
    # The lap terminal on the Test & routes tab keeps its dark look and console_font.
    look = lad.LINK_CONSOLE
    console_font = lad.console_font(f.get_name() for f in window.get_pango_context().list_families())
    console_term = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    console_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
    console_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    console_view.set_left_margin(6)
    console_view.set_top_margin(4)
    console_view.set_pixels_below_lines(2)
    console_buf = console_view.get_buffer()
    for name, props in (
            ("prompt", {"foreground": look["fg"], "weight": Pango.Weight.BOLD}),
            ("typed", {"foreground": look["fg"]}),
            ("dim", {"foreground": look["comment"]}),
            ("admin", {"foreground": look["admin"], "weight": Pango.Weight.BOLD}),
            (lad.H1, {"foreground": look["keyword"], "weight": Pango.Weight.BOLD, "scale": 1.3,
                      "pixels_above_lines": 6}),
            (lad.H2, {"foreground": look["keyword"], "weight": Pango.Weight.BOLD, "scale": 1.15,
                      "pixels_above_lines": 4}),
            (lad.H3, {"foreground": look["keyword"], "weight": Pango.Weight.BOLD}),
            (lad.BOLD, {"weight": Pango.Weight.BOLD}),
            (lad.CODE, {"foreground": look["keyword"], "background": look["code_bg"]}),
            (lad.BULLET, {"foreground": look["comment"]}),
            (lad.QUOTE, {"foreground": look["comment"], "style": Pango.Style.ITALIC}),
            (lad.NUMBER, {"foreground": look["number"]}),
            (lad.STRING, {"foreground": look["string"]}),
            (ka.KIND_OK, {"foreground": look["string"]}),        # made last: these colour the whole line
            (ka.KIND_ERROR, {"foreground": look["error"]})):
        console_buf.create_tag(name, **props)
    console_end = console_buf.create_mark("end", console_buf.get_end_iter(), False)
    console_scroll = Gtk.ScrolledWindow()
    console_scroll.add(console_view)
    console_term.pack_start(console_scroll, True, True, 0)
    console_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    console_row.set_margin_start(8)
    console_prompt = Gtk.Label(xalign=0)
    console_entry = Gtk.Entry()
    console_entry.set_has_frame(True)
    console_entry.get_style_context().add_class(lad.MONO_CLASS)   # terminal-type: keeps monospace
    console_row.pack_start(console_prompt, False, False, 0)
    console_row.pack_start(console_entry, True, True, 0)
    console_term.pack_start(console_row, False, False, 0)
    console_note = Gtk.Label(xalign=0)
    console_note.set_margin_start(8)
    console_term.pack_start(console_note, False, False, 0)
    console_page.pack_start(console_term, True, True, 0)
    notebook.append_page(console_page, Gtk.Label(label=TAB_TITLES["console"]))

    def console_insert(spans) -> None:
        for text, tags in spans:
            if tags:
                console_buf.insert_with_tags_by_name(console_buf.get_end_iter(), text, *tags)
            else:
                console_buf.insert(console_buf.get_end_iter(), text)

    def console_scroll_end() -> None:
        console_buf.move_mark(console_end, console_buf.get_end_iter())
        GLib.idle_add(lambda: (console_view.scroll_to_mark(console_end, 0.0, True, 0.0, 1.0), False)[1])

    def console_newline() -> None:
        if console_buf.get_char_count():
            console_buf.insert(console_buf.get_end_iter(), "\n")

    def console_write(lines, tag: Optional[str] = None, kind: str = "") -> None:
        """Output lines. With ``tag`` the line is shown as it is in that style; without, its Markdown-style
        markers are rendered, and ``kind`` (error or ok) colours the whole line."""
        extra = (kind,) if kind in (ka.KIND_ERROR, ka.KIND_OK) else ()
        for line in lines:
            console_newline()
            if tag:
                console_insert([(line, (tag,))])
            else:
                console_insert([(text, tags + extra) for text, tags in lad.console_spans(line)])
        console_scroll_end()

    def console_echo(prompt: str, typed: str) -> None:
        """A line as typed after its prompt: shown exactly as typed (never read as markers)."""
        console_newline()
        console_insert([(prompt, ("prompt",)), (typed, ("typed",))])
        console_scroll_end()

    def console_prompt_set(prompt: str, hidden: bool) -> None:
        colour = look["admin"] if prompt.startswith((ka.Console.ADMIN_PROMPT, ka.Console.DEV_PROMPT)) else look["fg"]
        console_prompt.set_markup(f'<span font_family="monospace" weight="bold" foreground="{colour}">'
                                  f"{_esc(prompt)}</span>")
        console_entry.set_visibility(not hidden)          # the password is never shown
        console_entry.set_input_purpose(Gtk.InputPurpose.PASSWORD if hidden else Gtk.InputPurpose.FREE_FORM)

    def console_show(result: ka.ConsoleResult) -> None:
        if result.action == ka.ACTION_CLEAR:
            console_buf.set_text("")
        if result.action in (ka.ACTION_ADMIN_ON, ka.ACTION_ADMIN_OFF, ka.ACTION_DEV_ON, ka.ACTION_DEV_OFF):
            console_write(result.lines, "admin")
        else:
            console_write(result.lines, None, result.kind)
        console_prompt_set(result.prompt, result.hidden)
        if result.action in (ka.ACTION_ADMIN_ON, ka.ACTION_ADMIN_OFF, ka.ACTION_DEV_ON, ka.ACTION_DEV_OFF):
            admin_ui["off_said"] = result.action in (ka.ACTION_ADMIN_OFF, ka.ACTION_DEV_OFF)
            apply_admin_view()
            refresh(clock(), force=True)

    def console_status() -> List[str]:
        now = clock()
        power = state.last.power
        active = state.locos.active(now)
        laps = scan_laps()
        return ["# Status",
                f"- KITT LINK: {ka.md_escape(state.status)}",
                "- Track power, last seen: "
                + (f"**{power.value}**, {lm.fmt_age(now - power.ts)}" if power else "not seen"),
                "- Locos reported in the last 30 min: " + (", ".join(str(s.cab) for s in active) or "none"),
                "- Supervised lap: " + (f"**running** (pid {', '.join(map(str, laps))})" if laps else "not running"),
                "> KITT LINK is not a safety device: look at the layout."]

    def console_order(qty: int, name: str, new: bool) -> Tuple[bool, str]:
        """The Console calls this only once the fridge rules allow the order or the person typed yes to a
        partial order (kitt_admin.Console), so a partial order is accepted here. The same queue and rules as
        the Orders tab's order box."""
        result = queue.place(users, name, qty, lad.order_by(pi_user, "Console"), new=new, choice=bo.CHOICE_PARTIAL)
        if result.ok:
            orders_changed()
        return result.ok, ka.md_escape(result.message)

    def console_stats() -> List[str]:
        stats = lst.load_stats(args.data_dir, args.webapp_data)
        lines = ["# Statistics", f"- Beers: **{stats.beers}** ({ka.md_escape(stats.beers_source)})"]
        for title, board in (("This week", stats.weekly), ("All time", stats.all_time)):
            top = ", ".join(f"{ka.md_escape(name)} {count}" for name, count in board[:5])
            lines.append(f"- {title}: {top or 'none yet'}")
        lines.append(f"- {ka.md_escape(lad.category_line(stats.by_category))}")
        office = lst.load_consumption(args.data_dir, args.webapp_data).office
        lines.append("- Busiest (whole office): " + ka.md_escape(", ".join(
            f"{p} {office.peaks[p].text(p)}" for p in lst.PERIODS)))
        lines.append(f"- Test laps: {stats.laps_completed} completed, {stats.laps_stopped} cancelled or stopped")
        return lines + [ka.md_escape(p) for p in stats.problems]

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
        console_echo(console.prompt(), text)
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
    console_write(["# KITT LINK console", "Type `help` for the commands.",
                   "> It is not a shell: it runs only its own commands, and nothing on the Pi."])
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
    # The loco the lap drives (--loco): the roster's locos, 6313 first. KITT LINK only passes the number on.
    # It is set here once, when the tab is built; after that only the person changes it. The Start button and
    # "Run this route" both start the lap with the loco shown here (ldb.selected_lap_loco).
    lap_loco_combo = Gtk.ComboBoxText()
    for cab, label in ldb.lap_loco_choices(roster):
        lap_loco_combo.append(str(cab), label)
    if not lap_loco_combo.set_active_id(str(ldb.LAP_DEFAULT_LOCO)):
        lap_loco_combo.set_active(0)
    lap_loco_combo.set_tooltip_text("The loco the lap drives, for this Start button and for \"Run this route\" "
                                    "(route 101) alike. 6313 runs ROUTE 101 as before. Any other loco: the "
                                    "lap reserves block 1 itself and does not set the turnouts, so check by eye "
                                    "that turnouts 1 and 2 are closed.")
    lap_bar.pack_start(Gtk.Label(label="Loco"), False, False, 0)
    lap_bar.pack_start(lap_loco_combo, False, False, 0)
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
    if Vte is not None:     # built in test snapshots too, so the embedded terminal can be checked in a picture
        terminal = Vte.Terminal()
        terminal.set_scrollback_lines(5000)
        terminal.set_font(Pango.FontDescription(f"{console_font} {lad.CONSOLE_FONT_SIZE}"))
        colour = Gdk.RGBA()
        background = Gdk.RGBA()
        if colour.parse(lad.LAP_TERMINAL["fg"]) and background.parse(lad.LAP_TERMINAL["bg"]):
            terminal.set_colors(colour, background, None)       # dark (Darcula); default palette
        # Shown on the screen only (nothing runs): where the lap will appear. Start lap clears it.
        terminal.feed(b"\x1b[38;2;128;128;128mThe supervised lap runs here. Press \"Run supervised test lap\" above (developer "
                      b"mode), then answer its questions in this terminal.\r\nNothing is running now.\x1b[0m\r\n")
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
    # Sensor, status and reading only (the last report is on the Sensors tab), so the names stay readable.
    for index, heading in ((1, "Sensor"), (3, "Status"), (4, "Now")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        if index in (3, 4):
            column.add_attribute(renderer, "foreground", 7)
            renderer.set_property("weight", Pango.Weight.BOLD)
        renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
        column.set_resizable(True)
        column.set_min_width({1: 170, 3: 90}.get(index, 80))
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
    users_filter = Gtk.ComboBoxText()
    for value, label in lad.CATEGORY_FILTERS:
        users_filter.append(value, label)
    users_filter.set_active_id(lad.ALL_CATEGORIES)
    users_filter.set_tooltip_text("Show one people category only. The totals line below counts everyone.")
    users_top.pack_end(users_filter, False, False, 0)
    users_top.pack_end(Gtk.Label(label="Show"), False, False, 0)
    users_left.pack_start(users_top, False, False, 0)
    # name, category, this week, all time, on orders, corrections, email, note, registered
    user_store = Gtk.ListStore(str, str, str, str, str, str, str, str, bool)
    user_table = Gtk.TreeView(model=user_store)
    for index, heading in enumerate(("Name", "Category", "This week", "All time", "On orders", "Corrections",
                                     "Organisation email", "Note")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=index)
        column.set_resizable(True)
        column.set_expand(index in (0, 7))
        if index in (2, 3, 5):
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
    edit_user_button.set_tooltip_text("Shows rename, category, organisation email, record a correction and delete "
                                      "for this user.")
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
    category_combo = Gtk.ComboBoxText()
    for value, label in lad.category_choices():
        category_combo.append(value, label)
    category_button = Gtk.Button(label="Set category")
    category_button.set_tooltip_text("Our organisation, guest, or special guest (client): a special guest's beer "
                                     "orders are served before everyone else's. Logged.")
    edit_grid.attach(Gtk.Label(label="Category", xalign=0), 0, 2, 1, 1)
    edit_grid.attach(category_combo, 1, 2, 2, 1)
    edit_grid.attach(category_button, 3, 2, 2, 1)
    email_entry = Gtk.Entry()
    email_entry.set_placeholder_text("organisation email (members only; empty removes it)")
    email_entry.set_hexpand(True)
    email_button = Gtk.Button(label="Save email")
    email_button.set_tooltip_text("Only a member of our organisation has an organisation email. Kept on the Pi "
                                  "only. Logged.")
    edit_grid.attach(Gtk.Label(label="Organisation email", xalign=0), 0, 3, 1, 1)
    edit_grid.attach(email_entry, 1, 3, 2, 1)
    edit_grid.attach(email_button, 3, 3, 1, 1)
    edit_done_button = Gtk.Button(label="Done")
    edit_done_button.set_tooltip_text("Hides these controls again.")
    edit_grid.attach(edit_done_button, 4, 3, 1, 1)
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
        result.set_markup(_span("Admin mode is off: nothing was changed. Type admin on the Console tab.",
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
        return name if row is not None and row[8] else None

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

    def category_clicked(_button) -> None:
        name = chosen_user()
        chosen = category_combo.get_active_id()
        if name is None or not chosen or not admin_allowed(users_result):
            return
        had_email = users.email(name)
        try:
            category = users.set_category(name, chosen, by=session.user)
        except (ku.UserError, OSError) as exc:
            users_done(False, f"Category not set: {exc}")
            return
        message = f"{name} is now {ku.category_label(category).lower()}."
        if had_email and category != ku.MEMBER:
            message += " Their organisation email was removed (members only)."
        email_entry.set_text(users.email(name))
        users_done(True, message)

    def email_clicked(_button) -> None:
        name = chosen_user()
        if name is None or not admin_allowed(users_result):
            return
        try:
            email = users.set_email(name, email_entry.get_text(), by=session.user)
        except (ku.UserError, OSError) as exc:
            users_done(False, f"Email not saved: {exc}")
            return
        users_done(True, f"Organisation email for {name} saved." if email else f"Organisation email for {name} removed.")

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
        category_combo.set_active_id(users.category(name) or None)
        email_entry.set_text(users.email(name))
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
                       edit_user_button, category_combo, category_button):
            widget.set_sensitive(can)
        member = can and next((r[1] for r in user_store if r[0] == name), "") == ku.category_label(ku.MEMBER)
        for widget in (email_entry, email_button):
            widget.set_sensitive(member)            # an organisation email is for members only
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
        rows = lad.user_rows(totals, lad.category_filter(users_filter.get_active_id()))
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
                               + "\n" + _span(lad.category_line(totals.by_category()), DIM)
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
    category_button.connect("clicked", category_clicked)
    email_button.connect("clicked", email_clicked)
    users_filter.connect("changed", lambda _c: refresh_users())
    backup_now_button.connect("clicked", backup_now_clicked)
    restore_button.connect("clicked", restore_clicked)

    # -- Roster tab (admin): the same roster view as the read-only window, with edit controls --
    def roster_edit(change: Callable[[], Tuple[bool, str]]) -> Tuple[bool, str]:
        """Every roster edit first checks that admin mode is still on, then reloads the roster."""
        if not session.is_admin():
            apply_admin_view()
            return False, "Admin mode is off: nothing was changed. Type admin on the Console tab."
        session.touch()
        ok, message = change()
        reload_roster()
        refresh_roster(pick_controls=True)
        return ok, message

    audit_path = data_dir / ku.AUDIT_FILE
    roster_actions = lrv.RosterActions(
        set_type=lambda cab, kind: roster_edit(lambda: llo.set_type(
            cab, kind, by=session.user, overrides_path=overrides_path, audit_path=audit_path)),
        set_loco_priority=lambda cab, rank: roster_edit(lambda: llo.set_loco_priority(
            cab, rank, by=session.user, overrides_path=overrides_path, audit_path=audit_path)),
        set_type_priority=lambda kind, rank: roster_edit(lambda: llo.set_type_priority(
            kind, rank, by=session.user, overrides_path=overrides_path, audit_path=audit_path)),
        can_edit=lambda: session.is_admin(),
        touched=lambda: session.touch() if session.is_admin() else None)
    roster_view = RosterView(editable=True, actions=roster_actions)
    roster_page = roster_view
    notebook.append_page(roster_page, Gtk.Label(label=TAB_TITLES["roster"]))

    # -- Cirkitt Designer (developer mode; edits only as a draft, never the repository; cirkitt_gui.py) --
    # Built only behind the developer gate, and it can never stop KITT LINK from starting: if a wiring or
    # part file is broken, the tab says so instead (cgui.safe_page). Without the gate an empty page keeps the
    # notebook's page numbers in step with TABS; it is never shown.
    cirkitt_page, cirkitt = (cgui.safe_page(Gtk, Gdk, args.system, pathlib.Path(args.data_dir) / "cirkitt") if developer_preview
                             else (Gtk.Box(), {}))
    if args.snapshot is not None and getattr(args, "cirkitt_panel", None) and "open" in cirkitt:
        # TEST ONLY: a --snapshot picture of that panel (or "Devices" for Design's Devices & pins)
        GLib.idle_add(lambda: cirkitt["open"](args.cirkitt_panel) and False)
    notebook.append_page(cirkitt_page, Gtk.Label(label=TAB_TITLES["cirkitt"]))

    def reload_roster() -> None:
        nonlocal roster, roster_problem, type_ranks
        roster, roster_problem = llo.load_roster(overrides=overrides_path)
        type_ranks = llo.type_priorities(overrides_path)
        queue.beer_trains = lad.beer_trains(roster)      # a type change can add or remove a beer train

    def refresh_roster(pick_controls: bool = False) -> None:
        roster_view.update(roster, roster_problem, writeups, writeups_problem, type_ranks, admin_view(),
                           pick_controls=pick_controls)

    # -- admin mode: which tabs are shown, and the banner --
    pages = {"test": debug_page, "users": users_page, "roster": roster_page, "cirkitt": cirkitt_page}

    def lap_active() -> bool:
        """A lap runs, or has just ended and its last lines have not been looked at yet: Test & routes
        stays shown (outside developer mode too) so STOP LAP and the lap's result never disappear."""
        return (bool(debug["laps"]) or debug["lap_pid"] is not None or debug["closing"] is not None
                or debug["show_result"])

    def apply_admin_view() -> None:
        """Show the admin tabs only in admin mode, the developer tabs (Test & routes) only in developer mode
        (Test & routes also while a lap runs), and the banner."""
        real = session.is_admin()
        real_dev = session.is_developer()
        if (real, real_dev) != (admin_ui["was_on"], admin_ui["was_dev"]):
            went_off = (admin_ui["was_on"] and not real) or (admin_ui["was_dev"] and not real_dev)
            if went_off and not admin_ui["off_said"]:     # re-locked while nobody was typing in the Console
                console_write([session.off_message or f"Admin mode off: no activity for {ka.IDLE_S // 60} min."],
                              "admin")
            admin_ui["was_on"], admin_ui["was_dev"], admin_ui["off_said"] = real, real_dev, False
            console_prompt_set(console.prompt(), console.awaiting_password)
        on = admin_view()
        dev = dev_view()
        shown = lad.visible_tabs(on, lap_active(), dev, cirkitt_preview=developer_preview)
        if on:
            text = lad.banner_text(session.user, session.remaining_s(), snapshot_admin and not session.is_admin(),
                                   developer=dev)
        else:
            text = ""
        if text != admin_ui["banner"]:
            admin_ui["banner"] = text
            banner_label.set_markup(_span(text, "#FFFFFF", True))
        banner.set_visible(on)
        if terminal is not None and hasattr(terminal, "set_input_enabled"):
            terminal.set_input_enabled(session.is_developer())   # outside developer mode nobody answers the lap
        if shown == admin_ui["shown"]:
            return
        admin_ui["shown"] = shown
        for key, page in pages.items():
            page.set_visible(key in shown)
        current = notebook.get_current_page()
        if 0 <= current < len(TABS) and TABS[current] not in shown:
            notebook.set_current_page(TABS.index("console"))
        footer.set_markup(footer_markup(shown))

    # -- occupancy: the HALT banner (admin mode adds Acknowledge) and the unknown-occupancy line --
    occ_ui = {"note": ""}

    def refresh_occupancy() -> None:
        report = occ.report if occ is not None else None
        text = lo.halt_banner(report)
        halt_box.set_visible(bool(text))
        if text:
            halt_label.set_markup(halt_markup(text))
            halt_note.set_markup(_span(occ_ui["note"], "#FFFFFF") if occ_ui["note"] else "")
        halt_ack.set_visible(bool(text) and admin_view())
        eye_button.set_visible(occ is not None and admin_view())
        lines = []
        if occ is None:
            lines.append(_span(occ_problem, "#B45309", True))
        else:
            unknown = lo.unknown_text(report)
            if unknown:
                lines.append(_span(unknown, "#B45309", True))
            for warning in lo.other_warnings(report)[:3]:
                lines.append(_span(warning, "#B45309"))
            if occ.error:
                lines.append(_span(occ.error, "#C62828", True))
        occ_label.set_markup("\n".join(lines))
        occ_label.set_visible(bool(lines))

    def halt_ack_clicked(_button) -> None:
        if occ is None:
            return
        if not session.is_admin():          # a --snapshot-admin picture, or admin mode re-locked
            occ_ui["note"] = "Admin mode is off: type admin on the Console tab."
            refresh_occupancy()
            return
        session.touch()
        # Logged or not done: the audit line is written first; if it cannot be, the halt stays latched.
        ok, message, record = occ.acknowledge(True, session.user, clock(), log=lambda rec: session.audit(
            "occupancy_halt_acknowledged", strict=True, reasons=rec.get("reasons"), blocks=rec.get("blocks")))
        occ_ui["note"] = "" if ok else message
        console_write([message], "admin")
        refresh(clock(), force=True)

    halt_ack.connect("clicked", halt_ack_clicked)

    EYE_EVENTS = {EYE_CLEAR: "occupancy_block_confirmed_clear", EYE_PLACE: "occupancy_train_placed",
                  EYE_DROP: "occupancy_unidentified_train_removed"}

    def eye_refused(event: str, reason: str, **extra) -> None:
        """A refused check by eye is logged too (refused admin actions are logged); nothing changed, so not
        strict."""
        session.audit("admin_action_refused", action=event, reason=reason, **extra)

    def eye_apply(choice) -> Tuple[bool, str]:
        """Record one check by eye: the audit line first (strict), then the change; else nothing changes.
        A refusal (admin mode re-locked, or the engine says no) is logged as admin_action_refused."""
        kind, now = choice[0], clock()
        event = EYE_EVENTS[kind]
        detail = ({"block": choice[1]} if kind == EYE_CLEAR else
                  {"loco": choice[1], "block": choice[2], "direction": choice[3]} if kind == EYE_PLACE else
                  {"train": choice[1]})
        if occ is None:
            return False, occ_problem or "Occupancy is not tracked."
        if not session.is_admin():          # admin mode re-locked while the dialog was open
            eye_refused(event, "admin mode is off", **detail)
            return False, "Admin mode is off: nothing was changed. Type admin on the Console tab."
        session.touch()
        if kind == EYE_CLEAR:
            ok, message, _ = occ.confirm_clear(choice[1], True, session.user, now, log=lambda rec: session.audit(
                event, strict=True, block=rec.get("block")))
        elif kind == EYE_PLACE:
            ok, message, _ = occ.place_train(choice[1], choice[2], choice[3] or None, True, session.user, now,
                                             log=lambda rec: session.audit(event, strict=True, loco=rec.get("loco"),
                                                                           block=rec.get("block"),
                                                                           direction=rec.get("direction")))
        else:
            ok, message, _ = occ.drop_train(choice[1], True, session.user, now, log=lambda rec: session.audit(
                event, strict=True, train=rec.get("train"), blocks=rec.get("blocks")))
        if not ok:
            eye_refused(event, message, **detail)
        return ok, message

    def eye_clicked(_button) -> None:
        if occ is None:
            return
        if not session.is_admin():
            session.audit("admin_action_refused", action="occupancy_checked_by_eye", reason="admin mode is off")
            console_write(["Admin mode is off: type admin on the Console tab."], "admin")
            refresh_occupancy()
            return
        session.touch()
        diagram = state.layout.diagram if state.layout is not None else None
        blocks = [(name, info.title) for name, info in diagram.blocks.items()] if diagram is not None else []
        cabs = sorted(set(roster) | {seen.cab for seen in state.locos.active(clock())})
        locos = [(cab, f"{cab} {getattr(roster.get(cab), 'name', '') or ''}".strip()) for cab in cabs]
        ok, message = checked_by_eye_dialog(Gtk, window, blocks, locos, occ.unidentified(), eye_apply)
        if message:
            console_write([message], "admin")
        refresh(clock(), force=True)

    eye_button.connect("clicked", eye_clicked)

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
        if session.is_developer():
            session.touch()
        refresh(clock(), force=True)

    def run_selected(_button) -> None:
        """The lap route: exactly what the lap Start button does, with the loco chosen in the Loco selector.
        The selector is never changed here."""
        route = route_by_key.get(ui["route"] or "")
        if route is not None and lro.run_rule(route)[0] == lro.LAP:
            start_lap(None)

    def lap_loco() -> int:
        """The Loco selector's loco. Raises ValueError when none is chosen (start_lap then refuses)."""
        return ldb.selected_lap_loco(lap_loco_combo.get_active_id())

    def pin_selected(_button) -> None:
        nonlocal prefs
        key = ui["route"]
        if key is None or not session.is_developer():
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
        if not session.is_developer():
            debug["lap_note"] = "Not started: developer mode is off (type dev on the Console tab)."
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
            loco = lap_loco()               # the Loco selector, as it is: never switched to another loco
            argv = ldb.lap_argv(ports["csb1"], pathlib.Path(args.data_dir), loco=loco)
        except ValueError as exc:
            debug["lap_note"] = f"Not started: {exc}."
            refresh(clock(), force=True)
            return
        if terminal is not None:
            terminal.reset(True, True)
            terminal.spawn_async(Vte.PtyFlags.DEFAULT, str(lm.REPO), argv, None, GLib.SpawnFlags.DEFAULT,
                                 None, None, -1, None, lap_spawned, None)
            terminal.grab_focus()
            debug["lap_note"] = f"Starting the lap with loco {loco} here: answer its questions in the terminal below."
        else:
            import subprocess

            try:
                subprocess.Popen(ldb.terminal_argv(argv), cwd=str(lm.REPO), start_new_session=True)
                debug["lap_note"] = (f"Started the lap with loco {loco} in its own terminal window: answer its "
                                     "questions there.")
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
        if session.is_developer():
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
        if (TABS[number] in lad.ADMIN_TABS and session.is_admin()) or \
                (TABS[number] in lad.DEVELOPER_TABS and session.is_developer()):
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

    footer.set_markup(footer_markup(lad.visible_tabs(False, cirkitt_preview=developer_preview)))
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
            marks = loco_marks(state, roster, now, ui["loco"])
            ui["marks"] = lp.mark_positions(plan_text, marks)
            plan_view.set_svg(lp.panel_svg(lp.styled_svg(plan_text, state.layout, focus, marks,
                                                         lo.plan_marks(occ.report if occ is not None else None),
                                                         pending_blocks(state, roster, now))))
            loco_info.set_markup(_span(ui["note"] or note, "#8E24AA" if note and not ui["note"] else DIM)
                                 if (ui["note"] or note) else
                                 _span(roster_problem, "#B45309") if roster_problem else "")
        refresh_occupancy()
        refresh_card(refresh_locos(now))
        refresh_roster_window()
        refresh_mute(now)
        apply_admin_view()
        if state.version != timing["panes_version"]:
            timing["panes_version"] = state.version
            for pane in panes.values():
                pane.refresh(state)
            for pane in debug_panes.values():
                pane.refresh(state)
        tab = TABS[ui["tab"]]
        if tab in ("monitor", "sensors", "test"):
            refresh_sensors(now, tab)
        if tab == "test":
            refresh_debug(now)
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
                device = ui["wiring_device"] if ui["wiring_device"] in system.devices else None
                wiring_view.set_svg(ls.render_svg(system, ui["wiring"], schedule=False, selected=device))
                values = wire_values(system, ui["wiring"], device)
                if [list(r) for r in wire_store] != values:
                    wire_store.clear()
                    for v in values:
                        wire_store.append(v)
                    first = next((row.path for row in wire_store if row[6] == 700), None)
                    if first is not None:       # the highlighted device's first wire in view
                        GLib.idle_add(lambda p=first: (wire_table.scroll_to_cell(p, None, True, 0.2, 0.0), False)[1])
                wiring_focus.set_visible(device is not None)
                if device is not None:
                    spec = xref.specs.get(ui["wiring_for"] or "")
                    wiring_focus_label.set_markup(
                        _span("Showing ", None) + _span(system.devices[device].title, ls.LOGIC_BLUE, True)
                        + (_span(f", where {spec.name} is wired", None) if spec is not None else "")
                        + _span("  (outlined in blue; its wires are in bold below)", DIM))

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
            run_button.set_sensitive(can == lro.LAP and session.is_developer())
            run_button.set_tooltip_text(why if session.is_developer() else "Developer mode is off.")
            pin_button.set_sensitive(session.is_developer())
            pin_button.set_label("Unpin" if chosen.key in (debug["pins"] or []) else "Pin")
        laps = scan_laps()
        here = debug["lap_pid"] is not None
        holder, _ = state.holders["csb1"]
        ok, why = ldb.start_check(laps, state.port_free["csb1"], demo_or_replay(), holder)
        try:
            tip = "Starts: " + " ".join(ldb.lap_argv(ports["csb1"], pathlib.Path(args.data_dir), loco=lap_loco())[1:])
        except ValueError as exc:
            ok, why = False, str(exc)
        if ok and time.monotonic() < debug["starting"]:
            ok, why = False, "the lap is starting"
        if ok and not session.is_developer():
            ok, why = False, "developer mode is off: STOP LAP still works"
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
        job_revealer.set_reveal_child(chosen is not None)
        for index in (3, 4, 5):          # When, Next, Last run: in the side panel while it is open
            job_table.get_column(index).set_visible(chosen is None)
        if chosen is None:
            code_box.set_visible(False)
            return
        job_side_title.set_markup(_span("JOB  ", DIM, True) + _span(chosen.name, None, True))
        code = lx.job_code(xref, chosen.key)
        job_detail.set_markup(job_detail_markup(chosen, code_link_markup(code, ui["code_shown"])))
        shown = ui["code_shown"] and bool(code.sections)
        if shown and ui["code_key"] != (chosen.key, ui["code_hl"]):
            ui["code_key"] = (chosen.key, ui["code_hl"])
            render_code(chosen.key)
        if shown and not code_box.get_visible():
            code_box.set_visible(True)
            GLib.idle_add(lambda: (job_split.set_position(max(140, job_split.get_allocated_height() // 3)), False)[1])
        elif not shown:
            code_box.set_visible(False)

    def refresh_stats() -> None:
        refresh_names()
        stats = lst.load_stats(args.data_dir, args.webapp_data,
                               category=lad.category_filter(stats_filter.get_active_id()))
        stats_categories.set_markup(_span(lad.category_line(stats.by_category), DIM))
        consumption = lst.load_consumption(args.data_dir, args.webapp_data, category=stats.category)
        peak_rows = [list(r) + [700 if i == 0 else 400] for i, r in enumerate(lst.consumption_rows(consumption))]
        if [list(r) for r in peaks_store] != peak_rows:
            peaks_store.clear()
            for row in peak_rows:
                peaks_store.append(row)
        peaks_note.set_markup("\n".join([_span(consumption.left_out() or "Every beer recorded has a time.", DIM)]
                                        + [_span(p, "#C62828", True) for p in consumption.problems]))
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

    stats_filter.connect("changed", lambda _c: refresh_stats())

    def refresh_locos(now: float) -> List[LocoRow]:
        rows = loco_rows(state, roster, now, route_names, admin_view())
        values = [[picture(r.picture), r.cab, r.label, r.speed, r.direction, r.route, r.control,
                   CONTROL_COLOURS[r.control_level], r.where, r.age, r.kind, loco_tooltip(r), loco_cell_markup(r)]
                  for r in rows]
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
        loco_empty.set_visible(not rows)
        return rows

    def refresh_roster_window() -> None:
        view = roster_window["view"]
        if view is not None:
            view.update(roster, roster_problem, writeups, writeups_problem, roster_type_ranks(), admin_view())

    def refresh_sensors(now: float, tab: str = "sensors") -> None:
        rows = lsn.sensor_rows(state, now, lm.fmt_age, system, xref_vpins, xref_planned)
        tree["rows"] = {r.key: r for r in rows}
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
        if tab != "sensors":
            return
        refresh_sensor_tree(rows, now)
        chosen = next((r for r in rows if r.key == ui["sensor"]), None)
        sensor_detail.set_markup(sensor_detail_markup(chosen, now) + "\n\n" + sensor_xref_markup(xref.specs.get(chosen.key))
                                 if chosen is not None else _span("Select a sensor to see its details.", DIM))
        focus = ui["sensor_focus"]
        focus_bar.set_visible(bool(focus))
        if focus:
            name = tree["rows"][focus].name if focus in tree["rows"] else focus
            focus_label.set_markup(_span("Showing sensor ", None) + _span(name, None, True)
                                   + _span("  (only this sensor is listed)", DIM))

    def refresh_sensor_tree(rows: List[lsn.SensorRow], now: float) -> None:
        """The grouped tree: rebuilt only when the groups or sensors change, otherwise updated in place, so
        open groups and the selection stay as they are."""
        groups = sensor_groups(rows)
        shape = [(g, [r.key for r in members]) for g, _, _, _, members in groups]
        values: Dict[str, list] = {}
        for group, title, summary, colour, members in groups:
            values[f"group:{group}"] = [f"group:{group}", title, "", summary, "", "", "", colour, 700, None]
            for r in members:
                cells = lsn.row_cells(r, now, lm.fmt_age)
                back = "#FFF3C4" if r.key == ui["sensor_focus"] else None
                values[r.key] = [r.key, *cells, HEALTH_COLOURS[r.health], 400, back]
        if shape != tree["shape"]:
            tree["shape"] = shape
            selection = sensor_table.get_selection()
            selection.handler_block(sensor_select_handler)
            try:
                sensor_tree_store.clear()
                for group, keys in shape:
                    parent = sensor_tree_store.append(None, values[f"group:{group}"])
                    for key in keys:
                        sensor_tree_store.append(parent, values[key])
                for group, _ in shape:
                    if f"group:{group}" in ui["expanded"]:
                        it = tree_iter(f"group:{group}")
                        if it is not None:
                            sensor_table.expand_row(sensor_filter.get_path(it), False)
                if ui["sensor"]:
                    it = tree_iter(ui["sensor"])
                    if it is not None:
                        selection.select_iter(it)
            finally:
                selection.handler_unblock(sensor_select_handler)
            return

        def update(model, _path, it, _data=None) -> bool:
            v = values.get(model[it][0])
            if v is not None and list(model[it]) != v:
                model[it] = v
            return False

        sensor_tree_store.foreach(update)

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
        if occ is not None:
            occ.feed(state, now)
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
            if args.snapshot is not None and getattr(args, "card_loco", None) is not None:
                ui["card"] = ui["loco"] = args.card_loco     # TEST ONLY: its info card, as if its ID were clicked
            refresh(clock(), force=True)
            if args.snapshot is not None:
                while Gtk.events_pending():
                    Gtk.main_iteration_do(False)
                shot = roster_window["window"] if getattr(args, "roster_window", False) else None
                pixbuf = (shot or window).get_pixbuf()
                if pixbuf is None:
                    result["code"] = 1
                else:
                    pixbuf.savev(str(args.snapshot), "png", [], [])
                save_extra_snapshots()
        finally:
            Gtk.main_quit()             # quits even if the last refresh fails

    def snapshot_picks(options) -> None:
        """TEST ONLY (--snapshot): start with a sensor picked, a sensor focused, its where-used window open, or a
        Schedule job's panel and code shown, so each can be checked in a picture."""
        tab = TABS[ui["tab"]]
        refresh(clock(), force=True)
        picked = getattr(options, "pick_sensor", None) or getattr(options, "focus_sensor", None)
        if getattr(options, "focus_sensor", None):
            go_to_sensor(options.focus_sensor, focus=True)
        elif picked and tab == "sensors":
            ui["sensor"] = picked
            refresh(clock(), force=True)
            show_sensor(picked)
        elif picked and tab == "monitor":
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            show_popover(picked)
        if picked and getattr(options, "where_used", False):
            open_where_used(picked)
            refs = xref.where_used(picked)
            number = getattr(options, "go_ref", None)
            if number is not None and 0 <= number < len(refs) and refs[number].tab is not None:
                go_to_ref(refs[number])
        if getattr(options, "pick_job", None):
            refresh_schedule()
            for row in job_store:
                if row[0] == options.pick_job:
                    job_table.get_selection().select_iter(row.iter)
            if getattr(options, "show_code", False):
                ui["code_shown"], ui["code_key"] = True, None
            refresh_schedule()

    def save_extra_snapshots() -> None:
        """TEST ONLY: the where-used window and the sensor popover are drawn on their own, and saved beside the
        main picture as <snapshot>-where-used.png and <snapshot>-popover.png."""
        if args.snapshot is None:
            return
        path = pathlib.Path(args.snapshot)
        for name, win in (("where-used", where.get("window")), ("popover", where.get("popover"))):
            pixbuf = win.get_pixbuf() if win is not None else None
            if pixbuf is not None:
                pixbuf.savev(str(path.with_name(f"{path.stem}-{name}{path.suffix}")), "png", [], [])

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
            what = lad.lap_key(session.is_developer(), ctrl, Gdk.keyval_name(event.keyval) or "")
            if what == lad.LAP_KEY_TO_LAP:
                session.touch()          # typing into the lap counts as activity in developer mode
                return False             # every key goes to the lap's terminal, Ctrl-C included
            if what == lad.LAP_KEY_STOP:
                stop_lap(None)           # outside developer mode Ctrl-C does what STOP LAP does
            return True                  # outside developer mode nothing else reaches the lap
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
            sensor_popover.popdown()
            loco_table.get_selection().unselect_all()
            ui["loco"], ui["note"], ui["card"] = None, "", None
            refresh(clock(), force=True)
        elif name in lad.TAB_KEYS:
            tab = lad.tab_for_key(name, admin_ui["shown"] or lad.visible_tabs(False, cirkitt_preview=developer_preview))
            if tab is not None:          # only tabs that are shown: never an admin or developer tab outside its mode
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
            if (line.split() or [""])[0].lower() in ("admin", "dev"):
                console_write(["(admin and dev are not run in a test snapshot)"], "dim")
                continue
            console_echo(console.prompt(), line)
            console_show(console.feed(line))
            if console.awaiting_password:
                console_show(console.cancel_password())
    if getattr(args, "pick_loco", None) is not None:     # snapshots: start with a loco picked
        ui["loco"] = args.pick_loco
    if args.snapshot is not None:                        # TEST ONLY: the roster views in a picture
        refresh_roster()
        if getattr(args, "pick_roster", None) is not None:
            roster_view.select(args.pick_roster)
        if getattr(args, "roster_window", False):
            open_roster_window()
            if getattr(args, "pick_roster", None) is not None:
                roster_window["view"].select(args.pick_roster)
        if getattr(args, "writeup", None):
            roster_view.show_writeup(args.writeup)
            if roster_window["view"] is not None:
                roster_window["view"].show_writeup(args.writeup)
    if getattr(args, "pick_route", None) is not None:    # snapshots: start with a route picked on the Test & routes tab
        refresh(clock(), force=True)
        select_route(args.pick_route)
    if args.snapshot is not None and getattr(args, "pick_user", None):   # snapshots: a user picked on Users & totals
        ui["user"] = args.pick_user
        ui["editing"] = args.pick_user if getattr(args, "edit_user", False) else None
        if ui["editing"]:
            rename_entry.set_text(args.pick_user)
            category_combo.set_active_id(users.category(args.pick_user) or None)
            email_entry.set_text(users.email(args.pick_user))
    if args.snapshot is not None:                        # TEST ONLY: sensors, where-used and Schedule pictures
        snapshot_picks(args)
    refresh(clock(), force=True)
    try:
        Gtk.main()
    finally:
        session.leave(reason="KITT LINK closed")       # deletes the Throttle window's proof of admin mode
        source.close()
        if state.usb is not None:
            state.usb.close()
        if log is not None:
            log.close()
    return result["code"]
