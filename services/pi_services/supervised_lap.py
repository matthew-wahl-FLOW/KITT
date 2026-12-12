"""Supervised live lap: one run of the loco 6313 lap test on real hardware, with a person watching.

For early testing, before any occupancy sensor exists. It does not use the dispatcher, which stays
locked for unattended runs. Instead a person at the terminal confirms each step:

1. Layout and names. Test track: one person. Full-size layout: two people and an emergency stop
   within reach (CONTRIBUTING.md).
2. Checklist: 6313 on the main loop and stopped, loop clear, the person watches the whole lap.
3. The CSB1 serial port is opened. That may restart the CSB1 (CommandStation-EX 5.6.6 starts with
   track power OFF). A restart is detected and waited out. Everything the CSB1 prints is shown.
4. With track power off, leftover state is cleared: all power off (also undoes JOIN), every EX-RAIL
   task killed, every stored loco speed set to stop, the main-loop block freed. Power is never turned
   on with a remembered speed or an old lap task still in place.
5. Typing ON turns main-track power on (<1 MAIN>). It continues only if the CSB1 reports power on
   and no overload, fault or main-track power loss follows within a second. The CSB1 answers with one
   line per output and a summary (<p1 A>, <p0 B>, <p1 MAIN>): <p0 B> only says output B, which <1 MAIN>
   does not power, stays off, so it is not a power loss (see main_power_lost).
6. Typing GO sends </ START 101>. It continues only if the CSB1 reports loco 6313 changing (the lap
   turns the lights on at once) and does not reply with an error.
7. The run is watched for the expected time plus a margin, then the stop sequence runs.
   A short or overload during the lap gets FAULT_GRACE_S (5 s) to clear; then the stop sequence runs
   and track power is cut (FaultWatch).

Stopping: Ctrl-C, closing the terminal (SIGHUP), SIGTERM, a wrong answer, a serial error, and the
normal end all run the stop sequence: kill all EX-RAIL tasks, emergency-stop all locos (sent while
power is still on so decoders receive it), a short pause, all track power off, free the main-loop
block, bell/lights/horn off. Only the first Ctrl-C counts; later presses, and Ctrl-Z, are ignored
for the whole run, so nothing can cut the stop sequence short. Output errors cannot stop it either.
Power-off is reported only when the CSB1 confirms it.

Only the exact commands in SUPERVISED_COMMANDS can be sent (SupervisedSerialTransport).

KITT LINK's MUTE button (kitt_mute.py): while the lap reads the CSB1, it also checks its control socket.
A request changes only loco 6313's F8 (MUTE_ON / MUTE_OFF). Before power-on it replaces the answer sent
at power-on. After that it waits until the lap has visibly started, then is sent while the lap is
watched, never between GO and the start evidence (the CSB1's reply to F8 is an <l 6313 ...> line, the
same kind of line that shows the lap started). Requests are ignored once the stop sequence has begun.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import logging
import pathlib
import re
import shutil
import signal
import textwrap
import threading
import time
from typing import Callable, List, Optional, Sequence, Tuple

from services.pi_services import dispatch_map as dm

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_LOG = REPO / "services" / "data" / "supervised_laps.log"

LAP_TARGET = "lap_test"
LAP_ROUTE = 101
LAP_LOCO = 6313
LAP_BLOCK = "main_loop"
LAP_BLOCK_ID = 1

POWER_ON = "<1 MAIN>"
POWER_OFF = "<0>"
START = f"</ START {LAP_ROUTE}>"
KILL_ALL = "</ KILL ALL>"
ESTOP_ALL = "<!>"
FREE_BLOCK = f"</ FREE {LAP_BLOCK_ID}>"
# Command-station momentum for the loco back to none (abrupt stops). Sequence 201 sets a gentle stop
# for the lap and resets it only if it runs to the end, so an aborted lap would leave it behind.
MOMENTUM_RESET = f"<m {LAP_LOCO} 0 0>"
FUNCTIONS_OFF = (f"<F {LAP_LOCO} 1 0>", f"<F {LAP_LOCO} 0 0>", f"<F {LAP_LOCO} 2 0>")  # bell, lights, horn
MUTE_FUNCTION = 8     # 6313's Tsunami2: F8 mutes all sound (docs/lap-test.md, "Loco 6313 decoder")
MUTE_ON = f"<F {LAP_LOCO} {MUTE_FUNCTION} 1>"
MUTE_OFF = f"<F {LAP_LOCO} {MUTE_FUNCTION} 0>"
PAUSE = None  # marker in STOP_SEQUENCE: wait ESTOP_PAUSE_S so e-stop packets reach the rails before power-off
CLEAR_SEQUENCE = (POWER_OFF, KILL_ALL, ESTOP_ALL, MOMENTUM_RESET, FREE_BLOCK)   # before power-on, with power off
STOP_SEQUENCE = (KILL_ALL, ESTOP_ALL, PAUSE, POWER_OFF, FREE_BLOCK, MOMENTUM_RESET) + FUNCTIONS_OFF
SUPERVISED_COMMANDS = frozenset((POWER_ON, START, MUTE_ON, MUTE_OFF) + CLEAR_SEQUENCE
                                + tuple(c for c in STOP_SEQUENCE if c))

PRELUDE_S = 7.0        # lights, bell and three horn blasts before the loco moves (SEQUENCE 201)
STOP_SETTLE_S = 2.0    # SEQUENCE 201 waits this long after STOP before the end horn
END_HORN_S = 4.5       # three horn blasts after the stop, then bell and lights off
MARGIN_S = 5.0
SETTLE_S = 3.0         # read time after opening the port, to catch the start of a CSB1 restart
RESTART_WAIT_S = 8.0   # after a restart marker, wait this long for the CSB1 to finish (STARTUP_DELAY 3 s)
CLEAR_READ_S = 1.0
POWER_REPLY_S = 3.0    # wait this long for <p1 ...> after <1 MAIN>
POWER_WATCH_S = 1.0    # then watch this long for overload or fault messages
START_REPLY_S = 2.0    # wait this long for <l 6313 ...> after START
ESTOP_PAUSE_S = 0.3
POWER_OFF_CONFIRM_S = 1.0
PROGRESS_EVERY_S = 5.0
FAULT_GRACE_S = 5.0    # during the lap, a short may be retried by the CSB1 this long before the lap is stopped

RESTART_MARKERS = ("<iDCC-EX", "<* License", "<p0")
FAULT_WORDS = ("OVERLOAD", "FAULT", "ALERT")
POWER_LINE = re.compile(r"<p([0-9])(?:\s+([^\s>]+))?\s*>")   # <p1>, <p0 B>, <p1 MAIN>
MAIN_NAMES = ("MAIN", "JOIN")

log = logging.getLogger("kitt.supervised_lap")


class FaultWatch:
    """Tracks track faults reported during the lap ("<* TRACK A POWER OVERLOAD ... *>", "... FAULT PIN ...",
    "... ALERT FAULT *>"). On a short the CSB1 cuts power and retries with growing pauses (40 ms up to 10 s),
    reporting "<* TRACK A NORMAL ... *>" when the current is back to normal.

    A fault episode starts at the first fault. It ends only when the track has reported NORMAL and then
    stayed fault-free for FAULT_GRACE_S. If FAULT_GRACE_S passes from the start of the episode while the
    latest report is still a fault, the short has not cleared: expired() returns True and the lap is
    stopped (stop sequence, power off). A NORMAL report followed by another fault does not restart the
    clock, so a short that keeps coming back cannot run on."""

    def __init__(self, grace_s: float = FAULT_GRACE_S) -> None:
        self.grace_s = grace_s
        self.since: Optional[float] = None         # start of the current episode
        self.normal_since: Optional[float] = None  # last NORMAL report in the current episode
        self.episodes = 0                          # episodes that cleared on their own

    @staticmethod
    def is_fault(line: str) -> bool:
        return any(word in line.upper() for word in FAULT_WORDS)

    @staticmethod
    def is_normal(line: str) -> bool:
        up = line.upper()
        return "TRACK" in up and "NORMAL" in up and not FaultWatch.is_fault(line)

    def feed(self, line: str, now: float) -> Optional[str]:
        """Note one CSB1 line. Returns "fault" when a new episode starts, else None."""
        if self.is_fault(line):
            started = self.since is None
            if started:
                self.since = now
            self.normal_since = None
            return "fault" if started else None
        if self.since is not None and self.is_normal(line):
            self.normal_since = now
        return None

    def tick(self, now: float) -> Optional[str]:
        """Returns "cleared" when an episode has ended, "expired" when it ran out of time, else None."""
        if self.since is None:
            return None
        if self.normal_since is not None:
            if now - self.normal_since >= self.grace_s:
                self.since = self.normal_since = None
                self.episodes += 1
                return "cleared"
            return None
        if now - self.since >= self.grace_s:
            return "expired"
        return None


def main_power_lost(lines: Sequence[str]) -> bool:
    """True if the CSB1's power reports, read in order, show main-track power going off.

    <1 MAIN> is answered with one line per output and then a summary, for example <p1 A>, <p0 B>,
    <p1 MAIN>. Output B is not powered by <1 MAIN>, so <p0 B> is not a loss. <p0 X> is ignored only
    when the CSB1 has already named the outputs that are on (<p1 A>) and X is not one of them. Everything
    else is a loss: a bare <p0>, <p0 MAIN> or <p0 JOIN>, <p0 X> for an output reported on, <p0 X> before
    any output was named, and any state other than 0 or 1 (DCC++ used <p2> for an overload)."""
    on = set()
    for line in lines:
        m = POWER_LINE.match(line.strip())
        if m is None:
            continue
        state, track = m.group(1), (m.group(2) or "").upper()
        if state == "1":
            if track and track not in MAIN_NAMES:
                on.add(track)
            continue
        if state != "0" or not track or track in MAIN_NAMES or track in on or not on:
            return True
    return False


class Aborted(Exception):
    """The operator cancelled, or a check failed. The stop sequence runs if the port was open."""


class Hangup(BaseException):
    """SIGHUP or SIGTERM during a run: handled like Ctrl-C."""


def check_lap_target(dmap: dm.DispatchMap) -> None:
    """The supervised run is only for the lap test: route 101, loco 6313, main-loop block 1."""
    target = dmap.targets.get(LAP_TARGET)
    if target is None or not target.enabled:
        raise Aborted(f"target {LAP_TARGET!r} is missing or disabled in the map")
    if target.ex_kind != "route" or target.ex_id != LAP_ROUTE:
        raise Aborted(f"target {LAP_TARGET!r} must be route {LAP_ROUTE} for a supervised run")
    if getattr(target, "loco", None) not in (None, LAP_LOCO):
        raise Aborted(f"target {LAP_TARGET!r} must be loco {LAP_LOCO} for a supervised run")
    block = dmap.blocks.get(LAP_BLOCK)
    if block is None or block.ex_id != LAP_BLOCK_ID:
        raise Aborted(f"block {LAP_BLOCK!r} must be EX-RAIL block {LAP_BLOCK_ID}")


def expected_run_s(lap_ms: int) -> float:
    return PRELUDE_S + lap_ms / 1000.0 + STOP_SETTLE_S + END_HORN_S


# ask(prompt, default) shows the prompt with `default` already typed in, so Enter accepts it.
Ask = Callable[[str, str], str]


def _name(ask: Ask, prompt: str) -> str:
    name = ask(prompt, "").strip()
    if not name or name.lower() == "unknown":
        raise Aborted("a name is required")
    return name


def _yes(ask: Ask, prompt: str) -> None:
    if ask(prompt + " (Y/N): ", "Y").strip().lower() not in ("y", "yes"):
        raise Aborted("checklist item not confirmed")


TEST_CHECKLIST_ITEMS = (
    f"Loco {LAP_LOCO} is on the main loop and stopped.",
    "The main loop is clear of people, hands, tools and other trains.",
    "You will watch the whole lap, ready to press Ctrl-C or pull track power.",
)
PORT_NOTE = "Opening the CSB1 port may restart it. A restart leaves track power off."


BULLET = "  \u2022 "
BULLET_INDENT = " " * len(BULLET)   # wrapped lines start under the bullet's text, never further left


def bullets(title: str, items: Sequence[str], width: Optional[int] = None) -> str:
    """A titled block of bullet lines with a blank line before it, for the terminal. A long item is
    wrapped to the terminal width with its later lines indented to line up with its text."""
    if width is None:
        width = shutil.get_terminal_size((100, 24)).columns
    width = max(40, min(width, 120))
    lines = [textwrap.fill(item, width=width, initial_indent=BULLET, subsequent_indent=BULLET_INDENT,
                           break_on_hyphens=False) for item in items]
    return "\n" + title + "\n" + "\n".join(lines)


TEST_CHECKLIST = bullets("Test track checklist:", TEST_CHECKLIST_ITEMS)


def ask_mute(ask: Ask, default: bool = False) -> bool:
    """Mute 6313's sound for this lap? The pre-typed answer is the saved MUTE setting (`default`, from
    KITT LINK's MUTE button or the last lap; N when nothing is saved). Anything but Y or N cancels."""
    answer = ask(f"Mute loco {LAP_LOCO}'s sound for this lap (Y/N): ", "Y" if default else "N").strip().lower()
    if answer in ("y", "yes"):
        return True
    if answer in ("n", "no"):
        return False
    raise Aborted("answer Y or N to mute")


