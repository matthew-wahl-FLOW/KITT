"""Cirkitt Designer's wiring level: parts, pins, wires and nets, under KITT's one system model.

``hardware/wiring/kitt-system.toml`` stays the system level (devices and links, drawn by the System
and Wiring tabs). Its optional ``include`` lists wiring files in the same folder. Each wiring file
holds:

- ``[[place]]``: a part placed in the wiring. ``id`` is a system device (``csb1``) or a wiring-only
  item (a terminal strip, a gapped rail) with its own ``title``. ``part`` names a file in
  ``hardware/parts/``; ``ref`` is a stable reference designator (U2, TB1), never reused.
  ``pullups`` lists the part's pins that have a pull-up (the sketch's ``INPUT_PULLUP``, or a fitted
  resistor).
- ``[[wires]]``: one wire from ``place:PIN`` to ``place:PIN``, with ``net``, ``colour``, ``awg``,
  ``length_m``, ``current_a`` (when known or measured), ``status`` and, optionally,
  ``link = "<from> -> <to>"``: the system link this wire details.

Which board pin each device uses, the sketch constant behind it, and how far each device has got
(planned ... confirmed working) are the device inventory's (``hardware/wiring/inventory.toml``,
kitt_inventory.py, added by the device inventory work, PR 71), not repeated here: one fact, one place.

Nets are worked out from the wires (and from parts' ``bridges``), never typed twice. Design:
docs/cirkitt-designer.md section 4.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
import pathlib
import tomllib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls

PARTS_DIR = ls.REPO / "hardware" / "parts"
PIN_TYPES = ("input", "output", "bidirectional", "tri_state", "passive", "power_in", "power_out",
             "open_collector", "open_emitter", "no_connect")
STATUSES = (ls.KNOWN, ls.PLACEHOLDER)     # how sure the drawing is; how far the hardware has got is the inventory's stage
PinRef = Tuple[str, str]          # (place id, pin name)


class ModelError(ValueError):
    """A part or wiring file cannot be read or does not make sense."""


@dataclass(frozen=True)
class Pin:
    name: str
    number: str
    type: str
    i_max_a: Optional[float] = None
    v_min: Optional[float] = None
    v_max: Optional[float] = None
    notes: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Part:
    id: str
    title: str
    pins: Tuple[Pin, ...]
    bridges: Tuple[Tuple[str, str], ...] = ()
    datasheet: str = ""
    notes: Tuple[str, ...] = ()
    wire_awg: Optional[Tuple[int, int]] = None     # [ratings] wire_awg: the gauges its terminals take (thick, thin)
    terminal_pins: Tuple[str, ...] = ()           # [ratings] terminal_pins: the pins wire_awg applies to; () = all
    drives: Tuple[Port, ...] = ()                 # [[drives]]: pin pairs it drives (a supply, a booster output)
    loads: Tuple[Port, ...] = ()                  # [[loads]]: pin pairs its own draw_a is taken from

    def pin(self, name: str) -> Optional[Pin]:
        for pin in self.pins:
            if pin.name == name:
                return pin
        return None


@dataclass(frozen=True)
class Place:
    id: str
    title: str
    part: str
    ref: str
    system: bool                   # True when it is a device in kitt-system.toml
    pullups: Tuple[str, ...] = ()
    status: str = ls.KNOWN
    source: str = ""               # the wiring file it came from
    notes: Tuple[str, ...] = ()
    ohms: Optional[float] = None   # a placed resistor's value
    vf: Optional[float] = None     # a placed LED's forward voltage at if_a (its datasheet point)
    if_a: Optional[float] = None


@dataclass(frozen=True)
class Port:
    """A pair of a part's pins that is a SOURCE (``kind`` dc or dcc; ``volts`` a number, or None for "the
    device's supply": its own supply_v, else the voltage upstream of it) or a LOAD (the device's draw_a)."""
    plus: str
    minus: str
    kind: str = "dc"
    volts: Optional[float] = None


@dataclass(frozen=True)
class Wire:
    id: str
    a: PinRef
    b: PinRef
    net: str = ""
    colour: str = ""
    awg: Optional[int] = None
    length_m: Optional[float] = None
    status: str = ls.PLACEHOLDER
    link: Optional[Tuple[str, str]] = None
    source: str = ""
    notes: Tuple[str, ...] = ()
    current_a: Optional[float] = None      # running current through this wire, when known or measured


@dataclass(frozen=True)
class Net:
    name: str                      # the wires' net name, or "N?<first pin>" when no wire names it
    pins: Tuple[PinRef, ...]
    wires: Tuple[str, ...]
    names: Tuple[str, ...]         # every net name its wires use (more than one is an ERC error)


@dataclass
class Wiring:
    system: ls.System
    parts: Dict[str, Part]
    places: Dict[str, Place]
    wires: Tuple[Wire, ...]
    files: Tuple[str, ...] = ()

    def part_of(self, place: str) -> Part:
        return self.parts[self.places[place].part]

    def pin(self, ref: PinRef) -> Pin:
        found = self.part_of(ref[0]).pin(ref[1])
        assert found is not None
        return found

    def nets(self) -> List[Net]:
        return build_nets(self)


# -- reading ----------------------------------------------------------------------------------

def _text(raw: dict, key: str, where: str, default: Optional[str] = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str) or (default is None and not value):
        raise ModelError(f"{where}: {key} must be text")
    return value


def _texts(raw: dict, key: str, where: str) -> Tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ModelError(f"{where}: {key} must be a list of text")
    return tuple(value)


# A sanity range for a placed LED's vf, not a guess at any LED: anything outside it is a typing
# mistake, and far outside it the diode model overflows.
LED_VF_RANGE = (0.5, 30.0)


def _number(raw: dict, key: str, where: str) -> Optional[float]:
    if key not in raw:
        return None
    value = raw[key]
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0
            or not math.isfinite(value)):
        raise ModelError(f"{where}: {key} must be a number above 0")
    return float(value)


def _tables(data: object, key: str, where: str) -> List[dict]:
    """``key``'s array of tables ([[key]]), checked: a wrong shape (``[key]`` or ``key = ["x"]``) is a
    ModelError, never an AttributeError further on."""
    if not isinstance(data, dict):
        raise ModelError(f"{where}: must be a table")
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        raise ModelError(f"{where}: {key} must be written [[{key}]] (a list of tables)")
    return value


def _read_toml(path: pathlib.Path) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ModelError(f"cannot read {path}: {exc}") from exc


def parse_part(data: dict, where: str) -> Part:
    ident = _text(data, "id", where)
    pins: List[Pin] = []
    seen = set()
    for i, raw in enumerate(_tables(data, "pins", where)):
        at = f"{where} pins[{i}]"
        name = _text(raw, "name", at)
        if name in seen:
            raise ModelError(f"{at}: pin {name!r} is listed twice")
        seen.add(name)
        kind = _text(raw, "type", at)
        if kind not in PIN_TYPES:
            raise ModelError(f"{at}: type must be one of {', '.join(PIN_TYPES)}")
        pins.append(Pin(name, _text(raw, "number", at, name), kind, _number(raw, "i_max_a", at),
                        _number(raw, "v_min", at), _number(raw, "v_max", at), _texts(raw, "notes", at)))
    if not pins:
        raise ModelError(f"{where}: a part needs at least one pin")
    bridges = []
    bridges_raw = data.get("bridges", [])
    if not isinstance(bridges_raw, list):
        raise ModelError(f"{where}: bridges must be a list of pin pairs")
    for pair in bridges_raw:
        if (not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) and p in seen for p in pair)):
            raise ModelError(f"{where}: each bridge must be two of the part's pin names")
        bridges.append((pair[0], pair[1]))
    ratings = data.get("ratings", {})
    if not isinstance(ratings, dict):
        raise ModelError(f"{where}: ratings must be a table")
    wire_awg = ratings.get("wire_awg")
    if wire_awg is not None:
        if (not isinstance(wire_awg, list) or len(wire_awg) != 2
                or not all(isinstance(g, int) and not isinstance(g, bool) for g in wire_awg)):
            raise ModelError(f"{where}: ratings.wire_awg must be [thickest, thinnest] gauges, e.g. [16, 28]")
        wire_awg = (min(wire_awg), max(wire_awg))
    terminal_pins = _texts(ratings, "terminal_pins", f"{where} ratings")
    unknown = [p for p in terminal_pins if p not in seen]
    if unknown:
        raise ModelError(f"{where}: ratings.terminal_pins names pins the part does not have: {', '.join(unknown)}")
    ports = {}
    for key in ("drives", "loads"):
        found = []
        for i, raw in enumerate(_tables(data, key, where)):
            at = f"{where} {key}[{i}]"
            plus, minus = _text(raw, "plus", at), _text(raw, "minus", at)
            if plus not in seen or minus not in seen or plus == minus:
                raise ModelError(f"{at}: plus and minus must be two of the part's pins")
            kind = _text(raw, "kind", at, "dc")
            if kind not in ("dc", "dcc"):
                raise ModelError(f"{at}: kind must be dc or dcc")
            found.append(Port(plus, minus, kind, _number(raw, "volts", at)))
        ports[key] = tuple(found)
    return Part(ident, _text(data, "title", where), tuple(pins), tuple(bridges),
                _text(data, "datasheet", where, ""), _texts(data, "notes", where), wire_awg, terminal_pins,
                ports["drives"], ports["loads"])


def load_parts(folder: pathlib.Path = PARTS_DIR) -> Dict[str, Part]:
    parts: Dict[str, Part] = {}
    for path in sorted(folder.glob("*.toml")):
        part = parse_part(_read_toml(path), path.name)
        if part.id != path.stem:
            raise ModelError(f"{path.name}: id {part.id!r} must match the file name")
        parts[part.id] = part
    return parts


def _pin_ref(text: object, where: str) -> PinRef:
    if not isinstance(text, str) or text.count(":") != 1 or not all(text.split(":")):
        raise ModelError(f"{where}: a wire end must be written place:PIN, not {text!r}")
    place, pin = text.split(":")
    return place, pin


def _link_ref(text: object, where: str) -> Tuple[str, str]:
    if not isinstance(text, str) or text.count("->") != 1:
        raise ModelError(f"{where}: link must be written \"<from> -> <to>\"")
    src, dst = (s.strip() for s in text.split("->"))
    return src, dst


def parse_wiring(system: ls.System, parts: Dict[str, Part], files: Sequence[Tuple[str, dict]]) -> Wiring:
    """Build the wiring from (file name, parsed TOML) pairs, checking every name it uses."""
    places: Dict[str, Place] = {}
    refs: Dict[str, str] = {}
    wires: List[Wire] = []
    wire_ids = set()
    raw_wires: List[Tuple[str, int, dict]] = []
    for name, data in files:
        if data.get("schema_version") != 1:
            raise ModelError(f"{name}: schema_version must be 1")
        for i, raw in enumerate(_tables(data, "place", name)):
            where = f"{name} place[{i}]"
            ident = _text(raw, "id", where)
            if ident in places:
                raise ModelError(f"{where}: {ident!r} is placed twice")
            part = _text(raw, "part", where)
            if part not in parts:
                raise ModelError(f"{where}: part {part!r} is not in hardware/parts/")
            ref = _text(raw, "ref", where)
            if ref in refs:
                raise ModelError(f"{where}: ref {ref} is already used by {refs[ref]}")
            refs[ref] = ident
            device = system.devices.get(ident)
            title = _text(raw, "title", where, device.title if device else None)
            status = _text(raw, "status", where, device.status if device else ls.PLACEHOLDER)
            if status not in STATUSES:
                raise ModelError(f"{where}: status must be one of {', '.join(STATUSES)}")
            pullups = _texts(raw, "pullups", where)
            for pin in pullups:
                if parts[part].pin(pin) is None:
                    raise ModelError(f"{where}: pull-up on {pin!r}, which {part} does not have")
            vf = _number(raw, "vf", where)
            if vf is not None and not LED_VF_RANGE[0] <= vf <= LED_VF_RANGE[1]:
                raise ModelError(f"{where}: vf must be from {LED_VF_RANGE[0]:g} to {LED_VF_RANGE[1]:g} V "
                                 "(an LED's forward voltage)")
            places[ident] = Place(ident, title, part, ref, device is not None, pullups, status, name,
                                  _texts(raw, "notes", where), _number(raw, "ohms", where), vf,
                                  _number(raw, "if_a", where))
        raw_wires += [(name, i, raw) for i, raw in enumerate(_tables(data, "wires", name))]
    for name, i, raw in raw_wires:
        where = f"{name} wires[{i}]"
        ident = _text(raw, "id", where)
        if ident in wire_ids:
            raise ModelError(f"{where}: wire {ident} is listed twice")
        wire_ids.add(ident)
        ends = (_pin_ref(raw.get("from"), where), _pin_ref(raw.get("to"), where))
        for place, pin in ends:
            if place not in places:
                raise ModelError(f"{where}: {place!r} is not placed in any wiring file")
            if parts[places[place].part].pin(pin) is None:
                raise ModelError(f"{where}: {places[place].part} has no pin {pin!r}")
        awg = raw.get("awg")
        if awg is not None and (not isinstance(awg, int) or isinstance(awg, bool) or awg not in cw.GAUGES):
            raise ModelError(f"{where}: awg must be one of {', '.join(map(str, cw.GAUGES))}")
        status = _text(raw, "status", where, ls.PLACEHOLDER)
        if status not in STATUSES:
            raise ModelError(f"{where}: status must be one of {', '.join(STATUSES)}")
        link = _link_ref(raw["link"], where) if "link" in raw else None
        if link is not None and not any((l.src, l.dst) == link for l in system.links):
            raise ModelError(f"{where}: there is no link {link[0]} -> {link[1]} in kitt-system.toml")
        wires.append(Wire(ident, ends[0], ends[1], _text(raw, "net", where, ""), _text(raw, "colour", where, ""),
                          awg, _number(raw, "length_m", where), status, link, name, _texts(raw, "notes", where),
                          _number(raw, "current_a", where)))
    return Wiring(system, parts, places, tuple(wires), tuple(name for name, _ in files))


def included_files(system_path: pathlib.Path = ls.DEFAULT_SYSTEM) -> List[pathlib.Path]:
    """The wiring files kitt-system.toml includes, in order."""
    system_path = pathlib.Path(system_path)
    includes = _texts(_read_toml(system_path), "include", system_path.name)
    paths = []
    for name in includes:
        path = system_path.parent / name
        if path.parent != system_path.parent:
            raise ModelError(f"{system_path.name}: include {name!r} must be a file in the same folder")
        paths.append(path)
    return paths


def load_system(system_path: pathlib.Path = ls.DEFAULT_SYSTEM) -> ls.System:
    try:
        return ls.load_system(pathlib.Path(system_path))
    except ls.SystemError_ as exc:
        raise ModelError(str(exc)) from exc


def load_wiring(system_path: pathlib.Path = ls.DEFAULT_SYSTEM, parts_dir: pathlib.Path = PARTS_DIR) -> Wiring:
    """kitt-system.toml, the wiring files it includes, and the parts library."""
    system = load_system(system_path)
    files = [(path.name, _read_toml(path)) for path in included_files(system_path)]
    return parse_wiring(system, load_parts(parts_dir), files)


# -- nets -------------------------------------------------------------------------------------

def build_nets(wiring: Wiring) -> List[Net]:
    """Group pins joined by wires (or by a part's bridges) into nets."""
    parent: Dict[PinRef, PinRef] = {}

    def find(ref: PinRef) -> PinRef:
        parent.setdefault(ref, ref)
        while parent[ref] != ref:
            parent[ref] = parent[parent[ref]]
            ref = parent[ref]
        return ref

    def join(a: PinRef, b: PinRef) -> None:
        parent[find(a)] = find(b)

    for wire in wiring.wires:
        join(wire.a, wire.b)
    used = list(parent)
    for place, pin in used:
        for x, y in wiring.part_of(place).bridges:
            if pin in (x, y):
                join((place, x), (place, y))
    groups: Dict[PinRef, List[PinRef]] = {}
    for ref in list(parent):
        groups.setdefault(find(ref), []).append(ref)
    nets = []
    for members in groups.values():
        member_set = set(members)
        wires = [w for w in wiring.wires if w.a in member_set]
        names = tuple(dict.fromkeys(w.net for w in wires if w.net))
        pins = tuple(sorted(members))
        nets.append(Net(names[0] if names else f"N?{pins[0][0]}:{pins[0][1]}", pins,
                        tuple(w.id for w in wires), names))
    return sorted(nets, key=lambda n: n.name)


def describe_pin(wiring: Wiring, ref: PinRef) -> str:
    place = wiring.places[ref[0]]
    return f"{place.ref} {place.title} {ref[1]}"


def pins_of_type(wiring: Wiring, net: Net, types: Iterable[str]) -> List[PinRef]:
    wanted = set(types)
    return [ref for ref in net.pins if wiring.pin(ref).type in wanted]
