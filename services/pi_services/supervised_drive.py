"""Supervised drive: you set a loco's speed from the keyboard, beside the test track, while you watch it.

    python3 -m services.pi_services.lap_scheduler supervised --drive --simulate   # practise: nothing moves
    python3 -m services.pi_services.lap_scheduler supervised --drive --port PORT  # the real train

Approved by the owner on 2026-12-11, on the test track only, forward only: loco 6313 up to step 24, and
(later the same day: "645 is on the track not 6313. allow for changing speed up to 60") loco 645 up to step 60.
Each loco's limits are fixed in DRIVE_LIMITS. A live drive starts a guardian process (drive_guardian.py) that
sends the stop sequence if this program dies without a confirmed stop. If the Pi itself dies, the loco keeps going
at up to its cap until track power is cut.
How to run it, the limits and the power-cut drill: docs/supervised-drive.md.

--simulate runs everything against an in-process stand-in for the CSB1 (FakeCSB1) and never opens a port or
device. A live drive opens the CSB1 port through live_transport(), the only place in this module that builds
a real link: exact commands only (the loco's DrivePlan.commands), the port held exclusively (flock plus TIOCEXCL), a
second check right after the open that no other program already has the port, and every command and reply
copied to KITT LINK. A live drive also listens for KITT LINK's MUTE button, as the supervised lap does.

What a run does, in order:

1. Refusals, before anything opens: input or output is not a terminal; an SSH session, or a tmux or screen
   session (one can be attached from another computer), found from the environment or from this program's
   parent processes in /proc (you must be at the layout); --layout full (the full-size layout needs real
   sensors); --checked (every answer is typed); any loco not in DRIVE_LIMITS (6313 and 645); for a live
   drive, another program holding the CSB1 port.
2. Preflight: your name, the mute question (only for a loco with a known mute function: 6313's F8) and six
   checklist items, one at a time. Nothing is pre-typed: you type every answer yourself, and so for ON and GO.
3. The port opens. If another program also has it open (it opened the port during the checklist), the port
   is closed again and nothing is sent.
   Then the same start as the supervised lap (SupervisedLap._power_on): a CSB1 restart is waited out, leftover
   tasks and speeds are cleared with track power off, you type ON, power comes on and is checked, then the
   mute answer is sent.
4. <m LOCO 120 56> sets the lap's own momentum (myAutomation.ino). A <X> refusal stops here.
5. You type GO. It sends <t LOCO 0 1> (speed 0, forward: the train does not move) and needs an
   <l LOCO ...> reply that reads forward, step 0, within 2 s. Keys typed before this are thrown away.
6. Driving, checked every 0.1 s. Keys: Up or + one notch (4 steps) faster, at most one notch per second,
   extra presses dropped; Down or - one notch slower; SPACE or 0 speed 0 (a gentle stop through momentum,
   power stays on); Enter "still watching" (sends nothing); q eases to 0, waits for step 0 to be reported
   plus 1 s, then runs the stop sequence.
7. Every <t> must be answered within 1 s by an <l LOCO ...> line that reads forward, at a step between the
   old and the new speed. Anything else runs the stop sequence. After that answer, a report may only come
   down towards the speed sent: any report above both the speed sent and the last report runs the stop
   sequence, so a loco that speeds up with no command from this program is stopped.

The stop sequence is the lap's, and it runs on every path once the port is open: q, Ctrl-C, closing the
window (SIGHUP), SIGTERM, KITT LINK's STOP LAP, SIGQUIT, any track fault (no grace period), any <p0 line,
a CSB1 restart, a link error, an unanswered or wrong speed reply, the timers below, and a stalled loop.

Timers: with speed above 0 (asked for, sent, or still reported by the CSB1) and no Enter and no key that
changed the speed for 15 s, the terminal beeps; at 20 s the train eases to 0 with power on (press Up to
carry on). If speed 0 was sent but the CSB1 still reports a step above 0 after 25 s with no key, the stop
sequence runs. 5 min at speed 0 finishes the drive.
The session is capped at 10 min, with no speed-ups in its last 30 s.

Limits: a terminal cannot see a key being released, so there is no hold-to-run. Nothing on the CSB1 stops a
speed set with <t> if the Pi stops (power loss, crash, pulled USB cable): your hand on track power is the
stop. If you pull track power by hand, press Ctrl-C before you restore it, because the CSB1 keeps the speed.
The guardian (drive_guardian.py, started through GuardedPort right after the port opens, before anything is
sent) shares the open port and sends the stop sequence if this program ends without a confirmed stop: killed
(SIGKILL, out of memory), crashed, or finished unconfirmed. If the guardian stops, the drive runs its own stop
sequence on the next tick.

Output never blocks the drive: lines go through a bounded queue to a writer thread, and are dropped when the
queue is full. A watchdog thread sends SIGINT to the main thread if the drive loop has not ticked for 2 s.
A stop signal is never lost: output code ignores only ordinary errors, and the first stop signal is also
recorded and checked on every tick, so the stop sequence runs even if its exception was dropped somewhere.
The status line is cut to the terminal's width so its in-place redraw never wraps.

Each run writes one line to services/data/supervised_drives.log, apart from the lap log.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import collections
import contextlib
import dataclasses
import datetime as dt
import logging
import os
import pathlib
import queue
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Deque, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import dccex_serial as dcc
from services.pi_services import drive_guardian as dg
from services.pi_services import kitt_mute as km
from services.pi_services import link_decode as ld
from services.pi_services import link_tap as lt
from services.pi_services import prog_reader as pr
from services.pi_services import supervised_lap as sl

REPO = sl.REPO
DEFAULT_LOG = REPO / "services" / "data" / "supervised_drives.log"

APPROVED = "2026-12-11"   # the owner approved the drive's commands, locos and limits on this date


@dataclass(frozen=True)
class DriveLimits:
    """One loco's owner-approved drive limits. Changing any of them needs the owner's say-so."""
    cap: int                        # the top speed step (of 126)
    notch: int                      # steps per Up or Down press
    mute_function: Optional[int]    # the decoder's checked mute function; None: no mute commands at all
    approved: str                   # the date the owner approved these limits
    owner_words: str                # what the owner said


DRIVE_LIMITS: Dict[int, DriveLimits] = {
    # <t 6313 24 1> is speed byte 0x80|25: step 24, the same step as the lap's FWD(25). F8 is the Tsunami2's
    # mute, read from the decoder.
    6313: DriveLimits(24, 4, sl.MUTE_FUNCTION, "2026-12-11", "Approve all, build"),
    # 15 notches of 4 to step 60 (speed byte 0x80|61). 645's functions have not been read from its decoder:
    # no mute, and the stop sequence's F0/F1/F2 off commands (the lap's) are unverified for it.
    645: DriveLimits(60, 4, None, "2026-12-11",
                     "645 is on the track not 6313. allow for changing speed up to 60. shorts will be addressed. "
                     "right now turnouts set to not short."),
}
DRIVE_LOCO = 6313         # the default loco (--loco's default is the lap's, 6313)
NOTCH = DRIVE_LIMITS[DRIVE_LOCO].notch
SPEED_CAP = DRIVE_LIMITS[DRIVE_LOCO].cap
MOMENTUM_ARGS = "120 56"  # the lap's own momentum (myAutomation.ino): gentle speed changes
MOMENTUM = f"<m {DRIVE_LOCO} {MOMENTUM_ARGS}>"

TICK_S = 0.1              # the drive loop reads the CSB1 and the keys this often
MOMENTUM_READ_S = 1.0     # after <m ...>, read this long for a <X> refusal
GO_REPLY_S = 2.0          # GO's <t LOCO 0 1> must be answered within this
CONFIRM_S = 1.0           # every other <t> must be answered within this
UP_EVERY_S = 1.0          # at most one notch faster per this many seconds
ATTENTION_WARN_S = 15.0   # moving with no Enter and no speed key: beep
ATTENTION_STOP_S = 20.0   # ... then ease to 0, power on
ATTENTION_ABORT_S = 25.0  # speed 0 sent but the CSB1 still reports a step above 0, no key: stop sequence
IDLE_LIMIT_S = 300.0      # at speed 0 this long: finish
SESSION_LIMIT_S = 600.0   # the whole drive, from GO
NO_SPEEDUP_LAST_S = 30.0  # no Up in the session's last 30 s
FINISH_SETTLE_S = 1.0     # q: after step 0 is reported, wait this long before the stop sequence
FINISH_WAIT_S = 3.0       # q: if step 0 is never reported, run the stop sequence this long after <t LOCO 0 1>
STALL_LIMIT_S = 2.0       # the watchdog interrupts the main thread when the loop has not ticked for this long
OUTPUT_QUEUE_MAX = 256    # lines waiting for the terminal; more are dropped
GUARDIAN_READY_S = 10.0   # a live drive waits this long for its guardian's READY before it sends anything
OOM_SCORE_ADJ = "500"     # a live drive asks the out-of-memory killer to pick it before its guardian

log = logging.getLogger("kitt.supervised_drive")

# The drive's own logger: it never writes to the terminal. A stop command that fails is logged here, inside
# the stop sequence, so a stalled terminal (stderr) must not be able to block it. Failures reach the
# operator through the non-blocking output queue, and the result goes to the drive log.
quiet_log = logging.getLogger("kitt.supervised_drive.run")
quiet_log.addHandler(logging.NullHandler())
quiet_log.propagate = False


# ---- commands ------------------------------------------------------------------------------------------


def speed_command(loco: int, step: int) -> str:
    """The exact forward speed command, in throttle_modes.cmd_speed's format."""
    return f"<t {loco} {step} 1>"


