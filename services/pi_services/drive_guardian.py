"""Drive guardian: stops the supervised drive's loco if the drive program dies without a confirmed stop.

A live supervised drive (supervised_drive.py) starts one guardian right after it opens the CSB1 port, and
before it sends anything. The guardian never opens the port: it gets the drive's own open file through
subprocess pass_fds, so the drive's flock and exclusive mode (TIOCEXCL) stay held while either program has it,
and no other program can take the port in between. Nothing is re-opened, so the CSB1 cannot be reset.

    python3 -m services.pi_services.drive_guardian --port-fd N --control-fd M --loco 645 --log PATH

It is started by the drive only (spawn_guardian in supervised_drive.py); running it by hand does nothing useful.

The guardian and the drive share a control socket (a socketpair):

1. The guardian sends one "open" event to KITT LINK (so KITT LINK counts it as a tapped holder of the port, not
   an unknown program), then READY ("R"). The drive waits for READY (GUARDIAN_READY_S) before it sends
   anything, and cancels with nothing sent if it does not come.
2. While the drive runs, the guardian only waits on the control socket. It never reads or writes the port, so
   it cannot take the CSB1's replies away from the drive.
3. The drive sends RELEASE ("D") only after its own stop sequence ran and the CSB1 confirmed track power off.
   Then the guardian exits and sends nothing.
4. The control socket closes without RELEASE: the drive ended with no confirmed stop. That covers the drive
   being killed (SIGKILL, the out-of-memory killer), crashing, or finishing without confirmation. The kernel
   closes a dead program's end of the socket, so this needs nothing from the drive. The guardian then sends
   the drive's stop sequence for that loco, exactly (the lap's: </ KILL ALL>, <!>, a pause, <0>,
   </ FREE 1>, the momentum reset, bell, lights and horn off), reads 1 s for <p0>, and closes the port. Only
   then does it write one line to the drive log and say so on the terminal (time-limited, so a stalled terminal
   cannot keep it waiting).

The guardian ignores Ctrl-C, Ctrl-Z, SIGHUP (closing the terminal window), SIGTERM and SIGQUIT, and runs in its
own session, so the keys and signals that stop the drive leave it running to check the stop. Only SIGKILL
stops it. The drive checks on every tick that the guardian is still running, and runs its own stop sequence if
it is not.

Not covered: the Pi losing power or hanging, the USB cable pulled, the CSB1 freezing, both programs killed at
once, and the drive frozen while still alive (SIGSTOP from another program): the drive's own watchdog covers a
stalled loop, not a stopped process. A frozen (SIGSTOP) guardian is caught by the drive, which reads its state
from /proc on every tick.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import os
import pathlib
import re
import select
import signal
import socket
import sys
import termios
import threading
import time
from typing import Callable, List, Optional, Sequence, Tuple

from services.pi_services import link_tap as lt
from services.pi_services import supervised_lap as sl

READY = b"R"
RELEASE = b"D"
WRITE_TIMEOUT_S = 1.0         # each stop command must leave within this
POWER_OFF_CONFIRM_S = sl.POWER_OFF_CONFIRM_S
ESTOP_PAUSE_S = sl.ESTOP_PAUSE_S
PROGRAM = "drive_guardian"
SAY_TIMEOUT_S = 2.0           # the terminal message after a takeover is dropped if the terminal stalls this long

# Signals that stop the drive. The guardian must outlive them to check the stop.
IGNORED_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGTSTP,
                   signal.SIGTTIN, signal.SIGTTOU, signal.SIGPIPE)

_REPLY = re.compile(rb"<[^<>]*>")


def stop_sequence(loco: int) -> Tuple[Optional[str], ...]:
    """The drive's stop sequence for ``loco`` (PAUSE is None). Only approved drive locos."""
    from services.pi_services import supervised_drive as sd   # imported here: sd imports this module
    plan = sd.DRIVE_PLANS.get(loco) if not isinstance(loco, bool) else None
    if plan is None:
        raise ValueError(f"no approved supervised drive for loco {loco!r}")
    return tuple(plan.lap.stop_sequence)


def ignore_signals(signals: Sequence[int] = IGNORED_SIGNALS) -> None:
    for sig in signals:
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (OSError, ValueError):
            pass


