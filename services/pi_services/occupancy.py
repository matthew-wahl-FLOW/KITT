"""Occupancy and train tracking: which blocks hold a train, which train, and how KITT knows. DRY RUN
logic only: nothing here sends anything, throws anything or opens a device.

Rules (owner, 2026-12-11; the owner calls this logic critical):

- **Never guess.** Train positions come from sensors (block detectors, RFID readers) plus logic
  (direction of travel, turnout positions, route, other detectors). Every block says where its state
  comes from: SENSOR, LOGIC, SENSOR+LOGIC, or UNKNOWN (with the reason).
- **Spans.** A train that leaves a detected block is somewhere between that block and the next
  detector on its way. Every block of that span is OCCUPIED (LOGIC), and the train's location is the
  span, never one block picked from it. A turnout whose position is not known counts both ways (a
  trailing turnout always passes: the train may run through it). A direction that is not known counts
  both ways, and so does a loco whose DCC direction bit is not reported (it may turn round unseen).
  Possibilities only widen; nothing is narrowed by assumption. A detection that one tracked train or a
  train KITT has lost could explain widens the tracked train's span; it is never pinned on one of them.
- **CLEAR by LOGIC** only when proven: the block was known clear before (an admin checked it by eye,
  ``confirm_clear``), no train's span or tail covers it, and no train whose location is lost may be
  moving. A train's tail may still be in the blocks behind the detector it has just reached, so they
  stay OCCUPIED until that detector reads clear (the whole train has passed it). The block a train was
  placed or read in stays in its tail too, unless a trusted detector there reads clear. A trusted
  CLEAR takes only that block out of a tail, never the blocks beside it.
- **Only a trusted CLEAR stops a span.** A train may enter a block whose detector already reads
  OCCUPIED (another train is there) without any reading changing, so its span runs into and through
  such a block.
- **Turning round.** When the DCC direction bit changes, the old rear end leads: it may be anywhere
  along the train's body, so every block of the body becomes a possible head position. A direction
  change and readings that arrive in one update may have happened in either order: both count.
- **Dropouts.** A detector's CLEAR after OCCUPIED counts only once it has lasted ``clear_holdoff_s``
  (until then the block stays OCCUPIED); OCCUPIED again within that time is a dropout, not a new train.
- **Uncommissioned detector:** its reading is shown and trusted when it says OCCUPIED, never when it
  says CLEAR. Its OCCUPIED only widens where a train may be: it never pins a train there (the detector
  is not proved to sit in that block). A detector that repeats its reading (the Mega) is UNKNOWN once
  ``stale_s`` passes with no report; a CSB1 detector is void while KITT LINK cannot see the CSB1 link
  (link_occupancy.py).
- **HALT** (latched until an admin acknowledges it in admin mode, ``acknowledge_halt``): a detector
  goes occupied where no tracked train can be (and no lost train can explain it); a detector goes
  occupied where the only trains that can be there are on routes that do not use that block; a train
  can be there only by running against its known direction; a direction pair reads a train going the
  other way; a train is read in a place it cannot be (detected in two places: KITT keeps every place it
had the train and adds the new one, and the halt lists them all). The would-be action is
  "stop every loco" (<!>); track power stays on. Throttle debug may override a halt for the locos it
  drives with CONFIRM (``override_halt``); the halt stays latched.
- **Direction:** a direction pair (two RFID readers in a row) gives the direction a train passes in;
  KITT learns the loco's facing then (which way round the loop DCC forward moves it). Afterwards the
  direction follows the DCC direction bit. Passing a reversing section flips it; with no commissioned
  detector at the section's exit it becomes unknown. Every later pass is checked: a mismatch halts.
- **Lost trains.** A loco the CSB1 reports that KITT cannot place may explain a detection, but only
  as many separate unidentified trains as there are lost locos that may be moving. Each unidentified
  detection is then tracked as an unidentified train ("?1") with a span, like any other.

CW and CCW are as seen on the track plan from above (occupancy.toml in the layout folder).

This module keeps the one HALT latch. KITT LINK runs it (link_occupancy.py) and shares the report
with the Throttle window; right_of_way.plan(halt=...) takes its halt instead of looking for
unaccounted detections itself, so the two never disagree. Admin calls (acknowledge_halt,
confirm_clear, place_train, drop_train) return an audit record for the caller to log.
``python3 -m services.pi_services.occupancy`` prints the commissioning checklist (docs/commissioning.md).

Pure functions and dataclasses: no GTK, no I/O except ``load_config`` reading the TOML file, no clock
(time is passed in). Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import copy
import pathlib
import tomllib
from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from services.pi_services import link_signals as sig

OCCUPIED, CLEAR, UNKNOWN = "OCCUPIED", "CLEAR", "UNKNOWN"
SENSOR, LOGIC, SENSOR_LOGIC = "SENSOR", "LOGIC", "SENSOR+LOGIC"
SOURCES = (SENSOR, LOGIC, SENSOR_LOGIC, UNKNOWN)
TAGS = {SENSOR: "S", LOGIC: "L", SENSOR_LOGIC: "S+L", UNKNOWN: "?"}
CW, CCW = "CW", "CCW"
BLOCK, SPAN = "block", "span"            # where a train is: one block, a span of possible blocks (or UNKNOWN)
STRAIGHT, DIVERGING = sig.STRAIGHT, sig.DIVERGING
CONFIRM_WORD = "CONFIRM"
HALT_COMMAND = "<!>"
CONFIG_FILE = "occupancy.toml"
SCHEMA_VERSION = 1


class OccupancyConfigError(ValueError):
    """occupancy.toml is not valid, or does not fit the track."""


def _other(end: str) -> str:
    return "B" if end == "A" else "A"


def opposite(direction: Optional[str]) -> Optional[str]:
    return {CW: CCW, CCW: CW}.get(direction or "")


# -- configuration ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Detector:
    block: str
    sensor: str                       # "mega:B1" or "csb1:101"
    commissioned: bool = False
    date: str = ""
    notes: str = ""
    repeats: bool = False             # reports again every second or so: a gap longer than stale_s is stale


@dataclass(frozen=True)
class Reader:
    id: str
    block: str                        # "" while a placeholder
    position: str = ""
    placeholder: bool = False
    notes: str = ""


@dataclass(frozen=True)
class DirectionPair:
    id: str
    block: str
    first: str
    second: str
    cw_first: str                     # the reader that reads first when the train runs CW
    placeholder: bool = False
    notes: str = ""


@dataclass(frozen=True)
class SidingIR:
    id: str
    block: str
    end: str                          # the end of the bypass it watches
    placeholder: bool = True
    notes: str = ""


@dataclass(frozen=True)
class FoulIR:
    id: str
    turnout: str
    placeholder: bool = True
    notes: str = ""


@dataclass(frozen=True)
class Config:
    cw_reference: Tuple[str, str] = ("", "")          # (block, end): a CW train leaves that block by that end
    detectors: Mapping[str, Detector] = field(default_factory=dict)      # by block
    readers: Mapping[str, Reader] = field(default_factory=dict)          # by id
    pairs: Tuple[DirectionPair, ...] = ()
    reversing: FrozenSet[str] = frozenset()
    siding_ir: Tuple[SidingIR, ...] = ()
    foul_ir: Tuple[FoulIR, ...] = ()
    parking: str = ""                                  # "" = not defined (placeholder)
    parking_notes: str = ""
    bypass_speed_limit: int = 40
    bypass_limit_placeholder: bool = True
    stale_s: float = 5.0
    coast_s: float = 10.0
    pair_window_s: float = 10.0
    clear_holdoff_s: float = 1.0                       # a detector's CLEAR after OCCUPIED counts only once it has lasted this long

    def with_demo_detectors(self, sensors: Mapping[str, str], reader_block: str = "") -> "Config":
        """A copy for ``--demo`` only (made-up wiring): a commissioned detector on every block in
        ``sensors`` (block -> "csb1:<n>"), replacing the real ones, and one RFID reader placed in
        ``reader_block`` (none when "")."""
        detectors = {block: Detector(block, sensor, True, "", "DEMO wiring") for block, sensor in sensors.items()}
        readers = dict(self.readers)
        if reader_block:
            readers = {"DEMO-RFID": Reader("DEMO-RFID", reader_block, "DEMO wiring")}
        return replace(self, detectors=detectors, readers=readers, pairs=())


_TOP = {"schema_version", "direction", "timing", "detectors", "rfid_readers", "direction_pairs",
        "reversing_sections", "foul_ir", "siding_ir", "parking", "bypass"}


def _text(raw, key: str, where: str, default: Optional[str] = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str):
        raise OccupancyConfigError(f"{where}: {key} must be text")
    return value


def _flag(raw, key: str, where: str, default: bool = False) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise OccupancyConfigError(f"{where}: {key} must be true or false")
    return value


def _seconds(raw, key: str, where: str, default: float) -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise OccupancyConfigError(f"{where}: {key} must be a number of seconds above 0")
    return float(value)


def _holdoff(raw, key: str, where: str, default: float) -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise OccupancyConfigError(f"{where}: {key} must be a number of seconds, 0 or more")
    return float(value)


def parse_config(data: Mapping, blocks: Optional[Sequence[str]] = None,
                 turnouts: Optional[Sequence[str]] = None) -> Config:
    """Validate occupancy.toml's contents. ``blocks`` / ``turnouts``: the layout's names, to check
    against (None: not checked)."""
    if not isinstance(data, Mapping):
        raise OccupancyConfigError("occupancy.toml must be a table")
    unknown = set(data) - _TOP
    if unknown:
        raise OccupancyConfigError(f"occupancy.toml: unknown keys {sorted(unknown)}")
    if data.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
        raise OccupancyConfigError(f"occupancy.toml: schema_version must be {SCHEMA_VERSION}")
    known = set(blocks) if blocks is not None else None

    def block_name(value, where: str, allow_empty: bool = False) -> str:
        if not isinstance(value, str):
            raise OccupancyConfigError(f"{where}: block must be text")
        if value == "" and allow_empty:
            return value
        if known is not None and value not in known:
            raise OccupancyConfigError(f"{where}: {value!r} is not a block of this layout")
        return value

    reference = _text(data.get("direction", {}), "cw_reference", "[direction]", "")
    if reference.count(".") != 1 or reference.split(".")[1] not in sig.BLOCK_ENDS:
        raise OccupancyConfigError("[direction] cw_reference must be BLOCK.A or BLOCK.B")
    ref_block, ref_end = reference.split(".")
    block_name(ref_block, "[direction] cw_reference")
    timing = data.get("timing", {})
    detectors: Dict[str, Detector] = {}
    for i, raw in enumerate(data.get("detectors", []), start=1):
        where = f"detectors #{i}"
        block = block_name(raw.get("block"), where)
        sensor = _text(raw, "sensor", where)
        if sensor.split(":", 1)[0] not in ("mega", "csb1") or ":" not in sensor:
            raise OccupancyConfigError(f"{where}: sensor must be mega:<channel> or csb1:<number>")
        if block in detectors:
            raise OccupancyConfigError(f"{where}: {block} already has a detector")
        detectors[block] = Detector(block, sensor, _flag(raw, "commissioned", where), _text(raw, "date", where, ""),
                                    _text(raw, "notes", where, ""), _flag(raw, "repeats", where))
    readers: Dict[str, Reader] = {}
    for i, raw in enumerate(data.get("rfid_readers", []), start=1):
        where = f"rfid_readers #{i}"
        ident = _text(raw, "id", where)
        placeholder = _flag(raw, "placeholder", where)
        if ident in readers:
            raise OccupancyConfigError(f"{where}: reader {ident} is listed twice")
        readers[ident] = Reader(ident, block_name(raw.get("block", ""), where, placeholder),
                                _text(raw, "position", where, ""), placeholder, _text(raw, "notes", where, ""))
    reversing = data.get("reversing_sections", [])
    if not isinstance(reversing, list):
        raise OccupancyConfigError("reversing_sections must be a list of blocks")
    reversing_set = frozenset(block_name(b, "reversing_sections") for b in reversing)
    pairs: List[DirectionPair] = []
    for i, raw in enumerate(data.get("direction_pairs", []), start=1):
        where = f"direction_pairs #{i}"
        placeholder = _flag(raw, "placeholder", where)
        pair = DirectionPair(_text(raw, "id", where), block_name(raw.get("block", ""), where, placeholder),
                             _text(raw, "first", where), _text(raw, "second", where), _text(raw, "cw_first", where),
                             placeholder, _text(raw, "notes", where, ""))
        if pair.first == pair.second or pair.cw_first not in (pair.first, pair.second):
            raise OccupancyConfigError(f"{where}: needs two different readers, and cw_first must be one of them")
        for reader in (pair.first, pair.second):
            if reader not in readers:
                raise OccupancyConfigError(f"{where}: reader {reader} is not in [[rfid_readers]]")
            if not placeholder and readers[reader].block != pair.block:
                raise OccupancyConfigError(f"{where}: reader {reader} is not in {pair.block}")
        if pair.block in reversing_set:
            raise OccupancyConfigError(f"{where}: a direction pair cannot be in a reversing section")
        pairs.append(pair)
    foul: List[FoulIR] = []
    for i, raw in enumerate(data.get("foul_ir", []), start=1):
        where = f"foul_ir #{i}"
        turnout = _text(raw, "turnout", where)
        if turnouts is not None and turnout not in turnouts:
            raise OccupancyConfigError(f"{where}: {turnout!r} is not a turnout of this layout")
        foul.append(FoulIR(_text(raw, "id", where), turnout, _flag(raw, "placeholder", where, True),
                           _text(raw, "notes", where, "")))
    siding: List[SidingIR] = []
    for i, raw in enumerate(data.get("siding_ir", []), start=1):
        where = f"siding_ir #{i}"
        end = _text(raw, "end", where)
        if end not in sig.BLOCK_ENDS:
            raise OccupancyConfigError(f"{where}: end must be A or B")
        siding.append(SidingIR(_text(raw, "id", where), block_name(raw.get("block"), where), end,
                               _flag(raw, "placeholder", where, True), _text(raw, "notes", where, "")))
    parking = data.get("parking", {})
    bypass = data.get("bypass", {})
    limit = bypass.get("speed_limit", 40)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 126:
        raise OccupancyConfigError("[bypass] speed_limit must be a DCC speed step from 1 to 126")
    return Config(
        cw_reference=(ref_block, ref_end), detectors=detectors, readers=readers, pairs=tuple(pairs),
        reversing=reversing_set, siding_ir=tuple(siding), foul_ir=tuple(foul),
        parking=block_name(parking.get("block", ""), "[parking]", True), parking_notes=_text(parking, "notes", "[parking]", ""),
        bypass_speed_limit=limit, bypass_limit_placeholder=_flag(bypass, "placeholder", "[bypass]", True),
        stale_s=_seconds(timing, "stale_s", "[timing]", 5.0), coast_s=_seconds(timing, "coast_s", "[timing]", 10.0),
        pair_window_s=_seconds(timing, "pair_window_s", "[timing]", 10.0),
        clear_holdoff_s=_holdoff(timing, "clear_holdoff_s", "[timing]", 1.0))


def load_config(path, blocks: Optional[Sequence[str]] = None, turnouts: Optional[Sequence[str]] = None) -> Config:
    """Read and check <layout>/occupancy.toml."""
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise OccupancyConfigError(f"cannot read {pathlib.Path(path).name}: {exc}") from exc
    return parse_config(data, blocks, turnouts)


# -- the track, oriented ----------------------------------------------------------------------

class Topo:
    """The track (link_signals.Track) with each block's CW end worked out from ``cw_reference``."""

    def __init__(self, track: sig.Track, config: Config) -> None:
        self.track = track
        self.config = config
        self.blocks = tuple(track.blocks)
        self.reversing = frozenset(config.reversing)
        self._next_cache: Dict[Tuple[str, str, Tuple[Tuple[str, Optional[str]], ...]], List[Tuple[str, str]]] = {}
        self.cw_end: Dict[str, str] = self._orient()

    def next(self, block: str, leaving: str, turnouts: Mapping[str, Optional[str]]) -> List[Tuple[str, str]]:
        """(next block, the end it is entered by) for a train leaving ``block`` by ``leaving``. A facing
        turnout in a known position passes that leg only, an unknown one both; a trailing turnout
        always passes (the train may run through it)."""
        key = (block, leaving, tuple(sorted(turnouts.items())))
        cached = self._next_cache.get(key)
        if cached is not None:
            return cached
        out: List[Tuple[str, str]] = []

        def walk(port: sig.Port, seen: FrozenSet[sig.Port]) -> None:
            peer = self.track.peers.get(port)
            if peer is None:
                return
            if peer.owner in self.blocks:
                if (peer.owner, peer.side) not in out:
                    out.append((peer.owner, peer.side))
                return
            if peer in seen:
                return
            seen = seen | {peer}
            if peer.side == "trunk":
                state = turnouts.get(peer.owner)
                legs = [state] if state in (STRAIGHT, DIVERGING) else [STRAIGHT, DIVERGING]
                for leg in legs:
                    walk(sig.Port(peer.owner, leg), seen)
            else:
                walk(sig.Port(peer.owner, "trunk"), seen)

        walk(sig.Port(block, leaving), frozenset())
        self._next_cache[key] = out
        return out

    def _orient(self) -> Dict[str, str]:
        block, end = self.config.cw_reference
        if not block:
            return {}
        if block not in self.blocks:
            raise OccupancyConfigError(f"cw_reference {block!r} is not a block of this track")
        if block in self.reversing:
            raise OccupancyConfigError("cw_reference cannot be a reversing section")
        cw: Dict[str, str] = {block: end}
        todo = [block]
        while todo:
            here = todo.pop()
            for leaving, going_cw in ((cw[here], True), (_other(cw[here]), False)):
                for nxt, entered in self.next(here, leaving, {}):
                    if nxt in self.reversing:
                        continue
                    want = _other(entered) if going_cw else entered
                    if nxt in cw:
                        if cw[nxt] != want:
                            raise OccupancyConfigError(
                                f"the track cannot be given one CW direction at {nxt}: mark a reversing section "
                                f"in occupancy.toml (reversing_sections)")
                        continue
                    cw[nxt] = want
                    todo.append(nxt)
        return cw

    def direction(self, block: str, leaving: str) -> Optional[str]:
        """CW or CCW for a train leaving ``block`` by ``leaving``; None in a reversing section."""
        end = self.cw_end.get(block)
        if end is None:
            return None
        return CW if leaving == end else CCW

    def leaving_for(self, block: str, direction: Optional[str]) -> Optional[str]:
        end = self.cw_end.get(block)
        if end is None or direction not in (CW, CCW):
            return None
        return end if direction == CW else _other(end)

    def neighbours(self, block: str) -> Set[str]:
        return {n for end in sig.BLOCK_ENDS for n, _ in self.next(block, end, {})}


