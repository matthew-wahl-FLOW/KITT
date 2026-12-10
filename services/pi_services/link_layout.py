"""Track diagram for the KITT Link Monitor: which blocks were last seen occupied.

A layout folder (for example kitt/layouts/oval-4x8/) holds ``map.toml`` (the dispatch map: block
names, EX-RAIL IDs and each block's ``occupancy_sensor``) and ``diagram.toml`` (a text drawing of
the track plus a same-shaped mask saying which block, turnout leg or label each character is).

``LayoutState.update()`` is fed the same tapped lines as the monitor's panes:

- CSB1 ``<Q n>`` / ``<q n>``: the block whose ``occupancy_sensor`` is ``n`` is occupied / free.
  With block detectors (for example NCE BD20s) wired to CSB1 sensor inputs, setting
  ``occupancy_sensor`` in map.toml is all the diagram needs.
- CSB1 ``<H id 0|1>``: turnout ``id`` closed / thrown, but only once ``turnouts_reported = true``
  in diagram.toml (the turnouts exist in the flashed sketch and move real servos). Until then every
  turnout is shown as *closed (assumed)* and ``<H>`` replies are ignored.
- CSB1 ``<iDCC-EX ...>`` (restart): every block and turnout goes back to unknown.
- RFID ``TAG <hex>``: the train named for that tag in ``[rfid.tags]`` is shown on the block that
  holds the reader (``[rfid] block``). When a block next to a labelled, occupied block becomes
  occupied, the label is copied to it; when a block is reported free, its label goes. So the name
  follows one train around. With two trains in neighbouring blocks it is ambiguous and is dropped.

``LayoutState.signal_aspects()`` says what each block-entrance signal lamp would show, from the same
occupancy and turnout states, with the block signal controller's rules (link_signals.py, connections
from block_signals.toml in the layout folder).

Like the rest of the monitor this is LAST SEEN, not live truth: nothing is seen while no tapped
program holds the CSB1 port, and a block without a detector is never shown as free.

This module only reads files and text. It never opens a serial port or writes to a board.
Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, List, Mapping, Optional, Set, Tuple

from services.pi_services import dispatch_map as dm
from services.pi_services import link_signals as sig
from services.pi_services.dccex_serial import parse_sensor_event

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_LAYOUT = REPO / "kitt" / "layouts" / "oval-4x8"
SCHEMA_VERSION = 1

_TURNOUT_RE = re.compile(r"^<H (\d{1,5}) ([01])>$")
_TAG_RE = re.compile(r"^TAG ([0-9A-Fa-f]{10})$")
_CODE_KEYS = {"block", "label", "turnout", "leg", "turnout_label", "gap"}
# A Mega block detector (firmware/arduino/bd20_occupancy) on the rfid link, for example "OCC B1 OCCUPIED".
_OCC_RE = re.compile(r"^OCC ([A-Za-z][A-Za-z0-9_-]{0,31}) (OCCUPIED|CLEAR)$")
_TOP_KEYS = {"schema_version", "title", "plan", "turnouts_reported", "views", "turnouts", "rfid", "codes", "prog"}
_PROG_READ_RE = re.compile(r"^<r (-?\d{1,5})>$")                       # reply to <R>, read loco address
_TRACK_MODE_RE = re.compile(r"^<= ([A-H]) ([A-Z_]+)(?: \d+)?>$")         # track manager: <= B PROG>
_TRACK_CURRENT_RE = re.compile(r"^<\* TRACK ([A-H]) NORMAL\b.*?(\d{1,5}) ?mA \*>$")   # after a power-on alert

# Occupied track is drawn with heavy lines and a block with no detector or unknown state with
# dashed lines, so the state reads without colour too.
HEAVY = str.maketrans("─│╭╮╰╯┬┴", "━┃┏┓┗┛┳┻")
DASHED = str.maketrans("─│", "┄┆")

OCCUPIED, FREE, UNKNOWN, NO_DETECTOR = "OCCUPIED", "free", "unknown", "no detector"
STATE_STYLE = {OCCUPIED: "bold red", FREE: "bold", UNKNOWN: "dim", NO_DETECTOR: "dim"}
LABEL_STYLE = {OCCUPIED: "bold reverse red", FREE: "bold", UNKNOWN: "dim", NO_DETECTOR: "dim"}


class LayoutError(ValueError):
    """The layout folder is missing a file or its diagram does not match its map."""


@dataclass(frozen=True)
class Cell:
    block: Optional[str] = None
    label: Optional[str] = None          # block name whose label this is
    turnout: Optional[str] = None
    leg: Optional[str] = None            # "closed" or "thrown"
    turnout_label: Optional[str] = None
    gap: bool = False


@dataclass(frozen=True)
class BlockInfo:
    name: str
    ex_id: int
    sensor: Optional[int]

    @property
    def title(self) -> str:
        return f"B{self.ex_id} {self.name.replace('_', ' ')}"


@dataclass(frozen=True)
class View:
    art: Tuple[str, ...]
    mask: Tuple[str, ...]

    @property
    def width(self) -> int:
        return len(self.art[0]) if self.art else 0

    @property
    def height(self) -> int:
        return len(self.art)


@dataclass(frozen=True)
class ProgConfig:
    """The programming track. ``track`` is the CSB1 output it is on (the <= B PROG> track); a steady
    current of at least ``min_ma`` there after power-on means something is sitting on it."""

    track: str = "B"
    min_ma: int = 10


@dataclass(frozen=True)
class Diagram:
    title: str
    views: Tuple[View, ...]                # smallest first
    codes: Mapping[str, Cell]
    blocks: Mapping[str, BlockInfo]        # in ex_id order
    turnouts: Mapping[str, int]            # name -> EX-RAIL turnout id
    adjacent: Mapping[str, FrozenSet[str]] = field(default_factory=dict)   # block -> neighbours
    turnouts_reported: bool = False        # False: assume every turnout closed, ignore <H> replies
    plan: Optional[pathlib.Path] = None    # the track-plan SVG drawn by the graphical window
    rfid_block: str = ""
    tags: Mapping[str, str] = field(default_factory=dict)   # upper-case tag -> train name
    prog: Optional["ProgConfig"] = None     # the programming track, from [prog]
    signals: Optional[sig.Track] = None    # block-entrance lamps, from block_signals.toml
    mega_channels: Mapping[str, str] = field(default_factory=dict)   # block -> Mega channel, from block_signals.toml

    def view_for(self, width: int, height: int) -> View:
        """The largest view that fits, else the smallest."""
        fits = [v for v in self.views if v.width <= width and v.height <= height]
        return fits[-1] if fits else self.views[0]

    def with_demo_wiring(self) -> "Diagram":
        """A copy with made-up detectors (sensor 100 + block ID), the reader in the first block and
        one tag, for --demo only."""
        blocks = {name: replace(b, sensor=100 + b.ex_id) for name, b in self.blocks.items()}
        first = next(iter(blocks), "")
        return replace(self, title=f"{self.title} · DEMO wiring", blocks=blocks, turnouts_reported=True,
                       rfid_block=self.rfid_block or first, tags={"0A1B2C3D4E": "6313", **self.tags})


def _rows(text, where: str) -> List[str]:
    if not isinstance(text, str):
        raise LayoutError(f"{where} must be a string")
    rows = text.split("\n")
    while rows and not rows[0].strip():
        rows.pop(0)
    while rows and not rows[-1].strip():
        rows.pop()
    return [row.rstrip() for row in rows]


def _parse_codes(raw, blocks: Mapping[str, BlockInfo], turnouts: Mapping[str, int]) -> Dict[str, Cell]:
    if not isinstance(raw, dict):
        raise LayoutError("[codes] must be a table")
    out: Dict[str, Cell] = {}
    for key, table in raw.items():
        where = f"[codes] {key!r}"
        if len(key) != 1 or key == " ":
            raise LayoutError(f"{where}: a code is one character other than a space")
        if not isinstance(table, dict) or set(table) - _CODE_KEYS:
            raise LayoutError(f"{where}: unknown keys or not a table")
        cell = Cell(block=table.get("block"), label=table.get("label"), turnout=table.get("turnout"),
                    leg=table.get("leg"), turnout_label=table.get("turnout_label"), gap=bool(table.get("gap", False)))
        for name in (cell.block, cell.label):
            if name is not None and name not in blocks:
                raise LayoutError(f"{where}: block {name!r} is not in map.toml")
        for name in (cell.turnout, cell.turnout_label):
            if name is not None and name not in turnouts:
                raise LayoutError(f"{where}: turnout {name!r} is not in [turnouts]")
        if (cell.turnout is None) != (cell.leg is None) or cell.leg not in (None, "closed", "thrown"):
            raise LayoutError(f"{where}: a turnout leg needs turnout and leg = closed|thrown")
        if cell.turnout is not None and cell.block is None:
            raise LayoutError(f"{where}: a turnout leg needs the block it is wired with")
        if not (cell.block or cell.label or cell.turnout_label or cell.gap):
            raise LayoutError(f"{where}: says nothing")
        out[key] = cell
    return out


def parse_diagram(data: dict, dmap: dm.DispatchMap, signals_table: Optional[dict] = None,
                  mega_channels: Optional[Mapping[str, str]] = None) -> Diagram:
    """Validate diagram.toml data against the dispatch map. Pure function, no I/O.

    signals_table is the connections from the layout folder's block_signals.toml, or None for no lamps.
    mega_channels maps each block whose detector is a Mega channel to that channel's name.
    """
    if "signals" in data:
        raise LayoutError("diagram: [signals] now lives in block_signals.toml in this folder; remove it from diagram.toml")
    unknown = set(data) - _TOP_KEYS
    if unknown:
        raise LayoutError(f"diagram: unknown key(s) {sorted(unknown)}")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise LayoutError(f"diagram: schema_version must be {SCHEMA_VERSION}")
    blocks = {b.name: BlockInfo(b.name, b.ex_id, b.occupancy_sensor)
              for b in sorted(dmap.blocks.values(), key=lambda b: b.ex_id)}

    turnouts: Dict[str, int] = {}
    raw_turnouts = data.get("turnouts", {})
    if not isinstance(raw_turnouts, dict):
        raise LayoutError("[turnouts] must be a table")
    for name, table in raw_turnouts.items():
        ident = table.get("id") if isinstance(table, dict) else None
        if isinstance(ident, bool) or not isinstance(ident, int) or ident < 0 or set(table) != {"id"}:
            raise LayoutError(f"[turnouts.{name}] needs exactly id = <integer>")
        turnouts[name] = ident
    if len(set(turnouts.values())) != len(turnouts):
        raise LayoutError("[turnouts]: two turnouts share an id")

    rfid = data.get("rfid", {})
    if not isinstance(rfid, dict) or set(rfid) - {"block", "tags"}:
        raise LayoutError("[rfid] takes only block and tags")
    rfid_block = rfid.get("block", "")
    if not isinstance(rfid_block, str) or (rfid_block and rfid_block not in blocks):
        raise LayoutError(f"[rfid].block {rfid_block!r} is not a block in map.toml")
    tags: Dict[str, str] = {}
    raw_tags = rfid.get("tags", {})
    if not isinstance(raw_tags, dict):
        raise LayoutError("[rfid.tags] must be a table")
    for tag, train in raw_tags.items():
        if not re.fullmatch(r"[0-9A-Fa-f]{10}", tag) or not isinstance(train, str) or not train:
            raise LayoutError(f"[rfid.tags] {tag!r}: a tag is 10 hex digits and a train is a name")
        tags[tag.upper()] = train

    codes = _parse_codes(data.get("codes", {}), blocks, turnouts)
    raw_views = data.get("views")
    if not isinstance(raw_views, list) or not raw_views:
        raise LayoutError("diagram needs at least one [[views]] entry")
    views = [_parse_view(raw, i, codes, blocks) for i, raw in enumerate(raw_views, start=1)]
    views.sort(key=lambda v: (v.width * v.height, v.width))
    adjacent: Dict[str, Set[str]] = {name: set() for name in blocks}
    for view in views:
        for a, b in _neighbours(view, codes):
            adjacent[a].add(b)
            adjacent[b].add(a)
    title = data.get("title", "")
    reported = data.get("turnouts_reported", False)
    if not isinstance(reported, bool):
        raise LayoutError("turnouts_reported must be true or false")
    plan = data.get("plan")
    if plan is not None and (not isinstance(plan, str) or not plan.endswith(".svg") or "/" in plan):
        raise LayoutError("plan must be the name of an .svg file in the layout folder")
    mega_channels = dict(mega_channels or {})
    for block in mega_channels:
        if block not in blocks:
            raise LayoutError(f"block_signals.toml: block '{block}' has a Mega channel but is not in map.toml")
    signals = None
    if signals_table is not None:
        try:
            signals = sig.parse_signals(signals_table, list(blocks), list(turnouts))
        except sig.SignalError as exc:
            raise LayoutError(str(exc)) from exc
    return Diagram(title=str(title), views=tuple(views), codes=codes, blocks=blocks, turnouts=turnouts,
                   turnouts_reported=reported, plan=pathlib.Path(plan) if plan else None,
                   adjacent={k: frozenset(v) for k, v in adjacent.items()}, rfid_block=rfid_block, tags=tags,
                   signals=signals, mega_channels=mega_channels, prog=_parse_prog(data.get("prog")))


def _parse_prog(raw) -> Optional[ProgConfig]:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {"track", "min_ma"}:
        raise LayoutError("[prog] takes only track and min_ma")
    track = raw.get("track", "B")
    min_ma = raw.get("min_ma", 10)
    if not isinstance(track, str) or not re.fullmatch(r"[A-H]", track):
        raise LayoutError("[prog].track must be a CSB1 track letter, A to H")
    if isinstance(min_ma, bool) or not isinstance(min_ma, int) or not 1 <= min_ma <= 2000:
        raise LayoutError("[prog].min_ma must be a whole number of mA, 1 to 2000")
    return ProgConfig(track=track, min_ma=min_ma)


def _parse_view(raw, index: int, codes: Mapping[str, Cell], blocks: Mapping[str, BlockInfo]) -> View:
    where = f"[[views]] {index}"
    if not isinstance(raw, dict) or set(raw) != {"art", "mask"}:
        raise LayoutError(f"{where}: needs exactly art and mask")
    art, mask = _rows(raw["art"], f"{where} art"), _rows(raw["mask"], f"{where} mask")
    if not art:
        raise LayoutError(f"{where}: art is empty")
    if len(art) != len(mask):
        raise LayoutError(f"{where}: art has {len(art)} rows but mask has {len(mask)}")
    width = max(len(row) for row in art)
    art = [row.ljust(width) for row in art]
    mask = [row.ljust(width) for row in mask]
    drawn = set()
    for r, (art_row, mask_row) in enumerate(zip(art, mask), start=1):
        if len(mask_row) != width:
            raise LayoutError(f"{where}: mask row {r} is wider than the art")
        for c, (ch, code) in enumerate(zip(art_row, mask_row), start=1):
            if code == " ":
                continue
            cell = codes.get(code)
            if cell is None:
                raise LayoutError(f"{where}: mask row {r} col {c}: code {code!r} is not in [codes]")
            if ch == " " and not (cell.label or cell.turnout_label):
                raise LayoutError(f"{where}: mask row {r} col {c}: code {code!r} marks a blank in the art")
            if cell.block:
                drawn.add(cell.block)
    missing = set(blocks) - drawn
    if missing:
        raise LayoutError(f"{where}: block(s) {sorted(missing)} are in map.toml but not drawn")
    return View(art=tuple(art), mask=tuple(mask))


def _neighbours(view: View, codes: Mapping[str, Cell]):
    """Pairs of different blocks on either side of a gap, left/right or above/below."""
    def block_at(r: int, c: int) -> Optional[str]:
        if 0 <= r < view.height and 0 <= c < view.width:
            cell = codes.get(view.mask[r][c])
            return cell.block if cell is not None else None
        return None

    for r, row in enumerate(view.mask):
        for c, code in enumerate(row):
            cell = codes.get(code)
            if cell is None or not cell.gap:
                continue
            for a, b in ((block_at(r, c - 1), block_at(r, c + 1)), (block_at(r - 1, c), block_at(r + 1, c))):
                if a and b and a != b:
                    yield a, b


def _read_block_signals(path: pathlib.Path) -> Tuple[Optional[dict], Dict[str, str]]:
    """The connections and the Mega detector channels of the block signal controller's layout file.

    Returns (None, {}) when there is no such file. Other keys belong to the controller and are not read.
    A block whose occupancy is kind "mega" reports through the channel named there: block -> channel.
    """
    if not path.exists():
        return None, {}
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise LayoutError(f"cannot read {path}: {exc}") from exc
    if "connections" not in data:
        raise LayoutError(f"{path}: connections is required")
    channels: Dict[str, str] = {}
    channel_block: Dict[str, str] = {}
    for index, block in enumerate(data.get("blocks", []), start=1):
        occupancy = block.get("occupancy", {}) if isinstance(block, dict) else {}
        if not isinstance(occupancy, dict) or occupancy.get("kind") != "mega":
            continue
        block_id, channel = block.get("id"), occupancy.get("name")
        if not isinstance(block_id, str) or not isinstance(channel, str):
            raise LayoutError(f"{path}: blocks #{index} with a mega occupancy need an id and a name")
        if channel in channel_block:
            raise LayoutError(f"{path}: Mega channel {channel} is used by blocks {channel_block[channel]} and {block_id}")
        channel_block[channel] = block_id
        channels[block_id] = channel
    return {"connections": data["connections"]}, channels


def load_layout(folder=DEFAULT_LAYOUT) -> Diagram:
    """Read <folder>/map.toml, <folder>/diagram.toml and, for the signal lamps, <folder>/block_signals.toml."""
    folder = pathlib.Path(folder)
    try:
        dmap = dm.load_map(folder / "map.toml")
    except dm.MapError as exc:
        raise LayoutError(str(exc)) from exc
    try:
        with open(folder / "diagram.toml", "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise LayoutError(f"cannot read {folder / 'diagram.toml'}: {exc}") from exc
    signals_table, mega_channels = _read_block_signals(folder / "block_signals.toml")
    diagram = parse_diagram(data, dmap, signals_table, mega_channels)
    if diagram.plan is not None:
        diagram = replace(diagram, plan=folder / diagram.plan)
    return diagram


# --------------------------------------------------------------------------------------------
# What was last seen


@dataclass
class BlockSeen:
    occupied: Optional[bool] = None
    ts: Optional[float] = None
    train: Optional[str] = None
    train_ts: Optional[float] = None


@dataclass
class TurnoutSeen:
    thrown: bool
    ts: Optional[float]          # None when assumed
    assumed: bool = False


ASSUMED_CLOSED = TurnoutSeen(thrown=False, ts=None, assumed=True)

PROG_LOCO, PROG_EMPTY, PROG_UNKNOWN = "LOCO", "empty", "unknown"


@dataclass
class ProgSeen:
    """What was last seen about the programming track. ``present`` is None until a report."""

    present: Optional[bool] = None
    address: Optional[int] = None     # from an address read (<R> -> <r 6313>)
    how: str = ""                     # what said so
    ts: Optional[float] = None


class LayoutState:
    def __init__(self, diagram: Diagram) -> None:
        self.diagram = diagram
        self.blocks: Dict[str, BlockSeen] = {name: BlockSeen() for name in diagram.blocks}
        self.turnouts: Dict[str, Optional[TurnoutSeen]] = self._fresh_turnouts()
        self.csb1_link: Optional[str] = None      # "open", "closed", "LINK DOWN"
        self.restart_ts: Optional[float] = None
        self._by_sensor = {b.sensor: name for name, b in diagram.blocks.items() if b.sensor is not None}
        self._by_channel = {channel: name for name, channel in diagram.mega_channels.items()}
        self._by_turnout_id = {ident: name for name, ident in diagram.turnouts.items()}
        self.prog = ProgSeen()
        self.prog_track = diagram.prog.track if diagram.prog is not None else ""

    def _fresh_turnouts(self) -> Dict[str, Optional[TurnoutSeen]]:
        """Unknown until reported, or assumed closed while the turnouts are not reported at all."""
        start = None if self.diagram.turnouts_reported else ASSUMED_CLOSED
        return {name: start for name in self.diagram.turnouts}

    def update(self, link: str, direction: str, line: str, ts: float) -> bool:
        """Apply one tapped event. Returns True when something on the diagram changed. Only what a
        board said (rx) changes block or turnout state; a command sent is not a fact."""
        line = line.strip()
        if link == "csb1" and direction in ("open", "close", "linkdown"):
            self.csb1_link = {"open": "open", "close": "closed", "linkdown": "LINK DOWN"}[direction]
            return True
        if direction != "rx":
            return False
        if link == "csb1":
            event = parse_sensor_event(line)
            if event is not None:
                name = self._by_sensor.get(event[0])
                if name is None:
                    return False
                self._set_occupied(name, event[1] == "ACTIVE", ts)
                return True
            match = _TURNOUT_RE.match(line) if self.diagram.turnouts_reported else None
            if match:
                name = self._by_turnout_id.get(int(match.group(1)))
                if name is None:
                    return False
                self.turnouts[name] = TurnoutSeen(match.group(2) == "1", ts)
                return True
            if line.startswith("<iDCC-EX"):
                self.restart_ts = ts
                self.blocks = {name: BlockSeen() for name in self.diagram.blocks}
                self.turnouts = self._fresh_turnouts()
                self.prog = ProgSeen()
                return True
            return self._update_prog(line, ts)
        if link == "rfid":
            occ = _OCC_RE.match(line)
            if occ:
                name = self._by_channel.get(occ.group(1))
                if name is None:
                    return False
                self._set_occupied(name, occ.group(2) == "OCCUPIED", ts)
                return True
            match = _TAG_RE.match(line)
            if not match or not self.diagram.rfid_block:
                return False
            tag = match.group(1).upper()
            train = self.diagram.tags.get(tag, f"tag {tag}")
            reader = self.diagram.rfid_block
            keep = {reader} | {n for n in self.diagram.adjacent.get(reader, ()) if self.blocks[n].occupied}
            for name, seen in self.blocks.items():
                if seen.train == train and name not in keep:
                    seen.train = seen.train_ts = None
            seen = self.blocks[reader]
            seen.train, seen.train_ts = train, ts
            return True
        return False

    def _update_prog(self, line: str, ts: float) -> bool:
        """The programming track, from what the CSB1 says on its own or to any program:
        - <r 6313> / <r -1>: the reply to an address read (<R>): that loco is on it / nothing answered;
        - <* TRACK B NORMAL ... 40mA *>: after power-on, the PROG track's steady current. At least
          [prog].min_ma means something (a decoder) is sitting on it;
        - <= B PROG>: which CSB1 track is the programming track."""
        if self.diagram.prog is None:
            return False
        mode = _TRACK_MODE_RE.match(line)
        if mode:
            if mode.group(2) == "PROG":
                self.prog_track = mode.group(1)
            elif self.prog_track == mode.group(1):
                self.prog_track = ""          # that track is not the programming track any more
            return False
        read = _PROG_READ_RE.match(line)
        if read:
            cab = int(read.group(1))
            if cab > 0:
                self.prog = ProgSeen(True, cab, "address read", ts)
            else:
                self.prog = ProgSeen(False, None, "address read: nothing answered", ts)
            return True
        current = _TRACK_CURRENT_RE.match(line)
        if current and current.group(1) == self.prog_track:
            ma = int(current.group(2))
            if ma >= self.diagram.prog.min_ma:
                keep = self.prog.address if self.prog.present else None
                self.prog = ProgSeen(True, keep, f"draws {ma} mA at power-on", ts)
            else:
                self.prog = ProgSeen(False, None, f"draws {ma} mA at power-on", ts)
            return True
        return False

    def prog_state(self) -> str:
        if self.prog.present is None:
            return PROG_UNKNOWN
        return PROG_LOCO if self.prog.present else PROG_EMPTY

    def prog_text(self) -> str:
        """A few words for the plan: "6313", "loco", "empty" or "?"."""
        state = self.prog_state()
        if state == PROG_LOCO:
            return str(self.prog.address) if self.prog.address else "loco"
        return "empty" if state == PROG_EMPTY else "?"

    def _set_occupied(self, name: str, occupied: bool, ts: float) -> None:
        """A block's detector reported. Clearing it drops the train label; becoming occupied with no label
        picks up a train from an occupied neighbour (see _follow_into)."""
        seen = self.blocks[name]
        was = seen.occupied
        seen.occupied, seen.ts = occupied, ts
        if not seen.occupied:
            seen.train = seen.train_ts = None
        elif not was and seen.train is None:
            self._follow_into(name, ts)

    def _follow_into(self, name: str, ts: float) -> None:
        """A block just became occupied: if exactly one train is labelled on an occupied
        neighbour, that train has moved in (it now spans both blocks)."""
        trains = {self.blocks[n].train for n in self.diagram.adjacent.get(name, ())
                  if self.blocks[n].occupied and self.blocks[n].train}
        if len(trains) == 1:
            seen = self.blocks[name]
            seen.train, seen.train_ts = trains.pop(), ts

    def block_state(self, name: str) -> str:
        if self.diagram.blocks[name].sensor is None and name not in self.diagram.mega_channels:
            return NO_DETECTOR
        occupied = self.blocks[name].occupied
        return UNKNOWN if occupied is None else OCCUPIED if occupied else FREE

    def signal_aspects(self) -> Dict[str, str]:
        """What each block-entrance lamp would show now (see link_signals). Empty without [signals].
        A block with no detector, or no report yet, is unknown, so its lamps show red; turnouts are
        as shown on the plan (closed when assumed)."""
        track = self.diagram.signals
        if track is None:
            return {}
        occupancy = {name: {OCCUPIED: sig.OCCUPIED, FREE: sig.CLEAR}.get(self.block_state(name), sig.UNKNOWN)
                     for name in self.diagram.blocks}
        turnouts = {name: None if seen is None else sig.DIVERGING if seen.thrown else sig.STRAIGHT
                    for name, seen in self.turnouts.items()}
        return sig.aspects(track, occupancy, turnouts)

    @property
    def watching(self) -> bool:
        return self.csb1_link == "open"

    # -- drawing (style names are rich styles; nothing here imports rich) --

    def rows(self, view: Optional[View] = None) -> List[List[Tuple[str, str]]]:
        """A view of the diagram (default: the smallest) as rows of (text, style) runs."""
        view = view or self.diagram.views[0]
        out: List[List[Tuple[str, str]]] = []
        for art_row, mask_row in zip(view.art, view.mask):
            runs: List[Tuple[str, str]] = []
            for ch, code in zip(art_row, mask_row):
                text, style = self._cell(ch, self.diagram.codes.get(code))
                if runs and runs[-1][1] == style:
                    runs[-1] = (runs[-1][0] + text, style)
                else:
                    runs.append((text, style))
            out.append(runs)
        return out

    def _cell(self, ch: str, cell: Optional[Cell]) -> Tuple[str, str]:
        if cell is None:
            return ch, ""
        if cell.gap:
            return ch, "dim"
        if cell.label:
            return ch, LABEL_STYLE[self.block_state(cell.label)]
        if cell.turnout_label:
            return ch, "bold" if self.turnouts[cell.turnout_label] else "dim"
        if cell.turnout is not None:
            seen = self.turnouts[cell.turnout]
            if seen is not None and (cell.leg == "thrown") != seen.thrown:
                return ch.translate(DASHED), "dim"     # the leg the turnout is not set to
        state = self.block_state(cell.block)
        if state == OCCUPIED:
            ch = ch.translate(HEAVY)
        elif state in (UNKNOWN, NO_DETECTOR):
            ch = ch.translate(DASHED)
        return ch, STATE_STYLE[state]

    def block_lines(self) -> List[Tuple[str, str, Optional[float], str]]:
        """(title, state, ts of the state, train) per block, in ID order."""
        out = []
        for name, info in self.diagram.blocks.items():
            seen = self.blocks[name]
            train = seen.train or ""
            out.append((info.title, self.block_state(name), seen.ts, train))
        return out

    def turnout_word(self, name: str) -> str:
        seen = self.turnouts[name]
        word = '?' if seen is None else 'THROWN' if seen.thrown else 'closed'
        return f"{name} {word}{' (assumed)' if seen is not None and seen.assumed else ''}"

    def turnout_text(self) -> str:
        return "  ".join(self.turnout_word(name) for name in self.turnouts)

    def summary(self) -> str:
        """One line for the compact and plain views."""
        blocks = []
        for title, state, _, train in self.block_lines():
            short = title.split(" ", 1)[0]
            mark = {OCCUPIED: "OCC", FREE: "free", UNKNOWN: "?", NO_DETECTOR: "-"}[state]
            blocks.append(f"{short} {mark}{' ' + train if train else ''}")
        return f"LAYOUT | {' '.join(blocks)} | {self.turnout_text()}"