@dataclass(frozen=True)
class DrivePlan:
    """Every command a supervised drive may send. Exact strings only, never a pattern."""
    loco: int
    cap: int
    notch: int
    speeds: Tuple[Tuple[int, str], ...]   # (step, "<t LOCO step 1>") for step 0, notch, ..., cap
    momentum: str
    lap: sl.LapPlan                       # power, clear, stop and mute commands; .commands is the drive's set
    commands: FrozenSet[str]

    @property
    def steps(self) -> Tuple[int, ...]:
        return tuple(step for step, _ in self.speeds)

    def speed(self, step: int) -> str:
        """The command for ``step``. Raises ValueError for anything but 0, notch, ..., cap."""
        for known, command in self.speeds:
            if known == step:
                return command
        raise ValueError(f"step {step!r} is not a drive speed")


def _drive_loco(loco) -> Optional[int]:
    """``loco`` if it may be driven (a key of DRIVE_LIMITS), else None. A bool or a string never matches."""
    if isinstance(loco, bool) or not isinstance(loco, int) or loco not in DRIVE_LIMITS:
        return None
    return loco


def drive_locos_text() -> str:
    return " and ".join(f"{loco} (up to step {limits.cap})" for loco, limits in DRIVE_LIMITS.items())


def drive_plan(loco: int = DRIVE_LOCO) -> DrivePlan:
    """The drive's commands for ``loco``, a key of DRIVE_LIMITS (6313 or 645). The new strings are
    <t LOCO N 1> for N = 0, notch, ..., cap and <m LOCO 120 56>; everything else is the lap's set for that loco
    (clear and stop sequences, <1 MAIN>, the mute pair if the loco has a checked mute function) without the
    lap's start. Never </ START>, </ RESERVE>, a turnout, reverse or a step above the loco's cap."""
    if _drive_loco(loco) is None:
        raise ValueError(f"the supervised drive runs loco {drive_locos_text()} only, not {loco!r}")
    limits = DRIVE_LIMITS[loco]
    base = sl.lap_plan(loco, limits.mute_function)
    momentum = f"<m {loco} {MOMENTUM_ARGS}>"
    speeds = tuple((step, speed_command(loco, step)) for step in range(0, limits.cap + 1, limits.notch))
    commands = frozenset(c for c in (sl.POWER_ON, base.mute_on, base.mute_off, momentum)
                         + base.clear_sequence + base.stop_sequence + tuple(c for _, c in speeds) if c)
    lap = dataclasses.replace(base, start="", commands=commands)   # never starts the lap; never sends .reserve
    return DrivePlan(loco, limits.cap, limits.notch, speeds, momentum, lap, commands)


DRIVE_PLAN = drive_plan()   # loco 6313
DRIVE_PLANS: Dict[int, DrivePlan] = {loco: drive_plan(loco) for loco in DRIVE_LIMITS}


# ---- refusals and preflight ----------------------------------------------------------------------------


def _is_tty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except Exception:
        return False


# Parent processes that mean the keyboard may not be at the layout: an SSH or mosh login, or a tmux or screen
# session (one started at the Pi can later be attached from another computer).
REMOTE_PARENTS = frozenset({"sshd", "sshd-session", "sshd-auth", "dropbear", "mosh-server",
                            "tmux", "tmux: server", "screen", "SCREEN"})
_REMOTE_ENV = ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "TMUX", "STY")
_MAX_ANCESTORS = 64


def _stat(proc: pathlib.Path, pid: int) -> Tuple[str, int]:
    """(comm, ppid) from /proc/<pid>/stat. The name is between the first "(" and the last ")"."""
    text = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    comm = text[text.index("(") + 1:text.rindex(")")]
    return comm, int(text[text.rindex(")") + 1:].split()[1])


def remote_ancestor(pid: Optional[int] = None, proc="/proc") -> Optional[str]:
    """The name of the first parent process in REMOTE_PARENTS (sshd, tmux, ...), or None. Walks
    /proc/<pid>/stat up to init; reads /proc only. If this program's own entry cannot be read, the answer
    is "unknown" (refused), because then nothing shows that the keyboard is at the layout."""
    proc = pathlib.Path(proc)
    pid = os.getpid() if pid is None else pid
    seen = set()
    first = True
    while pid > 1 and pid not in seen and len(seen) < _MAX_ANCESTORS:
        seen.add(pid)
        try:
            comm, ppid = _stat(proc, pid)
        except (OSError, ValueError, IndexError):
            return "unknown (could not read /proc)" if first else None   # a parent that just exited: stop
        if comm in REMOTE_PARENTS:
            return comm
        first = False
        pid = ppid
    return None


def refusal(args, environ, stdin, stdout, remote: Optional[Callable[[], Optional[str]]] = None) -> Optional[str]:
    """Why this drive may not run, or None. Checks the command line, the environment and this program's
    parent processes (remote_ancestor, from /proc): opens no device."""
    if not (_is_tty(stdin) and _is_tty(stdout)):
        return "the supervised drive needs a terminal for both input and output: a person must type every answer"
    found = next((name for name in _REMOTE_ENV if environ.get(name)), None)
    if found is None:
        parent = (remote_ancestor if remote is None else remote)()
        if parent:
            found = f"{parent} among this program's parent processes"
    else:
        found = f"{found} is set"
    if found:
        return (f"the supervised drive does not run over SSH or inside tmux or screen ({found}): run it from a "
                "terminal at the layout, where you can see the whole oval")
    if getattr(args, "layout", "test") != "test":
        return "--layout full is refused: the supervised drive is for the test track only"
    if getattr(args, "checked", False):
        return "--checked is refused: every checklist item must be typed"
    loco = getattr(args, "loco", DRIVE_LOCO)
    if _drive_loco(loco) is None:
        return f"the supervised drive runs loco {drive_locos_text()} only (not {loco})"
    return None


def port_refusal(port: str, holders: Callable[[str], List[str]] = pr.port_holders) -> Optional[str]:
    """Why the port cannot be used, or None. Reads /proc only: the device is not opened."""
    names = holders(port)
    if names:
        return f"{port} is held by {', '.join(sorted(set(names)))}: close it first"
    return None


