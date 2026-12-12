"""Routes for KITT LINK: every ROUTE and AUTOMATION in the flashed sketch, under a descriptive name,
what each one does, whether KITT LINK can start it, and when it last ran.

- ``load_routes()`` reads the sketch (kitt/ex-csb1/myAutomation.ino) for what each entry does: the
  turnouts it sets, the blocks it reserves, the sensors it waits for and the loco it sends out. The
  names come from kitt/routes/routes.toml, which lives on the Pi only (the CSB1 keeps the sketch's own
  titles, and nothing here is sent to it).
- ``run_rule()`` says how a route can be started from KITT LINK, or why it cannot.
- ``RouteHistory`` is fed every event (MonitorState.ingest). It records each ``</ START n>`` the Pi
  sent to the CSB1, who sent it and what the CSB1 answered.

KITT LINK sees only what the Pi sends: a route started inside the CSB1 by another EX-RAIL task never
crosses the serial link, so it cannot appear here.

Nothing here opens a device or sends anything. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

REPO = pathlib.Path(__file__).resolve().parents[2]
SKETCH = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"
NAMES = REPO / "kitt" / "routes" / "routes.toml"
KINDS = ("ROUTE", "AUTOMATION")
LAP_ROUTE = 101               # supervised_lap.LAP_ROUTE (the viewer never imports the lap)
REPLY_WINDOW_S = 3.0          # a CSB1 reply this soon after a START is taken as its answer
HISTORY_KEEP = 200

# How a route can be started from KITT LINK.
LAP, NEEDS_DEBUG, BLOCKED = "supervised lap", "needs debug mode", "blocked"

_ENTRY_RE = re.compile(r'^\s*(ROUTE|AUTOMATION|SEQUENCE)\((\d+)(?:\s*,\s*"([^"]*)")?\)', re.M)
_ALIAS_RE = re.compile(r"^\s*ALIAS\((\w+)\s*,\s*(-?\d+)\)", re.M)
_TURNOUT_RE = re.compile(r'^\s*TURNOUT\((\d+)\s*,[^)]*?"([^"]*)"\)', re.M)
_SET_RE = re.compile(r"\b(THROW|CLOSE)\((\w+)\)")
_BLOCK_RE = re.compile(r"\b(RESERVE|IFRESERVE)\((\w+)\)")
_WAIT_RE = re.compile(r"\b(AFTER|AT|ATTIMEOUT|IF)\((\w+)")
_SENDLOCO_RE = re.compile(r"\bSENDLOCO\((\d+)\s*,\s*(\d+)\)")
_START_RE = re.compile(r"^</ ?START (\d{1,5})>$")
_LOCO_RE = re.compile(r"^<l (\d{1,5}) ")
# A function or throttle command to a loco: <F cab fn state>, <t cab speed dir> or <t reg cab speed dir>.
_LOCO_CMD_RE = re.compile(r"^<(?:F (\d{1,5}) \d{1,2} [01]|t (?:-?\d{1,5} )?(\d{1,5}) -?\d{1,3} [01])>$")


@dataclass(frozen=True)
class Route:
    kind: str                       # "ROUTE" or "AUTOMATION"
    id: int
    title: str                      # the sketch's own title (what throttles show)
    name: str                       # the descriptive name from routes.toml, else the title
    about: str = ""
    turnouts: Tuple[Tuple[str, str], ...] = ()     # (turnout, "thrown" or "closed")
    blocks: Tuple[str, ...] = ()                   # blocks it reserves
    waits_for: Tuple[str, ...] = ()                # sensors it waits for
    loco: Optional[int] = None                     # the loco it sends out (SENDLOCO)
    sequence: Optional[int] = None                 # the sequence that loco runs
    pinned: bool = False                           # routes.toml's default for the quick-access row
    in_sketch: bool = True

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"

    @property
    def label(self) -> str:
        return f"{self.id} · {self.name}"

    def does(self) -> str:
        """One line: what it does on the layout."""
        parts = []
        if self.blocks:
            parts.append("reserves " + ", ".join(self.blocks))
        if self.turnouts:
            parts.append("sets " + ", ".join(f"{t} {state}" for t, state in self.turnouts))
        if self.loco is not None:
            parts.append(f"sends loco {self.loco} out" + (f" (sequence {self.sequence})" if self.sequence else ""))
        if self.waits_for:
            parts.append("waits for " + ", ".join(self.waits_for))
        if not self.in_sketch:
            return "not in the flashed sketch"
        return "; ".join(parts) or "nothing KITT LINK can read from the sketch"


def _strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def _pretty(name: str) -> str:
    """BLOCK_MAIN_LOOP -> main loop (block), SENSOR_LOOP_EXIT -> loop exit (sensor)."""
    for prefix, word in (("BLOCK_", "block"), ("SENSOR_", "sensor")):
        if name.startswith(prefix):
            return f"{name[len(prefix):].replace('_', ' ').lower()} ({word})"
    return name


def read_sketch(sketch: pathlib.Path = SKETCH) -> Tuple[List[Route], str]:
    """(routes and automations in the order of the sketch, problem)."""
    try:
        text = pathlib.Path(sketch).read_text(encoding="utf-8")
    except OSError as exc:
        return [], f"cannot read the sketch {pathlib.Path(sketch).name}: {exc}"
    aliases = {name: value for name, value in _ALIAS_RE.findall(text)}
    turnout_names = {ident: title for ident, title in _TURNOUT_RE.findall(text)}
    matches = list(_ENTRY_RE.finditer(text))
    out: List[Route] = []
    for i, match in enumerate(matches):
        kind = match.group(1)
        if kind not in KINDS:
            continue
        body = _strip_comments(text[match.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)])
        turnouts = []
        for action, ident in _SET_RE.findall(body):
            ident = aliases.get(ident, ident)
            label = f"turnout {ident}" + (f" ({turnout_names[ident]})" if ident in turnout_names else "")
            turnouts.append((label, "thrown" if action == "THROW" else "closed"))
        blocks = tuple(dict.fromkeys(_pretty(b) for _, b in _BLOCK_RE.findall(body)))
        waits = tuple(dict.fromkeys(_pretty(s) for _, s in _WAIT_RE.findall(body) if s.startswith("SENSOR_")
                                    or s.isdigit()))
        send = _SENDLOCO_RE.search(body)
        title = match.group(3) or f"{kind} {match.group(2)}"
        out.append(Route(kind, int(match.group(2)), title, title, "", tuple(turnouts), blocks, waits,
                         int(send.group(1)) if send else None, int(send.group(2)) if send else None))
    return out, ""


def read_names(path: pathlib.Path = NAMES) -> Tuple[Dict[Tuple[str, int], dict], str]:
    """{(kind, id): {"name", "about", "pinned"}}, problem. A missing file is no names."""
    path = pathlib.Path(path)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}, ""
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, f"cannot read {path.name}: {exc}"
    out: Dict[Tuple[str, int], dict] = {}
    for i, raw in enumerate(data.get("routes", [])):
        try:
            kind = str(raw.get("kind", "ROUTE")).upper()
            if kind not in KINDS:
                raise ValueError(f"kind must be ROUTE or AUTOMATION, not {kind!r}")
            ident = int(raw["id"])
            name = str(raw.get("name", "")).strip()
            if not name:
                raise ValueError("name is empty")
            out[(kind, ident)] = {"name": name[:120], "about": str(raw.get("about", "")).strip(),
                                  "pinned": bool(raw.get("pinned", False))}
        except (KeyError, TypeError, ValueError) as exc:
            return out, f"{path.name} routes[{i}]: {exc}"
    return out, ""


def load_routes(sketch: pathlib.Path = SKETCH, names: pathlib.Path = NAMES) -> Tuple[List[Route], List[str]]:
    """Every route and automation, named. Returns (routes, problems)."""
    found, problem = read_sketch(sketch)
    named, name_problem = read_names(names)
    problems = [p for p in (problem, name_problem) if p]
    out = []
    for route in found:
        extra = named.get((route.kind, route.id))
        if extra is not None:
            route = Route(route.kind, route.id, route.title, extra["name"], extra["about"], route.turnouts,
                          route.blocks, route.waits_for, route.loco, route.sequence, extra["pinned"])
        out.append(route)
    seen = {(r.kind, r.id) for r in found}
    for (kind, ident), extra in named.items():
        if (kind, ident) not in seen and not problem:
            out.append(Route(kind, ident, "", extra["name"], extra["about"], pinned=extra["pinned"], in_sketch=False))
    return out, problems


def route_name(routes: Sequence[Route], ident: int) -> str:
    """The descriptive name for </ START ident> (routes first, then automations), or ''."""
    for kind in KINDS:
        for route in routes:
            if route.kind == kind and route.id == ident:
                return route.name
    return ""


def run_rule(route: Route) -> Tuple[str, str]:
    """(how KITT LINK can start it, why). KITT LINK itself never sends: the lap runs as its own program."""
    if not route.in_sketch:
        return BLOCKED, "it is not in the flashed sketch, so the CSB1 does not know it"
    if route.kind == "ROUTE" and route.id == LAP_ROUTE:
        return LAP, ("runs as the supervised lap with the loco chosen in the Loco selector, in the terminal on "
                     "this tab: checklist, ON, GO, and Stop "
                     "at any time (stop sequence, power off confirmed)"
                     + (". Note: it also sets turnouts on the CSB1, which has no turnout IR foul check yet"
                        if route.turnouts else ""))
    if route.turnouts:
        return BLOCKED, ("it sets turnouts, and a turnout may be set only after its IR foul check confirms nothing "
                         "stands over the points. That check is not built yet, so every turnout counts as fouled")
    if route.waits_for:
        return BLOCKED, (f"it waits for {', '.join(route.waits_for)} before it frees "
                         f"{', '.join(route.blocks) or 'its blocks'}: until that sensor works it would hold them "
                         "until someone frees them by hand. Start it from debug mode once the sensor reports")
    if route.loco is not None:
        return NEEDS_DEBUG, (f"it drives loco {route.loco}, and only the lap test has a supervised runner. "
                             "Starting it needs debug mode in the Throttle window (Pi password)")
    return NEEDS_DEBUG, ("starting it sends </ START {0}> to the CSB1, which needs debug mode in the Throttle "
                         "window (Pi password, every command logged)").format(route.id)


@dataclass
class RouteRun:
    id: int
    ts: float
    by: str                         # the program that sent it ("lap_scheduler supervised", ...)
    result: str = "sent"            # "sent", "started", "rejected (<X>)", "refused by KITT", or the lap's result
    loco: Optional[int] = None
    muddied: bool = False           # its loco was also commanded before an answer: an <l> line proves nothing


@dataclass
class RouteHistory:
    """Every </ START n> the Pi sent to the CSB1 (tapped or seen over USB), newest last."""
    runs: List[RouteRun] = field(default_factory=list)
    locos: Dict[int, int] = field(default_factory=dict)      # route id -> loco it sends out (from the sketch)

    def update(self, link: str, direction: str, line: str, ts: float, prog: str = "") -> None:
        if link != "csb1":
            return
        line = line.strip()
        start = _START_RE.match(line)
        if start and direction in ("tx", "refused"):
            ident = int(start.group(1))
            self.runs.append(RouteRun(ident, ts, prog or "a program", "sent" if direction == "tx" else "refused by KITT",
                                      self.locos.get(ident)))
            del self.runs[:-HISTORY_KEEP]
            return
        if not self.runs:
            return
        last = self.runs[-1]
        if last.result != "sent" or ts - last.ts > REPLY_WINDOW_S:
            return
        if direction == "tx":
            # Another command to the same loco (a mute, a throttle) also makes the CSB1 report the loco, so a
            # later <l> line no longer shows that the route started.
            cmd = _LOCO_CMD_RE.match(line)
            if cmd and last.loco is not None and int(cmd.group(1) or cmd.group(2)) == last.loco:
                last.muddied = True
            return
        if direction != "rx":
            return
        if line.startswith("<X"):
            last.result = "rejected by the CSB1 (<X>)"
        else:
            loco = _LOCO_RE.match(line)
            if loco and last.loco is not None and int(loco.group(1)) == last.loco and not last.muddied:
                last.result = "started"

    def last(self, ident: Optional[int] = None) -> Optional[RouteRun]:
        for run in reversed(self.runs):
            if ident is None or run.id == ident:
                return run
        return None


LAP_PAIR_S = 15 * 60       # a lap log line (written when the lap ends) belongs to a START this much earlier


def last_run(run: Optional[RouteRun], now: dt.datetime,
             lap: Optional[Tuple[dt.datetime, str]] = None) -> Optional[Tuple[int, str]]:
    """(route id, 'today 14:05, completed (supervised lap)') for the newest run, or None.

    ``lap`` is the newest supervised lap from its log (when it ended, result). It is a route-101 run when it
    closes the newest START seen (route 101, sent no more than LAP_PAIR_S before the lap ended): then the
    START's time is shown with the lap's result. A completed lap with no START seen (KITT LINK was not
    running) counts on its own, at the time it ended, if it is newer than ``run``. Any other lap line (a
    lap cancelled before GO, say) is not a route run and is ignored here."""
    when = None if run is None else dt.datetime.fromtimestamp(run.ts)
    if lap is not None:
        if run is not None and run.id == LAP_ROUTE and dt.timedelta(0) <= lap[0] - when <= dt.timedelta(seconds=LAP_PAIR_S):
            return LAP_ROUTE, f"{_when(when, now)}, {lap[1]} (supervised lap)"
        if lap[1].startswith("completed") and (when is None or lap[0] > when):
            return LAP_ROUTE, f"{_when(lap[0], now)}, {lap[1]} (supervised lap)"
    if run is None:
        return None
    return run.id, f"{_when(when, now)}, {run.result} ({run.by})"


def last_run_text(run: Optional[RouteRun], routes: Sequence[Route], now: dt.datetime,
                  lap: Optional[Tuple[dt.datetime, str]] = None) -> str:
    """'101 · Test lap: … — today 14:05, completed (supervised lap)', or 'none seen'."""
    found = last_run(run, now, lap)
    if found is None:
        return "none seen"
    ident, text = found
    name = route_name(routes, ident)
    return f"{ident}{' · ' + name if name else ''} — {text}"


def _when(value: dt.datetime, now: dt.datetime) -> str:
    if value.date() == now.date():
        day = "today"
    elif value.date() == now.date() - dt.timedelta(days=1):
        day = "yesterday"
    else:
        day = value.strftime("%a %d %b")
    return f"{day} {value.strftime('%H:%M')}"
