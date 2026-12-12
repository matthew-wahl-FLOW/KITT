"""Track layout for the block signal indicators: data model, TOML loader and validation.

The layout file is the only place that knows the track plan and the wiring. logic.py works from
this model, so a new block, turnout, signal head or driver board is an edit to the TOML, not to the
code. The loader is strict: unknown keys, wrong types, reused ports or channels, duplicate GPIO
pins and dead-end heads are errors, and each message names the table it came from.

A track plan is a set of connections. Each connection joins two ports:
  * a block port is one end of a block: "A" or "B";
  * a turnout port is one leg of a turnout: "trunk", "straight" (the through route) or "diverging".
A port can appear in at most one connection. A block end with no connection is a dead end. A signal
head there would protect nothing, so the loader rejects it.

Standard library only (tomllib, Python 3.11+).
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

SCHEMA_VERSION = 1
BLOCK_ENDS: Tuple[str, ...] = ("A", "B")
TURNOUT_LEGS: Tuple[str, ...] = ("trunk", "straight", "diverging")
DRIVER_KINDS: Tuple[str, ...] = ("pca9685",)
CHANNELS_PER_DRIVER: Mapping[str, int] = {"pca9685": 16}
INPUT_KINDS: Tuple[str, ...] = ("gpio", "none")
OCCUPANCY_KINDS: Tuple[str, ...] = INPUT_KINDS + ("mega",)  # a block's detector may be read through a Mega
ACTIVE_LEVELS: Tuple[str, ...] = ("low", "high")
POWER_LAMP = "power"  # reserved name for the track-power lamp; no head may use it
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
_REQUIRED = object()

_TOP_KEYS = frozenset({"schema_version", "name", "drivers", "blocks", "turnouts", "connections", "heads", "power"})
_DRIVER_KEYS = frozenset({"name", "kind", "bus", "address", "invert"})
_BLOCK_KEYS = frozenset({"id", "name", "occupancy"})
_TURNOUT_KEYS = frozenset({"id", "name"})
_HEAD_KEYS = frozenset({"name", "block", "end", "lamp"})
_POWER_KEYS = frozenset({"track", "short", "lamp"})
_LAMP_KEYS = frozenset({"driver", "red", "green"})
_SENSOR_KEYS = frozenset({"kind", "pin", "active", "port", "name"})


class LayoutError(ValueError):
    """The layout file is wrong. The message names the table and the key."""


@dataclass(frozen=True)
class Port:
    """A connection point: one end of a block ("MA.A") or one leg of a turnout ("T1.trunk")."""

    owner: str
    side: str

    def __str__(self) -> str:
        return f"{self.owner}.{self.side}"


def opposite_end(end: str) -> str:
    """The other end of a block. A train entering at A leaves at B."""
    return "B" if end == "A" else "A"


@dataclass(frozen=True)
class Sensor:
    """A digital input. kind "none" means not wired yet, so its reading is unknown.

    kind "gpio" reads a Pi pin. active is the pin level that means the condition holds: "low" for an
    optocoupler that pulls the pin low when a block is occupied, "high" for one that pulls it high when
    power is present.

    kind "mega" reads a channel that an Arduino Mega reports over USB serial (port and name are set).
    The Mega sends the condition itself, so active is always "high" here.
    """

    kind: str = "none"
    pin: Optional[int] = None
    active: str = "low"
    port: Optional[str] = None
    name: Optional[str] = None


@dataclass(frozen=True)
class Block:
    id: str
    name: str
    occupancy: Sensor


@dataclass(frozen=True)
class Turnout:
    id: str
    name: str


@dataclass(frozen=True)
class Driver:
    name: str
    kind: str
    bus: int
    address: int
    invert: bool


@dataclass(frozen=True)
class LampRef:
    """A bicolour lamp: a red channel and a green channel on one driver board. Both on is yellow."""

    driver: str
    red: int
    green: int


@dataclass(frozen=True)
class Head:
    """A signal head: the lamp at one end of a block, showing to trains that enter through that end."""

    name: str
    block: str
    end: str
    lamp: LampRef


@dataclass(frozen=True)
class PowerSetup:
    track: Sensor
    short: Sensor
    lamp: LampRef


@dataclass(frozen=True)
class Layout:
    name: str
    blocks: Mapping[str, Block]
    turnouts: Mapping[str, Turnout]
    connections: Tuple[Tuple[Port, Port], ...]
    heads: Tuple[Head, ...]
    drivers: Mapping[str, Driver]
    power: PowerSetup
    warnings: Tuple[str, ...]
    _peers: Mapping[Port, Port]

    def peer(self, port: Port) -> Optional[Port]:
        """The port joined to this one, or None for a dead end or an unconnected turnout leg."""
        return self._peers.get(port)

    def lamps(self) -> Dict[str, LampRef]:
        """Every lamp in the layout, keyed by name. The track-power lamp is POWER_LAMP."""
        out: Dict[str, LampRef] = {head.name: head.lamp for head in self.heads}
        out[POWER_LAMP] = self.power.lamp
        return out


# ---- parsing helpers ---------------------------------------------------------------------------

def _table(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise LayoutError(f"{where}: must be a table")
    return value


def _keys(table: Mapping[str, Any], allowed: frozenset, where: str) -> None:
    unknown = sorted(str(key) for key in table if key not in allowed)
    if unknown:
        raise LayoutError(f"{where}: unknown key(s): {', '.join(unknown)}")


def _array(data: Mapping[str, Any], key: str) -> List[Any]:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise LayoutError(f"layout: {key} must be an array of tables ([[{key}]]) or an array value")
    return value


def _need(table: Mapping[str, Any], key: str, where: str) -> Any:
    if key not in table:
        raise LayoutError(f"{where}: {key} is required")
    return table[key]


def _str(table: Mapping[str, Any], key: str, where: str, default: Any = _REQUIRED) -> str:
    if key not in table:
        if default is _REQUIRED:
            raise LayoutError(f"{where}: {key} is required")
        return default
    value = table[key]
    if not isinstance(value, str) or not value.strip():
        raise LayoutError(f"{where}: {key} must be a non-empty string")
    return value


def _ident(table: Mapping[str, Any], key: str, where: str, default: Any = _REQUIRED) -> str:
    value = _str(table, key, where, default)
    if not ID_RE.match(value):
        raise LayoutError(
            f"{where}: {key} '{value}' must start with a letter and use only letters, digits, '-' or '_' "
            "(32 characters at most)"
        )
    return value


def _int(table: Mapping[str, Any], key: str, where: str, low: int, high: int) -> int:
    if key not in table:
        raise LayoutError(f"{where}: {key} is required")
    value = table[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise LayoutError(f"{where}: {key} must be an integer")
    if not low <= value <= high:
        raise LayoutError(f"{where}: {key} must be between {low} and {high}, got {value}")
    return value


def _bool(table: Mapping[str, Any], key: str, where: str, default: bool) -> bool:
    if key not in table:
        return default
    value = table[key]
    if not isinstance(value, bool):
        raise LayoutError(f"{where}: {key} must be true or false")
    return value


def _choice(table: Mapping[str, Any], key: str, where: str, options: Sequence[str], default: Any = _REQUIRED) -> str:
    value = _str(table, key, where, default)
    if value not in options:
        raise LayoutError(f"{where}: {key} must be one of {', '.join(options)}, got '{value}'")
    return value


def _sensor(value: Any, where: str, allow_mega: bool = False) -> Sensor:
    """A digital input table: {kind = "gpio", pin = 17, active = "low"} or {kind = "none"}. With allow_mega
    (block occupancy only): {kind = "mega", port = "/dev/ttyACM0", name = "B1"}."""
    if value is None:
        return Sensor()
    table = _table(value, where)
    _keys(table, _SENSOR_KEYS, where)
    kind = _choice(table, "kind", where, OCCUPANCY_KINDS if allow_mega else INPUT_KINDS)
    if kind == "mega":
        for key in ("pin", "active"):
            if key in table:
                raise LayoutError(f"{where}: kind 'mega' takes no {key}")
        return Sensor("mega", None, "high", port=_str(table, "port", where), name=_ident(table, "name", where))
    if "port" in table or "name" in table:
        raise LayoutError(f"{where}: kind '{kind}' takes no port or name")
    active = _choice(table, "active", where, ACTIVE_LEVELS, default="low")
    if kind == "gpio":
        return Sensor("gpio", _int(table, "pin", where, 2, 27), active)  # Pi BCM pins 2..27
    if "pin" in table:
        raise LayoutError(f"{where}: kind 'none' takes no pin")
    return Sensor("none", None, active)


def _lamp(value: Any, where: str, drivers: Mapping[str, Driver]) -> LampRef:
    table = _table(value, where)
    _keys(table, _LAMP_KEYS, where)
    driver_name = _str(table, "driver", where)
    if driver_name not in drivers:
        raise LayoutError(f"{where}: driver '{driver_name}' is not defined in [[drivers]]")
    limit = CHANNELS_PER_DRIVER[drivers[driver_name].kind] - 1
    red = _int(table, "red", where, 0, limit)
    green = _int(table, "green", where, 0, limit)
    if red == green:
        raise LayoutError(f"{where}: red and green must be different channels")
    return LampRef(driver_name, red, green)


def _port(text: Any, where: str, blocks: Mapping[str, Block], turnouts: Mapping[str, Turnout]) -> Port:
    if not isinstance(text, str) or text.count(".") != 1:
        raise LayoutError(f"{where}: '{text}' must look like MA.A (a block end) or T1.trunk (a turnout leg)")
    owner, side = text.split(".")
    if owner in blocks:
        if side not in BLOCK_ENDS:
            raise LayoutError(f"{where}: '{text}': a block end is A or B")
    elif owner in turnouts:
        if side not in TURNOUT_LEGS:
            raise LayoutError(f"{where}: '{text}': a turnout leg is trunk, straight or diverging")
    else:
        raise LayoutError(f"{where}: '{owner}' is not a defined block or turnout")
    return Port(owner, side)


# ---- the loader --------------------------------------------------------------------------------

def parse_layout(data: Mapping[str, Any]) -> Layout:
    """Validate a parsed layout file (the result of tomllib.loads) and return the model."""
    _keys(data, _TOP_KEYS, "layout")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise LayoutError(f"layout: schema_version must be {SCHEMA_VERSION}, got {data.get('schema_version')!r}")
    name = _str(data, "name", "layout", default="KITT block signals")

    drivers: Dict[str, Driver] = {}
    for index, raw in enumerate(_array(data, "drivers")):
        where = f"drivers[{index}]"
        table = _table(raw, where)
        _keys(table, _DRIVER_KEYS, where)
        driver = Driver(
            name=_ident(table, "name", where),
            kind=_choice(table, "kind", where, DRIVER_KINDS),
            bus=_int(table, "bus", where, 0, 10),
            address=_int(table, "address", where, 0x03, 0x77),
            invert=_bool(table, "invert", where, default=False),
        )
        if driver.name in drivers:
            raise LayoutError(f"{where}: driver name '{driver.name}' is used twice")
        for other in drivers.values():
            if other.bus == driver.bus and other.address == driver.address:
                raise LayoutError(
                    f"{where}: bus {driver.bus} address 0x{driver.address:02x} is also used by driver '{other.name}'"
                )
        drivers[driver.name] = driver

    blocks: Dict[str, Block] = {}
    for index, raw in enumerate(_array(data, "blocks")):
        where = f"blocks[{index}]"
        table = _table(raw, where)
        _keys(table, _BLOCK_KEYS, where)
        block_id = _ident(table, "id", where)
        if block_id in blocks:
            raise LayoutError(f"{where}: block id '{block_id}' is used twice")
        blocks[block_id] = Block(
            id=block_id,
            name=_str(table, "name", where, default=block_id),
            occupancy=_sensor(table.get("occupancy"), f"{where}.occupancy", allow_mega=True),
        )
    if not blocks:
        raise LayoutError("layout: at least one block is required")

    turnouts: Dict[str, Turnout] = {}
    for index, raw in enumerate(_array(data, "turnouts")):
        where = f"turnouts[{index}]"
        table = _table(raw, where)
        _keys(table, _TURNOUT_KEYS, where)
        turnout_id = _ident(table, "id", where)
        if turnout_id in turnouts or turnout_id in blocks:
            raise LayoutError(f"{where}: id '{turnout_id}' is already used by a block or turnout")
        turnouts[turnout_id] = Turnout(turnout_id, _str(table, "name", where, default=turnout_id))

    peers: Dict[Port, Port] = {}
    connections: List[Tuple[Port, Port]] = []
    for index, raw in enumerate(_array(data, "connections")):
        where = f"connections[{index}]"
        if not isinstance(raw, list) or len(raw) != 2:
            raise LayoutError(f'{where}: must be a pair such as ["MA.B", "T2.straight"]')
        first = _port(raw[0], where, blocks, turnouts)
        second = _port(raw[1], where, blocks, turnouts)
        if first == second:
            raise LayoutError(f"{where}: {first} cannot connect to itself")
        for port in (first, second):
            if port in peers:
                raise LayoutError(f"{where}: {port} is already connected to {peers[port]}")
        peers[first] = second
        peers[second] = first
        connections.append((first, second))

    heads: List[Head] = []
    head_names: set = set()
    head_ports: set = set()
    for index, raw in enumerate(_array(data, "heads")):
        where = f"heads[{index}]"
        table = _table(raw, where)
        _keys(table, _HEAD_KEYS, where)
        block = _str(table, "block", where)
        if block not in blocks:
            raise LayoutError(f"{where}: block '{block}' is not defined")
        end = _choice(table, "end", where, BLOCK_ENDS)
        port = Port(block, end)
        if port not in peers:
            raise LayoutError(f"{where}: {port} is a dead end (no connection); a head there protects nothing")
        if port in head_ports:
            raise LayoutError(f"{where}: {port} already has a head")
        head_ports.add(port)
        head_name = _ident(table, "name", where, default=f"{block}-{end}")
        if head_name == POWER_LAMP or head_name in head_names:
            raise LayoutError(f"{where}: lamp name '{head_name}' is reserved or used twice")
        head_names.add(head_name)
        lamp = _lamp(_need(table, "lamp", where), f"{where}.lamp", drivers)
        heads.append(Head(head_name, block, end, lamp))

    if "power" not in data:
        raise LayoutError("layout: a [power] table is required")
    power_table = _table(data["power"], "power")
    _keys(power_table, _POWER_KEYS, "power")
    power = PowerSetup(
        track=_sensor(power_table.get("track"), "power.track"),
        short=_sensor(power_table.get("short"), "power.short"),
        lamp=_lamp(_need(power_table, "lamp", "power"), "power.lamp", drivers),
    )

    # Cross-checks: each GPIO pin and each driver channel is used once.
    pins: Dict[int, str] = {}
    sensors: List[Tuple[str, Sensor]] = [(f"block {b.id}", b.occupancy) for b in blocks.values()]
    sensors += [("power.track", power.track), ("power.short", power.short)]
    for label, sensor in sensors:
        if sensor.kind == "gpio":
            if sensor.pin in pins:
                raise LayoutError(f"{label}: GPIO {sensor.pin} is already used by {pins[sensor.pin]}")
            pins[sensor.pin] = label
    mega_channels: Dict[Tuple[str, str], str] = {}
    for block in blocks.values():
        if block.occupancy.kind == "mega":
            key = (block.occupancy.port or "", block.occupancy.name or "")
            if key in mega_channels:
                raise LayoutError(
                    f"block {block.id}: Mega channel {key[1]} on {key[0]} is already used by block {mega_channels[key]}"
                )
            mega_channels[key] = block.id
    channels: Dict[Tuple[str, int], str] = {}
    lamp_list: List[Tuple[str, LampRef]] = [(f"head {h.name}", h.lamp) for h in heads]
    lamp_list.append(("power lamp", power.lamp))
    for label, lamp in lamp_list:
        for channel in (lamp.red, lamp.green):
            key = (lamp.driver, channel)
            if key in channels:
                raise LayoutError(
                    f"{label}: channel {channel} on driver '{lamp.driver}' is already used by {channels[key]}"
                )
            channels[key] = label

    warnings: List[str] = []
    for block in blocks.values():
        if block.occupancy.kind == "none":
            warnings.append(f"block {block.id} has no occupancy sensor; its signals show red")
    if power.track.kind == "none":
        warnings.append("track power is not sensed; the power lamp flashes red")
    if power.short.kind == "none":
        warnings.append("short detection is not wired; the yellow (short) lamp never lights")
    for port in peers:
        if port.owner in blocks and port not in head_ports:
            warnings.append(f"block end {port} is connected but has no signal head")
    for turnout in turnouts.values():
        for leg in TURNOUT_LEGS:
            if Port(turnout.id, leg) not in peers:
                warnings.append(f"turnout {turnout.id} {leg} leg is not connected")

    return Layout(
        name=name,
        blocks=blocks,
        turnouts=turnouts,
        connections=tuple(connections),
        heads=tuple(heads),
        drivers=drivers,
        power=power,
        warnings=tuple(warnings),
        _peers=peers,
    )


def load_layout(path: str | pathlib.Path) -> Layout:
    """Read and validate a layout file. Raises LayoutError with the file name in the message."""
    file = pathlib.Path(path)
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        raise LayoutError(f"{file}: {exc.strerror or exc}") from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise LayoutError(f"{file}: {exc}") from exc
    try:
        return parse_layout(data)
    except LayoutError as exc:
        raise LayoutError(f"{file}: {exc}") from exc