def checklist(loco: int = DRIVE_LOCO) -> Tuple[str, ...]:
    """The typed checklist for a drive with ``loco``. One item per line, each answered Y on its own."""
    return (
        f"Loco {loco} is on the main loop, stopped, and facing the way it should go (the drive runs forward "
        "only).",
        "Turnouts 1 and 2 are closed and the main loop is lined, with both turnouts of each bypass pair matching "
        "(check by eye). The drive never sets or moves a turnout.",
        # The owner, 2026-12-11: "shorts will be addressed. right now turnouts set to not short." (B5 shorted
        # with T3/T4 closed and B6 with T3/T4 thrown; not fixed yet.)
        "The turnouts are set so nothing shorts (check by eye): the B5/B6 shorts are not fixed yet.",
        "The main loop is clear of people, hands, tools and other trains.",
        "You can see the whole oval from this keyboard.",
        "You can reach the track power cut. If you pull track power by hand, press Ctrl-C before you restore it: "
        "the CSB1 keeps the last speed.",
    )


CHECKLIST = checklist(DRIVE_LOCO)


def drive_preflight(ask: sl.Ask, say: Callable[[str], None], *, name: Optional[str] = None,
                    mute_saved: Optional[bool] = None,
                    plan: Optional[DrivePlan] = None) -> Tuple[List[str], Optional[bool]]:
    """Name, mute and the checklist, one item at a time. Returns (names, mute). Raises Aborted. Opens nothing.
    Every question is asked with nothing typed in: an empty answer cancels. A loco with no known mute function
    gets no mute question, and mute is None."""
    plan = DRIVE_PLAN if plan is None else plan
    if name is not None and name.strip() and name.strip().lower() != "unknown":
        names = [name.strip()]
    else:
        names = [sl._name(ask, "Your name: ")]
    if plan.lap.mute_function is None:
        mute = None
        say(f"No mute function known for loco {plan.loco}: no mute command is sent, and KITT LINK's MUTE button "
            "does not reach this drive.")
    else:
        saved = "" if mute_saved is None else f" (saved setting: {'Y' if mute_saved else 'N'})"
        answer = ask(f"Mute loco {plan.loco}'s sound for this drive{saved}? Type Y or N: ", "").strip().lower()
        if answer in ("y", "yes"):
            mute = True
        elif answer in ("n", "no"):
            mute = False
        else:
            raise sl.Aborted("answer Y or N to mute")
    items = checklist(plan.loco)
    say(sl.bullets("Checklist: type Y to each item, one at a time.", items))
    for number, item in enumerate(items, 1):
        if ask(f"{number}. {item} (Y/N): ", "").strip().lower() not in ("y", "yes"):
            raise sl.Aborted(f"checklist item {number} not confirmed")
    return names, mute


def on_prompt(loco: int = DRIVE_LOCO) -> str:
    return f"Type ON to switch on track power for the supervised drive with loco {loco} (anything else cancels): "


def go_prompt(loco: int = DRIVE_LOCO) -> str:
    return (f"Type GO to send speed 0 forward to loco {loco} and start driving. The train does not move until "
            "you press Up (anything else cancels): ")


KEYS_HELP = ("Keys: Up or + faster (one notch a second), Down or - slower, SPACE or 0 stop, Enter still "
             "watching, q finish. Ctrl-C: EMERGENCY stop and track power off.")


# ---- terminal ------------------------------------------------------------------------------------------

KEY_UP, KEY_DOWN, KEY_STOP, KEY_ENTER, KEY_FINISH = "up", "down", "stop", "enter", "finish"
_SINGLE_KEYS = {b"+": KEY_UP, b"-": KEY_DOWN, b" ": KEY_STOP, b"0": KEY_STOP, b"\r": KEY_ENTER, b"\n": KEY_ENTER,
                b"q": KEY_FINISH, b"Q": KEY_FINISH}
_ESCAPES = {b"\x1b[A": KEY_UP, b"\x1bOA": KEY_UP, b"\x1b[B": KEY_DOWN, b"\x1bOB": KEY_DOWN}
_MAX_PARTIAL = 16


def parse_keys(data: bytes) -> Tuple[List[str], bytes]:
    """The drive keys in ``data``, and an unfinished escape sequence to keep for the next read. Other keys
    and escape sequences are ignored."""
    keys: List[str] = []
    i = 0
    while i < len(data):
        byte = data[i:i + 1]
        if byte == b"\x1b":
            if i + 1 >= len(data):
                return keys, data[i:]
            if data[i + 1:i + 2] in (b"[", b"O"):
                j = i + 2
                while j < len(data) and not 0x40 <= data[j] <= 0x7E:
                    j += 1
                if j >= len(data):
                    rest = data[i:]
                    return keys, rest if len(rest) <= _MAX_PARTIAL else b""
                key = _ESCAPES.get(data[i:j + 1])
                if key:
                    keys.append(key)
                i = j + 1
                continue
            i += 1    # a lone ESC: ignored
            continue
        key = _SINGLE_KEYS.get(byte)
        if key:
            keys.append(key)
        i += 1
    return keys, b""


class TerminalKeys:
    """Reads the drive keys from the terminal without waiting. EOF (the terminal went away) raises EOFError."""

    def __init__(self, fd: int) -> None:
        self._fd = fd
        self._rest = b""

    def read(self) -> List[str]:
        keys: List[str] = []
        while True:
            readable, _, _ = select.select([self._fd], [], [], 0)
            if not readable:
                return keys
            data = os.read(self._fd, 64)
            if not data:
                raise EOFError("the terminal closed")
            more, self._rest = parse_keys(self._rest + data)
            keys.extend(more)


VDISABLE = b"\x00"   # _POSIX_VDISABLE on Linux: a control character set to this does nothing


def drive_termios(attrs: Sequence, termios_mod=None) -> list:
    """The drive's terminal mode, from the current one: keys arrive at once and are not echoed (no ICANON,
    no ECHO); Ctrl-C still sends SIGINT (ISIG kept); Ctrl-S and Ctrl-Q do nothing (no IXON, IXOFF), so output
    cannot be frozen; Ctrl-\\ and Ctrl-Z do nothing (VQUIT and VSUSP disabled)."""
    if termios_mod is None:
        import termios as termios_mod
    t = termios_mod
    new = [attrs[0], attrs[1], attrs[2], attrs[3], attrs[4], attrs[5], list(attrs[6])]
    new[0] &= ~(t.IXON | t.IXOFF)
    new[3] &= ~(t.ICANON | t.ECHO)
    new[3] |= t.ISIG
    cc = new[6]
    cc[t.VMIN] = 1
    cc[t.VTIME] = 0
    cc[t.VQUIT] = VDISABLE
    cc[t.VSUSP] = VDISABLE
    return new


class TerminalMode:
    """Puts the terminal in the drive's mode (drive_termios) and throws away keys typed before it
    (tcflush TCIFLUSH). The old mode is restored on exit, also when a signal arrives during the restore.
    restore() may be called again: it is idempotent."""

    def __init__(self, fd: int, termios_mod=None) -> None:
        if termios_mod is None:
            import termios as termios_mod
        self._fd = fd
        self._t = termios_mod
        self._saved = None

    def __enter__(self) -> "TerminalMode":
        saved = self._t.tcgetattr(self._fd)
        self._t.tcsetattr(self._fd, self._t.TCSANOW, drive_termios(saved, self._t))
        self._saved = saved
        try:
            self._t.tcflush(self._fd, self._t.TCIFLUSH)
        except BaseException:
            self.restore()
            raise
        return self

    def restore(self) -> None:
        saved, interrupted = self._saved, None
        if saved is None:
            return
        for _ in range(3):
            try:
                self._t.tcsetattr(self._fd, self._t.TCSANOW, saved)
                break
            except (KeyboardInterrupt, sl.Hangup) as exc:  # signals are ignored after the first: try again
                interrupted = exc
            except Exception:
                break
        self._saved = None
        if interrupted is not None:
            raise interrupted

    def __exit__(self, *exc) -> None:
        self.restore()


