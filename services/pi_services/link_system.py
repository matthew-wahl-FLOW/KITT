"""The whole KITT system as a drawing: devices, power and logic connections, and what is known.

Reads hardware/wiring/kitt-system.toml and draws it three ways:

- ``system``: every device and connection, each device coloured by what KITT LINK can see of it
  now (the BMS-style System page). View only;
- ``power`` and ``logic``: the wiring drawings, one kind of connection at a time, labelled with
  pins, voltages and wire colours.

Anything with ``status = "placeholder"`` is drawn grey and dashed and marked PLACEHOLDER. The
rest comes from KITT's firmware and BOM notes and has not been checked against the layout; every
drawing says so. Text only: no GUI toolkit, no device.

    python3 -m services.pi_services.link_system --write    # regenerate hardware/wiring/*.svg
    python3 -m services.pi_services.link_system --check    # fail if those files are out of date

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import html
import pathlib
import sys
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_wire as cw

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_SYSTEM = REPO / "hardware" / "wiring" / "kitt-system.toml"
DRAWINGS = {"system": "kitt-system.svg", "power": "kitt-power.svg", "logic": "kitt-logic.svg"}
MODES = tuple(DRAWINGS)
KINDS = ("power", "controller", "track", "sensor", "output")
LINK_KINDS = ("power", "logic")
KNOWN, PLACEHOLDER = "known", "placeholder"
# What KITT LINK can watch. "occ:<channel>" is a Mega block detector channel.
LIVE_KEYS = ("pi", "csb1", "mega", "rfid", "track:main", "track:prog", "signals")

# Health of a device or link, as KITT LINK sees it now.
OK, STALE, FAULT, WAITING, UNWATCHED = "ok", "stale", "fault", "waiting", "unwatched"
HEALTH_WORDS = {OK: "OK", STALE: "stale / not visible", FAULT: "FAULT", WAITING: "no report yet",
                UNWATCHED: "not watched", PLACEHOLDER: "placeholder"}

INK = "#202020"
DIM = "#8A8A8A"
PLACEHOLDER_GREY = "#9E9E9E"
POWER_RED = "#C62828"
LOGIC_BLUE = "#1565C0"
FILLS = {OK: "#E3F4E6", STALE: "#FFF1D6", FAULT: "#FBE0E0", WAITING: "#F2F2F2", UNWATCHED: "#FFFFFF",
         PLACEHOLDER: "#FAFAFA"}
EDGES = {OK: "#1A7F37", STALE: "#B45309", FAULT: "#C62828", WAITING: DIM, UNWATCHED: "#5F5F5F",
         PLACEHOLDER: PLACEHOLDER_GREY}
KIND_WORDS = {"power": "power", "controller": "controller", "track": "track", "sensor": "sensor",
              "output": "output"}
BANNERS = {
    "system": ("SYSTEM · VIEW ONLY",
               "Coloured from what KITT LINK sees now. Grey dashed = PLACEHOLDER (not known yet). "
               "Click a device for details."),
    "power": ("POWER WIRING · DRAFT WITH PLACEHOLDERS · DO NOT WIRE FROM THIS",
              "Grey dashed = PLACEHOLDER (not known yet). Solid = from KITT's firmware/BOM notes, "
              "NOT checked against the layout."),
    "logic": ("LOGIC WIRING · DRAFT WITH PLACEHOLDERS · DO NOT WIRE FROM THIS",
              "Grey dashed = PLACEHOLDER (not known yet). Solid = from KITT's firmware/BOM notes, "
              "NOT checked against the layout."),
}
BANNER_H = 50
Point = Tuple[int, int]


class SystemError_(ValueError):
    """kitt-system.toml cannot be read or does not make sense."""


@dataclass(frozen=True)
class DeviceElec:
    """Electrical facts about a device, for Cirkitt Designer's checks. None = not recorded."""
    supply_v: Optional[float] = None     # a supply's output voltage
    supply_a: Optional[float] = None     # a supply's current rating
    draw_a: Optional[float] = None       # what the device itself draws, worst case
    regulator_v: Optional[float] = None  # output of its own linear regulator (an Arduino's 5 V)
    regulator_w: Optional[float] = None  # that regulator's safe dissipation, as cited


