"""KITT Throttle window (GTK 3): drive one loco (several in debug), next to a live copy of the layout.

DRY RUN. This version never opens a serial port and sends nothing to the CSB1: every command it
would send is listed at the bottom of the window and written to services/data/throttle_audit.jsonl
with "dry run". Arming it (sending for real) is a separate, reviewed change: the commands must be
added to the transport's allowlist, and it must pass the bench test in docs/throttle-design.md.

Left half: the loco, the modes (only the ones allowed for this loco are enabled; the others are
greyed with the reason), speed, direction, sound, turnouts, debug's raw commands and extra locos,
warnings, the e-stop, and what would be sent. Right half: the layout, as on KITT LINK's Monitor
tab, with this loco and its path ahead highlighted. The layout comes from KITT LINK's live log
(services/data/link_monitor.jsonl), so KITT LINK must be running.

    python3 -m services.pi_services.throttle_gui --loco 6313

Right of way (right_of_way.py) is planned from the same live state: speeding up, starting or
changing direction is refused when the plan does not let the loco go (giving way, no overtaking,
both holding). A loco giving way shows a YIELDING banner and may only go into the bypass the plan
sends it to; slowing down and STOP always work. Only debug shows the "Right-of-way rules" switch,
which turns them off for the locos driven here only. Block protection checks the block the loco would
really enter, the one behind it when it is reversed: a block known to be occupied is refused in every
mode; a block whose occupancy is UNKNOWN is allowed (driving by hand) with a warning. Turnout throws,
and debug's raw commands that can move points, also need the turnout's IR foul sensor to confirm it
clear; none is fitted yet, so every throw is refused.

HALT: KITT LINK runs the occupancy engine (occupancy.py) and shares its report and HALT latch in
services/data/occupancy_report.json (link_occupancy.py); this window reads it every tick. While KITT is
halted (a detector reports a train no train accounts for, a route or a direction is contradicted) a red
banner shows and every speed-up is refused in every mode, debug with the rules off included. Only an
admin acknowledgement in KITT LINK's admin mode clears it; throttle debug may override it for the locos
driven here by typing CONFIRM (audited), and the override ends when debug ends or a new reason halts
again. The blocks ahead take their occupancy from the same report: KNOWN occupied is refused in every
mode, UNKNOWN is allowed by hand with a warning. Without a report (KITT LINK not running) the
right-of-way plan's own check of unaccounted detections stands in; a report older than 10 s counts every
block as UNKNOWN and keeps its HALT.

Throttle debug opens only from KITT LINK in admin mode (owner, 2026-12-11). KITT LINK hands the window a
token in its environment (admin_token.py, never on the command line); debug is offered only while the
token matches KITT LINK's proof file, and then asks only for typed CONFIRM (no password). The window
checks again when debug is chosen, before each debug-only action and every few seconds: when admin mode
has ended, it stops every loco driven here (speed 0, a would-be command in dry run) and drops to full
control (no mode if the loco is on an automated route), with a message. Opened without a valid token
(from a terminal, or from KITT LINK outside admin mode), the debug button is greyed.

KITT LINK starts it when a loco is double-clicked. Modes and rules: throttle_modes.py. Password for full
control: throttle_auth.py (the Pi login password). Python 3.11 compatible.
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import html
import json
import os
import pathlib
import signal
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import admin_token as at
from services.pi_services import beer_orders as bo
from services.pi_services import link_layout as lay
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm
from services.pi_services import link_occupancy as lo
from services.pi_services import link_plan as lp
from services.pi_services import link_routes as lro
from services.pi_services import link_signals as sig
from services.pi_services import occupancy as oc
from services.pi_services import right_of_way as rw
from services.pi_services import throttle_auth as ta
from services.pi_services import throttle_modes as tm

DRY_RUN = True                    # this version can only show what it would send
AUDIT = lm.REPO / "services" / "data" / "throttle_audit.jsonl"
ZONES_FILE = "automation.toml"
TICK_MS = 200
ORDER_CHECK_S = 2.0       # the beer queue is read again at most this often (release from order)
FUNCTION_NAMES = {6313: {0: "Lights", 1: "Bell", 2: "Horn", 8: "Mute"}}
DEFAULT_FUNCTIONS = (0, 1, 2, 3, 4, 5, 6, 7, 8)
HISTORY = 400
HALT_OVERRIDDEN = " Overridden in throttle debug for the locos driven here."


# -- reading KITT LINK's live log -------------------------------------------------------------

class LogTail:
    """New events appended to KITT LINK's JSONL log. Follows a rotation (the file replaced)."""

    def __init__(self, path: pathlib.Path) -> None:
        self.path = pathlib.Path(path)
        self._f = None
        self._ino: Optional[int] = None
        self._partial = ""

    def history(self, limit: int = HISTORY) -> List[lm.Event]:
        try:
            events = lm.read_jsonl(self.path, limit)
        except OSError:
            events = []
        for event in events:
            event.history = True
        self._open(at_end=True)
        return events

    def _open(self, at_end: bool) -> None:
        try:
            self._f = open(self.path, "r", encoding="utf-8", errors="replace")
            self._ino = os.fstat(self._f.fileno()).st_ino
            if at_end:
                self._f.seek(0, os.SEEK_END)
        except OSError:
            self._f, self._ino = None, None

    def drain(self) -> List[lm.Event]:
        try:
            replaced = os.stat(self.path).st_ino != self._ino
        except OSError:
            return []
        if self._f is None or replaced:
            if self._f is not None:
                self._f.close()
            self._open(at_end=False)
            self._partial = ""
            if self._f is None:
                return []
        text = self._partial + self._f.read()
        lines = text.split("\n")
        self._partial = lines.pop()
        out = []
        for raw in lines:
            try:
                event = lm.Event.from_dict(json.loads(raw))
            except ValueError:
                continue
            if event is not None:
                out.append(event)
        return out

    def close(self) -> None:
        if self._f is not None:
            self._f.close()


# -- the session: everything the window does, without the window ----------------------------

def _first_block(path: List[Tuple[str, str]]) -> Tuple[Optional[str], Optional[bool]]:
    """(first block, clear) on a path from link_locos.path_ahead; (None, False) where the track ends or a
    turnout is set against it, (None, None) for no path."""
    if path and path[0][1] != llo.END:
        return path[0][0], path[0][1] == llo.CLEAR
    if path:
        return None, False
    return None, None


