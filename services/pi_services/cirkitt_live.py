"""Cirkitt Designer's LIVE panel (docs/cirkitt-designer.md 5.5): the wiring coloured by what KITT LINK
already hears. READ ONLY.

LIVE reads KITT LINK's own in-memory state (link_monitor.MonitorState: the CSB1 tap and usbmon, the
mega_feed lines such as OCC and READY), through link_system.live_health and its SensorBook. It opens
no device, sends nothing to a board, and adds no traffic: it only looks at what is already there.

- **Parts**: a placed system device gets that device's health (OK, stale, FAULT, no report yet, not
  watched), as on the System page; a wiring-only item (a gapped rail) is "not watched".
- **Wires**: a wire that details a system link takes that link's health and text (track A: power and
  the current the CSB1 last reported); a wire with no link is "not watched".
- **Compare**: the CSB1 reports each track's current after power-on. Where the DC solution of the
  wiring (cirkitt_circuit) predicts a current for the same output, the two are set side by side; a big
  difference is a WARN. Where nothing was reported, or nothing can be predicted, it says so: "not
  known" is never filled in with a guess.

LIVE is not a safety device (CLAUDE.md): it never decides that power is off.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import cirkitt_model as cm
from services.pi_services import link_system as ls

HEALTH_RGB = {ls.OK: (0.10, 0.50, 0.22), ls.STALE: (0.71, 0.33, 0.04), ls.FAULT: (0.78, 0.16, 0.16),
              ls.WAITING: (0.55, 0.55, 0.55), ls.UNWATCHED: (0.75, 0.75, 0.75), ls.PLACEHOLDER: (0.62, 0.62, 0.62)}
HEALTH_ORDER = (ls.FAULT, ls.STALE, ls.WAITING, ls.OK, ls.UNWATCHED, ls.PLACEHOLDER)
_MA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*mA")
_TRACK_PORT_RE = re.compile(r"^TRACK_([A-H])_")
DIFFER_SHARE = 0.5          # measured and predicted differ by more than half ...
DIFFER_MIN_A = 0.05         # ... and by more than 50 mA: WARN


@dataclass
class Mark:
    health: str
    text: str
    facts: List[str] = field(default_factory=list)

    @property
    def rgb(self) -> Tuple[float, float, float]:
        return HEALTH_RGB.get(self.health, HEALTH_RGB[ls.WAITING])


@dataclass
class LiveView:
    places: Dict[str, Mark]
    wires: Dict[str, Mark]
    compare: List[Tuple[str, str, str]]          # (verdict: OK/WARN/NOT KNOWN, subject, text)
    measured_amps: Dict[str, float]              # track letter -> amps the CSB1 last reported


def measured_track_amps(state) -> Dict[str, float]:
    """Track letter -> the current the CSB1 last reported for it (its "<* TRACK A NORMAL ... mA *>"
    line after power-on), from KITT LINK's SensorBook. Only reported values; nothing else."""
    out: Dict[str, float] = {}
    for letter in "ABCDEFGH":
        reading = state.sensors.reading(f"current:{letter}")
        if reading is None:
            continue
        match = _MA_RE.search(reading.value)
        if match:
            out[letter] = float(match.group(1)) / 1000.0
    return out


def snapshot(wiring: cm.Wiring, state, now: float, fmt_age: Callable[[float], str], flows=None) -> LiveView:
    """``state``: KITT LINK's MonitorState (duck-typed). ``flows``: cirkitt_circuit.solve_dc(wiring), or
    None to skip the comparison."""
    live = ls.live_health(state, now, fmt_age)
    devices = ls.device_health(wiring.system, live)
    places: Dict[str, Mark] = {}
    for place in wiring.places.values():
        if place.system and place.id in devices:
            h = devices[place.id]
            places[place.id] = Mark(h.health, h.text, list(h.facts))
        else:
            places[place.id] = Mark(ls.UNWATCHED, "not watched by KITT LINK")
    links = {(l.src, l.dst): l for l in wiring.system.links}
    wires: Dict[str, Mark] = {}
    for wire in wiring.wires:
        link = links.get(wire.link) if wire.link else None
        if link is None:
            wires[wire.id] = Mark(ls.UNWATCHED, "not watched (no system link)")
        elif link.status == ls.PLACEHOLDER:
            wires[wire.id] = Mark(ls.PLACEHOLDER, "its link is a placeholder")
        elif link.live and link.live in live:
            h = live[link.live]
            wires[wire.id] = Mark(h.health, h.text, list(h.facts))
        else:
            wires[wire.id] = Mark(ls.UNWATCHED, "not watched by KITT LINK")
    measured = measured_track_amps(state)
    compare = _compare(wiring, measured, flows)
    return LiveView(places, wires, compare, measured)


def _compare(wiring: cm.Wiring, measured: Dict[str, float], flows) -> List[Tuple[str, str, str]]:
    out: List[Tuple[str, str, str]] = []
    for place in wiring.places.values():
        for port in wiring.part_of(place.id).drives:
            match = _TRACK_PORT_RE.match(port.plus)
            if not match:
                continue
            letter = match.group(1)
            subject = f"{place.ref} track {letter} ({port.plus}/{port.minus})"
            seen = measured.get(letter)
            predicted = None
            if flows is not None and not flows.error:
                predicted = flows.drive_amps.get(f"{place.id} {port.plus}/{port.minus}")
            loads_known = predicted is not None and abs(predicted) > 1e-9
            if seen is None and not loads_known:
                out.append(("NOT KNOWN", subject, "No current reported by the CSB1 yet, and none predicted (no draw "
                                                  "recorded on what it feeds)."))
            elif seen is None:
                out.append(("NOT KNOWN", subject, f"Predicted {predicted:.2f} A; the CSB1 has not reported a current "
                                                  "yet (it reports one after power-on)."))
            elif not loads_known:
                out.append(("NOT KNOWN", subject, f"The CSB1 last reported {seen * 1000:.0f} mA; nothing to compare "
                                                  "with (no draw recorded on what it feeds)."))
            else:
                diff = abs(seen - abs(predicted))
                verdict = "WARN" if diff > DIFFER_MIN_A and diff > DIFFER_SHARE * max(seen, abs(predicted)) else "OK"
                text = (f"The CSB1 last reported {seen * 1000:.0f} mA; the wiring's DC solution predicts "
                        f"{abs(predicted) * 1000:.0f} mA.")
                if verdict == "WARN":
                    text += " They differ a lot: a load or a wire is not as recorded (or the reading is old)."
                out.append((verdict, subject, text))
    return out


def rows(wiring: cm.Wiring, view: LiveView) -> List[Tuple[str, str, str, str]]:
    """(health, item, text, colour hex) for the LIVE table, worst first."""
    out = []
    for place in sorted(wiring.places.values(), key=lambda p: p.ref):
        m = view.places[place.id]
        out.append((m.health, f"{place.ref} {place.title}", m.text, _hex(m.rgb)))
    for wire in wiring.wires:
        m = view.wires[wire.id]
        out.append((m.health, f"wire {wire.id}", m.text, _hex(m.rgb)))
    order = {h: i for i, h in enumerate(HEALTH_ORDER)}
    return sorted(out, key=lambda r: order.get(r[0], 99))


def _hex(rgb: Tuple[float, float, float]) -> str:
    return "#" + "".join(f"{int(round(c * 255)):02X}" for c in rgb)