def preflight(ask: Ask, say: Callable[[str], None], *, layout: Optional[str] = None,
              name: Optional[str] = None, checked: bool = False, mute_default: bool = False,
              on_mute: Optional[Callable[[bool], None]] = None) -> Tuple[str, List[str], bool]:
    """Layout, names, checklist and mute. Returns (layout, names, mute). Raises Aborted. Opens nothing.

    layout and name are asked only when not given. On the test track (one person, CONTRIBUTING.md) the
    checklist is one statement answered once, and `checked` (the command line's --checked) answers it.
    The full-size layout always asks every item, one at a time, and refuses `checked`.
    on_mute(answer) is called as soon as the Mute question is answered (the command line saves it there)."""
    if layout is None:
        layout = ask("Which layout is this, test or full? ", "test").strip().lower()
    if layout not in ("test", "full"):
        raise Aborted("answer test or full")
    if layout == "full" and checked:
        raise Aborted("--checked is for the test track only; the full-size layout asks every item")
    if name is not None and name.strip() and name.strip().lower() != "unknown":
        names = [name.strip()]
    else:
        names = [_name(ask, "Your name: ")]
    if layout == "test":
        mute = ask_mute(ask, mute_default)
        if on_mute is not None:
            on_mute(mute)
        say(TEST_CHECKLIST)
        say("\n" + PORT_NOTE)
        if checked:
            say(f"Confirmed on the command line (--checked) by {names[0]}.\n")
        else:
            _yes(ask, "All true? Open the port now")
        return layout, names, mute
    if layout == "full":
        say(bullets("Full-size layout:", ("Two different people.", "An emergency stop within reach.")))
        second = _name(ask, "Second person's name: ")
        if second.lower() == names[0].lower():
            raise Aborted("the second person must be someone else")
        names.append(second)
        _yes(ask, "Is an emergency stop within reach")
    _yes(ask, f"Is loco {LAP_LOCO} on the main loop and stopped")
    _yes(ask, "Is the main loop clear of people, hands, tools and other trains")
    _yes(ask, "Will you watch the whole lap, ready to press Ctrl-C or pull track power")
    mute = ask_mute(ask, mute_default)
    if on_mute is not None:
        on_mute(mute)
    say("\n" + PORT_NOTE)
    _yes(ask, "Open the port now")
    return layout, names, mute