class ThrottleSession:
    """Modes, unlocks, refusals and the commands that would be sent. Testable without GTK."""

    def __init__(self, cab: int, state: lm.MonitorState, roster, zones: Dict[int, tm.RouteZones],
                 gate: ta.Gate, audit: Optional[pathlib.Path] = AUDIT,
                 clock: Callable[[], float] = time.time,
                 admin_check: Optional[Callable[[], Tuple[bool, str]]] = None,
                 beer_queue: Optional[bo.BeerQueue] = None) -> None:
        self.cab = cab
        self.state = state
        self.roster = roster
        self.zones = zones
        self.gate = gate
        self.audit = audit
        self.clock = clock
        self.mode: Optional[str] = None
        self.interlock_on = True
        self.extra: List[int] = []                 # debug: more locos driven at once
        self.wanted: Dict[int, Tuple[int, bool]] = {cab: (0, True)}
        self.functions: Dict[Tuple[int, int], bool] = {}
        self.sent: List[Tuple[float, str, str]] = []   # (ts, command, what)
        self.last_action = clock()
        self.password_ok = ta.available()
        # True once the Pi login password unlocked full control in this window (until it is handed back or
        # times out). Only then may the end of throttle debug fall back to full control: debug itself needs
        # no password (admin mode covers it), and full control always does.
        self.full_unlocked = False
        self.row_rules_on = True                   # right-of-way rules: only debug may switch them off
        # Each turnout's IR foul sensor: True only when it confirms the turnout clear. None are fitted
        # yet, so this stays empty and every throw is refused (unknown counts as fouled).
        self.ir_clear: Dict[str, Optional[bool]] = {}
        self.routes: Optional[Dict[int, bool]] = None   # EX-RAIL route id -> sets turnouts (read when needed)
        self.route_locos: Optional[Dict[int, Optional[int]]] = None   # route id -> the loco it sends out, if any
        # Set by EMERGENCY STOP (the button or a raw <!>): while set, no raw command turns track power back on.
        # A fresh start clears it: the person types ON (clear_stop). The stop on a CSB1 fault, when it is
        # built, sets it too (docs/permission-modes.md, N3).
        self.stop_latch = ""
        # True once a raw <! P> locked the CSB1's e-stop from this window. Only <! R> (blocked here: from a laptop)
        # releases it, and the CSB1 then resumes each loco's stored speed, so <!> follows every <! P>.
        self.csb1_estop_locked = False
        self.meets: Tuple[rw.Meet, ...] = ()       # meets in progress: their decisions hold until both are clear
        self.acknowledged: Tuple[str, ...] = ()     # detections an admin acknowledged (none wired in yet)
        self.halt_override: Tuple[str, ...] = ()    # throttle debug: halted blocks overridden with CONFIRM
        self._roster_checked: Optional[float] = None    # reload_roster(): when the files were last looked at
        self._roster_stamps: Optional[list] = None       # and their (mtime, size) then
        # Proof that KITT LINK is in admin mode (admin_token.check with the token handed over), or None when
        # the window was not opened from KITT LINK in admin mode: then throttle debug stays greyed.
        self.admin_check = admin_check
        self._admin: Tuple[bool, str] = (False, "")
        self._admin_at: Optional[float] = None     # clock() of the last check
        # The occupancy engine's report, shared by KITT LINK (link_occupancy.read_report): the one HALT
        # latch and the blocks' occupancy. None: no report, so the right-of-way plan's own check is used.
        self.occupancy: Optional[oc.Report] = None
        self.occupancy_note = ""                    # why there is no report, or why it is old
        self.occ_override: Optional[oc.Override] = None   # throttle debug: that HALT overridden with CONFIRM
        # The beer queue (beer_orders.py), for "Release train from its order" in throttle debug; None: no queue.
        self.beer_queue = beer_queue
        self._order: Optional[bo.QueuedOrder] = None
        self._order_at: Optional[float] = None     # clock() when the queue was last read

    # admin mode (throttle debug opens only from KITT LINK in admin mode)
    def admin(self, force: bool = False) -> Tuple[bool, str]:
        """(KITT LINK is in admin mode, why not). Checked again every admin_token.CHECK_S, or now if ``force``."""
        if self.admin_check is None:
            return False, ""
        now = self.clock()
        if force or self._admin_at is None or now - self._admin_at >= at.CHECK_S or now < self._admin_at:
            try:
                ok, why = self.admin_check()
            except Exception as exc:          # a broken check never leaves debug open
                ok, why = False, f"the admin check failed: {exc}"
            self._admin, self._admin_at = (bool(ok), str(why)), now
        return self._admin

    def check_admin(self, force: bool = False) -> str:
        """While in throttle debug: if admin mode has ended in KITT LINK, stop every loco driven here and drop
        to full control (or no mode). Returns the message, or "" when nothing changed."""
        if self.mode != tm.DEBUG:
            return ""
        ok, why = self.admin(force)
        if ok:
            return ""
        return self._drop_debug(why or "admin mode is not on in KITT LINK")

    def _drop_debug(self, why: str) -> str:
        for cab in self._driven_cabs():
            forward = self.wanted.get(cab, (0, True))[1]
            self.wanted[cab] = (0, forward)
            self._send(tm.cmd_speed(cab, 0, forward), f"{cab} stop: throttle debug ended")
        self.mode = tm.FULL if self._full_fallback() else None
        self.extra, self.interlock_on, self.row_rules_on = [], True, True
        self.halt_override, self.occ_override = (), None     # a HALT override ends with the debug session
        self.last_action = self.clock()
        self._audit("debug ended", reason=why)
        return (f"Throttle debug ended: {why}. Every loco driven here was stopped (speed 0)"
                + ("; back to full control." if self.mode == tm.FULL else "; " + self._locked_text()))

    def _full_fallback(self) -> bool:
        """Whether leaving throttle debug may fall back to full control: only when the Pi login password
        unlocked full control in this window (and full control is available)."""
        return self.full_unlocked and any(o.mode == tm.FULL and o.available for o in self.options())

    def _locked_text(self) -> str:
        if self.password_ok and self.automation(self.cab) is None:
            return "no mode: the controls are locked. Full control needs the Pi login password."
        return "no mode: the controls are locked."

    # beer orders (beer_orders.py): throttle debug may take a beer train off its order
    def beer_order(self, force: bool = False) -> Optional[bo.QueuedOrder]:
        """The open order this window's loco is working on as a beer train, or None. The queue file is read
        again at most every ORDER_CHECK_S, or now if ``force``. A queue that cannot be read gives None."""
        if self.beer_queue is None:
            return None
        now = self.clock()
        if force or self._order_at is None or now - self._order_at >= ORDER_CHECK_S or now < self._order_at:
            try:
                self._order = self.beer_queue.order_for_train(self.cab)
            except Exception:                     # a damaged queue file never breaks the throttle
                self._order = None
            self._order_at = now
        return self._order

    def release_from_order(self, confirm: str = "") -> Tuple[bool, str]:
        """Throttle debug only: take this beer train off the order it is working on, after the warning and
        typed CONFIRM. The order is marked for attention (beer may be on the train or in the elevator)."""
        dropped = self.check_admin(force=True)
        if dropped:
            return False, dropped
        if self.mode != tm.DEBUG:
            return False, "a beer train can be released from its order only in throttle debug"
        order = self.beer_order(force=True)
        if order is None:
            return False, f"{self.cab} is not working on a beer order"
        if confirm.strip() != tm.CONFIRM_WORD:
            return False, bo.RELEASE_WARNING
        try:
            text = self.beer_queue.release_mid_order(order.id, self.gate.user, confirmed=True)
        except (bo.QueueError, OSError, ValueError) as exc:
            return False, f"Not released: {exc}"
        self._order, self._order_at = None, self.clock()
        self.last_action = self.clock()
        self._audit("release from order", order=order.id, train=self.cab)
        return True, text

    # occupancy (occupancy.py through KITT LINK; small functions so the rest reads as before)
    def set_occupancy(self, report: Optional[oc.Report], note: str = "") -> None:
        """The newest report KITT LINK shared (or None and why not)."""
        self.occupancy, self.occupancy_note = report, note
        if not oc.override_active(self.occ_override, report.halt if report is not None else None):
            self.occ_override = None               # a new reason halts again; an acknowledged halt is gone

    def _occ_halt(self) -> Optional[oc.Halt]:
        return self.occupancy.halt if self.occupancy is not None else None

    def _occ_overridden(self) -> bool:
        return self.mode == tm.DEBUG and oc.override_active(self.occ_override, self._occ_halt())

    def _block_occupancy(self, block: Optional[str]) -> Optional[str]:
        """OCCUPIED / CLEAR / UNKNOWN for ``block`` from the engine's report; None without a report."""
        if self.occupancy is None or block is None:
            return None
        return self.occupancy.state(block)

    def current_halt(self) -> Tuple[str, bool]:
        """(HALT banner text or "", overridden in throttle debug for the locos driven here)."""
        if self.occupancy is not None:
            halt = self._occ_halt()
            return (halt.text if halt is not None else ""), self._occ_overridden()
        plan = self.row_plan(self._asking(self.cab), overridden=False)
        if plan is None or not plan.halt:
            return "", False
        return plan.halt, (self.mode == tm.DEBUG and bool(self.halt_override)
                           and set(plan.unaccounted) <= set(self.halt_override))

    def occupancy_warnings(self) -> List[str]:
        """Occupancy lines for the warning list: no report or an old one, and the blocks whose occupancy
        is UNKNOWN (driving by hand into them is allowed with a warning; nothing automatic may use them)."""
        out = []
        if self.occupancy_note:
            out.append(f"Occupancy: {self.occupancy_note}")
        line = oc.unknown_line(self.occupancy) if self.occupancy is not None else ""
        if line:
            out.append(line + ": by hand only, at caution")
        return out

    # facts about a loco
    def seen(self, cab: int) -> llo.LocoSeen:
        return self.state.locos.locos.get(cab) or llo.LocoSeen(cab)

    def automation(self, cab: int) -> Optional[llo.Automation]:
        return self.state.locos.automation(self.seen(cab), self.clock())

    def location(self, cab: int) -> llo.Location:
        return llo.locate(self.seen(cab), self.roster, self.state.layout, self.state.locos.active(self.clock()))

    def zone(self, cab: int) -> Optional[str]:
        auto = self.automation(cab)
        return tm.zone_at(self.zones.get(auto.route) if auto else None, self.location(cab).block,
                          free_running=auto is None)

    # right of way (planned from the live state; dry run: nothing is thrown or sent)
    def kind(self, cab: int) -> str:
        """The loco's train type word from the roster ("beer", "freight", "passenger"), or ""."""
        entry = self.roster.get(cab) if self.roster else None
        for attr in ("train_type", "kind", "type"):
            value = getattr(entry, attr, "") if entry is not None else ""
            if isinstance(value, str) and value:
                return value
        return ""

    def reload_roster(self, roster_path=llo.ROSTER, overrides_path=llo.OVERRIDES, every_s: float = 2.0) -> bool:
        """Read the roster again when roster.toml or roster_overrides.json changed (checked at most every
        ``every_s``), so a type or priority an admin changed in KITT LINK applies to the next
        right-of-way decision. A meet already being resolved keeps its decision (self.meets). True if
        reloaded. A roster that cannot be read keeps the one in use."""
        now = self.clock()
        if self._roster_checked is not None and now - self._roster_checked < every_s:
            return False
        self._roster_checked = now
        stamps = []
        for path in (roster_path, overrides_path):
            try:
                stat = pathlib.Path(path).stat()
                stamps.append((stat.st_mtime_ns, stat.st_size))
            except OSError:
                stamps.append(None)
        first = self._roster_stamps is None
        if stamps == self._roster_stamps:
            return False
        self._roster_stamps = stamps
        if first:
            return False                  # the roster given at start is the one these files describe
        roster, _problem = llo.load_roster(roster_path, overrides_path)
        if not roster:
            return False
        self.roster = roster
        return True

    def assigned_trains(self) -> frozenset:
        """Beer trains on a delivery assignment (beer_orders), read once per plan. No queue, or a queue that
        cannot be read: none, so every beer train ranks as freight (the lower priority: it yields)."""
        if self.beer_queue is None:
            return frozenset()
        try:
            return frozenset(self.beer_queue.assigned_trains())
        except Exception:        # a damaged queue file never breaks the throttle (its tick runs every plan)
            return frozenset()

    def priority(self, cab: int, assigned: Optional[frozenset] = None) -> Optional[int]:
        """The loco's right-of-way priority (1 highest; None = none, last): from the roster with what an
        admin changed in KITT LINK (the type's priority, or the loco's own), else from its type word. A beer
        train has beer priority only while on a delivery (``assigned``: assigned_trains()), else freight's."""
        on_delivery = cab in (self.assigned_trains() if assigned is None else assigned)
        entry = self.roster.get(cab) if self.roster else None
        if isinstance(entry, llo.RosterLoco):
            return llo.row_priority(entry, on_delivery)
        return rw.priority_of(self.kind(cab), on_delivery)

    def travel_forward(self, cab: int) -> Optional[bool]:
        """The decoder direction the loco last reported (True: forward), which is the direction that
        moves it the way it is heading; None when it has not reported one."""
        seen = self.seen(cab)
        return seen.state.forward if seen.state is not None else None

    def _driven_cabs(self) -> List[int]:
        return [self.cab] + self.extra

    def row_plan(self, want: Optional[Tuple[int, int, bool]] = None, remember: bool = False,
                 overridden: bool = True) -> Optional[rw.Plan]:
        """The right-of-way plan for every loco KITT knows of now, or None without a track description.
        ``want``: (cab, speed, forward) to plan as if that driven loco were asked for that speed and
        direction (a direction against the way it is heading turns it round). ``remember``: keep the
        plan's meets for the next plan (only for the plan of things as they are). ``overridden``: apply
        a throttle-debug halt override (False shows the halt as KITT sees it)."""
        layout = self.state.layout
        track = layout.diagram.signals if layout is not None else None
        if track is None:
            return None
        topo = rw.Topology(track)
        now = self.clock()
        cabs = [s.cab for s in self.state.locos.active(now)]
        for cab in self._driven_cabs():
            # A driven loco KITT has no sign of (not reported, not placed, not asked to move) is left out:
            # a "lost" train would hold every other train, and its own speed is refused anyway.
            asked = (want is not None and want[0] == cab) or self.wanted.get(cab, (0, True))[0] > 0
            if cab not in cabs and (asked or self.location(cab).block is not None):
                cabs.append(cab)
        debug_off = self.mode == tm.DEBUG and not self.row_rules_on
        assigned = self.assigned_trains()          # beer trains on a delivery: beer priority (else freight)
        trains = []
        for cab in cabs:
            where = self.location(cab)
            seen = self.seen(cab)
            driven = cab in self._driven_cabs()
            speed, forward = (want[1], want[2]) if want is not None and want[0] == cab \
                else self.wanted.get(cab, (0, True))
            reported = seen.state is not None and seen.state.speed_step > 0
            moving = reported or (driven and speed > 0)
            leaving = topo.leaving_end(where.block, where.heading_from)
            travel = self.travel_forward(cab)
            if driven and leaving is not None and travel is not None and forward != travel:
                leaving = "B" if leaving == "A" else "A"            # driven the other way: it turns round
            kind = self.kind(cab)
            trains.append(rw.Train(cab, self.priority(cab, assigned), where.block, leaving, moving,
                                   not (driven and debug_off), driven and self.mode == tm.DEBUG, kind,
                                   manual=driven and self.mode in tm.MODES))
        halt: Optional[str] = None
        if self.occupancy is not None:              # the engine's states and its HALT latch (the one source)
            occupancy = self.occupancy.signal_states()
            for name in layout.diagram.blocks:      # this window's own OCCUPIED reading always counts too
                if layout.block_state(name) == lay.OCCUPIED:
                    occupancy[name] = sig.OCCUPIED
            latched = self._occ_halt()
            halt = "" if latched is None or (overridden and self._occ_overridden()) else latched.text
        else:
            occupancy = {name: {lay.OCCUPIED: sig.OCCUPIED, lay.FREE: sig.CLEAR}.get(layout.block_state(name),
                                                                                     sig.UNKNOWN)
                         for name in layout.diagram.blocks}
        acknowledged = self.acknowledged + (self.halt_override if overridden and self.mode == tm.DEBUG else ())
        # The rules are switched off per train (rules_enabled above), never for the whole plan: the locos
        # not driven here keep theirs.
        plan = rw.plan(topo, trains, occupancy, self._turnout_positions(), self.ir_clear,
                       rules_on=True, debug=self.mode == tm.DEBUG, meets=self.meets, acknowledged=acknowledged,
                       halt=halt)
        if remember:
            self.meets = plan.meets
        return plan

    def halt(self) -> str:
        """The HALT banner text while a detector reports a train no train accounts for, else "". Shown
        even while throttle debug overrides it: KITT stays halted until an admin acknowledges it."""
        text, overridden = self.current_halt()
        return (text + HALT_OVERRIDDEN) if text and overridden else text

    def override_halt(self, confirm: str = "") -> Tuple[bool, str]:
        """Throttle debug only, with CONFIRM: drive the locos here despite a halt. The halted blocks are
        then treated as occupied (never entered). A new unaccounted detection halts again."""
        dropped = self.check_admin(force=True)
        if dropped:
            return False, dropped
        if self.mode != tm.DEBUG:
            return False, "a halt can be overridden only in throttle debug"
        if self.occupancy is not None:
            override, text, record = oc.override_halt(self._occ_halt(), True, confirm, self.gate.user, self.clock())
            if override is None:
                return False, text
            self.occ_override = override
            self.last_action = self.clock()
            self._audit("halt override", blocks=record["blocks"], reasons=record["reasons"], serial=record["serial"])
            return True, text
        plan = self.row_plan(self._asking(self.cab), overridden=False)
        if plan is None or not plan.halt:
            return False, "nothing is halted"
        if confirm.strip() != tm.CONFIRM_WORD:
            return False, f"Type {tm.CONFIRM_WORD} to override the halt for the locos driven here."
        self.halt_override = tuple(plan.unaccounted)
        self.last_action = self.clock()
        self._audit("halt override", blocks=list(plan.unaccounted))
        return True, (f"HALT overridden for the locos driven here: {', '.join(plan.unaccounted)} stay treated as "
                      f"occupied. KITT stays halted until an admin acknowledges it in admin mode.")

    def _turnout_positions(self) -> Dict[str, Optional[str]]:
        layout = self.state.layout
        return {name: None if seen is None else sig.DIVERGING if seen.thrown else sig.STRAIGHT
                for name, seen in layout.turnouts.items()}

    def _asking(self, cab: int) -> Tuple[int, int, bool]:
        """Plan ``cab`` as if it were asked to move on (at least speed 1) in its current direction."""
        speed, forward = self.wanted.get(cab, (0, True))
        if not self.abilities().direction and self.travel_forward(cab) is not None:
            forward = bool(self.travel_forward(cab))
        return cab, max(1, speed), forward

    def yielding(self, cab: int) -> str:
        """The YIELDING banner when the right-of-way plan says ``cab`` gives way, else "". Planned as if
        it were asked to move, so the banner stays while it stands."""
        if self.mode == tm.DEBUG and not self.row_rules_on:
            return ""
        plan = self.row_plan(self._asking(cab), remember=cab == self.cab)
        to = plan.yields_to(cab) if plan is not None else None
        if to is None:
            return ""
        kind = self.kind(to)
        return rw.yield_banner(f"{to} ({llo.type_name(kind)})" if kind else str(to))

    def row_refusal(self, cab: int, speed: int, forward: bool) -> str:
        """Why the right-of-way plan does not let ``cab`` speed up (or start) in that direction, or "".
        Only the moves the plan forbids are refused: a train giving way may still go into the bypass the
        plan sends it to, and then holds there. Off for the locos driven here in debug with the rules off."""
        if speed <= 0:
            return ""
        plan = self.row_plan((cab, speed, forward))
        if plan is not None and plan.halt:              # every mode, rules off included
            return plan.halt
        if self.mode == tm.DEBUG and not self.row_rules_on:
            return ""
        tp = plan.get(cab) if plan is not None else None
        if tp is None:
            return ""
        banner = ""
        if tp.yields_to is not None:
            kind = self.kind(tp.yields_to)
            banner = rw.yield_banner(f"{tp.yields_to} ({llo.type_name(kind)})" if kind else str(tp.yields_to)) + ". "
        if not tp.speed_allowed:
            return banner + tp.reason
        current = self._turnout_positions()
        pending = [(t, pos) for t, pos in tp.route if current.get(t) != pos]
        if pending:
            setting = " and ".join(f"{t} {pos}" for t, pos in pending)
            return banner + (f"{cab} may go into {tp.next_block} only once {setting} is set; nothing sets "
                             f"turnouts from here (dry run), so it waits")
        return ""

    def driven(self, cab: int, forward: Optional[bool] = None) -> tm.Driven:
        """The loco and the first block it would enter. ``forward``: the direction it is asked to run in.
        Against the way it is heading, the block behind it is checked; when KITT does not know which
        decoder direction is which way, the blocks at both ends must be clear."""
        where = self.location(cab)
        speed = self.wanted.get(cab, (0, True))[0]
        layout = self.state.layout
        found = llo.paths(layout, where) if layout is not None else {}
        if len(found) != 1:
            return tm.Driven(cab, speed, where.block, None, None)
        leaving = next(iter(found))
        behind = "B" if leaving == "A" else "A"
        travel = self.travel_forward(cab)
        if forward is None or forward == travel:
            ends = [leaving]
        elif travel is None:
            ends = [leaving, behind]
        else:
            ends = [behind]
        next_block: Optional[str] = None
        unknown: Optional[str] = None
        for end in ends:
            path = found[end] if end in found else llo.path_ahead(layout, where.block, end)
            block, clear = _first_block(path)
            engine = self._block_occupancy(block)       # the occupancy engine, when KITT LINK shares it
            # Known occupied, by the engine or by this window's own newest detector reading (the engine's
            # report may be old or miss the block): never, in any mode.
            if engine == oc.OCCUPIED or (block is not None and layout.block_state(block) == lay.OCCUPIED):
                return tm.Driven(cab, speed, where.block, block, False)
            if engine == oc.UNKNOWN:
                unknown = unknown or block
                continue
            if engine == oc.CLEAR:
                clear = True
            elif clear is False and block is not None and layout.block_state(block) not in (lay.OCCUPIED, lay.FREE):
                unknown = unknown or block          # occupancy UNKNOWN: by hand, with a warning
                continue
            if clear is not True:
                return tm.Driven(cab, speed, where.block, block, clear)
            next_block = next_block or block
        if unknown is not None:
            return tm.Driven(cab, speed, where.block, unknown, None, True)
        return tm.Driven(cab, speed, where.block, next_block, True)

    def options(self) -> List[tm.ModeOption]:
        admin, why = self.admin()
        return tm.mode_options(self.automation(self.cab) is not None, self.password_ok, admin, why)

    def abilities(self) -> tm.Abilities:
        return tm.abilities(self.mode, self.zone(self.cab))

    def warnings(self) -> List[str]:
        out = tm.warnings([self.driven(c) for c in [self.cab] + self.extra]) + self.occupancy_warnings()
        plan = self.row_plan(self._asking(self.cab), remember=True)
        if plan is not None:
            mine = {str(c) for c in [self.cab] + self.extra}
            out += [n for n in plan.notices if mine & set(n.split()[:1] + n.split()[-1:])]
        return out

    # choosing a mode
    def choose(self, mode: str, password: str = "", confirm: str = "") -> Tuple[bool, str]:
        if mode == tm.DEBUG:
            self.admin(force=True)               # admin mode is checked again now, not from the last look
        option = next((o for o in self.options() if o.mode == mode), None)
        if option is None or not option.available:
            return False, f"{mode} is not available: {option.reason if option else 'unknown mode'}"
        if option.confirm and confirm.strip() != tm.CONFIRM_WORD:
            return False, f"Type {tm.CONFIRM_WORD} to enter {mode}."
        if option.password:
            ok, message = self.gate.try_password(password)
            if not ok:
                self._audit("unlock refused", mode=mode)
                return False, message
        if mode == tm.FULL:
            self.full_unlocked = bool(option.password)
        elif mode != tm.DEBUG:
            self.full_unlocked = False
        self.mode = mode
        self.interlock_on = True
        self.halt_override, self.occ_override = (), None     # a HALT override needs its own CONFIRM each time
        if mode != tm.DEBUG:
            self.extra = []
            self.row_rules_on = True
        if mode == tm.SEMI:                       # semi-auto keeps the loco's direction
            seen = self.seen(self.cab)
            if seen.state is not None:
                self.wanted[self.cab] = (self.wanted.get(self.cab, (0, True))[0], seen.state.forward)
        self.last_action = self.clock()
        self._audit("mode", mode=mode)
        return True, f"{mode} for {self.cab}."

    def leave(self) -> str:
        """Hand back: no mode. On an automated route the automation drives again."""
        self._audit("hand back", mode=self.mode or "")
        self.mode, self.extra, self.interlock_on, self.row_rules_on = None, [], True, True
        self.halt_override, self.occ_override = (), None
        self.full_unlocked = False
        return "Handed back." if self.automation(self.cab) else "No mode: the controls are locked."

    def tick(self) -> str:
        """Admin mode still on for throttle debug, then the idle timeouts. Returns a message when the mode
        changed."""
        dropped = self.check_admin()
        if dropped:
            return dropped
        limit = tm.IDLE_TIMEOUT_S.get(self.mode or "")
        if limit is None or self.clock() - self.last_action < limit:
            return ""
        old = self.mode
        if old == tm.DEBUG and self._full_fallback():
            self.mode, self.extra, self.interlock_on = tm.FULL, [], True
        else:
            self.mode, self.extra, self.interlock_on = None, [], True
            self.full_unlocked = False
        self.row_rules_on = True
        self.halt_override, self.occ_override = (), None
        self._audit("timed out", mode=old or "")
        return f"{old} timed out after {limit / 60:.0f} min idle" + (f": back to {self.mode}." if self.mode else ".")

    # actions
    def set_speed(self, cab: int, speed: int, forward: Optional[bool] = None) -> Tuple[bool, str]:
        """Ask for a speed. ``forward`` None: keep the direction. Slowing down is never refused; speeding
        up, starting or changing direction is checked against block protection (every mode) and the
        right-of-way plan (every mode, unless debug has the rules off)."""
        dropped = self.check_admin(force=speed > 0)
        if dropped:
            return False, dropped
        stopped = self._stop_refusal() if speed > 0 else ""
        if stopped:
            return False, f"Refused: {stopped}."
        able = self.abilities()
        if not able.speed:
            return False, able.speed_note or "speed is not allowed in this mode"
        if cab != self.cab and not (able.several_locos and cab in self.extra):
            return False, f"{cab} is not being driven here"
        old_speed, old_forward = self.wanted.get(cab, (0, True))
        travel = self.travel_forward(cab)
        if not able.direction:                      # semi-auto: the loco keeps the direction it reports
            if travel is None and speed > 0:
                return False, (f"KITT does not know which way {cab} is set to run (it has not reported its "
                               f"direction), and semi-auto cannot choose one")
            keep = travel if travel is not None else old_forward
            if forward is not None and forward != keep:
                return False, "direction is not allowed in this mode"
            forward = keep
        elif forward is None:
            forward = old_forward
        turning = forward != old_forward or (travel is not None and forward != travel)
        caution = ""
        if speed > 0 and (speed > old_speed or turning):
            if able.block_protection:
                halt, overridden = self.current_halt()
                self.wanted[cab] = (speed, forward)
                ahead = self.driven(cab, forward)
                why = tm.refuse_speed(self.mode, ahead, halt=halt, override=overridden)
                self.wanted[cab] = (old_speed, old_forward)
                if why:
                    return False, f"Refused: {why}."
                caution = tm.unknown_ahead(ahead)
            why = self.row_refusal(cab, speed, forward)
            if why:
                return False, why.rstrip(".") + "."
        self.wanted[cab] = (speed, forward)
        ok, text = self._send(tm.cmd_speed(cab, speed, forward), f"{cab} speed {speed} {'FWD' if forward else 'REV'}")
        return ok, text + (f"  Warning: {caution}." if caution else "")

    def stop(self, cab: int) -> Tuple[bool, str]:
        """Speed 0 is always allowed, in any mode."""
        forward = self.wanted.get(cab, (0, True))[1]
        self.wanted[cab] = (0, forward)
        return self._send(tm.cmd_speed(cab, 0, forward), f"{cab} stop")

    def function(self, cab: int, fn: int, on: bool) -> Tuple[bool, str]:
        if not self.abilities().functions:
            return False, "sound and functions are not allowed without a mode"
        self.functions[(cab, fn)] = on
        return self._send(tm.cmd_function(cab, fn, on), f"{cab} F{fn} {'on' if on else 'off'}")

    def turnout(self, name: str, thrown: bool) -> Tuple[bool, str]:
        able = self.abilities()
        layout = self.state.layout
        if not able.turnouts or layout is None:
            return False, "turnouts are not allowed in this mode"
        block = next((b for b, info in layout.diagram.blocks.items() if name in getattr(info, "turnouts", ())), None)
        block = block or _turnout_block(layout, name)
        why = tm.refuse_turnout(self.mode, self.interlock_on, block,
                                {b: layout.block_state(b) for b in layout.diagram.blocks},
                                self.ir_clear.get(name), name)
        if why:
            return False, f"Refused: {why}."
        return self._send(tm.cmd_turnout(layout.diagram.turnouts[name], thrown),
                          f"{name} {'thrown' if thrown else 'closed'}")

    def set_interlock(self, on: bool, password: str = "") -> Tuple[bool, str]:
        if on:
            self.interlock_on = True
            self._audit("interlock on")
            return True, "Turnout interlock on."
        if not self.abilities().interlock_switch:
            return False, "the turnout interlock can be switched off only in full control"
        ok, message = self.gate.try_password(password)
        if not ok:
            return False, message
        self.interlock_on = False
        self._audit("interlock off")
        return True, "Turnout interlock OFF: turnouts may be thrown under a train."

    def raw(self, command: str, confirm: str = "") -> Tuple[bool, str]:
        dropped = self.check_admin(force=True)
        if dropped:
            return False, dropped
        if not self.abilities().raw:
            return False, "raw commands only in debug"
        tier, why = tm.classify_raw(command)
        if tier == tm.BLOCKED:
            self._audit("raw blocked", command=command.strip())
            return False, f"Blocked even in debug: {why}."
        if tier == tm.CONFIRM and confirm.strip() != tm.CONFIRM_WORD:
            return False, f"This {why}. Type {tm.CONFIRM_WORD} to send it."
        command = tm.canonical_raw(command)          # checked and sent in the form the CSB1 reads it
        refused = self._raw_refusal(command)
        if refused:
            self._audit("raw refused", command=command, why=refused)
            return False, f"Refused even in debug: {refused}."
        if tm.raw_estop(command):
            for cab in self.wanted:
                self.wanted[cab] = (0, self.wanted[cab][1])
            self._latch_stop(f"a raw {command} was sent")
        result = self._send(command, f"raw ({tier}): {why}")
        if command.upper() == "<! P>":
            self.csb1_estop_locked = True
            self._send("<!>", "every loco's stored speed set to stop, so releasing the e-stop lock resumes none")
        if tm.raw_estop(command):
            self._send("<0>", "all track power off, as the EMERGENCY STOP button does")
        return result

    def _stop_refusal(self) -> str:
        """Why no speed above 0 may be asked for now, or "": a stop latched in this window, or the CSB1's
        e-stop lock set from here (it keeps any speed asked for and resumes it when released)."""
        if self.stop_latch:
            return (f"track power stays off after a stop ({self.stop_latch}). Check the layout, then type ON "
                    "under EMERGENCY STOP to clear it")
        if self.csb1_estop_locked:
            return ("the CSB1's e-stop lock (<! P>) is on: this window asks for no speed until it is released "
                    "with <! R> from a laptop and the window is opened again")
        return ""

    def _latch_stop(self, why: str) -> None:
        if not self.stop_latch:
            self.stop_latch = why
            self._audit("stop latched", why=why)

    def clear_stop(self, typed: str) -> Tuple[bool, str]:
        """A fresh start after an EMERGENCY STOP: typed ON lets a raw command turn track power on again."""
        if not self.stop_latch:
            return False, "No stop to clear."
        if typed.strip() != "ON":
            return False, f"Track power stays off: {self.stop_latch}. Check the layout, then type ON to clear the stop."
        self._audit("stop cleared", why=self.stop_latch, csb1_estop_locked=self.csb1_estop_locked)
        self.stop_latch = ""
        self.last_action = self.clock()
        text = "Stop cleared: track power may be turned on again (raw <1 MAIN> with CONFIRM, in debug)."
        if self.csb1_estop_locked:
            text += (" The CSB1's e-stop lock (<! P>) is still on: no loco moves until <! R> is sent from a laptop."
                     " Every loco's stored speed was set to stop, and this window asks for no speed while the lock"
                     " is on, so the release resumes nothing asked for here.")
        return True, text

    def _read_routes(self) -> None:
        if self.routes is None or self.route_locos is None:
            found, _ = lro.read_sketch()
            if self.routes is None:
                self.routes = {r.id: bool(r.turnouts) for r in found}
            if self.route_locos is None:
                self.route_locos = {r.id: r.loco for r in found}

    def route_sets_turnouts(self, route: int) -> Optional[bool]:
        """Whether EX-RAIL route ``route`` sets turnouts, from the flashed sketch; None if it is not there."""
        self._read_routes()
        return self.routes.get(route)

    def route_drives_loco(self, route: int) -> Optional[int]:
        """The loco EX-RAIL route ``route`` sends out (SENDLOCO), from the flashed sketch, or None."""
        self._read_routes()
        return self.route_locos.get(route)

    def _raw_refusal(self, command: str) -> str:
        """Block protection, right of way and the IR foul check apply to raw commands too. A raw speed or
        function command is only for a loco driven here (so leaving debug stops it), and no raw command
        turns track power on while a stop is latched."""
        if tm.raw_power_on(command) and self.stop_latch:
            return (f"track power stays off after a stop ({self.stop_latch}). Check the layout, then type ON "
                    "under EMERGENCY STOP to clear it")
        speed = tm.raw_speed(command)
        if speed is not None and speed[1] > 0 and self._stop_refusal():
            return self._stop_refusal()
        cab_for = speed[0] if speed is not None and speed[1] > 0 else tm.raw_function(command)
        if cab_for is None:
            cab_for = tm.raw_cv_cab(command)
        if cab_for is not None and cab_for not in self._driven_cabs():
            return (f"{cab_for} is not driven in this window: add it first (Also drive this loco). Raw speed, "
                    "function and CV writes on the main are only for locos driven here")
        if speed is not None and speed[1] > 0:
            cab, value, forward = speed
            old_speed, old_forward = self.wanted.get(cab, (0, True))
            halt, overridden = self.current_halt()
            self.wanted[cab] = (value, forward)
            try:
                why = tm.refuse_speed(self.mode, self.driven(cab, forward), halt=halt, override=overridden)
            finally:
                self.wanted[cab] = (old_speed, old_forward)
            return why or self.row_refusal(cab, value, forward)
        thrown = tm.raw_turnout(command)
        layout = self.state.layout
        if thrown is not None:
            name = next((n for n, i in (layout.diagram.turnouts.items() if layout else ()) if i == thrown[0]), None)
            if name is None:
                return f"turnout {thrown[0]} is not on the layout, so its IR foul sensor cannot be checked"
            return tm.refuse_turnout(self.mode, False, None, {}, self.ir_clear.get(name), name)
        route = tm.raw_start(command)
        if route is not None:
            sets = self.route_sets_turnouts(route)
            return tm.refuse_start(route, sets, self.route_drives_loco(route) if sets is False else None)
        return ""

    def set_row_rules(self, on: bool) -> Tuple[bool, str]:
        """Right-of-way rules on or off. Off only in debug; block protection stays on either way."""
        if on:
            self.row_rules_on = True
            self._audit("right of way on")
            return True, "Right-of-way rules on."
        dropped = self.check_admin(force=True)
        if dropped:
            return False, dropped
        if not self.abilities().row_switch:
            return False, "the right-of-way rules can be switched off only in debug"
        self.row_rules_on = False
        self.last_action = self.clock()
        self._audit("right of way off")
        return True, ("Right-of-way rules OFF for the locos driven here: they will not give way. They still "
                      "never enter a block that is not clear, and turnouts still need their IR sensor.")

    def add_loco(self, cab: int) -> Tuple[bool, str]:
        dropped = self.check_admin(force=True)
        if dropped:
            return False, dropped
        if not self.abilities().several_locos:
            return False, "several locos at once only in debug"
        if cab == self.cab or cab in self.extra:
            return False, f"{cab} is already being driven"
        self.extra.append(cab)
        self.wanted.setdefault(cab, (0, True))
        self._audit("add loco", loco=cab)
        return True, f"Also driving {cab}."

    def estop(self) -> Tuple[bool, str]:
        """Always allowed: every loco stopped, then all track power off."""
        for cab in self.wanted:
            self.wanted[cab] = (0, self.wanted[cab][1])
        for command in tm.ESTOP:
            self._send(command, "EMERGENCY STOP" if command == "<!>" else "all track power off")
        self._latch_stop("the EMERGENCY STOP was pressed")
        return True, ("EMERGENCY STOP: every loco stopped and track power off. Power stays off until you type ON "
                      "under EMERGENCY STOP.")

    def _send(self, command: str, what: str) -> Tuple[bool, str]:
        now = self.clock()
        self.last_action = now
        self.sent.append((now, command, what))
        self._audit("would send" if DRY_RUN else "sent", command=command, what=what)
        return True, f"{'Would send' if DRY_RUN else 'Sent'} {command}  ({what})"

    def _audit(self, action: str, **extra) -> None:
        if self.audit is None:
            return
        record = {"ts": dt.datetime.fromtimestamp(self.clock()).isoformat(timespec="seconds"), "user": self.gate.user,
                  "loco": self.cab, "mode": self.mode or "", "action": action, "dry_run": DRY_RUN, **extra}
        try:
            self.audit.parent.mkdir(parents=True, exist_ok=True)
            with open(self.audit, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError:
            pass


def _turnout_block(layout: lay.LayoutState, name: str) -> Optional[str]:
    """The block a turnout belongs to, from the track connections (its trunk faces its curve)."""
    track = layout.diagram.signals
    if track is None:
        return None
    from services.pi_services import link_signals as sig

    peer = track.peers.get(sig.Port(name, "trunk"))
    return peer.owner if peer is not None and peer.owner in layout.diagram.blocks else None


# -- the window -----------------------------------------------------------------------------

def _span(text: str, colour: Optional[str] = None, bold: bool = False, size: Optional[str] = None,
          background: Optional[str] = None) -> str:
    attrs = []
    if colour:
        attrs.append(f'foreground="{colour}"')
    if background:
        attrs.append(f'background="{background}"')
    if bold:
        attrs.append('weight="bold"')
    if size:
        attrs.append(f'size="{size}"')
    body = html.escape(text, quote=False)
    return f"<span {' '.join(attrs)}>{body}</span>" if attrs else body


DIM, RED, AMBER, GREEN = "#8A8A8A", "#C62828", "#B45309", "#1A7F37"


def run(args) -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib, Gtk, Pango
    except (ImportError, ValueError) as exc:
        print(f"KITT Throttle needs GTK 3 (python3-gi): {exc}", file=sys.stderr)
        return 1
    if args.snapshot is None and not Gtk.init_check(sys.argv)[0]:
        print("KITT Throttle: no display", file=sys.stderr)
        return 1

    state = lm.MonitorState()
    try:
        diagram = lay.load_layout(args.layout)
        state.layout = lay.LayoutState(diagram)
        plan_text = lp.load_plan(diagram.plan, diagram) if diagram.plan else ""
    except (lay.LayoutError, lp.PlanError) as exc:
        state.layout_error, plan_text = str(exc), ""
    tail = LogTail(args.log)
    for event in tail.history():
        state.ingest(event)
    roster, _ = llo.load_roster()
    zones, zones_problem = tm.load_zones(pathlib.Path(args.layout) / ZONES_FILE)
    # Proof of KITT LINK's admin mode, handed over in the environment (never argv). Taken out of the
    # environment at once so nothing started from here inherits it.
    token = at.take_from_environment()
    token_path = at.default_path()
    pi_user = getpass.getuser()
    admin_check = (lambda: at.check(token, token_path, pi_user)) if token else None
    session = ThrottleSession(args.loco, state, roster, zones, ta.Gate(), admin_check=admin_check,
                              beer_queue=bo.BeerQueue(args.data_dir))   # read only: release button, beer priority
    session.set_occupancy(*lo.read_report(args.data_dir, time.time()))
    entry = roster.get(args.loco)

    window = Gtk.OffscreenWindow() if args.snapshot is not None else Gtk.Window(title=f"KITT THROTTLE · {args.loco}")
    size = (1700, 1000)
    window.set_size_request(*size) if args.snapshot is not None else window.set_default_size(*size)
    from services.pi_services import link_monitor_gui as gui_font
    gui_font.apply_ui_font(window, Gtk)          # D-DIN like KITT LINK when the Pi has it; else unchanged
    paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
    window.add(paned)

    # ---- left: the controls ----
    left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    left.set_border_width(10)
    left_scroll = Gtk.ScrolledWindow()
    left_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    left_scroll.add(left)
    paned.pack1(left_scroll, True, False)

    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    if entry is not None and entry.picture is not None:
        try:
            head.pack_start(Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(str(entry.picture), 240, 64)),
                            False, False, 0)
        except GLib.Error:
            pass
    title = Gtk.Label(xalign=0)
    title.set_markup(_span(f"{args.loco}", None, True, "xx-large")
                     + (_span(f"  {entry.model}", DIM, False, "large") if entry and entry.model else ""))
    head.pack_start(title, False, False, 0)
    left.pack_start(head, False, False, 0)
    status = Gtk.Label(xalign=0)
    status.set_line_wrap(True)
    left.pack_start(status, False, False, 0)

    banner = Gtk.Label(xalign=0)
    banner.set_line_wrap(True)
    banner.set_markup(_span(" DRY RUN ", "#000000", True, background="#FFD54F") + "  "
                      + _span("Nothing is sent to the CSB1. What would be sent is listed at the bottom and logged. "
                              "Arming the throttle is a separate, reviewed change.", AMBER))
    left.pack_start(banner, False, False, 0)
    halt_label = Gtk.Label(xalign=0)               # a detection no train accounts for: shown while halted
    halt_label.set_line_wrap(True)
    halt_label.set_no_show_all(True)
    left.pack_start(halt_label, False, False, 4)
    yield_label = Gtk.Label(xalign=0)              # right of way: shown only while this loco gives way
    yield_label.set_line_wrap(True)
    yield_label.set_no_show_all(True)
    left.pack_start(yield_label, False, False, 4)

    def section(text: str) -> None:
        label = Gtk.Label(xalign=0)
        label.set_markup(_span(text, None, True))
        left.pack_start(label, False, False, 4)

    section("MODE")
    mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
    mode_buttons: Dict[str, Gtk.ToggleButton] = {}
    mode_notes: Dict[str, Gtk.Label] = {}
    for mode in tm.MODES:
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        button = Gtk.ToggleButton(label=mode.upper())
        column.pack_start(button, False, False, 0)
        note = Gtk.Label(xalign=0, yalign=0)
        note.set_line_wrap(True)
        note.set_max_width_chars(28)
        column.pack_start(note, False, False, 0)
        mode_row.pack_start(column, True, True, 0)
        mode_buttons[mode], mode_notes[mode] = button, note
    left.pack_start(mode_row, False, False, 0)
    unlock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    password = Gtk.Entry(visibility=False, placeholder_text="Pi login password")
    confirm = Gtk.Entry(placeholder_text=f"type {tm.CONFIRM_WORD}")
    unlock = Gtk.Button(label="Unlock")
    for widget in (password, confirm, unlock):
        unlock_row.pack_start(widget, False, False, 0)
    hand_back = Gtk.Button(label="Hand back / leave mode")
    unlock_row.pack_end(hand_back, False, False, 0)
    left.pack_start(unlock_row, False, False, 0)
    message = Gtk.Label(xalign=0)
    message.set_line_wrap(True)
    left.pack_start(message, False, False, 0)

    section("SPEED")
    speed = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, tm.MAX_SPEED, 1)
    speed.set_value(0)
    speed.set_digits(0)
    left.pack_start(speed, False, False, 0)
    drive_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    fwd = Gtk.RadioButton.new_with_label(None, "Forward")
    rev = Gtk.RadioButton.new_with_label_from_widget(fwd, "Reverse")
    stop_button = Gtk.Button(label="STOP")
    for widget in (fwd, rev, stop_button):
        drive_row.pack_start(widget, False, False, 0)
    left.pack_start(drive_row, False, False, 0)
    speed_note = Gtk.Label(xalign=0)
    speed_note.set_line_wrap(True)
    left.pack_start(speed_note, False, False, 0)

    section("SOUND AND FUNCTIONS")
    fn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    names = FUNCTION_NAMES.get(args.loco, {})
    fn_buttons: Dict[int, Gtk.ToggleButton] = {}
    for fn in DEFAULT_FUNCTIONS:
        button = Gtk.ToggleButton(label=f"F{fn} {names[fn]}" if fn in names else f"F{fn}")
        fn_row.pack_start(button, False, False, 0)
        fn_buttons[fn] = button
    left.pack_start(fn_row, False, False, 0)

    section("TURNOUTS")
    turnout_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    turnout_buttons: List[Gtk.Button] = []
    turnout_names = list(state.layout.diagram.turnouts) if state.layout is not None else []
    for name in turnout_names:
        for thrown in (False, True):
            button = Gtk.Button(label=f"{name} {'throw' if thrown else 'close'}")
            button.connect("clicked", lambda _b, n=name, t=thrown: act(*session.turnout(n, t)))
            turnout_row.pack_start(button, False, False, 0)
            turnout_buttons.append(button)
    left.pack_start(turnout_row, False, False, 0)
    interlock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    interlock = Gtk.CheckButton(label="Turnout interlock on")
    interlock.set_active(True)
    interlock_row.pack_start(interlock, False, False, 0)
    interlock_note = Gtk.Label(xalign=0)
    interlock_row.pack_start(interlock_note, False, False, 0)
    left.pack_start(interlock_row, False, False, 0)
    row_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)   # shown only in debug
    row_switch = Gtk.CheckButton(label="Right-of-way rules")
    row_switch.set_active(True)
    row_row.pack_start(row_switch, False, False, 0)
    row_note = Gtk.Label(xalign=0)
    row_note.set_markup(_span("debug only. Off: the locos driven here never give way, but still never enter "
                              "a block that is not clear", DIM))
    row_row.pack_start(row_note, False, False, 0)
    row_row.set_no_show_all(True)
    row_switch.show()
    row_note.show()
    left.pack_start(row_row, False, False, 0)

    section("DEBUG")
    halt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)   # shown only in debug while halted
    halt_confirm = Gtk.Entry(placeholder_text=f"type {tm.CONFIRM_WORD}")
    halt_button = Gtk.Button(label="Override HALT for the locos driven here")
    halt_row.pack_start(halt_confirm, False, False, 0)
    halt_row.pack_start(halt_button, False, False, 0)
    halt_row.set_no_show_all(True)
    halt_confirm.show()
    halt_button.show()
    left.pack_start(halt_row, False, False, 0)
    release_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)   # debug only, beer train on an order
    release_note = Gtk.Label(xalign=0)
    release_note.set_line_wrap(True)
    release_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    release_confirm = Gtk.Entry(placeholder_text=f"type {tm.CONFIRM_WORD}")
    release_button = Gtk.Button(label="Release train from its order")
    release_row.pack_start(release_confirm, False, False, 0)
    release_row.pack_start(release_button, False, False, 0)
    release_box.pack_start(release_note, False, False, 0)
    release_box.pack_start(release_row, False, False, 0)
    release_box.set_no_show_all(True)
    for widget in (release_note, release_row, release_confirm, release_button):
        widget.show()
    left.pack_start(release_box, False, False, 0)
    raw_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    raw = Gtk.Entry(placeholder_text="raw DCC-EX command, e.g. <s>")
    raw.get_style_context().add_class("kitt-mono")      # terminal-type: keeps monospace under D-DIN
    raw.set_width_chars(28)
    raw_confirm = Gtk.Entry(placeholder_text=f"{tm.CONFIRM_WORD} if asked")
    raw_send = Gtk.Button(label="Send")
    for widget in (raw, raw_confirm, raw_send):
        raw_row.pack_start(widget, False, False, 0)
    left.pack_start(raw_row, False, False, 0)
    raw_verdict = Gtk.Label(xalign=0)
    raw_verdict.set_line_wrap(True)
    left.pack_start(raw_verdict, False, False, 0)
    add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    add_combo = Gtk.ComboBoxText()
    add_button = Gtk.Button(label="Also drive this loco")
    add_row.pack_start(add_combo, False, False, 0)
    add_row.pack_start(add_button, False, False, 0)
    left.pack_start(add_row, False, False, 0)
    extra_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    left.pack_start(extra_box, False, False, 0)
    extra_scales: Dict[int, Gtk.Scale] = {}

    warning_label = Gtk.Label(xalign=0)
    warning_label.set_line_wrap(True)
    left.pack_start(warning_label, False, False, 6)

    estop = Gtk.Button()
    estop_label = Gtk.Label()
    estop_label.set_markup(_span("EMERGENCY STOP", "#FFFFFF", True, "x-large"))
    estop.add(estop_label)
    estop_css = Gtk.CssProvider()
    estop_css.load_from_data(b"button { background: #C62828; background-image: none; padding: 12px; }")
    estop.get_style_context().add_provider(estop_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    left.pack_start(estop, False, False, 4)
    stop_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    stop_note = Gtk.Label(xalign=0)
    stop_note.set_line_wrap(True)
    stop_typed = Gtk.Entry(placeholder_text="ON")
    stop_typed.set_width_chars(5)
    stop_clear = Gtk.Button(label="Clear stop")
    stop_box.pack_start(stop_note, True, True, 0)
    stop_box.pack_start(stop_typed, False, False, 0)
    stop_box.pack_start(stop_clear, False, False, 0)
    stop_box.set_no_show_all(True)
    for widget in (stop_note, stop_typed, stop_clear):
        widget.show()
    left.pack_start(stop_box, False, False, 0)

    section("WOULD SEND (dry run)")
    sent_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
    sent_scroll = Gtk.ScrolledWindow()
    sent_scroll.set_size_request(-1, 140)
    sent_scroll.add(sent_view)
    left.pack_start(sent_scroll, True, True, 0)

    # ---- right: the layout ----
    right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    right.set_border_width(8)
    plan_title = Gtk.Label(xalign=0)
    plan_title.set_markup(_span("LAYOUT", None, True) + "  " + _span("live from KITT LINK's log", DIM))
    right.pack_start(plan_title, False, False, 0)
    plan_image = Gtk.Image()
    plan_box = Gtk.ScrolledWindow()
    plan_box.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
    plan_box.add(plan_image)
    right.pack_start(plan_box, True, True, 0)
    plan_note = Gtk.Label(xalign=0)
    plan_note.set_line_wrap(True)
    right.pack_start(plan_note, False, False, 0)
    paned.pack2(right, True, False)
    paned.set_position(size[0] // 2)

    ui = {"busy": False, "updating": False, "plan": ("", (0, 0))}

    def act(ok: bool, text: str) -> None:
        message.set_markup(_span(text, GREEN if ok else RED, not ok))
        refresh()

    def render_plan() -> None:
        if state.layout is None or not plan_text:
            plan_note.set_markup(_span(state.layout_error or "no plan", AMBER))
            return
        from services.pi_services import link_admin as lad_font
        from services.pi_services import link_monitor_gui as gui

        now = time.time()
        focus, note = gui.loco_focus(state, session.roster, args.loco, now)
        svg = lp.styled_svg(plan_text, state.layout, focus, gui.loco_marks(state, session.roster, now, args.loco),
                            lo.plan_marks(session.occupancy))
        if gui.UI_FONT_ACTIVE[0]:
            svg = lad_font.svg_with_font(svg)
        alloc = plan_box.get_allocation()
        key = (svg, (alloc.width, alloc.height))
        if key != ui["plan"] and alloc.width > 10 and alloc.height > 10:
            ui["plan"] = key
            loader = GdkPixbuf.PixbufLoader.new_with_type("svg")

            def prepared(_loader, w, h):
                scale = min((alloc.width - 2) / max(w, 1), (alloc.height - 2) / max(h, 1))
                _loader.set_size(max(1, int(w * scale)), max(1, int(h * scale)))

            loader.connect("size-prepared", prepared)
            try:
                loader.write(svg.encode("utf-8"))
                loader.close()
                plan_image.set_from_pixbuf(loader.get_pixbuf())
            except GLib.Error:
                pass
        plan_note.set_markup(_span(note, "#8E24AA") if note else "")

    def refresh() -> None:
        ui["updating"] = True
        now = time.time()
        seen = session.seen(args.loco)
        speed_text, direction = llo.speed_text(seen)
        auto = session.automation(args.loco)
        where = session.location(args.loco)
        place = state.layout.diagram.blocks[where.block].title if where.block and state.layout else "location unknown"
        status.set_markup(_span(f"CSB1 says: {direction} {speed_text}", None, True) + "   "
                          + _span(place, "#8E24AA") + "   "
                          + (_span(f"on {auto.name} (automation)", "#0B6E99", True) if auto else _span("no automation", DIM))
                          + ("   " + _span(f"mode: {session.mode}", GREEN, True) if session.mode
                             else "   " + _span("no mode chosen: controls locked", AMBER)))
        for option in session.options():
            button, note = mode_buttons[option.mode], mode_notes[option.mode]
            button.set_sensitive(option.available and not ui["busy"])
            button.set_active(session.mode == option.mode)
            if option.mode == tm.DEBUG:
                needs = " · no password: type CONFIRM" if option.available else ""
            else:
                needs = (" · password" if option.password else " · no password") + (" + CONFIRM" if option.confirm else "")
            note.set_markup(_span(option.reason + needs, None if option.available else DIM))
        able = session.abilities()
        halted = session.halt()
        if halted:
            halt_label.set_markup(_span(f" {halted} ", "#FFFFFF", True, "large", background=RED))
            halt_label.show()
        else:
            halt_label.hide()
        halt_row.set_visible(bool(halted) and able.raw and not halted.endswith(HALT_OVERRIDDEN))
        yielding = session.yielding(args.loco)
        if yielding:
            yield_label.set_markup(_span(f" {yielding} ", "#FFFFFF", True, "x-large", background=RED))
            yield_label.show()
        else:
            yield_label.hide()
        row_row.set_visible(able.row_switch)
        order = session.beer_order() if session.mode == tm.DEBUG else None
        release_box.set_visible(order is not None)
        if order is not None:
            release_note.set_markup(_span(f"{args.loco} is on order {order.id} for {order.name} ({order.state}). ",
                                          AMBER, True) + _span(bo.RELEASE_WARNING, AMBER))
        row_switch.set_active(session.row_rules_on)
        # The speed control stays usable while yielding: slowing down is never refused, and the session
        # refuses any move the right-of-way plan forbids. It and the direction show what was last accepted.
        speed.set_sensitive(able.speed)
        wanted_speed, wanted_forward = session.wanted.get(args.loco, (0, True))
        if not able.direction and session.travel_forward(args.loco) is not None:
            wanted_forward = bool(session.travel_forward(args.loco))     # semi-auto: the loco's own direction
        if int(speed.get_value()) != wanted_speed:
            speed.set_value(wanted_speed)
        (fwd if wanted_forward else rev).set_active(True)
        fwd.set_sensitive(able.direction)
        rev.set_sensitive(able.direction)
        stop_button.set_sensitive(True)
        for button in fn_buttons.values():
            button.set_sensitive(able.functions)
        for button in turnout_buttons:
            button.set_sensitive(able.turnouts)
        interlock.set_sensitive(able.interlock_switch or (able.turnouts and not session.interlock_on))
        interlock.set_active(session.interlock_on)
        interlock_note.set_markup(_span("password again to switch off" if able.interlock_switch else
                                        "off in debug" if session.mode == tm.DEBUG else "", DIM))
        for widget in (raw, raw_confirm, raw_send):
            widget.set_sensitive(able.raw)
        stop_box.set_visible(bool(session.stop_latch))
        if session.stop_latch:
            stop_note.set_markup(_span(f"Track power stays off: {session.stop_latch}. Check the layout, then type ON.",
                                       AMBER))
        add_combo.set_sensitive(able.several_locos)
        add_button.set_sensitive(able.several_locos)
        speed_note.set_markup(_span(able.speed_note, AMBER) if able.speed_note else "")
        active = [s.cab for s in state.locos.active(now) if s.cab != args.loco and s.cab not in session.extra]
        if [r[0] for r in add_combo.get_model()] != [str(c) for c in active]:
            add_combo.remove_all()
            for cab in active:
                add_combo.append_text(str(cab))
        for cab in session.extra:
            if cab not in extra_scales:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                label = Gtk.Label(label=f"{cab}")
                scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, tm.MAX_SPEED, 1)
                scale.connect("value-changed", lambda s, c=cab: None if ui["updating"]
                              else act(*session.set_speed(c, int(s.get_value()))))
                row.pack_start(label, False, False, 0)
                row.pack_start(scale, True, True, 0)
                extra_box.pack_start(row, False, False, 0)
                row.show_all()
                extra_scales[cab] = scale
        for cab in list(extra_scales):
            if cab not in session.extra:
                extra_scales.pop(cab).get_parent().destroy()
        warns = session.warnings()
        warning_label.set_markup("\n".join(_span("⚠ " + w, RED, True) for w in warns))
        buf = sent_view.get_buffer()
        buf.set_text("\n".join(f"{time.strftime('%H:%M:%S', time.localtime(ts))}  {cmd:<22} {what}"
                               for ts, cmd, what in session.sent[-200:]))
        render_plan()
        ui["updating"] = False

    def unlock_clicked(_b) -> None:
        wanted = next((m for m, b in mode_buttons.items() if b.get_active() and m != session.mode), None)
        if wanted is None:
            act(False, "Pick a mode first.")
            return
        secret, word = password.get_text(), confirm.get_text()
        password.set_text("")
        ui["busy"] = True
        message.set_markup(_span("Checking…", DIM))

        def work():                               # PAM pauses about 3 s after a wrong password
            ok, text = session.choose(wanted, secret, word)
            GLib.idle_add(lambda: (ui.update(busy=False), act(ok, text), False)[2])

        threading.Thread(target=work, daemon=True).start()

    def mode_toggled(button, mode: str) -> None:
        if ui["updating"] or not button.get_active():
            return
        option = next(o for o in session.options() if o.mode == mode)
        if not option.password and not option.confirm:
            act(*session.choose(mode))
        elif not option.password:                 # throttle debug: admin mode already proven, CONFIRM only
            for other, b in mode_buttons.items():
                if other != mode:
                    ui["updating"] = True
                    b.set_active(False)
                    ui["updating"] = False
            message.set_markup(_span(f"{mode}: type {tm.CONFIRM_WORD}, then Unlock (no password: KITT LINK's "
                                     "admin mode covers it).", AMBER))
            confirm.grab_focus()
        else:
            for other, b in mode_buttons.items():
                if other != mode:
                    ui["updating"] = True
                    b.set_active(False)
                    ui["updating"] = False
            message.set_markup(_span(f"{mode}: enter the Pi login password"
                                     + (f" and type {tm.CONFIRM_WORD}" if option.confirm else "")
                                     + ", then Unlock.", AMBER))
            password.grab_focus()

    for mode, button in mode_buttons.items():
        button.connect("toggled", mode_toggled, mode)
    unlock.connect("clicked", unlock_clicked)
    password.connect("activate", unlock_clicked)
    confirm.connect("activate", unlock_clicked)
    hand_back.connect("clicked", lambda _b: act(True, session.leave()))
    # Without direction control (semi-auto) no direction is passed: the loco keeps its own.
    speed.connect("value-changed", lambda s: None if ui["updating"]
                  else act(*session.set_speed(args.loco, int(s.get_value()),
                                              fwd.get_active() if session.abilities().direction else None)))
    fwd.connect("toggled", lambda b: None if ui["updating"] or not b.get_active()
                else act(*session.set_speed(args.loco, int(speed.get_value()), True)))
    rev.connect("toggled", lambda b: None if ui["updating"] or not b.get_active()
                else act(*session.set_speed(args.loco, int(speed.get_value()), False)))

    def stop_clicked(_b) -> None:
        ui["updating"] = True
        speed.set_value(0)
        ui["updating"] = False
        act(*session.stop(args.loco))

    stop_button.connect("clicked", stop_clicked)
    for fn, button in fn_buttons.items():
        button.connect("toggled", lambda b, f=fn: None if ui["updating"]
                       else act(*session.function(args.loco, f, b.get_active())))

    def interlock_toggled(button) -> None:
        if ui["updating"]:
            return
        act(*session.set_interlock(button.get_active(), password.get_text()))
        password.set_text("")

    interlock.connect("toggled", interlock_toggled)
    row_switch.connect("toggled", lambda b: None if ui["updating"] else act(*session.set_row_rules(b.get_active())))

    def raw_clicked(_b) -> None:
        ok, text = session.raw(raw.get_text(), raw_confirm.get_text())
        raw_confirm.set_text("")
        tier, why = tm.classify_raw(raw.get_text())
        raw_verdict.set_markup(_span(f"{tier}: {why}", {tm.ALLOWED: GREEN, tm.CONFIRM: AMBER, tm.BLOCKED: RED}[tier]))
        act(ok, text)

    raw_send.connect("clicked", raw_clicked)

    def halt_clicked(_b) -> None:
        ok, text = session.override_halt(halt_confirm.get_text())
        halt_confirm.set_text("")
        act(ok, text)

    halt_button.connect("clicked", halt_clicked)

    def release_clicked(_b) -> None:
        ok, text = session.release_from_order(release_confirm.get_text())
        release_confirm.set_text("")
        act(ok, text)

    release_button.connect("clicked", release_clicked)
    raw.connect("changed", lambda e: raw_verdict.set_markup(
        _span("{}: {}".format(*tm.classify_raw(e.get_text())), DIM) if e.get_text().strip() else ""))
    add_button.connect("clicked", lambda _b: act(*session.add_loco(int(add_combo.get_active_text())))
                       if add_combo.get_active_text() else act(False, "Pick a loco to add."))

    def estop_clicked(_b) -> None:
        ui["updating"] = True
        speed.set_value(0)
        for scale in extra_scales.values():
            scale.set_value(0)
        ui["updating"] = False
        act(*session.estop())

    estop.connect("clicked", estop_clicked)

    def stop_clear_clicked(_b) -> None:
        ok, text = session.clear_stop(stop_typed.get_text())
        stop_typed.set_text("")
        act(ok, text)

    stop_clear.connect("clicked", stop_clear_clicked)
    if zones_problem:
        message.set_markup(_span(zones_problem, AMBER))

    timing = {"start": time.monotonic()}
    result = {"code": 0, "done": False}

    def finish() -> None:
        if result["done"]:
            return
        result["done"] = True
        refresh()
        if args.snapshot is not None:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            render_plan()
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            pixbuf = window.get_pixbuf()
            if pixbuf is None:
                result["code"] = 1
            else:
                pixbuf.savev(str(args.snapshot), "png", [], [])
        Gtk.main_quit()

    def tick() -> bool:
        events = tail.drain()
        for event in events:
            state.ingest(event)
        session.reload_roster()           # priorities changed in KITT LINK apply to the next decision
        session.set_occupancy(*lo.read_report(args.data_dir, time.time()))
        note = session.tick()
        if note:
            act(False, note)
        else:
            refresh()
        if args.duration is not None and time.monotonic() - timing["start"] >= args.duration:
            finish()
            return False
        return True

    window.connect("destroy", lambda *_: finish())
    for sig_number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig_number, lambda *_: (finish(), False)[1])
    GLib.timeout_add(TICK_MS, tick)
    window.show_all()
    refresh()
    try:
        Gtk.main()
    finally:
        tail.close()
    return result["code"]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="KITT Throttle window (DRY RUN: sends nothing).")
    p.add_argument("--loco", type=int, required=True, help="DCC address of the loco to drive")
    p.add_argument("--log", type=pathlib.Path, default=lm.DEFAULT_LOG, help="KITT LINK's live JSONL log")
    p.add_argument("--layout", type=pathlib.Path, default=lay.DEFAULT_LAYOUT, help="layout folder")
    p.add_argument("--data-dir", type=pathlib.Path, default=AUDIT.parent,
                   help="KITT LINK's data folder: its occupancy report and HALT (default services/data)")
    p.add_argument("--duration", type=float, help=argparse.SUPPRESS)
    p.add_argument("--snapshot", type=pathlib.Path, help=argparse.SUPPRESS)
    return p


def main(argv=None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
