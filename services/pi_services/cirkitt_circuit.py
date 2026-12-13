"""Cirkitt Designer: KITT's wiring as a circuit for the solver (cirkitt_mna.py), and the DC currents
and voltages it gives on every wire and pin. The animated current view and the scope draw from this.

From the wiring files (cirkitt_model.py) and kitt-system.toml:

- every wire is a resistor: its gauge's copper resistance times its length (cirkitt_wire). A wire with
  no gauge or length is taken as ideal (1 milliohm) and listed, so its drop is not shown as known;
- a part's bridges (a BD20's sense hole) join its pins into one node;
- a part's ``[[drives]]`` (a supply's output, a booster's track outputs) are voltage sources: the
  port's own volts, else the device's supply_v, else the voltage upstream of the device
  (cirkitt_checks.supply_volts). A DCC output is shown at one polarity, its peak voltage; the
  waveform comes with the scope;
- a part's ``[[loads]]`` take the device's own draw_a (a track: its trains) as a constant current,
  only when the load is in a closed loop with a drive, so an open circuit never gives a made-up
  voltage;
- placed resistors (``ohms``) and LEDs (``vf`` at ``if_a``) are included when their values are
  recorded.

Anything left out or assumed is listed in ``notes``: nothing is guessed silently. Advice only.

    python3 -m services.pi_services.cirkitt_circuit        # DC currents on the test-track wiring

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_mna as mna
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls

IDEAL_OHM = 1e-3          # a wire whose gauge or length is not recorded
ZERO_A = 1e-9             # below this a current is shown as nothing flowing (solver round-off)


@dataclass
class Built:
    circuit: mna.Circuit
    node_of: Dict[cm.PinRef, str]                 # every wired or used pin -> its solver node
    wire_element: Dict[str, str]                  # wire id -> solver element name
    drives: List[Tuple[str, cm.Port, float, str]] = field(default_factory=list)   # (place, port, volts, element)
    loads: List[Tuple[str, cm.Port, float, str]] = field(default_factory=list)    # (place, port, amps, element)
    ideal_wires: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class Flows:
    wire_amps: Dict[str, float]                   # wire id -> current, from its "from" end to its "to" end
    pin_volts: Dict[cm.PinRef, float]
    drive_amps: Dict[str, float]                  # "place TRACK_A_1/TRACK_A_2" -> current it delivers
    notes: List[str]
    error: str = ""


class _Union:
    def __init__(self) -> None:
        self.parent: Dict[cm.PinRef, cm.PinRef] = {}

    def find(self, ref: cm.PinRef) -> cm.PinRef:
        self.parent.setdefault(ref, ref)
        while self.parent[ref] != ref:
            self.parent[ref] = self.parent[self.parent[ref]]
            ref = self.parent[ref]
        return ref

    def join(self, a: cm.PinRef, b: cm.PinRef) -> None:
        self.parent[self.find(a)] = self.find(b)


def _drive_volts(wiring: cm.Wiring, place: cm.Place, port: cm.Port) -> Optional[float]:
    if port.volts is not None:
        return port.volts
    device = wiring.system.devices.get(place.id) if place.system else None
    if device is None:
        return None
    if device.elec.supply_v is not None:
        return device.elec.supply_v
    for link in wiring.system.links:
        if link.src == device.id and link.kind == "power":
            volts = cc.supply_volts(wiring.system, link)
            if volts is not None:
                return volts
    return None


def _draw(wiring: cm.Wiring, place: cm.Place) -> Optional[float]:
    device = wiring.system.devices.get(place.id) if place.system else None
    return device.elec.draw_a if device is not None else None


def build(wiring: cm.Wiring, dcc_wave: Optional[Callable[[float], float]] = None) -> Built:
    """``dcc_wave``: for a transient (the scope), a function of time giving +1 or -1: DCC outputs then
    switch polarity with it, and loads become resistors (their draw at the drive's voltage), so a
    load's current reverses with the track voltage as a real one does."""
    joins = _Union()
    used: Set[cm.PinRef] = set()
    for wire in wiring.wires:
        used.update((wire.a, wire.b))
    for place in wiring.places.values():
        part = wiring.part_of(place.id)
        for port in part.drives + part.loads:
            used.update(((place.id, port.plus), (place.id, port.minus)))
        if part.id in ("resistor", "led"):
            used.update((place.id, pin.name) for pin in part.pins)
    for ref in list(used):
        for x, y in wiring.part_of(ref[0]).bridges:
            if ref[1] in (x, y):
                joins.join((ref[0], x), (ref[0], y))
                used.update(((ref[0], x), (ref[0], y)))

    # Drives, with their volts: known before anything is named, so the first one's minus can be ground.
    notes: List[str] = []
    drives: List[Tuple[cm.Place, cm.Port, float]] = []
    for place in sorted(wiring.places.values(), key=lambda p: p.ref):
        for port in wiring.part_of(place.id).drives:
            volts = _drive_volts(wiring, place, port)
            if volts is None:
                notes.append(f"{place.ref} {place.title} {port.plus}/{port.minus}: its voltage is not recorded "
                             "(supply_v, or the voltage upstream): left out.")
            else:
                drives.append((place, port, volts))
    # Connectivity (wires, drives, and the resistors and LEDs that go into the circuit; loads are checked
    # against it below). A resistor or LED without its values is left out as open, so it joins nothing:
    # otherwise a load behind it would pass the closed-loop check and float to a made-up voltage.
    links = _Union()
    for wire in wiring.wires:
        links.join(joins.find(wire.a), joins.find(wire.b))
    for place, port, _volts in drives:
        links.join(joins.find((place.id, port.plus)), joins.find((place.id, port.minus)))
    for place in wiring.places.values():
        part = wiring.part_of(place.id)
        valued = (part.id == "resistor" and place.ohms is not None) or \
                 (part.id == "led" and place.vf is not None and place.if_a is not None)
        if valued:
            links.join(joins.find((place.id, part.pins[0].name)), joins.find((place.id, part.pins[1].name)))

    # One reference (ground) per separate circuit: the minus of its first drive. A single tie per circuit
    # carries no current, and gives every circuit's voltages a meaning (a supply not wired to the first
    # one no longer floats at half its voltage).
    ground_roots: Set[cm.PinRef] = set()
    grounded: Set[cm.PinRef] = set()
    for place, port, _volts in drives:
        minus = joins.find((place.id, port.minus))
        component = links.find(minus)
        if component not in grounded:
            grounded.add(component)
            ground_roots.add(minus)

    def node(ref: cm.PinRef) -> str:
        root = joins.find(ref)
        return "0" if root in ground_roots else f"{root[0]}:{root[1]}"

    circuit = mna.Circuit()
    built = Built(circuit, {ref: node(ref) for ref in used}, {}, notes=notes)

    for wire in wiring.wires:
        a, b = node(wire.a), node(wire.b)
        if a == b:
            continue
        if wire.awg is not None and wire.length_m is not None:
            ohms = cw.ohm_per_m(wire.awg) * wire.length_m
        else:
            ohms = IDEAL_OHM
            built.ideal_wires.append(wire.id)
        circuit.resistor(f"wire {wire.id}", a, b, ohms)
        built.wire_element[wire.id] = f"wire {wire.id}"
    if built.ideal_wires:
        notes.append(f"{len(built.ideal_wires)} wire(s) have no gauge or length and are taken as ideal (1 mOhm), "
                     f"so their voltage drop is not known: {', '.join(built.ideal_wires)}.")

    drive_volts_by_root: Dict[cm.PinRef, float] = {}
    for place, port, volts in drives:
        name = f"drive {place.id} {port.plus}/{port.minus}"
        value = volts
        if port.kind == "dcc" and dcc_wave is not None:
            value = (lambda t, v=volts: v * dcc_wave(t))
        circuit.vsource(name, node((place.id, port.plus)), node((place.id, port.minus)), value)
        built.drives.append((place.id, port, volts, name))
        drive_volts_by_root.setdefault(links.find(joins.find((place.id, port.plus))), volts)
        if port.kind == "dcc":
            notes.append(f"{place.ref} {port.plus}/{port.minus} is DCC: " + (
                f"a +/-{volts:g} V waveform." if dcc_wave is not None else f"shown at one polarity, {volts:g} V peak."))

    driven_roots = set(drive_volts_by_root)
    for place in sorted(wiring.places.values(), key=lambda p: p.ref):
        part = wiring.part_of(place.id)
        for port in part.loads:
            amps = _draw(wiring, place)
            plus, minus = (place.id, port.plus), (place.id, port.minus)
            if amps is None:
                notes.append(f"{place.ref} {place.title}: its draw (draw_a) is not recorded: no load there.")
                continue
            if links.find(joins.find(plus)) != links.find(joins.find(minus)) or \
                    links.find(joins.find(plus)) not in driven_roots:
                notes.append(f"{place.ref} {place.title}: its {amps:g} A load is not in a closed loop with a supply "
                             "in the wiring files: left out.")
                continue
            name = f"load {place.id} {port.plus}/{port.minus}"
            if dcc_wave is None:
                circuit.isource(name, node(plus), node(minus), amps)
            else:                       # a resistor drawing ``amps`` at the drive's voltage: follows polarity
                circuit.resistor(name, node(plus), node(minus), drive_volts_by_root[links.find(joins.find(plus))] / amps)
            built.loads.append((place.id, port, amps, name))
        if part.id == "resistor":
            if place.ohms is None:
                notes.append(f"{place.ref} {place.title}: resistor value (ohms) not recorded: left out (open).")
            elif node((place.id, part.pins[0].name)) != node((place.id, part.pins[1].name)):
                circuit.resistor(f"part {place.id}", node((place.id, part.pins[0].name)),
                                 node((place.id, part.pins[1].name)), place.ohms)
        elif part.id == "led":
            if place.vf is None or place.if_a is None:
                notes.append(f"{place.ref} {place.title}: LED vf and if_a not recorded: left out (open).")
            elif node((place.id, "A")) == node((place.id, "K")):
                notes.append(f"{place.ref} {place.title}: its A and K are wired together: left out (shorted).")
            else:
                circuit.led(f"part {place.id}", node((place.id, "A")), node((place.id, "K")), place.vf, place.if_a)
    if not drives:
        notes.append("No supply with a known voltage is placed in the wiring files: nothing flows.")
    return built


# What building or solving can raise on values the model let through: never a crash in the GUI.
SOLVE_ERRORS = (mna.SolverError, OverflowError, ZeroDivisionError, ValueError)


def solve_dc(wiring: cm.Wiring) -> Flows:
    try:
        built = build(wiring)
    except SOLVE_ERRORS as exc:
        return Flows({}, {}, {}, [], f"cannot be built into a circuit: {exc}")
    try:
        solution = built.circuit.dc()
    except SOLVE_ERRORS as exc:
        return Flows({}, {}, {}, built.notes, f"cannot be solved: {exc}")
    wire_amps = {wire: solution.currents[element] for wire, element in built.wire_element.items()}
    pin_volts = {ref: solution.v(node) for ref, node in built.node_of.items()        # pins with nothing in the
                 if node == "0" or node in solution.voltages}                         # circuit have no voltage
    drive_amps = {f"{place} {port.plus}/{port.minus}": solution.delivered(element)
                  for place, port, _volts, element in built.drives}
    return Flows(wire_amps, pin_volts, drive_amps, built.notes)


def render(wiring: cm.Wiring, flows: Flows) -> str:
    lines = ["Cirkitt Designer: DC currents in the wiring (solver, cirkitt_mna). Advice only, not measured.", ""]
    if flows.error:
        lines.append(f"The wiring {flows.error}")
    for wire in wiring.wires:
        amps = flows.wire_amps.get(wire.id)
        if amps is None:
            text = "not in the circuit"
        elif abs(amps) < ZERO_A:
            text = "0 (nothing flows)"
        else:
            text = cc._amps(abs(amps)) + (" (from 'to' to 'from')" if amps < 0 else "")
        lines.append(f"  {wire.id} {cm.describe_pin(wiring, wire.a)} -> {cm.describe_pin(wiring, wire.b)}: {text}")
    if flows.drive_amps:
        lines += ["", "Supplies:"] + [f"  {name}: delivers {cc._amps(abs(a))}" for name, a in flows.drive_amps.items()]
    if flows.notes:
        lines += ["", "Notes:"] + [f"  - {note}" for note in flows.notes]
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--system", default=str(ls.DEFAULT_SYSTEM), help="the system file whose wiring to use")
    args = parser.parse_args(argv)
    try:
        wiring = cm.load_wiring(args.system)
    except cm.ModelError as exc:
        print(f"cirkitt_circuit: {exc}", file=sys.stderr)
        return 2
    flows = solve_dc(wiring)
    sys.stdout.write(render(wiring, flows))
    return 1 if flows.error else 0


if __name__ == "__main__":
    sys.exit(main())