# -- routes -----------------------------------------------------------------------------------

def route_paths(topo: Topo, start: str, finish: str, turnouts: Optional[Mapping[str, Optional[str]]] = None
                ) -> List[Tuple[str, ...]]:
    """Every way from ``start`` to ``finish`` without passing a block twice, in either direction round
    the loop (blocks in order, start first). ``turnouts``: known positions to keep to (default: any)."""
    turnouts = turnouts or {}
    out: List[Tuple[str, ...]] = []

    def go(block: str, leaving: str, path: Tuple[str, ...]) -> None:
        for nxt, entered in topo.next(block, leaving, turnouts):
            if nxt == finish:
                if path + (nxt,) not in out:
                    out.append(path + (nxt,))
            elif nxt not in path:
                go(nxt, _other(entered), path + (nxt,))

    for end in sig.BLOCK_ENDS:
        go(start, end, (start,))
    return out


def route_blocks(topo: Topo, start: str, finish: str, via: Sequence[str] = (),
                 turnouts: Optional[Mapping[str, Optional[str]]] = None) -> FrozenSet[str]:
    """The blocks a route from ``start`` to ``finish`` (through every block in ``via``) may use, in
    either direction round the loop. Pass the result as ``TrainIn.route``."""
    found: Set[str] = set()
    for path in route_paths(topo, start, finish, turnouts):
        if all(v in path for v in via):
            found |= set(path)
    return frozenset(found)