@dataclass(frozen=True)
class LinkElec:
    """Electrical facts about a link (one wire or wire pair), for Cirkitt Designer. None or "" =
    not recorded. Lengths are one way, in metres."""
    net: str = ""                        # dc | ac | dcc | logic
    volts: Optional[float] = None        # nominal; for dcc the peak track voltage
    awg: Optional[int] = None
    colour: str = ""                     # insulation colour(s) as bought, e.g. "red/black"
    length_m: Optional[float] = None
    bundle: Optional[int] = None         # current-carrying wires sharing the bundle or cable
    current_a: Optional[float] = None    # expected running current, if measured or known
    fuse_a: Optional[float] = None
    trip_a: Optional[float] = None       # the booster output's short-circuit trip current
    resistor_ohm: Optional[float] = None
    resistor_w: Optional[float] = None
    led_vf: Optional[float] = None
    led_if_a: Optional[float] = None
    pin_limit_a: Optional[float] = None  # the driving pin's recommended limit
    into: str = ""                       # on a power link into a device with a regulator: which
                                         # input it feeds, "regulator" (VIN/barrel) or "rail" (5V pin, USB)


NETS = ("dc", "ac", "dcc", "logic")
INPUTS = ("regulator", "rail")
NO_DEVICE_ELEC, NO_LINK_ELEC = DeviceElec(), LinkElec()


@dataclass(frozen=True)
class Device:
    id: str
    title: str
    spec: str
    kind: str
    status: str
    x: int
    y: int
    w: int = 190
    h: int = 60
    live: str = ""
    sensor: bool = False
    notes: Tuple[str, ...] = ()
    elec: DeviceElec = NO_DEVICE_ELEC

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.x + self.w and self.y <= py <= self.y + self.h


@dataclass(frozen=True)
class Link:
    src: str
    dst: str
    kind: str
    name: str
    label: str
    status: str
    live: str = ""
    via: Tuple[Point, ...] = ()
    elec: LinkElec = NO_LINK_ELEC


@dataclass(frozen=True)
class System:
    title: str
    width: int
    height: int
    devices: Dict[str, Device]
    links: Tuple[Link, ...]

    def links_of(self, device: str) -> List[Link]:
        return [link for link in self.links if device in (link.src, link.dst)]


@dataclass
class Health:
    health: str
    text: str = ""
    facts: List[str] = field(default_factory=list)


def _str(raw: dict, key: str, where: str, default: Optional[str] = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str) or (default is None and not value):
        raise SystemError_(f"{where}: {key} must be text")
    return value


def _int(raw: dict, key: str, where: str, default: Optional[int] = None) -> int:
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise SystemError_(f"{where}: {key} must be a whole number")
    return value


def _live_ok(live: str, where: str) -> str:
    if live and live not in LIVE_KEYS and not live.startswith("occ:"):
        raise SystemError_(f"{where}: live {live!r} is not one of {', '.join(LIVE_KEYS)} or occ:<channel>")
    return live


def _amount(raw: dict, key: str, where: str) -> Optional[float]:
    """An optional positive number (int or float), None when absent."""
    if key not in raw:
        return None
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise SystemError_(f"{where}: {key} must be a number above 0")
    return float(value)


def _device_elec(raw: dict, where: str) -> DeviceElec:
    return DeviceElec(_amount(raw, "supply_v", where), _amount(raw, "supply_a", where),
                      _amount(raw, "draw_a", where), _amount(raw, "regulator_v", where),
                      _amount(raw, "regulator_w", where))


