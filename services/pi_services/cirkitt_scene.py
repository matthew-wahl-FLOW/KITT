"""Where Cirkitt Designer draws things: boxes for placed parts, pins on their sides, wires between
them, and what a click at a point hits. Pure geometry, so it is tested without a window.

System devices sit where kitt-system.toml puts them (the System page's layout); a wiring-only item
(a gapped rail, a terminal strip) sits beside the first system device it is wired to. A box shows
only the pins that are wired. Each wire leaves its pin sideways and bends once, half way.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from services.pi_services import cirkitt_model as cm
from services.pi_services import link_system as ls

Point = Tuple[float, float]
PIN_STEP = 18.0
BOX_HEAD = 34.0
STUB = 14.0
MARGIN = 20.0
# Insulation colours by name -> RGB (0..1). Unknown names are drawn grey.
COLOURS: Dict[str, Tuple[float, float, float]] = {
    "red": (0.78, 0.16, 0.16), "black": (0.13, 0.13, 0.13), "white": (0.72, 0.72, 0.72),
    "yellow": (0.85, 0.68, 0.0), "green": (0.10, 0.50, 0.22), "blue": (0.08, 0.40, 0.75),
    "orange": (0.90, 0.45, 0.05), "brown": (0.45, 0.28, 0.12), "grey": (0.55, 0.55, 0.55),
    "gray": (0.55, 0.55, 0.55), "purple": (0.45, 0.20, 0.60), "violet": (0.45, 0.20, 0.60),
}
UNKNOWN_RGB = (0.62, 0.62, 0.62)


@dataclass
class PinMark:
    name: str
    at: Point            # where the wire attaches (on the box edge)
    left: bool           # on the box's left side


@dataclass
class Box:
    place: str
    title: str
    ref: str
    part: str
    x: float
    y: float
    w: float
    h: float
    placeholder: bool
    pins: Dict[str, PinMark] = field(default_factory=dict)
    stage: str = ""            # the device inventory's stage for this place, "" when it has no item

    def contains(self, p: Point) -> bool:
        return self.x <= p[0] <= self.x + self.w and self.y <= p[1] <= self.y + self.h


@dataclass
class Trace:
    wire: str
    points: List[Point]
    rgb: Tuple[float, float, float]
    dashed: bool
    width: float
    label: str


@dataclass
class Scene:
    boxes: Dict[str, Box]
    traces: List[Trace]
    width: float          # the drawing's extent, from (left, top)
    height: float
    left: float = 0.0
    top: float = 0.0


def wire_rgb(colour: str) -> Tuple[float, float, float]:
    """The first colour named ("red/black" -> red); grey when none is recorded or known."""
    first = colour.replace(",", "/").split("/")[0].strip().lower()
    return COLOURS.get(first, UNKNOWN_RGB)


def wire_width(awg: Optional[int]) -> float:
    """Heavier gauge, wider line: 30 AWG 1 px ... 10 AWG 6 px; unknown 1.5 px."""
    return 1.5 if awg is None else 1.0 + (30 - awg) * 0.25


def _used_pins(wiring: cm.Wiring) -> Dict[str, List[str]]:
    used: Dict[str, List[str]] = {}
    for wire in wiring.wires:
        for place, pin in (wire.a, wire.b):
            names = used.setdefault(place, [])
            if pin not in names:
                names.append(pin)
    return used


def build_scene(wiring: cm.Wiring, stages: Optional[Dict[str, str]] = None) -> Scene:
    """``stages``: place id -> the inventory's stage, shown as a badge on the box."""
    stages = stages or {}
    used = _used_pins(wiring)
    boxes: Dict[str, Box] = {}
    system = wiring.system
    for place in wiring.places.values():
        count = len(used.get(place.id, []))
        device = system.devices.get(place.id) if place.system else None
        w = float(device.w) if device else 190.0
        h = max(float(device.h) if device else 60.0, BOX_HEAD + PIN_STEP * count + 6)
        x, y = (float(device.x), float(device.y)) if device else (0.0, 0.0)
        boxes[place.id] = Box(place.id, place.title, place.ref, place.part, x, y, w, h,
                              place.status == ls.PLACEHOLDER, stage=stages.get(place.id, ""))
    # System boxes grow with their wired pins: in a column (same x), push a box down below the one above
    # it instead of letting them overlap (the System page's positions, kept in order).
    by_x: Dict[float, List[Box]] = {}
    for box in boxes.values():
        if wiring.places[box.place].system:
            by_x.setdefault(box.x, []).append(box)
    for column in by_x.values():
        column.sort(key=lambda b: b.y)
        for above, below in zip(column, column[1:]):
            if below.y < above.y + above.h + 16.0:
                below.y = above.y + above.h + 16.0
    # Wiring-only items (a gapped rail, a bar's resistors and LEDs): in columns to the right of every system
    # box, one column per step away from the system devices, stacked in the order they were placed.
    right = max((b.x + b.w for b in boxes.values() if wiring.places[b.place].system), default=MARGIN)
    depth: Dict[str, int] = {p.id: 0 for p in wiring.places.values() if p.system}
    frontier = list(depth)
    while frontier:
        nxt = []
        for current in frontier:
            for wire in wiring.wires:
                ends = (wire.a[0], wire.b[0])
                if current in ends:
                    other = ends[1] if ends[0] == current else ends[0]
                    if other not in depth:
                        depth[other] = depth[current] + 1
                        nxt.append(other)
        frontier = nxt
    column_y: Dict[int, float] = {}
    widest: Dict[int, float] = {}
    for place in wiring.places.values():
        if not place.system:
            level = max(depth.get(place.id, 1), 1)
            widest[level] = max(widest.get(level, 0.0), boxes[place.id].w)
    column_x: Dict[int, float] = {}
    x = right + 60.0
    for level in sorted(widest):
        column_x[level] = x
        x += widest[level] + 60.0
    for place in wiring.places.values():
        if place.system:
            continue
        box = boxes[place.id]
        level = max(depth.get(place.id, 1), 1)
        box.x = column_x[level]
        box.y = column_y.get(level, MARGIN + ls.BANNER_H)
        column_y[level] = box.y + box.h + 14.0
    # Pins: on the side facing the box at the other end of their first wire.
    for place_id, names in used.items():
        box = boxes[place_id]
        sides: Dict[str, bool] = {}
        for name in names:
            for wire in wiring.wires:
                if (place_id, name) in (wire.a, wire.b):
                    other = wire.b if wire.a == (place_id, name) else wire.a
                    target = boxes[other[0]]
                    sides[name] = (target.x + target.w / 2) < (box.x + box.w / 2) if other[0] != place_id else False
                    break
        lefts = [n for n in names if sides.get(n)]
        rights = [n for n in names if not sides.get(n)]
        for column, left in ((lefts, True), (rights, False)):
            for i, name in enumerate(column):
                at = (box.x if left else box.x + box.w, box.y + BOX_HEAD + PIN_STEP * i + PIN_STEP / 2)
                box.pins[name] = PinMark(name, at, left)
    traces = []
    for wire in wiring.wires:
        a = boxes[wire.a[0]].pins[wire.a[1]]
        b = boxes[wire.b[0]].pins[wire.b[1]]
        a_out = (a.at[0] - STUB if a.left else a.at[0] + STUB, a.at[1])
        b_out = (b.at[0] - STUB if b.left else b.at[0] + STUB, b.at[1])
        mid = (a_out[0] + b_out[0]) / 2
        points = [a.at, a_out, (mid, a_out[1]), (mid, b_out[1]), b_out, b.at]
        label = " ".join(x for x in (wire.id, wire.net, f"{wire.awg} AWG" if wire.awg else "") if x)
        traces.append(Trace(wire.id, points, wire_rgb(wire.colour), wire.status == ls.PLACEHOLDER,
                            wire_width(wire.awg), label))
    xs = [b.x for b in boxes.values()] + [b.x + b.w for b in boxes.values()] + [p[0] for t in traces for p in t.points]
    ys = [b.y for b in boxes.values()] + [b.y + b.h for b in boxes.values()] + [p[1] for t in traces for p in t.points]
    if not xs:
        return Scene(boxes, traces, 0.0, 0.0)
    left, top = min(xs) - MARGIN, min(ys) - MARGIN
    return Scene(boxes, traces, max(xs) + MARGIN - left, max(ys) + MARGIN - top, left, top)