# -- inputs, state and report -----------------------------------------------------------------

@dataclass(frozen=True)
class DetectorReading:
    block: str
    occupied: bool
    ts: float


@dataclass(frozen=True)
class RfidRead:
    reader: str
    cab: int
    ts: float


@dataclass(frozen=True)
class TrainIn:
    """A loco KITT knows of now (the CSB1 reported it or was told about it)."""

    cab: int
    speed: Optional[int] = None               # last DCC speed step; None = not known (may be moving)
    forward: Optional[bool] = None            # last DCC direction bit; None = not known
    route: Optional[FrozenSet[str]] = None    # blocks its assigned route may use; None = no route
    facing: Optional[str] = None              # CW / CCW for DCC forward, if learned elsewhere


@dataclass(frozen=True)
class Inputs:
    detectors: Tuple[DetectorReading, ...] = ()       # new readings since the last update, any order
    rfid: Tuple[RfidRead, ...] = ()
    turnouts: Mapping[str, Optional[str]] = field(default_factory=dict)   # turnout -> STRAIGHT / DIVERGING / None
    trains: Tuple[TrainIn, ...] = ()
    resets: Tuple[str, ...] = ()                     # blocks whose readings are void (CSB1 restart)


# A possible head position: (block, the end it is heading for, facing flipped since learned,
# loop direction when it entered the reversing section it is in, direction unsure after a reversing section)
Pos = Tuple[str, str, bool, Optional[str], bool]


@dataclass
class TrainState:
    key: str                                   # "6313", or "?1" for an unidentified train
    cab: Optional[int]
    states: FrozenSet[Pos] = frozenset()       # where its head may be, and heading which way
    anchor: Optional[str] = None               # the block a sensor (or an admin) puts it in now
    anchor_how: str = ""
    tail: Tuple[FrozenSet[str], ...] = ()      # blocks its tail may still be in, oldest first
    facing: Optional[str] = None               # CW / CCW that DCC forward moves it; None = not known
    facing_how: str = ""
    forward: Optional[bool] = None
    speed: Optional[int] = None
    moving_ts: Optional[float] = None          # last time it was known to have a speed above 0
    route: Optional[FrozenSet[str]] = None
    how: str = ""

    @property
    def ghost(self) -> bool:
        return self.cab is None

    @property
    def label(self) -> str:
        return "an unidentified train (" + self.key + ")" if self.ghost else self.key

    def footprint(self) -> Set[str]:
        out = {p[0] for p in self.states}
        if self.anchor:
            out.add(self.anchor)
        for segment in self.tail:
            out |= set(segment)
        return out

    @property
    def lost(self) -> bool:
        return not self.states and self.anchor is None


@dataclass(frozen=True)
class Halt:
    serial: int                                # grows each time a reason is added (an override covers one serial)
    reasons: Tuple[str, ...]
    blocks: Tuple[str, ...]
    since: float

    @property
    def text(self) -> str:
        return halt_text(self.reasons)


def halt_text(reasons: Sequence[str]) -> str:
    """The red-banner text for a halt."""
    return ("HALT: " + " ".join(r.rstrip(".") + "." for r in reasons) + f" Would stop every loco ({HALT_COMMAND}); "
            "track power stays on. An admin must acknowledge it in admin mode to clear it.")


@dataclass
class EngineState:
    trains: Dict[str, TrainState] = field(default_factory=dict)
    readings: Dict[str, Tuple[bool, float]] = field(default_factory=dict)    # block -> (occupied, ts)
    baseline: Dict[str, str] = field(default_factory=dict)                   # block -> why it is known clear
    halt: Optional[Halt] = None
    serial: int = 0
    ghosts: int = 0
    rfid_seen: Dict[Tuple[str, int], float] = field(default_factory=dict)
    pending_clear: Dict[str, float] = field(default_factory=dict)            # block -> when it first read clear (hold-off)


@dataclass(frozen=True)
class BlockReport:
    block: str
    state: str                       # OCCUPIED / CLEAR / UNKNOWN
    source: str                      # SENSOR / LOGIC / SENSOR+LOGIC / UNKNOWN
    reason: str
    trains: Tuple[str, ...] = ()     # train keys that may be here

    @property
    def tag(self) -> str:
        return TAGS[self.source]


@dataclass(frozen=True)
class TrainReport:
    key: str
    cab: Optional[int]
    where: str                       # BLOCK, SPAN or UNKNOWN
    block: Optional[str]             # the one block a sensor puts it in (part of it, when it may extend)
    span: Tuple[str, ...]            # every block it may be in (just ``block`` when that is all)
    direction: Optional[str]         # CW / CCW / None (not known)
    facing: Optional[str]
    how: str


@dataclass(frozen=True)
class Report:
    blocks: Mapping[str, BlockReport]
    trains: Mapping[str, TrainReport]
    warnings: Tuple[str, ...]
    halt: Optional[Halt]
    ts: float

    def state(self, block: str) -> str:
        found = self.blocks.get(block)
        return found.state if found else UNKNOWN

    def unknown_blocks(self) -> List[str]:
        return [b for b, r in self.blocks.items() if r.state == UNKNOWN]

    def signal_states(self) -> Dict[str, str]:
        """block -> link_signals CLEAR / OCCUPIED / UNKNOWN, for right_of_way and the signals."""
        words = {OCCUPIED: sig.OCCUPIED, CLEAR: sig.CLEAR}
        return {b: words.get(r.state, sig.UNKNOWN) for b, r in self.blocks.items()}


