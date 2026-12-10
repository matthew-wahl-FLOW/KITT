"""The KITT throttle's rules (docs/throttle-design.md): which modes a loco may be driven in, what
each mode allows, speed zones on automated routes, the debug raw-command tiers, and warnings.

Pure functions and small dataclasses: no window, no device, no clock. The Throttle window
(throttle_gui.py) asks these before it does anything, and its tests check them directly.

Modes:
- SEMI ("semi-auto"): a loco on an automated route. Speed and sound only, and speed only where the
  route's zone says it is free. No password.
- FULL ("full control"): a loco not on an automated route. Speed, direction, functions, turnouts.
  Turnout interlock and block protection stay on (switching the interlock off asks for the password
  again). Pi login password.
- DEBUG: any loco, several at once. Overrides the software safeties, never the e-stop. Raw DCC-EX
  commands in three tiers. Pi login password and a typed confirmation.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

SEMI, FULL, DEBUG = "semi-auto", "full control", "debug"
MODES = (SEMI, FULL, DEBUG)
FREE, LOCKED = "free", "locked"
ALLOWED, CONFIRM, BLOCKED = "allowed", "confirm", "blocked"
IDLE_TIMEOUT_S = {FULL: 10 * 60.0, DEBUG: 15 * 60.0}
CONFIRM_WORD = "CONFIRM"
MAX_SPEED = 126

REPO = pathlib.Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class ModeOption:
    mode: str
    available: bool
    reason: str               # why not, or what it allows
    password: bool            # needs the Pi login password
    confirm: bool = False     # also needs CONFIRM typed


def mode_options(on_automation: bool, password_works: bool = True) -> List[ModeOption]:
    """What the mode buttons show for a loco. ``password_works``: the login check is usable."""
    no_pw = "" if password_works else " The password check is not available on this Pi."
    if on_automation:
        return [
            ModeOption(SEMI, True, "speed and sound on the automated route; the route keeps the turnouts", False),
            ModeOption(FULL, False, "not while it is on an automated route: hand it back, or let the run "
                                    "end, first", True),
            ModeOption(DEBUG, password_works, "overrides the software safeties (never the e-stop)." + no_pw,
                       True, True),
        ]
    return [
        ModeOption(SEMI, False, "only for a loco on an automated route (a scheduled run)", False),
        ModeOption(FULL, password_works, "speed, direction, sound and turnouts; interlocks on." + no_pw, True),
        ModeOption(DEBUG, password_works, "overrides the software safeties (never the e-stop)." + no_pw, True, True),
    ]


@dataclass(frozen=True)
class Abilities:
    speed: bool
    direction: bool
    functions: bool
    turnouts: bool
    interlock_switch: bool    # may switch the turnout interlock off (asks for the password again)
    raw: bool
    several_locos: bool
    block_protection: bool    # refuse speed into a block that is not clear
    speed_note: str = ""


def abilities(mode: Optional[str], zone: Optional[str] = None) -> Abilities:
    """What the controls allow in ``mode``. ``zone``: the speed zone the loco is in (semi-auto)."""
    if mode == SEMI:
        free = zone == FREE
        note = ("" if free else "speed locked here: the route sets the speed in this part"
                if zone == LOCKED else "speed locked: where the loco is on the route is not known")
        return Abilities(free, False, True, False, False, False, False, True, note)
    if mode == FULL:
        return Abilities(True, True, True, True, True, False, False, True)
    if mode == DEBUG:
        return Abilities(True, True, True, True, False, True, True, False)
    return Abilities(False, False, False, False, False, False, False, True, "choose a mode first")


# -- speed zones on automated routes --------------------------------------------------------

@dataclass(frozen=True)
class RouteZones:
    name: str
    route: int                         # EX-RAIL route id that starts the run
    zones: Dict[str, str]              # block -> FREE / LOCKED; a block not listed is LOCKED
    notes: Dict[str, str] = field(default_factory=dict)   # block -> why it is locked


def load_zones(path: pathlib.Path) -> Tuple[Dict[int, RouteZones], str]:
    """automation.toml in the layout folder: [[routes]] name, route, [[routes.zones]] blocks, speed,
    why. Returns (by route id, problem)."""
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}, ""
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, f"cannot read {pathlib.Path(path).name}: {exc}"
    out: Dict[int, RouteZones] = {}
    for i, raw in enumerate(data.get("routes", [])):
        where = f"routes[{i}]"
        try:
            name, route = str(raw["name"]), int(raw["route"])
            zones: Dict[str, str] = {}
            notes: Dict[str, str] = {}
            for zone in raw.get("zones", []):
                speed = zone["speed"]
                if speed not in (FREE, LOCKED):
                    raise ValueError(f"speed must be {FREE!r} or {LOCKED!r}")
                for block in zone["blocks"]:
                    zones[str(block)] = speed
                    if zone.get("why"):
                        notes[str(block)] = str(zone["why"])
            out[route] = RouteZones(name, route, zones, notes)
        except (KeyError, TypeError, ValueError) as exc:
            return out, f"automation.toml {where}: {exc}"
    return out, ""


def zone_at(zones: Optional[RouteZones], block: Optional[str]) -> Optional[str]:
    """FREE or LOCKED where the loco is; None when its block is not known. Unlisted blocks are LOCKED."""
    if block is None:
        return None
    if zones is None:
        return LOCKED
    return zones.zones.get(block, LOCKED)


# -- what the throttle would send -----------------------------------------------------------

def cmd_speed(cab: int, speed: int, forward: bool) -> str:
    speed = max(0, min(MAX_SPEED, int(speed)))
    return f"<t {cab} {speed} {1 if forward else 0}>"


def cmd_function(cab: int, fn: int, on: bool) -> str:
    return f"<F {cab} {fn} {1 if on else 0}>"


def cmd_turnout(ident: int, thrown: bool) -> str:
    return f"<T {ident} {1 if thrown else 0}>"


ESTOP = ("<!>", "<0>")       # every loco stopped, then all track power off


# -- debug raw commands ---------------------------------------------------------------------

_BLOCKED = (
    (re.compile(r"^<e>$"), "erases the CSB1's stored settings, with no undo"),
    (re.compile(r"^<E>$"), "saves the current definitions permanently"),
    (re.compile(r"^<= ?[A-H] DCX?\b", re.I), "puts DC on the rails: every loco runs uncontrolled"),
    (re.compile(r"^<\+"), "WiFi/AT passthrough to the radio module"),
)
_ALLOWED = (
    (re.compile(r"^<t( -?\d{1,5})? \d{1,5} -?\d{1,3} [01]>$"), "loco speed and direction"),
    (re.compile(r"^<F \d{1,5} \d{1,2} [01]>$"), "loco function"),
    (re.compile(r"^<!>$"), "emergency stop all locos"),
    (re.compile(r"^<T \d{1,5} [01]>$"), "throw or close a turnout"),
    (re.compile(r"^</ ?(START|PAUSE|RESUME|KILL ALL|KILL \d+|FREE \d+|RESERVE \d+|LATCH \d+|UNLATCH \d+)\b[^>]*>$"),
     "EX-RAIL control"),
    (re.compile(r"^<[01]( (MAIN|PROG))?>$"), "track power"),
    (re.compile(r"^<(s|R|Q|c|#|=|T|S|Z|J [A-Z]+|D CABS|V \d+ \d+)>$"), "a read or status query"),
)
_CONFIRM_WHY = (
    (re.compile(r"^<[wbWB] "), "writes decoder CVs (CV1 changes the address, CV8 = 8 resets the decoder)"),
    (re.compile(r"^<D RESET>$"), "reboots the CSB1: power drops, every sequence stops"),
    (re.compile(r"^<= ?[A-H] "), "changes what a track output is"),
    (re.compile(r"^<1 JOIN>$"), "joins the programming track to the main: PROG goes live at full power"),
    (re.compile(r"^<[TSZ] \d+ "), "defines a turnout, sensor or output, or drives a CSB1 output pin"),
)


def classify_raw(command: str) -> Tuple[str, str]:
    """(ALLOWED / CONFIRM / BLOCKED, what it does). Anything not recognised needs CONFIRM."""
    command = command.strip()
    if not (command.startswith("<") and command.endswith(">")) or "\n" in command:
        return BLOCKED, "not a single DCC-EX command (<...>)"
    for pattern, why in _BLOCKED:
        if pattern.search(command):
            return BLOCKED, why
    for pattern, why in _ALLOWED:
        if pattern.match(command):
            return ALLOWED, why
    for pattern, why in _CONFIRM_WHY:
        if pattern.match(command):
            return CONFIRM, why
    return CONFIRM, "not a command the throttle knows: check what it does before confirming"


# -- warnings and refusals ------------------------------------------------------------------

@dataclass(frozen=True)
class Driven:
    """A loco being driven: what the throttle wants and what the layout says ahead of it."""

    cab: int
    speed: int
    block: Optional[str]
    next_block: Optional[str]          # the first block ahead, from link_locos.paths
    next_clear: Optional[bool]         # None: not known


def warnings(driven: Sequence[Driven]) -> List[str]:
    """Plain words for every moving loco heading into a block that is not clear, or another
    driven loco's block."""
    out = []
    taken = {d.block: d.cab for d in driven if d.block}
    for d in driven:
        if d.speed <= 0:
            continue
        if d.next_block and d.next_block in taken and taken[d.next_block] != d.cab:
            out.append(f"{d.cab} is heading into {d.next_block}, where {taken[d.next_block]} is")
        elif d.next_clear is False:
            out.append(f"{d.cab} is heading into {d.next_block}, which is occupied or not known to be clear")
        elif d.block is None:
            out.append(f"{d.cab} is moving and KITT does not know where it is")
    return out


def refuse_speed(mode: str, d: Driven) -> str:
    """Why a speed above 0 would be refused under block protection, or ""."""
    if mode == DEBUG or d.speed <= 0:
        return ""
    if d.block is None:
        return f"{d.cab}'s location is not known, so the block ahead cannot be checked"
    if d.next_clear is not True:
        return f"the block ahead of {d.cab} ({d.next_block or 'unknown'}) is not known to be clear"
    return ""


def refuse_turnout(mode: str, interlock_on: bool, turnout_block: Optional[str], block_states: Dict[str, str]) -> str:
    """Why a turnout throw would be refused by the interlock, or "". ``block_states``: block -> link_layout
    state word (OCCUPIED, FREE, UNKNOWN, NO_DETECTOR)."""
    if mode == DEBUG or not interlock_on:
        return ""
    if turnout_block is None:
        return "the turnout's block is not known"
    state = block_states.get(turnout_block)
    if state != "free":
        return f"the turnout's block ({turnout_block}) is {state or 'unknown'}: the interlock keeps it as it is"
    return ""
