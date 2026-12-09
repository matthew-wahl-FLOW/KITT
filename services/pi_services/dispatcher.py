"""Dispatcher: request state machine, validation rules, transport protocol, DryRunTransport.

Nothing in this module opens a device or a socket. The transport is injected. The default
transport is DryRunTransport, which writes nothing to hardware and accepts only allowlisted
commands. Live mode needs a sign-off string in the map, an armed SerialTransport and a store
object, and it starts HALTED(startup). Dry-run needs DryRunTransport.

Validation order: P1-P7 (permanent), expiry (permanent), then T1-T7 (transient). Only the
oldest requested row is validated on each step, against one snapshot taken after that step's
port read and timers. One active slot is shared by all targets. The send-time re-check reads
the port again and checks link, slot, halt, power and the T5 sensor states just before the
START write.

Design record: docs/dispatch-design.md. In-memory only for now: no SQLite store yet.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import collections
import enum
import logging
import time
from dataclasses import dataclass, replace
from typing import Callable, Deque, Dict, FrozenSet, Iterable, List, Mapping, Optional, Protocol, Tuple

from services.pi_services import dccex_serial as dcc
from services.pi_services import dispatch_map as dm
from services.pi_services.dccex_serial import (
    ACTIVE,
    INACTIVE,
    CommandRefused,
    LinkDown,
    TransportError,
    TransportNotArmed,
)

__all__ = [
    "CommandRefused", "LinkDown", "TransportError", "TransportNotArmed",
    "CommandTransport", "DryRunTransport", "Dispatcher", "DispatchError",
    "DispatchRequest", "DispatchSnapshot", "RequestState", "Refusal", "evaluate",
    "reconcile_after_restart", "check_transition", "IllegalTransition",
]

# TODO values below have no source document. The owner must confirm them (design open questions 5 and 7).
HANDSHAKE_QUIET_S = 2.0   # quiet window that ends the <S> and <Q> lists on a live link
MALFORMED_LIMIT = 5       # consecutive unrecognised lines before HALTED(framing_errors)

HALT_STARTUP = "startup"
HALT_LINK_DOWN = "link_down"
HALT_HEARTBEAT_STALE = "heartbeat_stale"
HALT_UNKNOWN_OUTCOME = "unknown_outcome"
HALT_UNCONFIRMED = "unconfirmed"
HALT_LINK_LOST = "link_lost"
HALT_EX_RAIL_ERROR = "ex_rail_error_reply"
HALT_SENSOR_UNCERTAIN = "sensor_uncertain"
HALT_FRAMING = "framing_errors"
HALT_COMMAND_REFUSED = "command_refused"
HALT_UNKNOWN_AFTER_RESTART = "unknown_after_restart"
HALT_TRACK_POWER_OFF = "track_power_off"


class DispatchError(Exception):
    """An operator or intake action was refused. Nothing was sent."""


class IllegalTransition(DispatchError):
    """A request state change that the transition table does not allow."""


class RequestState(enum.Enum):
    REQUESTED = "requested"
    VALIDATED = "validated"
    SENT = "sent"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    CANCELLED = "cancelled"


_R, _V, _S = RequestState.REQUESTED, RequestState.VALIDATED, RequestState.SENT
TRANSITIONS: Mapping[RequestState, FrozenSet[RequestState]] = {
    _R: frozenset({_R, _V, RequestState.FAILED, RequestState.CANCELLED}),
    _V: frozenset({_R, _S, RequestState.FAILED}),
    _S: frozenset({RequestState.CONFIRMED, RequestState.FAILED}),
    RequestState.CONFIRMED: frozenset(),
    RequestState.FAILED: frozenset(),
    RequestState.CANCELLED: frozenset(),
}


def check_transition(src: RequestState, dst: RequestState) -> None:
    if dst not in TRANSITIONS[src]:
        raise IllegalTransition(f"illegal transition {src.value} -> {dst.value}")


@dataclass
class DispatchRequest:
    request_id: int
    target: str
    requested_by: str
    order_id: Optional[int]
    created: float
    state: RequestState = RequestState.REQUESTED
    reason: Optional[str] = None
    sent_at: Optional[float] = None
    confirmed_by: Optional[str] = None


@dataclass(frozen=True)
class DispatchEvent:
    wall: float
    request_id: Optional[int]
    from_state: str
    to_state: str
    reason: str
    safety: bool


@dataclass(frozen=True)
class Refusal:
    code: str
    permanent: bool


@dataclass(frozen=True)
class DispatchSnapshot:
    """Link, sensor, power and halt state taken once per loop iteration."""
    now: float
    live: bool
    halt: Optional[str]
    link: str                      # "UP", "STALE" or "DOWN"
    handshake_done: bool
    power: Optional[str]           # "ON", "OFF" or None when not yet observed
    sensors: Mapping[int, str]     # VPIN -> ACTIVE or INACTIVE. A missing VPIN is UNKNOWN.
    declared: FrozenSet[int]       # VPINs listed in the <S> handshake
    active_holder: Optional[int]
    claimed_blocks: FrozenSet[str]
    ttl_s: float


class CommandTransport(Protocol):
    """What the dispatcher needs from a link. SerialTransport and DryRunTransport implement it."""

    def send_command(self, command: str) -> None: ...

    def read_line(self, timeout: float) -> Optional[str]: ...

    def close(self) -> None: ...


class DryRunTransport:
    """Default transport. Never opens a device. Logs writes and queues simulated replies.

    <Q> queues <p1> while the simulated power is ON, so that dry-run can pass the power rule, unless drop_replies is
    set. An injected <p0> turns the simulated power OFF, and it stays OFF until an injected <p1>. A probe never turns
    it ON, because the real CSB1 does not answer a sensor query with a power reply.
    fail_next_send can simulate a failed write: "link_down" or "partial".
    """

    def __init__(self, logger: Optional[logging.Logger] = None, drop_replies: bool = False) -> None:
        self._log = logger or logging.getLogger("kitt.dispatcher.dry_run")
        self._drop = drop_replies
        self._queue: Deque[str] = collections.deque()
        self.sent: List[str] = []
        self.link_up = True
        self.fail_next_send: Optional[str] = None
        self.power_on = True  # simulated track power, changed only by injected <p0> and <p1>

    def send_command(self, command: str) -> None:
        dcc.check_allowed(command)  # CommandRefused: nothing written
        if not self.link_up:
            raise LinkDown("dry-run link is down")
        if self.fail_next_send is not None:
            kind, self.fail_next_send = self.fail_next_send, None
            if kind == "link_down":
                raise LinkDown("simulated link loss before write")
            raise TransportError("simulated partial write")
        self._log.info("DRY RUN TX %s", command)
        self.sent.append(command)
        if command == dcc.format_query() and not self._drop and self.power_on:
            self._queue.append("<p1>")

    def read_line(self, timeout: float) -> Optional[str]:
        if not self.link_up:
            raise LinkDown("dry-run link is down")
        return self._queue.popleft() if self._queue else None

    def inject(self, reply: str) -> None:
        """Queue a simulated reply, for example '<Q 41>' in a test. <p0> and <p1> also set the simulated power."""
        if reply in ("<p0>", "<p1>"):
            self.power_on = reply == "<p1>"
        self._queue.append(reply)

    def close(self) -> None:
        self._queue.clear()


def _perm(code: str) -> Refusal:
    return Refusal(code, True)


def _trans(code: str) -> Refusal:
    return Refusal(code, False)


def evaluate(req: DispatchRequest, dmap: dm.DispatchMap, snap: DispatchSnapshot) -> Optional[Refusal]:
    """Return the first refusal for a request, or None if it may be sent. Pure function."""
    # P1: malformed request fields.
    if not isinstance(req.target, str) or not req.target.strip():
        return _perm("refused:malformed")
    if not isinstance(req.requested_by, str) or req.requested_by.strip() in ("", "unknown"):
        return _perm("refused:malformed")
    if req.order_id is not None and (isinstance(req.order_id, bool) or not isinstance(req.order_id, int)):
        return _perm("refused:malformed")
    target = dmap.targets.get(req.target)
    if target is None:  # P2: unknown target. Never guessed.
        return _perm("refused:unknown_target")
    if not target.enabled:  # P3
        return _perm("refused:target_disabled")
    if target.ex_kind == "automation" and not dmap.site.automation_start_verified:  # P4
        return _perm("refused:automation_unverified")
    if snap.live and snap.handshake_done and target.confirm == "sensor":  # P5
        if dmap.sensors[target.confirm_sensor].vpin not in snap.declared:
            return _perm("refused:sensor_undeclared")
    if snap.live:  # P6
        for block_name in target.blocks:
            if dmap.blocks[block_name].occupancy_sensor is None:
                return _perm("refused:no_occupancy_sensor")
    if target.ex_kind == "route" and target.ex_id in dm.INTERLOCK_ROUTE_IDS:  # P7
        return _perm("refused:interlock_route_direct")
    if snap.now - req.created > snap.ttl_s:  # expiry, permanent
        return _perm("expired")

    # T1-T7: transient. The request stays queued.
    if snap.halt is not None:  # T1
        return _trans("refused:halted")
    if snap.link == "DOWN":  # T2
        return _trans("refused:link_down")
    if snap.link == "STALE":
        return _trans("refused:heartbeat_stale")
    if snap.live and not snap.handshake_done:  # T3
        return _trans("refused:handshake_pending")
    if snap.active_holder is not None:  # T4
        return _trans("refused:dispatch_active")
    tracked: List[int] = [
        dmap.blocks[name].occupancy_sensor
        for name in target.blocks
        if dmap.blocks[name].occupancy_sensor is not None
    ]
    if target.confirm == "sensor":
        tracked.append(dmap.sensors[target.confirm_sensor].vpin)
    for vpin in tracked:  # T5: UNKNOWN is refused, never treated as clear
        state = snap.sensors.get(vpin)
        if state == ACTIVE:
            return _trans("refused:block_occupied")
        if state != INACTIVE:
            return _trans("refused:sensor_state_unknown")
    if snap.live and snap.power != "ON":  # T6
        return _trans("refused:track_power_not_on")
    if snap.claimed_blocks.intersection(target.blocks):  # T7
        return _trans("refused:block_claimed")
    return None


def reconcile_after_restart(rows: Iterable[DispatchRequest]) -> Tuple[List[DispatchRequest], Optional[str]]:
    """Rows left in validated or sent by a previous process fail as unknown. Returns the halt reason."""
    out: List[DispatchRequest] = []
    halt: Optional[str] = None
    for row in rows:
        if row.state in (_V, _S):
            row = replace(row, state=RequestState.FAILED, reason="unknown_after_restart")
            halt = HALT_UNKNOWN_AFTER_RESTART
        out.append(row)
    return out, halt


def _check_transport(transport: object, live: bool) -> None:
    """Live mode needs an armed SerialTransport. Dry-run needs a DryRunTransport. Every other pairing is refused."""
    if isinstance(transport, dcc.SupervisedSerialTransport):
        raise DispatchError("a supervised transport is for the supervised lap only; the dispatcher refuses it")
    if live:
        if isinstance(transport, dcc.SerialTransport) and transport.armed:
            return
        raise DispatchError("live mode needs an armed SerialTransport; DryRunTransport and unarmed transports are refused")
    if not isinstance(transport, DryRunTransport):
        raise DispatchError("dry-run mode needs DryRunTransport; a serial transport is refused unless live mode is set")


class Dispatcher:
    """One loop of the dispatch state machine. Call step() on each tick. Not thread-safe."""

    def __init__(
        self,
        dmap: dm.DispatchMap,
        transport: CommandTransport,
        *,
        live: bool = False,
        store: Optional[object] = None,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        if live and not dmap.site.live_signoff:
            raise DispatchError("live mode needs [site].live_signoff in the map")
        _check_transport(transport, live)
        if live and store is None:
            raise DispatchError(
                "live mode needs a persistence store, and persistence is not built yet; no store was supplied"
            )
        self._map = dmap
        self._t = transport
        self._live = live
        self._store = store  # placeholder: nothing reads or writes it yet
        self._clock = clock
        self._wall = wall
        self._log = logger or logging.getLogger("kitt.dispatcher")
        self._requests: Dict[int, DispatchRequest] = {}
        self._next_id = 1
        self._active: Optional[int] = None
        self._halt: Optional[str] = HALT_STARTUP if live else None
        self._link = "DOWN" if live else "UP"
        self._handshake_done = not live
        self._power: Optional[str] = None if live else "ON"
        self._sensors: Dict[int, str] = {}
        self._states_fresh = not live  # cache is trusted only after a complete state list on this link
        self._state_seen_at: Optional[float] = None
        self._declared: set = set()
        self._list_seen_at: Optional[float] = None
        self._power_seen = not live
        self._reply_since_link_up = not live
        self._last_valid = clock()
        self._last_probe: Optional[float] = None
        self._link_up_seen_at: Optional[float] = None  # last check that saw the link UP (see _track_link_pause)
        self._link_pause_from: Optional[float] = None  # start of the current link pause, or None
        self._link_pause_s = 0.0                       # link time not UP since the sent row was sent
        self._malformed = 0
        self._refusals: Dict[int, str] = {}
        self.events: List[DispatchEvent] = []

    # ---- intake and operator actions -------------------------------------------------

    def enqueue(self, target: str, requested_by: str, order_id: Optional[int] = None) -> int:
        """Store a request. Nothing is sent here. Refused at intake, with no row written."""
        if not isinstance(target, str) or target not in self._map.targets:
            raise DispatchError("refused:unknown_target")
        if not isinstance(requested_by, str) or requested_by.strip() in ("", "unknown"):
            raise DispatchError("refused:malformed requested_by")
        if order_id is not None and (isinstance(order_id, bool) or not isinstance(order_id, int)):
            raise DispatchError("refused:malformed order_id")
        target_def = self._map.targets[target]
        if target_def.ex_kind == "route" and target_def.ex_id in dm.INTERLOCK_ROUTE_IDS:
            raise DispatchError("refused:interlock_route_direct")
        request_id = self._next_id
        self._next_id += 1
        row = DispatchRequest(request_id, target, requested_by.strip(), order_id, self._clock())
        self._requests[request_id] = row
        self._record(request_id, "new", "requested", "enqueued", safety=False)
        return request_id

    def get(self, request_id: int) -> DispatchRequest:
        return replace(self._row(request_id))

    def cancel(self, request_id: int) -> None:
        row = self._row(request_id)
        if row.state is not _R:
            raise DispatchError("already sent; see docs/DEPLOYMENT_READINESS.md section 10 safe stop"
                                if row.state is _S else f"cannot cancel from {row.state.value}")
        self._transition(row, RequestState.CANCELLED, "cancelled by operator")

    def ack(self, request_id: int, operator: str) -> None:
        """Operator confirmation. Only for sent rows whose target has confirm = operator."""
        row = self._row(request_id)
        target = self._map.targets[row.target]
        if row.state is not _S or target.confirm != "operator":
            raise DispatchError("ack applies only to a sent operator-confirm request")
        if not isinstance(operator, str) or operator.strip() in ("", "unknown"):
            raise DispatchError("ack needs an operator name")
        row.confirmed_by = operator.strip()
        self._release(request_id)
        self._transition(row, RequestState.CONFIRMED, f"operator:{row.confirmed_by}")

    def resume(self) -> None:
        """Clear HALTED. Only after a handshake and a reply on the current link, and only while track power is known
        ON (a <p1> reply has been read and no <p0> has followed it). Never while power is OFF or unknown. Never automatic."""
        if self._halt is None:
            return
        if self._link != "UP" or not self._handshake_done or not self._reply_since_link_up:
            raise DispatchError("resume refused: link not UP, handshake incomplete, or no reply on this link")
        if self._power == "OFF":
            raise DispatchError("resume refused: track power is off; resume only after a <p1> reply is read")
        if self._power != "ON":
            raise DispatchError("resume refused: track power is not known to be ON; a <p1> reply must be read first")
        self._record(None, self._mode_name(), "running", f"resume (cleared {self._halt})", safety=True)
        self._halt = None

    # ---- the loop --------------------------------------------------------------------

    def step(self) -> None:
        now = self._clock()
        self._poll(now)
        self._probe(now)
        self._check_timers(now)
        snap = self._snapshot(now)  # taken after this step's reads and timers, so validation sees them
        self._dispatch_oldest(snap, now)  # T4 refuses while another row holds the slot

    def status(self) -> Dict[str, object]:
        return {
            "mode": self._mode_name(),
            "halt": self._halt,
            "link": self._link,
            "handshake_done": self._handshake_done,
            "power": self._power,
            "active": self._active,
        }

    # ---- internals: state ------------------------------------------------------------

    def _row(self, request_id: int) -> DispatchRequest:
        try:
            return self._requests[request_id]
        except KeyError:
            raise DispatchError(f"no request {request_id}") from None

    def _sent_row(self) -> Optional[DispatchRequest]:
        if self._active is None:
            return None
        row = self._requests[self._active]
        return row if row.state is _S else None

    def _mode_name(self) -> str:
        if self._halt is not None:
            return f"HALTED({self._halt})"
        return "DISPATCHING" if self._active is not None else "IDLE"

    def _tracked_vpins(self, row: DispatchRequest) -> List[int]:
        target = self._map.targets[row.target]
        vpins = [self._map.blocks[b].occupancy_sensor for b in target.blocks]
        vpins = [v for v in vpins if v is not None]
        if target.confirm == "sensor":
            vpins.append(self._map.sensors[target.confirm_sensor].vpin)
        return vpins

    def _snapshot(self, now: float) -> DispatchSnapshot:
        claimed: FrozenSet[str] = frozenset()
        if self._active is not None:
            claimed = frozenset(self._map.targets[self._requests[self._active].target].blocks)
        return DispatchSnapshot(
            now=now,
            live=self._live,
            halt=self._halt,
            link=self._link,
            handshake_done=self._handshake_done,
            power=self._power,
            sensors=self._known_sensors(),
            declared=frozenset(self._declared),
            active_holder=self._active,
            claimed_blocks=claimed,
            ttl_s=self._map.site.request_ttl_s,
        )

    # ---- internals: transitions and events --------------------------------------------

    def _record(self, request_id: Optional[int], frm: str, to: str, reason: str, safety: bool) -> None:
        self.events.append(DispatchEvent(self._wall(), request_id, frm, to, reason, safety))
        if safety:
            self._log.warning("dispatch %s: %s -> %s (%s)", request_id, frm, to, reason)

    def _transition(self, row: DispatchRequest, to: RequestState, reason: str, safety: bool = False) -> None:
        check_transition(row.state, to)
        frm = row.state.value
        row.state = to
        row.reason = reason
        self._record(row.request_id, frm, to.value, reason, safety)

    def _release(self, request_id: int) -> None:
        if self._active == request_id:
            self._active = None

    def _fail(self, row: DispatchRequest, reason: str, halt: Optional[str]) -> None:
        self._release(row.request_id)
        self._transition(row, RequestState.FAILED, reason, safety=True)
        if halt is not None:
            self._halt_with(halt)

    def _halt_with(self, reason: str) -> None:
        if self._halt is None:
            self._halt = reason
        self._record(None, self._mode_name(), f"HALTED({reason})", reason, safety=True)

    def _safety(self, reason: str) -> None:
        self._record(None, self._mode_name(), self._mode_name(), reason, safety=True)

    # ---- internals: link and replies ---------------------------------------------------

    def _clear_states(self) -> None:
        """Drop the sensor cache. Its states stay untrusted until a complete state list has arrived."""
        self._sensors.clear()
        self._states_fresh = False
        self._state_seen_at = None

    def _go_up(self, reason: str) -> None:
        """Return to UP from STALE or DOWN, or on handshake completion. The cache is cleared on every such return."""
        self._link = "UP"
        self._clear_states()
        self._safety(reason)

    def _note_sensor_line(self, now: float) -> None:
        """A sensor line while states are untrusted starts or extends the quiet window that ends the list."""
        if not self._states_fresh:
            self._state_seen_at = now

    def _known_sensors(self) -> Dict[int, str]:
        """The states validation may use. Empty until a complete state list has arrived on this link."""
        return dict(self._sensors) if self._states_fresh else {}

    def _on_link_down(self, reason: str) -> None:
        if self._link == "DOWN":
            return  # already down; the first change is the safety event
        self._link = "DOWN"
        self._reply_since_link_up = False
        self._clear_states()        # cache lost; untrusted until a complete state list
        self._power = "OFF" if self._power == "OFF" else None  # a known OFF stays: link loss does not show power is back
        if self._live:
            self._handshake_done = False
            self._list_seen_at = None
            self._power_seen = False
        self._safety(f"link DOWN: {reason}")
        # A SENT row is not failed and its slot is not released: the route may still be running. Nothing is written.
        row = self._sent_row()
        self._halt_with(HALT_LINK_LOST if row is not None else HALT_LINK_DOWN)

    def _valid(self, now: float) -> None:
        self._last_valid = now
        self._malformed = 0
        if self._link == "DOWN" and self._live and not self._handshake_done:
            return  # live: stays DOWN until the handshake completes
        self._reply_since_link_up = True
        if self._link != "UP" and (not self._live or self._handshake_done):
            self._go_up("link UP")

    def _poll(self, now: float) -> None:
        while True:
            try:
                reply = self._t.read_line(0.0)
            except TransportError as exc:
                self._on_link_down(str(exc))
                return
            if reply is None:
                return
            self._on_reply(reply, now)

    def _on_reply(self, reply: str, now: float) -> None:
        event = dcc.parse_sensor_event(reply)
        if event is not None:
            self._valid(now)
            self._note_sensor_line(now)
            vpin, state = event
            prev = self._sensors.get(vpin)
            self._sensors[vpin] = state
            row = self._sent_row()
            # Edges always update the cache above. They confirm only while there is no halt and power is known ON,
            # so a power state that is OFF or unknown (None) is not confirmed (fail closed).
            if (row is not None and self._halt is None and self._power == "ON"
                    and self._is_confirm_edge(row, vpin, prev, state)):
                self._confirm_sensor(row)
            return
        listed = dcc.parse_sensor_list(reply)
        if listed is not None:
            self._valid(now)
            self._declared.add(listed[1])
            self._list_seen_at = now
            return
        power = dcc.parse_power(reply)
        if power is not None:
            self._valid(now)
            self._power = power
            self._power_seen = True
            if power == "OFF" and self._sent_row() is not None:
                # A route may still be running in EX-RAIL. Keep the slot held and halt. Only resume() clears it.
                self._halt_with(HALT_TRACK_POWER_OFF)
            return
        if reply.startswith("<X"):
            self._valid(now)
            row = self._sent_row()
            if row is not None and self._power == "OFF":
                # A route may still be running: keep the row sent and the slot held. The halt is already set.
                self._safety(f"<X> reply while track power is OFF: request {row.request_id} stays sent, slot held")
            elif row is not None:
                self._fail(row, "ex_rail_error_reply", HALT_EX_RAIL_ERROR)
            else:
                self._halt_with(HALT_EX_RAIL_ERROR)
            return
        if reply.startswith(("<Q", "<q")):  # sensor-looking line that did not parse, such as "<Q 40 N/A>"
            self._sensor_uncertain(reply, now)
            return
        self._malformed += 1
        self._log.warning("unrecognised reply line: %r", reply)
        if self._malformed >= MALFORMED_LIMIT:
            self._halt_with(HALT_FRAMING)

    def _is_confirm_edge(self, row: DispatchRequest, vpin: int, prev: Optional[str], state: str) -> bool:
        target = self._map.targets[row.target]
        if target.confirm != "sensor":
            return False
        return vpin == self._map.sensors[target.confirm_sensor].vpin and prev == INACTIVE and state == ACTIVE

    def _confirm_sensor(self, row: DispatchRequest) -> None:
        self._release(row.request_id)
        target = self._map.targets[row.target]
        self._transition(row, RequestState.CONFIRMED, f"sensor:{target.confirm_sensor}")

    def _sensor_uncertain(self, reply: str, now: float) -> None:
        """An unparseable sensor line makes the VPIN it names UNKNOWN, in any dispatcher state.
        If no VPIN can be read, every cached state is UNKNOWN."""
        vpin = dcc.sensor_vpin_named(reply)
        if vpin is None:
            self._clear_states()
        else:
            self._sensors.pop(vpin, None)
        self._note_sensor_line(now)
        row = self._sent_row()
        if row is not None and self._tracked_vpins(row):
            if self._power == "OFF":
                # A route may still be running: keep the row sent and the slot held. The halt is already set.
                self._safety("unparsed sensor line while track power is OFF: "
                             f"request {row.request_id} stays sent, slot held")
            else:
                self._fail(row, "sensor_uncertain", HALT_SENSOR_UNCERTAIN)

    def _probe(self, now: float) -> None:
        interval = self._map.site.heartbeat_interval_s
        if self._last_probe is not None and now - self._last_probe < interval:
            return
        self._last_probe = now
        try:
            if self._live and not self._handshake_done:
                self._t.send_command(dcc.format_sensor_list())
            self._t.send_command(dcc.format_query())
        except LinkDown as exc:
            self._on_link_down(str(exc))
        except TransportError as exc:
            self._log.warning("probe not completed: %s", exc)  # <Q> and <S> are read-only

    def _track_link_pause(self, now: float) -> None:
        """Measure link pauses for the sensor-confirm clock. A pause starts at the last check that saw the link UP,
        because the loss came after that check, and ends at the first check that sees the link UP again. Both ends
        overstate the pause, which holds the slot longer. That is the fail-closed direction."""
        if self._link == "UP":
            if self._link_pause_from is not None:
                self._link_pause_s += now - self._link_pause_from
                self._link_pause_from = None
            self._link_up_seen_at = now
        elif self._link_pause_from is None:
            self._link_pause_from = self._link_up_seen_at if self._link_up_seen_at is not None else now

    def _check_timers(self, now: float) -> None:
        site = self._map.site
        if self._live and not self._handshake_done:
            if self._list_seen_at is not None and self._power_seen and now - self._list_seen_at >= HANDSHAKE_QUIET_S:
                self._handshake_done = True
                self._reply_since_link_up = True
                if self._link == "DOWN":
                    self._go_up("handshake complete; link UP")
        if self._link == "UP" and now - self._last_valid > site.heartbeat_stale_s:
            self._link = "STALE"
            self._clear_states()
            self._safety(f"no valid reply for more than {site.heartbeat_stale_s}s")
            # A SENT row keeps its slot, as on link DOWN. Without a SENT row the halt is heartbeat_stale.
            row = self._sent_row()
            self._halt_with(HALT_LINK_LOST if row is not None else HALT_HEARTBEAT_STALE)
        if (not self._states_fresh and self._link == "UP" and self._state_seen_at is not None
                and now - self._state_seen_at >= HANDSHAKE_QUIET_S):
            self._states_fresh = True  # the state list has gone quiet: its states may now be used
            self._record(None, self._mode_name(), self._mode_name(),
                         "state list complete; sensor states trusted", safety=False)
        self._track_link_pause(now)
        row = self._sent_row()
        # The confirm clock pauses while track power is OFF (tracked state, whatever the halt reason), while HALT
        # track_power_off is set, and while the link is not UP. A route may still be running, so the slot stays held
        # and nothing expires. A link pause moves the deadline by the paused time. A power pause does not (section 12).
        paused = self._power == "OFF" or self._halt == HALT_TRACK_POWER_OFF or self._link != "UP"
        if row is not None and not paused and self._map.targets[row.target].confirm == "sensor":
            if row.sent_at is not None and now - row.sent_at - self._link_pause_s > site.confirm_timeout_s:
                self._fail(row, "unconfirmed", HALT_UNCONFIRMED)

    # ---- internals: dispatch ---------------------------------------------------------

    def _dispatch_oldest(self, snap: DispatchSnapshot, now: float) -> None:
        waiting = [r for r in self._requests.values() if r.state is _R]
        if not waiting:
            return
        row = min(waiting, key=lambda r: r.request_id)
        refusal = evaluate(row, self._map, snap)
        if refusal is None:
            self._refusals.pop(row.request_id, None)
            self._validate_and_send(row, now)
        elif refusal.permanent:
            self._refusals.pop(row.request_id, None)
            self._transition(row, RequestState.FAILED, refusal.code, safety=True)
        elif self._refusals.get(row.request_id) != refusal.code:
            self._refusals[row.request_id] = refusal.code
            self._record(row.request_id, _R.value, _R.value, refusal.code, safety=True)

    def _recheck(self, row: DispatchRequest, now: float) -> bool:
        """Send-time re-check, run just before the START write. It reads the port again, so a reply that
        arrived after validation counts. Checks link, slot, halt, power and the T5 sensor states."""
        self._poll(now)
        if self._link != "UP" or self._active != row.request_id or self._halt is not None:
            return False
        if self._power == "OFF" or (self._live and self._power != "ON"):
            return False
        known = self._known_sensors()
        return all(known.get(vpin) == INACTIVE for vpin in self._tracked_vpins(row))

    def _validate_and_send(self, row: DispatchRequest, now: float) -> None:
        self._active = row.request_id
        self._transition(row, RequestState.VALIDATED, "validated")
        if not self._recheck(row, now):
            self._release(row.request_id)
            self._transition(row, _R, "send-time re-check failed; nothing sent", safety=True)
            return
        target = self._map.targets[row.target]
        self._record(row.request_id, "validated", "validated", "send_attempt", safety=True)
        try:
            self._t.send_command(dcc.format_start(target.ex_id))
        except LinkDown as exc:
            self._fail(row, "link_down_at_send", None)
            self._on_link_down(str(exc))
        except (CommandRefused, TransportNotArmed) as exc:
            self._fail(row, "command_refused", HALT_COMMAND_REFUSED)
            self._log.error("command refused before any write: %s", exc)
        except Exception as exc:  # partial write, timeout, or unexpected error: outcome unknown
            self._fail(row, "unknown_outcome", HALT_UNKNOWN_OUTCOME)
            self._log.error("send outcome unknown: %s", exc)
        else:
            row.sent_at = now
            self._link_pause_s = 0.0  # only link time after this send moves the confirm deadline
            self._transition(row, _S, "sent")
