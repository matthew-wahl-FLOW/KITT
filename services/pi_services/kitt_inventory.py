"""KITT's device inventory: every sensor, servo, light, controller and board, its stage, and its pins.

Data: ``hardware/wiring/inventory.toml`` (design: docs/inventory.md). It is KITT's pin ASSIGNMENT table
(docs/sensor-pins.md) and sits beside Cirkitt Designer's model: ``device`` names a device in
``hardware/wiring/kitt-system.toml``, ``place`` a Cirkitt ``[[place]]``, ``part`` a parts-library file.

    python3 -m services.pi_services.kitt_inventory            # the whole report
    python3 -m services.pi_services.kitt_inventory --pins     # the Mega pin map only

The report gives the count per stage, a table of every device, the Mega 2560 pin map, the checks
(duplicate pins, a pin that cannot do the job, reserved pins, pins that disagree with the sketch) and
the capacity answer: does everything planned fit on one Mega. Exit status 1 when a check fails.

Text only: no GUI toolkit, no device, no serial port. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime
import pathlib
import re
import sys
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from services.pi_services import link_system as ls

DEFAULT_INVENTORY = ls.REPO / "hardware" / "wiring" / "inventory.toml"

# ---- stages -------------------------------------------------------------------------------------

STAGES = ("planned", "acquired", "installed", "tested", "confirmed")
STAGE_LABELS = {
    "planned": "planned",
    "acquired": "acquired",
    "installed": "installed / built, not tested",
    "tested": "tested, not confirmed working",
    "confirmed": "confirmed working",
}
# The Cirkitt Designer panel where a device at this stage is worked on (docs/cirkitt-designer.md).
STAGE_PANEL = {"planned": "Design", "acquired": "Design", "installed": "Build", "tested": "Test",
               "confirmed": "LIVE"}
NEEDS_EVIDENCE = ("tested", "confirmed")

# Procurement, worked out from the stage and the part choice (never typed, so it cannot drift):
#   acquired     the stage is acquired or later: KITT has it
#   to buy       planned, the owner confirmed the exact part, and nothing is left to confirm
#   outstanding  planned and needed, but the part choice is not confirmed: confirm first, never buy
#   on hold      planned, but the owner put it off (`on_hold` says why)
# Rule (owner, 2026-12-12): never suggest buying a part whose choice is not confirmed.
PROCUREMENT = ("to buy", "outstanding", "on hold", "acquired")

KINDS = ("sensor", "light", "servo", "actuator", "controller", "board", "power", "peripheral", "cable")
BOARDS = ("mega", "csb1", "maestro", "pca9685", "pi", "none", "?")
HUT_BOARD = re.compile(r"hut[1-9][0-9]?|lift|enclosure")   # hut1 ..., lift, enclosure: another node's own Mega 2560


def is_mega_board(board: str) -> bool:
    """The hut-0 Mega ("mega") or a planned hut's Mega ("hut1" ...): both are Mega 2560s."""
    return board == "mega" or bool(HUT_BOARD.fullmatch(board))
ROLES = ("digital-in", "digital-out", "pwm", "analog-in", "serial-rx", "serial-tx", "i2c-sda", "i2c-scl",
         "spi-miso", "spi-mosi", "spi-sck", "spi-ss", "interrupt", "servo", "vpin", "pwm-channel")
ASSIGNED = ("firmware", "proposed")
NEED_KEYS = ("digital", "analog", "pwm", "uart_rx", "interrupt", "servo")

# ---- Arduino Mega 2560 facts (docs.arduino.cc/hardware/mega-2560, ATmega2560 datasheet) ---------

MEGA_PINS: Tuple[str, ...] = tuple(f"D{n}" for n in range(54)) + tuple(f"A{n}" for n in range(16))
MEGA_PWM = frozenset(f"D{n}" for n in (*range(2, 14), 44, 45, 46))
MEGA_INT = frozenset(f"D{n}" for n in (2, 3, 18, 19, 20, 21))
MEGA_UARTS = {0: ("D0", "D1"), 1: ("D19", "D18"), 2: ("D17", "D16"), 3: ("D15", "D14")}  # (RX, TX)
MEGA_I2C = {"i2c-sda": "D20", "i2c-scl": "D21"}
MEGA_SPI = {"spi-miso": "D50", "spi-mosi": "D51", "spi-sck": "D52", "spi-ss": "D53"}
MEGA_LED = "D13"
MEGA_USB_MA = 500        # the board's resettable polyfuse on USB power
MAESTRO_CHANNELS = 12    # Pololu Mini Maestro 12
PCA9685_CHANNELS = tuple(f"CH{n}" for n in range(16))   # LED0-LED15 on the NXP PCA9685
PCA9685_ALLCALL = 0x70   # MODE1 ALLCALL is on at power-up: every PCA9685 also answers 0x70 (NXP datasheet)

ERROR, CONFLICT, WARN, NOTE = "ERROR", "CONFLICT", "WARN", "NOTE"


class InventoryError(ValueError):
    """inventory.toml cannot be read or does not make sense."""


