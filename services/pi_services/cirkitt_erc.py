"""Cirkitt Designer's electrical rules check (ERC) over KITT's wiring files.

Checks the nets that the wires make (cirkitt_model.py), in the spirit of KiCad's ERC, with each
pin's electrical type from the parts library:

- one net, one name: the wires of a net must not carry different net names;
- no fights: two outputs or two supplies on one net;
- nothing floating: an input with nothing that drives it; a supply input with no supply; an
  open-collector output with no pull-up (a BD20's LOGIC needs one);
- no-connect pins stay unconnected; a wire joins two different pins;
- the system level and the wiring agree: the wires that say they detail a link in
  kitt-system.toml must join that link's two devices.

Pin assignments and the firmware cross-check (a sketch's pin constants) belong to the device
inventory (``hardware/wiring/inventory.toml`` and kitt_inventory.py, added by the device inventory work,
PR 71), which owns the pin table.

Results are ERROR, WARN, OK, CANNOT CHECK or INFO. Advice only: nothing here touches hardware.

    python3 -m services.pi_services.cirkitt_erc          # check kitt-system.toml and its wiring files
    python3 -m services.pi_services.cirkitt_erc --nets   # also list every net and its pins

Exit status: 0 no ERROR, 1 at least one ERROR, 2 a file cannot be read.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import pathlib
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from services.pi_services import cirkitt_model as cm
from services.pi_services import link_system as ls

ERROR, WARN, OK, CANNOT, INFO = "ERROR", "WARN", "OK", "CANNOT CHECK", "INFO"
LEVELS = (ERROR, WARN, OK, CANNOT, INFO)
DRIVERS = ("output", "power_out", "bidirectional", "tri_state", "open_collector", "open_emitter")


@dataclass
class Finding:
    level: str
    rule: str
    subject: str
    text: str


def _pins_text(wiring: cm.Wiring, refs: Sequence[cm.PinRef]) -> str:
    return ", ".join(cm.describe_pin(wiring, ref) for ref in refs)


def check_nets(wiring: cm.Wiring) -> List[Finding]:
    found: List[Finding] = []
    for wire in wiring.wires:
        if wire.a == wire.b:
            found.append(Finding(ERROR, "wire", wire.id, f"joins {cm.describe_pin(wiring, wire.a)} to itself."))
        for ref in (wire.a, wire.b):
            if wiring.pin(ref).type == "no_connect":
                found.append(Finding(ERROR, "no-connect", wire.id,
                                     f"{cm.describe_pin(wiring, ref)} must not be connected."))
    for net in wiring.nets():
        subject = f"net {net.name}"
        if len(net.names) > 1:
            found.append(Finding(ERROR, "net name", subject, f"its wires carry different names: {', '.join(net.names)}."))
        elif not net.names:
            found.append(Finding(INFO, "net name", subject, f"no wire names this net ({', '.join(net.wires)})."))
        supplies = cm.pins_of_type(wiring, net, ("power_out",))
        outputs = cm.pins_of_type(wiring, net, ("output",))
        if len(supplies) > 1:
            found.append(Finding(ERROR, "two supplies", subject, f"{_pins_text(wiring, supplies)} drive one net."))
        if len(outputs) > 1 or (outputs and supplies):
            found.append(Finding(ERROR, "two outputs", subject,
                                 f"{_pins_text(wiring, outputs + supplies)} fight over one net."))
        inputs = cm.pins_of_type(wiring, net, ("input",))
        if inputs and not cm.pins_of_type(wiring, net, DRIVERS):
            found.append(Finding(WARN, "floating input", subject,
                                 f"nothing drives {_pins_text(wiring, inputs)}."))
        loads = cm.pins_of_type(wiring, net, ("power_in",))
        if loads and not supplies:
            found.append(Finding(WARN, "no supply", subject, f"nothing supplies {_pins_text(wiring, loads)}."))
        collectors = cm.pins_of_type(wiring, net, ("open_collector",))
        if collectors:
            pulled = [ref for ref in net.pins if ref[1] in wiring.places[ref[0]].pullups
                      or wiring.places[ref[0]].part == "resistor"]
            if pulled:
                found.append(Finding(OK, "pull-up", subject, f"{_pins_text(wiring, collectors)} pulled up by "
                                     f"{_pins_text(wiring, pulled)}."))
            else:
                found.append(Finding(WARN, "pull-up", subject, f"{_pins_text(wiring, collectors)} has no pull-up: "
                                     "the input will float when the output is off."))
    return found


def _joined(wiring: cm.Wiring, wires: Sequence[cm.Wire], src: str, dst: str) -> bool:
    """Do these wires (and the parts' bridges) join a pin of src to a pin of dst?"""
    adjacency: Dict[cm.PinRef, Set[cm.PinRef]] = {}
    for wire in wires:
        adjacency.setdefault(wire.a, set()).add(wire.b)
        adjacency.setdefault(wire.b, set()).add(wire.a)
    for ref in list(adjacency):
        for x, y in wiring.part_of(ref[0]).bridges:
            if ref[1] in (x, y):
                other = (ref[0], y if ref[1] == x else x)
                adjacency.setdefault(ref, set()).add(other)
                adjacency.setdefault(other, set()).add(ref)
    def is_(place: str, device: str) -> bool:
        """A place counts as ``device`` when it is that device, or is part of it (``of``)."""
        return place == device or wiring.places[place].of == device

    start = [ref for ref in adjacency if is_(ref[0], src)]
    seen, stack = set(start), list(start)
    while stack:
        ref = stack.pop()
        if is_(ref[0], dst):
            return True
        for nxt in adjacency.get(ref, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return False


def check_links(wiring: cm.Wiring) -> List[Finding]:
    found: List[Finding] = []
    by_link: Dict[Tuple[str, str], List[cm.Wire]] = {}
    for wire in wiring.wires:
        if wire.link is not None:
            by_link.setdefault(wire.link, []).append(wire)
    for (src, dst), wires in by_link.items():
        subject = f"link {src} -> {dst}"
        ids = ", ".join(w.id for w in wires)
        if _joined(wiring, wires, src, dst):
            found.append(Finding(OK, "link detail", subject, f"wires {ids} join {src} to {dst}."))
        else:
            found.append(Finding(ERROR, "link detail", subject,
                                 f"wires {ids} say they detail this link but do not join {src} to {dst}."))
    undetailed = [l for l in wiring.system.links if (l.src, l.dst) not in by_link]
    if undetailed:
        found.append(Finding(INFO, "link detail", "kitt-system.toml",
                             f"{len(undetailed)} of {len(wiring.system.links)} links have no wires yet "
                             "(drawn as today, not detailed)."))
    return found


def run_erc(wiring: cm.Wiring) -> List[Finding]:
    return check_nets(wiring) + check_links(wiring)


def render(wiring: cm.Wiring, findings: List[Finding], nets: bool = False) -> str:
    counts = " · ".join(f"{level} {sum(1 for f in findings if f.level == level)}" for level in LEVELS)
    placeholder = sum(1 for w in wiring.wires if w.status == ls.PLACEHOLDER)
    lines = [f"Cirkitt Designer: electrical rules check ({', '.join(wiring.files) or 'no wiring files'})",
             f"{len(wiring.places)} parts placed, {len(wiring.wires)} wires ({placeholder} placeholder), "
             f"{len(wiring.nets())} nets. Advice only. Nothing here was measured on the layout.",
             counts, ""]
    for level in LEVELS:
        chosen = [f for f in findings if f.level == level]
        if chosen:
            lines.append(f"== {level} ({len(chosen)})")
            lines += [f"  {f.subject}: {f.rule}: {f.text}" for f in chosen]
            lines.append("")
    if nets:
        lines.append("== Nets")
        for net in wiring.nets():
            lines.append(f"  {net.name}: {_pins_text(wiring, net.pins)}  [wires {', '.join(net.wires)}]")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--system", default=str(ls.DEFAULT_SYSTEM), help="the system file whose wiring to check")
    parser.add_argument("--nets", action="store_true", help="list every net and its pins")
    args = parser.parse_args(argv)
    try:
        wiring = cm.load_wiring(pathlib.Path(args.system))
    except cm.ModelError as exc:
        print(f"cirkitt_erc: {exc}", file=sys.stderr)
        return 2
    findings = run_erc(wiring)
    from services.pi_services import cirkitt_inventory as cinv     # here, not at the top: it imports this module
    inventory, problem = cinv.load()
    if inventory is None:
        findings.append(Finding(CANNOT, "inventory", "inventory.toml", problem))
    else:
        findings += cinv.run(wiring, inventory)
    sys.stdout.write(render(wiring, findings, args.nets))
    return 1 if any(f.level == ERROR for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
