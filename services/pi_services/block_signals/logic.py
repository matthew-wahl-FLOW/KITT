"""Signal aspects: what each lamp should show, from occupancy, power and turnout positions.

Pure functions. No I/O, no clock, no hardware, so the rules are tested without a Pi.

Rules:
  * A head shows RED when its own block is occupied, or when that block's state is unknown.
  * A head also shows RED when its route enters a turnout by a branch (straight or diverging) that is
    not known to be set for that branch. That covers the points set the other way, and a position that
    is unknown.
  * Otherwise it shows YELLOW when any block a train could reach next is occupied or unknown.
  * Otherwise it shows GREEN. A dead end ahead is GREEN.
  * "Next" follows the connections from the head's far end. A turnout in a known position passes
    only the route it is set for. A turnout in an unknown position, entered from its trunk, passes both
    routes.
  * The power lamp shows YELLOW for a short, RED when power is off, FLASHING red when its state is
    unknown, and GREEN when on.

Unknown is never shown as clear. It fails to RED for the head's own block and for a branch whose
position is unknown, and to YELLOW for a block ahead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, FrozenSet, Mapping, Optional, Set, Tuple

from .layout import POWER_LAMP, Layout, Port, opposite_end

STRAIGHT = "straight"
DIVERGING = "diverging"


class Occupancy(Enum):
    CLEAR = "clear"
    OCCUPIED = "occupied"
    UNKNOWN = "unknown"


class Aspect(Enum):
    RED = "red"
    YELLOW = "yellow"
    GREEN = "green"
    FLASHING = "flashing"  # red, blinking: used for the power lamp while its state is unknown


@dataclass(frozen=True)
class PowerReading:
    """track: True powered, False not powered, None unknown.
    short: True when a short is latched, None when short detection is not wired."""

    track: Optional[bool] = None
    short: Optional[bool] = None


@dataclass(frozen=True)
class Readings:
    """One snapshot of every input. Missing blocks read UNKNOWN; missing turnouts read unknown."""

    occupancy: Mapping[str, Occupancy] = field(default_factory=dict)
    power: PowerReading = field(default_factory=PowerReading)
    turnouts: Mapping[str, Optional[str]] = field(default_factory=dict)


def turnout_state(turnouts: Mapping[str, Optional[str]], turnout_id: str) -> Optional[str]:
    """STRAIGHT, DIVERGING, or None for unknown. Anything else is treated as unknown."""
    state = turnouts.get(turnout_id)
    return state if state in (STRAIGHT, DIVERGING) else None


def exits_from(entered_leg: str, state: Optional[str]) -> Tuple[str, ...]:
    """The legs a train can leave a turnout by, given the leg it entered and the turnout position."""
    if entered_leg == "trunk":
        legs = []
        if state in (STRAIGHT, None):
            legs.append("straight")
        if state in (DIVERGING, None):
            legs.append("diverging")
        return tuple(legs)
    if entered_leg == "straight":
        return ("trunk",) if state in (STRAIGHT, None) else ()
    if entered_leg == "diverging":
        return ("trunk",) if state in (DIVERGING, None) else ()
    raise ValueError(f"unknown turnout leg {entered_leg!r}")


BRANCH_STATES = {"straight": STRAIGHT, "diverging": DIVERGING}


@dataclass(frozen=True)
class Route:
    """What a train leaving a head's far end reaches first, and whether that route is open to it."""

    blocks: FrozenSet[str]
    set_for_train: bool  # False when a branch on the way is set the other way, or its position is unknown


def route_from(layout: Layout, leaving: Port, turnouts: Mapping[str, Optional[str]]) -> Route:
    found: Set[str] = set()
    blocked = _walk(layout, leaving, turnouts, found, set())
    return Route(blocks=frozenset(found), set_for_train=not blocked)


def next_blocks(layout: Layout, leaving: Port, turnouts: Mapping[str, Optional[str]]) -> FrozenSet[str]:
    """The blocks a train reaches first after leaving through `leaving` (a block end or a turnout leg).

    Turnouts are followed through, so a train can pass a turnout and reach the block beyond it.
    Result is empty for a dead end, or for a route the turnout positions do not allow.
    """
    return route_from(layout, leaving, turnouts).blocks


def _walk(
    layout: Layout,
    leaving: Port,
    turnouts: Mapping[str, Optional[str]],
    found: Set[str],
    entered: Set[Port],
) -> bool:
    """Adds the first blocks reached to `found`. Returns True if a branch on the way is not known to be
    set for the train: the turnout is set the other way, or its position is unknown."""
    peer = layout.peer(leaving)
    if peer is None:
        return False
    if peer.owner in layout.blocks:
        found.add(peer.owner)
        return False
    if peer in entered:  # guards against a loop of turnouts with no block in it
        return False
    entered.add(peer)
    state = turnout_state(turnouts, peer.owner)
    blocked = peer.side in BRANCH_STATES and state != BRANCH_STATES[peer.side]
    for leg in exits_from(peer.side, state):
        if _walk(layout, Port(peer.owner, leg), turnouts, found, entered):
            blocked = True
    return blocked


def protected_blocks(layout: Layout, block: str, end: str, turnouts: Mapping[str, Optional[str]]) -> FrozenSet[str]:
    """The head's own block plus every block it looks at ahead."""
    ahead = next_blocks(layout, Port(block, opposite_end(end)), turnouts)
    return frozenset({block}) | ahead


def _occupancy(readings: Readings, block: str) -> Occupancy:
    return readings.occupancy.get(block, Occupancy.UNKNOWN)


def head_aspect(layout: Layout, head_block: str, head_end: str, readings: Readings) -> Aspect:
    if _occupancy(readings, head_block) is not Occupancy.CLEAR:
        return Aspect.RED
    route = route_from(layout, Port(head_block, opposite_end(head_end)), readings.turnouts)
    if not route.set_for_train:
        return Aspect.RED
    if any(_occupancy(readings, block) is not Occupancy.CLEAR for block in route.blocks):
        return Aspect.YELLOW
    return Aspect.GREEN


def power_aspect(power: PowerReading) -> Aspect:
    if power.short:
        return Aspect.YELLOW
    if power.track is None:
        return Aspect.FLASHING
    return Aspect.GREEN if power.track else Aspect.RED


def compute_aspects(layout: Layout, readings: Readings) -> Dict[str, Aspect]:
    """Aspect for every lamp in the layout, keyed by lamp name (head names and POWER_LAMP)."""
    aspects = {head.name: head_aspect(layout, head.block, head.end, readings) for head in layout.heads}
    aspects[POWER_LAMP] = power_aspect(readings.power)
    return aspects


def lamp_drive(aspect: Aspect, flash_on: bool = True) -> Tuple[bool, bool]:
    """(red channel on, green channel on). Yellow is both on, which is how a bicolour lamp shows it.

    FLASHING is red while flash_on is True and dark while it is False. The controller alternates flash_on.
    """
    if aspect is Aspect.FLASHING:
        return (flash_on, False)
    return {
        Aspect.RED: (True, False),
        Aspect.GREEN: (False, True),
        Aspect.YELLOW: (True, True),
    }[aspect]