@dataclass(frozen=True)
class PinUse:
    item: str
    board: str
    pin: str
    role: str
    assigned: str
    item_pin: str = ""              # the device's own pin (a hardware/parts pin name)
    firmware: str = ""
    pullup: bool = False
    label: str = ""
    driver: str = ""                # board = "pca9685": the item id of the driver board
    shared: bool = False            # several LEDs wired in parallel on one PCA9685 channel, one item each


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    kind: str
    stage: str
    board: str = "?"
    qty: Optional[int] = 1          # None when the count is not known ("?")
    device: str = ""
    place: str = ""
    part: str = ""
    stage_date: str = ""
    evidence: str = ""
    pins: Tuple[PinUse, ...] = ()
    needs: Tuple[Tuple[str, int], ...] = ()
    draw_ma: Optional[float] = None
    notes: Tuple[str, ...] = ()
    part_choice: str = ""           # the exact part (maker, model, listing), when one is chosen
    choice_confirmed: str = ""      # who confirmed that part and when ("owner, 2026-12-12")
    confirm: Tuple[str, ...] = ()   # questions for the owner before it is bought, wired or trusted
    on_hold: str = ""               # why the owner put it off
    source: str = ""                # a candidate source, only for a part that is to buy
    price: str = ""                 # the price seen there, with the date
    i2c: Tuple[int, ...] = ()       # 7-bit I2C addresses it uses or holds on the Mega's bus
    retired: str = ""               # the date it left service (destroyed, lost, replaced), YYYY-MM-DD
    retired_reason: str = ""        # why, with the decision or task that records it

    @property
    def unsure(self) -> bool:
        return any(note.startswith("?") for note in self.notes)

    @property
    def procurement(self) -> str:
        if self.stage != "planned":
            return "acquired"
        if self.on_hold:
            return "on hold"
        if self.part_choice and self.choice_confirmed and not self.confirm:
            return "to buy"
        return "outstanding"

    @property
    def questions(self) -> Tuple[str, ...]:
        """What the owner must confirm first. A planned item with no confirmed part always has one."""
        if self.stage == "planned" and not self.on_hold and not (self.part_choice and self.choice_confirmed) \
                and not self.confirm:
            return ("Which part exactly (maker and model)? None is recorded.",)
        return self.confirm

    @property
    def confirmation(self) -> str:
        return "confirm first" if self.questions else "confirmed"


@dataclass
class Inventory:
    items: List[Item]
    sketch: str = ""

    def item(self, ident: str) -> Optional[Item]:
        return next((i for i in self.items if i.id == ident), None)

    def active(self) -> "Inventory":
        """The items still in service. Retired items stay in the file as a record, but they hold no pins
        and leave the checks, capacity, stage, procurement and shopping counts: every one of those reads
        this. Calling it twice is the same as once."""
        if not any(i.retired for i in self.items):
            return self
        return Inventory(items=[i for i in self.items if not i.retired], sketch=self.sketch)

    def retired_items(self) -> List[Item]:
        return [i for i in self.items if i.retired]


@dataclass(frozen=True)
class Finding:
    level: str
    text: str


# ---- parsing ------------------------------------------------------------------------------------

def _text(raw: dict, key: str, where: str, default: Optional[str] = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str) or (default is None and not value):
        raise InventoryError(f"{where}: {key} must be a non-empty string")
    return value


def _choice(raw: dict, key: str, where: str, allowed: Sequence[str], default: Optional[str] = None) -> str:
    value = _text(raw, key, where, default)
    if value not in allowed:
        raise InventoryError(f"{where}: {key} {value!r} is not one of {', '.join(allowed)}")
    return value


def _pin(raw: dict, item: str, where: str) -> PinUse:
    if not isinstance(raw, dict):
        raise InventoryError(f"{where}: each pin is a table")
    board = _text(raw, "board", where)
    if not (is_mega_board(board) or board in ("csb1", "maestro", "pca9685", "pi")):
        raise InventoryError(f"{where}: board {board!r} is not one of mega, hut1..hut99, lift, enclosure, csb1, maestro, pca9685, pi")
    pin = _text(raw, "pin", where)
    if is_mega_board(board) and pin not in MEGA_PINS:
        raise InventoryError(f"{where}: {pin!r} is not a Mega 2560 pin (D0-D53, A0-A15)")
    driver = _text(raw, "driver", where, "")
    role = _choice(raw, "role", where, ROLES)
    if board == "pca9685":
        if pin not in PCA9685_CHANNELS or role != "pwm-channel" or not driver:
            raise InventoryError(f"{where}: a PCA9685 output is pin CH0-CH15, role pwm-channel, and names its "
                                 "board's item id in `driver`")
    elif role == "pwm-channel" or driver:
        raise InventoryError(f"{where}: role pwm-channel and `driver` are only for board pca9685")
    assigned = _choice(raw, "assigned", where, ASSIGNED)
    firmware = _text(raw, "firmware", where, "")
    if assigned == "firmware" and not firmware:
        raise InventoryError(f"{where}: a pin assigned by firmware names its constant in `firmware`")
    shared = raw.get("shared", False)
    if not isinstance(shared, bool) or (shared and board != "pca9685"):
        raise InventoryError(f"{where}: shared = true is only for a PCA9685 channel driving LEDs in parallel")
    return PinUse(item=item, board=board, pin=pin, role=role, assigned=assigned, driver=driver, shared=shared,
                  item_pin=_text(raw, "item_pin", where), firmware=firmware, pullup=bool(raw.get("pullup", False)), label=_text(raw, "label", where, ""))


def _date(raw: dict, where: str, key: str = "stage_date") -> str:
    value = raw.get(key, "")
    if isinstance(value, datetime.date):
        return value.isoformat()
    if not isinstance(value, str):
        raise InventoryError(f"{where}: {key} must be a date, YYYY-MM-DD")
    if value:
        try:
            datetime.date.fromisoformat(value)
        except ValueError as exc:
            raise InventoryError(f"{where}: {key} {value!r} is not YYYY-MM-DD") from exc
    return value


def _item_board(raw: dict, where: str) -> str:
    board = _text(raw, "board", where, "?")
    if board not in BOARDS and not HUT_BOARD.fullmatch(board):
        raise InventoryError(f"{where}: board {board!r} is not one of {', '.join(BOARDS)}, hut1..hut99, lift or enclosure")
    return board