# ---- output and watchdog -------------------------------------------------------------------------------

CLEAR_LINE = "\r\x1b[K"


class OutputQueue:
    """The drive's say(): lines go on a bounded queue and a writer thread writes them to ``stream``. When
    the queue is full a line is dropped (counted in ``dropped``), so a hung or stopped terminal can never
    stop the drive loop, its timers or the stop sequence. status() redraws one line in place."""

    def __init__(self, stream, maxsize: int = OUTPUT_QUEUE_MAX) -> None:
        self._stream = stream
        self._q: "queue.Queue[str]" = queue.Queue(maxsize)
        self._closing = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status_shown = False
        self.dropped = 0

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._drain, name="drive-output", daemon=True)
            self._thread.start()

    def put(self, text: str) -> None:
        try:
            self._q.put_nowait(text)
        except queue.Full:
            self.dropped += 1

    def say(self, msg: str) -> None:
        prefix = CLEAR_LINE if self._status_shown else ""
        self._status_shown = False
        self.put(f"{prefix}{msg}\n")

    def status(self, line: str) -> None:
        self._status_shown = True
        self.put(f"{CLEAR_LINE}{line}")

    def wait_written(self, timeout_s: float) -> bool:
        """Wait up to ``timeout_s`` for every queued line to be written (before a prompt). False on timeout."""
        deadline = time.monotonic() + timeout_s
        with self._q.all_tasks_done:
            while self._q.unfinished_tasks:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._q.all_tasks_done.wait(left)
        return True

    def _drain(self) -> None:
        while True:
            try:
                item = self._q.get(timeout=0.1)
            except queue.Empty:
                if self._closing.is_set():
                    return
                continue
            try:
                self._stream.write(item)
                self._stream.flush()
            except Exception:
                pass
            finally:
                try:
                    self._q.task_done()
                except ValueError:   # a signal cut a put() short in the main thread: the count is off by one
                    pass

    def close(self, wait_s: float = 1.0) -> None:
        """Write what is queued, waiting at most ``wait_s``. Never blocks longer."""
        if self._status_shown:
            self.put("\n")
            self._status_shown = False
        self._closing.set()
        if self._thread is not None:
            self._thread.join(wait_s)


def _interrupt_main() -> None:
    signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)


class StallWatchdog:
    """Interrupts the main thread (SIGINT, the normal stop path) if beat() has not been called for
    ``limit_s``. Fires at most once."""

    def __init__(self, limit_s: float = STALL_LIMIT_S, *, clock: Callable[[], float] = time.monotonic,
                 fire: Callable[[], None] = _interrupt_main, poll_s: float = 0.1) -> None:
        self._limit = limit_s
        self._clock = clock
        self._fire = fire
        self._poll = poll_s
        self._last = clock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.fired = False

    def beat(self) -> None:
        self._last = self._clock()

    def start(self) -> None:
        self.beat()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="drive-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(1.0)

    def _run(self) -> None:
        while not self._stop.wait(self._poll):
            if self._clock() - self._last > self._limit:
                if self._stop.is_set():
                    return
                self.fired = True
                try:
                    self._fire()
                except Exception:
                    pass
                return


# ---- the simulated CSB1 --------------------------------------------------------------------------------

_SPEED_RE = re.compile(r"^<t (\d{1,5}) (\d{1,3}) ([01])>$")
_FUNCTION_RE = re.compile(r"^<F (\d{1,5}) (\d{1,2}) ([01])>$")


class FakeCSB1:
    """An in-process stand-in for the CSB1, for --simulate and the tests. It never opens a device. Like
    SupervisedSerialTransport it takes only the exact commands it was built with. It answers <1 MAIN> with
    <p1 MAIN>, <0> with <p0>, and a speed, function or emergency stop for the loco with an <l ...> line.

    For the tests: ``replies`` maps a command to the lines sent instead of the normal answer, ``silent``
    holds commands that get no answer, ``fail_on`` commands whose send raises LinkDown, ``inject()`` queues
    any line, and ``link_down`` makes reads raise LinkDown (the port went away)."""

    def __init__(self, allowed: Iterable[str], *, wait: Callable[[float], None] = time.sleep,
                 loco: int = DRIVE_LOCO) -> None:
        self._allowed = frozenset(allowed)
        self._wait = wait
        self.loco = loco
        self.queue: Deque[str] = collections.deque()
        self.sent: List[str] = []
        self.speed_byte = 0x80    # forward, stopped
        self.functions = 0
        self.power = False
        self.opened = self.closed = False
        self.replies: Dict[str, List[str]] = {}
        self.silent: set = set()
        self.fail_on: set = set()
        self.link_down = False

    def open(self) -> None:
        self.opened = True

    def close(self, unlock: bool = True) -> None:
        self.closed = True
        self.unlocked = unlock

    def fileno(self) -> Optional[int]:
        return None          # no port: nothing for a guardian to share

    def inject(self, line: str) -> None:
        self.queue.append(line)

    def send_command(self, command: str) -> None:
        if command not in self._allowed:
            raise dcc.CommandRefused(f"command not allowed in a supervised run: {command!r}")
        if not self.opened or self.closed:
            raise dcc.LinkDown("the simulated port is not open")
        if command in self.fail_on:
            raise dcc.LinkDown("simulated failure")
        self.sent.append(command)
        if command in self.replies:
            self.queue.extend(self.replies[command])
        elif command not in self.silent:
            self.queue.extend(self._answer(command))

    def _loco_line(self) -> str:
        return f"<l {self.loco} 0 {self.speed_byte} {self.functions}>"

    def _answer(self, command: str) -> List[str]:
        if command == sl.POWER_ON:
            self.power = True
            return ["<p1 MAIN>"]
        if command == sl.POWER_OFF:
            self.power = False
            return ["<p0>"]
        if command == sl.ESTOP_ALL:
            self.speed_byte = (self.speed_byte & 0x80) | 1
            return [self._loco_line()]
        match = _SPEED_RE.match(command)
        if match and int(match.group(1)) == self.loco:
            step, forward = int(match.group(2)), match.group(3) == "1"
            self.speed_byte = (0x80 if forward else 0) | (step + 1 if step else 0)
            return [self._loco_line()]
        match = _FUNCTION_RE.match(command)
        if match and int(match.group(1)) == self.loco:
            bit = 1 << int(match.group(2))
            self.functions = self.functions | bit if match.group(3) == "1" else self.functions & ~bit
            return [self._loco_line()]
        return []

    def read_line(self, timeout: float) -> Optional[str]:
        if self.link_down:
            raise dcc.LinkDown("serial port closed (EOF)")
        if self.queue:
            return self.queue.popleft()
        self._wait(timeout)
        return None


# ---- the drive -----------------------------------------------------------------------------------------


@dataclass
class _Pending:
    """A <t> waiting for the CSB1's answer."""
    command: str
    new: int
    lo: int
    hi: int
    deadline: float


class _NoKeys:
    def read(self) -> List[str]:
        return []