def _link_elec(raw: dict, where: str) -> LinkElec:
    net = _str(raw, "net", where, "")
    if net and net not in NETS:
        raise SystemError_(f"{where}: net must be one of {', '.join(NETS)}")
    awg = raw.get("awg")
    if awg is not None and (not isinstance(awg, int) or isinstance(awg, bool) or awg not in cw.GAUGES):
        raise SystemError_(f"{where}: awg must be one of {', '.join(map(str, cw.GAUGES))}")
    bundle = raw.get("bundle")
    if bundle is not None and (isinstance(bundle, bool) or not isinstance(bundle, int) or bundle < 1):
        raise SystemError_(f"{where}: bundle must be a whole number of wires, 1 or more")
    into = _str(raw, "into", where, "")
    if into and into not in INPUTS:
        raise SystemError_(f"{where}: into must be one of {', '.join(INPUTS)}")
    return LinkElec(net, _amount(raw, "volts", where), awg, _str(raw, "colour", where, ""),
                    _amount(raw, "length_m", where), bundle, _amount(raw, "current_a", where),
                    _amount(raw, "fuse_a", where), _amount(raw, "trip_a", where),
                    _amount(raw, "resistor_ohm", where), _amount(raw, "resistor_w", where),
                    _amount(raw, "led_vf", where), _amount(raw, "led_if_a", where),
                    _amount(raw, "pin_limit_a", where), into)


def parse_system(data: dict) -> System:
    if data.get("schema_version") != 1:
        raise SystemError_("schema_version must be 1")
    width, height = _int(data, "width", "top"), _int(data, "height", "top")
    devices: Dict[str, Device] = {}
    for i, raw in enumerate(data.get("devices", ())):
        where = f"devices[{i}]"
        ident = _str(raw, "id", where)
        if ident in devices:
            raise SystemError_(f"{where}: id {ident!r} is used twice")
        status = _str(raw, "status", where)
        kind = _str(raw, "kind", where)
        if status not in (KNOWN, PLACEHOLDER) or kind not in KINDS:
            raise SystemError_(f"{where}: status must be known/placeholder and kind one of {', '.join(KINDS)}")
        notes = raw.get("notes", [])
        if not isinstance(notes, list) or not all(isinstance(n, str) for n in notes):
            raise SystemError_(f"{where}: notes must be a list of text")
        device = Device(ident, _str(raw, "title", where), _str(raw, "spec", where, ""), kind, status,
                        _int(raw, "x", where), _int(raw, "y", where), _int(raw, "w", where, 190),
                        _int(raw, "h", where, 60), _live_ok(_str(raw, "live", where, ""), where),
                        bool(raw.get("sensor", False)), tuple(notes), _device_elec(raw, where))
        if device.x + device.w > width or device.y < BANNER_H or device.y + device.h > height:
            raise SystemError_(f"{where}: {ident} is outside the drawing")
        devices[ident] = device
    links = []
    for i, raw in enumerate(data.get("links", ())):
        where = f"links[{i}]"
        src, dst = _str(raw, "from", where), _str(raw, "to", where)
        if src not in devices or dst not in devices:
            raise SystemError_(f"{where}: {src} -> {dst} names a device that is not listed")
        kind, status = _str(raw, "kind", where), _str(raw, "status", where)
        if kind not in LINK_KINDS or status not in (KNOWN, PLACEHOLDER):
            raise SystemError_(f"{where}: kind must be power/logic and status known/placeholder")
        via = raw.get("via", [])
        if not isinstance(via, list) or not all(isinstance(p, list) and len(p) == 2
                                                and all(isinstance(v, int) for v in p) for p in via):
            raise SystemError_(f"{where}: via must be a list of [x, y] points")
        links.append(Link(src, dst, kind, _str(raw, "name", where), _str(raw, "label", where), status,
                          _live_ok(_str(raw, "live", where, ""), where), tuple((p[0], p[1]) for p in via),
                          _link_elec(raw, where)))
    return System(_str(data, "title", "top"), width, height, devices, tuple(links))


def load_system(path=DEFAULT_SYSTEM) -> System:
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SystemError_(f"cannot read {path}: {exc}") from exc
    return parse_system(data)