def _item(raw: dict, where: str) -> Item:
    if not isinstance(raw, dict):
        raise InventoryError(f"{where}: each item is a table")
    ident = _text(raw, "id", where)
    where = f"{where} ({ident})"
    qty_raw = raw.get("qty", 1)
    if qty_raw == "?":
        qty: Optional[int] = None
    elif isinstance(qty_raw, int) and not isinstance(qty_raw, bool) and qty_raw >= 1:
        qty = qty_raw
    else:
        raise InventoryError(f"{where}: qty must be a whole number of at least 1, or \"?\"")
    needs_raw = raw.get("needs", {})
    if not isinstance(needs_raw, dict):
        raise InventoryError(f"{where}: needs must be a table")
    needs = []
    for key, count in needs_raw.items():
        if key not in NEED_KEYS:
            raise InventoryError(f"{where}: needs.{key} is not one of {', '.join(NEED_KEYS)}")
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise InventoryError(f"{where}: needs.{key} must be a whole number of at least 1")
        needs.append((key, count))
    pins = tuple(_pin(p, ident, f"{where} pins[{n}]") for n, p in enumerate(raw.get("pins", ())))
    notes = raw.get("notes", ())
    if isinstance(notes, str) or not all(isinstance(n, str) for n in notes):
        raise InventoryError(f"{where}: notes must be a list of strings")
    i2c = []
    for addr in raw.get("i2c", ()):
        try:
            value = int(addr, 16) if isinstance(addr, str) and addr.lower().startswith("0x") else -1
        except ValueError:
            value = -1
        if not 0x08 <= value <= 0x77:
            raise InventoryError(f"{where}: i2c {addr!r} is not a 7-bit address written like \"0x40\" (0x08-0x77)")
        i2c.append(value)
    confirm = raw.get("confirm", ())
    if isinstance(confirm, str) or not all(isinstance(q, str) and q for q in confirm):
        raise InventoryError(f"{where}: confirm must be a list of questions")
    draw = raw.get("draw_ma")
    if draw is not None and (not isinstance(draw, (int, float)) or isinstance(draw, bool) or draw <= 0):
        raise InventoryError(f"{where}: draw_ma must be a number above 0")
    retired = _date(raw, where, "retired")
    retired_reason = _text(raw, "retired_reason", where, "")
    if bool(retired) != bool(retired_reason):
        raise InventoryError(f"{where}: retired (the date) and retired_reason go together; give both or neither")
    return Item(id=ident, title=_text(raw, "title", where), kind=_choice(raw, "kind", where, KINDS),
                stage=_choice(raw, "stage", where, STAGES), board=_item_board(raw, where),
                qty=qty, device=_text(raw, "device", where, ""), place=_text(raw, "place", where, ""),
                part=_text(raw, "part", where, ""), stage_date=_date(raw, where),
                evidence=_text(raw, "evidence", where, ""), pins=pins, needs=tuple(needs),
                draw_ma=None if draw is None else float(draw), notes=tuple(notes),
                part_choice=_text(raw, "part_choice", where, ""),
                choice_confirmed=_text(raw, "choice_confirmed", where, ""), confirm=tuple(confirm),
                on_hold=_text(raw, "on_hold", where, ""), source=_text(raw, "source", where, ""),
                price=_text(raw, "price", where, ""), i2c=tuple(i2c),
                retired=retired, retired_reason=retired_reason)


def parse(data: dict) -> Inventory:
    if data.get("schema_version") != 1:
        raise InventoryError("schema_version must be 1")
    items: List[Item] = []
    seen: Set[str] = set()
    for n, raw in enumerate(data.get("items", ())):
        item = _item(raw, f"items[{n}]")
        if item.id in seen:
            raise InventoryError(f"items[{n}]: id {item.id!r} is used twice")
        seen.add(item.id)
        items.append(item)
    sketch = data.get("sketch", "")
    if not isinstance(sketch, str):
        raise InventoryError("sketch must be a repository path")
    return Inventory(items=items, sketch=sketch)


def load(path=DEFAULT_INVENTORY) -> Inventory:
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise InventoryError(f"cannot read {path}: {exc}") from exc
    return parse(data)


# ---- the sketch ---------------------------------------------------------------------------------

def firmware_pin(sketch_text: str, constant: str) -> Optional[str]:
    """The Mega pin a sketch gives `constant` ("kRedPin", or "detectors:B1" for a detector row)."""
    if constant.startswith("detectors:"):
        match = re.search(r'\{\s*"' + re.escape(constant.split(":", 1)[1]) + r'"\s*,\s*(\d+)', sketch_text)
    else:
        match = re.search(r"\b" + re.escape(constant) + r"\s*=\s*(\d+)\s*;", sketch_text)
    return f"D{match.group(1)}" if match else None


# READY-line words whose values are Mega pins. Any other word (bar, bar_board, lights, pilost, ...) carries PCA9685
# channels or I2C addresses, not pins; a word ending in _oe or _pin is a pin too.
READY_PIN_WORDS = ("occ", "rfid", "lamp")


def ready_pins(sketch_text: str) -> List[str]:
    """The Mega pins a sketch's READY line names.

    "READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,...,11 bar_board 0x43 bar_oe 5"
    gives D24, D17, D33, D32, D31, D5: the bar's channels and its board address are not Mega pins.
    """
    match = re.search(r'"READY\s+\S+\s+\S+\s*([^"]*)"', sketch_text)
    if not match:
        return []
    pins: List[str] = []
    word = ""
    for token in match.group(1).split():
        if re.fullmatch(r"[a-z][a-z0-9_]*", token) and not re.fullmatch(r"serial\d", token):
            word = token
            continue
        if not (word in READY_PIN_WORDS or word.endswith("_oe") or word.endswith("_pin")):
            continue
        for part in token.split(","):
            value = part.rsplit(":", 1)[-1]          # "B1:24" -> 24, "serial2:17" -> 17
            if re.fullmatch(r"\d+", value):
                pins.append(f"D{value}")
    return pins


# ---- checks -------------------------------------------------------------------------------------

def mega_uses(inv: Inventory, board: str = "mega") -> List[PinUse]:
    inv = inv.active()
    return [p for item in inv.items for p in item.pins if p.board == board]


def mega_boards(inv: Inventory) -> List[str]:
    """Every Mega with pins in the inventory: "mega" (hut 0, now) first, then the planned huts."""
    inv = inv.active()
    boards = {p.board for item in inv.items for p in item.pins if is_mega_board(p.board)} | {"mega"}
    return sorted(boards, key=lambda b: (b != "mega", len(b), b))


