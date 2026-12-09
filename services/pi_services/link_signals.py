"""Block-entrance signals for the KITT Link Monitor: what each trackside lamp would show.

One lamp stands at each end of every block, facing trains about to enter the block at that end.
The rules are the ones the block signal controller drives the real lamps with (the
``block_signals`` package, services/pi_services/block_signals/logic.py), so the screen shows what
the real lamps will show:

- RED when the lamp's own block is occupied, or its state is unknown (no detector, or no report
  yet); also RED when the route out of the far end enters a turnout by a branch (straight or
  diverging) that is not known to be set for that branch.
- otherwise YELLOW when any block a train could reach next is occupied or unknown;
- otherwise GREEN. A dead end ahead is GREEN.

"Next" follows the connections from the block's far end through turnouts. A turnout in a known
position passes only the route it is set for; an unknown one, entered from its trunk, passes both.
Unknown is never shown as clear.

The track is described in diagram.toml's ``[signals]`` table as connections between ports: a block
end (``"north_main.A"``) or a turnout leg (``"T1.trunk"``, ``"T1.straight"``, ``"T1.diverging"``),
in the same form as block_signals' layout files. Every connected block end gets a lamp.

Pure functions: no I/O, no clock, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Set, Tuple

RED, YELLOW, GREEN = "red", "yellow", "green"
CLEAR, OCCUPIED, UNKNOWN = "clear", "occupied", "unknown"
STRAIGHT, DIVERGING = "straight", "diverging"
BLOCK_ENDS = ("A", "B")
TURNOUT_LEGS = ("trunk", STRAIGHT, DIVERGING)


class SignalError(ValueError):
    """diagram.toml's [signals] table is not a valid track description."""


@dataclass(frozen=True)
class Port:
    owner: str      # a block or a turnout name
    side: str       # A / B for a block, trunk / straight / diverging for a turnout

    def __str__(self) -> str:
        return f"{self.owner}.{self.side}"


@dataclass(frozen=True)
class Head:
    """The lamp at ``end`` of ``block``, for trains entering the block there."""

    block: str
    end: str

    @property
    def name(self) -> str:
        return f"{self.block}.{self.end}"


@dataclass(frozen=True)
class Track:
    peers: Mapping[Port, Port]
    blocks: Tuple[str, ...]
    heads: Tuple[Head, ...]

    def head(self, name: str) -> Optional[Head]:
        return next((h for h in self.heads if h.name == name), None)


def _port(text, blocks, turnouts, where: str) -> Port:
    if not isinstance(text, str) or text.count(".") != 1:
        raise SignalError(f"{where}: {text!r} is not BLOCK.A, BLOCK.B or TURNOUT.trunk/straight/diverging")
    owner, side = text.split(".")
    if owner in blocks:
        if side not in BLOCK_ENDS:
            raise SignalError(f"{where}: block end {text!r} must end in .A or .B")
    elif owner in turnouts:
        if side not in TURNOUT_LEGS:
            raise SignalError(f"{where}: turnout leg {text!r} must be .trunk, .straight or .diverging")
    else:
        raise SignalError(f"{where}: {owner!r} is not a block in map.toml or a turnout in [turnouts]")
    return Port(owner, side)


def parse_signals(raw, blocks, turnouts) -> Track:
    """Validate the ``[signals]`` table. ``blocks`` and ``turnouts`` are the known names, in order."""
    if not isinstance(raw, dict) or set(raw) != {"connections"}:
        raise SignalError("[signals] takes exactly connections = [[port, port], ...]")
    connections = raw["connections"]
    if not isinstance(connections, list) or not connections:
        raise SignalError("[signals].connections must be a non-empty list of [port, port] pairs")
    peers: Dict[Port, Port] = {}
    for i, pair in enumerate(connections, start=1):
        where = f"[signals].connections #{i}"
        if not isinstance(pair, list) or len(pair) != 2:
            raise SignalError(f"{where}: must be a pair [port, port]")
        a, b = (_port(p, blocks, turnouts, where) for p in pair)
        if a == b:
            raise SignalError(f"{where}: joins {a} to itself")
        for p in (a, b):
            if p in peers:
                raise SignalError(f"{where}: {p} is already connected")
        peers[a], peers[b] = b, a
    heads = tuple(Head(block, end) for block in blocks for end in BLOCK_ENDS if Port(block, end) in peers)
    return Track(peers=peers, blocks=tuple(blocks), heads=heads)


def _opposite(end: str) -> str:
    return "B" if end == "A" else "A"


def _exits(entered_leg: str, state: Optional[str]) -> Tuple[str, ...]:
    """The legs a train can leave a turnout by, given the leg it came in on and the points."""
    if entered_leg == "trunk":
        return tuple(leg for leg in (STRAIGHT, DIVERGING) if state in (leg, None))
    return ("trunk",) if state in (entered_leg, None) else ()


def _walk(track: Track, leaving: Port, turnouts: Mapping[str, Optional[str]], found: Set[str],
          entered: Set[Port]) -> bool:
    """Add the first blocks reached to ``found``. True if a branch on the way is not known to be set
    for the train (set the other way, or position unknown)."""
    peer = track.peers.get(leaving)
    if peer is None:
        return False
    if peer.owner in track.blocks:
        found.add(peer.owner)
        return False
    if peer in entered:         # a loop of turnouts with no block in it
        return False
    entered.add(peer)
    state = turnouts.get(peer.owner)
    state = state if state in (STRAIGHT, DIVERGING) else None
    blocked = peer.side != "trunk" and state != peer.side
    for leg in _exits(peer.side, state):
        if _walk(track, Port(peer.owner, leg), turnouts, found, entered):
            blocked = True
    return blocked


def ahead(track: Track, head: Head, turnouts: Mapping[str, Optional[str]]) -> Tuple[Set[str], bool]:
    """(blocks a train entering at ``head`` reaches next, whether the route is set for it)."""
    found: Set[str] = set()
    blocked = _walk(track, Port(head.block, _opposite(head.end)), turnouts, found, set())
    return found, not blocked


def aspect(track: Track, head: Head, occupancy: Mapping[str, str], turnouts: Mapping[str, Optional[str]]) -> str:
    """RED, YELLOW or GREEN. ``occupancy``: block -> CLEAR / OCCUPIED / UNKNOWN (missing is UNKNOWN).
    ``turnouts``: turnout -> STRAIGHT / DIVERGING / None (missing or anything else is unknown)."""
    if occupancy.get(head.block, UNKNOWN) != CLEAR:
        return RED
    blocks, set_for_train = ahead(track, head, turnouts)
    if not set_for_train:
        return RED
    if any(occupancy.get(b, UNKNOWN) != CLEAR for b in blocks):
        return YELLOW
    return GREEN


def aspects(track: Track, occupancy: Mapping[str, str], turnouts: Mapping[str, Optional[str]]) -> Dict[str, str]:
    """Aspect for every lamp, keyed by head name (``block.A`` / ``block.B``)."""
    return {head.name: aspect(track, head, occupancy, turnouts) for head in track.heads}