def device_at(system: System, x: float, y: float) -> Optional[str]:
    """The device drawn at (x, y) in drawing units, for clicks."""
    for device in system.devices.values():
        if device.contains(x, y):
            return device.id
    return None


# -- routing --------------------------------------------------------------------------------

def _clamp(value: float, low: float, high: float) -> int:
    return int(max(low, min(high, value)))


def _anchor(d: Device, toward: Point) -> Point:
    """Where a line toward ``toward`` leaves the box: a side facing it, as near to it as fits."""
    px, py = toward
    if px < d.x or px > d.x + d.w:
        return (d.x if px < d.x else d.x + d.w, _clamp(py, d.y + 8, d.y + d.h - 8))
    return (_clamp(px, d.x + 8, d.x + d.w - 8), d.y if py < d.y else d.y + d.h)


def _centre(d: Device) -> Point:
    return (d.x + d.w // 2, d.y + d.h // 2)


def route(system: System, link: Link) -> List[Point]:
    """The line's corner points, all segments horizontal or vertical."""
    src, dst = system.devices[link.src], system.devices[link.dst]
    if link.via:
        points = [_anchor(src, link.via[0]), *link.via, _anchor(dst, link.via[-1])]
    else:
        start, end = _anchor(src, _centre(dst)), _anchor(dst, _centre(src))
        if start[0] in (src.x, src.x + src.w):          # leaves a side: bend half way across
            mid = (start[0] + end[0]) // 2
            points = [start, (mid, start[1]), (mid, end[1]), end]
        else:                                            # leaves top or bottom: bend half way down
            mid = (start[1] + end[1]) // 2
            points = [start, (start[0], mid), (end[0], mid), end]
    out: List[Point] = [points[0]]
    for p in points[1:]:
        last = out[-1]
        if p[0] != last[0] and p[1] != last[1]:
            out.append((p[0], last[1]))                  # horizontal first
        if p != out[-1]:
            out.append(p)
    return out


# -- live status ----------------------------------------------------------------------------

def _age(fmt_age, now: float, ts: Optional[float]) -> str:
    return fmt_age(now - ts) if ts is not None else "never"


def live_health(state, now: float, fmt_age, stale_s: float = 5.0) -> Dict[str, Health]:
    """Health per live key, from a link_monitor.MonitorState (duck-typed, so this module does not
    import the monitor). Only what a board said counts."""
    out: Dict[str, Health] = {}
    usb = "usbmon on" if state.usb is not None and state.usb.healthy else "usbmon off"
    out["pi"] = Health(OK, f"KITT LINK running · {usb}", [f"CSB1 USB capture: {usb}"])

    power = state.last.power
    view, reason = state.board_view("csb1", power)
    heard = state.last_ts.get("csb1")
    alerts = state.sensors.faults("csb1")
    if alerts:
        csb1 = Health(FAULT, f"{alerts[0]}")
    elif view == "live":
        csb1 = Health(OK, f"power {power.value} · heard {_age(fmt_age, now, heard)}")
    elif view == "waiting":
        csb1 = Health(WAITING, "watching, no report yet")
    else:
        csb1 = Health(STALE, f"not visible: {reason}")
    csb1.facts = [f"Link: {'watched' if view != 'blind' else 'NOT VISIBLE (' + reason + ')'}",
                  f"Track power: {power.value if power else 'not seen'}",
                  f"Last heard: {_age(fmt_age, now, heard)}"]
    out["csb1"] = csb1

    heard = state.sensors.heard_ts("rfid")
    if heard is None:
        mega = Health(WAITING, "nothing heard yet")
    elif now - heard > stale_s:
        mega = Health(STALE, f"silent for {fmt_age(now - heard)}")
    else:
        mega = Health(OK, f"heard {fmt_age(now - heard)}")
    mega.facts = [f"Last line: {_age(fmt_age, now, heard)}",
                  "Sends OCC lines once a second, so silence over "
                  f"{stale_s:.0f} s means the link or the sketch stopped"]
    firmware = getattr(state, "firmware", None)
    if firmware is not None:
        for device, checks in (("csb1", (firmware.csb1(now), firmware.csb1_sketch(now))), ("mega", (firmware.mega(now),))):
            health = csb1 if device == "csb1" else mega
            for check in checks:
                health.facts.append(f"{check.name}: {check.text}")
                if check.attention and health.health == OK:     # a different sketch: amber, not red
                    health.health = STALE
                    health.text = f"{health.text} · {check.name.lower()}: {check.short.lower()}"
    out["mega"] = mega

    tag = state.last.tag
    out["rfid"] = Health(OK if tag else WAITING,
                         f"last tag {tag.value} {fmt_age(now - tag.ts)}" if tag else "no tag read yet",
                         [f"Last tag: {tag.value if tag else 'none'}"])

    layout = state.layout
    main_alert = state.sensors.faults("csb1", "A")
    main_current = state.sensors.reading("current:A")
    track_power = power.value if power else "not seen"
    main_text = f"power {track_power}" + (f" · {main_current.value}" if main_current else "")
    out["track:main"] = Health(FAULT if main_alert else OK if view == "live" else STALE if view == "blind" else WAITING,
                               main_alert[0] if main_alert else main_text,
                               [f"Power: {track_power}",
                                f"Current at last power-on: {main_current.value if main_current else 'not seen'}"])
    if layout is not None:
        out["track:main"].facts += [f"{title}: {block_state}{'  ' + train if train else ''}"
                                    for title, block_state, _, train in layout.block_lines()]
        prog = layout.prog_state() if layout.diagram.prog is not None else "unknown"
        text = {"LOCO": f"{layout.prog_text()} on it", "empty": "empty"}.get(prog, "unknown")
        out["track:prog"] = Health(OK if prog != "unknown" else WAITING, text,
                                   [f"On it: {text} ({layout.prog.how or 'no report'})"])
        aspects = layout.signal_aspects()
        counts = {a: sum(1 for v in aspects.values() if v == a) for a in ("green", "yellow", "red")}
        out["signals"] = Health(UNWATCHED, ", ".join(f"{n} {a}" for a, n in counts.items() if n) or "none",
                                ["Computed by KITT LINK from the blocks; the real lamps are not read back."])
        for name, channel in layout.diagram.mega_channels.items():
            seen = state.sensors.reading(f"occ:{channel}")
            if seen is None:
                health = Health(WAITING, "no report yet")
            elif now - seen.ts > stale_s:
                health = Health(STALE, f"was {seen.value} {fmt_age(now - seen.ts)}")
            else:
                health = Health(OK, f"{layout.diagram.blocks[name].title}: {seen.value}")
            health.facts = [f"Block: {layout.diagram.blocks[name].title}", f"Mega channel: {channel}",
                            f"Last report: {seen.value + ' ' + fmt_age(now - seen.ts) if seen else 'none'}"]
            out[f"occ:{channel}"] = health
    else:
        out["track:prog"] = Health(WAITING, "no layout loaded")
    return out


def device_health(system: System, live: Dict[str, Health]) -> Dict[str, Health]:
    out = {}
    for device in system.devices.values():
        if device.status == PLACEHOLDER:
            out[device.id] = Health(PLACEHOLDER, "PLACEHOLDER")
        elif device.live:
            out[device.id] = live.get(device.live, Health(WAITING, "no report yet"))
        else:
            out[device.id] = Health(UNWATCHED, "not watched by KITT LINK")
    return out


def link_health(link: Link, live: Dict[str, Health]) -> str:
    if link.status == PLACEHOLDER:
        return PLACEHOLDER
    if link.live and link.live in live:
        return live[link.live].health
    return UNWATCHED


def details(system: System, ident: str, health: Optional[Health]) -> List[Tuple[str, str]]:
    """(style, text) lines for the panel beside the System page: style is "title", "label",
    "placeholder" or ""."""
    d = system.devices[ident]
    lines: List[Tuple[str, str]] = [("title", d.title)]
    if d.spec:
        lines.append(("", d.spec))
    if d.status == PLACEHOLDER:
        lines.append(("placeholder", "PLACEHOLDER: not known yet. Nothing here has been checked."))
    else:
        lines.append(("", "From KITT's firmware/BOM notes, not checked against the layout."))
    if health is not None and d.status != PLACEHOLDER:
        lines.append(("label", f"NOW: {HEALTH_WORDS[health.health]}"))
        if health.text:
            lines.append(("", health.text))
        lines += [("", fact) for fact in health.facts]
    if d.notes:
        lines.append(("label", "NOTES"))
        lines += [("", note) for note in d.notes]
    connections = system.links_of(ident)
    if connections:
        lines.append(("label", "CONNECTIONS"))
        for link in connections:
            other = system.devices[link.dst if link.src == ident else link.src].title
            arrow = "->" if link.src == ident else "<-"
            style = "placeholder" if link.status == PLACEHOLDER else ""
            tag = "PLACEHOLDER " if link.status == PLACEHOLDER else ""
            lines.append((style, f"{tag}{link.kind} {arrow} {other}: {link.label}"))
    return lines


# -- drawing --------------------------------------------------------------------------------

def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _text(x: float, y: float, text: str, size: int = 12, fill: str = INK, weight: str = "normal",
          anchor: str = "start", italic: bool = False) -> str:
    style = ' font-style="italic"' if italic else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
            f'text-anchor="{anchor}"{style}>{_esc(text)}</text>')


