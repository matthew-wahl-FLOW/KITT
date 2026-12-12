"""Right of way on the layout: which train goes, which waits, and which turns into a bypass to let
another pass. A planner and a small simulator only: nothing here sends anything, throws anything or
opens a device. The Throttle window (dry run) uses it to show when a loco must give way.

The track is the ``link_signals.Track`` read from the layout folder's block_signals.toml. On the
oval that is a ring

    T1 -> north_main | north_bypass -> T2 -> east_curve -> T3 -> south_main | south_bypass -> T4
       -> west_curve -> T1

so each straight has a main and a bypass between two turnouts: a passing place. A passing place
(``Section``) is found from the connections: two blocks that both run between the same two
turnouts, joined to their branch legs. The block on the straight legs is the main, the other the
bypass.

Rules (owner, 2026-12-10):

- **Never enter an occupied block.** Absolute: in every mode, debug included, and with the
  right-of-way rules off.
- **Unknown occupancy (owner, 2026-12-11).** A block whose occupancy is UNKNOWN (no detector, or no
  reading) may be entered only by a train driven by hand (``manual=True``: semi-auto, full control or
  throttle debug), and its plan then carries a warning. Anything automatic (scheduled runs,
  right-of-way diverts, beer runs) needs every block it uses known to be clear, so a passing place is
  used for giving way only when both its tracks are known clear.
- **Unaccounted detection halts (owner, 2026-12-11).** A block reporting OCCUPIED where no train is
  accounted for halts everything: every train holds, nothing is thrown, and ``Plan.halt`` says why.
  The would-be action is "stop every loco" (``<!>``); track power stays on. A train is accounted for
  in its own block and, while it moves on, in the block directly behind it (its tail may still be
  there). A train whose location is not known may explain one group of neighbouring detections; more
  groups than lost trains halts too. The halt clears only when an admin acknowledges the detection in
  admin mode: the caller passes those blocks in ``acknowledged``, and they are then plain obstacles.
  Where the occupancy engine runs (occupancy.py, fed by KITT LINK), it keeps the one HALT latch: the
  caller passes its halt in ``plan(halt=...)`` and this check is not used, so the two never disagree.
- **Every turnout throw needs the turnout's IR foul sensor to say it is clear.** Those sensors are
  not fitted yet: a missing or unknown reading counts as fouled, so no throw is planned and the
  train that needed it holds, with the reason.
- **Head-on:** two trains heading towards each other. The lower-priority one (the higher number:
  beer 1 while on a delivery, freight 2, passenger 3, no type lowest; a beer train off a delivery ranks as
  freight, owner 2026-12-12) turns into the nearest free bypass between them and
  holds until the other has passed. Equal priority: the one closer to a free passing place gives
  way; if that is equal or cannot be worked out, the lower loco number gives way. No free passing
  place between them: both hold.
- **Same direction:** no overtaking. A train whose next block or passing place holds a train
  going the same way waits behind it.
- **Unknown direction or location:** a train whose direction is not known blocks both ways: other
  trains keep out of its block and every block next to it. A train whose location is not known is
  taken to be in any occupied (or unknown) block no other train accounts for.
- **Right-of-way rules off:** allowed only in debug, and only for the trains driven in debug
  (``debug=True``): every other train keeps its rules. That train then never gives way and may pass
  others, but still never enters a block that is occupied or holds a train (UNKNOWN only by hand,
  with a warning) and never needs a turnout thrown that is not confirmed clear. Off outside debug is
  ignored, with a note.
- **A stopped train** (``moving=False``) is an obstacle, not a train on the move: it takes part in no
  head-on meeting, is given no next block, claims nothing and needs no turnout thrown. A train behind
  it still waits (no overtaking), and nothing enters its block.
- **Passed:** two trains on the two tracks of one passing place are passing each other. Neither looks
  past its own passing place for the other, so a meeting round the far side of a loop is planned as a
  new meeting once they have left it.
- **A meet keeps its decision (owner, 2026-12-11).** Every plan returns the meets it is resolving
  (``Plan.meets``); pass them into the next ``plan()``. While the two trains are still heading towards
  each other, or passing each other in the passing place, the same train keeps giving way on the same
  track, whatever the priorities are now, so a priority change never flips a yield or re-throws a
  turnout. The change applies from the next meet. A meet is over once the two trains have passed each
  other: seen in its passing place together, heading opposite ways, and then no longer both there, or
  the gap between them has grown (the train going first went on past). After that, meeting again round
  the far side of the loop is a new meet, decided with the priorities in force then. A meet is also
  forgotten once the trains no longer face each other (one has turned away), once its passing place
  is no longer between them, or when the train giving way has its rules switched off in debug. It is
  NOT forgotten because a train's location or heading is unknown for a while: it is carried unchanged
  until both trains are placed again.

Speed zones (automation.toml) are not handled here: the throttle still applies them.

Pure functions and dataclasses: no I/O, no clock, no device. Python 3.11 compatible. Standard
library only.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple

from services.pi_services import link_signals as sig

CLEAR, OCCUPIED, UNKNOWN = sig.CLEAR, sig.OCCUPIED, sig.UNKNOWN
STRAIGHT, DIVERGING = sig.STRAIGHT, sig.DIVERGING

# Train types and their priority: the lower number goes first.
TYPE_PRIORITY = {"beer": 1, "freight": 2, "passenger": 3}
LOWEST = 99                      # a train with no type
# How a type is shown (as link_locos.TYPE_NAMES): in capitals, the beer type as PRECIOUS CARGO.
TYPE_NAMES = {"beer": "PRECIOUS CARGO"}


def type_name(kind: Optional[str]) -> str:
    """The type as shown: "PRECIOUS CARGO" for "beer", the others in capitals."""
    kind = (kind or "").strip()
    return TYPE_NAMES.get(kind.lower(), kind.upper())

PROCEED, DIVERT, HOLD, WAIT = "proceed", "divert", "hold", "wait"


# Owner, 2026-12-12: a beer train ranks as beer only while on a delivery; otherwise at the lower of the beer
# and freight priorities (link_locos.priority does the same with an admin's changes).
OFF_ASSIGNMENT_TYPE = {"beer": "freight"}


def priority_of(kind: Optional[str], on_delivery: bool = False) -> Optional[int]:
    """The priority of a train type word ("beer", "freight", "passenger"); None for no type. A beer train
    has beer priority only ``on_delivery``, else the lower of beer's and freight's."""
    kind = (kind or "").strip().lower()
    rank = TYPE_PRIORITY.get(kind)
    if rank is not None and not on_delivery and kind in OFF_ASSIGNMENT_TYPE:
        rank = max(rank, TYPE_PRIORITY[OFF_ASSIGNMENT_TYPE[kind]])
    return rank


def _rank(priority: Optional[int]) -> int:
    return LOWEST if priority is None else int(priority)


def _other(end: str) -> str:
    return "B" if end == "A" else "A"


# -- inputs and outputs ---------------------------------------------------------------------

@dataclass(frozen=True)
class Train:
    cab: int
    priority: Optional[int] = None       # 1 highest; None = no type, lowest
    block: Optional[str] = None          # None: location not known
    leaving: Optional[str] = None        # "A" / "B": the end of its block it is heading for; None: not known
    moving: bool = True                  # running or wanting to run; a stopped train is only an obstacle
    rules_enabled: bool = True           # right-of-way rules for this train; off is honoured only in debug
    debug: bool = False                  # driven in the throttle's debug mode
    kind: str = ""                       # train type word, for messages
    manual: bool = False                 # driven by hand (semi-auto, full control, throttle debug): may
                                         # enter a block whose occupancy is UNKNOWN, with a warning

    @property
    def label(self) -> str:
        return f"{self.cab} ({type_name(self.kind)})" if self.kind else str(self.cab)


@dataclass(frozen=True)
class TrainPlan:
    cab: int
    action: str                                   # PROCEED / DIVERT / HOLD / WAIT
    speed_allowed: bool                           # may it move into next_block now
    next_block: Optional[str] = None
    entered_end: Optional[str] = None             # the end of next_block it would enter by
    route: Tuple[Tuple[str, str], ...] = ()       # (turnout, position) on the way to next_block
    bypass: Optional[str] = None                  # the passing track it is heading for, when giving way
    yields_to: Optional[int] = None               # the train it is giving way to
    reason: str = ""
    warning: str = ""                             # e.g. going by hand into a block whose occupancy is UNKNOWN


@dataclass(frozen=True)
class Meet:
    """A head-on meet being resolved: who gives way, and on which passing track. Passed back into the
    next plan() so the decision holds until both trains are clear of each other."""

    winner: int
    yielder: int
    section: Optional[str] = None                 # Section.name; None while both hold (no free passing place)
    track: Optional[str] = None                   # the yielder's track in that section
    gap: Optional[int] = field(default=None, compare=False)      # places between them when last planned
    passing: bool = field(default=False, compare=False)          # seen passing each other in one passing place

    @property
    def pair(self) -> FrozenSet[int]:
        return frozenset((self.winner, self.yielder))


HALT_COMMAND = "<!>"                              # the would-be action on a halt: stop every loco, power stays on


def halt_text(blocks: Sequence[str]) -> str:
    """The red-banner text for a halt on unaccounted detections in ``blocks``."""
    names = ", ".join(blocks)
    verb = "reports" if len(blocks) == 1 else "report"
    return (f"HALT: {names} {verb} a train, and no train is accounted for there. Would stop every loco "
            f"({HALT_COMMAND}); track power stays on. An admin must acknowledge it in admin mode to clear it.")


@dataclass(frozen=True)
class Plan:
    trains: Dict[int, TrainPlan]
    throws: Tuple[Tuple[str, str, int], ...] = ()     # (turnout, position, for cab): only confirmed-clear ones
    notices: Tuple[str, ...] = ()                     # "688 yields right of way to 6313"
    notes: Tuple[str, ...] = ()
    halt: str = ""                                    # set: everything holds (red banner, admin acknowledgement)
    unaccounted: Tuple[str, ...] = ()                 # the blocks behind a halt
    meets: Tuple[Meet, ...] = ()                      # pass into the next plan(): decisions in progress

    def get(self, cab: int) -> Optional[TrainPlan]:
        return self.trains.get(cab)

    def yields_to(self, cab: int) -> Optional[int]:
        tp = self.trains.get(cab)
        return tp.yields_to if tp is not None else None


def yield_banner(to: str) -> str:
    """The banner the Throttle window shows on a train that must give way. ``to``: "688 (freight)"."""
    return f"YIELDING RIGHT OF WAY to {to}: control returns when it has passed"


# -- the track ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Route:
    block: str
    entered: str                                  # the end of ``block`` it enters by
    needs: Tuple[Tuple[str, str], ...]            # turnout positions on the way, in order


@dataclass(frozen=True)
class Section:
    """A passing place: two blocks between the same two turnouts."""

    main: str
    bypass: str
    turnouts: Tuple[str, str]

    @property
    def name(self) -> str:
        return f"{self.main}|{self.bypass}"

    @property
    def tracks(self) -> Tuple[str, str]:
        return (self.main, self.bypass)

    def other(self, track: str) -> str:
        return self.bypass if track == self.main else self.main


class Topology:
    """The track as passing places and single blocks, with every route between them."""

    def __init__(self, track: sig.Track) -> None:
        self.track = track
        self.blocks = tuple(track.blocks)
        self.sections: List[Section] = []
        self.section_of: Dict[str, Section] = {}
        self._by_name: Dict[str, Section] = {}
        self._end_turnout: Dict[Tuple[str, str], str] = {}
        groups: Dict[FrozenSet[str], List[Tuple[str, int]]] = {}
        for block in self.blocks:
            ends = [track.peers.get(sig.Port(block, end)) for end in sig.BLOCK_ENDS]
            if any(p is None or p.owner in self.blocks or p.side == "trunk" for p in ends):
                continue
            if ends[0].owner == ends[1].owner:
                continue
            straight = sum(p.side == STRAIGHT for p in ends)
            groups.setdefault(frozenset(p.owner for p in ends), []).append((block, straight))
            for end, p in zip(sig.BLOCK_ENDS, ends):
                self._end_turnout[(block, end)] = p.owner
        for key, members in groups.items():
            if len(members) != 2:
                continue
            members.sort(key=lambda m: (-m[1], m[0]))
            section = Section(members[0][0], members[1][0], tuple(sorted(key)))
            self.sections.append(section)
            self._by_name[section.name] = section
            for block, _ in members:
                self.section_of[block] = section

    def _walk(self, leaving: sig.Port, needs: Tuple[Tuple[str, str], ...], seen: FrozenSet[sig.Port]) -> List[Route]:
        peer = self.track.peers.get(leaving)
        if peer is None:
            return []
        if peer.owner in self.blocks:
            return [Route(peer.owner, peer.side, needs)]
        if peer in seen:
            return []
        seen = seen | {peer}
        if peer.side == "trunk":
            out: List[Route] = []
            for leg in (STRAIGHT, DIVERGING):
                out += self._walk(sig.Port(peer.owner, leg), needs + ((peer.owner, leg),), seen)
            return out
        return self._walk(sig.Port(peer.owner, "trunk"), needs + ((peer.owner, peer.side),), seen)

    def routes(self, block: str, leaving: str) -> List[Route]:
        """Every block a train leaving ``block`` by ``leaving`` can reach next, whatever the turnouts."""
        return self._walk(sig.Port(block, leaving), (), frozenset())

    def neighbours(self, block: str) -> Set[str]:
        return {r.block for end in sig.BLOCK_ENDS for r in self.routes(block, end)}

    def leaving_end(self, block: Optional[str], came_from: Optional[str]) -> Optional[str]:
        """The end a train is heading for, from the block it came from; None when that cannot be told."""
        if block is None or came_from is None or block not in self.blocks:
            return None
        behind = [end for end in sig.BLOCK_ENDS if any(r.block == came_from for r in self.routes(block, end))]
        return _other(behind[0]) if len(behind) == 1 else None

    # a passing place counts as one place: its "gates" are its two turnouts
    def node(self, block: str) -> str:
        section = self.section_of.get(block)
        return section.name if section else block

    def section(self, node: str) -> Optional[Section]:
        return self._by_name.get(node)

    def gate(self, block: str, end: str) -> str:
        """How a train at ``end`` of ``block`` leaves or enters its place: the end, or for a passing
        place the turnout at that end."""
        return self._end_turnout[(block, end)] if block in self.section_of else end

    def step(self, node: str, gate: str) -> List[Tuple[str, str]]:
        """(next place, gate entered by) for a train leaving ``node`` by ``gate``."""
        routes = (self.routes(node, gate) if node in self.blocks
                  else self._walk(sig.Port(gate, "trunk"), (), frozenset()))
        out: List[Tuple[str, str]] = []
        for route in routes:
            item = (self.node(route.block), self.gate(route.block, route.entered))
            if item not in out:
                out.append(item)
        return out

    def other_gate(self, node: str, gate: str) -> str:
        section = self.section(node)
        if section is None:
            return _other(gate)
        return section.turnouts[1] if gate == section.turnouts[0] else section.turnouts[0]


# -- planning -------------------------------------------------------------------------------

HEAD_ON, FOLLOW, UNKNOWN_DIRECTION = "head-on", "follow", "unknown direction"
LIMIT = "limit"                                   # the train that goes first: through this passing place only
_SEVERITY = {HOLD: 3, WAIT: 3, DIVERT: 2, LIMIT: 2}


@dataclass
class _Directive:
    kind: str                                     # HOLD / WAIT / DIVERT (gives way) / LIMIT (goes first)
    reason: str
    section: Optional[Section] = None
    track: Optional[str] = None
    yields_to: Optional[int] = None


def _ahead(topo: Topology, train: Train, placed: Sequence[Train]) -> Tuple[List[str], str, List[Train]]:
    """From ``train`` to the nearest place ahead that holds another train (``placed``: trains whose block
    is known): (places from its own to that one, the gate it would enter that one by, the trains
    there). Empty when there is none."""
    start = topo.node(train.block)
    by_node: Dict[str, List[Train]] = {}
    for other in placed:
        if other.cab != train.cab and topo.node(other.block) != start:    # one passing place: conflicts() decides
            by_node.setdefault(topo.node(other.block), []).append(other)
    frontier = [([start], n, g) for n, g in topo.step(start, topo.gate(train.block, train.leaving))]
    visited = {start}
    while frontier:
        following = []
        for path, node, entered in frontier:
            if node in by_node:
                return path + [node], entered, sorted(by_node[node], key=lambda t: t.cab)
            if node in visited:
                continue
            visited.add(node)
            following += [(path + [node], n, g) for n, g in topo.step(node, topo.other_gate(node, entered))]
        frontier = following
    return [], "", []


class _Planner:
    def __init__(self, topo: Topology, trains: Sequence[Train], occupancy: Mapping[str, str],
                 turnouts: Mapping[str, Optional[str]], ir_clear: Mapping[str, Optional[bool]],
                 rules_on: bool, debug: bool, meets: Sequence[Meet] = (), acknowledged: Sequence[str] = (),
                 halt: Optional[str] = None) -> None:
        self.topo = topo
        self.halt = halt
        self.trains = list(trains)
        self.occupancy = dict(occupancy)
        self.turnouts = {k: v for k, v in turnouts.items() if v in (STRAIGHT, DIVERGING)}
        self.ir_clear = ir_clear
        self.notes: List[str] = []
        if not rules_on and not debug:
            self.notes.append("Right-of-way rules stay on: they can be switched off only in debug.")
            rules_on = True
        self.rules_on = rules_on
        self.directives: Dict[int, List[_Directive]] = {t.cab: [] for t in self.trains}
        self.notices: List[str] = []
        self.located = {t.cab: t for t in self.trains if t.block is not None and t.leaving is not None}
        self.train_blocks = {t.block: t.cab for t in self.trains if t.block is not None}
        self.keep_out: Dict[str, str] = {}        # block -> why trains with the rules on keep out of it
        self.acknowledged = frozenset(acknowledged)
        self.meets_in: Dict[FrozenSet[int], Meet] = {m.pair: m for m in meets}
        self.meets_out: Dict[FrozenSet[int], Meet] = {}
        self.facing: Set[FrozenSet[int]] = set()  # pairs still heading towards, or passing, each other
        self.passing_now: Set[FrozenSet[int]] = set()   # pairs in one passing place, heading opposite ways
        self.gaps: Dict[FrozenSet[int], int] = {}         # head-on pairs: places from one to the other
        for train in self.trains:
            if not train.rules_enabled and not train.debug:
                self.notes.append(f"Right-of-way rules stay on for {train.cab}: they can be switched off only "
                                  f"in debug.")

    def rules(self, train: Train) -> bool:
        """Whether the right-of-way rules apply to ``train``. They can be off only for a train driven in
        debug: the plan-wide switch never turns them off for any other train."""
        if not train.debug:
            return True
        return self.rules_on and train.rules_enabled

    def clear(self, block: str) -> bool:
        """Known clear: what anything automatic (and every passing place used for giving way) needs."""
        return self.occupancy.get(block, UNKNOWN) == CLEAR and block not in self.train_blocks

    def unknown(self, block: str) -> bool:
        return self.occupancy.get(block, UNKNOWN) == UNKNOWN

    def enterable(self, train: Train, block: str) -> bool:
        """Whether ``train`` may go into ``block``: known clear, or (driven by hand only) UNKNOWN. Never a
        block reported occupied or holding a train."""
        if self.clear(block):
            return True
        return train.manual and self.unknown(block) and block not in self.train_blocks

    # detections no train accounts for
    def _tail_blocks(self, train: Train) -> Set[str]:
        """The blocks directly behind ``train``, through the turnouts as set (either leg where a turnout's
        position is not known): its tail may still be there. Both ends when its direction is not known."""
        ends = [_other(train.leaving)] if train.leaving is not None else list(sig.BLOCK_ENDS)
        out: Set[str] = set()
        for end in ends:
            for route in self.topo.routes(train.block, end):
                if all(self.turnouts.get(t) in (None, pos) for t, pos in route.needs):
                    out.add(route.block)
        return out

    def unaccounted(self) -> List[str]:
        """Blocks reporting OCCUPIED that no train accounts for (and no admin has acknowledged), when
        the trains KITT has lost cannot explain them all."""
        accounted: Set[str] = set(self.train_blocks)
        for train in self.trains:
            if train.block is not None and train.block in self.topo.blocks:
                accounted |= self._tail_blocks(train)
        found = sorted(b for b in self.topo.blocks
                       if self.occupancy.get(b) == OCCUPIED and b not in accounted and b not in self.acknowledged)
        lost = sum(1 for t in self.trains if t.block is None)
        if not found or lost == 0:
            return found
        groups = 0                                 # one lost train may span neighbouring blocks
        left = set(found)
        while left:
            groups += 1
            todo = [left.pop()]
            while todo:
                block = todo.pop()
                near = self.topo.neighbours(block) & left
                left -= near
                todo += list(near)
        return [] if groups <= lost else found

    def why_not_clear(self, block: str) -> str:
        if block in self.train_blocks:
            return f"{block} holds {self.train_blocks[block]}"
        if self.occupancy.get(block, UNKNOWN) == OCCUPIED:
            return f"{block} is occupied"
        return f"{block} is not known to be clear"

    # trains KITT cannot place or point
    def unknowns(self) -> None:
        for train in self.trains:
            if train.block is not None and train.leaving is None:
                for block in sorted({train.block} | self.topo.neighbours(train.block)):
                    self.keep_out.setdefault(block, f"keeping clear of {train.cab}: its direction is not known")
        lost = [t for t in self.trains if t.block is None]
        if not lost:
            return
        names = ", ".join(str(t.cab) for t in lost)
        maybe = [b for b in self.topo.blocks if b not in self.train_blocks and self.occupancy.get(b, UNKNOWN) != CLEAR]
        if not maybe:
            maybe = list(self.topo.blocks)
            self.notes.append(f"KITT does not know where {names} is and no block accounts for it: every train holds.")
        for block in maybe:
            for b in sorted({block} | self.topo.neighbours(block)):
                self.keep_out.setdefault(b, f"keeping clear of {names}: KITT does not know where it is "
                                            f"(it may be in {block})")

    # pairs of trains
    def conflicts(self) -> None:
        done: Set[FrozenSet[int]] = set()
        for train in sorted(self.located.values(), key=lambda t: t.cab):
            here = self.topo.node(train.block)
            for other in sorted(self.located.values(), key=lambda t: t.cab):
                if other.cab == train.cab or self.topo.node(other.block) != here:
                    continue
                if self.topo.gate(other.block, other.leaving) != self.topo.gate(train.block, train.leaving):
                    self.facing.add(frozenset((train.cab, other.cab)))
                    self.passing_now.add(frozenset((train.cab, other.cab)))
                    continue                                     # passing each other in a passing place
                pair = frozenset((train.cab, other.cab))
                if pair in done:
                    continue
                done.add(pair)
                first, second = self._order(train, other)
                if self.rules(second):
                    self.directives[second.cab].append(_Directive(
                        WAIT, f"{second.cab} waits for {first.cab} to leave the passing place first (no overtaking)"))
            nodes, entered, there = _ahead(self.topo, train, [t for t in self.trains if t.block is not None])
            for other in there:
                if other.leaving is None:
                    continue                                     # kept away by keep_out
                head_on = self.topo.gate(other.block, other.leaving) == entered
                if not head_on:
                    if len(nodes) == 2 and self.rules(train) and train.moving:
                        self.directives[train.cab].append(_Directive(
                            WAIT, f"{train.cab} waits behind {other.cab}: no overtaking"))
                    continue
                pair = frozenset((train.cab, other.cab))
                self.facing.add(pair)
                self.gaps[pair] = min(len(nodes), self.gaps.get(pair, len(nodes)))
                if not (train.moving and other.moving):
                    continue                     # a stopped train is an obstacle (block protection), not a meeting
                if pair not in done:
                    done.add(pair)
                    self.meet(train, other, nodes)

    def _order(self, a: Train, b: Train) -> Tuple[Train, Train]:
        """(goes first, gives way): rules off first, then priority, then the lower loco number gives way."""
        ra, rb = self.rules(a), self.rules(b)
        if ra != rb:
            return (b, a) if ra else (a, b)
        ka, kb = _rank(a.priority), _rank(b.priority)
        if ka != kb:
            return (a, b) if ka < kb else (b, a)
        return (a, b) if a.cab > b.cab else (b, a)

    def _usable(self, block: str) -> bool:
        return self.clear(block) and block not in self.keep_out

    def _passing(self, nodes: List[str], yielder: Train, winner: Train, from_start: bool
                 ) -> Optional[Tuple[int, Section, str, str]]:
        """The nearest usable passing place for ``yielder``: (places away, section, its track, the
        other train's track). ``from_start``: the yielder is at nodes[0]."""
        order = range(len(nodes)) if from_start else range(len(nodes) - 1, -1, -1)
        for distance, i in enumerate(order):
            section = self.topo.section(nodes[i])
            if section is None:
                continue
            ytrack = self._fit(section, yielder, winner)
            if ytrack is not None:
                return distance, section, ytrack, section.other(ytrack)
        return None

    def _fit(self, section: Section, yielder: Train, winner: Train, want: Optional[str] = None) -> Optional[str]:
        """The yielder's track in ``section`` when the two trains can pass there now, else None.
        ``want``: keep the yielder on this track (a meet already decided), or None."""
        if yielder.block in section.tracks:
            ytrack = yielder.block
            ok = self._usable(section.other(ytrack))
        elif winner.block in section.tracks:
            ytrack = section.other(winner.block)
            ok = self._usable(ytrack)
        else:
            ytrack = want if want in section.tracks else section.bypass
            ok = self._usable(section.bypass) and self._usable(section.main)
        if want is not None and ytrack != want:
            return None
        return ytrack if ok else None

    def _decide(self, x: Train, y: Train, nodes: List[str]) -> Tuple[Train, Train, str]:
        """(winner, yielder, why) for a new meet, from the priorities and rules now."""
        rx, ry = self.rules(x), self.rules(y)
        if rx and ry and _rank(x.priority) == _rank(y.priority):
            px = self._passing(nodes, x, y, True)
            py = self._passing(nodes, y, x, False)
            if px and py and px[0] != py[0]:
                yielder, winner = (x, y) if px[0] < py[0] else (y, x)
                why = "the same priority, and it is closer to a free passing place"
            elif px and not py:
                yielder, winner, why = x, y, "the same priority, and only it can reach a free passing place"
            elif py and not px:
                yielder, winner, why = y, x, "the same priority, and only it can reach a free passing place"
            else:
                yielder, winner = (x, y) if x.cab < y.cab else (y, x)
                why = "the same priority and as close to a passing place, so the lower loco number gives way"
        else:
            winner, yielder = self._order(x, y)
            why = "its right-of-way rules are off (debug)" if not self.rules(winner) else "it has the higher priority"
        return winner, yielder, why

    def meet(self, x: Train, y: Train, nodes: List[str]) -> None:
        """x and y head towards each other; ``nodes`` runs from x's place to y's. A meet already being
        resolved (passed in from the last plan) keeps its decision: the same train gives way, on the same
        track while that track can still be used, whatever the priorities are now."""
        rx, ry = self.rules(x), self.rules(y)
        if not rx and not ry:
            return                                   # both in debug with the rules off: block protection only
        pair = frozenset((x.cab, y.cab))
        record = self.meets_in.get(pair)
        if record is not None:
            yielder = x if record.yielder == x.cab else y
            winner = y if yielder is x else x
            if not self.rules(yielder):
                record = None                        # its rules are now off in debug: it never gives way
            elif self._over(pair, record):
                record = None                        # they have passed each other: this is a new meet
            elif record.section is not None and record.section not in nodes:
                record = None                        # they passed there already: this is a new meet
        if record is not None:
            why = "decided when this meet began, and kept until both trains are clear"
            now_winner, _, _ = self._decide(x, y, nodes)
            if now_winner.cab != winner.cab:
                self.notes.append(f"The priorities changed during the meet of {winner.cab} and {yielder.cab}: "
                                  f"{yielder.cab} keeps giving way until both are clear; the new priorities "
                                  f"apply from the next meet.")
        else:
            winner, yielder, why = self._decide(x, y, nodes)
        self.notices.append(f"{yielder.cab} yields right of way to {winner.cab}")
        found = None
        if record is not None and record.section is not None:
            section = self.topo.section(record.section)
            if section is not None and section.name in nodes:
                ytrack = self._fit(section, yielder, winner, record.track)
                if ytrack is not None:
                    found = (0, section, ytrack, section.other(ytrack))
        if found is None:
            found = self._passing(nodes, yielder, winner, yielder is x)
        if found is None:
            self.meets_out[pair] = Meet(winner.cab, yielder.cab, gap=len(nodes))
            text = (f"{yielder.cab} and {winner.cab} are heading towards each other with no free passing place "
                    f"between them: both hold until one is free")
            self.directives[yielder.cab].append(_Directive(HOLD, text, yields_to=winner.cab))
            self.directives[winner.cab].append(_Directive(HOLD, text))
            return
        _, section, ytrack, wtrack = found
        self.meets_out[pair] = Meet(winner.cab, yielder.cab, section.name, ytrack, gap=len(nodes))
        where = (f"stays in {ytrack}" if yielder.block == ytrack else f"into {ytrack} to hold there")
        self.directives[yielder.cab].append(_Directive(
            DIVERT, f"{yielder.cab} gives way to {winner.label} ({why}): {where} until {winner.cab} has passed",
            section, ytrack, winner.cab))
        self.directives[winner.cab].append(_Directive(
            LIMIT, f"{winner.cab} passes {yielder.cab} on {wtrack}", section, wtrack))

    def _over(self, pair: FrozenSet[int], record: Meet) -> bool:
        """Whether the meet ``record`` is over: its trains were seen passing each other in one passing place
        and are not both there now, or the gap between them has grown (the train going first went on
        past without being seen there)."""
        if record.passing and pair not in self.passing_now:
            return True
        gap = self.gaps.get(pair)
        return record.gap is not None and gap is not None and gap > record.gap

    def _directive(self, cab: int) -> Optional[_Directive]:
        items = self.directives[cab]
        if not items:
            return None
        top = max(_SEVERITY[d.kind] for d in items)
        worst = [d for d in items if _SEVERITY[d.kind] == top]
        yields = next((d.yields_to for d in items if d.yields_to is not None), None)
        if top == 2 and len({(d.kind, d.track) for d in worst}) > 1:
            return _Directive(HOLD, "; ".join(d.reason for d in worst) + ". Two right-of-way calls at once, so it holds",
                              yields_to=yields)
        first = worst[0]
        return _Directive(first.kind, first.reason, first.section, first.track, yields)

    def _choose(self, train: Train, routes: List[Route], track: Optional[str]) -> Optional[Route]:
        if track is not None:
            return next((r for r in routes if r.block == track), None)

        def throws(r: Route) -> int:
            return sum(self.turnouts.get(t) != pos for t, pos in r.needs)

        def key(r: Route):
            ok = self.enterable(train, r.block) and not (self.rules(train) and r.block in self.keep_out)
            return (not ok, throws(r), not self.clear(r.block), sum(p != STRAIGHT for _, p in r.needs), r.block)

        return min(routes, key=key) if routes else None

    def _halted(self, blocks: Sequence[str], text: str = "") -> Plan:
        text = text or halt_text(blocks)
        trains = {t.cab: TrainPlan(t.cab, HOLD, False, reason=text) for t in self.trains}
        return Plan(trains, (), (), tuple(self.notes) + (text,), text, tuple(blocks), tuple(self.meets_in.values()))

    def plan(self) -> Plan:
        if self.halt is not None:               # the occupancy engine's latch: the one source of truth
            if self.halt:
                return self._halted((), self.halt)
        else:
            ghosts = self.unaccounted()
            if ghosts:
                return self._halted(ghosts)
        self.unknowns()
        self.conflicts()
        result: Dict[int, TrainPlan] = {}
        claimed_blocks: Dict[str, int] = {}
        claimed_turnouts: Dict[str, Tuple[str, int]] = {}
        authorised: List[Tuple[str, str, int]] = []
        order = sorted(self.trains, key=lambda t: (self.rules(t), _rank(t.priority), -t.cab))
        for train in order:
            cab = train.cab
            if train.block is None:
                result[cab] = TrainPlan(cab, HOLD, False, reason=(
                    f"KITT does not know where {cab} is: it holds, and other trains keep away from every block "
                    f"it may be in."))
                continue
            if train.leaving is None:
                result[cab] = TrainPlan(cab, HOLD, False, reason=(
                    f"KITT does not know which way {cab} is heading: it holds, and other trains keep out of "
                    f"{train.block} and the blocks next to it."))
                continue
            if not train.moving:
                result[cab] = TrainPlan(cab, HOLD, False, reason=(
                    f"{cab} is stopped: nothing is planned for it until it moves, and nothing enters "
                    f"{train.block}."))
                continue
            directive = self._directive(cab)
            yields = directive.yields_to if directive else None
            if directive is not None and directive.kind in (HOLD, WAIT):
                result[cab] = TrainPlan(cab, directive.kind, False, yields_to=yields, reason=directive.reason + ".")
                continue
            routes = self.topo.routes(train.block, train.leaving)
            diverting = directive is not None and directive.kind == DIVERT
            track = None
            if directive is not None:
                if train.block in directive.section.tracks:
                    text = (f"{cab} holds in {train.block} until {yields} has passed" if diverting
                            else f"{cab} holds in {train.block} until the other train is in {directive.section.other(train.block)}")
                    result[cab] = TrainPlan(cab, HOLD, False, bypass=directive.track if diverting else None,
                                            yields_to=yields, reason=f"{directive.reason}. {text}.")
                    continue
                if any(r.block in directive.section.tracks for r in routes):
                    track = directive.track
            route = self._choose(train, routes, track)
            lead = (directive.reason + ". ") if directive is not None else ""
            bypass = directive.track if diverting else None

            def held(why: str) -> TrainPlan:
                return TrainPlan(cab, HOLD, False, route.block if route else None, route.entered if route else None,
                                 route.needs if route else (), bypass, yields, lead + f"{cab} holds: {why}.")

            if route is None:
                result[cab] = held("the track ends ahead of it")
                continue
            if not self.enterable(train, route.block):
                result[cab] = held(self.why_not_clear(route.block))
                continue
            if route.block in claimed_blocks:
                result[cab] = held(f"{claimed_blocks[route.block]} goes into {route.block} first")
                continue
            if self.rules(train) and route.block in self.keep_out:
                result[cab] = held(f"before {route.block}, {self.keep_out[route.block]}")
                continue
            problem = ""
            for turnout, position in route.needs:
                taken = claimed_turnouts.get(turnout)
                if taken is not None and taken[0] != position:
                    problem = f"{turnout} is needed {taken[0]} for {taken[1]}"
                    break
                if self.turnouts.get(turnout) != position and self.ir_clear.get(turnout) is not True:
                    problem = (f"{turnout} would have to be set {position}, but its IR foul sensor "
                               + ("says it is fouled" if self.ir_clear.get(turnout) is False
                                  else "does not confirm it clear (no reading counts as fouled)"))
                    break
            if problem:
                result[cab] = held(problem)
                continue
            claimed_blocks[route.block] = cab
            throws = []
            for turnout, position in route.needs:
                claimed_turnouts[turnout] = (position, cab)
                if self.turnouts.get(turnout) != position:
                    throws.append((turnout, position))
                    authorised.append((turnout, position, cab))
            setting = (" once " + " and ".join(f"{t} is set {p}" for t, p in throws)) if throws else ""
            warning = (unknown_warning(cab, route.block) if not self.clear(route.block) else "")
            result[cab] = TrainPlan(cab, DIVERT if diverting else PROCEED, True, route.block, route.entered,
                                    route.needs, bypass, yields,
                                    lead + f"{cab} may go into {route.block}{setting}." + (f" {warning}" if warning else ""),
                                    warning)
        # A meet is kept while its two trains still face (or are passing) each other: decided again this
        # time, or carried over unchanged while one of them stands. While either train's location or
        # heading is not known, it is carried unchanged: nothing shows the two are clear of each other.
        meets = dict(self.meets_out)
        present = {t.cab for t in self.trains}
        for pair, record in self.meets_in.items():
            if pair in meets:
                continue
            if pair in self.passing_now:
                meets[pair] = replace(record, passing=True)
            elif pair in self.facing and not self._over(pair, record):
                meets[pair] = replace(record, gap=self.gaps.get(pair, record.gap))
            elif pair <= present and not pair <= set(self.located):
                meets[pair] = record
        kept = tuple(meets[k] for k in sorted(meets, key=lambda k: sorted(k)))
        return Plan(result, tuple(authorised), tuple(self.notices), tuple(self.notes), meets=kept)


def unknown_warning(cab: int, block: str) -> str:
    """The warning for a train driven by hand into a block whose occupancy is UNKNOWN."""
    return (f"Warning: {block}'s occupancy is UNKNOWN (no detector reading), so KITT cannot see a train there. "
            f"{cab} may go in only because it is driven by hand: drive at caution.")


def plan(track, trains: Sequence[Train], occupancy: Mapping[str, str], turnouts: Mapping[str, Optional[str]],
         ir_clear: Optional[Mapping[str, Optional[bool]]] = None, rules_on: bool = True, debug: bool = False,
         meets: Sequence[Meet] = (), acknowledged: Sequence[str] = (), halt: Optional[str] = None) -> Plan:
    """What every train may do next.

    ``track``: a link_signals.Track or a Topology. ``occupancy``: block -> CLEAR / OCCUPIED / UNKNOWN
    (missing = UNKNOWN). ``turnouts``: turnout -> STRAIGHT / DIVERGING / None (missing = unknown).
    ``ir_clear``: turnout -> True when its IR foul sensor confirms it clear (missing, None or False =
    fouled). ``rules_on`` False switches the right-of-way rules off for the trains with ``debug=True``
    only, and is honoured only with ``debug``. To switch them off for some debug trains only, leave
    ``rules_on`` True and give those trains ``rules_enabled=False``. ``meets``: the last plan's
    ``Plan.meets``, so meets in progress keep their decisions. ``acknowledged``: blocks whose
    unaccounted detection an admin has acknowledged in admin mode (they are then obstacles, not a halt).
    ``halt``: the occupancy engine's HALT (occupancy.py keeps the one HALT latch): its banner text, or ""
    when it reports none. Given (not None), the plan does not look for unaccounted detections itself
    (``acknowledged`` is then not used), and a non-empty halt holds every train. None: no engine report,
    so the plan's own check above runs."""
    topo = track if isinstance(track, Topology) else Topology(track)
    return _Planner(topo, trains, occupancy, turnouts, ir_clear or {}, rules_on, debug, meets, acknowledged,
                    halt).plan()


# -- simulator ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Snapshot:
    step: int
    blocks: Dict[int, Optional[str]]           # where each train is when the step is planned
    turnouts: Dict[str, Optional[str]]
    occupancy: Dict[str, str]
    plan: Plan


def simulate(track, trains: Sequence[Train], occupancy: Mapping[str, str], turnouts: Mapping[str, Optional[str]],
             ir_clear: Optional[Mapping[str, Optional[bool]]] = None, steps: int = 8, rules_on: bool = True,
             debug: bool = False, acknowledged: Sequence[str] = ()) -> List[Snapshot]:
    """Step a scenario forward one block at a time: plan, set the turnouts the plan may set, and move
    each moving train the plan lets go into its next block. Nothing real is touched."""
    topo = track if isinstance(track, Topology) else Topology(track)
    trains = list(trains)
    occ = dict(occupancy)
    for t in trains:
        if t.block is not None:
            occ[t.block] = OCCUPIED
    points: Dict[str, Optional[str]] = dict(turnouts)
    out: List[Snapshot] = []
    meets: Tuple[Meet, ...] = ()
    for step in range(steps):
        current = plan(topo, trains, occ, points, ir_clear, rules_on, debug, meets, acknowledged)
        meets = current.meets
        out.append(Snapshot(step, {t.cab: t.block for t in trains}, dict(points), dict(occ), current))
        for turnout, position, _ in current.throws:
            points[turnout] = position
        going = {t.cab: current.trains[t.cab] for t in trains
                 if t.moving and current.trains[t.cab].speed_allowed and current.trains[t.cab].next_block}
        for t in trains:
            if t.cab in going:
                occ[t.block] = CLEAR
        moved = []
        for t in trains:
            tp = going.get(t.cab)
            if tp is not None:
                occ[tp.next_block] = OCCUPIED
                t = replace(t, block=tp.next_block, leaving=_other(tp.entered_end))
            moved.append(t)
        trains = moved
    return out


def describe(p: Plan) -> List[str]:
    """One plain line per train, then the notices and notes."""
    lines = [f"{cab}: {tp.action}" + (f" into {tp.next_block}" if tp.speed_allowed else "") + f" - {tp.reason}"
             for cab, tp in sorted(p.trains.items())]
    return lines + list(p.notices) + [n for n in p.notes if n != p.halt] + ([p.halt] if p.halt else [])