class SupervisedDrive(sl.SupervisedLap):
    """One supervised drive on a transport that can be opened. The start (restart wait, clear, ON, mute) and
    the stop sequence are SupervisedLap's; only the drive's exact commands (DrivePlan) can be sent."""

    HANDLED_SIGNALS = sl.RUN_SIGNALS + (signal.SIGQUIT,)   # SIGQUIT stops the drive like Ctrl-C

    def __init__(self, transport, *, ask: sl.Ask, say: Callable[[str], None], keys=None,
                 status: Optional[Callable[[str], None]] = None, terminal=None, watchdog=None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 logger: Optional[logging.Logger] = None, mute: Optional[bool] = None, control=None,
                 plan: Optional[DrivePlan] = None, columns: Optional[Callable[[], int]] = None) -> None:
        """keys: an object with read() -> list of KEY_* (TerminalKeys). status: draws the status line in place
        (OutputQueue.status); default: say. terminal: a context manager for the drive's terminal mode
        (TerminalMode), entered after GO. watchdog: a StallWatchdog, running while the drive loop runs.
        logger: default quiet_log, which never writes to the terminal. columns: the terminal's width, for
        the status line (default: shutil.get_terminal_size)."""
        self._dplan = DRIVE_PLAN if plan is None else plan

        def typed(prompt: str, default: str = "") -> str:
            return ask(prompt, "")     # never pre-type an answer

        super().__init__(transport, 0, ask=typed, say=say, clock=clock, sleep=sleep, logger=logger or quiet_log,
                         mute=mute, control=control, plan=self._dplan.lap)
        self._columns = columns if columns is not None else (lambda: shutil.get_terminal_size((80, 24)).columns)
        self._keys = keys if keys is not None else _NoKeys()
        self._status_out = status
        self._terminal = terminal if terminal is not None else contextlib.nullcontext()
        self._watchdog = watchdog
        self.target = 0               # the speed asked for by the keys and timers
        self.commanded = 0            # the last <t> sent
        self.step = 0                 # the last step the CSB1 reported
        self.top_step = 0             # the highest step the CSB1 confirmed
        self.last_report = ""         # the last <l 6313 ...> line
        self.ended_by = ""
        self._pending: Optional[_Pending] = None
        self._range_hi = 0            # with no <t> awaited: the highest step the CSB1 may report without a stop
        self._mute_quiet_until: Optional[float] = None
        self._last_status: Optional[str] = None

    # -- output

    def _say(self, msg: str) -> None:
        """Like the lap's, but a Ctrl-C or other stop signal that lands while a line is written is never
        swallowed: only ordinary errors (a closed terminal, a broken pipe) are ignored."""
        try:
            self._say_raw(msg)
        except Exception:
            pass
        self._last_status = None      # the status line was overwritten: draw it again
        self._raise_if_signalled()

    def _raise_if_signalled(self) -> None:
        """If a stop signal arrived but its exception was caught and dropped somewhere (output code, a
        library), raise it again, so the stop sequence runs. Not once the stop sequence has begun."""
        signals = self._run_signals
        if signals is None or signals.caught is None or self._stopping:
            return
        if signals.caught == signal.SIGINT:
            raise KeyboardInterrupt
        raise sl.Hangup(signal.Signals(signals.caught).name)

    _STATUS_HELP = (" | Up faster  Down slower  SPACE stop  Enter still-watching  q finish  Ctrl-C EMERGENCY",
                    " | Ctrl-C EMERGENCY", "")

    def _status_text(self, now: float, end: float) -> str:
        """The status line, fitted to the terminal so the in-place redraw never wraps: the speed, the CSB1's
        last report and the time left, plus as much of the key help as fits (KEYS_HELP is shown once at
        the start)."""
        left = max(0, int(end - now + 0.999))
        to = f" (to {self.target})" if self.target != self.step else ""
        core = (f"{self._dplan.loco} speed {self.step}/{self._dplan.cap} FWD{to} | CSB1 {self.last_report or '-'} | "
                f"{left // 60}:{left % 60:02d} left")
        try:
            width = int(self._columns()) - 1     # never the last column: some terminals wrap there
        except Exception:
            width = 79
        width = max(width, 20)
        for help_text in self._STATUS_HELP:
            if len(core) + len(help_text) <= width:
                return core + help_text
        return core[:width]

    def _draw_status(self, now: float, end: float) -> None:
        text = self._status_text(now, end)
        if text == self._last_status:
            return
        try:
            (self._status_out or self._say_raw)(text)
        except Exception:
            pass
        self._last_status = text
        self._raise_if_signalled()

    # -- checks on every CSB1 line after power-on

    def _check_line(self, line: str) -> None:
        """Raises Aborted (the stop sequence then runs) on a fault, power off, restart, refusal, or a speed
        report that does not match what was sent. Settles a pending speed confirmation."""
        if sl.FaultWatch.is_fault(line):
            raise sl.Aborted(f"the CSB1 reported a track fault: {line}")
        if line.startswith("<p0"):
            raise sl.Aborted("the CSB1 reported track power off")
        if line.startswith(sl.RESTART_MARKERS[:2]):
            raise sl.Aborted("the CSB1 restarted")
        if line.startswith("<X"):
            raise sl.Aborted("the CSB1 refused a command (<X>)")
        state = ld.parse_loco(line)
        if state is None or state.cab != self._dplan.loco:
            return
        self.last_report = line
        if state.estop:
            raise sl.Aborted(f"the CSB1 reported loco {state.cab} emergency-stopped ({line})")
        if not state.forward:
            raise sl.Aborted(f"the CSB1 reported loco {state.cab} in reverse ({line})")
        if state.speed_step > self._dplan.cap:
            raise sl.Aborted(f"the CSB1 reported step {state.speed_step}, above the cap of {self._dplan.cap}")
        pending = self._pending
        if pending is not None:
            if not pending.lo <= state.speed_step <= pending.hi:
                raise sl.Aborted(f"the CSB1 answered {pending.command} with step {state.speed_step}, not "
                                 f"{pending.lo} to {pending.hi} ({line})")
            self._pending = None
            self._settle(state.speed_step)
            return
        if state.speed_step > self._range_hi:
            raise sl.Aborted(f"the CSB1 reported step {state.speed_step}, faster than anything sent ({line})")
        self._settle(state.speed_step)
        self._mute_quiet_until = None    # the answer to a mute change has come back

    def _settle(self, step: int) -> None:
        """Take a report of ``step`` with no <t> awaited. From now on the CSB1 may report at most this step
        or the speed last sent, whichever is higher: a ramp may only come down towards the speed sent, never
        go back up. So a loco that speeds up with no command from this program stops the drive."""
        self.step = step
        self.top_step = max(self.top_step, step)
        self._range_hi = max(self.commanded, step)

    # -- the steps after power-on

    def _set_momentum(self) -> None:
        self._send(self._dplan.momentum)
        lines = self._read_for(MOMENTUM_READ_S, stop_when=lambda line: line.startswith("<X"))
        if any(line.startswith("<X") for line in lines):
            raise sl.Aborted(f"the CSB1 refused {self._dplan.momentum} (<X>); the drive was not started")
        for line in lines:
            if sl.FaultWatch.is_fault(line) or line.startswith("<p0"):
                raise sl.Aborted(f"the CSB1 reported {line} before GO")

    def _go(self) -> None:
        """<t 6313 0 1>: must be answered forward, step 0, within GO_REPLY_S. The train does not move."""
        command = self._dplan.speed(0)
        self._send(command)
        evidence = f"<l {self._dplan.loco} "
        lines = self._read_for(GO_REPLY_S, stop_when=lambda line: line.startswith(evidence) or line.startswith("<X"))
        for line in lines:
            if sl.FaultWatch.is_fault(line) or line.startswith("<p0") or line.startswith("<X"):
                raise sl.Aborted(f"the CSB1 answered {command} with {line}")
        reply = next((line for line in lines if line.startswith(evidence)), None)
        if reply is None:
            raise sl.Aborted(f"no <l {self._dplan.loco} ...> answer to {command} within {GO_REPLY_S:.0f} s")
        state = ld.parse_loco(reply)
        if state is None or state.estop or not state.forward or state.speed_step != 0:
            raise sl.Aborted(f"the CSB1 answered {command} with {reply}, not forward at step 0")
        self.last_report = reply
        self.target = self.commanded = self.step = 0
        self._range_hi = 0

    def _apply_mute(self) -> None:
        """A MUTE button press is held back while a speed answer is awaited, and no <t> is sent for
        CONFIRM_S after a mute change (or until its <l ...> answer), so one answer cannot stand in for the
        other."""
        if self._pending is not None:
            return
        before = len(self.sent)
        super()._apply_mute()
        if len(self.sent) != before:
            self._mute_quiet_until = self._clock() + CONFIRM_S

    def _send_speed(self, now: float) -> None:
        """Send the target if it changed and nothing is awaited. One <t> at a time."""
        if self._pending is not None or self.target == self.commanded:
            return
        if self._mute_quiet_until is not None:
            if now < self._mute_quiet_until:
                return
            self._mute_quiet_until = None
        new, old = self.target, self.commanded
        command = self._dplan.speed(new)
        lo, hi = min(new, old, self.step), max(new, old, self.step)
        self._send(command)
        self.commanded = new
        self._pending = _Pending(command, new, lo, hi, now + CONFIRM_S)

    def _check_guardian(self) -> None:
        """A live drive: raise GuardianLost if the guardian has stopped. A simulation has none."""
        check = getattr(self._t, "check", None)
        if check is not None:
            check()

    def stop(self) -> bool:
        """The lap's stop sequence. Once the CSB1 confirmed power off, the guardian is told it can exit without
        sending anything; otherwise it sends the stop sequence again when the port closes."""
        ok = super().stop()
        if ok and self.power_off_confirmed:
            release = getattr(self._t, "release", None)
            if release is not None:
                try:
                    release()
                except BaseException:
                    pass
        return ok

    def _send(self, command: str) -> None:
        """Every command but the stop sequence's: first check the guardian (so after ON is typed, power is not
        switched on without it)."""
        if not self._stopping:
            self._check_guardian()
        super()._send(command)

    def _run_open(self) -> str:
        self._check_guardian()
        self._power_on(on_prompt(self._dplan.loco), "")
        self._set_momentum()
        if self._ask(go_prompt(self._dplan.loco), "").strip() != "GO":
            raise sl.Aborted("GO not typed")
        self._go()
        self._live = True
        self._say(f"The CSB1 answered {self.last_report}: loco {self._dplan.loco} forward, speed 0. Driving.")
        self.ended_by = self._drive_keys()
        self._say(f"{self.ended_by[:1].upper()}{self.ended_by[1:]}. Running the stop sequence.")
        ok = self.stop()
        if not (ok and self.power_off_confirmed):
            return "stop not confirmed"
        return f"completed: {self.ended_by}"

    def _drive_keys(self) -> str:
        with self._terminal:      # drive mode, keys typed before GO thrown away; restored on every path
            if self._watchdog is not None:
                self._watchdog.start()
            try:
                return self._loop()
            finally:
                if self._watchdog is not None:
                    self._watchdog.stop()

    def _loop(self) -> str:
        start = self._clock()
        end = start + SESSION_LIMIT_S
        last_attention = start
        warned = False
        idle_since: Optional[float] = start
        last_up: Optional[float] = None
        finishing = ""
        zero_since: Optional[float] = None   # finishing: when <t 6313 0 1> was confirmed
        zero_seen: Optional[float] = None    # finishing: when step 0 was reported
        self._say(KEYS_HELP)
        self._apply_mute()
        while True:
            self._raise_if_signalled()
            if self._watchdog is not None:
                self._watchdog.beat()
            self._check_guardian()
            lines = self._read_for(TICK_S)
            for line in lines:
                self._check_line(line)
            now = self._clock()
            if self._pending is not None and now >= self._pending.deadline:
                raise sl.Aborted(f"no answer from the CSB1 to {self._pending.command} within {CONFIRM_S:.0f} s")

            for key in self._keys.read():
                if key == KEY_ENTER:
                    last_attention, warned = now, False
                    continue
                if finishing:
                    continue
                before = self.target
                if key == KEY_FINISH:
                    finishing = "finished with q"
                    self.target = 0
                elif key == KEY_STOP:
                    self.target = 0
                elif key == KEY_DOWN:
                    self.target = max(0, self.target - self._dplan.notch)
                elif key == KEY_UP:
                    if end - now <= NO_SPEEDUP_LAST_S:
                        self._say(f"  No speed-ups in the last {NO_SPEEDUP_LAST_S:.0f} s of the session.")
                    elif last_up is not None and now - last_up < UP_EVERY_S - 1e-6:
                        pass          # one notch a second: extra presses are dropped, not queued
                    elif self.target >= self._dplan.cap:
                        self._say(f"  Already at the top speed, step {self._dplan.cap}.")
                    else:
                        self.target += self._dplan.notch
                        last_up = now
                if self.target != before:
                    last_attention, warned = now, False

            # Moving: a speed asked for or sent, or a step above 0 still reported by the CSB1.
            moving = self.target > 0 or self.commanded > 0 or self.step > 0
            if moving:
                idle_since = None
                quiet = now - last_attention
                stale = self.target == 0 and self.commanded == 0 and self._pending is None and self.step > 0
                if quiet >= ATTENTION_ABORT_S and stale and not finishing:
                    raise sl.Aborted(f"no key for {ATTENTION_ABORT_S:.0f} s and the CSB1 still reports loco "
                                     f"{self._dplan.loco} at step {self.step} after speed 0 was sent")
                if quiet >= ATTENTION_STOP_S and self.target > 0:
                    self.target = 0
                    self._say(f"No key for {ATTENTION_STOP_S:.0f} s: easing loco {self._dplan.loco} to a stop. "
                              "Track power stays on. Press Up to carry on.")
                elif quiet >= ATTENTION_WARN_S and not warned and not finishing:
                    warned = True
                    if self.target > 0:
                        self._say(f"\aStill watching? Press Enter. Loco {self._dplan.loco} eases to a stop in "
                                  f"{ATTENTION_STOP_S - ATTENTION_WARN_S:.0f} s.")
                    else:
                        self._say(f"\aStill watching? Press Enter. The CSB1 last reported loco {self._dplan.loco} "
                                  f"at step {self.step}, not 0. With no key, the stop sequence runs in "
                                  f"{ATTENTION_ABORT_S - ATTENTION_WARN_S:.0f} s.")
            elif idle_since is None:
                idle_since = now
            if not finishing:
                if idle_since is not None and now - idle_since >= IDLE_LIMIT_S:
                    finishing = f"finished after {IDLE_LIMIT_S / 60:.0f} min at speed 0"
                elif now >= end:
                    finishing = f"finished: the {SESSION_LIMIT_S / 60:.0f} min session limit"
            if finishing:
                self.target = 0
                if self.commanded == 0 and self._pending is None:
                    if zero_since is None:
                        zero_since = now
                    if self.step == 0 and zero_seen is None:
                        zero_seen = now
                    if zero_seen is not None and now - zero_seen >= FINISH_SETTLE_S:
                        return finishing
                    if now - zero_since >= FINISH_WAIT_S:
                        return finishing

            self._send_speed(now)
            self._apply_mute()
            self._draw_status(now, end)


