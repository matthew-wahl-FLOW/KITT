"""Cirkitt Designer and the device inventory, side by side: one model, checked both ways.

The device inventory (``hardware/wiring/inventory.toml``, kitt_inventory.py) holds each device's
stage (planned ... confirmed working) and the pin assignment table. Cirkitt's wiring files hold the
parts, places and wires. This module joins them and checks that they agree
(docs/cirkitt-designer.md 4.5, docs/inventory.md):

- an item's ``place`` is placed in the wiring files, and its ``item_pin`` is a pin of that place's part;
- a wire that lands on a board pin agrees with the assignment for it: the item's pin and the board
  pin it is assigned to are joined (through wires, a part's bridges, or a series resistor). Not wired
  yet is fine while the item is planned or acquired; from installed on, the wiring should show it;
- a block detector's ``commissioned`` in the layout's ``occupancy.toml`` (read by the occupancy
  engine) agrees with its stage: commissioned means confirmed working.

Results use cirkitt_erc's levels (ERROR, WARN, OK, CANNOT CHECK, INFO). Advice only.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
from typing import Dict, List, Optional, Set, Tuple

from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_model as cm
from services.pi_services import kitt_inventory as ki
from services.pi_services import link_layout as lay
from services.pi_services import occupancy as occ

DEFAULT_LAYOUT = lay.DEFAULT_LAYOUT
# Stage colours for badges (fill, text): planned grey, acquired blue, installed amber, tested purple,
# confirmed green.
STAGE_RGB = {"planned": ((0.90, 0.90, 0.90), (0.35, 0.35, 0.35)),
             "acquired": ((0.85, 0.91, 0.98), (0.08, 0.30, 0.60)),
             "installed": ((1.00, 0.95, 0.84), (0.60, 0.33, 0.02)),
             "tested": ((0.93, 0.88, 0.97), (0.40, 0.16, 0.55)),
             "confirmed": ((0.89, 0.96, 0.90), (0.10, 0.45, 0.20))}
STAGE_HEX = {"planned": "#5F5F5F", "acquired": "#1565C0", "installed": "#B45309", "tested": "#6A1B9A",
             "confirmed": "#1A7F37"}


def load(path: pathlib.Path = ki.DEFAULT_INVENTORY) -> Tuple[Optional[ki.Inventory], str]:
    """(inventory, "") or (None, why it cannot be read)."""
    try:
        return ki.load(path), ""
    except ki.InventoryError as exc:
        return None, str(exc)


def stage_by_place(inv: Optional[ki.Inventory]) -> Dict[str, ki.Item]:
    """The inventory item that names each Cirkitt place."""
    if inv is None:
        return {}
    return {item.place: item for item in inv.items if item.place}


def _graph(wiring: cm.Wiring) -> Dict[cm.PinRef, Set[cm.PinRef]]:
    """Pins joined by wires, a part's bridges, or through a resistor (a lamp LED's series resistor)."""
    adjacency: Dict[cm.PinRef, Set[cm.PinRef]] = {}

    def join(a: cm.PinRef, b: cm.PinRef) -> None:
        adjacency.setdefault(a, set()).add(b)
        adjacency.setdefault(b, set()).add(a)

    for wire in wiring.wires:
        join(wire.a, wire.b)
    for ref in list(adjacency):
        part = wiring.part_of(ref[0])
        pairs = list(part.bridges) + ([(part.pins[0].name, part.pins[1].name)] if part.id == "resistor" else [])
        for x, y in pairs:
            if ref[1] in (x, y):
                join((ref[0], x), (ref[0], y))
    return adjacency


def _reach(graph: Dict[cm.PinRef, Set[cm.PinRef]], start: cm.PinRef) -> Set[cm.PinRef]:
    seen, stack = {start}, [start]
    while stack:
        for nxt in graph.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def check_items(wiring: cm.Wiring, inv: ki.Inventory) -> List[ce.Finding]:
    found: List[ce.Finding] = []
    graph = _graph(wiring)
    unplaced_boards: Set[str] = set()
    for item in inv.items:
        subject = f"item {item.id}"
        if not item.place:
            continue
        if item.place not in wiring.places:
            found.append(ce.Finding(ce.ERROR, "inventory place", subject,
                                    f"names place {item.place!r}, which no wiring file places."))
            continue
        part = wiring.part_of(item.place)
        for use in item.pins:
            if use.item_pin and part.pin(use.item_pin) is None:
                found.append(ce.Finding(ce.ERROR, "inventory pin", subject,
                                        f"pin {use.item_pin!r} is not a pin of {part.id} ({item.place})."))
                continue
            if use.board not in wiring.places:
                unplaced_boards.add(use.board)
                continue
            board_part = wiring.part_of(use.board)
            if board_part.pin(use.pin) is None:
                found.append(ce.Finding(ce.ERROR, "inventory pin", subject,
                                        f"board pin {use.pin!r} is not a pin of {board_part.id} ({use.board})."))
                continue
            mine, board = (item.place, use.item_pin), (use.board, use.pin)
            reach = _reach(graph, mine)
            if board in reach:
                found.append(ce.Finding(ce.OK, "wired as assigned", subject,
                                        f"{item.place}:{use.item_pin} reaches {use.board}:{use.pin} as assigned."))
                continue
            other = sorted(ref for ref in reach if ref[0] == use.board)
            if other:
                found.append(ce.Finding(ce.ERROR, "wired as assigned", subject,
                                        f"{item.place}:{use.item_pin} is wired to {use.board}:{other[0][1]}, "
                                        f"but the inventory assigns {use.board}:{use.pin}."))
            elif ki.STAGES.index(item.stage) >= ki.STAGES.index("installed"):
                found.append(ce.Finding(ce.WARN, "wired as assigned", subject,
                                        f"is {ki.STAGE_LABELS[item.stage]}, but no wire joins "
                                        f"{item.place}:{use.item_pin} to {use.board}:{use.pin} in the wiring files."))
            else:
                found.append(ce.Finding(ce.INFO, "wired as assigned", subject,
                                        f"{item.stage}: not wired yet ({use.board}:{use.pin} assigned)."))
    for board in sorted(unplaced_boards):
        found.append(ce.Finding(ce.CANNOT, "wired as assigned", f"board {board}",
                                f"{board} is not placed in the wiring files yet, so wires to its pins cannot be "
                                "checked against the inventory."))
    return found


def _detector_item(inv: ki.Inventory, sensor: str) -> Optional[ki.Item]:
    """The item behind an occupancy.toml sensor ("mega:B1" -> the item with a Mega pin whose
    firmware name is detectors:B1)."""
    board, _, channel = sensor.partition(":")
    for item in inv.items:
        if any(use.board == board and use.firmware == f"detectors:{channel}" for use in item.pins):
            return item
    return None


def check_detectors(inv: ki.Inventory, layout: pathlib.Path = DEFAULT_LAYOUT) -> List[ce.Finding]:
    """commissioned (occupancy engine) against stage (inventory): one truth, two readers."""
    path = pathlib.Path(layout) / occ.CONFIG_FILE
    try:
        config = occ.load_config(path)
    except (occ.OccupancyConfigError, OSError) as exc:
        return [ce.Finding(ce.CANNOT, "detector stage", str(path), f"cannot read it: {exc}")]
    found: List[ce.Finding] = []
    for block, det in sorted(config.detectors.items()):
        subject = f"detector {det.sensor} ({block})"
        item = _detector_item(inv, det.sensor)
        if item is None:
            found.append(ce.Finding(ce.WARN, "detector stage", subject,
                                    "has no item in the inventory (a pin with firmware "
                                    f"detectors:{det.sensor.partition(':')[2]})."))
        elif det.commissioned and item.stage != "confirmed":
            found.append(ce.Finding(ce.ERROR, "detector stage", subject,
                                    f"occupancy.toml has it commissioned (trusted to say CLEAR), but the inventory "
                                    f"has {item.id} as {ki.STAGE_LABELS[item.stage]}"
                                    + (f": {item.evidence.rstrip('.')}." if item.evidence else ".")
                                    + " One of the two is wrong; the owner decides which."))
        elif item.stage == "confirmed" and not det.commissioned:
            found.append(ce.Finding(ce.WARN, "detector stage", subject,
                                    f"{item.id} is confirmed working in the inventory but not commissioned in "
                                    "occupancy.toml, so the occupancy engine does not trust it to say CLEAR."))
        else:
            found.append(ce.Finding(ce.OK, "detector stage", subject,
                                    f"{item.id} is {item.stage}; commissioned = {str(det.commissioned).lower()}."))
    return found


def run(wiring: Optional[cm.Wiring], inv: Optional[ki.Inventory], layout: pathlib.Path = DEFAULT_LAYOUT
        ) -> List[ce.Finding]:
    if inv is None:
        return []
    found = check_items(wiring, inv) if wiring is not None else []
    return found + check_detectors(inv, layout)