def unknown_line(report: Report) -> str:
    """"Occupancy unknown in N blocks: ...", or "" when every block is known."""
    blocks = report.unknown_blocks()
    if not blocks:
        return ""
    return f"Occupancy unknown in {len(blocks)} block{'s' if len(blocks) != 1 else ''}: {', '.join(blocks)}"


# -- the engine -------------------------------------------------------------------------------

class _Engine:
    def __init__(self, topo: Topo, state: EngineState, inputs: Inputs, now: float) -> None:
        self.t = topo
        self.c = topo.config
        self.s = copy.deepcopy(state)
        self.now = now
        self.clock = now                  # the time freshness is judged at: an event's own time while it is applied
        self.turnouts = {k: v for k, v in inputs.turnouts.items() if v in (STRAIGHT, DIVERGING)}
        self.notes: List[str] = []
        self.reversed: Set[str] = set()   # trains whose DCC direction bit changed in this update

    # detectors
    def detector(self, block: str) -> Optional[Detector]:
        return self.c.detectors.get(block)

    def fresh(self, block: str, at: Optional[float] = None) -> bool:
        reading = self.s.readings.get(block)
        det = self.detector(block)
        if reading is None or det is None:
            return False
        return not det.repeats or (self.clock if at is None else at) - reading[1] <= self.c.stale_s

    def trusted(self, block: str) -> bool:
        det = self.detector(block)
        return det is not None and det.commissioned and self.fresh(block)

    def reads_occupied(self, block: str) -> bool:
        """Its detector (commissioned or not) last read occupied and the reading is not stale."""
        return self.fresh(block) and self.s.readings[block][0]

    def trusted_clear(self, block: str) -> bool:
        return self.trusted(block) and not self.s.readings[block][0]

    # movement
    def movable(self, tr: TrainState, at: Optional[float] = None) -> bool:
        at = self.now if at is None else at
        if tr.ghost:
            return any(self.movable(o, at) for o in self.s.trains.values() if not o.ghost and o.lost)
        if tr.speed is None or tr.speed > 0:
            return True
        return tr.moving_ts is not None and at - tr.moving_ts <= self.c.coast_s

    def step(self, pos: Pos) -> List[Tuple[Pos, str]]:
        block, leaving, flip, carried, unsure = pos
        out: List[Tuple[Pos, str]] = []
        for nxt, entered in self.t.next(block, leaving, self.turnouts):
            nl = _other(entered)
            f, c, u = flip, carried, unsure
            if block not in self.t.reversing and nxt in self.t.reversing:
                c = self.t.direction(block, leaving)
            elif block in self.t.reversing and nxt not in self.t.reversing:
                now_dir = self.t.direction(nxt, nl)
                if c is None or now_dir is None:
                    u = True
                elif now_dir != c:
                    f = not f
                if not (self.detector(nxt) and self.detector(nxt).commissioned):
                    u = True          # no commissioned detector at the section's exit: direction unknown
                c = None
            out.append(((nxt, nl, f, c, u), entered))
        return out

    def closure(self, seeds: Iterable[Pos]) -> Set[Pos]:
        """Every position reachable from ``seeds`` without entering a block whose trusted detector reads
        clear (entering it would show). A block whose detector already reads OCCUPIED (another train is
        there) can be entered unseen, so positions flow into it and on through it. A seed in a trusted
        block that reads clear is kept but not expanded (it is only a bridge to that detector's next
        report)."""
        out: Set[Pos] = set(seeds)
        todo = [p for p in out if not self.trusted_clear(p[0])]
        while todo:
            pos = todo.pop()
            for nxt, _ in self.step(pos):
                if self.trusted_clear(nxt[0]) or nxt in out:
                    continue
                out.add(nxt)
                todo.append(nxt)
        return out

    def both_ways(self, tr: TrainState, positions: Iterable[Pos]) -> Set[Pos]:
        """``positions``, plus the same turned round when the train may have reversed without KITT
        seeing it: its DCC direction is not reported (or it is an unidentified train)."""
        out = set(positions)
        if tr.forward is None:
            out |= {(b, _other(l), f, opposite(c), u) for b, l, f, c, u in out}
        return out

    def advance(self, tr: TrainState) -> None:
        if tr.states and self.movable(tr):
            tr.states = frozenset(self.closure(self.both_ways(tr, tr.states)))

    def leads_to(self, pos: Pos, block: str) -> bool:
        """Whether a head at ``pos`` can reach ``block`` without passing a trusted detector that reads
        clear: blocks on the way may still hold the train's tail once its head is in ``block``."""
        seen = {pos}
        todo = [pos]
        while todo:
            here = todo.pop()
            if here[0] == block:
                return True
            for nxt, _ in self.step(here):
                if nxt[0] == block:
                    return True
                if nxt in seen or self.trusted_clear(nxt[0]):
                    continue
                seen.add(nxt)
                todo.append(nxt)
        return False

    def reverse(self, tr: TrainState) -> None:
        """The DCC direction bit changed: the train now runs the other way. Its old rear end leads now,
        and that end may be anywhere along its body (its anchor block and its tail), so the body's
        blocks become head positions too, heading either way."""
        states = {(b, _other(l), f, opposite(c), u) for b, l, f, c, u in tr.states}
        body = {b for seg in tr.tail for b in seg} | ({tr.anchor} if tr.anchor else set())
        states |= {(b, end, False, None, False) for b in body for end in sig.BLOCK_ENDS}
        tr.states = frozenset(states)

    def seeds(self, tr: TrainState, block: str) -> FrozenSet[Pos]:
        """Positions for a train known to be in ``block`` now: one heading when its direction is known
        (facing and DCC direction), else both."""
        direction = None
        if tr.facing in (CW, CCW) and tr.forward is not None:
            direction = tr.facing if tr.forward else opposite(tr.facing)
        leaving = self.t.leaving_for(block, direction)
        ends = [leaving] if leaving else list(sig.BLOCK_ENDS)
        return frozenset((block, end, False, None, False) for end in ends)

    def reach(self, tr: TrainState, block: str, any_direction: bool = False) -> Set[Pos]:
        """The positions in ``block`` the train's head can be in next (or is already in)."""
        states = set(tr.states)
        if any_direction:
            states |= {(b, _other(l), f, opposite(c), u) for b, l, f, c, u in tr.states}
        out = {p for p in states if p[0] == block}
        for pos in states:
            out |= {nxt for nxt, _ in self.step(pos) if nxt[0] == block}
        return out

    def reach_now(self, tr: TrainState, block: str) -> Set[Pos]:
        """``reach``, for a reading applied in this update. A train whose DCC direction bit changed in this
        update may have reached ``block`` before it turned round (the readings and the direction bit
        arrive together, without the order between them), so both of its directions count, and in
        ``block`` it may head either way."""
        if tr.key not in self.reversed:
            return self.reach(tr, block)
        found = self.reach(tr, block, True)
        return found | {(b, _other(l), f, opposite(c), u) for b, l, f, c, u in found}

    # halts
    def halt(self, reason: str, blocks: Sequence[str], at: float) -> None:
        self.s.serial += 1
        old = self.s.halt
        if old is None:
            self.s.halt = Halt(self.s.serial, (reason,), tuple(sorted(set(blocks))), at)
        elif reason not in old.reasons:
            self.s.halt = Halt(self.s.serial, old.reasons + (reason,), tuple(sorted(set(old.blocks) | set(blocks))),
                               old.since)

    def ghost(self, block: str, how: str) -> TrainState:
        self.s.ghosts += 1
        key = f"?{self.s.ghosts}"
        tr = TrainState(key, None, anchor=block, anchor_how="detector", how=how)
        tr.states = self.seeds(tr, block)
        self.s.trains[key] = tr
        return tr

    # placing a train
    def anchor(self, tr: TrainState, block: str, positions: Set[Pos], how: str) -> None:
        flips = {p[2] for p in positions}
        unsure = any(p[4] for p in positions)
        if tr.facing is not None and (unsure or len(flips) != 1):
            tr.facing, tr.facing_how = None, "unknown: it may have passed a reversing section with no detector at its exit"
            self.notes.append(f"{tr.label}: direction not known any more (reversing section)")
        elif tr.facing is not None and flips == {True}:
            tr.facing = opposite(tr.facing)
            tr.facing_how = "flipped by a reversing section"
        old_anchor = tr.anchor
        tail = list(tr.tail)
        if old_anchor and old_anchor != block and not self.trusted_clear(old_anchor):
            tail.append(frozenset({old_anchor}))      # nothing shows its rear has left that block
        between = frozenset(p[0] for p in tr.states if p[0] not in (block, old_anchor) and self.leads_to(p, block))
        if between:
            tail.append(between)
        tr.tail = tuple(tail)
        tr.states = frozenset((p[0], p[1], False, None, False) for p in positions) or self.seeds(tr, block)
        tr.anchor, tr.anchor_how, tr.how = block, how, how

    def left(self, block: str) -> None:
        """``block``'s detector reads clear after occupied. A train that is (or may be) in it has moved on:
        it is somewhere beyond, up to the next detector. An anchored train has left it entirely, so its
        tail has too. A clear from a detector that is not trusted proves nothing: the train may still be
        there, but it may also have moved on."""
        trusted = self.trusted(block)
        for tr in self.s.trains.values():
            anchored = tr.anchor == block
            seeds = {p for p in tr.states if p[0] == block}
            if anchored and not seeds:
                seeds = set(self.seeds(tr, block))
            if not anchored:
                if trusted:             # its tail is not in this block; the rest of its tail may still be
                    tr.tail = tuple(seg - {block} for seg in tr.tail if seg - {block})
                if not seeds:
                    continue
            moved: Set[Pos] = set()
            for pos in self.both_ways(tr, seeds):
                for nxt, _ in self.step(pos):
                    moved.add(nxt)
            moved = self.closure(moved)
            if trusted:
                tr.states = frozenset(p for p in (set(tr.states) - seeds) | moved if p[0] != block)
            else:
                tr.states = frozenset(set(tr.states) | moved)
            if anchored:
                tr.anchor = None
                if trusted:             # wholly past it: its tail has gone, except where a detector still
                    tr.tail = tuple(seg for seg in tr.tail if any(self.reads_occupied(b) for b in seg))
                tr.how = f"left {block}: somewhere up to the next detector"
            if not tr.states and not tr.anchor:
                tr.how = f"left {block}, and no track leads on: location not known"
                self.notes.append(f"{tr.label} left {block} but no track leads on from there")

    def occupied(self, block: str, at: float, initial: bool) -> None:
        """``block``'s detector reads occupied after clear (``initial``: its first reading)."""
        trains = list(self.s.trains.values())
        if any(tr.anchor == block for tr in trains):
            return
        det = self.detector(block)
        proven = det is not None and det.commissioned
        note = "" if proven else " (detector not commissioned)"
        cands = [tr for tr in trains if (tr.states and (self.movable(tr, at) or any(p[0] == block for p in tr.states))
                                         and self.reach_now(tr, block))]
        if initial:                        # its first report: not a change, so never a halt
            if cands:
                names = ", ".join(tr.label for tr in cands)
                self.notes.append(f"{block}: first report says occupied; it may be {names}")
                for tr in cands:
                    tr.states = frozenset(set(tr.states) | self.reach_now(tr, block))
            else:
                self.ghost(block, f"in {block} when its detector first reported: not identified")
            return
        on_route = [tr for tr in cands if tr.route is None or block in tr.route]
        if cands and not on_route:
            names = ", ".join(tr.label for tr in cands)
            self.halt(f"{block} reports a train{note}; only {names} can be there, and its route does not use "
                      f"{block}", [block], at)
            if len(cands) == 1 and proven:
                self.anchor(cands[0], block, self.reach_now(cands[0], block), "detector (off its route)")
            elif len(cands) == 1:               # not proven to sit in this block: only widen
                cands[0].states = frozenset(set(cands[0].states) | self.reach_now(cands[0], block))
            else:
                self.ghost(block, f"in {block}: off-route detection, not identified")
            return
        lost = [tr for tr in trains if not tr.ghost and tr.lost and self.movable(tr, at)]
        if len(on_route) == 1 and not lost and proven:
            tr = on_route[0]                    # the only train that can be there: it is
            self.anchor(tr, block, self.reach_now(tr, block), "detector")
            return
        if len(on_route) == 1 and not lost:     # a detector not commissioned may not sit in this block: only widen
            tr = on_route[0]
            self.notes.append(f"{block}: {tr.label} may be there (detector not commissioned, so it is not pinned "
                              f"there)")
            tr.states = frozenset(set(tr.states) | self.reach_now(tr, block))
            return
        if len(on_route) == 1:                  # it, or a train KITT has lost: never pick one
            tr = on_route[0]
            names = ", ".join(t.label for t in lost)
            self.notes.append(f"{block}: a train is there: {tr.label}, or {names} (KITT does not know where); "
                              f"KITT cannot tell which")
            tr.states = frozenset(set(tr.states) | self.reach_now(tr, block))
            return
        if len(on_route) > 1:
            names = ", ".join(tr.label for tr in on_route)
            self.notes.append(f"{block}: a train is there, one of {names}; KITT cannot tell which")
            for tr in on_route:
                tr.states = frozenset(set(tr.states) | self.reach_now(tr, block))
            return
        ghosts = [tr for tr in trains if tr.ghost and not tr.lost]
        if lost and len(ghosts) + 1 <= len(lost):
            names = ", ".join(tr.label for tr in lost)
            self.ghost(block, f"in {block}: a train KITT has lost ({names}) may be this one")
            return
        # A train whose DCC direction is reported can turn round only by that bit changing (trains_in sees
        # it), so reaching ``block`` only backwards means it ran against its known direction.
        wrong_way = [tr for tr in trains if tr.states and tr.forward is not None and self.movable(tr, at)
                     and self.reach(tr, block, True)
                     and (tr.facing is not None or len({self.t.direction(p[0], p[1]) for p in tr.states} - {None}) == 1)]
        if wrong_way:
            names = ", ".join(tr.label for tr in wrong_way)
            self.halt(f"{block} reports a train{note}; only {names} could be there, by running against its known "
                      f"direction", [block], at)
            self.ghost(block, f"in {block}: direction mismatch, not identified")
            return
        self.halt(f"{block} reports a train{note}, and no train KITT tracks can be there", [block], at)
        self.ghost(block, f"in {block}: no tracked train can be there")

    def rfid(self, read: RfidRead) -> None:
        reader = self.c.readers.get(read.reader)
        if reader is None or not reader.block:
            self.notes.append(f"RFID read of {read.cab} on reader {read.reader}, which is not placed: not used")
            return
        block = reader.block
        key = str(read.cab)
        tr = self.s.trains.get(key)
        if tr is None:
            tr = TrainState(key, read.cab)
            self.s.trains[key] = tr
        how = f"RFID reader {read.reader} in {block}"
        if tr.lost:
            ghosts = [g for g in self.s.trains.values() if g.ghost and (g.anchor == block or self.reach(g, block))]
            if len(ghosts) == 1:
                g = ghosts[0]
                tr.states, tr.anchor, tr.tail = g.states, g.anchor, g.tail
                del self.s.trains[g.key]
                self.anchor(tr, block, self.reach(tr, block) or set(self.seeds(tr, block)), how)
            else:
                tr.states, tr.anchor, tr.tail = self.seeds(tr, block), block, ()
                tr.anchor_how = tr.how = how
        else:
            positions = self.reach_now(tr, block)
            if not positions and tr.anchor != block:
                # KITT cannot tell which is right (a duplicate tag, a reader in the wrong block, or a train
                # it lost track of), so it keeps every place it had the train and adds this one.
                before = sorted(tr.footprint())
                if self.reach(tr, block, True) and tr.facing is not None:
                    self.halt(f"{key} was read by {read.reader} in {block}, which it can reach only by running against "
                              f"its known direction", [block] + before, read.ts)
                else:
                    where = tr.anchor or ", ".join(before)
                    self.halt(f"{key} was read by {read.reader} in {block}, but KITT has it in {where}: a train "
                              f"detected in two places", [block] + before, read.ts)
                tr.states = frozenset(set(tr.states) | set(self.seeds(tr, block)))
                tr.how = (f"{how}, but KITT also had it in {', '.join(before) or 'no block'}: it may be in "
                          f"either place (halted)")
            else:
                self.anchor(tr, block, positions or set(self.seeds(tr, block)), how)
        for other in self.s.trains.values():
            if other is not tr and not other.ghost and other.anchor == block:
                self.notes.append(f"{key} and {other.key} are both reported in {block}")
        self.s.rfid_seen[(read.reader, read.cab)] = read.ts
        self.direction_pair(read, tr)

    def direction_pair(self, read: RfidRead, tr: TrainState) -> None:
        for pair in self.c.pairs:
            if pair.placeholder or read.reader not in (pair.first, pair.second):
                continue
            partner = pair.second if read.reader == pair.first else pair.first
            before = self.s.rfid_seen.get((partner, read.cab))
            if before is None or not 0 <= read.ts - before <= self.c.pair_window_s:
                continue
            for r in (pair.first, pair.second):
                self.s.rfid_seen.pop((r, read.cab), None)
            seen = CW if partner == pair.cw_first else CCW
            expected = None
            if tr.facing in (CW, CCW) and tr.forward is not None:
                expected = tr.facing if tr.forward else opposite(tr.facing)
            if expected is not None and expected != seen:
                self.halt(f"direction pair {pair.id} read {tr.key} going {seen}, but KITT expected {expected}",
                          [pair.block], read.ts)
                tr.facing, tr.facing_how = None, f"unknown: direction pair {pair.id} disagreed"
                tr.states = self.seeds(tr, pair.block)
                return
            if tr.forward is not None:
                tr.facing = seen if tr.forward else opposite(seen)
                tr.facing_how = f"learned at direction pair {pair.id}"
            else:
                self.notes.append(f"{tr.key} passed {pair.id} going {seen}, but its DCC direction is not reported: "
                                  f"facing not learned")
            leaving = self.t.leaving_for(pair.block, seen)
            if leaving:
                tr.states = frozenset({(pair.block, leaving, False, None, False)})

    # inputs
    def trains_in(self, trains: Sequence[TrainIn]) -> None:
        for tin in trains:
            key = str(tin.cab)
            tr = self.s.trains.get(key)
            if tr is None:
                tr = TrainState(key, tin.cab, how="location not known: no sensor has identified it yet")
                self.s.trains[key] = tr
            if tin.facing in (CW, CCW) and tr.facing is None:
                tr.facing, tr.facing_how = tin.facing, "as given"
            if tin.forward is not None and tr.forward is not None and tin.forward != tr.forward:
                self.advance(tr)                       # it may have moved before it turned round
                self.reverse(tr)
                self.reversed.add(key)
            elif tin.forward is not None and tr.forward is None and tr.facing in (CW, CCW):
                direction = tr.facing if tin.forward else opposite(tr.facing)
                tr.states = frozenset((b, self.t.leaving_for(b, direction) or l, f, c, u) for b, l, f, c, u in tr.states)
            tr.forward = tin.forward if tin.forward is not None else tr.forward
            tr.speed = tin.speed
            if tin.speed is None or tin.speed > 0:
                tr.moving_ts = self.now
            tr.route = tin.route

    def clears_due(self, until: float) -> None:
        """Apply the CLEAR readings that have now lasted the hold-off (``clear_holdoff_s``), oldest first."""
        holdoff = self.c.clear_holdoff_s
        for block, since in sorted(self.s.pending_clear.items(), key=lambda kv: kv[1]):
            due = since + holdoff
            if due > until:
                continue
            del self.s.pending_clear[block]
            self.clock = min(due, self.now)
            for tr in self.s.trains.values():
                self.advance(tr)
            last = self.s.readings.get(block, (True, since))[1]
            self.s.readings[block] = (False, max(last, since))
            self.left(block)

    def reading(self, event: DetectorReading) -> None:
        block = event.block
        before = self.s.readings.get(block)
        if block in self.s.pending_clear:          # it read clear a moment ago, within the hold-off
            self.s.readings[block] = (True, event.ts)
            if event.occupied:
                del self.s.pending_clear[block]
                self.notes.append(f"{block}: its detector read clear for less than {self.c.clear_holdoff_s:g} s, then "
                                  f"occupied again: taken as a dropout")
            return
        if not event.occupied and before is not None and before[0] and self.c.clear_holdoff_s > 0:
            # Held as OCCUPIED until the CLEAR has lasted the hold-off: a dropout under a train (dirty wheels or
            # track) is not taken as the train leaving.
            self.s.pending_clear[block] = event.ts
            self.s.readings[block] = (True, event.ts)
            return
        self.s.readings[block] = (event.occupied, event.ts)
        if event.occupied and (before is None or not before[0]):
            self.occupied(block, event.ts, before is None)
        elif not event.occupied and before is not None and before[0]:
            self.left(block)

    def run(self, inputs: Inputs) -> Tuple[EngineState, Report]:
        self.trains_in(inputs.trains)
        for block in inputs.resets:
            self.s.readings.pop(block, None)
            self.s.pending_clear.pop(block, None)
        events: List[Tuple[float, int, object]] = [(r.ts, 0, r) for r in inputs.detectors]
        events += [(r.ts, 1, r) for r in inputs.rfid]
        for ts, _, event in sorted(events, key=lambda e: (e[0], e[1])):
            self.clears_due(ts)
            self.clock = min(ts, self.now)
            for tr in self.s.trains.values():
                self.advance(tr)
            if isinstance(event, DetectorReading):
                if event.block not in self.t.blocks or event.block not in self.c.detectors:
                    continue
                self.reading(event)
            else:
                self.rfid(event)
        self.clears_due(self.now)
        self.clock = self.now
        for tr in self.s.trains.values():
            self.advance(tr)
        if any(tr.lost and not tr.ghost and self.movable(tr) for tr in self.s.trains.values()):
            for block in list(self.s.baseline):
                if not self.trusted(block):
                    del self.s.baseline[block]
        for block in list(self.s.baseline):
            reading = self.s.readings.get(block)
            if reading is not None and reading[0]:
                del self.s.baseline[block]
        return self.s, self.report()

    # the report
    def report(self) -> Report:
        trains = list(self.s.trains.values())
        lost_moving = [tr for tr in trains if tr.lost and not tr.ghost and self.movable(tr)]
        blocks: Dict[str, BlockReport] = {}
        for block in self.t.blocks:
            here = tuple(sorted(tr.key for tr in trains if block in tr.footprint()))
            names = ", ".join(self.s.trains[k].label for k in here)
            det = self.detector(block)
            reading = self.s.readings.get(block)
            if det is not None and reading is not None and self.fresh(block):
                said = f"detector {det.sensor} reads {'occupied' if reading[0] else 'clear'}"
                if block in self.s.pending_clear:
                    said = (f"detector {det.sensor} reads clear for less than {self.c.clear_holdoff_s:g} s: held as "
                            f"occupied (a dropout is ignored)")
                if not det.commissioned:
                    said += " (not commissioned)"
                if reading[0]:
                    why = said + (f"; logic agrees: {names}" if here else "; no train identified here")
                    blocks[block] = BlockReport(block, OCCUPIED, SENSOR_LOGIC if here else SENSOR, why, here)
                elif here:
                    if det.commissioned:
                        blocks[block] = BlockReport(block, UNKNOWN, UNKNOWN, f"{said}, but logic says {names} may "
                                                    f"be here: check it by eye", here)
                    else:
                        blocks[block] = BlockReport(block, OCCUPIED, LOGIC, f"{names} may be here; {said}", here)
                elif not det.commissioned:
                    blocks[block] = BlockReport(block, UNKNOWN, UNKNOWN, f"{said}: a CLEAR from a detector that is "
                                                "not commissioned is not trusted")
                else:
                    blocks[block] = BlockReport(block, CLEAR, SENSOR, said)
                continue
            if here:
                blocks[block] = BlockReport(block, OCCUPIED, LOGIC, f"{names} may be here (between detectors)", here)
            elif det is not None:
                why = (f"detector {det.sensor}: no reading yet" if reading is None
                       else f"detector {det.sensor}: no reading for {self.now - reading[1]:.0f} s (stale)")
                blocks[block] = BlockReport(block, UNKNOWN, UNKNOWN, why)
            elif block in self.s.baseline and not lost_moving:
                blocks[block] = BlockReport(block, CLEAR, LOGIC, self.s.baseline[block])
            else:
                why = "no detector, and not proven clear"
                if lost_moving:
                    why += f" ({', '.join(tr.key for tr in lost_moving)} may be moving and KITT does not know where)"
                blocks[block] = BlockReport(block, UNKNOWN, UNKNOWN, why)
        reports: Dict[str, TrainReport] = {}
        for tr in trains:
            span = tuple(b for b in self.t.blocks if b in tr.footprint())
            if not span:
                where, block = UNKNOWN, None
            elif len(span) == 1:
                where, block = BLOCK, span[0]
            else:
                where, block = SPAN, tr.anchor
            dirs = {self.t.direction(p[0], p[1]) for p in tr.states}
            direction = dirs.pop() if len(dirs) == 1 else None
            how = tr.how or ("location not known" if not span else "")
            reports[tr.key] = TrainReport(tr.key, tr.cab, where, block, span, direction, tr.facing, how)
        warnings: List[str] = []
        line = unknown_line(Report(blocks, {}, (), None, self.now))
        if line:
            warnings.append(line + ". Driving by hand there is allowed with care; nothing automatic may use them.")
        for tr in trains:
            if tr.lost and not tr.ghost:
                warnings.append(f"KITT does not know where {tr.key} is")
            elif tr.ghost:
                warnings.append(f"{tr.label}: {tr.how}")
        for det in self.c.detectors.values():
            if not det.commissioned:
                warnings.append(f"Detector {det.sensor} in {det.block} is not commissioned: its CLEAR is not trusted")
        for note in self.notes:
            if note not in warnings:
                warnings.append(note)
        return Report(blocks, reports, tuple(warnings), self.s.halt, self.now)


