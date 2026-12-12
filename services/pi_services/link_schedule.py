"""Every scheduled or automatic job KITT has, and the train each one drives, for KITT LINK's
Schedule tab.

Read from what is on disk and in /proc, never from a board:

- the timed lap test (lap_scheduler serve): its run times and live/dry mode from the running
  process's command line, the last slot it ran from its state file;
- the supervised lap (run by hand): its log, services/data/supervised_laps.log;
- the programming-track reader (prog_reader): whether it runs, and its last read from its log;
- the routes and automations in the sketch flashed to the CSB1 (kitt/ex-csb1/myAutomation.ino);
- the beer delivery, a PLACEHOLDER until the orchestrator is built.

It does not import lap_scheduler or the dispatcher (the Link Monitor never imports code that can
send), so the few facts it needs from them are read again here. Python 3.11 compatible. Standard
library only.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from services.pi_services import link_routes as lro

REPO = pathlib.Path(__file__).resolve().parents[2]
DATA_DIR = REPO / "services" / "data"
SKETCH = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"
DEFAULT_TIMES = ("08:00", "12:00", "17:00")       # lap_scheduler.DEFAULT_TIMES
STATE_FILE = "lap_scheduler_state.json"
SUPERVISED_LOG = "supervised_laps.log"
PROG_LOG = "prog_reader.log"

RUNNING, STOPPED, ON_DEMAND, ON_CSB1, PLACEHOLDER, PROBLEM = (
    "running", "not running", "on demand", "on the CSB1", "placeholder", "problem")

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_DEFINE_RE = re.compile(r"^\s*#define\s+(LAP_TIME_MS|LAP_SPEED)\s+(\d+)\b", re.M)
_ENTRY_RE = re.compile(r'^\s*(ROUTE|AUTOMATION|SEQUENCE)\((\d+)(?:\s*,\s*"([^"]*)")?\)', re.M)
_SENDLOCO_RE = re.compile(r"SENDLOCO\((\d+),\s*(\d+)\)")
# loco=N is written only for a lap with a loco other than 6313 (supervised_lap.append_log).
_SUPERVISED_RE = re.compile(r"^(\S+) layout=(\S+) operators=(\S*)(?: loco=\d+)?(?: checklist=\S+)?(?: mute=(\S+))? "
                            r"result=(.*?) csb1_restart_on_open=\S+$")


@dataclass
class Job:
    key: str
    name: str
    kind: str                      # "timed", "by hand", "watcher", "EX-RAIL route", ...
    train: str
    when: str
    next: str
    last: str
    status: str
    details: List[str] = field(default_factory=list)


@dataclass
class LapRun:
    when: dt.datetime
    layout: str
    operators: str
    result: str
    mute: str = ""          # "Y", "N", "unknown", or "" for laps logged before the Mute question

    @property
    def completed(self) -> bool:
        return self.result.startswith("completed")


# -- reading ---------------------------------------------------------------------------------

def find_process(module: str, proc_root: str = "/proc") -> Optional[List[str]]:
    """argv of a running ``python3 -m <module> ...`` (first match), from /proc/<pid>/cmdline."""
    try:
        pids = [e for e in os.listdir(proc_root) if e.isdigit()]
    except OSError:
        return None
    for pid in pids:
        try:
            with open(f"{proc_root}/{pid}/cmdline", "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read(4096).split(b"\0") if a]
        except OSError:
            continue
        if "-m" in argv:
            i = argv.index("-m")
            if i + 1 < len(argv) and argv[i + 1] == module:
                return argv[i + 2:]
    return None


def _flag(argv: Sequence[str], name: str) -> Optional[str]:
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return None


def parse_times(text: str) -> Tuple[dt.time, ...]:
    out = []
    for part in text.split(","):
        match = _TIME_RE.match(part.strip())
        if match is None:
            raise ValueError(f"not a time: {part!r}")
        out.append(dt.time(int(match.group(1)), int(match.group(2))))
    return tuple(sorted(set(out)))


def next_slot(now: dt.datetime, times: Sequence[dt.time]) -> dt.datetime:
    """The first run time strictly after now (as lap_scheduler.next_slot)."""
    days = (now.date(), now.date() + dt.timedelta(days=1))
    return min(s for s in (dt.datetime.combine(d, t) for d in days for t in times) if s > now)


def read_last_fired(path: pathlib.Path) -> Tuple[Optional[dt.datetime], str]:
    """(last slot run, problem). A missing file is no run yet; a damaged one is a problem."""
    try:
        raw = pathlib.Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, ""
    except OSError as exc:
        return None, f"cannot read {path.name}: {exc}"
    try:
        return dt.datetime.fromisoformat(json.loads(raw)["last_fired"]), ""
    except (ValueError, KeyError, TypeError) as exc:
        return None, f"{path.name} is damaged ({exc})"


def read_lap_settings(sketch: pathlib.Path) -> Tuple[Optional[int], Optional[int]]:
    try:
        text = pathlib.Path(sketch).read_text(encoding="utf-8")
    except OSError:
        return None, None
    found = dict((m.group(1), int(m.group(2))) for m in _DEFINE_RE.finditer(text))
    return found.get("LAP_TIME_MS"), found.get("LAP_SPEED")


def read_supervised(path: pathlib.Path) -> List[LapRun]:
    runs = []
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return runs
    for line in lines:
        match = _SUPERVISED_RE.match(line.strip())
        if match is None:
            continue
        try:
            when = dt.datetime.fromisoformat(match.group(1))
        except ValueError:
            continue
        runs.append(LapRun(when, match.group(2), match.group(3).replace("+", ", "), match.group(5),
                           match.group(4) or ""))
    return runs


def read_last_line(path: pathlib.Path) -> str:
    try:
        lines = [l for l in pathlib.Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        return ""
    return lines[-1] if lines else ""


def sketch_entries(sketch: pathlib.Path) -> List[Tuple[str, int, str, str]]:
    """(kind, id, title, train) for each ROUTE and AUTOMATION in the sketch. ``train`` is the loco
    a route sends out with SENDLOCO, or ""."""
    try:
        text = pathlib.Path(sketch).read_text(encoding="utf-8")
    except OSError:
        return []
    matches = list(_ENTRY_RE.finditer(text))
    out = []
    for i, match in enumerate(matches):
        kind = match.group(1)
        if kind == "SEQUENCE":
            continue
        body = text[match.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        loco = _SENDLOCO_RE.search(body)
        out.append((kind, int(match.group(2)), match.group(3) or "", loco.group(1) if loco else ""))
    return out


# -- the jobs --------------------------------------------------------------------------------

def _when(value: Optional[dt.datetime], now: dt.datetime) -> str:
    if value is None:
        return "never"
    day = "today" if value.date() == now.date() else "tomorrow" if value.date() == now.date() + dt.timedelta(days=1) \
        else "yesterday" if value.date() == now.date() - dt.timedelta(days=1) else value.strftime("%a %d %b")
    return f"{day} {value.strftime('%H:%M')}"


def jobs(now: dt.datetime, data_dir: pathlib.Path = DATA_DIR, sketch: pathlib.Path = SKETCH,
         proc_root: str = "/proc", names: pathlib.Path = lro.NAMES) -> List[Job]:
    data_dir = pathlib.Path(data_dir)
    out: List[Job] = []
    lap_ms, speed = read_lap_settings(sketch)
    lap_text = (f"lights and bell on, horn x3, forward at speed {speed if speed is not None else '?'} for "
                f"{lap_ms / 1000:g} s, stop, bell and lights off" if lap_ms else "the lap in the CSB1 sketch")

    # Timed lap test
    argv = find_process("services.pi_services.lap_scheduler", proc_root)
    serving = argv is not None and "serve" in argv
    times_text = (_flag(argv, "--times") if serving else None) or ",".join(DEFAULT_TIMES)
    state = pathlib.Path(_flag(argv, "--state-file") or data_dir / STATE_FILE) if serving else data_dir / STATE_FILE
    last, problem = read_last_fired(state)
    try:
        times = parse_times(times_text)
    except ValueError as exc:
        times, problem = (), problem or str(exc)
    live = serving and "--live" in argv
    if problem:
        status = PROBLEM
    elif serving:
        status = RUNNING
    else:
        status = STOPPED
    details = [f"What it does: {lap_text} (ROUTE 101 starts SEQUENCE 201).",
               f"Run times: {', '.join(t.strftime('%H:%M') for t in times)}"
               + ("" if serving and _flag(argv, "--times") else " (the default)"),
               "Mode: " + ("LIVE" if live else "dry run (nothing sent)" if serving else "not running"),
               "Live laps are refused by the dispatcher until its store exists (docs/dispatch-design.md).",
               "Start it: python3 -m services.pi_services.lap_scheduler serve"]
    if problem:
        details.insert(0, f"PROBLEM: {problem}")
    out.append(Job("lap_timed", "Lap test (timed)", "timed", "6313", ", ".join(t.strftime("%H:%M") for t in times),
                   _when(next_slot(now, times), now) + ("" if serving else " (if started)") if times else "?",
                   _when(last, now), status, details))

    # Supervised lap
    runs = read_supervised(data_dir / SUPERVISED_LOG)
    done = [r for r in runs if r.completed]
    latest = runs[-1] if runs else None
    out.append(Job("lap_supervised", "Lap test (supervised)", "by hand", "6313", "when someone runs it", "—",
                   f"{_when(latest.when, now)}: {latest.result}" if latest else "never", ON_DEMAND,
                   [f"What it does: {lap_text}, with a person confirming ON and GO.",
                    f"Runs logged: {len(runs)}, completed: {len(done)}, cancelled or stopped: {len(runs) - len(done)}."]
                   + [f"{_when(r.when, now)} · {r.layout} · {r.operators or '?'} · {r.result}" for r in runs[-8:][::-1]]
                   + ["Run it: python3 -m services.pi_services.lap_scheduler supervised --port /dev/ttyUSB0"]))

    # PROG track reader
    reader = find_process("services.pi_services.prog_reader", proc_root)
    line = read_last_line(data_dir / PROG_LOG)
    out.append(Job("prog_reader", "PROG track reader", "watcher", "whatever is on the PROG track",
                   "when the CSB1 port is free, and after power-on current", "on its own",
                   line or "nothing logged", RUNNING if reader is not None else STOPPED,
                   ["Sends <R> to read the loco on the programming track; nothing else.",
                    "Mode: " + ("live (--arm-live)" if reader is not None and "--arm-live" in reader
                                else "dry run" if reader is not None else "not running"),
                    f"Last log line: {line or 'none'}"]))

    # Beer delivery
    out.append(Job("delivery", "Beer delivery", "on order", "not assigned", "when an order comes in", "—", "never",
                   PLACEHOLDER, ["PLACEHOLDER: not built yet. The train orchestrator is a stub, and the delivery "
                                 "spur, lift and fridge are not wired.",
                                 "Once it runs, each delivery appears here and in the Statistics tab."]))

    # The CSB1's own routes and automations, under their descriptive names (kitt/routes/routes.toml)
    named, _ = lro.read_names(names)
    for kind, ident, title, train in sketch_entries(sketch):
        word = "EX-RAIL route" if kind == "ROUTE" else "EX-RAIL automation"
        what = ("starts a train" if train else "sets turnouts") if kind == "ROUTE" else "reserves blocks, sets turnouts"
        extra = named.get((kind, ident))
        name = f"{ident} · {extra['name']}" if extra else (title or f"{kind} {ident}")
        details = [f"{kind}({ident}) in the flashed sketch kitt/ex-csb1/myAutomation.ino: {what}."]
        if extra:
            details += [f"Title on the CSB1 (what throttles show): {title or 'none'}."] + (
                [extra["about"]] if extra["about"] else [])
        details.append("The CSB1 runs it. The Test & routes tab (admin mode) shows the last time the Pi started it.")
        out.append(Job(f"exrail:{kind}:{ident}", name, word, train or "any",
                       "when started (by the Pi, a throttle or JMRI)", "—", "not reported", ON_CSB1, details))
    return out
