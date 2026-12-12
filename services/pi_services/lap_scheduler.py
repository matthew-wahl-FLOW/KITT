"""Lap scheduler: starts the loco 6313 lap test at set times of day (default 08:00, 12:00, 17:00).

The lap itself runs on the CSB1 as EX-RAIL SEQUENCE(201), started by ROUTE(101): lights and
bell on, three horn blasts, one lap (a timed placeholder, LAP_TIME_MS in myAutomation.ino),
stop, bell and lights off. The Pi only asks the dispatcher to start the `lap_test` target, so
every dispatcher rule applies: dry-run by default, and live only with a map sign-off, an armed
serial transport and a persistence store (not built yet, so live is refused today).

Commands, from the repo root:

    python3 -m services.pi_services.lap_scheduler next
    python3 -m services.pi_services.lap_scheduler run-now
    python3 -m services.pi_services.lap_scheduler serve
    python3 -m services.pi_services.lap_scheduler serve --times 14:05

`run-now` runs one lap through the same path as a scheduled run, at any time of day (dry run).
`supervised --drive --simulate` practises the supervised drive (supervised_drive.py) against a stand-in for the
CSB1: no port or device is opened. `supervised --drive` drives loco 6313 (or `--loco 645`) for real, with a
person at the layout (docs/supervised-drive.md).
`serve --times` tests the scheduling itself at a time you choose.

Fail-closed choices:
- A slot runs at most once. The slot is written to the state file (fsynced, with its directory)
  before the request is made, so a crash and restart cannot repeat it. If the write fails, the
  slot is skipped.
- A slot more than `grace` seconds late (Pi off, clock jump) is skipped and logged, never run late.
- A lap that the dispatcher does not send within its send window (SEND_WINDOW_S after it was
  requested, and never after slot + grace) is cancelled, not deferred. The window is measured on
  the monotonic clock, so a wall-clock step cannot stretch it. So a lap held back by an
  unconfirmed earlier lap, track power off, or a halt does not start later when someone acks,
  resumes or turns power on.
- In live mode, scheduled laps wait until the system clock is NTP-synchronized, and `serve`
  refuses to run without a terminal, because `resume` and `ack` are typed at its console.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import logging
import math
import os
import pathlib
import re
import select
import signal
import sys
import time
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from services.pi_services import dccex_serial as dcc
from services.pi_services import dispatch_map as dm
from services.pi_services import dispatcher as dp
from services.pi_services import kitt_mute as km
from services.pi_services import link_tap as lt
from services.pi_services import power_lamp as pl
from services.pi_services import supervised_drive as sd
from services.pi_services import supervised_lap as sl

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_TIMES = ("08:00", "12:00", "17:00")
DEFAULT_TARGET = "lap_test"
DEFAULT_GRACE_S = 120.0
MAX_GRACE_S = 900.0
DEFAULT_MAP = REPO / "services" / "dispatch" / "map.example.toml"
DEFAULT_STATE = REPO / "services" / "data" / "lap_scheduler_state.json"
TIMESYNC_FLAG = pathlib.Path("/run/systemd/timesync/synchronized")  # created by systemd-timesyncd on sync
SEND_WINDOW_S = 10.0   # a requested lap must be sent within this time, or it is cancelled
TICK_S = 0.5

_TERMINAL = (dp.RequestState.SENT, dp.RequestState.CONFIRMED, dp.RequestState.FAILED, dp.RequestState.CANCELLED)

log = logging.getLogger("kitt.lap_scheduler")


class ScheduleError(ValueError):
    """Bad schedule configuration or state file. Nothing is sent."""


# ---- schedule logic (pure) -------------------------------------------------------------


def parse_times(spec) -> Tuple[dt.time, ...]:
    """Parse "08:00,12:00" or a sequence of "HH:MM" strings. Strict: 24-hour HH:MM, no duplicates."""
    items = spec.split(",") if isinstance(spec, str) else list(spec)
    out = []
    for item in items:
        text = str(item).strip()
        match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", text)
        if not match:
            raise ScheduleError(f"bad time {text!r}: use 24-hour HH:MM, for example 08:00 or 17:30")
        out.append(dt.time(int(match.group(1)), int(match.group(2))))
    if not out:
        raise ScheduleError("no run times given")
    if len(set(out)) != len(out):
        raise ScheduleError("duplicate run time")
    return tuple(sorted(out))


def min_gap_s(times: Sequence[dt.time]) -> float:
    """Smallest gap between consecutive slots, including the wrap to the first slot next day."""
    minutes = sorted(t.hour * 60 + t.minute for t in times)
    gaps = [b - a for a, b in zip(minutes, minutes[1:])] + [minutes[0] + 24 * 60 - minutes[-1]]
    return min(gaps) * 60.0


def check_grace(grace_s: float, times: Optional[Sequence[dt.time]] = None) -> None:
    if not (isinstance(grace_s, (int, float)) and math.isfinite(grace_s) and 0 < grace_s <= MAX_GRACE_S):
        raise ScheduleError(f"--grace must be a number of seconds above 0 and at most {MAX_GRACE_S:.0f}")
    if times is not None and grace_s >= min_gap_s(times):
        raise ScheduleError("--grace must be shorter than the gap between run times")


def _slots_around(now: dt.datetime, times: Sequence[dt.time]) -> List[dt.datetime]:
    """Slots yesterday, today and tomorrow, so a grace window may cross midnight."""
    today = now.date()
    days = (today - dt.timedelta(days=1), today, today + dt.timedelta(days=1))
    return [dt.datetime.combine(day, t) for day in days for t in times]


def next_slot(now: dt.datetime, times: Sequence[dt.time]) -> dt.datetime:
    """The first slot strictly after now."""
    return min(s for s in _slots_around(now, times) if s > now)


def due_slot(now: dt.datetime, times: Sequence[dt.time], last_fired: Optional[dt.datetime],
             grace_s: float) -> Optional[dt.datetime]:
    """The slot to run now, or None. A slot is due from its time until grace_s after it, and only
    if it is later than the last slot that ran. The latest due slot wins."""
    grace = dt.timedelta(seconds=grace_s)
    due = [s for s in _slots_around(now, times)
           if s <= now <= s + grace and (last_fired is None or s > last_fired)]
    return max(due) if due else None


def upcoming(now: dt.datetime, times: Sequence[dt.time], last_fired: Optional[dt.datetime],
             grace_s: float) -> Tuple[dt.datetime, bool]:
    """The slot that will run next and whether it is due now (inside its grace window)."""
    slot = due_slot(now, times, last_fired, grace_s)
    return (slot, True) if slot is not None else (next_slot(now, times), False)


def missed_slots(now: dt.datetime, times: Sequence[dt.time], last_fired: Optional[dt.datetime],
                 grace_s: float, since: dt.datetime) -> List[dt.datetime]:
    """Slots at or after `since` whose grace window has passed without a run."""
    grace = dt.timedelta(seconds=grace_s)
    return [s for s in _slots_around(now, times)
            if s >= since and s + grace < now and (last_fired is None or s > last_fired)]


# ---- state file ------------------------------------------------------------------------


def load_last_fired(path: pathlib.Path) -> Optional[dt.datetime]:
    """Read the last slot that ran. A missing file means none. A damaged file is an error (fail closed)."""
    try:
        raw = pathlib.Path(path).read_bytes()
    except FileNotFoundError:
        return None
    try:
        value = dt.datetime.fromisoformat(json.loads(raw.decode("utf-8"))["last_fired"])
        if value.tzinfo is not None:
            raise ValueError("timestamp has a UTC offset; expected naive local time")
        return value
    except (ValueError, KeyError, TypeError) as exc:
        raise ScheduleError(f"state file {path} is damaged ({exc}); check it, then delete it to reset") from exc


def save_last_fired(path: pathlib.Path, slot: dt.datetime) -> None:
    """Write atomically and durably: a crash or power cut leaves the old file or the new one."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"last_fired": slot.isoformat(timespec="seconds")}, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    dir_fd = os.open(path.parent, os.O_RDONLY)  # make the rename itself durable
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def clock_synced(flag: pathlib.Path = TIMESYNC_FLAG) -> bool:
    return pathlib.Path(flag).exists()