def _label_at(points: Sequence[Point]) -> Point:
    """Middle of the longest segment."""
    best, length = (points[0], points[-1]), -1
    for a, b in zip(points, points[1:]):
        size = abs(a[0] - b[0]) + abs(a[1] - b[1])
        if size > length:
            best, length = (a, b), size
    (ax, ay), (bx, by) = best
    return ((ax + bx) // 2, (ay + by) // 2)


def render_svg(system: System, mode: str, health: Optional[Dict[str, Health]] = None,
               live: Optional[Dict[str, Health]] = None, selected: Optional[str] = None,
               schedule: bool = True) -> str:
    """The drawing for ``mode`` ("system", "power" or "logic"). ``health`` colours the devices
    (System page); without it every device is drawn by its status only. ``schedule``: put the wire
    schedule under a wiring drawing (the window shows it as a table instead)."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    live = live or {}
    height = drawing_height(system, mode) if schedule else system.height
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {system.width} {height}" '
           f'width="{system.width}" height="{height}" font-family="DejaVu Sans, sans-serif">',
           f'<rect x="0" y="0" width="{system.width}" height="{height}" fill="#FFFFFF"/>']
    title, sub = BANNERS[mode]
    banner = "#FFF1D6" if mode != "system" else "#E8F1FB"
    edge = "#B45309" if mode != "system" else LOGIC_BLUE
    out.append(f'<rect x="4" y="4" width="{system.width - 8}" height="{BANNER_H - 10}" fill="{banner}" '
               f'stroke="{edge}" stroke-width="2" rx="4"/>')
    out.append(_text(14, 22, title, 15, edge, "bold"))
    out.append(_text(14, 38, sub, 12, INK))

    kinds = LINK_KINDS if mode == "system" else (mode,)
    used = {d for link in system.links if link.kind in kinds for d in (link.src, link.dst)}
    tags = []
    for number, link in wire_numbers(system, mode):
        points = route(system, link)
        state = link_health(link, live)
        if link.status == PLACEHOLDER:
            colour, dash = PLACEHOLDER_GREY, ' stroke-dasharray="7 5"'
        else:
            colour = POWER_RED if link.kind == "power" else LOGIC_BLUE
            dash = ' stroke-dasharray="2 3"' if mode == "system" and state in (STALE, WAITING) else ""
        path = " ".join(f"{x},{y}" for x, y in points)
        out.append(f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="2.5"{dash} '
                   f'data-link="{_esc(link.src)}-{_esc(link.dst)}-{link.kind}"/>')
        out.append(f'<circle cx="{points[-1][0]}" cy="{points[-1][1]}" r="3" fill="{colour}"/>')
        if number:
            tags.append((_label_at(points), number, colour))

    for device in system.devices.values():
        if device.status == PLACEHOLDER:
            state = PLACEHOLDER
        elif health is not None:
            state = health[device.id].health
        else:
            state = UNWATCHED
        fill, stroke = FILLS[state], EDGES[state]
        dash = ' stroke-dasharray="7 5"' if device.status == PLACEHOLDER else ""
        faded = ' opacity="0.45"' if mode != "system" and device.id not in used else ""
        width = 4 if device.id == selected else 2
        stroke = LOGIC_BLUE if device.id == selected else stroke
        out.append(f'<g data-device="{_esc(device.id)}"{faded}>')
        out.append(f'<rect x="{device.x}" y="{device.y}" width="{device.w}" height="{device.h}" rx="6" '
                   f'fill="{fill}" stroke="{stroke}" stroke-width="{width}"{dash}/>')
        cx = device.x + 8
        title_colour = PLACEHOLDER_GREY if device.status == PLACEHOLDER else INK
        out.append(_text(cx, device.y + 17, device.title, 13, title_colour, "bold"))
        if device.status == PLACEHOLDER:
            out.append(_text(device.x + device.w - 6, device.y + device.h - 6, "PLACEHOLDER", 8,
                             PLACEHOLDER_GREY, "bold", "end"))
        second = device.spec
        if mode == "system" and health is not None and device.status != PLACEHOLDER:
            second = health[device.id].text or device.spec
        if device.h >= 56:
            out.append(_text(cx, device.y + 34, device.spec, 11, DIM, italic=device.status == PLACEHOLDER))
            if mode == "system" and device.status != PLACEHOLDER:
                out.append(_text(cx, device.y + 51, _fit(second, device.w), 11, EDGES[state], "bold"))
        else:
            out.append(_text(cx, device.y + 34, _fit(second, device.w), 11,
                             EDGES[state] if mode == "system" and device.status != PLACEHOLDER else DIM,
                             "bold" if mode == "system" and device.status != PLACEHOLDER else "normal",
                             italic=device.status == PLACEHOLDER))
        out.append("</g>")
    for (x, y), number, colour in tags:     # wire numbers on top of everything
        out.append(f'<rect x="{x - 14}" y="{y - 9}" width="28" height="17" rx="8" fill="#FFFFFF" '
                   f'stroke="{colour}" stroke-width="1.5"/>')
        out.append(_text(x, y + 4, number, 11, colour, "bold", "middle"))
    out.append(_legend(system, mode))
    if mode != "system" and schedule:
        out.append(_schedule(system, mode))
    out.append("</svg>")
    return "\n".join(out)


SCHEDULE_ROW = 17


def wire_numbers(system: System, mode: str) -> List[Tuple[str, Link]]:
    """The links drawn in ``mode``, each with its wire number ("P1", "L3"; "" on the System page)."""
    kinds = LINK_KINDS if mode == "system" else (mode,)
    links = [link for link in system.links if link.kind in kinds]
    if mode == "system":
        return [("", link) for link in links]
    prefix = "P" if mode == "power" else "L"
    return [(f"{prefix}{i}", link) for i, link in enumerate(links, 1)]


def schedule_rows(system: System, mode: str) -> List[Tuple[str, str, str, str, str, bool]]:
    """(number, from, to, what, status, placeholder) per wire in a wiring drawing."""
    rows = []
    for number, link in wire_numbers(system, mode):
        placeholder = link.status == PLACEHOLDER
        rows.append((number, system.devices[link.src].title, system.devices[link.dst].title, link.label,
                     "PLACEHOLDER" if placeholder else "from notes, not checked", placeholder))
    return rows


def drawing_height(system: System, mode: str) -> int:
    if mode == "system":
        return system.height
    return system.height + 56 + SCHEDULE_ROW * len(wire_numbers(system, mode))


def _schedule(system: System, mode: str) -> str:
    """The wire schedule under a wiring drawing: number, from, to, what, status."""
    x, y = 20, system.height + 10
    cols = (x, x + 50, x + 250, x + 450, x + 1080)
    parts = [f'<g data-schedule="{mode}">',
             f'<line x1="{x}" y1="{y}" x2="{system.width - 20}" y2="{y}" stroke="{DIM}"/>']
    head = y + 18
    for col, word in zip(cols, ("No.", "From", "To", "What (pins, voltage, wire)", "Status")):
        parts.append(_text(col, head, word, 11, DIM, "bold"))
    for i, (number, link) in enumerate(wire_numbers(system, mode)):
        ty = head + SCHEDULE_ROW * (i + 1)
        placeholder = link.status == PLACEHOLDER
        ink = PLACEHOLDER_GREY if placeholder else INK
        colour = PLACEHOLDER_GREY if placeholder else POWER_RED if link.kind == "power" else LOGIC_BLUE
        cells = (number, system.devices[link.src].title, system.devices[link.dst].title, link.label,
                 "PLACEHOLDER" if placeholder else "from notes, not checked")
        for j, (col, text) in enumerate(zip(cols, cells)):
            parts.append(_text(col, ty, text, 11, colour if j in (0, 4) else ink,
                               "bold" if j == 0 or (j == 4 and placeholder) else "normal", italic=placeholder and j == 3))
    parts.append("</g>")
    return "".join(parts)


def _fit(text: str, width: int, size: int = 11) -> str:
    room = max(4, int((width - 14) / (size * 0.6)))
    return text if len(text) <= room else text[: room - 1] + "…"


def _legend(system: System, mode: str) -> str:
    x, y = 20, system.height - 150
    rows = []
    if mode in ("system", "power"):
        rows.append((POWER_RED, "", "power"))
    if mode in ("system", "logic"):
        rows.append((LOGIC_BLUE, "", "logic / data"))
    rows.append((PLACEHOLDER_GREY, "7 5", "PLACEHOLDER: not known yet"))
    if mode == "system":
        rows.append((None, "", ""))
        for state in (OK, STALE, FAULT, WAITING, UNWATCHED):
            rows.append((EDGES[state], "box", HEALTH_WORDS[state]))
    parts = [f'<g data-legend="{mode}">']
    for i, (colour, dash, text) in enumerate(rows):
        ty = y + i * 16
        if colour is None:
            continue
        if dash == "box":
            parts.append(f'<rect x="{x}" y="{ty - 9}" width="22" height="11" rx="2" fill="#FFFFFF" '
                         f'stroke="{colour}" stroke-width="2"/>')
        else:
            extra = f' stroke-dasharray="{dash}"' if dash else ""
            parts.append(f'<line x1="{x}" y1="{ty - 4}" x2="{x + 22}" y2="{ty - 4}" stroke="{colour}" '
                         f'stroke-width="2.5"{extra}/>')
        parts.append(_text(x + 30, ty, text, 11, INK))
    parts.append("</g>")
    return "".join(parts)


def static_drawings(system: System) -> Dict[str, str]:
    return {DRAWINGS[mode]: render_svg(system, mode) for mode in MODES}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--system", default=str(DEFAULT_SYSTEM), help="the system TOML")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="write the drawings next to the TOML")
    group.add_argument("--check", action="store_true", help="exit 1 if the drawings are out of date")
    args = p.parse_args(argv)
    try:
        system = load_system(args.system)
    except SystemError_ as exc:
        print(exc, file=sys.stderr)
        return 2
    folder = pathlib.Path(args.system).parent
    stale = []
    for name, svg in static_drawings(system).items():
        path = folder / name
        if args.write:
            path.write_text(svg + "\n", encoding="utf-8")
            print(f"wrote {path}")
        elif not path.exists() or path.read_text(encoding="utf-8") != svg + "\n":
            stale.append(name)
    if stale:
        print(f"out of date: {', '.join(stale)}; run python3 -m services.pi_services.link_system --write",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