def _segment_distance(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == dy == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def hit(scene: Scene, p: Point, tolerance: float = 5.0) -> Optional[Tuple[str, str]]:
    """('wire', id) or ('place', id) at drawing point p; wires win over the box under them."""
    best: Optional[Tuple[float, str]] = None
    for trace in scene.traces:
        for a, b in zip(trace.points, trace.points[1:]):
            d = _segment_distance(p, a, b)
            if d <= tolerance and (best is None or d < best[0]):
                best = (d, trace.wire)
    if best is not None:
        return ("wire", best[1])
    for box in scene.boxes.values():
        if box.contains(p):
            return ("place", box.place)
    return None


def place_details(wiring: cm.Wiring, ident: str, item=None) -> List[str]:
    """``item``: the device inventory's item for this place (kitt_inventory.Item), if any."""
    place = wiring.places[ident]
    part = wiring.parts[place.part]
    lines = [f"{place.ref}  {place.title}", f"Part: {part.title} ({part.id})",
             "Status: " + {"placeholder": "PLACEHOLDER (not known yet)",
                           "known": "from notes, not checked"}.get(place.status, place.status)]
    if item is not None:
        lines.append(f"Stage: {item.stage}" + (f" ({item.stage_date})" if item.stage_date else "")
                     + f", inventory item {item.id}")
        if item.evidence:
            lines.append(f"Evidence: {item.evidence}")
        for use in item.pins:
            lines.append(f"Assigned: {use.item_pin or '?'} -> {use.board}:{use.pin} ({use.role}, {use.assigned})")
    else:
        lines.append("Stage: not in the device inventory")
    if part.datasheet:
        lines.append(f"Datasheet: {part.datasheet}")
    wired = [w for w in wiring.wires if ident in (w.a[0], w.b[0])]
    if wired:
        lines.append("Wires:")
        for wire in wired:
            mine, other = (wire.a, wire.b) if wire.a[0] == ident else (wire.b, wire.a)
            lines.append(f"  {wire.id}: {mine[1]} -> {wiring.places[other[0]].ref} {other[1]}"
                         + (f" ({wire.net})" if wire.net else ""))
    if place.pullups:
        lines.append("Pull-ups: " + ", ".join(place.pullups))
    lines += list(place.notes) + list(part.notes)
    return lines


def wire_details(wiring: cm.Wiring, ident: str) -> List[str]:
    wire = next(w for w in wiring.wires if w.id == ident)
    lines = [f"Wire {wire.id}", f"From: {cm.describe_pin(wiring, wire.a)}", f"To: {cm.describe_pin(wiring, wire.b)}",
             f"Net: {wire.net or 'not named'}",
             f"Colour: {wire.colour or 'not recorded'}",
             f"Gauge: {f'{wire.awg} AWG' if wire.awg else 'not recorded'}",
             f"Length: {wire.length_m:g} m" if wire.length_m else "Length: not recorded",
             "Status: " + ("PLACEHOLDER (not known yet)" if wire.status == ls.PLACEHOLDER else wire.status)]
    if wire.link:
        lines.append(f"Details the link {wire.link[0]} -> {wire.link[1]}")
    lines += list(wire.notes)
    return lines


def schedule_rows(wiring: cm.Wiring) -> List[Tuple[str, str, str, str, str, str, str, str]]:
    """(id, from, to, net, colour, gauge, length, status) per wire, for the wire schedule."""
    rows = []
    for w in wiring.wires:
        rows.append((w.id, cm.describe_pin(wiring, w.a), cm.describe_pin(wiring, w.b), w.net or "?",
                     w.colour or "?", f"{w.awg} AWG" if w.awg else "?", f"{w.length_m:g} m" if w.length_m else "?",
                     "PLACEHOLDER" if w.status == ls.PLACEHOLDER else w.status))
    return rows
