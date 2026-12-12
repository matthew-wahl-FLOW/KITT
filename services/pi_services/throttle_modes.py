"""The KITT throttle's rules (docs/throttle-design.md): which modes a loco may be driven in, what
each mode allows, speed zones on automated routes, the debug raw-command tiers, and warnings.

Pure functions and small dataclasses: no window, no device, no clock. The Throttle window
(throttle_gui.py) asks these before it does anything, and its tests check them directly.

Modes:
- SEMI ("semi-auto"): any loco, on an automated route or running free. Speed and sound only: no
  direction, and KITT keeps the turnouts and every safety rule. On an automated route, speed only
  where the route's zone says it is free. No password.
- FULL ("full control"): a loco not on an automated route. Speed, direction, functions, turnouts.
  Turnout interlock and block protection stay on (switching the interlock off asks for the password
  again). Pi login password.
- DEBUG ("throttle debug"): any loco, several at once. Overrides the software safeties, never the
  e-stop, and (owner, 2026-12-10) never block protection: no mode may drive a loco into a block known
  to be occupied. Only debug may switch the right-of-way rules off. Raw DCC-EX commands in three
  tiers; anything not on the throttle's lists is blocked (2026-12-11). Opens only from KITT LINK in admin mode (owner, 2026-12-11): the one admin in KITT LINK's
  Console covers it, so it asks no password, only a typed CONFIRM (admin_token.py carries the proof).

Unknown occupancy (owner, 2026-12-11): every throttle mode is driving by hand, so a loco may go into a
block whose occupancy is UNKNOWN (no detector, or no reading yet), with a clear warning. Anything
automatic (scheduled runs, right-of-way diverts, beer runs) needs known occupancy: ``refuse_speed``
with ``automatic=True`` refuses UNKNOWN too, and ``refuse_automation`` checks every block a run uses.

HALT (occupancy.py): while KITT is halted (a detector reported a train no train accounts for, a route
or direction was contradicted) every speed above 0 is refused in every mode. Only throttle debug may
override it, with CONFIRM; only an admin in KITT LINK's admin mode clears it.

Every turnout throw, in every mode, also needs the turnout's IR foul sensor to confirm it clear.
Those sensors are not fitted yet, so an unknown reading counts as fouled and the throw is refused.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import occupancy as oc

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


SEMI_FREE_RUNNING = "speed and sound only (it keeps its direction); KITT keeps the turnouts and the safety rules"
DEBUG_REASON = ("overrides the software safeties, but never the e-stop, never enters a block known to be "
                "occupied, and turnouts still need their IR sensor.")
NOT_FROM_ADMIN = "Throttle debug opens only from KITT LINK in admin mode"


def debug_option(admin: bool, admin_reason: str = "") -> ModeOption:
    """Throttle debug: only with proof that KITT LINK is in admin mode (``admin``). No password (the admin in
    KITT LINK's Console covers it), only CONFIRM. ``admin_reason``: why there is no proof, for the greyed
    note."""
    if admin:
        return ModeOption(DEBUG, True, DEBUG_REASON, False, True)
    return ModeOption(DEBUG, False, NOT_FROM_ADMIN + (f" ({admin_reason})." if admin_reason else "."), False, True)


def mode_options(on_automation: bool, password_works: bool = True, admin: bool = False,
                 admin_reason: str = "") -> List[ModeOption]:
    """What the mode buttons show for a loco. ``password_works``: the login check is usable (full control).
    ``admin``: the Throttle window was opened from KITT LINK in admin mode and that is still so (throttle
    debug). Semi-auto is offered for every loco: on an automated route, or running free."""
    no_pw = "" if password_works else " The password check is not available on this Pi."
    if on_automation:
        return [
            ModeOption(SEMI, True, "speed and sound on the automated route; the route keeps the turnouts", False),
            ModeOption(FULL, False, "not while it is on an automated route: hand it back, or let the run "
                                    "end, first", True),
            debug_option(admin, admin_reason),
        ]
    return [
        ModeOption(SEMI, True, SEMI_FREE_RUNNING, False),
        ModeOption(FULL, password_works, "speed, direction, sound and turnouts; interlocks on." + no_pw, True),
        debug_option(admin, admin_reason),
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
    block_protection: bool    # refuse speed into a block known to be occupied: on in every mode
    speed_note: str = ""
    row_switch: bool = False  # may switch the right-of-way rules off: debug only


def abilities(mode: Optional[str], zone: Optional[str] = None) -> Abilities:
    """What the controls allow in ``mode``. ``zone``: the speed zone the loco is in (semi-auto)."""
    if mode == SEMI:
        free = zone == FREE
        note = ("" if free else "speed locked here: the route sets the speed in this part"
                if zone == LOCKED else "speed locked: KITT does not know where the loco is")
        return Abilities(free, False, True, False, False, False, False, True, note)
    if mode == FULL:
        return Abilities(True, True, True, True, True, False, False, True)
    if mode == DEBUG:
        return Abilities(True, True, True, True, False, True, True, True, row_switch=True)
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


def zone_at(zones: Optional[RouteZones], block: Optional[str], free_running: bool = False) -> Optional[str]:
    """FREE or LOCKED where the loco is; None when its block is not known. On a route, unlisted blocks
    are LOCKED. ``free_running``: a loco on no automated route, whose speed is free wherever it is
    known to be (block protection and right of way still apply)."""
    if block is None:
        return None
    if free_running:
        return FREE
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
#
# Every raw command is first put in the form the CSB1 reads it in (canonical_raw): DCC-EX takes the
# first character after "<" as the command and splits the rest on any run of spaces, so "<t  6313
# 50 1 >" is the same command as "<t 6313 50 1>". Every check below runs on that form, and that form
# is what is sent.

_UNTIL_IR = "(blocked until the IR foul sensors are fitted)"

# Hardened 2026-12-11 (docs/permission-modes.md, gap 12): the throttle sends only commands on an explicit
# list. Anything else is BLOCKED, never "CONFIRM and hope". Checked against CommandStation-EX 5.6.6, the
# CSB1's firmware (DCCEXParser.cpp, EXRAIL2Parser.cpp, TrackManager.cpp); tests/unit/test_throttle_raw.py
# pins every command letter it knows and the tier each gets.

# CVs a raw write may never touch: the address (1, 17, 18) and consist address and functions (19-22: CV20
# extends the consist address, RCN-225 / S-9.2.2; a loco in a consist ignores its own speed packets); what a
# speed step means (2, 5, 6, 25, 29, 65-95: start, top and mid voltage, speed table, configuration incl. direction,
# kick start and trims); momentum (3, 4, 23, 24), which makes a stop coast; the version and the reset (7, 8).
PROTECTED_CVS = frozenset((*range(1, 9), *range(17, 26), 29, *range(65, 96)))

_BLOCKED = (
    (re.compile(r"^<e>$"), "erases the CSB1's stored settings, with no undo"),
    (re.compile(r"^<E>$"), "saves the current definitions permanently"),
    (re.compile(r"^<\+"), "WiFi/AT passthrough to the radio module"),
    (re.compile(r"^<= [A-H] (?!(MAIN|PROG|OFF|NONE)>$)", re.I),
     "sets a track output to a mode other than MAIN, PROG or off: DC modes run every loco uncontrolled"),
    (re.compile(r"^<1 JOIN>$", re.I), "joins the programming track to the main: PROG goes live at full power"),
    (re.compile(r"^<! R>$", re.I), "releases the CSB1's e-stop lock"),
    (re.compile(r"^</ (RESUME|FREE|FREEALL|LATCH|UNLATCH)\b", re.I),
     "lets waiting EX-RAIL sequences go on, which can throw turnouts with no IR foul check " + _UNTIL_IR),
    (re.compile(r"^</ RESERVE\b", re.I), "reserves a block that only a blocked </ FREE> could release"),
    (re.compile(r"^</ START \d{1,5} \d{1,5}>$", re.I),
     "starts an EX-RAIL sequence driving a loco, with no block protection, HALT or right-of-way check"),
    (re.compile(r"^</ start\b(?! \d{1,5}>$)", re.I), "an EX-RAIL start in a form the throttle cannot check"),
    (re.compile(r"^</ (RED|AMBER|GREEN)\b", re.I), "sets a signal by hand"),
    (re.compile(r"^<a "), "drives an accessory decoder directly: it can move points with no IR foul check"),
    (re.compile(r"^<A "), "sends an extended accessory packet: it can move points with no IR foul check"),
    (re.compile(r"^<[MP] "), "sends a raw DCC packet: it can drive any loco or move any points with no check"),
    (re.compile(r"^<[zZ] "), "drives or defines a CSB1 output pin, which can move points with no IR foul check"),
    (re.compile(r"^<D (SERVO|ANOUT|HAL|TT)\b", re.I),
     "moves a servo, an analogue output or a turntable directly: it can move points with no IR foul check"),
    (re.compile(r"^<o "), "drives a NeoPixel output"),
    (re.compile(r"^<I "), "moves a turntable"),
    (re.compile(r"^<m "), "changes a loco's momentum: a stop could then coast"),
    (re.compile(r"^<-"), "makes the CSB1 forget a loco: it would stop refreshing that loco's speed"),
    (re.compile(r"^<\^"), "makes or breaks a consist: one command would then drive several locos"),
    (re.compile(r"^<T \d{1,5}>$"), "deletes a turnout definition"),
    (re.compile(r"^<T \d{1,5} \S+ \S+"),
     "defines a turnout: it could point a turnout id at other points, so the IR check reads the wrong one"),
    (re.compile(r"^<S \d"), "defines or deletes a sensor: a block could then read clear while occupied"),
    (re.compile(r"^<W \d{1,5}>$"), "writes a loco address on the programming track"),
)
_ALLOWED = (
    (re.compile(r"^<t( -?\d{1,5})? \d{1,5} -?\d{1,3} [01]>$"), "loco speed and direction"),
    (re.compile(r"^<F \d{1,5} \d{1,2} [01]>$"), "loco function"),
    (re.compile(r"^<!>$"), "emergency stop all locos"),
    (re.compile(r"^<T \d{1,5} [01TCX]>$"), "throw or close a turnout"),
    (re.compile(r"^</ START \d{1,5}>$", re.I),
     "starts an EX-RAIL route (refused if it sets turnouts or drives a loco)"),
    (re.compile(r"^</ (PAUSE|KILL ALL|KILL \d{1,5})>$", re.I), "EX-RAIL pause or kill"),
    (re.compile(r"^<0( (MAIN|PROG|[A-H]))?>$"), "track power off"),
    (re.compile(r"^<(s|R|Q|c|#|=|T|S|Z|/|J [A-Z]+|D CABS|V \d{1,4} \d{1,3}|t \d{1,5}|! Q)>$"), "a read or status query"),
)
_CONFIRM_WHY = (
    (re.compile(r"^<1( (MAIN|PROG|[A-H]))?>$"), "turns track power on (never while a stop is latched in this window)"),
    (re.compile(r"^<! P>$", re.I),
     "locks the CSB1's e-stop: every loco stops, but the CSB1 keeps each loco's speed and resumes it when the lock "
     "is released, which only <! R> from a laptop does. The window also sends <!> so every stored speed becomes "
     "stop"),
    (re.compile(r"^<C RESET>$", re.I), "reboots the CSB1: power drops, every sequence stops"),
    (re.compile(r"^<= [A-H] (MAIN|PROG|OFF|NONE)>$", re.I), "changes what a track output is"),
)
_NOT_ON_LIST = "not on the throttle's list of commands it can check"

# CV writes: <w cab cv value>, <b cab cv bit value> on the main; <W cv value [cb sub]>, <B cv bit value [cb sub]>
# on the programming track. The CV is the second number on the main, the first on the programming track.
_CV_PARAMS = {"w": (3,), "b": (4,), "W": (2, 4), "B": (3, 5)}
_NUMBER = re.compile(r"-?[0-9]{1,5}")
MAX_CAB = 10239                     # the highest DCC loco address


def raw_cv_cab(command: str) -> Optional[int]:
    """The loco a raw CV write on the main (<w cab ...>, <b cab ...>) is for, else None."""
    if raw_cv_write(command) is None:
        return None
    command = canonical_raw(command)
    return int(command[2:-1].split()[0]) if command[1:2] in ("w", "b") else None


def raw_cv_write(command: str) -> Optional[int]:
    """The CV a raw command writes, or None when it is not a CV write in a form the throttle can read.

    The CV must be 1-1024, the value 0-255 (0 or 1 for a bit write), a bit 0-7 and, on the main, the
    cab 1-10239. The CSB1 does not refuse others: it takes a
    CV above 1023 modulo 1024 (DCC.cpp, cv1/cv2), so CV 1025 would write CV1, and a number can equal a
    keyword's hash (<W -25345 3> is <W CONSIST 3>, which writes CV19/20). Anything outside is refused."""
    command = canonical_raw(command)
    letter, params = command[1:2], command[2:-1].split()
    if letter not in _CV_PARAMS or len(params) not in _CV_PARAMS[letter]:
        return None
    if not all(_NUMBER.fullmatch(x) for x in params):
        return None
    numbers = [int(x) for x in params]
    if letter in "wb":
        # The CSB1 does no check on the cab of a write on the main: 0 broadcasts it to every loco, and a
        # negative or wrapped cab builds a packet some other decoder reads as a write to another CV.
        if not 1 <= numbers[0] <= MAX_CAB:
            return None
        numbers = numbers[1:]
    cv, rest = numbers[0], numbers[1:]
    bit, value = (rest[0], rest[1]) if letter in "bB" else (None, rest[0])
    if not 1 <= cv <= 1024 or not 0 <= value <= (255 if bit is None else 1):
        return None
    if bit is not None and not 0 <= bit <= 7:
        return None
    return cv


_RAW_POWER_ON = re.compile(r"^<1( (MAIN|PROG|[A-H]))?>$")
_RAW_FUNCTION = re.compile(r"^<F (\d{1,5}) \d{1,2} [01]>$")


def raw_power_on(command: str) -> bool:
    """True when a raw command turns track power on."""
    return bool(_RAW_POWER_ON.match(canonical_raw(command)))


def raw_function(command: str) -> Optional[int]:
    """The cab a raw <F cab fn state> command is for, else None."""
    match = _RAW_FUNCTION.match(canonical_raw(command))
    return int(match.group(1)) if match else None


def raw_estop(command: str) -> bool:
    """True when a raw command is an emergency stop (<!> or <! P>)."""
    return canonical_raw(command).upper() in ("<!>", "<! P>")


_RAW_SPEED = re.compile(r"^<t (?:-?\d{1,5} )?(\d{1,5}) (-?\d{1,3}) ([01])>$")
_RAW_TURNOUT = re.compile(r"^<T (\d{1,5}) ([01TCX])>$")


def canonical_raw(command: str) -> str:
    """A raw command as the CSB1 reads it: "<", the command letter, then its parameters separated by
    single spaces, then ">". Anything that is not one "<...>" comes back stripped and unchanged."""
    command = command.strip()
    if not (command.startswith("<") and command.endswith(">")) or len(command) < 2:
        return command
    inner = command[1:-1].lstrip()
    if not inner:
        return "<>"
    rest = inner[1:].split()
    return "<" + inner[0] + (" " + " ".join(rest) if rest else "") + ">"


def raw_speed(command: str) -> Optional[Tuple[int, int, bool]]:
    """(cab, speed, forward) when a raw command is a loco speed command, else None."""
    match = _RAW_SPEED.match(canonical_raw(command))
    return (int(match.group(1)), int(match.group(2)), match.group(3) == "1") if match else None


def raw_turnout(command: str) -> Optional[Tuple[int, Optional[bool]]]:
    """(turnout id, thrown) when a raw command can move a turnout, else None. ``thrown`` is None for
    "X", which the throttle does not treat as leaving the points alone."""
    match = _RAW_TURNOUT.match(canonical_raw(command))
    if not match:
        return None
    return int(match.group(1)), {"1": True, "T": True, "0": False, "C": False}.get(match.group(2))


_RAW_START = re.compile(r"^</ ?START (?:\d{1,5} )?(\d{1,5})>$", re.I)


def raw_start(command: str) -> Optional[int]:
    """The route id when a raw command starts an EX-RAIL route (</ START id> or </ START cab id>)."""
    match = _RAW_START.match(canonical_raw(command))
    return int(match.group(1)) if match else None


def refuse_start(route: Optional[int], sets_turnouts: Optional[bool], drives_loco: Optional[int] = None) -> str:
    """Why starting EX-RAIL route ``route`` from a raw command is refused, or "". ``sets_turnouts``: from
    the flashed sketch; None when the route is not in it. A route that sets turnouts would move them with
    no IR foul check, so it is refused until those sensors are fitted. ``drives_loco``: the loco the route
    sends out (SENDLOCO), which would then run with no block protection, HALT or right-of-way check."""
    if sets_turnouts is None:
        return f"route {route} is not in the flashed sketch, so what it does cannot be checked"
    if sets_turnouts:
        return (f"route {route} sets turnouts, and the CSB1 would throw them with no IR foul check "
                + _UNTIL_IR)
    if drives_loco is not None:
        return (f"route {route} sends loco {drives_loco} out, which would then run with no block protection, "
                "HALT or right-of-way check")
    return ""


def _unchecked_form(command: str) -> str:
    """Why a "<t ...>" or "<T id x>" command in a form the throttle cannot check is blocked, or ""."""
    letter, params = command[1:2], command[2:-1].split()
    if letter == "t" and len(params) >= 2 and raw_speed(command) is None:
        return "a loco speed command in a form the throttle cannot check for block protection"
    if letter == "T" and len(params) == 2 and raw_turnout(command) is None:
        return "a turnout command in a form the throttle cannot check with the IR foul sensor"
    return ""


def classify_raw(command: str) -> Tuple[str, str]:
    """(ALLOWED / CONFIRM / BLOCKED, what it does). Only commands on the throttle's lists are allowed or
    confirmable; anything else is blocked (hardened 2026-12-11)."""
    if not command.isascii():
        # Python's \d, int() and split() take other scripts' digits and spaces too; the CSB1 reads only ASCII.
        return BLOCKED, "contains characters that are not plain ASCII"
    command = command.strip()
    if not (command.startswith("<") and command.endswith(">")) or "\n" in command or "\r" in command:
        return BLOCKED, "not a single DCC-EX command (<...>)"
    if command.count("<") != 1 or command.count(">") != 1:
        return BLOCKED, "not a single DCC-EX command (<...>)"
    command = canonical_raw(command)
    for pattern, why in _BLOCKED:
        if pattern.search(command):
            return BLOCKED, why
    why = _unchecked_form(command)
    if why:
        return BLOCKED, why
    for pattern, why in _ALLOWED:
        if pattern.match(command):
            return ALLOWED, why
    for pattern, why in _CONFIRM_WHY:
        if pattern.match(command):
            return CONFIRM, why
    if command[1:2] in ("w", "b", "W", "B"):
        cv = raw_cv_write(command)
        if cv is None:
            return BLOCKED, "a CV write in a form the throttle cannot check (CV 1-1024, value 0-255, bit 0-7 set to 0 or 1)"
        if cv in PROTECTED_CVS:
            return BLOCKED, (f"writes CV{cv}, which changes the loco's address, consist, direction, speed steps or momentum, "
                             "or resets the decoder: do this from DecoderPro")
        return CONFIRM, f"writes decoder CV{cv} (permanent until written again)"
    return BLOCKED, _NOT_ON_LIST


# -- warnings and refusals ------------------------------------------------------------------

@dataclass(frozen=True)
class Driven:
    """A loco being driven: what the throttle wants and what the layout says ahead of it."""

    cab: int
    speed: int
    block: Optional[str]
    next_block: Optional[str]          # the first block ahead, from link_locos.paths
    next_clear: Optional[bool]         # None: not known
    next_unknown: bool = False         # next_block is on the track but its occupancy is UNKNOWN (no reading)


def unknown_ahead(d: Driven) -> str:
    """The warning for a loco driven by hand into a block whose occupancy is UNKNOWN, or ""."""
    if not d.next_unknown or d.next_clear is True or not d.next_block:
        return ""
    return (f"{d.cab} is heading into {d.next_block}, whose occupancy is UNKNOWN (no detector reading): KITT "
            f"cannot see a train there. Allowed only because it is driven by hand: drive at caution")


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
        elif unknown_ahead(d):
            out.append(unknown_ahead(d))
        elif d.next_clear is False:
            out.append(f"{d.cab} is heading into {d.next_block}, which is occupied or not known to be clear")
        elif d.block is None:
            out.append(f"{d.cab} is moving and KITT does not know where it is")
    return out


def refuse_speed(mode: str, d: Driven, automatic: bool = False, halt: str = "", override: bool = False) -> str:
    """Why a speed above 0 would be refused under block protection, or "". Applies in every mode,
    debug included (owner, 2026-12-10): never into a block known to be occupied. A block whose
    occupancy is UNKNOWN is allowed when driven by hand in a throttle mode, with a warning
    (``unknown_ahead``); ``automatic`` (no one driving) refuses it (owner, 2026-12-11).

    ``halt``: the occupancy HALT banner text while KITT is halted (occupancy.py). Every speed above 0 is
    then refused, in every mode, unless ``override``: throttle debug has overridden that halt with
    CONFIRM (occupancy.override_halt). An override counts only in debug, and never for ``automatic``.
    Block protection still applies under an override."""
    if d.speed <= 0:
        return ""
    if halt and not (override and mode == DEBUG and not automatic):
        return halt
    if d.block is None:
        return f"{d.cab}'s location is not known, so the block ahead cannot be checked"
    if d.next_clear is True:
        return ""
    if unknown_ahead(d) and not automatic and mode in MODES:
        return ""
    return f"the block ahead of {d.cab} ({d.next_block or 'unknown'}) is not known to be clear"


def refuse_turnout(mode: str, interlock_on: bool, turnout_block: Optional[str], block_states: Dict[str, str],
                   ir_clear: Optional[bool] = None, name: str = "the turnout") -> str:
    """Why a turnout throw would be refused, or "". ``block_states``: block -> link_layout state word
    (OCCUPIED, FREE, UNKNOWN, NO_DETECTOR). ``ir_clear``: the turnout's IR foul sensor; only True lets
    it move, in every mode (None: no reading, counted as fouled). Then the interlock, which debug and
    switching it off skip."""
    if ir_clear is not True:
        return (f"{name}'s IR foul sensor says it is fouled" if ir_clear is False else
                f"{name}'s IR foul sensor does not confirm it clear (none is fitted yet; no reading counts as fouled)")
    if mode == DEBUG or not interlock_on:
        return ""
    if turnout_block is None:
        return "the turnout's block is not known"
    state = block_states.get(turnout_block)
    if state != "free":
        return f"the turnout's block ({turnout_block}) is {state or 'unknown'}: the interlock keeps it as it is"
    return ""


def refuse_automation(report, blocks: Sequence[str]) -> str:
    """Why anything automatic (a scheduled run, a right-of-way divert, a beer run) may not use
    ``blocks``, or "": every block must be KNOWN clear and nothing halted (owner, 2026-12-11). ``report``:
    the occupancy engine's report (occupancy.Report), or None when there is none (refused)."""
    return oc.refuse_automatic(report, blocks)