# ---- scheduler -------------------------------------------------------------------------


class LapScheduler:
    """Decides when a lap is due and asks for it once. Call tick(now) often. Pure apart from callbacks."""

    def __init__(
        self,
        times: Sequence[dt.time],
        trigger: Callable[[dt.datetime], int],
        *,
        grace_s: float = DEFAULT_GRACE_S,
        last_fired: Optional[dt.datetime] = None,
        started: dt.datetime,
        save: Callable[[dt.datetime], None] = lambda slot: None,
        require_sync: bool = False,
        synced: Callable[[], bool] = clock_synced,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        check_grace(grace_s)
        self.times = tuple(times)
        self.grace_s = grace_s
        self.last_fired = last_fired
        self._trigger = trigger
        self._save = save
        self._require_sync = require_sync
        self._synced = synced
        self._started = started
        self._log = logger or log
        self._reported: set = set()  # (kind, slot) pairs already logged

    def _once(self, key, level: int, msg: str, *args) -> None:
        if key not in self._reported:
            self._reported.add(key)
            self._log.log(level, msg, *args)

    def tick(self, now: dt.datetime) -> Optional[dt.datetime]:
        """Run the due slot, if any. Returns the slot that was requested, or None."""
        if self.last_fired is not None and now < self.last_fired:
            self._once(("behind", self.last_fired), logging.WARNING,
                       "clock (%s) is earlier than the last recorded lap (%s); laps up to then are suppressed",
                       now, self.last_fired)
        since = self._started if self.last_fired is None else min(self._started, self.last_fired)
        for slot in missed_slots(now, self.times, self.last_fired, self.grace_s, since):
            self._once(("missed", slot), logging.WARNING,
                       "lap at %s skipped: more than %.0fs late, not run late", slot, self.grace_s)
        slot = due_slot(now, self.times, self.last_fired, self.grace_s)
        if slot is None:
            return None
        if self._require_sync and not self._synced():
            self._once(("unsynced", slot), logging.WARNING,
                       "lap at %s waiting: system clock is not NTP-synchronized", slot)
            return None
        try:
            self._save(slot)  # before the request, so a restart cannot run this slot again
        except OSError as exc:
            self._log.error("lap at %s skipped: could not record it in the state file (%s)", slot, exc)
            self.last_fired = slot  # do not retry every tick; a restart retries within the grace window
            return None
        self.last_fired = slot
        try:
            request_id = self._trigger(slot)
        except dp.DispatchError as exc:
            self._log.error("lap at %s refused by the dispatcher: %s", slot, exc)
            return None
        self._log.info("lap at %s requested (request %s)", slot, request_id)
        return slot


def last_refusal(dispatcher: dp.Dispatcher, request_id: int) -> str:
    """The most recent reason the dispatcher held a request back, for log messages."""
    for ev in reversed(dispatcher.events):
        if ev.request_id == request_id and ev.to_state == dp.RequestState.REQUESTED.value and ev.from_state != "new":
            return ev.reason
    return "not sent"


class SendWindow:
    """Cancels requested laps that were not sent by their deadline. Call expire() BEFORE dispatcher.step(),
    so an ack, resume or power-on handled since the last step cannot release a lap that is already late.
    Deadlines use a monotonic clock, so wall-clock steps (NTP, date -s, DST) do not move them."""

    def __init__(self, logger: Optional[logging.Logger] = None, clock: Callable[[], float] = time.monotonic) -> None:
        self._pending: Dict[int, Tuple[str, float]] = {}
        self._log = logger or log
        self._clock = clock

    def add(self, request_id: int, label: str, seconds: float) -> None:
        """Track a request that must be sent within `seconds` from now (0 or less: at the next expire)."""
        self._pending[request_id] = (label, self._clock() + max(0.0, seconds))

    def pending(self) -> List[int]:
        return sorted(self._pending)

    def expire(self, dispatcher: dp.Dispatcher) -> List[int]:
        now = self._clock()
        cancelled = []
        for rid, (label, deadline) in list(self._pending.items()):
            if dispatcher.get(rid).state is not dp.RequestState.REQUESTED:
                del self._pending[rid]  # sent or finished: no longer ours to cancel
                continue
            if now < deadline:
                continue
            reason = last_refusal(dispatcher, rid)
            try:
                dispatcher.cancel(rid)
            except dp.DispatchError as exc:
                self._log.error("%s (request %s) could not be cancelled: %s", label, rid, exc)
            else:
                cancelled.append(rid)
                self._log.warning("%s skipped: not started within its send window (%s); cancelled, not run late",
                                  label, reason)
            del self._pending[rid]
        return cancelled


# ---- dispatcher wiring -----------------------------------------------------------------


def read_lap_settings(sketch: pathlib.Path = dm.DEFAULT_SKETCH) -> Tuple[Optional[int], Optional[int]]:
    """LAP_TIME_MS and LAP_SPEED from the sketch, for display only. None if not found."""
    try:
        text = pathlib.Path(sketch).read_text(encoding="utf-8")
    except OSError:
        return None, None
    found = []
    for name in ("LAP_TIME_MS", "LAP_SPEED"):
        match = re.search(rf"^\s*#define\s+{name}\s+(\d+)\b", text, re.MULTILINE)
        found.append(int(match.group(1)) if match else None)
    return found[0], found[1]


def describe_lap(sketch: pathlib.Path = dm.DEFAULT_SKETCH, loco: int = sl.LAP_LOCO) -> str:
    lap_ms, speed = read_lap_settings(sketch)
    lap = f"{lap_ms / 1000:g} s" if lap_ms is not None else "LAP_TIME_MS"
    spd = str(speed) if speed is not None else "LAP_SPEED"
    how = ("EX-RAIL SEQUENCE 201 via ROUTE 101, loco 6313" if loco == sl.LAP_LOCO else
           f"EX-RAIL SEQUENCE 201 started for loco {loco} after the Pi reserves block 1; turnouts are not set")
    return (f"lights and bell on, horn x3, forward at speed {spd} for {lap}, stop, horn x3, bell and lights off "
            f"({how})")


def build_dispatcher(map_path, *, live: bool, target: str = DEFAULT_TARGET,
                     sketch: pathlib.Path = dm.DEFAULT_SKETCH,
                     logger: Optional[logging.Logger] = None) -> Tuple[dp.Dispatcher, object]:
    """Load and check the map, then build a dispatcher. Live mode goes through every dispatcher gate
    before any port is opened. Returns (dispatcher, transport)."""
    manifest = dm.load_sketch_manifest(sketch)
    dmap = dm.load_map(map_path, manifest)
    if target not in dmap.targets:
        raise ScheduleError(f"target {target!r} is not in the map {map_path}")
    if not dmap.targets[target].enabled:
        raise ScheduleError(f"target {target!r} is disabled in the map {map_path}")
    if not live:
        transport = dp.DryRunTransport(logger=logger)
        return dp.Dispatcher(dmap, transport, live=False, logger=logger), transport
    # Live: the dispatcher checks sign-off, an armed transport and a store, in that order. No store
    # exists yet (docs/dispatch-design.md), so this raises DispatchError today. The port is opened
    # only after the dispatcher accepts the configuration.
    transport = dcc.SerialTransport(dmap.site.csb1_port, dmap.site.csb1_baud, dmap.site.command_timeout_s,
                                    arm_live=True, logger=logger,
                                    tap=lt.LinkTap("csb1", program="lap_scheduler dispatcher"))
    dispatcher = dp.Dispatcher(dmap, transport, live=True, store=None, logger=logger)
    transport.open()
    return dispatcher, transport


class EventPrinter:
    """Prints dispatcher events that have not been printed yet."""

    def __init__(self, dispatcher: dp.Dispatcher, out=None) -> None:
        self._d = dispatcher
        self._seen = 0
        self._out = out

    def flush(self) -> None:
        out = self._out or sys.stdout
        for ev in self._d.events[self._seen:]:
            who = f"request {ev.request_id}" if ev.request_id is not None else "dispatcher"
            print(f"  {who}: {ev.from_state} -> {ev.to_state} ({ev.reason})", file=out)
        self._seen = len(self._d.events)


def pump_until_settled(dispatcher: dp.Dispatcher, request_id: int, timeout_s: float = SEND_WINDOW_S,
                       sleep: Callable[[float], None] = time.sleep,
                       clock: Callable[[], float] = time.monotonic) -> dp.RequestState:
    """Step the dispatcher until the request is sent or finished, or the timeout passes. A request
    still queued at the timeout is cancelled, so it cannot be sent later."""
    deadline = clock() + timeout_s
    while True:
        dispatcher.step()
        state = dispatcher.get(request_id).state
        if state in _TERMINAL:
            return state
        if clock() >= deadline:
            dispatcher.cancel(request_id)  # still REQUESTED: between steps a row is never VALIDATED
            return dispatcher.get(request_id).state
        sleep(0.1)


def make_trigger(dispatcher: dp.Dispatcher, window: SendWindow, grace_s: float, *,
                 target: str = DEFAULT_TARGET,
                 wall: Callable[[], dt.datetime] = dt.datetime.now) -> Callable[[dt.datetime], int]:
    """The scheduler's trigger: request the lap and give it a send window that ends SEND_WINDOW_S from now,
    or at slot + grace if that is sooner."""
    def trigger(slot: dt.datetime) -> int:
        rid = dispatcher.enqueue(target, f"lap-scheduler {slot:%H:%M}")
        left = (slot + dt.timedelta(seconds=grace_s) - wall()).total_seconds()
        window.add(rid, f"lap at {slot:%H:%M}", min(SEND_WINDOW_S, left))
        return rid
    return trigger


def serve_iteration(now: dt.datetime, window: SendWindow, dispatcher: dp.Dispatcher, scheduler: LapScheduler) -> None:
    """One pass of the serve loop. The order matters: late laps are cancelled before step() could send them."""
    window.expire(dispatcher)
    dispatcher.step()
    scheduler.tick(now)


# ---- command line ----------------------------------------------------------------------


def _who(by: Optional[str]) -> str:
    if by and by.strip():
        return by.strip()
    try:
        return f"terminal:{getpass.getuser()}"
    except Exception:  # no login name available
        return "terminal"


def _slot_text(slot: dt.datetime, due: bool, grace_s: float) -> str:
    if due:
        return f"DUE NOW ({slot:%H:%M} slot, within {grace_s:.0f}s grace)"
    return f"{slot:%a %Y-%m-%d %H:%M}"


def cmd_next(args) -> int:
    times = parse_times(args.times)
    check_grace(args.grace, times)
    last = load_last_fired(args.state_file)
    now = dt.datetime.now()
    print(f"Now: {now:%Y-%m-%d %H:%M:%S} (system local time)")
    print(f"Clock NTP-synchronized: {'yes' if clock_synced() else 'NO'}")
    print(f"Last scheduled lap: {last or 'none recorded'}")
    print(f"Lap: {describe_lap()}")
    print("Next runs:")
    slot, due = upcoming(now, times, last, args.grace)
    print(f"  {_slot_text(slot, due, args.grace)}")
    for _ in range(len(times) - 1):
        slot = next_slot(slot, times)
        print(f"  {_slot_text(slot, False, args.grace)}")
    return 0


def _finish(dispatcher: dp.Dispatcher, printer: EventPrinter, rid: int, state: dp.RequestState,
            wait_for_ack: bool) -> int:
    printer.flush()
    row = dispatcher.get(rid)
    if state is not dp.RequestState.SENT:
        why = row.reason if state is not dp.RequestState.CANCELLED else last_refusal(dispatcher, rid)
        print(f"Lap NOT started: request {rid} is {state.value} ({why}).")
        return 1
    print("DRY RUN: '</ START 101>' was accepted by the dry-run transport. Nothing was written to the CSB1.")
    print(f"On the real CSB1 this would run: {describe_lap()}.")
    if not wait_for_ack or not sys.stdin.isatty():
        print(f"Request {rid} stays unconfirmed; this process holds it only in memory.")
        return 0
    while True:
        try:
            name = input("When the train has stopped, type your name to confirm (Enter to leave it unconfirmed): ")
        except EOFError:
            name = ""
        if not name.strip():
            print(f"Request {rid} left unconfirmed.")
            return 0
        try:
            dispatcher.ack(rid, name.strip())
        except dp.DispatchError as exc:
            print(f"refused: {exc}")
            continue
        printer.flush()
        print(f"Request {rid} confirmed by {name.strip()}.")
        return 0


def cmd_run_now(args) -> int:
    if args.live:
        # A live dispatcher starts HALTED(startup) and needs a handshake, a typed resume and a persistence
        # store that lets a new process see an earlier unconfirmed lap. None of that fits a one-shot command.
        raise ScheduleError("run-now --live is not supported: for a live lap with a person watching, use "
                            "'supervised'; unattended live runs need the dispatcher's persistence store")
    dispatcher, transport = build_dispatcher(args.map, live=False)
    printer = EventPrinter(dispatcher)
    try:
        print("Mode: dry run (nothing is written to hardware)")
        dispatcher.step()  # first probe
        rid = dispatcher.enqueue(DEFAULT_TARGET, _who(args.by))
        state = pump_until_settled(dispatcher, rid)
        return _finish(dispatcher, printer, rid, state, not args.no_wait)
    finally:
        transport.close()


_HELP = "commands: run | ack NAME | status | next | resume | quit"


def _console(line: str, dispatcher: dp.Dispatcher, scheduler: LapScheduler, window: SendWindow, by: str) -> bool:
    """Handle one console line. Returns False to quit."""
    words = line.split()
    if not words:
        return True
    cmd = words[0].lower()
    try:
        if cmd in ("quit", "exit"):
            return False
        if cmd == "run":
            rid = dispatcher.enqueue(DEFAULT_TARGET, by)
            window.add(rid, "manual lap", SEND_WINDOW_S)
            print(f"lap requested now (request {rid}); cancelled if not sent within {SEND_WINDOW_S:.0f}s")
        elif cmd == "ack":
            active = dispatcher.status()["active"]
            if active is None:
                print("nothing to confirm")
            elif len(words) < 2:
                print("usage: ack NAME")
            else:
                dispatcher.ack(active, " ".join(words[1:]))
        elif cmd == "status":
            st = dispatcher.status()
            print(f"status: {st}; last scheduled lap: {scheduler.last_fired or 'none'}; "
                  f"queued: {window.pending() or 'none'}")
        elif cmd == "next":
            slot, due = upcoming(dt.datetime.now(), scheduler.times, scheduler.last_fired, scheduler.grace_s)
            print(f"next scheduled lap: {_slot_text(slot, due, scheduler.grace_s)}")
        elif cmd == "resume":
            dispatcher.resume()
        else:
            print(_HELP)
    except dp.DispatchError as exc:
        print(f"refused: {exc}")
    return True


def cmd_serve(args) -> int:
    times = parse_times(args.times)
    check_grace(args.grace, times)
    started = dt.datetime.now()
    last = load_last_fired(args.state_file)
    if last is not None and last > started + dt.timedelta(seconds=args.grace):
        if not clock_synced():
            # Usual after a power cut: the Pi has no battery clock. Keep the record; it is what stops a repeat.
            raise ScheduleError(f"state file {args.state_file} records a lap at {last}, later than the clock "
                                f"({started:%Y-%m-%d %H:%M:%S}), and the clock is not NTP-synchronized; "
                                "wait for sync, then start again (do not delete the state file)")
        raise ScheduleError(f"state file {args.state_file} records a lap at {last}, later than the clock "
                            f"({started:%Y-%m-%d %H:%M:%S}); check the clock and timezone, then delete the file")
    interactive = sys.stdin.isatty()
    if args.live and not interactive:
        raise ScheduleError("serve --live needs a terminal: 'resume' and 'ack' are typed at its console")
    dispatcher, transport = build_dispatcher(args.map, live=args.live)
    printer = EventPrinter(dispatcher)
    window = SendWindow()
    require_sync = args.live and not args.allow_unsynced_clock
    if not clock_synced():
        print("WARNING: system clock is not NTP-synchronized"
              + ("; scheduled laps will wait for sync." if require_sync else "."))
    if not interactive:
        print("WARNING: no terminal, so laps cannot be confirmed; each lap holds the dispatcher until this "
              "process stops, and later laps are skipped.")

    scheduler = LapScheduler(
        times, make_trigger(dispatcher, window, args.grace), grace_s=args.grace, last_fired=last, started=started,
        save=lambda slot: save_last_fired(args.state_file, slot), require_sync=require_sync,
    )
    # systemd stops a service with SIGTERM: exit through the finally block so the port is closed.
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    slot, due = upcoming(started, times, last, args.grace)
    print(f"Mode: {'LIVE' if args.live else 'dry run (nothing is written to hardware)'}")
    print(f"Lap times: {', '.join(t.strftime('%H:%M') for t in times)}; next: {_slot_text(slot, due, args.grace)}")
    print(f"Lap: {describe_lap()}")
    if interactive:
        print(_HELP)
    by = _who(args.by)
    try:
        while True:
            serve_iteration(dt.datetime.now(), window, dispatcher, scheduler)
            printer.flush()
            if interactive:
                ready, _, _ = select.select([sys.stdin], [], [], TICK_S)
                if ready:
                    line = sys.stdin.readline()
                    if not line or not _console(line, dispatcher, scheduler, window, by):
                        break
                    printer.flush()
            else:
                time.sleep(TICK_S)
    except KeyboardInterrupt:
        print()
    finally:
        transport.close()
        active = dispatcher.status()["active"]
        if active is not None:
            print(f"Note: request {active} was still unconfirmed when the scheduler stopped.")
    return 0


def _login_name() -> Optional[str]:
    try:
        return getpass.getuser()
    except Exception:
        return None


def ask_with_default(prompt: str, default: str = "") -> str:
    """input() with `default` already typed after the prompt, so Enter accepts it and Backspace edits it.
    Without readline, the default is shown in brackets and an empty answer takes it."""
    if not default:
        return input(prompt)
    try:
        import readline
    except ImportError:
        answer = input(f"{prompt}[{default}] ")
        return answer if answer.strip() else default

    def prefill() -> None:
        readline.insert_text(default)
        readline.redisplay()

    readline.set_pre_input_hook(prefill)
    try:
        return input(prompt)
    finally:
        readline.set_pre_input_hook(None)


def cmd_supervised(args) -> int:
    """One live lap with a person at the terminal confirming each step (supervised_lap.py)."""
    if not sys.stdin.isatty():
        raise ScheduleError("supervised needs a terminal: a person must answer each step")
    if getattr(args, "drive", False):      # the supervised drive (supervised_drive.py): its own checks and run
        return sd.cmd_drive(args)
    if getattr(args, "simulate", False):
        raise ScheduleError("--simulate works only with --drive. Nothing was opened")
    try:   # only a roster loco; refused before anything is opened
        plan = sl.plan_for(args.loco, sl.roster_locos())
    except sl.Aborted as exc:
        raise ScheduleError(f"{exc}. Nothing was opened or sent")
    dmap = dm.load_map(args.map, dm.load_sketch_manifest())
    sl.check_lap_target(dmap)
    lap_ms, _ = read_lap_settings()
    if lap_ms is None:
        raise ScheduleError("LAP_TIME_MS was not found in the sketch")
    port = args.port or dmap.site.csb1_port
    baud = args.baud or dmap.site.csb1_baud
    layout_note = " (use --layout full for the full-size layout)" if args.layout == "test" else ""
    print(sl.lap_loco_line(plan.loco, sl.roster_name(plan.loco)))     # first: which loco this lap drives
    print("SUPERVISED LIVE LAP: this drives the real train.")
    lap = describe_lap(loco=plan.loco)
    print(sl.bullets("Route Overview:", (f"{lap[:1].upper()}{lap[1:]}.", f"Expected run: about {sl.expected_run_s(lap_ms):.0f} s.",
                                  f"CSB1 port: {port} at {baud} baud.", f"Layout: {args.layout}{layout_note}.")))
    print(sl.bullets("Safety:", ("A person must watch the whole run.",
                                 "Press Ctrl-C at any time: track power goes off and the lap is killed.")))
    layout, names, mute = args.layout, [], None
    mute_default, control = False, None
    if plan.mute_function is not None:     # a loco with no checked mute function: no question, no MUTE button
        saved, problem = km.read_state(args.mute_state)
        mute_default = saved.muted
        if problem:
            print(f"Note: the saved MUTE setting could not be read ({problem}); the Mute answer starts at N.")
        control = km.ControlListener()
        try:
            control.open()      # from now on KITT LINK's MUTE button reaches this lap
        except (km.ControlError, OSError) as exc:
            print(f"Note: KITT LINK's MUTE button cannot reach this lap ({exc}). The Mute answer below still works.")
            control = None

    def answered(answer: bool) -> None:
        """The typed Mute answer replaces any MUTE button press made before it, and is saved for the button.
        A lap that could not take the control socket (another lap has it) saves nothing: that lap's setting
        stands. Presses after the answer reach this lap (it applies them at power-on)."""
        if control is None:
            return
        control.poll()
        _save_mute(answer, f"supervised lap ({args.name or '?'})", args.mute_state)

    try:
        try:
            layout, names, mute = sl.preflight(ask_with_default, print, layout=args.layout, name=args.name,
                                               checked=args.checked, mute_default=mute_default, on_mute=answered,
                                               plan=plan)
        except (sl.Aborted, KeyboardInterrupt, EOFError) as exc:
            print(f"\nCancelled before the port was opened: {exc or 'Ctrl-C'}. Nothing was sent.")
            return 1
        lamp = pl.NullLamp()
        if args.lamp:
            candidate = pl.FeedLamp(args.lamp_socket)
            try:
                candidate.open()
                lamp = candidate
                print("Track-power lamp on, through mega_feed: it shows the CSB1's main-track report during this lap.")
            except OSError as exc:
                print(f"Track-power lamp not running (mega_feed not reachable at {candidate.path}: {exc}). "
                      "The lap runs without it. mega_feed is started by kitt-mega-feed.service: "
                      "systemctl --user status kitt-mega-feed")
        belief = pl.PowerBelief()   # what the CSB1 last said about main-track power, and whether a train runs
        transport = dcc.SupervisedSerialTransport(port, baud, dmap.site.command_timeout_s,
                                                  allowed_commands=plan.commands, arm_live=True,
                                                  tap=pl.LampTap(lt.LinkTap("csb1", program="lap_scheduler supervised"),
                                                                 lamp, belief))
        runner = sl.SupervisedLap(transport, lap_ms, ask=ask_with_default, say=print, mute=mute, control=control,
                                  plan=plan, on_running=pl.running_reporter(belief, lamp))
        result, code = "error", 2
        try:
            result = runner.run()
            code = 0 if result.startswith("completed") else 2
        except sl.Aborted as exc:
            result, code = f"cancelled: {exc}", 1
            print(f"Lap cancelled: {exc}.")
        except (KeyboardInterrupt, EOFError, sl.Hangup) as exc:
            result, code = f"stopped by operator ({type(exc).__name__})", 1
            print("\nStopped by the operator.")
        except (dcc.TransportError, OSError) as exc:
            result, code = f"error: {exc}", 2
            print(f"Serial error: {exc}.")
        finally:
            if runner.opened:
                if runner.stop_ok and runner.power_off_confirmed:
                    print("The CSB1 confirmed track power is off.")
                else:
                    result += "; stop not confirmed"
                    code = max(code, 2)
                    print("TRACK POWER OFF WAS NOT CONFIRMED: pull track power by hand and check the train.")
            else:
                print("The port was not opened; nothing was sent.")
            lamp.close()
            sl.append_log(args.log, layout, names, result, runner.restarted_on_open if runner.opened else None,
                          checklist="flag" if args.checked else "typed", mute=runner.mute, loco=plan.loco)
        return code

    finally:
        if control is not None:
            control.close()

def _save_mute(mute: Optional[bool], by: str, path: pathlib.Path) -> None:
    """Remember the lap's Mute answer, so KITT LINK's MUTE button shows it. A failure only prints a note."""
    if mute is None:
        return
    try:
        km.write_state(mute, by, path)
    except OSError as exc:
        print(f"Note: the MUTE setting was not saved ({exc}).")


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m services.pi_services.lap_scheduler",
        description="Scheduled lap test for loco 6313 (dry run unless --live).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p) -> None:
        p.add_argument("--map", default=os.environ.get("DISPATCH_MAP_FILE", str(DEFAULT_MAP)),
                       help="dispatch map (default: DISPATCH_MAP_FILE or the example map)")
        p.add_argument("--by", help="name recorded as the requester (default: terminal:<login>)")

    times_help = "comma-separated 24-hour HH:MM run times (default: %(default)s)"
    state_help = "records the last slot that ran (default: %(default)s)"
    p_next = sub.add_parser("next", help="show the next scheduled laps")
    p_next.add_argument("--times", default=",".join(DEFAULT_TIMES), help=times_help)
    p_next.add_argument("--state-file", type=pathlib.Path, default=DEFAULT_STATE, help=state_help)
    p_next.add_argument("--grace", type=float, default=DEFAULT_GRACE_S,
                        help="grace window used by serve, to show a slot that is still due (default: %(default)s)")
    p_now = sub.add_parser("run-now", help="run one lap now, at any time of day (dry run)")
    common(p_now)
    p_now.add_argument("--live", action="store_true", help="not supported; use serve --live")
    p_now.add_argument("--no-wait", action="store_true", help="do not prompt for the operator confirmation")
    p_serve = sub.add_parser("serve", help="run laps at the scheduled times (Ctrl-C to stop)")
    common(p_serve)
    p_serve.add_argument("--live", action="store_true",
                         help="drive the real CSB1; refused unless every dispatcher live gate passes")
    p_serve.add_argument("--times", default=",".join(DEFAULT_TIMES), help=times_help)
    p_serve.add_argument("--grace", type=float, default=DEFAULT_GRACE_S,
                         help=f"seconds after a slot during which it may still start, at most {MAX_GRACE_S:.0f} "
                              "(default: %(default)s)")
    p_serve.add_argument("--state-file", type=pathlib.Path, default=DEFAULT_STATE, help=state_help)
    p_serve.add_argument("--allow-unsynced-clock", action="store_true",
                         help="live only: allow scheduled laps before the clock is NTP-synchronized")

    p_sup = sub.add_parser("supervised", help="one LIVE lap with a person watching (no occupancy sensor needed)")
    p_sup.add_argument("--map", default=os.environ.get("DISPATCH_MAP_FILE", str(DEFAULT_MAP)),
                       help="dispatch map (default: DISPATCH_MAP_FILE or the example map)")
    p_sup.add_argument("--port", help="CSB1 serial port, overriding the map (for example /dev/ttyUSB0)")
    p_sup.add_argument("--baud", type=int, choices=dcc.SUPPORTED_BAUDS, help="baud rate, overriding the map")
    p_sup.add_argument("--layout", choices=("test", "full"), default="test",
                       help="test track (one person) or full-size layout (two people, e-stop) (default: %(default)s)")
    p_sup.add_argument("--name", default=os.environ.get("KITT_OPERATOR") or _login_name(),
                       help="operator name for the log (default: KITT_OPERATOR, else your login: %(default)s)")
    p_sup.add_argument("--checked", action="store_true",
                       help="test track only: you confirm the checklist on the command line instead of typing y")
    p_sup.add_argument("--log", type=pathlib.Path, default=sl.DEFAULT_LOG,
                       help="append a record of each run here (default: %(default)s)")
    p_sup.add_argument("--mute-state", type=pathlib.Path, default=km.STATE_FILE,
                       help="the remembered MUTE setting, shared with KITT LINK's MUTE button (default: %(default)s)")
    p_sup.add_argument("--loco", type=int, default=sl.LAP_LOCO,
                       help="the loco to run, from kitt/locos/roster.toml (default: %(default)s). 6313 starts ROUTE "
                            "101; any other loco: the Pi reserves block 1 and starts SEQUENCE 201 for it, and does "
                            "not set the turnouts (check turnouts 1 and 2 by eye)")
    p_sup.add_argument("--lamp", action="store_true",
                       help="drive the track-power lamp on the Mega (kitt_mega.ino) during the lap, through mega_feed, "
                            "which holds the Mega's port. If mega_feed is not running, the lap runs without the lamp")
    p_sup.add_argument("--lamp-socket", default=None,
                       help="--lamp: mega_feed's lamp socket (default: as power_lamp.lamp_socket_path)")
    p_sup.add_argument("--drive", action="store_true",
                       help="supervised drive instead of a lap: you set the loco's speed from the keyboard "
                            "(loco 6313 up to step 24 or --loco 645 up to step 60; forward only, test track only; "
                            "see docs/supervised-drive.md). Practise with --simulate first")
    p_sup.add_argument("--simulate", action="store_true",
                       help="with --drive: practise against a stand-in for the CSB1 inside the program; no port "
                            "or device is opened")
    p_sup.add_argument("--drive-log", type=pathlib.Path, default=sd.DEFAULT_LOG,
                       help="with --drive: append a record of each drive here (default: %(default)s)")

    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)  # status lines appear at once under pipes and systemd
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        if args.command == "next":
            return cmd_next(args)
        if args.command == "run-now":
            return cmd_run_now(args)
        if args.command == "supervised":
            return cmd_supervised(args)
        return cmd_serve(args)
    except (ScheduleError, dm.MapError, dp.DispatchError, dcc.TransportError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