def update(topo: Topo, state: Optional[EngineState], inputs: Inputs, now: float) -> Tuple[EngineState, Report]:
    """One step: apply new readings and reads (in time order), the trains' speeds and directions and the
    turnouts, then say what every block and train is. ``state`` is not changed: the new one is returned."""
    return _Engine(topo, state or EngineState(), inputs, now).run(inputs)


def report(topo: Topo, state: EngineState, now: float, turnouts: Optional[Mapping[str, Optional[str]]] = None) -> Report:
    """The report for ``state`` as it is (nothing new applied)."""
    return _Engine(topo, state, Inputs(turnouts=turnouts or {}), now).report()


# -- admin and throttle-debug calls -----------------------------------------------------------

def _audit(action: str, by: str, now: float, **extra) -> Dict[str, object]:
    return {"action": action, "by": by, "ts": now, **extra}


def acknowledge_halt(state: EngineState, admin: bool, by: str, now: float, note: str = ""
                     ) -> Tuple[EngineState, bool, str, Optional[Dict[str, object]]]:
    """Clear the HALT latch. Only in KITT LINK's admin mode (``admin`` True). The blocks behind it stay
    OCCUPIED, tracked as unidentified trains, until their detectors read clear. Returns (new state, ok,
    message, audit record to write)."""
    if not admin:
        return state, False, "A halt can be acknowledged only in admin mode (admin in the Console).", None
    if state.halt is None:
        return state, False, "Nothing is halted.", None
    new = copy.deepcopy(state)
    halt = new.halt
    new.halt = None
    for block in halt.blocks:
        if not any(block in tr.footprint() for tr in new.trains.values()):
            new.ghosts += 1
            key = f"?{new.ghosts}"
            new.trains[key] = TrainState(key, None, frozenset((block, e, False, None, False) for e in sig.BLOCK_ENDS),
                                         block, "detector", how=f"in {block}: acknowledged by {by}, not identified")
    record = _audit("occupancy halt acknowledged", by, now, reasons=list(halt.reasons), blocks=list(halt.blocks),
                    note=note)
    return new, True, f"HALT acknowledged by {by}. {', '.join(halt.blocks)} stay occupied until they read clear.", record


