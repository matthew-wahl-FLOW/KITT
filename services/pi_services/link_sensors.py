"""Every sensor KITT knows about, with what it says now and what it said before.

``SensorBook`` keeps the newest and the previous different reading of each sensor, from the same
tapped and usbmon lines the Link Monitor shows (only what a board said counts). ``sensor_rows()``
turns that, the layout state and hardware/wiring/kitt-system.toml into one row per sensor for the
Sensors tab: track power, track currents and faults, the programming track, each block detector,
the RFID reader, the Mega link, the turnouts, and every sensor that is still a placeholder.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import link_decode as ld
from services.pi_services import link_schedule as lsc   # noqa: F401  (re-exported for link_monitor's options)
from services.pi_services import link_stats as lst      # noqa: F401
from services.pi_services import link_system as ls
from services.pi_services import link_lights as lights

STALE_S = 5.0          # the Mega repeats each detector once a second
ERROR_SHOW_S = 30.0    # a reader error newer than the last tag shows as FAULT this long
_TRACK_CURRENT_RE = re.compile(r"^<\* TRACK ([A-H]) NORMAL\b.*?(\d{1,5}) ?mA \*>$")
_TRACK_ALERT_RE = re.compile(r"^<\* TRACK ([A-H]) ALERT ([A-Z_ ]+?) ?\*>$")
_OCC_RE = re.compile(r"^OCC ([A-Za-z][A-Za-z0-9_-]{0,31}) (OCCUPIED|CLEAR)$")
_TAG_RE = re.compile(r"^TAG ([0-9A-Fa-f]{10})$")
_BYTES_RE = re.compile(r"^BYTES:((?:\s+[0-9A-Fa-f]{2})+)\s*$")
_POWER_RE = re.compile(r"^<p[012](?: [A-Z]+)?>$")
_VPIN_RE = re.compile(r"^<([Qq]) (\d{1,5})>$")     # a CSB1 sensor went active / inactive

# Health words shared with link_system.
OK, STALE, FAULT, WAITING, UNWATCHED, PLACEHOLDER = ls.OK, ls.STALE, ls.FAULT, ls.WAITING, ls.UNWATCHED, ls.PLACEHOLDER


@dataclass
class Reading:
    value: str
    ts: float             # newest report of this value
    since: float          # when this value began
    raw: str = ""


@dataclass
class SensorRow:
    key: str
    name: str
    where: str
    health: str
    now: str                                   # what it says now (or why that is not known)
    last: Optional[Reading] = None             # newest report
    previous: Optional[Reading] = None         # the value before that
    details: List[str] = field(default_factory=list)


class SensorBook:
    """Newest and previous readings per sensor key. Fed every event by MonitorState.ingest."""

    def __init__(self) -> None:
        self.readings: Dict[str, Reading] = {}
        self.previous: Dict[str, Reading] = {}
        self._heard: Dict[str, float] = {}

    def record(self, key: str, value: str, ts: float, raw: str = "") -> None:
        current = self.readings.get(key)
        if current is not None and current.value == value:
            current.ts, current.raw = max(current.ts, ts), raw
            return
        if current is not None:
            self.previous[key] = current
        self.readings[key] = Reading(value, ts, ts, raw)

    def reading(self, key: str) -> Optional[Reading]:
        return self.readings.get(key)

    def heard_ts(self, link: str) -> Optional[float]:
        return self._heard.get(link)

    def faults(self, link: str, track: Optional[str] = None) -> List[str]:
        """Track alerts the CSB1 reported and has not since reported NORMAL, e.g. "track A FAULT"."""
        if link != "csb1":
            return []
        out = []
        for key, reading in self.readings.items():
            if key.startswith("alert:") and reading.value != "NORMAL" and (track is None or key == f"alert:{track}"):
                out.append(f"track {key[6:]} {reading.value}")
        return sorted(out)

    def update(self, link: str, direction: str, line: str, ts: float) -> None:
        if link == "rfid" and direction == "tx":
            letter = lights.lamp_letter(line)          # the track-power lamp letter mega_feed sent
            if letter is not None:
                self.record(lights.LAMP_ASKED_KEY, letter, ts, line)
            return
        if link == "rfid" and direction in ("open", "close", "linkdown"):
            self.record(lights.MEGA_LINK_KEY, direction, ts, line)
            return
        if direction != "rx":
            return
        line = line.strip()
        self._heard[link] = max(ts, self._heard.get(link, ts))
        if link == "csb1":
            current = _TRACK_CURRENT_RE.match(line)
            if current:
                self.record(f"current:{current.group(1)}", f"{int(current.group(2))} mA", ts, line)
                self.record(f"alert:{current.group(1)}", "NORMAL", ts, line)
                return
            vpin = _VPIN_RE.match(line)
            if vpin:
                self.record(f"vpin:{int(vpin.group(2))}", "active" if vpin.group(1) == "Q" else "inactive", ts, line)
                return
            alert = _TRACK_ALERT_RE.match(line)
            if alert:
                self.record(f"alert:{alert.group(1)}", alert.group(2).strip(), ts, line)
                return
            # A restart, or any power change after the alert, ends it: the CSB1 sends no NORMAL line
            # when a faulted track is simply switched off or the board restarts.
            if line.startswith("<iDCC-EX") or ld.parse_power(line) or _POWER_RE.match(line):
                for key in [k for k, r in self.readings.items() if k.startswith("alert:") and r.value != "NORMAL"]:
                    self.record(key, "NORMAL", ts, line)
            return
        if link == "rfid":
            occ = _OCC_RE.match(line)
            if occ:
                self.record(f"occ:{occ.group(1)}", occ.group(2), ts, line)
                return
            tag = _TAG_RE.match(line)
            if tag:
                self.record("rfid:tag", tag.group(1).upper(), ts, line)
                return
            raw = _BYTES_RE.match(line)
            if raw:
                text = ld.describe_reader_bytes(bytes(int(b, 16) for b in raw.group(1).split()))
                self.record("rfid:frame", text.split(": ", 1)[-1], ts, line)
                return
            lamp = lights.lamp_reading(line)
            if lamp is not None:
                self.record(lights.LAMP_KEY, lamp, ts, line)
                return
            if lights.is_watchdog(line):
                self.record(lights.LAMP_WATCHDOG_KEY, "watchdog", ts, line)
                return
            if line.startswith("READY"):
                self.record("mega:ready", line, ts, line)
            elif line.startswith("ERR"):
                self.record("rfid:error", line, ts, line)


def _ago(fmt_age, now: float, reading: Optional[Reading]) -> str:
    return f"{reading.value} {fmt_age(now - reading.ts)}" if reading else "none"


def sensor_rows(state, now: float, fmt_age, system: Optional[ls.System] = None,
                vpins: Sequence[Tuple[int, str, str]] = (),
                planned: Sequence[Tuple[str, str, str, str]] = ()) -> List[SensorRow]:
    """One row per sensor, from a link_monitor.MonitorState (duck-typed). ``vpins``: (VPIN, name, note) for
    each EX-RAIL sensor a sketch names that is not a block detector (link_xref), shown as its own row.
    ``planned``: (key, name, where, what) for each sensor occupancy.toml names (link_xref.occupancy_rows):
    RFID readers and IR sensors with no reading yet, shown as PLACEHOLDER rows."""
    book: SensorBook = state.sensors
    rows: List[SensorRow] = []
    layout = state.layout
    power = state.last.power
    view, reason = state.board_view("csb1", power)

    def csb1_health(fault: bool) -> str:
        return FAULT if fault else OK if view == "live" else STALE if view == "blind" else WAITING

    def board_now(value: Optional[str]) -> str:
        if view == "live":
            return value or "not reported"
        if view == "waiting":
            return "watching, no report yet"
        return f"NOT VISIBLE ({reason})"

    power_last = ld.Fact(power.value, power.ts) if power else None
    rows.append(SensorRow("power", "Track power", "CSB1 (<p…> replies)", csb1_health(False),
                          board_now(power.value if power else None),
                          Reading(power_last.value, power_last.ts, power_last.ts) if power_last else None,
                          None, ["What the CSB1 last said about track power, for every track.",
                                 "NOT A SAFETY DEVICE: never decide that track power is off from this."]))

    prog_track = layout.prog_track if layout is not None and layout.prog_track else "B"
    for track, name in (("A", "Main track current"), (prog_track, "PROG track current")):
        alert = book.reading(f"alert:{track}")
        current = book.reading(f"current:{track}")
        fault = alert is not None and alert.value != "NORMAL"
        health = csb1_health(fault)
        if current is None and not fault and health == OK:
            health = WAITING
        text = current.value if current else "no reading since power-on"
        rows.append(SensorRow(f"current:{track}", name, f"CSB1 track {track} (after power-on)",
                              health, board_now(text) if not fault else f"track {track} {alert.value}",
                              current, book.previous.get(f"current:{track}"),
                              ["The CSB1 reports a track's steady current once, just after power-on, and",
                               "an ALERT when the track faults or overloads. It is not a continuous reading.",
                               f"Last alert: {_ago(fmt_age, now, alert)}"]))

    if layout is not None and layout.diagram.prog is not None:
        prog = layout.prog_state()
        seen = layout.prog
        rows.append(SensorRow("prog", "Loco on the PROG track", f"CSB1 track {prog_track} (<R> read, current)",
                              OK if prog != "unknown" else WAITING,
                              {"LOCO": f"{layout.prog_text()} ({seen.how})", "empty": f"empty ({seen.how})"}.get(
                                  prog, "unknown"),
                              Reading(layout.prog_text(), seen.ts, seen.ts) if seen.ts is not None else None,
                              None, ["Read by prog_reader when the CSB1 port is free, and after power-on",
                                     "current on the programming track."]))

    if layout is not None:
        channels = layout.diagram.mega_channels
        for name, info in layout.diagram.blocks.items():
            title = info.title
            if name in channels:
                channel = channels[name]
                seen = book.reading(f"occ:{channel}")
                if seen is None:
                    health, text = WAITING, "no report yet"
                elif now - seen.ts > STALE_S:
                    health, text = STALE, f"silent {fmt_age(now - seen.ts)} (Mega link?)"
                else:
                    health, text = OK, seen.value
                rows.append(SensorRow(f"occ:{channel}", f"{title} detector", f"Mega channel {channel}",
                                      health, text, seen, book.previous.get(f"occ:{channel}"),
                                      ["Block detector read by the Arduino Mega, sent once a second.",
                                       f"Stale after {STALE_S:.0f} s without a report."]))
            elif info.sensor is not None:
                seen = layout.blocks[name]
                state_word = layout.block_state(name)
                rows.append(SensorRow(f"block:{name}", f"{title} detector", f"CSB1 sensor {info.sensor}",
                                      csb1_health(False) if seen.ts is not None else WAITING, board_now(state_word),
                                      Reading(state_word, seen.ts, seen.ts) if seen.ts is not None else None, None,
                                      ["Occupancy sensor reported by the CSB1 (<Q>/<q>)."]))
            else:
                rows.append(SensorRow(f"block:{name}", f"{title} detector", "none fitted", PLACEHOLDER,
                                      "PLACEHOLDER: no detector yet", None, None,
                                      ["This block has no detector, so its signals show red (unknown)."]))

    tag = book.reading("rfid:tag")
    frame = book.reading("rfid:frame")
    error = book.reading("rfid:error")
    reader_where = "Mega Serial2 (pin 17)"
    if layout is not None and layout.diagram.rfid_block:
        reader_where += f", in {layout.diagram.blocks[layout.diagram.rfid_block].title}"
    erring = error is not None and (tag is None or error.ts > tag.ts) and now - error.ts <= ERROR_SHOW_S
    rows.append(SensorRow("rfid", "RFID reader", reader_where,
                          FAULT if erring else OK if tag else WAITING,
                          f"{error.value} {fmt_age(now - error.ts)}" if erring
                          else f"last tag {tag.value} {fmt_age(now - tag.ts)}" if tag else "no tag read yet",
                          tag, book.previous.get("rfid:tag"),
                          [f"Last frame: {_ago(fmt_age, now, frame)}", f"Last error: {_ago(fmt_age, now, error)}"]))

    heard = book.heard_ts("rfid")
    ready = book.reading("mega:ready")
    rows.append(SensorRow("mega", "Mega link", "USB /dev/ttyACM0",
                          WAITING if heard is None else STALE if now - heard > STALE_S else OK,
                          "nothing heard yet" if heard is None else f"heard {fmt_age(now - heard)}",
                          ready, None, [f"Last start-up line: {_ago(fmt_age, now, ready)}"]))
    firmware = getattr(state, "firmware", None)
    if firmware is not None:
        for check in firmware.checks(now):
            health = OK if check.status == "match" else STALE if check.attention else WAITING
            said = Reading(check.seen, check.ts, check.ts) if check.seen and check.ts is not None else None
            rows.append(SensorRow(check.key, check.name, "Mega USB (READY line)" if check.key == "firmware:mega"
                                  else "CSB1 USB (<iDCC-EX> line)" if check.key == "firmware:csb1"
                                  else "CSB1 USB (<jA> route list)",
                                  health, check.short, said, None,
                                  [check.text, f"Expected: {check.expected}",
                                   "KITT LINK only listens: it never asks a board what it runs."]))

    if layout is not None and layout.diagram.turnouts:
        reported = layout.diagram.turnouts_reported
        for name, ident in layout.diagram.turnouts.items():
            word = layout.turnout_word(name).split(" ", 1)[-1]
            seen = layout.turnouts.get(name)
            ts = getattr(seen, "ts", None)
            rows.append(SensorRow(f"turnout:{name}", f"Turnout {name}",
                                  f"CSB1 turnout {ident} (<H {ident} 0|1>)" if reported else "not reported",
                                  (csb1_health(False) if reported else PLACEHOLDER),
                                  word if reported else f"PLACEHOLDER: no turnout feedback ({word})",
                                  Reading(word, ts, ts) if reported and ts is not None else None, None,
                                  ["Shown as assumed closed until turnout servos are fitted and reported."]))

    for number, name, note in vpins:
        seen = book.reading(f"vpin:{number}")
        rows.append(SensorRow(f"vpin:{number}", name, f"CSB1 VPIN {number}", PLACEHOLDER if seen is None else
                              csb1_health(False), "PLACEHOLDER: nothing known to be wired" if seen is None
                              else board_now(seen.value), seen, book.previous.get(f"vpin:{number}"),
                              [note, "Reported by the CSB1 as <Q n> (active) and <q n> (inactive)."]))

    for key, name, where, what in planned:
        rows.append(SensorRow(key, name, where, PLACEHOLDER, "PLACEHOLDER: not fitted yet", None, None,
                              [what, "Named in the layout's occupancy.toml; nothing reports it yet."]))

    if system is not None:
        for device in system.devices.values():
            if device.sensor and device.status == ls.PLACEHOLDER and device.id != "detectors":
                rows.append(SensorRow(f"device:{device.id}", device.title, "Mega (planned)", PLACEHOLDER,
                                      "PLACEHOLDER: not wired yet", None, None, list(device.notes)))

    # The layout's lights (link_lights.py): only what a board reported; the rest is unknown or not built.
    blocks = lights.block_list(layout.diagram if layout is not None else None)
    for light in lights.light_rows(now, fmt_age, book, lights.inventory_lights(), blocks):
        last = book.reading(light.key) if light.key == lights.LAMP_KEY else None
        rows.append(SensorRow(light.key, light.name, light.where, light.health, light.now, last,
                              book.previous.get(light.key) if last is not None else None, light.details))
    return rows


def row_cells(row: SensorRow, now: float, fmt_age) -> Tuple[str, str, str, str, str, str]:
    """(name, where, status, now, last report, previous) as text for a table."""
    last = f"{row.last.value} · {fmt_age(now - row.last.ts)}" if row.last else "—"
    previous = f"{row.previous.value} · until {fmt_age(now - row.previous.ts)}" if row.previous else "—"
    return row.name, row.where, ls.HEALTH_WORDS[row.health], row.now, last, previous
