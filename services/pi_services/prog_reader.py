"""Reads which loco is on the programming track, so nobody has to press R.

The CSB1 only says which loco is on the programming track when it is asked (<R>, answered <r 6313>
or <r -1>). This small service asks it, but only when that is both possible and useful:

- once each time the CSB1 port becomes free (no program has it open: not DecoderPro,
  not a KITT lap, not anything else), including at start-up;
- again, as soon as the port is free, after the CSB1 reports current on the programming track at
  power-on ("<* TRACK B NORMAL ... 41mA *>", seen passively over usbmon while another program has
  the port): something may have been put on it.

It never asks on a timer, so a loco on the programming track is not jolted every few seconds (a
decoder answers a read by pulsing its motor). A read holds the port for about a second, through
KITT's SerialTransport (flock, tap) opened in exclusive mode, so another program opening the port in that
second gets "port busy" instead of losing its replies. It does not read while a KITT lap, the
dispatcher or the orchestrator is running. <R> is the only command it sends; the transport's
allowlist permits it (added 2026-12-09 at the owner's request).

The answer goes to the KITT Link Monitor like any tapped command, and the monitor shows the loco on
the programming track in the plan.

    python3 -m services.pi_services.prog_reader              # dry run: says what it would do
    python3 -m services.pi_services.prog_reader --arm-live   # reads the real CSB1
    python3 -m services.pi_services.prog_reader --arm-live --once   # one read now, if the port is free

Not a safety device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import pathlib
import re
import signal
import sys
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

from services.pi_services import dccex_serial as dcc
from services.pi_services import link_layout as lay
from services.pi_services import link_tap as lt
from services.pi_services import link_usbmon as um

DEFAULT_PORT = "/dev/ttyUSB0"
READ_TIMEOUT_S = 10.0          # a read with nothing on the track takes a few seconds to give up
TICK_S = 1.0
_PROG_READ_RE = re.compile(r"^<r (-?\d{1,5})>$")
# KITT programs that may want the CSB1 port at any moment: never compete with them.
# Matched as module names (python3 -m services.pi_services.lap_scheduler), not file paths an editor has open.
_KITT_DRIVERS_RE = re.compile(rb"services\.pi_services\.(lap_scheduler|supervised_lap|dispatcher|train_orchestrator)\b")
BUSY_RETRY_S = 30.0


def port_holders(dev: str, proc_root: str = "/proc") -> List[str]:
    """Names of the programs that have ``dev`` open (from /proc/<pid>/fd links; the device is not opened)."""
    targets = {dev, os.path.realpath(dev)}
    names = []
    for entry in _pids(proc_root):
        try:
            fds = os.listdir(f"{proc_root}/{entry}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink(f"{proc_root}/{entry}/fd/{fd}") in targets:
                    names.append(_comm(proc_root, entry))
                    break
            except OSError:
                continue
    return names


def kitt_driver_running(proc_root: str = "/proc") -> bool:
    for entry in _pids(proc_root):
        try:
            with open(f"{proc_root}/{entry}/cmdline", "rb") as f:
                if _KITT_DRIVERS_RE.search(f.read(4096)):
                    return True
        except OSError:
            continue
    return False


def _pids(proc_root: str) -> List[str]:
    try:
        return [e for e in os.listdir(proc_root) if e.isdigit() and int(e) != os.getpid()]
    except OSError:
        return []


def _comm(proc_root: str, pid: str) -> str:
    try:
        with open(f"{proc_root}/{pid}/comm") as f:
            return f.read().strip() or pid
    except OSError:
        return pid


@dataclass
class ReadResult:
    ts: float
    cab: Optional[int]          # None: no answer in time
    why: str


class ProgReader:
    """Decides when to read and does it. Everything outside is injected so it is tested without a CSB1."""

    def __init__(self, prog: lay.ProgConfig, open_transport: Callable[[], object],
                 holders: Callable[[], List[str]], drivers: Callable[[], bool], usb=None,
                 clock: Callable[[], float] = time.time, say: Callable[[str], None] = print) -> None:
        self.prog = prog
        self.track = prog.track
        self._open_transport = open_transport
        self._holders = holders
        self._drivers = drivers
        self._usb = usb
        self._clock = clock
        self._say = say
        self.was_free: Optional[bool] = None
        self.pending = ""            # why a read is due once the port is free ("" = none)
        self.results: List[ReadResult] = []
        self._retry_after = 0.0       # after finding the port busy, wait before trying again

    def watch(self, line: str) -> None:
        """A line the CSB1 sent to another program (from usbmon)."""
        mode = lay._TRACK_MODE_RE.match(line)
        if mode:
            if mode.group(2) == "PROG":
                self.track = mode.group(1)
            return
        current = lay._TRACK_CURRENT_RE.match(line)
        if current and current.group(1) == self.track and int(current.group(2)) >= self.prog.min_ma:
            self.pending = f"track {self.track} drew {current.group(2)} mA at power-on"
        elif _PROG_READ_RE.match(line):
            self.pending = ""        # another program just read it; nothing new to learn

    def tick(self) -> Optional[ReadResult]:
        now = self._clock()
        if self._usb is not None:
            for _, direction, line in self._usb.drain(now):
                if direction == "rx":
                    self.watch(line)
        if now < self._retry_after:
            return None
        holders = self._holders()
        free = not holders and not self._drivers()
        why = ""
        if free and not self.was_free:
            why = "the port became free" if self.was_free is not None else "start-up, port free"
        elif free and self.pending:
            why = self.pending
        self.was_free = free
        if not why:
            return None
        if self.pending and why != self.pending:
            why = f"{why}; {self.pending}"
        result = self.read(why)
        if result is not None:
            self.pending = ""
        return result

    def read(self, why: str) -> Optional[ReadResult]:
        """One <R>. Returns None when the port turned out to be busy (the read stays due)."""
        transport = self._open_transport()
        try:
            transport.open()
        except (OSError, dcc.TransportError) as exc:
            self._say(f"port busy, will read when it is free ({exc})")
            self.was_free = False
            self._retry_after = self._clock() + BUSY_RETRY_S
            return None
        try:
            transport.send_command(dcc.format_read_loco())
            deadline = self._clock() + READ_TIMEOUT_S
            cab = None
            while cab is None:
                remaining = deadline - self._clock()
                if remaining <= 0:
                    break
                line = transport.read_line(remaining)
                if line is None:
                    break
                match = _PROG_READ_RE.match(line)
                if match:
                    cab = int(match.group(1))
        except dcc.TransportError as exc:
            self._say(f"read failed: {exc}")
            cab = None
        finally:
            transport.close()
        result = ReadResult(self._clock(), cab, why)
        self.results.append(result)
        if cab is None:
            self._say(f"read ({why}): no answer within {READ_TIMEOUT_S:.0f} s")
        elif cab > 0:
            self._say(f"read ({why}): loco {cab} is on the programming track")
        else:
            self._say(f"read ({why}): nothing answered, the programming track looks empty")
        return result


def _single_instance() -> Optional[int]:
    """Hold a lock so only one reader runs. Returns the lock fd, or None if another reader runs."""
    path = pathlib.Path(lt.default_socket_path()).with_name("kitt-prog-reader.lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--arm-live", action="store_true", help="really open the CSB1 port and send <R>")
    p.add_argument("--once", action="store_true", help="read once now if the port is free, then exit")
    p.add_argument("--port", default=DEFAULT_PORT, help="the CSB1 serial device")
    p.add_argument("--layout", default=str(lay.DEFAULT_LAYOUT), help="layout folder with diagram.toml [prog]")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    diagram = lay.load_layout(args.layout)
    if diagram.prog is None:
        print(f"{args.layout}: diagram.toml has no [prog] table; nothing to read", file=sys.stderr)
        return 2

    def say(text: str) -> None:
        print(time.strftime("%H:%M:%S ") + text, flush=True)

    if not args.arm_live:
        holders = port_holders(args.port)
        say(f"dry run (no --arm-live): port {args.port} "
            + (f"held by {', '.join(holders)}" if holders else "free")
            + ("; a KITT lap/dispatcher is running" if kitt_driver_running() else "")
            + f". Would send <R> when free. Nothing was opened.")
        return 0

    lock = _single_instance()
    if lock is None:
        say("another prog_reader is already running")
        return 0

    def open_transport():
        return dcc.SerialTransport(args.port, 115200, command_timeout_s=2.0, arm_live=True, exclusive=True,
                                   tap=lt.LinkTap("csb1", program="prog_reader"))

    reader = ProgReader(diagram.prog, open_transport, lambda: port_holders(args.port), kitt_driver_running,
                        usb=None if args.once else um.UsbmonCapture(), say=say)
    if args.once:
        reader.tick()
        return 0
    stop = {"now": False}
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.update(now=True))
    say(f"watching {args.port}: reads when the port is free, and after power-on current on the PROG track")
    while not stop["now"]:
        reader.tick()
        time.sleep(TICK_S)
    return 0


if __name__ == "__main__":
    sys.exit(main())