# ---- log -----------------------------------------------------------------------------------------------


def append_drive_log(path, *, mode: str, names: Sequence[str], result: str, top_step: int, duration_s: float,
                     power_off_confirmed: Optional[bool], loco: int = DRIVE_LOCO, cap: int = SPEED_CAP,
                     wall: Callable[[], dt.datetime] = dt.datetime.now) -> None:
    """One line per drive, in its own file (never the lap log, so lap statistics are not changed)."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    confirmed = "n/a" if power_off_confirmed is None else ("yes" if power_off_confirmed else "no")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{wall().isoformat(timespec='seconds')} mode={mode} operators={'+'.join(names) or '?'} "
                 f"loco={loco} cap={cap} top_step={top_step} duration_s={duration_s:.0f} result={result} "
                 f"power_off_confirmed={confirmed}\n")


# ---- command line --------------------------------------------------------------------------------------


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _site(args) -> Tuple[str, int, float]:
    """(port, baud, command timeout) from --port and --baud, else from the dispatch map. Opens nothing."""
    from services.pi_services import dispatch_map as dm
    dmap = dm.load_map(args.map, dm.load_sketch_manifest())
    port = getattr(args, "port", None) or dmap.site.csb1_port
    baud = getattr(args, "baud", None) or dmap.site.csb1_baud
    return port, baud, dmap.site.command_timeout_s


class SoleOwnerPort:
    """Wraps the drive's serial link: after the exclusive open, checks that no other program has the port.

    The first holder check runs before the checklist, minutes before the port opens. A program that opens
    the port in that gap and does not use flock (DecoderPro, a serial monitor, a browser's Web Serial) is
    not shut out by the drive's flock, and TIOCEXCL refuses only opens made after it is set. Once TIOCEXCL
    is held nothing new can open the port, so a check right after the open closes the gap. If another
    holder is found, the port is closed again and open() raises TransportError: nothing is sent."""

    def __init__(self, inner, port: str, holders: Callable[[str], List[str]]) -> None:
        self.inner = inner
        self._port = port
        self._holders = holders

    def open(self) -> None:
        self.inner.open()
        try:
            names = self._holders(self._port)
        except BaseException:
            self.inner.close()
            raise
        if names:
            self.inner.close()
            raise dcc.TransportError(f"{self._port} is also held by {', '.join(sorted(set(names)))}, so the "
                                     "drive closed it again: close that program first")

    def close(self, unlock: bool = True) -> None:
        self.inner.close(unlock=unlock)

    def fileno(self):
        return self.inner.fileno()

    def send_command(self, command: str) -> None:
        self.inner.send_command(command)

    def read_line(self, timeout: float) -> Optional[str]:
        return self.inner.read_line(timeout)


class GuardianLost(sl.Aborted):
    """The drive's guardian is not running: the drive stops."""


def spawn_guardian(port_fd: int, control_fd: int, loco: int, log_path) -> subprocess.Popen:
    """Start drive_guardian with the drive's open port and its end of the control socket (pass_fds: nothing is
    opened). Its own session, so Ctrl-C and closing the terminal window do not reach it; stdin closed; stderr
    is the drive's terminal, for its takeover message."""
    command = [sys.executable, "-m", "services.pi_services.drive_guardian", "--port-fd", str(port_fd),
               "--control-fd", str(control_fd), "--loco", str(loco)]
    if log_path is not None:
        command += ["--log", str(log_path)]
    return subprocess.Popen(command, cwd=str(REPO), pass_fds=(port_fd, control_fd), close_fds=True,
                            start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)


class GuardedPort:
    """Wraps the drive's live link (SoleOwnerPort) with its guardian (drive_guardian.py).

    open(): opens the port and checks for other holders (SoleOwnerPort), then starts the guardian with the open
    port and waits for its READY. If the guardian does not start, the port is closed again and nothing is sent.
    check(): raises GuardianLost if the guardian has stopped. release(): tells the guardian the drive's own stop
    was confirmed, so it exits without sending anything. close(): closes the port and the control socket. If
    release() was not called, or the drive dies at any point after open(), the guardian sends the stop
    sequence."""

    def __init__(self, inner, loco: int, log_path=None, *,
                 launcher: Optional[Callable[[int, int, int, object], object]] = None,
                 ready_s: float = GUARDIAN_READY_S, proc_root: str = "/proc") -> None:
        self.inner = inner
        self._proc_root = proc_root
        self._loco = loco
        self._log_path = log_path
        self._launcher = launcher if launcher is not None else spawn_guardian
        self._ready_s = ready_s
        self._control: Optional[socket.socket] = None
        self.proc = None
        self.released = False
        self.stopped = False      # check() found the guardian stopped (SIGSTOP): it can do nothing useful

    def open(self) -> None:
        self.inner.open()
        try:
            self._start_guardian()
        except BaseException:
            self._kill_guardian()
            self.inner.close()
            raise

    def _start_guardian(self) -> None:
        port_fd = self.inner.fileno()
        mine, theirs = socket.socketpair()
        self._control = mine
        try:
            self.proc = self._launcher(port_fd, theirs.fileno(), self._loco, self._log_path)
        except (OSError, subprocess.SubprocessError) as exc:
            raise dcc.TransportError(f"the drive guardian could not start ({exc}), so the drive closed the port "
                                     "again") from exc
        finally:
            theirs.close()
        ready, _, _ = select.select([mine], [], [], self._ready_s)
        data = mine.recv(16) if ready else b""
        if dg.READY not in data:
            raise dcc.TransportError(f"the drive guardian did not report ready within {self._ready_s:.0f} s, so "
                                     "the drive closed the port again")
        _raise_own_oom_score()

    def _kill_guardian(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except BaseException:
                pass
        if self._control is not None:
            try:
                self._control.close()
            except OSError:
                pass
            self._control = None

    def guardian_running(self) -> bool:
        proc = self.proc
        return proc is not None and proc.poll() is None

    def check(self) -> None:
        """Raise GuardianLost if the guardian has exited, or is stopped (SIGSTOP, state T or t in /proc)."""
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is not None:
            raise GuardianLost(f"the drive guardian stopped (exit {proc.returncode})")
        try:
            stat = pathlib.Path(self._proc_root, str(proc.pid), "stat").read_text(encoding="ascii", errors="replace")
            state = stat[stat.rindex(")") + 1:].split()[0]
        except (OSError, ValueError, IndexError):
            return              # it may have just exited: the next poll() sees that
        if state in ("T", "t"):
            self.stopped = True
            raise GuardianLost("the drive guardian is stopped (SIGSTOP), so it could not stop the train")

    def release(self) -> None:
        """The drive's own stop sequence ran and power off was confirmed. Never raises."""
        try:
            if self._control is not None:
                self._control.sendall(dg.RELEASE)
                self.released = True
        except OSError:
            pass

    def close(self) -> None:
        # Not released and the guardian still running: it is about to send the stop sequence on this same open
        # port, so leave the flock in place for it (TIOCEXCL also stays until its last close).
        unlock = self.released or self.stopped or not self.guardian_running()
        try:
            self.inner.close(unlock=unlock)
        finally:
            control, self._control = self._control, None
            if control is not None:
                try:
                    control.close()   # without RELEASE first, the guardian sends the stop sequence now
                except OSError:
                    pass
            proc = self.proc
            if proc is not None and (self.released or self.stopped):
                # Released, it exits at once. Stopped, it never would, and would keep the CSB1 in exclusive
                # mode. Either way it can do nothing useful: kill it if it has not exited within 1 s.
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                        proc.wait(timeout=1.0)
                    except BaseException:
                        pass
                except BaseException:
                    pass

    def fileno(self):
        return self.inner.fileno()

    def send_command(self, command: str) -> None:
        self.inner.send_command(command)

    def read_line(self, timeout: float) -> Optional[str]:
        return self.inner.read_line(timeout)


def _raise_own_oom_score(path: str = "/proc/self/oom_score_adj") -> None:
    """Best effort: if memory runs out, the kernel kills the drive (its guardian then stops the train) rather
    than the guardian. Raising one's own score needs no privilege."""
    try:
        with open(path, "w", encoding="ascii") as fh:
            fh.write(OOM_SCORE_ADJ)
    except OSError:
        pass


def live_transport(port: str, baud: int, command_timeout_s: float,
                   holders: Optional[Callable[[str], List[str]]] = None,
                   plan: Optional[DrivePlan] = None, log_path=None) -> GuardedPort:
    """The drive's real link to the CSB1, and the only place in this module that builds one.

    It takes only the drive's exact commands for its loco (plan.commands, default 6313's DRIVE_PLAN; approved
    by the owner on 2026-12-11),
    opens the port exclusively (flock plus TIOCEXCL: no other program can open it while the drive runs),
    checks right after the open that no other program already had it open (SoleOwnerPort), and copies every
    command and reply to KITT LINK. After the open it starts the drive guardian (GuardedPort), which stops
    the loco if this program dies without a confirmed stop. Building it opens nothing: SupervisedDrive.run()
    opens it. Its logger never writes to the terminal, so a stalled terminal cannot hold up a command."""
    holders = pr.port_holders if holders is None else holders
    plan = DRIVE_PLAN if plan is None else plan
    if DRIVE_PLANS.get(plan.loco) != plan:
        raise ValueError(f"not an approved drive plan: loco {plan.loco!r}")
    link = dcc.SupervisedSerialTransport(port, baud, command_timeout_s, allowed_commands=plan.commands,
                                         arm_live=True, exclusive=True, logger=quiet_log,
                                         tap=lt.LinkTap("csb1", program="lap_scheduler supervised --drive"))
    return GuardedPort(SoleOwnerPort(link, port, holders), plan.loco, log_path)


def cmd_drive(args, *, environ=None, holders: Optional[Callable[[str], List[str]]] = None) -> int:
    """`lap_scheduler supervised --drive [--simulate]`. Returns the exit code."""
    environ = os.environ if environ is None else environ
    holders = pr.port_holders if holders is None else holders
    why = refusal(args, environ, sys.stdin, sys.stdout)
    if why:
        _err(f"{why}. Nothing was opened.")
        return 2
    if getattr(args, "simulate", False):
        return _drive(args, None)
    site = _site(args)
    why = port_refusal(site[0], holders)
    if why:
        _err(f"{why}. Nothing was opened.")
        return 2
    return _drive(args, site, holders)


def guardian_warning(plan: DrivePlan) -> str:
    return (f"DRIVE GUARDIAN: if this program is killed or crashes, a separate guardian process sends the stop "
            f"sequence. It cannot help if the Pi loses power or hangs, the USB cable is pulled, both programs are "
            f"killed, or this program is frozen (SIGSTOP): then loco {plan.loco} keeps going at up to step "
            f"{plan.cap} until track power is cut. Keep a hand on the track power.")


def _banner(plan: DrivePlan, site: Optional[Tuple[str, int, float]]) -> None:
    if site is None:
        print(f"SUPERVISED DRIVE: loco {plan.loco}, forward only, top speed step {plan.cap} in notches of "
              f"{plan.notch}. No route, no turnouts.")
        print("Ctrl-C at any time: emergency stop and track power off.")
        print("SIMULATION: a stand-in for the CSB1 inside this program. No port or device is opened and no "
              "train moves.")
        return
    port, baud, _ = site
    print(f"SUPERVISED DRIVE: this drives the real train. Loco {plan.loco}, forward only, top speed step "
          f"{plan.cap} in notches of {plan.notch}. No route, no turnouts. Test track only.")
    print(f"CSB1 port: {port} at {baud} baud, opened by this program alone.")
    print("Ctrl-C at any time: emergency stop and track power off.")
    print(guardian_warning(plan))
    print("Nothing on the CSB1 stops the train if this Pi stops. If you cut power by hand, press Ctrl-C before you "
          "restore it.")


def _open_control(site, plan: Optional[DrivePlan] = None) -> Optional[km.ControlListener]:
    """Live only: listen for KITT LINK's MUTE button, as the supervised lap does. None if it cannot, and for a
    loco with no known mute function."""
    if site is None:
        return None          # a simulation never answers the MUTE button
    if plan is not None and plan.lap.mute_function is None:
        return None          # no mute function known for this loco: the MUTE button does not reach it
    control = km.ControlListener()
    try:
        control.open()
    except (km.ControlError, OSError) as exc:
        print(f"Note: KITT LINK's MUTE button cannot reach this drive ({exc}). The Mute answer below still works.")
        return None
    return control


def _drive(args, site: Optional[Tuple[str, int, float]],
           holders: Optional[Callable[[str], List[str]]] = None) -> int:
    """One drive. ``site`` is (port, baud, timeout) for a live drive, or None for --simulate. ``holders``
    lists the programs that have the port open; it is checked again right after the port opens."""
    live = site is not None
    plan = DRIVE_PLANS[getattr(args, "loco", DRIVE_LOCO)]    # refusal() has checked the loco
    note = "" if live else " (Simulated.)"
    _banner(plan, site)
    saved, problem = km.read_state(getattr(args, "mute_state", km.STATE_FILE))
    mute_saved = None if problem else saved.muted
    control = _open_control(site, plan)
    try:
        try:
            names, mute = drive_preflight(lambda prompt, default="": input(prompt), print, name=args.name,
                                          mute_saved=mute_saved, plan=plan)
        except (sl.Aborted, KeyboardInterrupt, EOFError) as exc:
            print(f"\nCancelled before the drive started: {exc or 'Ctrl-C'}. Nothing was opened or sent.")
            return 1
        if control is not None and mute is not None:
            control.poll()          # the typed answer replaces any MUTE press made before it
            try:
                km.write_state(mute, f"supervised drive ({names[0]})", args.mute_state)
            except OSError as exc:
                print(f"Note: the MUTE setting was not saved ({exc}).")

        out = OutputQueue(sys.stdout)
        out.start()

        def ask(prompt: str, default: str = "") -> str:
            out.wait_written(2.0)            # show what came before the question first
            return input(prompt)

        if live:
            transport = live_transport(*site, holders=holders, plan=plan,
                                       log_path=getattr(args, "drive_log", DEFAULT_LOG))
        else:
            transport = FakeCSB1(plan.commands, loco=plan.loco)    # simulation: in-process, nothing is opened
        fd = sys.stdin.fileno()
        terminal = TerminalMode(fd)
        watchdog = StallWatchdog()
        drive = SupervisedDrive(transport, ask=ask, say=out.say, status=out.status, keys=TerminalKeys(fd),
                                terminal=terminal, watchdog=watchdog, mute=mute, control=control, plan=plan)
        result, code = "error", 2
        began = time.monotonic()
        try:
            result = drive.run()
            code = 0 if result.startswith("completed") else 2
        except sl.Aborted as exc:
            result, code = f"stopped: {exc}", 1
            out.say(f"Drive stopped: {exc}.")
        except (KeyboardInterrupt, EOFError, sl.Hangup) as exc:
            if watchdog.fired:
                result, code = f"stopped: the drive loop stalled for {STALL_LIMIT_S:.0f} s", 2
                out.say(f"\nStopped: the drive loop stalled for {STALL_LIMIT_S:.0f} s.")
            else:
                result, code = f"stopped by operator ({type(exc).__name__}{': ' + str(exc) if str(exc) else ''})", 1
                out.say("\nStopped by the operator.")
        except (dcc.TransportError, OSError) as exc:
            result, code = f"error: {exc}", 2
            out.say(f"Link error: {exc}.")
        finally:
            watchdog.stop()
            try:
                terminal.restore()
            except BaseException:
                pass
            # The drive log first, then the terminal: a closed window (EIO) or a stalled terminal must not cost
            # the record of how the drive ended. The last lines go through the queue, which never blocks.
            final = ""
            if drive.opened:
                if drive.stop_ok and drive.power_off_confirmed:
                    final = f"The CSB1 confirmed track power is off.{note}"
                else:
                    result += "; stop not confirmed"
                    code = max(code, 2)
                    final = f"STOP NOT CONFIRMED: pull track power by hand and check the train.{note}"
            else:
                final = "The port was not opened; nothing was sent." if live else ""
            log_path = getattr(args, "drive_log", DEFAULT_LOG)
            try:
                append_drive_log(log_path, mode="live" if live else "simulate", names=names, result=result,
                                 top_step=drive.top_step, duration_s=time.monotonic() - began,
                                 power_off_confirmed=drive.power_off_confirmed if drive.opened else None,
                                 loco=plan.loco, cap=plan.cap)
            except OSError as exc:
                out.say(f"Could not write the drive log {log_path}: {exc}.")
                code = max(code, 2)
            if final:
                out.say(final)
            if out.dropped:
                out.say(f"Note: {out.dropped} output line(s) were dropped because the terminal was not keeping up.")
            out.close(1.0)
        return code
    finally:
        if control is not None:
            control.close()