class Guardian:
    """Waits for the drive, then either exits (released) or sends the stop sequence on the shared port."""

    def __init__(self, port_fd: int, control: socket.socket, loco: int, *, log_path=None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 wall: Callable[[], dt.datetime] = dt.datetime.now, tap=None,
                 say: Optional[Callable[[str], None]] = None) -> None:
        self._fd = port_fd
        self._control = control
        self.loco = loco
        self._stop = stop_sequence(loco)
        self._allowed = frozenset(c for c in self._stop if c is not None)
        self._log_path = log_path
        self._clock = clock
        self._sleep = sleep
        self._wall = wall
        self._tap = tap
        self._say = say if say is not None else _say_stderr
        self.sent: List[str] = []
        self.replies: List[str] = []
        self.failed: List[str] = []

    # -- waiting

    def _port_name(self) -> str:
        try:
            return os.readlink(f"/proc/self/fd/{self._fd}")
        except OSError:
            return "(the drive's port)"

    def wait(self) -> str:
        """Tell KITT LINK, send READY, then block until the drive releases ("released") or its end closes
        ("lost")."""
        lt.safe_emit(self._tap, "open", self._port_name(),
                     "drive guardian waiting: sends nothing unless the drive ends without a confirmed stop")
        try:
            self._control.sendall(READY)
        except OSError:
            return "lost"
        while True:
            try:
                data = self._control.recv(64)
            except InterruptedError:
                continue
            except OSError:
                return "lost"
            if not data:
                return "lost"
            if RELEASE in data:
                return "released"

    # -- taking over

    def take_over(self) -> bool:
        """Send the stop sequence and return whether the CSB1 confirmed track power off (<p0...>). Does not
        close the port: run() does, at once."""
        lt.safe_emit(self._tap, "open", self._port_name(),
                     "drive guardian: the drive ended without a confirmed stop; sending the stop sequence")
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)   # the drive's close may have unlocked it
        except OSError:
            pass
        try:   # replies the drive never read must not stand in for the answer to this <0>
            termios.tcflush(self._fd, termios.TCIFLUSH)
        except (termios.error, OSError):
            pass
        for command in self._stop:
            if command is None:
                try:
                    self._sleep(ESTOP_PAUSE_S)
                except BaseException:
                    pass
                continue
            try:
                self._write(command)
                self.sent.append(command)
                lt.safe_emit(self._tap, "tx", command)
            except OSError as exc:
                self.failed.append(command)
                lt.safe_emit(self._tap, "linkdown", command, f"guardian write failed: {exc}")
        if sl.POWER_OFF not in self.sent:
            return False
        return self._read_power_off(POWER_OFF_CONFIRM_S)

    def _write(self, command: str) -> None:
        if command not in self._allowed:
            raise OSError(f"not a stop command: {command!r}")
        data = command.encode("ascii")
        deadline = self._clock() + WRITE_TIMEOUT_S
        written = 0
        while written < len(data):
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise OSError(f"write timed out after {written} of {len(data)} bytes")
            _, writable, _ = select.select([], [self._fd], [], remaining)
            if not writable:
                continue
            try:
                written += os.write(self._fd, data[written:])
            except (BlockingIOError, InterruptedError):
                continue

    def _read_power_off(self, seconds: float) -> bool:
        buffer = b""
        deadline = self._clock() + seconds
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                return False
            try:
                readable, _, _ = select.select([self._fd], [], [], min(0.2, remaining))
            except InterruptedError:
                continue
            if not readable:
                continue
            try:
                chunk = os.read(self._fd, 512)
            except (BlockingIOError, InterruptedError):
                continue
            except OSError:
                return False
            if not chunk:
                return False
            buffer += chunk
            for match in _REPLY.finditer(buffer):
                line = match.group().decode("ascii", "replace")
                self.replies.append(line)
                lt.safe_emit(self._tap, "rx", line)
                if line.startswith("<p0"):
                    return True
            last = buffer.rfind(b">")
            if last >= 0:
                buffer = buffer[last + 1:]

    # -- the whole run

    def close_port(self) -> None:
        fd, self._fd = self._fd, -1
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
            lt.safe_emit(self._tap, "close", "", "drive guardian done")

    def run(self) -> int:
        """0: released, or the stop was confirmed. 2: the stop was not confirmed."""
        if self.wait() == "released":
            return 0
        try:
            confirmed = self.take_over()
        finally:
            self.close_port()        # before the log and the terminal: nothing slow may keep the port held
        result = "the drive ended without a confirmed stop; the guardian sent the stop sequence"
        if self.failed:
            result += f" ({len(self.failed)} command(s) failed)"
        try:
            append_guardian_log(self._log_path, self.loco, result, confirmed, wall=self._wall)
        except OSError:
            pass
        if confirmed:
            self._say(f"\nDRIVE GUARDIAN: the drive program ended without a confirmed stop. It sent the stop "
                      f"sequence for loco {self.loco}, and the CSB1 confirmed track power is off.")
            return 0
        self._say(f"\nDRIVE GUARDIAN: the drive program ended without a confirmed stop. It sent the stop sequence "
                  f"for loco {self.loco}, but track power off was NOT confirmed: pull track power by hand and "
                  "check the train.")
        return 2


def append_guardian_log(path, loco: int, result: str, power_off_confirmed: bool, *,
                        wall: Callable[[], dt.datetime] = dt.datetime.now) -> None:
    """One line in the drive log (supervised_drives.log) when the guardian takes over."""
    if path is None:
        return
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{wall().isoformat(timespec='seconds')} mode=guardian loco={loco} result={result} "
                 f"power_off_confirmed={'yes' if power_off_confirmed else 'no'}\n")


def _say_stderr(msg: str, timeout_s: float = SAY_TIMEOUT_S) -> None:
    """Best effort and time-limited: the terminal may be closed (EIO), gone, or not reading. The write runs in
    a daemon thread, so a stalled terminal costs at most ``timeout_s``. The port is already closed by then."""
    def write() -> None:
        try:
            os.write(2, (msg + "\n").encode("utf-8", "replace"))
        except OSError:
            pass
    writer = threading.Thread(target=write, name="guardian-say", daemon=True)
    writer.start()
    writer.join(timeout_s)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ignore_signals()
    p = argparse.ArgumentParser(prog="drive_guardian", description=__doc__.split("\n\n")[0])
    p.add_argument("--port-fd", type=int, required=True, help="the drive's open CSB1 port, passed by the drive")
    p.add_argument("--control-fd", type=int, required=True, help="the guardian's end of the control socket")
    p.add_argument("--loco", type=int, required=True)
    p.add_argument("--log", type=pathlib.Path, default=None, help="the drive log, for one line on a takeover")
    args = p.parse_args(argv)
    control = socket.socket(fileno=args.control_fd)
    guardian = Guardian(args.port_fd, control, args.loco, log_path=args.log,
                        tap=lt.LinkTap("csb1", program=f"{PROGRAM} (supervised drive)"))
    return guardian.run()


if __name__ == "__main__":
    sys.exit(main())
