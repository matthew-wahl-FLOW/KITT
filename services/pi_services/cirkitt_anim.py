"""Cirkitt Designer's animated current view (Falstad-style; docs/cirkitt-designer.md 5.2): the maths,
without GTK, so it is tested on its own. The drawing (cirkitt_gui.py) asks this module where the
dots are and what colour each wire is.

- **Dots** move along each wire in the direction conventional current flows, at a speed that grows
  with the logarithm of the current, so 5 mA and 3 A are both visible. The speed slider multiplies it.
  No current, no dots.
- **Voltage colour**: a wire is shaded from red (negative) through grey (0 V) to green (positive), by
  the mean of its two ends' voltages over the largest voltage in the circuit.
- **Current colour**: a wire is shaded by its current against its gauge's 60 degC rating: grey when
  far below, amber near it, red above it (unknown gauge: blue for "flowing, rating unknown").

These are advice pictures of the DC solution (cirkitt_circuit.py), not measurements.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_wire as cw

Point = Tuple[float, float]
RGB = Tuple[float, float, float]
DOT_SPACING = 16.0            # drawing units between dots on a wire
BASE_SPEED = 30.0             # drawing units per second for 1 mA at slider 1.0
MIN_AMPS = 1e-6               # below this nothing moves
GREY: RGB = (0.62, 0.62, 0.62)
GREEN: RGB = (0.10, 0.65, 0.20)
RED: RGB = (0.85, 0.15, 0.15)
AMBER: RGB = (0.95, 0.60, 0.05)
BLUE: RGB = (0.20, 0.45, 0.85)
COLOUR_MODES = ("as built", "voltage", "current")


def speed(amps: float, slider: float = 1.0) -> float:
    """Signed drawing units per second along the wire's points (positive: from its first point on)."""
    if abs(amps) < MIN_AMPS:
        return 0.0
    magnitude = BASE_SPEED * slider * (1.0 + math.log10(abs(amps) / 1e-3)) if abs(amps) >= 1e-3 else \
        BASE_SPEED * slider * abs(amps) / 1e-3
    return math.copysign(max(magnitude, 0.0), amps)


def polyline_length(points: Sequence[Point]) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:]))


def point_at(points: Sequence[Point], distance: float) -> Point:
    """The point ``distance`` along the polyline (clamped to its ends)."""
    if distance <= 0:
        return points[0]
    for a, b in zip(points, points[1:]):
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if distance <= seg and seg > 0:
            t = distance / seg
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        distance -= seg
    return points[-1]


def dots(points: Sequence[Point], phase: float, spacing: float = DOT_SPACING) -> List[Point]:
    """Dot centres along the wire for a phase (drawing units, any value; it wraps by ``spacing``)."""
    length = polyline_length(points)
    if length <= 0:
        return []
    offset = phase % spacing
    out = []
    d = offset
    while d <= length:
        out.append(point_at(points, d))
        d += spacing
    return out


def advance(phases: Dict[str, float], wire_amps: Dict[str, float], seconds: float, slider: float = 1.0
            ) -> Dict[str, float]:
    """Move every wire's phase on by its speed for ``seconds`` (kept within one spacing)."""
    return {wire: (phases.get(wire, 0.0) + speed(amps, slider) * seconds) % DOT_SPACING
            for wire, amps in wire_amps.items()}


def _mix(a: RGB, b: RGB, t: float) -> RGB:
    if t <= 0:
        return a
    if t >= 1:
        return b
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def voltage_rgb(volts: Optional[float], full_scale: float) -> RGB:
    """Grey at 0 V, green towards +full_scale, red towards -full_scale; grey when unknown."""
    if volts is None or full_scale <= 0:
        return GREY
    t = volts / full_scale
    return _mix(GREY, GREEN, t) if t >= 0 else _mix(GREY, RED, -t)


def current_rgb(amps: Optional[float], awg: Optional[int]) -> RGB:
    if amps is None or abs(amps) < MIN_AMPS:
        return GREY
    if awg is None:
        return BLUE
    low, _high = cw.ampacity(awg)
    share = abs(amps) / low
    if share <= 0.5:
        return _mix(GREY, AMBER, share / 0.5 * 0.4)
    if share <= 1.0:
        return _mix(AMBER, RED, (share - 0.5) / 0.5 * 0.5)
    return RED


def wire_colours(mode: str, wires, wire_amps: Dict[str, float], pin_volts: Dict[Tuple[str, str], float]
                 ) -> Dict[str, RGB]:
    """Wire id -> colour for ``mode`` ("as built" gives {}: the drawing keeps insulation colours)."""
    if mode == "voltage":
        known = [abs(v) for v in pin_volts.values()]
        full = max(known, default=0.0)
        out = {}
        for wire in wires:
            ends = [pin_volts.get(wire.a), pin_volts.get(wire.b)]
            ends = [v for v in ends if v is not None]
            out[wire.id] = voltage_rgb(sum(ends) / len(ends) if ends else None, full)
        return out
    if mode == "current":
        return {wire.id: current_rgb(wire_amps.get(wire.id), wire.awg) for wire in wires}
    return {}
