"""The Test & routes tab's logic (an admin tab, formerly the Debug tab), kept apart from GTK so it can
be tested: starting and stopping the supervised lap, the quick-access pins, and what the MUTE button can reach.

The supervised lap is its own program (``python3 -m services.pi_services.lap_scheduler supervised``).
KITT LINK only starts it, in a terminal on the Test & routes tab (or in an lxterminal window when the terminal
widget is not installed), and can ask it to stop. KITT LINK never opens the CSB1 port and never sends
to the CSB1: the lap owns the port, asks the person for the checklist, ON and GO, and runs the stop
sequence itself.

- ``lap_argv()`` is the one command KITT LINK can start. It is fixed: only the port and the loco (the Loco
  selector, a roster loco; the lap itself refuses any other) are filled in.
- ``selected_lap_loco()`` reads the Loco selector. The lap Start button and "Run this route" (route 101)
  both start the lap with that loco, and neither ever changes the selector.
- The track-power lamp is always driven (``--lamp``). A lamp fault never stops the lap.
- ``start_check()`` refuses a second lap, a lap while another program holds the CSB1 port, and any lap
  while KITT LINK shows demo or replayed traffic.
- ``stop_laps()`` sends SIGINT (exactly what Ctrl-C sends) to running supervised laps, and to nothing
  else: each process's command line is read again right before the signal. The lap's own Ctrl-C
  handling then runs the full stop sequence (kill tasks, e-stop, power off, confirmed).
- ``mute_reach()`` says which locos the MUTE button mutes (those with a checked mute function in
  kitt/locos/roster.toml) and which it skips.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import json
import os
import pathlib
import shlex
import signal
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

REPO = pathlib.Path(__file__).resolve().parents[2]
PREFS = REPO / "services" / "data" / "link_debug.json"
LAP_MODULE = "services.pi_services.lap_scheduler"
LAP_COMMAND = "supervised"
TERMINAL = "lxterminal"
TERMINAL_TITLE = "KITT supervised lap"
MUTE_STATE_NAME = "mute_state.json"          # kitt_mute.STATE_FILE's name
LAP_LOG_NAME = "supervised_laps.log"         # supervised_lap.DEFAULT_LOG's name
# What the supervised lap can mute: loco 6313, F8 (supervised_lap.LAP_LOCO, MUTE_FUNCTION and its allowlist).
# The viewer never imports the lap, so this is repeated here; a test keeps the two equal.
LAP_MUTE = {6313: 8}
LAP_DEFAULT_LOCO = 6313                      # supervised_lap.LAP_LOCO: the Loco selector starts here
CAB_MAX = 10239


def lap_argv(port: str, data_dir: Optional[pathlib.Path] = None, python: str = sys.executable,
             loco: Optional[int] = None) -> List[str]:
    """The supervised lap command, as typed in a terminal today. KITT LINK starts nothing else. With
    ``data_dir`` (KITT LINK's --data-dir), the lap keeps its log and the MUTE setting there too, so the
    Test & routes tab and the MUTE button read the same files the lap writes. ``loco`` (a DCC address)
    is passed as --loco; the lap refuses a loco that is not in the roster."""
    if not port.startswith("/dev/") or any(c.isspace() for c in port):
        raise ValueError(f"not a serial device path: {port!r}")
    if loco is not None and (isinstance(loco, bool) or not isinstance(loco, int) or not 1 <= loco <= CAB_MAX):
        raise ValueError(f"not a DCC loco address: {loco!r}")
    argv = [python, "-m", LAP_MODULE, LAP_COMMAND, "--port", port, "--lamp"]
    if data_dir is not None:
        data_dir = pathlib.Path(data_dir)
        argv += ["--mute-state", str(data_dir / MUTE_STATE_NAME), "--log", str(data_dir / LAP_LOG_NAME)]
    if loco is not None:
        argv += ["--loco", str(loco)]
    return argv


def selected_lap_loco(active_id: Optional[str]) -> int:
    """The loco chosen in the Loco selector (its active id: a DCC address as text). The lap Start button and
    "Run this route" both start the lap with exactly this loco; nothing switches the selector to another
    loco (in particular not to 6313, the lap's own default). Raises ValueError when no loco is chosen, so
    the lap is never started with a loco nobody picked."""
    if active_id is None or not str(active_id).strip():
        raise ValueError("no loco chosen in the Loco selector")
    try:
        loco = int(str(active_id).strip())
    except ValueError:
        raise ValueError(f"not a DCC loco address: {active_id!r}") from None
    if not 1 <= loco <= CAB_MAX:
        raise ValueError(f"not a DCC loco address: {active_id!r}")
    return loco


def lap_loco_choices(roster: Dict[int, object]) -> List[Tuple[int, str]]:
    """(loco, label) for the Test & routes tab's Loco selector: every roster loco in roster order, 6313 first."""
    cabs = sorted(roster, key=lambda cab: cab != LAP_DEFAULT_LOCO)      # stable: keeps the roster's order
    out = []
    for cab in cabs:
        name = getattr(roster[cab], "name", "")
        out.append((cab, f"{cab}  {name}" if name else str(cab)))
    return out


def terminal_argv(argv: Sequence[str], cwd: pathlib.Path = REPO) -> List[str]:
    """lxterminal running the lap, for when the Test & routes tab cannot hold a terminal. The window stays open
    after the lap ends, so its last lines (power off confirmed or not) can be read. Closing the window
    while the lap runs sends it SIGHUP, which runs the stop sequence like Ctrl-C."""
    script = (f"cd {shlex.quote(str(cwd))} && {shlex.join(argv)}; "
              "echo; echo 'The lap has ended. Read the lines above, then close this window.'; read _")
    return [TERMINAL, "--no-remote", f"--title={TERMINAL_TITLE}", "-e", f"sh -c {shlex.quote(script)}"]


def _read_argv(pid: int, proc_root: str) -> Optional[List[str]]:
    try:
        with open(f"{proc_root}/{pid}/cmdline", "rb") as f:
            return [a.decode("utf-8", "replace") for a in f.read(4096).split(b"\0") if a]
    except OSError:
        return None


def is_lap(argv: Optional[Sequence[str]]) -> bool:
    """True for ``python3 -m services.pi_services.lap_scheduler supervised ...`` and nothing else."""
    if not argv or "-m" not in argv:
        return False
    i = list(argv).index("-m")
    return i + 2 < len(argv) and argv[i + 1] == LAP_MODULE and argv[i + 2] == LAP_COMMAND


def running_laps(proc_root: str = "/proc") -> List[int]:
    """PIDs of running supervised laps (started here or from any terminal)."""
    try:
        pids = sorted(int(e) for e in os.listdir(proc_root) if e.isdigit())
    except OSError:
        return []
    return [pid for pid in pids if is_lap(_read_argv(pid, proc_root))]


def stop_laps(proc_root: str = "/proc",
              kill: Callable[[int, int], None] = os.kill) -> Tuple[List[int], List[Tuple[int, str]]]:
    """Ctrl-C (SIGINT) to every running supervised lap. Returns (PIDs signalled, [(PID, why not)]). Each
    process's command line is read again just before the signal, so a recycled PID is never signalled."""
    sent: List[int] = []
    failed: List[Tuple[int, str]] = []
    for pid in running_laps(proc_root):
        if not is_lap(_read_argv(pid, proc_root)):
            continue
        try:
            kill(pid, signal.SIGINT)
            sent.append(pid)
        except ProcessLookupError:
            pass                                  # it ended by itself
        except PermissionError:
            failed.append((pid, "permission denied (another user's lap)"))
        except OSError as exc:
            failed.append((pid, str(exc)))
    return sent, failed


def start_check(laps: Sequence[int], port_free: bool, demo_or_replay: bool, holder: str) -> Tuple[bool, str]:
    """(may start, why not). ``holder`` is KITT LINK's description of who holds the CSB1 port."""
    if demo_or_replay:
        return False, "KITT LINK is showing demo or replayed traffic: start it live to run a lap"
    if laps:
        return False, f"a supervised lap is already running (pid {', '.join(map(str, laps))})"
    if not port_free:
        return False, f"the CSB1 port is not free: {holder}"
    return True, ""


# -- quick access ------------------------------------------------------------------------------

@dataclass
class Prefs:
    """What the person chose on the Test & routes tab, kept across restarts in services/data/link_debug.json.
    ``pinned`` is None until someone pins or unpins: routes.toml's ``pinned`` is used until then."""
    pinned: Optional[List[str]] = None


def load_prefs(path: pathlib.Path = PREFS) -> Tuple[Prefs, str]:
    path = pathlib.Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Prefs(), ""
    except (OSError, ValueError) as exc:
        return Prefs(), f"cannot read {path.name}: {exc}"
    pinned = data.get("pinned") if isinstance(data, dict) else None
    if pinned is not None and not (isinstance(pinned, list) and all(isinstance(k, str) for k in pinned)):
        return Prefs(), f"{path.name}: 'pinned' must be a list of route keys"
    return Prefs(pinned), ""


def save_prefs(prefs: Prefs, path: pathlib.Path = PREFS) -> None:
    """Atomic: a whole new file replaces the old one. Raises OSError."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".link_debug.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"pinned": prefs.pinned}, fh)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def pinned_keys(prefs: Prefs, default_pinned: Iterable[str]) -> List[str]:
    return list(prefs.pinned) if prefs.pinned is not None else list(default_pinned)


def toggle_pin(prefs: Prefs, key: str, default_pinned: Iterable[str]) -> Prefs:
    keys = pinned_keys(prefs, default_pinned)
    keys = [k for k in keys if k != key] if key in keys else keys + [key]
    return Prefs(keys)


# -- MUTE ----------------------------------------------------------------------------------------

@dataclass
class MuteReach:
    muted_by: Dict[int, int] = field(default_factory=dict)   # loco -> mute function that a program sends today
    not_reached: List[int] = field(default_factory=list)     # checked mute function, but no program sends it yet
    skipped: List[int] = field(default_factory=list)         # no checked mute function
    problems: List[str] = field(default_factory=list)


def mute_reach(roster: Dict[int, object], seen: Iterable[int] = (),
               sendable: Dict[int, int] = LAP_MUTE) -> MuteReach:
    """What the MUTE button reaches. Only the supervised lap sends a mute today (``sendable``), and only
    where the roster's checked function is the one it sends. Every other loco is named: not reached
    (checked, but nothing sends it yet) or skipped (no checked mute function, never assumed)."""
    reach = MuteReach()
    for cab in sorted(set(roster) | set(seen)):
        fn = getattr(roster.get(cab), "mute", None)
        if fn is None:
            reach.skipped.append(cab)
        elif sendable.get(cab) == fn:
            reach.muted_by[cab] = fn
        else:
            reach.not_reached.append(cab)
            if cab in sendable:
                reach.problems.append(f"roster says {cab} mutes on F{fn}, the lap sends F{sendable[cab]}")
    return reach


def mute_command(cab: int, fn: int, muted: bool) -> str:
    return f"<F {cab} {fn} {1 if muted else 0}>"