class _RunSignals:
    """Signal handling for the whole run (main thread only). The first Ctrl-C raises KeyboardInterrupt and
    the first SIGHUP/SIGTERM raises Hangup; after that all three are ignored. Ctrl-Z is ignored throughout."""

    def __init__(self) -> None:
        self._previous = {}
        self._active = threading.current_thread() is threading.main_thread()

    def _first(self, signum, frame) -> None:
        self.ignore_all()
        raise KeyboardInterrupt if signum == signal.SIGINT else Hangup(signal.Signals(signum).name)

    def install(self) -> None:
        if not self._active:
            return
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            self._previous[sig] = signal.signal(sig, self._first)
        self._previous[signal.SIGTSTP] = signal.signal(signal.SIGTSTP, signal.SIG_IGN)

    def ignore_all(self) -> None:
        if not self._active:
            return
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)

    def restore(self) -> None:
        for sig, handler in self._previous.items():
            signal.signal(sig, handler)
        self._previous.clear()


class SupervisedLap:
    """Runs the hardware part of one supervised lap on a transport that can be opened."""

    def __init__(self, transport, lap_ms: int, *, ask: Ask, say: Callable[[str], None],
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 logger: Optional[logging.Logger] = None, mute: Optional[bool] = None,
                 control=None, on_running=None) -> None:
        """mute: True sends MUTE_ON and False MUTE_OFF once track power is on, before GO; None sends neither.
        Muting touches only F8: the lap's speed, route and other functions are unchanged.

        control: an object with ``poll() -> Optional[bool]`` (kitt_mute.ControlListener), polled while the lap
        reads the CSB1. A request from KITT LINK's MUTE button is only recorded there. It is sent at two
        safe points: at power-on (it replaces the answer), and once the lap has visibly started, while the
        lap is watched. It is never sent between GO and the start evidence, so the CSB1's reply to an F8
        change (an <l 6313 ...> line) can never be taken as the sign that the lap started. Requests are
        ignored once the stop sequence has begun."""
        self._t = transport
        self._mute = mute
        self._control = control
        self._on_running = on_running   # told when this lap's train starts and stops (the track-power lamp)
        self._requested: Optional[bool] = None   # newest MUTE button request not yet applied
        self._live = False          # the lap has started and is being watched: requests are sent
        self._stopping = False
        self._lap_ms = lap_ms
        self._ask = ask
        self._say_raw = say
        self._clock = clock
        self._sleep = sleep
        self._log = logger or log
        self.opened = False
        self.restarted_on_open = False
        self.fault_episodes = 0
        self.stop_ok: Optional[bool] = None
        self.power_off_confirmed = False
        self.sent: List[str] = []

    def _report_running(self, running: bool) -> None:
        """Tell the track-power lamp whether this lap's train is known to be running. Never raises."""
        if self._on_running is None:
            return
        try:
            self._on_running(running)
        except Exception:
            pass

    def _say(self, msg: str) -> None:
        try:  # output must never stop the run or the stop sequence (closed terminal, broken pipe)
            self._say_raw(msg)
        except BaseException:
            pass

    def _send(self, command: str) -> None:
        self._t.send_command(command)
        self.sent.append(command)
        self._say(f"  sent {command}")

    def _read_for(self, seconds: float, stop_when: Optional[Callable[[str], bool]] = None) -> List[str]:
        """Show CSB1 output for up to `seconds`. Returns the lines read. Stops early on stop_when."""
        lines = []
        deadline = self._clock() + seconds
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                return lines
            line = self._t.read_line(min(0.5, remaining))
            self._poll_control()
            if line is None:
                continue
            lines.append(line)
            self._say(f"  CSB1: {line}")
            if stop_when is not None and stop_when(line):
                return lines

    @property
    def mute(self) -> Optional[bool]:
        """The mute as it stands on the CSB1: the answer, changed only by MUTE button requests actually sent."""
        return self._mute

    def _poll_control(self) -> None:
        """Record a MUTE button request, if one came in. Sends nothing (see _apply_mute). A broken control
        socket never stops the lap."""
        if self._control is None or self._stopping:
            return
        try:
            request = self._control.poll()
        except Exception:
            return
        if request is None or request == self._requested:
            return
        self._requested = request
        when = "now" if self._live else "once track power is on and the lap has started"
        self._say(f"  KITT LINK MUTE button: loco {LAP_LOCO} sound {'muted' if request else 'on'} {when}.")

    def _apply_mute(self) -> None:
        """Send the newest MUTE button request while the lap is watched. Only MUTE_ON or MUTE_OFF. A failed
        send raises like any other send (the stop sequence then runs); the mute is recorded only once sent."""
        request = self._requested
        if not self._live or self._stopping or request is None:
            return
        self._requested = None
        if request == self._mute:
            return
        self._send(MUTE_ON if request else MUTE_OFF)
        self._mute = request
        self._say(f"  Loco {LAP_LOCO} sound {'muted' if request else 'on'} (F{MUTE_FUNCTION}). Nothing else changed.")

    def stop(self) -> bool:
        """Send the whole stop sequence, carrying on past failures. Signals are ignored while it runs.
        Sets stop_ok and power_off_confirmed. Never raises."""
        self._stopping = True
        self._live = False
        self._report_running(False)
        ok = True
        power_off_sent = False
        saved = {}
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                saved[sig] = signal.signal(sig, signal.SIG_IGN)
        try:
            ok, power_off_sent = self._stop_commands()
            if power_off_sent:
                try:
                    lines = self._read_for(POWER_OFF_CONFIRM_S, stop_when=lambda line: line.startswith("<p0"))
                    self.power_off_confirmed = any(line.startswith("<p0") for line in lines)
                except BaseException:
                    self.power_off_confirmed = False
        finally:
            for sig, handler in saved.items():
                signal.signal(sig, handler)
        self.stop_ok = ok
        if not ok or not self.power_off_confirmed:
            self._say("STOP NOT CONFIRMED: pull track power by hand and check the train.")
        return ok

    def _stop_commands(self) -> Tuple[bool, bool]:
        ok = True
        power_off_sent = False
        for command in STOP_SEQUENCE:
            if command is PAUSE:
                try:
                    self._sleep(ESTOP_PAUSE_S)
                except BaseException:
                    pass
                continue
            try:
                self._send(command)
                power_off_sent = power_off_sent or command == POWER_OFF
            except BaseException as exc:  # keep going: the later commands still help
                ok = False
                self._say(f"  could not send {command}: {exc}")
                try:
                    self._log.error("stop sequence: %s failed: %s", command, exc)
                except BaseException:
                    pass
        return ok, power_off_sent

    def _clear_state(self) -> None:
        """With power off: power off, kill tasks, stop every stored speed, reset the loco's momentum, free the
        block. Any failure aborts."""
        for command in CLEAR_SEQUENCE:
            try:
                self._send(command)
            except BaseException as exc:
                raise Aborted(f"could not clear leftover state ({command}: {exc}); power was not turned on") from exc
        self._read_for(CLEAR_READ_S)

    def run(self) -> str:
        """Open, clear, power on, start, watch, stop. Returns 'completed' or 'stop not confirmed', or raises.
        The stop sequence runs on every path once the port is open."""
        signals = _RunSignals()
        signals.install()
        try:
            self._t.open()
            self.opened = True
            try:
                return self._run_open()
            except BaseException:
                signals.ignore_all()
                self.stop()
                self._say("Stopped: the stop sequence has run.")
                raise
            finally:
                try:
                    self._t.close()
                except BaseException:
                    pass
        finally:
            signals.restore()

    def _run_open(self) -> str:
        boot = self._read_for(SETTLE_S)
        if any(line.startswith(RESTART_MARKERS) for line in boot):
            self.restarted_on_open = True
            self._say("The CSB1 is restarting (it restarts with track power off). Waiting for it to finish.")
            if not any(line.startswith("<p0") for line in boot):
                rest = self._read_for(RESTART_WAIT_S, stop_when=lambda line: line.startswith("<p0"))
                if not any(line.startswith("<p0") for line in rest):
                    raise Aborted("the CSB1 restarted but did not report ready (<p0>)")
        self._say("Clearing leftover tasks and speeds with track power off.")
        self._clear_state()
        if self._ask("Type ON to turn main-track power on (anything else cancels): ", "ON").strip() != "ON":
            raise Aborted("power-on not confirmed")
        self._send(POWER_ON)
        replies = self._read_for(POWER_REPLY_S, stop_when=lambda line: line.startswith("<p1"))
        if not any(line.startswith("<p1") for line in replies):
            raise Aborted("the CSB1 did not report track power on; the lap was not started")
        after = self._read_for(POWER_WATCH_S)
        if any(word in line.upper() for line in replies + after for word in FAULT_WORDS):
            raise Aborted("the CSB1 reported an overload or fault after power-on")
        if main_power_lost(replies + after):
            raise Aborted("the CSB1 reported main-track power off after power-on")
        mute = self._mute if self._requested is None else self._requested   # a button press replaces the answer
        self._requested = None
        if mute is not None:
            self._send(MUTE_ON if mute else MUTE_OFF)
            self._mute = mute
            self._say(f"  Loco {LAP_LOCO} sound {'muted' if mute else 'on'} (F{MUTE_FUNCTION}).")
            # The CSB1 answers an F8 change with an <l 6313 ...> line. Read it now, so it cannot be taken for
            # the sign that the lap started after GO.
            self._read_for(CLEAR_READ_S)
        if self._ask("Type GO to start the lap (anything else cancels): ", "GO").strip() != "GO":
            raise Aborted("start not confirmed")
        self._send(START)
        started = self._read_for(START_REPLY_S, stop_when=lambda line: line.startswith(f"<l {LAP_LOCO} ")
                                 or line.startswith("<X"))
        if any(line.startswith("<X") for line in started):
            raise Aborted("the CSB1 rejected the start (<X>): is the sketch with ROUTE 101 flashed?")
        if not any(line.startswith(f"<l {LAP_LOCO} ") for line in started):
            raise Aborted("no sign the lap started (block 1 may be held, or the sketch is not flashed)")
        self._live = True     # the lap has started: from here a MUTE button request is sent while it is watched
        self._report_running(True)
        self._apply_mute()
        total = expected_run_s(self._lap_ms) + MARGIN_S
        self._say(f"Lap started. Watching for {total:.0f} s. Press Ctrl-C to stop the train at any time.")
        end = self._clock() + total
        next_note = self._clock() + PROGRESS_EVERY_S
        faults = FaultWatch()
        while self._clock() < end:
            lines = self._read_for(min(0.2, end - self._clock()))
            self._apply_mute()
            if any(line.startswith(RESTART_MARKERS[:2]) for line in lines):
                raise Aborted("the CSB1 restarted during the lap")
            now = self._clock()
            for line in lines:
                if faults.feed(line, now) == "fault":
                    self._say(f"  TRACK FAULT (short or overload). The CSB1 is retrying; the lap stops and track "
                              f"power is cut if it has not cleared within {faults.grace_s:.0f} s.")
            state = faults.tick(now)
            if state == "expired":
                raise Aborted(f"a short or overload on the track did not clear within {faults.grace_s:.0f} s")
            if state == "cleared":
                self._say("  Track fault cleared: back to normal for "
                          f"{faults.grace_s:.0f} s. The lap continues.")
            if now >= next_note and now < end:
                self._say(f"  {end - now:.0f} s left")
                next_note += PROGRESS_EVERY_S
        self.fault_episodes = faults.episodes + (1 if faults.since is not None else 0)
        self._say("Expected run time is over. Running the stop sequence.")
        ok = self.stop()
        if not (ok and self.power_off_confirmed):
            return "stop not confirmed"
        if self.fault_episodes:
            return f"completed after {self.fault_episodes} track fault(s) that cleared"
        return "completed"


def append_log(path: pathlib.Path, layout: str, names: Sequence[str], result: str, restarted: Optional[bool],
               wall: Callable[[], dt.datetime] = dt.datetime.now, checklist: str = "typed",
               mute: Optional[bool] = None) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    restart = "unknown" if restarted is None else ("yes" if restarted else "no")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{wall().isoformat(timespec='seconds')} layout={layout} operators={'+'.join(names)} "
                 f"checklist={checklist} mute={'unknown' if mute is None else ('Y' if mute else 'N')} "
                 f"result={result} csb1_restart_on_open={restart}\n")