@dataclass(frozen=True)
class Override:
    """Throttle debug drives on despite a halt (CONFIRM typed). Covers one halt serial only: a new
    reason halts again."""

    serial: int
    by: str
    ts: float


def override_halt(halt: Optional[Halt], throttle_debug: bool, confirm: str, by: str, now: float
                  ) -> Tuple[Optional[Override], str, Optional[Dict[str, object]]]:
    """(override or None, message, audit record). Only in throttle debug, and only with CONFIRM typed."""
    if halt is None:
        return None, "Nothing is halted.", None
    if not throttle_debug:
        return None, "A halt can be overridden only in throttle debug.", None
    if confirm.strip() != CONFIRM_WORD:
        return None, f"Type {CONFIRM_WORD} to override the halt for the locos driven here.", None
    record = _audit("occupancy halt overridden in throttle debug", by, now, reasons=list(halt.reasons),
                    blocks=list(halt.blocks), serial=halt.serial)
    return Override(halt.serial, by, now), (f"HALT overridden for the locos driven here. {', '.join(halt.blocks)} "
                                            f"stay treated as occupied; KITT stays halted until an admin "
                                            f"acknowledges it."), record


def override_active(override: Optional[Override], halt: Optional[Halt]) -> bool:
    return override is not None and halt is not None and override.serial == halt.serial


