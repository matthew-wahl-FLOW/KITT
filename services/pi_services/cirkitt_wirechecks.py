"""Cirkitt Designer: gauge and voltage-drop checks on every WIRE (pin to pin), run live while the wiring
is edited. The link-level checks (cirkitt_checks.py) look at a whole power link; these look at each
conductor in the wiring files.

Per wire:

- **current**: the wire's own ``current_a`` if recorded, else the current of the system link it
  details (cirkitt_checks.link_current: recorded, or worked out from the loads). Never guessed.
- **gauge vs current**: against the AWG table's 60 degC and 75 degC ratings, derated for the bundle
  its link records (as for links).
- **voltage drop on this conductor**: I x R(gauge) x length, one way, with copper's resistance at
  20 degC (as for links). A conductor running at its 60 degC rating has about 16% more resistance, so
  a drop close to a threshold deserves a margin. A circuit has two conductors
  (out and back), so each gets half of the link's allowance: WARN above 1.5% and FAIL above 2.5% of
  the voltage on DC; on DCC at the booster's trip current, WARN above 0.25 V, FAIL above 0.5 V.
- **terminal gauge**: a part whose terminals take only some gauges (the EX-CSB1's track terminals: 16
  to 28 AWG, ``ratings.terminal_pins``) gets a WARN for a wire outside that range on those pins.
- **colour convention**: hardware/wiring/README.md says red/black for track power; a DCC wire in
  another colour is noted (INFO), never refused (decision 9.5).

Results use cirkitt_checks' verdicts (OK, WARN, FAIL, CANNOT CHECK), and INFO for the colour note.
Thresholds as recommended in docs/cirkitt-designer.md 9.5, not yet decided by the owner. Advice only.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls

# One conductor of a pair: half of each link-level allowance.
WIRE_DROP_WARN_PCT, WIRE_DROP_FAIL_PCT = cc.DROP_WARN_PCT / 2, cc.DROP_FAIL_PCT / 2
WIRE_DCC_WARN_V, WIRE_DCC_FAIL_V = cc.DCC_DROP_WARN_V / 2, cc.DCC_DROP_FAIL_V / 2
TRACK_COLOURS = ("red", "black")
ORDER = {cc.FAIL: 0, cc.WARN: 1, cc.CANNOT: 2, cc.OK: 3}


def subject(wiring: cm.Wiring, wire: cm.Wire) -> str:
    return f"{wire.id} {cm.describe_pin(wiring, wire.a)} -> {cm.describe_pin(wiring, wire.b)}"


def _link(wiring: cm.Wiring, wire: cm.Wire) -> Optional[ls.Link]:
    if wire.link is None:
        return None
    return next((l for l in wiring.system.links if (l.src, l.dst) == wire.link), None)


def wire_current(wiring: cm.Wiring, wire: cm.Wire) -> Tuple[Optional[float], List[str]]:
    if wire.current_a is not None:
        return wire.current_a, []
    link = _link(wiring, wire)
    if link is None:
        return None, [f"{wire.id}: its running current (current_a), or the system link it details (link)"]
    amps, missing = cc.link_current(wiring.system, link)
    if amps is None:
        return None, [f"{wire.id}: its running current (current_a)"] + missing
    return amps, []


def check_wire(wiring: cm.Wiring, wire: cm.Wire) -> List[cc.Result]:
    out: List[cc.Result] = []
    name = subject(wiring, wire)
    link = _link(wiring, wire)
    net_kind = link.elec.net if link is not None else ""
    # Terminals that take only some gauges.
    if wire.awg is not None:
        for ref in (wire.a, wire.b):
            part = wiring.part_of(ref[0])
            if part.terminal_pins and ref[1] not in part.terminal_pins:
                continue                      # the gauge range is for its screw terminals only
            if part.wire_awg is not None and not part.wire_awg[0] <= wire.awg <= part.wire_awg[1]:
                place = wiring.places[ref[0]]
                out.append(cc.Result(name, "terminal gauge", cc.WARN,
                                     f"{place.ref} {place.title}'s terminals take {part.wire_awg[0]}-{part.wire_awg[1]} "
                                     f"AWG; {wire.awg} AWG is {'too thick' if wire.awg < part.wire_awg[0] else 'too thin'} "
                                     + ("for them. Join a short pigtail of a gauge they take, with a proper splice."
                                        if wire.awg < part.wire_awg[0] else "for them to clamp well. Use a ferrule.")))
    # Current through it, against its gauge.
    amps, missing = wire_current(wiring, wire)
    if wire.awg is None:
        missing = [f"{wire.id}: wire gauge (awg)"] + missing
    if missing:
        out.append(cc.Result(name, "wire current", cc.CANNOT, "Needs the gauge and the current.", missing))
    else:
        bundle = link.elec.bundle if link is not None else None
        low, high = cw.ampacity(wire.awg, bundle)
        text = f"{cc._amps(amps)} on {wire.awg} AWG (rated {low:.2f} A at 60 degC, {high:.2f} A at 75 degC"
        text += f", {bundle} in a bundle as its link records)" if bundle and bundle > 1 else ")"
        if amps <= low:
            out.append(cc.Result(name, "wire current", cc.OK, text))
        elif amps <= high:
            out.append(cc.Result(name, "wire current", cc.WARN, text + ": above the 60 degC rating. Use a heavier gauge."))
        else:
            out.append(cc.Result(name, "wire current", cc.FAIL, text + ": above the 75 degC rating. Use a heavier gauge."))
    # Voltage drop on this conductor.
    out.append(_drop(wiring, wire, link, net_kind, name))
    # Colour convention for track power.
    if net_kind == "dcc" and wire.colour:
        first = wire.colour.replace(",", "/").split("/")[0].strip().lower()
        if first not in TRACK_COLOURS:
            out.append(cc.Result(name, "colour convention", ce.INFO,
                                 f"{wire.colour} on track power; hardware/wiring/README.md uses red/black for track "
                                 "power (a note, not a rule)."))
    return out


def _drop(wiring: cm.Wiring, wire: cm.Wire, link: Optional[ls.Link], net_kind: str, name: str) -> cc.Result:
    missing = [f"{wire.id}: {fact}" for fact, value in (("wire gauge (awg)", wire.awg),
                                                        ("one-way length (length_m)", wire.length_m)) if value is None]
    if link is None:
        missing.append(f"{wire.id}: the system link it details (link), for its voltage")
        return cc.Result(name, "wire voltage drop", cc.CANNOT, "Needs the gauge, the length and the link.", missing)
    volts = cc.supply_volts(wiring.system, link)
    if volts is None:
        missing.append(f"{wire.id}: the voltage of link {link.src} -> {link.dst} (volts, or supply_v on its supply)")
    if net_kind == "dcc":
        if link.elec.trip_a is None:
            missing.append(f"{wire.id}: the trip current of link {link.src} -> {link.dst} (trip_a)")
        if missing:
            return cc.Result(name, "wire voltage drop", cc.CANNOT, "Needs gauge, length, voltage and trip current.", missing)
        drop = link.elec.trip_a * cw.ohm_per_m(wire.awg) * wire.length_m
        text = (f"{drop:.2f} V on this conductor at {cc._amps(link.elec.trip_a)} (trip) over "
                f"{cw.metres_text(wire.length_m)} of {wire.awg} AWG")
        verdict = cc.OK if drop <= WIRE_DCC_WARN_V else cc.WARN if drop <= WIRE_DCC_FAIL_V else cc.FAIL
        if verdict != cc.OK:
            text += (f" (one conductor's share: {WIRE_DCC_WARN_V:g} V, fail above {WIRE_DCC_FAIL_V:g} V). "
                     "Shorter run or heavier gauge.")
        return cc.Result(name, "wire voltage drop", verdict, text)
    amps, lack = wire_current(wiring, wire)
    missing += lack
    if missing:
        return cc.Result(name, "wire voltage drop", cc.CANNOT, "Needs gauge, length, voltage and current.", missing)
    drop = amps * cw.ohm_per_m(wire.awg) * wire.length_m
    pct = drop / volts * 100
    text = (f"{drop:.3f} V ({pct:.2f}% of {volts:g} V) on this conductor at {cc._amps(amps)} over "
            f"{cw.metres_text(wire.length_m)} of {wire.awg} AWG")
    verdict = cc.OK if pct <= WIRE_DROP_WARN_PCT else cc.WARN if pct <= WIRE_DROP_FAIL_PCT else cc.FAIL
    if verdict != cc.OK:
        text += (f" (one conductor's share: {WIRE_DROP_WARN_PCT:g}%, fail above {WIRE_DROP_FAIL_PCT:g}%). "
                 "Shorter run or heavier gauge.")
    return cc.Result(name, "wire voltage drop", verdict, text)


def run(wiring: Optional[cm.Wiring]) -> List[cc.Result]:
    if wiring is None:
        return []
    out: List[cc.Result] = []
    for wire in wiring.wires:
        out += check_wire(wiring, wire)
    return out


def worst_by_wire(results: List[cc.Result]) -> Dict[str, str]:
    """Wire id -> its worst verdict (FAIL, WARN, CANNOT CHECK, OK), for the schedule and the drawing."""
    worst: Dict[str, str] = {}
    for r in results:
        wire = r.subject.split(" ", 1)[0]
        if r.verdict not in ORDER:          # notes (INFO) do not colour a wire
            continue
        if wire not in worst or ORDER[r.verdict] < ORDER[worst[wire]]:
            worst[wire] = r.verdict
    return worst