def _role_problem(use: PinUse) -> Optional[str]:
    pin, role = use.pin, use.role
    if role == "pwm" and pin not in MEGA_PWM:
        return "has no PWM (PWM: D2-D13, D44-D46)"
    if role == "analog-in" and not pin.startswith("A"):
        return "is not an analog input (A0-A15)"
    if role == "interrupt" and pin not in MEGA_INT:
        return "has no external interrupt (D2, D3, D18-D21)"
    if role == "serial-rx" and pin not in [rx for rx, _ in MEGA_UARTS.values()]:
        return "is not a hardware UART RX pin (D19, D17, D15)"
    if role == "serial-tx" and pin not in [tx for _, tx in MEGA_UARTS.values()]:
        return "is not a hardware UART TX pin (D18, D16, D14)"
    if role in MEGA_I2C and pin != MEGA_I2C[role]:
        return f"is not {role.upper()} (SDA D20, SCL D21)"
    if role in MEGA_SPI and pin != MEGA_SPI[role]:
        return f"is not {role.upper()} (D50-D53)"
    if role in ("servo", "vpin"):
        return f"is a Mega pin, but {role} is for the Maestro or the CSB1"
    return None


def _uart_of(pin: str) -> Optional[int]:
    for n, (rx, tx) in MEGA_UARTS.items():
        if pin in (rx, tx):
            return n
    return None


def claimed_pins(inv: Inventory, board: str = "mega") -> Dict[str, str]:
    """Mega pins taken by a bus a device uses, though no device is wired to them: why each is taken."""
    uses = mega_uses(inv, board)
    claimed: Dict[str, str] = {"D0": "USB serial RX0 (Serial0: USB and the bootloader)",
                               "D1": "USB serial TX0 (Serial0: USB and the bootloader)"}
    for use in uses:
        if use.role in ("serial-rx", "serial-tx"):
            n = _uart_of(use.pin)
            if n:
                for pin in MEGA_UARTS[n]:
                    claimed.setdefault(pin, f"Serial{n} (in use by {use.item})")
        if use.role in MEGA_I2C:
            for pin in MEGA_I2C.values():
                claimed.setdefault(pin, f"I2C bus (in use by {use.item})")
        if use.role in MEGA_SPI:
            for pin in MEGA_SPI.values():
                claimed.setdefault(pin, f"SPI bus (in use by {use.item})")
    return claimed


def _check_mega(inv: Inventory, board: str) -> List[Finding]:
    """The pin checks for one Mega 2560: "mega" (hut 0) or a planned hut's board."""
    out: List[Finding] = []
    where = "" if board == "mega" else f"{board} "
    uses = mega_uses(inv, board)
    by_pin: Dict[str, List[PinUse]] = {}
    for use in uses:
        by_pin.setdefault(use.pin, []).append(use)
        problem = _role_problem(use)
        if problem:
            out.append(Finding(CONFLICT, f"{use.item}: {use.pin} {problem}, but it is used as {use.role}"))
        if use.pin in ("D0", "D1"):
            out.append(Finding(CONFLICT, f"{use.item}: {use.pin} is Serial0 (USB and the bootloader): never wire a device or a bus to it"))
        if use.pin == MEGA_LED:
            out.append(Finding(WARN, f"{use.item}: D13 also drives the on-board LED"))
    for pin, users in by_pin.items():
        shared_bus = all(u.role in MEGA_I2C for u in users) and len({u.role for u in users}) == 1
        if len(users) > 1 and not shared_bus:
            names = ", ".join(f"{u.item} ({u.role})" for u in users)
            out.append(Finding(CONFLICT, f"{where}{pin} is used twice: {names}"))
    claimed = claimed_pins(inv, board)
    for use in uses:
        why = claimed.get(use.pin)
        if why and use.pin not in ("D0", "D1"):
            fits = (use.role in ("serial-rx", "serial-tx") and _uart_of(use.pin) is not None) or \
                   use.role in MEGA_I2C or use.role in MEGA_SPI
            if not fits:
                out.append(Finding(CONFLICT, f"{use.item}: {use.pin} is taken by {why}, but used as {use.role}"))
    return out