def confirm_clear(topo: Topo, state: EngineState, block: str, admin: bool, by: str, now: float
                  ) -> Tuple[EngineState, bool, str, Optional[Dict[str, object]]]:
    """An admin has checked by eye that ``block`` is empty: it may be CLEAR (LOGIC) from now on, while no
    train's span or tail covers it (a train that provably passed through leaves it CLEAR again), until a
    train KITT has lost may be moving or its detector reads occupied. Admin mode only; audited."""
    if not admin:
        return state, False, "Only in admin mode.", None
    if block not in topo.blocks:
        return state, False, f"{block} is not a block of this layout.", None
    here = [tr.key for tr in state.trains.values() if block in tr.footprint()]
    if here:
        return state, False, f"{', '.join(here)} may be in {block}: it cannot be confirmed clear.", None
    reading = state.readings.get(block)
    if reading is not None and reading[0]:
        return state, False, f"{block}'s detector reads occupied.", None
    new = copy.deepcopy(state)
    new.baseline[block] = f"checked clear by eye by {by}"
    return new, True, f"{block} confirmed clear by {by}.", _audit("block confirmed clear", by, now, block=block)


def place_train(topo: Topo, state: EngineState, cab: int, block: str, admin: bool, by: str, now: float,
                direction: Optional[str] = None) -> Tuple[EngineState, bool, str, Optional[Dict[str, object]]]:
    """An admin has checked by eye that loco ``cab`` is in ``block`` (heading ``direction``, CW / CCW, if
    known). Admin mode only; audited. Refused where a trusted detector reads clear. An unidentified train
    tracked in that block (and only one) is taken to be this loco."""
    if not admin:
        return state, False, "Only in admin mode.", None
    if block not in topo.blocks:
        return state, False, f"{block} is not a block of this layout.", None
    det = topo.config.detectors.get(block)
    reading = state.readings.get(block)
    if det is not None and det.commissioned and reading is not None and not reading[0]:
        return state, False, f"{block}'s detector reads clear: a train there would show.", None
    new = copy.deepcopy(state)
    ghosts = [g for g in new.trains.values() if g.ghost and g.anchor == block]
    if len(ghosts) == 1:                      # the unidentified train there is this one
        del new.trains[ghosts[0].key]
    tr = new.trains.get(str(cab)) or TrainState(str(cab), cab)
    new.trains[str(cab)] = tr
    leaving = topo.leaving_for(block, direction)
    ends = [leaving] if leaving else list(sig.BLOCK_ENDS)
    tr.states = frozenset((block, e, False, None, False) for e in ends)
    tr.anchor, tr.tail = block, ()
    tr.anchor_how = tr.how = f"placed in {block} by {by} (checked by eye)"
    return new, True, f"{cab} placed in {block}.", _audit("train placed", by, now, loco=cab, block=block,
                                                          direction=direction or "")


def drop_train(state: EngineState, key: str, admin: bool, by: str, now: float
               ) -> Tuple[EngineState, bool, str, Optional[Dict[str, object]]]:
    """An admin has checked by eye that the unidentified train ``key`` ("?2") is not on the track (a
    false detection, or a car lifted off). KITT stops tracking it. Admin mode only; audited. Refused while
    a detector in a block it may be in reads occupied: something is there."""
    if not admin:
        return state, False, "Only in admin mode.", None
    tr = state.trains.get(key)
    if tr is None or not tr.ghost:
        return state, False, f"{key} is not an unidentified train KITT tracks.", None
    busy = sorted(b for b in tr.footprint() if state.readings.get(b, (False, 0.0))[0])
    if busy:
        return state, False, f"{', '.join(busy)} still reads occupied: something is there.", None
    new = copy.deepcopy(state)
    del new.trains[key]
    return new, True, f"{key} is no longer tracked (checked by eye by {by}).", _audit(
        "unidentified train removed", by, now, train=key, blocks=sorted(tr.footprint()))


# -- what the throttle and automation may do --------------------------------------------------

def refuse_automatic(report: Optional[Report], blocks: Iterable[str]) -> str:
    """Why anything automatic (a scheduled run, a right-of-way divert, a beer run) may not use
    ``blocks``, or "". Every block must be KNOWN clear, and nothing may be halted."""
    if report is None:
        return "no occupancy report: KITT cannot see the track"
    if report.halt is not None:
        return report.halt.text
    bad = [f"{b} is {report.state(b)}" for b in blocks if report.state(b) != CLEAR]
    if bad:
        return "every block it uses must be known clear: " + "; ".join(bad)
    return ""


# -- the bypass (a yielding train) ------------------------------------------------------------

