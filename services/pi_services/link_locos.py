"""Locomotives for KITT LINK: which locos are active, how fast and which way they are going, whether
an automation drives them, who controls them, where they are and the clear track ahead of them.

- ``LocoBook`` is fed every event (MonitorState.ingest). It keeps each loco's last report from the
  CSB1 (``<l cab reg speedbyte functions>``), the last program that commanded it (``<t ...>``), and
  an automation started for it (``</ START route>`` of a route that sends that loco out, from the
  flashed sketch).
- ``locate()`` puts a loco on a block: the block an RFID tag last labelled with it, or, when it is
  the only active loco and exactly one block is occupied, that block (marked as assumed).
- ``path_ahead()`` follows the track from the loco's block, through turnouts as they are set, and
  lists the blocks ahead until the first one that is not clear.
- ``load_roster()`` reads kitt/locos/roster.toml: names, models and pictures.

Nothing here opens a device or sends anything. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import link_decode as ld
from services.pi_services import link_layout as lay
from services.pi_services import link_schedule as lsc
from services.pi_services import link_signals as sig

REPO = pathlib.Path(__file__).resolve().parents[2]
ROSTER = REPO / "kitt" / "locos" / "roster.toml"
ACTIVE_S = 30 * 60          # a loco reported within this long is listed as active
AUTOMATION_MARGIN_S = 20.0  # an EX-RAIL lap is taken as running this long past its own length
_THROTTLE_RE = re.compile(r"^<t (?:-?\d{1,5} )?(\d{1,5}) (-?\d{1,3}) ([01])>$")
_START_RE = re.compile(r"^</ ?START (\d{1,5})>$")
_BROWSERS = ("chromium", "chrome", "firefox")

# Control levels shown in the table.
AUTOMATION, MANUAL, UNKNOWN_CONTROL = "automation", "manual", "unknown"
# Path entries.
CLEAR, NOT_CLEAR, END = "clear", "not clear", "end"


@dataclass(frozen=True)
class RosterLoco:
    id: int
    name: str = ""
    model: str = ""
    road: str = ""
    picture: Optional[pathlib.Path] = None
    tag: str = ""            # RFID tag id (10 hex digits), "" if none
    colour: str = ""         # body colour of its map icon, "#RRGGBB"
    mute: Optional[int] = None   # the function that mutes its sound, checked on the decoder; None = not checked

    @property
    def label(self) -> str:
        return self.name or str(self.id)


@dataclass
class Automation:
    name: str
    route: int
    since: float
    until: float


@dataclass
class LocoSeen:
    cab: int
    state: Optional[ld.LocoState] = None
    ts: Optional[float] = None
    commanded_by: str = ""
    commanded_ts: Optional[float] = None
    automation: Optional[Automation] = None
    block: Optional[str] = None
    previous_block: Optional[str] = None


@dataclass
class Location:
    block: Optional[str]
    how: str              # "RFID tag", "assumed: only active loco, one block occupied", "unknown: ..."
    heading_from: Optional[str] = None   # the block it came from, which fixes the direction of travel


def load_roster(path=ROSTER) -> Tuple[Dict[int, RosterLoco], str]:
    """(roster by loco id, problem). A missing file is an empty roster."""
    path = pathlib.Path(path)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}, ""
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, f"cannot read {path.name}: {exc}"
    out: Dict[int, RosterLoco] = {}
    for i, raw in enumerate(data.get("locos", [])):
        try:
            ident = int(raw["id"])
            if not 1 <= ident <= 10239:
                raise ValueError("DCC address out of range")
            picture = raw.get("picture")
            pic = (path.parent / picture) if picture else None
            colour = str(raw.get("colour", ""))
            if colour and not re.fullmatch(r"#[0-9A-Fa-f]{6}", colour):
                raise ValueError(f"colour {colour!r} is not #RRGGBB")
            mute = raw.get("mute")
            if mute is not None and (isinstance(mute, bool) or not isinstance(mute, int) or not 0 <= mute <= 68):
                raise ValueError(f"mute must be a function number 0-68, not {mute!r}")
            out[ident] = RosterLoco(ident, str(raw.get("name", "")), str(raw.get("model", "")),
                                    str(raw.get("road", "")), pic, str(raw.get("tag", "")).upper(), colour, mute)
        except (KeyError, TypeError, ValueError) as exc:
            return out, f"{path.name} locos[{i}]: {exc}"
    return out, ""


class LocoBook:
    """Every loco the CSB1 has reported or been told about."""

    def __init__(self, sketch: pathlib.Path = lsc.SKETCH) -> None:
        self.locos: Dict[int, LocoSeen] = {}
        self._routes = {ident: (title, int(train)) for kind, ident, title, train in lsc.sketch_entries(sketch)
                        if kind == "ROUTE" and train}
        lap_ms, _ = lsc.read_lap_settings(sketch)
        self._run_s = (lap_ms / 1000 if lap_ms else 60.0) + AUTOMATION_MARGIN_S

    def _get(self, cab: int) -> LocoSeen:
        return self.locos.setdefault(cab, LocoSeen(cab))

    def update(self, link: str, direction: str, line: str, ts: float, prog: str = "") -> None:
        if link != "csb1":
            return
        line = line.strip()
        if direction == "rx":
            state = ld.parse_loco(line)
            if state is not None:
                seen = self._get(state.cab)
                seen.state, seen.ts = state, ts
                return
            if line.startswith("<iDCC-EX"):                # restart: every automation ended
                for seen in self.locos.values():
                    seen.automation = None
            elif line in ("<p0>", "<p0 MAIN>"):
                for seen in self.locos.values():
                    seen.automation = None
            return
        if direction != "tx":
            return
        throttle = _THROTTLE_RE.match(line)
        if throttle:
            seen = self._get(int(throttle.group(1)))
            seen.commanded_by, seen.commanded_ts = prog or "a program", ts
            return
        start = _START_RE.match(line)
        if start and int(start.group(1)) in self._routes:
            title, cab = self._routes[int(start.group(1))]
            self._get(cab).automation = Automation(title, int(start.group(1)), ts, ts + self._run_s)
            return
        if line in ("</ KILL ALL>", "<!>"):
            for seen in self.locos.values():
                seen.automation = None

    def active(self, now: float) -> List[LocoSeen]:
        """Locos reported or commanded within ACTIVE_S, or with an automation running, newest first."""
        out = []
        for seen in self.locos.values():
            last = max(t for t in (seen.ts, seen.commanded_ts, seen.automation.since if seen.automation else None,
                                   -1.0) if t is not None)
            if now - last <= ACTIVE_S or self.automation(seen, now) is not None:
                out.append((last, seen))
        return [seen for _, seen in sorted(out, key=lambda p: -p[0])]

    @staticmethod
    def automation(seen: LocoSeen, now: float) -> Optional[Automation]:
        auto = seen.automation
        return auto if auto is not None and now <= auto.until else None


def control(seen: LocoSeen, now: float, holders: Sequence[str] = ()) -> Tuple[str, str]:
    """(level, text): who has the loco now."""
    auto = LocoBook.automation(seen, now)
    if auto is not None:
        return AUTOMATION, f"automation (EX-RAIL route {auto.route})"
    who = seen.commanded_by
    if who == "usbmon":                 # a program that opened the port itself
        names = [h for h in holders]
        browser = [h for h in names if h.lower().startswith(_BROWSERS)]
        who = "WebThrottle (browser)" if browser else (", ".join(names) or "another program")
    if who:
        return MANUAL, f"manual: {who}"
    return UNKNOWN_CONTROL, "unknown (not commanded since KITT LINK started)"


def locate(seen: LocoSeen, roster: Dict[int, RosterLoco], layout: Optional[lay.LayoutState],
           active: Sequence[LocoSeen]) -> Location:
    """Where the loco is. Updates seen.block / seen.previous_block when it moves."""
    if layout is None:
        return Location(None, "unknown: no layout loaded")
    names = {str(seen.cab)}
    entry = roster.get(seen.cab)
    if entry is not None:
        names |= {entry.name} - {""}
        if entry.tag:
            names.add(layout.diagram.tags.get(entry.tag, ""))
    tagged = [b for b, s in layout.blocks.items() if s.train and s.train in names and s.occupied]
    occupied = [b for b in layout.diagram.blocks if layout.block_state(b) == lay.OCCUPIED]
    if len(tagged) == 1:
        block, how = tagged[0], "RFID tag"
    elif len(active) == 1 and len(occupied) == 1:
        block, how = occupied[0], "assumed: the only active loco, and the only occupied block"
    else:
        return Location(None, "unknown: no RFID tag read for it, and no single occupied block")
    if block != seen.block:
        seen.previous_block, seen.block = seen.block, block
    return Location(block, how, seen.previous_block)


def _occupancy(layout: lay.LayoutState) -> Dict[str, str]:
    return {name: {lay.OCCUPIED: sig.OCCUPIED, lay.FREE: sig.CLEAR}.get(layout.block_state(name), sig.UNKNOWN)
            for name in layout.diagram.blocks}


def _turnouts(layout: lay.LayoutState) -> Dict[str, Optional[str]]:
    return {name: None if seen is None else sig.DIVERGING if seen.thrown else sig.STRAIGHT
            for name, seen in layout.turnouts.items()}


def _reached(track: sig.Track, block: str, end: str, turnouts) -> Tuple[set, bool]:
    found: set = set()
    blocked = sig._walk(track, sig.Port(block, end), turnouts, found, set())
    return found, blocked


def path_ahead(layout: lay.LayoutState, block: str, leaving: str) -> List[Tuple[str, str]]:
    """Blocks ahead of a train leaving ``block`` by its ``leaving`` end ("A"/"B"), as (block, CLEAR /
    NOT_CLEAR) up to and including the first block that is not clear, or (reason, END) where the
    track ends, a turnout is set against the train or its position is unknown."""
    track = layout.diagram.signals
    if track is None:
        return [("no track connections in block_signals.toml", END)]
    turnouts, occupancy = _turnouts(layout), _occupancy(layout)
    out: List[Tuple[str, str]] = []
    current, end, seen = block, leaving, {block}
    while True:
        found, blocked = _reached(track, current, end, turnouts)
        if blocked:
            out.append(("a turnout ahead is not set for this way", END))
            return out
        if not found:
            out.append(("end of track", END))
            return out
        if len(found) > 1:
            out.append(("a turnout ahead is in an unknown position", END))
            return out
        nxt = found.pop()
        if nxt in seen:            # round the loop and back
            return out
        if occupancy.get(nxt) != sig.CLEAR:
            out.append((nxt, NOT_CLEAR))
            return out
        out.append((nxt, CLEAR))
        entered = next((e for e in sig.BLOCK_ENDS if current in _reached(track, nxt, e, turnouts)[0]), None)
        if entered is None:
            return out
        seen.add(nxt)
        current, end = nxt, "B" if entered == "A" else "A"


def paths(layout: lay.LayoutState, location: Location) -> Dict[str, List[Tuple[str, str]]]:
    """The path ahead for each way the loco may be heading: one way when it is known which block it
    came from, else both ends ("A" and "B")."""
    track = layout.diagram.signals
    if location.block is None or track is None:
        return {}
    if location.heading_from is not None:
        for end in sig.BLOCK_ENDS:
            if location.heading_from in _reached(track, location.block, end, _turnouts(layout))[0]:
                leaving = "B" if end == "A" else "A"
                return {leaving: path_ahead(layout, location.block, leaving)}
    return {end: path_ahead(layout, location.block, end) for end in sig.BLOCK_ENDS
            if sig.Port(location.block, end) in track.peers}


RIGHT, LEFT = "right", "left"


def facing(seen: LocoSeen, location: Location) -> str:
    """Which way the loco's nose points on the map. The rule (owner, 2026-12-10): forward and
    counter-clockwise round the oval faces left, reverse counter-clockwise faces right, and the
    mirror for clockwise. That needs the way the loco travels round the oval and which end of it
    leads, and neither can be checked on the test track yet, so every loco faces right for now."""
    return RIGHT


def speed_text(seen: LocoSeen) -> Tuple[str, str]:
    """(speed, direction) for the table."""
    if seen.state is None:
        return "not reported", "—"
    if seen.state.estop:
        speed = "E-STOP"
    elif seen.state.speed_step == 0:
        speed = "stopped"
    else:
        speed = f"{seen.state.speed_step}/126"
    return speed, "FWD" if seen.state.forward else "REV"