def check(inv: Inventory, system: Optional[ls.System] = None, sketch_text: Optional[str] = None) -> List[Finding]:
    inv = inv.active()
    out: List[Finding] = []
    for item in inv.items:
        if item.stage in NEEDS_EVIDENCE and not item.evidence:
            out.append(Finding(ERROR, f"{item.id}: stage {item.stage} needs evidence (who or what showed it)"))
        if item.stage != "planned" and not item.stage_date:
            out.append(Finding(WARN, f"{item.id}: stage {item.stage} has no stage_date"))
        if item.stage == "confirmed" and any(p.assigned == "proposed" for p in item.pins):
            out.append(Finding(WARN, f"{item.id}: confirmed working, but a pin is only proposed"))
        if (item.pins or item.place) and item.qty != 1:
            out.append(Finding(ERROR, f"{item.id}: an item with pins or a place is one unit (qty 1); split it"))
        if item.place and (item.device or item.part):
            out.append(Finding(ERROR, f"{item.id}: place {item.place!r} gives the device and part; leave them out"))
        if (item.source or item.price) and item.procurement != "to buy":
            out.append(Finding(WARN, f"{item.id}: a source or price is listed, but it is {item.procurement}, "
                                     "not to buy: never suggest buying a part that is not confirmed"))
        if item.choice_confirmed and not item.part_choice:
            out.append(Finding(ERROR, f"{item.id}: choice_confirmed without a part_choice"))
        if system is not None and item.device and item.device not in system.devices:
            out.append(Finding(ERROR, f"{item.id}: device {item.device!r} is not in kitt-system.toml"))
        for use in item.pins:
            if use.board != item.board and item.board != "?":
                out.append(Finding(WARN, f"{item.id}: pin {use.pin} is on {use.board}, the item says {item.board}"))

    for board in mega_boards(inv):
        out += _check_mega(inv, board)

    owners: Dict[Tuple[str, int], List[str]] = {}      # (the Mega whose bus, address) -> items
    for item in inv.items:
        buses = sorted({p.board for p in item.pins if is_mega_board(p.board) and p.role in MEGA_I2C})
        if item.i2c and not buses:
            out.append(Finding(ERROR, f"{item.id}: has I2C addresses but claims no Mega I2C pin (D20/D21)"))
        for bus in buses:
            for addr in item.i2c:
                owners.setdefault((bus, addr), []).append(item.id)
    for (bus, addr), ids in sorted(owners.items()):
        if len(ids) > 1:
            on = "" if bus == "mega" else f" on {bus}"
            out.append(Finding(CONFLICT, f"I2C address 0x{addr:02X}{on} is used twice: {', '.join(ids)}"))
    pcas = [i.id for i in inv.items if is_pca9685(i, inv)]
    at_70 = sorted({i for (bus, addr), ids in owners.items() if addr == PCA9685_ALLCALL for i in ids})
    if pcas and at_70:
        out.append(Finding(WARN, f"0x{PCA9685_ALLCALL:02X} ({', '.join(at_70)}) is also the All Call "
                                 f"address every PCA9685 answers at power-up ({', '.join(pcas)}): the sketch must "
                                 "clear MODE1 ALLCALL on each PCA9685"))

    channels: Dict[Tuple[str, str], List[PinUse]] = {}
    for item in inv.items:
        for use in item.pins:
            if use.board != "pca9685":
                continue
            channels.setdefault((use.driver, use.pin), []).append(use)
            board = inv.item(use.driver)
            if board is None:
                out.append(Finding(ERROR, f"{item.id}: {use.pin} is on driver {use.driver!r}, which is not an item"))
            elif not board.i2c:
                out.append(Finding(ERROR, f"{item.id}: driver {use.driver} has no I2C address (i2c = [\"0x40\"])"))
    for (driver, channel), on_channel in sorted(channels.items()):
        if len(on_channel) > 1 and not all(u.shared for u in on_channel):
            ids = ", ".join(u.item for u in on_channel)
            out.append(Finding(CONFLICT, f"{driver} {channel} is used twice: {ids} "
                                         "(LEDs wired in parallel on purpose: shared = true on every row)"))

    servos = sum(1 for item in inv.items for p in item.pins if p.board == "maestro") + \
        sum(count for item in inv.items for key, count in item.needs if key == "servo")
    if servos > MAESTRO_CHANNELS:
        out.append(Finding(CONFLICT, f"{servos} servos planned, the Mini Maestro 12 has {MAESTRO_CHANNELS} channels"))

    uses = mega_uses(inv)                 # the sketch is hut 0's (kitt_mega)
    fw = [u for u in uses if u.assigned == "firmware"]
    if sketch_text is None:
        if fw:
            out.append(Finding(NOTE, f"sketch {inv.sketch or '(none named)'} is not in this checkout: "
                                     f"{len(fw)} firmware pins not checked against it"))
    else:
        for use in fw:
            actual = firmware_pin(sketch_text, use.firmware)
            if actual is None:
                out.append(Finding(ERROR, f"{use.item}: {use.firmware} is not in the sketch"))
            elif actual != use.pin:
                out.append(Finding(CONFLICT, f"{use.item}: inventory says {use.pin}, the sketch's "
                                             f"{use.firmware} is {actual}"))
        listed = {u.pin for u in fw}
        for pin in ready_pins(sketch_text):
            if pin not in listed:
                out.append(Finding(WARN, f"the sketch's READY line names {pin}, which no firmware pin here lists"))
    return out


# ---- capacity -----------------------------------------------------------------------------------

@dataclass
class Capacity:
    free: Dict[str, List[str]] = field(default_factory=dict)     # kind -> free pins of that kind
    asked: Dict[str, Dict[str, int]] = field(default_factory=dict)  # scenario -> need -> count
    short: Dict[str, Dict[str, int]] = field(default_factory=dict)  # scenario -> need -> count that does not fit
    uncounted: List[Item] = field(default_factory=list)
    used: int = 0
    claimed: int = 0
    servos: int = 0
    shield_ports: int = 0
    reader_uarts: int = 3          # Serial1-3 not taken by something other than a serial reader


def free_pins(inv: Inventory) -> List[str]:
    taken = {u.pin for u in mega_uses(inv)} | set(claimed_pins(inv))
    return [p for p in MEGA_PINS if p not in taken]


def _allocate(free: List[str], needs: Dict[str, int]) -> Dict[str, int]:
    """Give each need pins from `free`, scarcest kind first; return what does not fit."""
    pool = list(free)
    short: Dict[str, int] = {}

    def take(count: int, ok) -> int:
        got = 0
        for pin in [p for p in pool if ok(p)]:
            if got == count:
                break
            pool.remove(pin)
            got += 1
        return count - got

    plain = lambda p: p not in MEGA_PWM and p not in MEGA_INT and not p.startswith("A") and p != MEGA_LED
    order = [
        ("uart_rx", lambda p: p in [rx for rx, _ in MEGA_UARTS.values()] and _uart_of(p) and
         MEGA_UARTS[_uart_of(p)][1] in pool),
        ("interrupt", lambda p: p in MEGA_INT),
        ("analog", lambda p: p.startswith("A")),
        ("pwm", lambda p: p in MEGA_PWM),
    ]
    for key, ok in order:
        count = needs.get(key, 0)
        if key == "uart_rx" and count:
            missing = 0
            for _ in range(count):
                cand = [p for p in pool if ok(p)]
                if not cand:
                    missing += 1
                    continue
                pool.remove(cand[0])
                pool.remove(MEGA_UARTS[_uart_of(cand[0])][1])   # the TX of that UART goes with it
            if missing:
                short[key] = missing
        elif count:
            left = take(count, ok)
            if left:
                short[key] = left
    if needs.get("digital"):
        left = take(needs["digital"], plain)
        left = take(left, lambda p: True) if left else 0
        if left:
            short["digital"] = left
    return short