@dataclass(frozen=True)
class SidingAdvice:
    speed_limit: int                 # DCC speed step a train in the bypass may not exceed
    stop: bool                       # it must stop in the siding (not leave it)
    stop_now: bool                   # the siding IR says it is at the exit: stop now (<t cab 0>)
    position_verified: bool          # an IR sensor confirms where it is in the siding
    lines: Tuple[str, ...]


def siding_rule(config: Config, bypass: str, leaving: str, ahead: Optional[str], report: Optional[Report],
                ir: Optional[Mapping[str, Optional[bool]]] = None) -> SidingAdvice:
    """What a yielding train driven into ``bypass`` (heading for its ``leaving`` end, the block after it
    being ``ahead``) must do. ``ir``: siding IR id -> True (train at the sensor), False (not), None or
    missing (no reading). The speed limit applies in the bypass; it must stop in the siding unless the
    block ahead is KNOWN clear; the IR sensor at the exit stops it before it leaves."""
    ir = ir or {}
    limit = config.bypass_speed_limit
    lines = [f"Bypass speed limit: {limit}/126" + (" (PLACEHOLDER value)" if config.bypass_limit_placeholder else "")]
    state = report.state(ahead) if report is not None and ahead else UNKNOWN
    stop = ahead is None or state != CLEAR
    if stop:
        lines.append(f"Stop in {bypass}: the block ahead ({ahead or 'not known'}) is {state}, not known clear.")
    else:
        lines.append(f"{ahead} is known clear: it may leave {bypass}.")
    sensor = next((s for s in config.siding_ir if s.block == bypass and s.end == leaving), None)
    if sensor is None:
        lines.append(f"No IR sensor at the {leaving} end of {bypass}: its position in the siding cannot be verified.")
        return SidingAdvice(limit, stop, False, False, tuple(lines))
    reading = ir.get(sensor.id)
    if reading is None:
        what = "a PLACEHOLDER, not fitted" if sensor.placeholder else "no reading"
        lines.append(f"IR sensor {sensor.id} at the exit: {what}. The position in the siding cannot be verified: "
                     f"stop by eye before the exit.")
        return SidingAdvice(limit, stop, False, False, tuple(lines))
    stop_now = bool(reading) and stop
    if stop_now:
        lines.append(f"IR sensor {sensor.id}: the train is at the exit. Stop now until the way ahead is clear.")
    return SidingAdvice(limit, stop, stop_now, True, tuple(lines))


# -- commissioning ----------------------------------------------------------------------------

PENDING, COMMISSIONED, PLACEHOLDER = "pending", "commissioned", "placeholder"


@dataclass(frozen=True)
class Step:
    kind: str                         # detector / rfid reader / direction pair / turnout IR / siding IR
    sensor: str
    where: str
    trigger: str                      # how to make it read
    expect: str                       # what KITT must show
    status: str                       # PENDING / COMMISSIONED / PLACEHOLDER
    note: str = ""


def commissioning_checklist(config: Config) -> List[Step]:
    """One step per sensor: how to trigger it and the reading to expect. Every step must pass (and be
    signed off, docs/commissioning.md) before the full layout runs anything automatically."""
    out: List[Step] = []
    for det in sorted(config.detectors.values(), key=lambda d: d.block):
        out.append(Step(
            "detector", det.sensor, det.block,
            f"With every block empty, put one loco (or a resistor wheelset) on {det.block} only, then take it off.",
            f"{det.sensor} reads OCCUPIED within 2 s while it is there and CLEAR after; every other detector stays "
            f"CLEAR; KITT LINK shows {det.block} OCCUPIED (S) then CLEAR (S).",
            COMMISSIONED if det.commissioned else PENDING,
            (f"{det.date}: {det.notes}" if det.commissioned else det.notes)))
    for reader in sorted(config.readers.values(), key=lambda r: r.id):
        out.append(Step(
            "rfid reader", reader.id, reader.block or "not placed",
            f"Pass a tagged loco slowly over {reader.id}"
            + (f" in {reader.block} ({reader.position})" if reader.block else "") + "; then a loco with no tag.",
            f"One TAG line with that loco's tag on the RFID link, KITT places the loco in {reader.block or 'its block'}; "
            f"no read for the untagged loco.",
            PLACEHOLDER if reader.placeholder else PENDING, reader.position if reader.placeholder else ""))
    for pair in config.pairs:
        out.append(Step(
            "direction pair", pair.id, pair.block or "not placed",
            f"Run a tagged loco CW through {pair.block or 'the pair'}, then CCW.",
            f"CW: {pair.cw_first} reads first and KITT shows the loco CW; CCW: the other reader first and KITT shows "
            f"CCW. Each reader alone reads the tag only once per pass (they are more than one read range apart).",
            PLACEHOLDER if pair.placeholder else PENDING, pair.notes))
    for foul in config.foul_ir:
        out.append(Step(
            "turnout IR", foul.id, foul.turnout,
            f"Hold a car in {foul.turnout}'s fouling zone, then take it away.",
            "FOULED while it is there, CLEAR after; a throw is refused while FOULED.",
            PLACEHOLDER if foul.placeholder else PENDING, foul.notes))
    for siding in config.siding_ir:
        out.append(Step(
            "siding IR", siding.id, f"{siding.block} {siding.end} end",
            f"Stop a loco at the {siding.end} end of {siding.block}, then back it away.",
            f"{siding.id} reads ON (train at the exit) while it is there and OFF after.",
            PLACEHOLDER if siding.placeholder else PENDING, siding.notes))
    return out


# -- saving the latch and the report (KITT LINK writes, the Throttle window reads) ------------

def halt_to_dict(halt: Optional[Halt]) -> Optional[Dict[str, object]]:
    if halt is None:
        return None
    return {"serial": halt.serial, "reasons": list(halt.reasons), "blocks": list(halt.blocks), "since": halt.since}


def halt_from_dict(raw) -> Optional[Halt]:
    if not isinstance(raw, dict):
        return None
    try:
        return Halt(int(raw["serial"]), tuple(str(r) for r in raw["reasons"]), tuple(str(b) for b in raw["blocks"]),
                    float(raw["since"]))
    except (KeyError, TypeError, ValueError):
        return None


def report_to_dict(report: Report) -> Dict[str, object]:
    return {
        "ts": report.ts,
        "halt": halt_to_dict(report.halt),
        "warnings": list(report.warnings),
        "blocks": {b: {"state": r.state, "source": r.source, "reason": r.reason, "trains": list(r.trains)}
                   for b, r in report.blocks.items()},
        "trains": {k: {"cab": t.cab, "where": t.where, "block": t.block, "span": list(t.span),
                       "direction": t.direction, "facing": t.facing, "how": t.how} for k, t in report.trains.items()},
    }


def report_from_dict(raw) -> Optional[Report]:
    """A report saved by ``report_to_dict``; None if it is damaged."""
    if not isinstance(raw, dict):
        return None
    try:
        blocks = {}
        for b, r in raw["blocks"].items():
            if r["state"] not in (OCCUPIED, CLEAR, UNKNOWN) or r["source"] not in SOURCES:
                return None
            blocks[str(b)] = BlockReport(str(b), r["state"], r["source"], str(r["reason"]), tuple(r["trains"]))
        trains = {str(k): TrainReport(str(k), t["cab"], t["where"], t["block"], tuple(t["span"]), t["direction"],
                                      t["facing"], str(t["how"])) for k, t in raw["trains"].items()}
        return Report(blocks, trains, tuple(str(w) for w in raw["warnings"]), halt_from_dict(raw.get("halt")),
                      float(raw["ts"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def checklist_text(config: Config) -> List[str]:
    """The commissioning checklist as plain lines, one block of lines per sensor (docs/commissioning.md)."""
    out: List[str] = []
    for i, step in enumerate(commissioning_checklist(config), start=1):
        out += [f"{i}. {step.kind.upper()} {step.sensor} ({step.where}) - {step.status.upper()}",
                f"   Do:     {step.trigger}",
                f"   Expect: {step.expect}"]
        if step.note:
            out.append(f"   Note:   {step.note}")
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Print the commissioning checklist for a layout folder (default: the oval). Reads one file."""
    import argparse

    parser = argparse.ArgumentParser(description="Print the occupancy sensors' commissioning checklist.")
    parser.add_argument("--layout", type=pathlib.Path,
                        default=pathlib.Path(__file__).resolve().parents[2] / "kitt" / "layouts" / "oval-4x8")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.layout / CONFIG_FILE)
    except OccupancyConfigError as exc:
        print(exc)
        return 1
    print("\n".join(checklist_text(config)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