def capacity(inv: Inventory) -> Capacity:
    inv = inv.active()
    cap = Capacity()
    free = free_pins(inv)
    cap.used = len({u.pin for u in mega_uses(inv)})
    kinds = {i.id: i.kind for i in inv.items}
    # A UART is left for readers unless something other than a reader (a sensor) uses it: RS-485, a DCC interrupt ...
    other = {u.pin for u in mega_uses(inv)
             if u.role not in ("serial-rx", "serial-tx") or kinds.get(u.item) != "sensor"}
    cap.reader_uarts = sum(1 for n, (rx, tx) in MEGA_UARTS.items() if n and rx not in other and tx not in other)
    cap.claimed = len(set(claimed_pins(inv)) - {u.pin for u in mega_uses(inv)})
    cap.free = {
        "all": free,
        "uart_rx": [rx for n, (rx, tx) in MEGA_UARTS.items() if n and rx in free and tx in free],
        "analog": [p for p in free if p.startswith("A")],
        "pwm": [p for p in free if p in MEGA_PWM],
        "interrupt": [p for p in free if p in MEGA_INT],
    }
    sensors: Dict[str, int] = {}
    everything: Dict[str, int] = {}
    for item in inv.items:
        if item.qty is None and item.board in ("mega", "?") and not item.pins and not item.needs:
            if item.kind in ("sensor", "light"):
                cap.uncounted.append(item)
        for key, count in item.needs:
            if key == "servo":
                continue
            if item.board == "mega":
                sensors[key] = sensors.get(key, 0) + count
            if item.board in ("mega", "?"):
                everything[key] = everything.get(key, 0) + count
    cap.asked = {"sensors and lights": sensors, "plus actuators": everything}
    cap.short = {name: _allocate(free, needs) for name, needs in cap.asked.items()}
    cap.servos = sum(1 for item in inv.items for p in item.pins if p.board == "maestro") + \
        sum(count for item in inv.items for key, count in item.needs if key == "servo")
    gvs_roles = ("digital-in", "digital-out", "pwm", "analog-in", "interrupt")
    cap.shield_ports = sum(1 for u in mega_uses(inv) if u.role in gvs_roles) + \
        sum(count for item in inv.items if item.board == "mega"
            for key, count in item.needs if key in ("digital", "analog", "pwm", "interrupt"))
    return cap


# ---- report -------------------------------------------------------------------------------------

def _units(items: Sequence[Item]) -> str:
    known = sum(i.qty for i in items if i.qty is not None)
    unknown = sum(1 for i in items if i.qty is None)
    return f"{known}" + (f" + {unknown} group(s) of unknown size" if unknown else "")


def stage_counts(inv: Inventory) -> List[Tuple[str, int, str]]:
    inv = inv.active()
    return [(stage, sum(1 for i in inv.items if i.stage == stage),
             _units([i for i in inv.items if i.stage == stage])) for stage in STAGES]


def device_rows(inv: Inventory) -> List[Dict[str, object]]:
    """One plain row per item, most advanced stage first, for a table (Cirkitt's Devices & pins view)."""
    inv = inv.active()
    rows = []
    for item in sorted(inv.items, key=lambda i: (-STAGES.index(i.stage), i.id)):
        rows.append({
            "id": item.id, "title": item.title, "kind": item.kind, "stage": item.stage,
            "stage_label": STAGE_LABELS[item.stage], "panel": STAGE_PANEL[item.stage],
            "stage_date": item.stage_date, "evidence": item.evidence, "board": item.board,
            "qty": "?" if item.qty is None else item.qty, "device": item.device, "place": item.place,
            "part": item.part, "pins": _pins_text(item), "unsure": item.unsure, "notes": list(item.notes),
            "procurement": item.procurement, "confirmation": item.confirmation,
            "questions": list(item.questions), "part_choice": item.part_choice,
            "choice_confirmed": item.choice_confirmed, "on_hold": item.on_hold,
            "source": item.source, "price": item.price, "i2c": [f"0x{a:02X}" for a in item.i2c],
        })
    return rows


def _pins_text(item: Item) -> str:
    parts = []
    for p in item.pins:
        mark = "" if p.assigned == "firmware" else "*"
        where = p.driver if p.board == "pca9685" else p.board
        parts.append(f"{p.pin}{mark}" if p.board in ("mega", "maestro") else f"{where}:{p.pin}{mark}")
    for key, count in item.needs:
        parts.append(f"needs {count} {key}")
    return " ".join(parts) or "-"


def pin_map_rows(inv: Inventory, board: str = "mega") -> List[Tuple[str, str, str]]:
    """(pin, what the pin can do, what uses it) for every pin of one Mega ("mega" = hut 0, or "hut1" ...)."""
    users: Dict[str, List[str]] = {}
    for use in mega_uses(inv, board):
        what = f"{use.item}{' ' + use.label if use.label else ''} ({use.role}"
        what += ", fw " + use.firmware if use.assigned == "firmware" else ", proposed"
        users.setdefault(use.pin, []).append(what + ")")
    claimed = claimed_pins(inv, board)
    rows = []
    for pin in MEGA_PINS:
        caps = []
        if pin in MEGA_PWM:
            caps.append("PWM")
        if pin in MEGA_INT:
            caps.append("INT")
        n = _uart_of(pin)
        if n is not None:
            caps.append(f"{'RX' if MEGA_UARTS[n][0] == pin else 'TX'}{n}")
        caps += [r.split("-")[1].upper() for r, p in {**MEGA_I2C, **MEGA_SPI}.items() if p == pin]
        if pin.startswith("A"):
            caps.append(f"analog (D{54 + int(pin[1:])})")
        if pin == MEGA_LED:
            caps.append("LED")
        use = "; ".join(users.get(pin, [])) or (f"taken: {claimed[pin]}" if pin in claimed else "free")
        rows.append((pin, " ".join(caps), use))
    return rows


def verdict(cap: Capacity) -> List[str]:
    lines = []
    short = cap.short["sensors and lights"]
    pins_short = {k: n for k, n in short.items() if k != "uart_rx"}
    if not pins_short:
        lines.append("Pins: YES. Every planned sensor and light that has a count fits on ONE Mega, "
                     f"with {len(cap.free['all'])} pins still free.")
    else:
        lines.append("Pins: NO. Short of " + ", ".join(f"{n} {k}" for k, n in pins_short.items()) + ".")
    if "uart_rx" in short:
        lines.append(f"RFID: NO. {short['uart_rx']} reader(s) do not fit. A reader needs a hardware UART: the Mega "
                     f"has 3 (Serial1-3), and {cap.reader_uarts} of them are left for readers.")
    else:
        lines.append("RFID: YES. Every planned reader has a hardware UART.")
    more = {k: n for k, n in cap.short["plus actuators"].items() if k != "uart_rx"}
    lines.append("If the actuators (lift, elevator, fridge relays) also go on the Mega: " +
                 ("their pins fit too." if not more else "short of " + ", ".join(f"{n} {k}" for k, n in more.items()) + "."))
    if cap.uncounted:
        lines.append("Not counted, no number yet: " + "; ".join(i.title for i in cap.uncounted) + ".")
    return lines


OPTIONS = [
    "RFID readers 4-8, keeping one Mega: an I2C-to-UART bridge (for example NXP SC16IS752, two UARTs per "
    "chip, several addresses) on D20/D21, shared with the PCA9685s. Uses no more Mega pins. Check the "
    "chip's datasheet and a library before buying.",
    "A second Mega or another microcontroller: 3 more UARTs and 70 more pins on a Mega. Separate "
    "microcontrollers are approved (D-203), but for now the one Mega runs everything; the original Mega goes "
    "to EPICAC central command and control eventually, and the lift and hut boards follow BD-FLOW's proposals.",
    "Readers straight to the Pi with USB-serial adapters (one per reader): no Mega pins; the Pi's ports and "
    "cable length set the limit.",
    "RS-485 nodes (one small board per reader cluster, one bus back to the Mega's spare UART): for a large "
    "layout with long runs. More to build.",
    "Servos and lights on PCA9685 boards (Mom-reported, M-03, U-01): channels on the I2C pins already reserved, not Mega pins.",
    "ESP32 nodes for the lift, fridge and elevator (firmware/README.md): moves their pins off the Mega, but "
    "the owner's rule keeps sensors on the Mega for now.",
]


def report(inv: Inventory, system: Optional[ls.System] = None, sketch_text: Optional[str] = None) -> str:
    retired = inv.retired_items()
    inv = inv.active()
    out: List[str] = ["KITT device inventory (hardware/wiring/inventory.toml)", ""]
    out.append("Stages (devices / units):")
    for stage, n, units in stage_counts(inv):
        out.append(f"  {STAGE_LABELS[stage]:32} {n:3} / {units:6}  Cirkitt: {STAGE_PANEL[stage]}")
    out.append(f"  {'total':32} {len(inv.items):3} / {_units(inv.items)}")
    out.append("Procurement (details: --shopping):")
    for state, n, units in procurement_counts(inv):
        out.append(f"  {state:32} {n:3} / {units}")
    out += ["", "Devices (pins: * = proposed, not wired; ? = something not sure, see notes):"]
    out.append(f"  {'id':16} {'stage':10} {'date':10} {'board':7} {'qty':3}  {'pins':28} title")
    for row in device_rows(inv):
        flag = " ?" if row["unsure"] else ""
        out.append(f"  {row['id']:16} {row['stage']:10} {row['stage_date'] or '-':10} {row['board']:7} "
                   f"{row['qty']!s:>3}  {row['pins']:28} {row['title']}{flag}")
        if row["evidence"]:
            out.append(f"  {'':16} evidence: {row['evidence']}")
    if retired:
        out += ["", "Retired (kept as a record; left out of every count, pin and check above and below):"]
        out += [f"  {i.id:16} {i.retired:10} {i.title}: {i.retired_reason}" for i in retired]
    out += ["", pin_map_text(inv), ""]
    cap = capacity(inv)
    out.append("Capacity: does everything fit on ONE Mega?")
    out += [f"  {line}" for line in verdict(cap)]
    out.append(f"  Mega pins: {cap.used} used, {cap.claimed} taken by a bus or USB, {len(cap.free['all'])} free "
               f"of {len(MEGA_PINS)} (free: {len(cap.free['analog'])} analog, {len(cap.free['pwm'])} PWM, "
               f"{len(cap.free['interrupt'])} interrupt, {len(cap.free['uart_rx'])} hardware UART).")
    for name, needs in cap.asked.items():
        if needs:
            out.append(f"  Still to place ({name}): " + ", ".join(f"{n} {k}" for k, n in needs.items()))
    if cap.servos:
        out.append(f"  Maestro: {cap.servos} servo channels planned of {MAESTRO_CHANNELS}.")
    out.append(f"  Sensor Shield: {cap.shield_ports} 3-pin (G-V-S) ports needed; the shield's own port count "
               f"is not recorded.")
    on_mega = [i for i in inv.items if i.board == "mega" and i.kind in ("sensor", "light")]
    known = [i for i in on_mega if i.draw_ma is not None]
    out.append(f"  5 V draw on the Mega: recorded for {len(known)} of {len(on_mega)} sensors and lights "
               f"({sum(i.draw_ma for i in known):.0f} mA). On USB power the Mega's polyfuse limits it to "
               f"{MEGA_USB_MA} mA.")
    out += ["", "Options when something does not fit (the owner decides):"]
    out += [f"  - {o}" for o in OPTIONS]
    findings = check(inv, system, sketch_text)
    out += ["", "Checks:"]
    out += [f"  {f.level:8} {f.text}" for f in findings] or ["  OK       no problems found"]
    return "\n".join(out)


def procurement_counts(inv: Inventory) -> List[Tuple[str, int, str]]:
    inv = inv.active()
    return [(state, sum(1 for i in inv.items if i.procurement == state),
             _units([i for i in inv.items if i.procurement == state])) for state in PROCUREMENT]


def open_questions(inv: Inventory) -> List[Tuple[str, List[str]]]:
    """Each question for the owner once, with the items waiting on it, in file order."""
    inv = inv.active()
    asked: Dict[str, List[str]] = {}
    for item in inv.items:
        for question in item.questions:
            asked.setdefault(question, []).append(item.id)
    return list(asked.items())


def shopping_text(inv: Inventory) -> str:
    inv = inv.active()
    out = ["KITT shopping list (hardware/wiring/inventory.toml)",
           "Rule: never buy a part whose choice the owner has not confirmed.", ""]
    for state, n, units in procurement_counts(inv):
        out.append(f"  {state:12} {n:3} items / {units} units")
    buy = [i for i in inv.items if i.procurement == "to buy"]
    out += ["", "TO BUY (part confirmed by the owner):"]
    for i in buy:
        qty = "?" if i.qty is None else i.qty
        out.append(f"  {qty!s:>3} x {i.part_choice}  [{i.id}]  confirmed: {i.choice_confirmed}")
        out.append(f"        source: {i.source or 'none found yet'}   price: {i.price or '-'}")
    if not buy:
        out.append("  Nothing yet: no planned part has an owner-confirmed choice. Answer the questions below first.")
    out += ["", "CONFIRM FIRST (questions for the owner; nothing waiting on one is to be bought):"]
    for n, (question, items) in enumerate(open_questions(inv), 1):
        out.append(f"  Q{n}. {question}")
        out.append(f"       for: {', '.join(items)}")
    hold = [i for i in inv.items if i.procurement == "on hold"]
    out += ["", "ON HOLD (owner put off):"]
    out += [f"  {i.id:22} {i.title}: {i.on_hold}" for i in hold] or ["  none"]
    have = [i for i in inv.items if i.procurement == "acquired"]
    out += ["", "ACQUIRED (KITT has it; stage acquired or later):"]
    out += [f"  {i.id:22} {i.stage:10} {i.title}{'  (open question)' if i.questions else ''}" for i in have] \
        or ["  none"]
    return "\n".join(out)


def is_pca9685(item: Item, inv: Inventory) -> bool:
    """A PCA9685 board: a channel's driver, or an item with an address whose part or title says PCA9685."""
    if any(u.board == "pca9685" and u.driver == item.id for i in inv.items for u in i.pins):
        return True
    return bool(item.i2c) and "PCA9685" in f"{item.part_choice} {item.title}".upper()


def pca9685_use(inv: Inventory) -> Dict[str, List[Tuple[str, str]]]:
    """Each PCA9685 driver item (an item that drivers' channels name) -> its used channels, in order."""
    inv = inv.active()
    out: Dict[str, List[Tuple[str, str]]] = {}
    for item in inv.items:
        for use in item.pins:
            if use.board == "pca9685":
                out.setdefault(use.driver, []).append((use.pin, item.id))
    return {d: sorted(t, key=lambda ct: int(ct[0][2:])) for d, t in sorted(out.items())}


def pin_map_text(inv: Inventory, board: str = "mega") -> str:
    inv = inv.active()
    name = "hut 0 (now)" if board == "mega" else f"{board} (next stage, planned)"
    lines = [f"Arduino Mega 2560 pin map, {name}:"]
    for pin, caps, use in pin_map_rows(inv, board):
        lines.append(f"  {pin:4} {caps:18} {use}")
    on_bus = {i.id for i in inv.items for p in i.pins if p.board == board and p.role in MEGA_I2C}
    used = sorted((a, i.id) for i in inv.items if i.id in on_bus for a in i.i2c)
    lines.append("I2C bus (D20/D21) addresses: " + (", ".join(f"0x{a:02X} {ident}" for a, ident in used) or "none"))
    for driver, taken in pca9685_use(inv).items():
        if driver not in on_bus:
            continue
        lines.append(f"PCA9685 {driver}: {len({ch for ch, _ in taken})} of {len(PCA9685_CHANNELS)} channels used"
                     + (f" ({', '.join(f'{ch} {ident}' for ch, ident in taken)})" if taken else ""))
    return "\n".join(lines)


def failed(findings: Sequence[Finding]) -> bool:
    return any(f.level in (ERROR, CONFLICT) for f in findings)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="KITT's device inventory: stages, Mega pins and capacity.")
    parser.add_argument("--inventory", default=str(DEFAULT_INVENTORY))
    parser.add_argument("--system", default=str(ls.DEFAULT_SYSTEM))
    parser.add_argument("--sketch", help="the Mega sketch to check pins against (default: the file's `sketch`)")
    parser.add_argument("--pins", action="store_true", help="print the Mega pin map only")
    parser.add_argument("--board", default="mega", help="with --pins: which Mega (mega = hut 0, hut1 ..., lift)")
    parser.add_argument("--shopping", action="store_true",
                        help="print the shopping list: to buy, confirm first, on hold, acquired")
    args = parser.parse_args(argv)
    try:
        inv = load(args.inventory)
        system = ls.load_system(args.system)
    except (InventoryError, ls.SystemError_) as exc:
        print(f"inventory: {exc}", file=sys.stderr)
        return 2
    if args.pins:
        if not is_mega_board(args.board):
            print(f"inventory: --board {args.board!r} is not mega, hut1..hut99, lift or enclosure", file=sys.stderr)
            return 2
        print(pin_map_text(inv, args.board))
        return 0
    if args.shopping:
        print(shopping_text(inv))
        return 0
    sketch_text = None
    if args.sketch:                       # asked for by name: it must be there
        try:
            sketch_text = pathlib.Path(args.sketch).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"inventory: cannot read --sketch {args.sketch}: {exc}", file=sys.stderr)
            return 2
    elif inv.sketch and (ls.REPO / inv.sketch).is_file():
        sketch_text = (ls.REPO / inv.sketch).read_text(encoding="utf-8")   # absent: reported as a NOTE
    print(report(inv, system, sketch_text))
    return 1 if failed(check(inv, system, sketch_text)) else 0


if __name__ == "__main__":
    sys.exit(main())
