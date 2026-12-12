"""Test table wiring: proposed cable routes on the table top, checked and drawn.

Reads hardware/wiring/test-table-routing.toml (runs drawn on the 4' x 8' plan, grouped by type: DCC,
logic, servo, power, USB) and:

- works out each run's one-way length from its path plus a service loop at each end (runs that branch
  off another run add the parent's length up to the branch point);
- checks each run with Cirkitt Designer's own tables and thresholds (cirkitt_wire, cirkitt_wirechecks):
  DCC conductors at the CSB1's trip current (WARN above 0.25 V, FAIL above 0.5 V per conductor), DC
  conductors against 1.5% / 2.5% of the voltage, gauge against the current when the current is known.
  When the current is not known it says how much the run could carry instead (never guessed);
- checks separation: a DCC run and a logic, servo or USB run must stay ``keep_apart_in`` apart when they
  run alongside, and cross at right angles when they cross;
- draws the proposal as an SVG with the wire list (``--write``).

The lengths come from the PLAN, not the real table, so every result is a proposal. Advice only: no
hardware, no ports. Python 3.11, standard library only.

    python3 -m services.pi_services.table_routing [--write] [--file F]
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_wire as cw
from services.pi_services import cirkitt_wirechecks as cwc

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FILE = ROOT / "hardware" / "wiring" / "test-table-routing.toml"
DEFAULT_SVG = ROOT / "hardware" / "wiring" / "test-table-routing.svg"
TRACK_PLAN = ROOT / "kitt" / "layouts" / "oval-4x8" / "track-plan.svg"
INFO = "INFO"
IN_PER_M = 1 / 0.0254
LOW_VOLTAGE = ("logic", "servo", "usb")

Point = Tuple[float, float]


@dataclass
class Group:
    id: str
    title: str
    draw: str
    net: str
    volts: Optional[float] = None
    clip: str = ""


@dataclass
class Run:
    id: str
    group: str
    title: str
    path: List[Point]
    status: str
    awg: Optional[int] = None
    conductors: List[str] = field(default_factory=list)
    colour: str = ""
    current_a: Optional[float] = None
    continues: Optional[str] = None
    carrying: Optional[int] = None
    label_at: float = 0.5          # where along its last segment the drawing puts the run's name
    frm: str = ""
    to: str = ""
    cirkitt: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class Routing:
    table: dict
    enclosure: dict
    rules: dict
    groups: Dict[str, Group]
    runs: List[Run]
    inside: List[dict]

    def run(self, ident: str) -> Run:
        return next(r for r in self.runs if r.id == ident)


@dataclass
class Check:
    subject: str
    check: str
    verdict: str
    text: str


# -- loading ----------------------------------------------------------------------------------

class RoutingError(ValueError):
    pass


def load(path: Path = DEFAULT_FILE) -> Routing:
    data = tomllib.loads(Path(path).read_text())
    groups = {g["id"]: Group(g["id"], g["title"], g["draw"], g["net"], g.get("volts"), g.get("clip", ""))
              for g in data.get("groups", [])}
    runs: List[Run] = []
    for r in data.get("runs", []):
        if r["group"] not in groups:
            raise RoutingError(f"run {r['id']}: unknown group {r['group']!r}")
        if len(r["path"]) < 2:
            raise RoutingError(f"run {r['id']}: a path needs at least two points")
        if r.get("status") not in ("placeholder", "known", "confirmed"):
            raise RoutingError(f"run {r['id']}: status must be placeholder, known or confirmed")
        if r.get("awg") is not None and r["awg"] not in cw.AMPACITY:
            raise RoutingError(f"run {r['id']}: awg {r['awg']} is not in Cirkitt's gauge table")
        runs.append(Run(r["id"], r["group"], r["title"], [tuple(p) for p in r["path"]], r["status"],
                        r.get("awg"), list(r.get("conductors", [])), r.get("colour", ""),
                        r.get("current_a"), r.get("continues"), frm=r.get("from", ""), to=r.get("to", ""),
                        cirkitt=list(r.get("cirkitt", [])), notes=list(r.get("notes", [])),
                        carrying=r.get("carrying"), label_at=float(r.get("label_at", 0.5))))
    ids = [r.id for r in runs] + [i["id"] for i in data.get("inside", [])]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise RoutingError(f"duplicate run ids: {', '.join(dupes)}")
    run_ids = [r.id for r in runs]
    for r in runs:
        if r.continues and r.continues not in run_ids:
            raise RoutingError(f"run {r.id}: continues unknown run {r.continues!r}")
    return Routing(data.get("table", {}), data.get("enclosure", {}), data.get("rules", {}), groups, runs,
                   list(data.get("inside", [])))


# -- geometry ---------------------------------------------------------------------------------

def path_length(path: Sequence[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(path, path[1:]))


def distance_along(path: Sequence[Point], p: Point) -> float:
    """Distance along ``path`` to the point on it nearest ``p``."""
    best, best_d, walked = 0.0, math.inf, 0.0
    for a, b in zip(path, path[1:]):
        seg = math.dist(a, b)
        t = 0.0 if seg == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / seg ** 2))
        q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        d = math.dist(p, q)
        if d < best_d - 1e-9:
            best, best_d = walked + t * seg, d
        walked += seg
    return best


def run_length_in(routing: Routing, run: Run) -> float:
    """One-way length in inches, from the enclosure: the parents' share up to each branch point, the
    run's own path, and a service loop at each end."""
    total, cur = path_length(run.path), run
    for _ in range(10):
        if not cur.continues:
            break
        parent = routing.run(cur.continues)
        total += distance_along(parent.path, cur.path[0])
        cur = parent
    return total + 2 * float(routing.rules.get("service_loop_in", 0.0))


def is_route(run: Run) -> bool:
    """A route (spine) carries other runs' cables and has no conductors of its own."""
    return not run.conductors


def carrying(run: Run) -> int:
    return run.carrying if run.carrying is not None else len(run.conductors)


def _cables_on(routing: Routing, route: Run) -> int:
    """Current-carrying conductors of every cable that follows this route (and routes off it)."""
    total = 0
    for child in routing.runs:
        if child.continues == route.id:
            total += _cables_on(routing, child) if is_route(child) else carrying(child)
    return total


def shared_bundle(routing: Routing, run: Run) -> int:
    """The most current-carrying conductors running together anywhere along this run, counting every
    cable tied along the same spine (they heat each other like one bundle). All cables on a spine share
    its first segment, at the enclosure, so that is where the count is largest."""
    worst, cur = carrying(run), run
    for _ in range(10):
        if not cur.continues:
            break
        parent = routing.run(cur.continues)
        worst = max(worst, _cables_on(routing, parent) if is_route(parent) else carrying(parent))
        cur = parent
    return max(worst, 1)


def _segments(path: Sequence[Point]) -> List[Tuple[Point, Point]]:
    return list(zip(path, path[1:]))


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _intersects(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    d1, d2 = _cross(q1, q2, p1), _cross(q1, q2, p2)
    d3, d4 = _cross(p1, p2, q1), _cross(p1, p2, q2)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    def on(o, a, p):
        return abs(_cross(o, a, p)) < 1e-9 and min(o[0], a[0]) - 1e-9 <= p[0] <= max(o[0], a[0]) + 1e-9 \
            and min(o[1], a[1]) - 1e-9 <= p[1] <= max(o[1], a[1]) + 1e-9
    return on(q1, q2, p1) or on(q1, q2, p2) or on(p1, p2, q1) or on(p1, p2, q2)


def _point_seg(p: Point, a: Point, b: Point) -> float:
    seg2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    if seg2 == 0:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / seg2))
    return math.dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))


def _seg_distance(p1: Point, p2: Point, q1: Point, q2: Point) -> float:
    if _intersects(p1, p2, q1, q2):
        return 0.0
    return min(_point_seg(p1, q1, q2), _point_seg(p2, q1, q2), _point_seg(q1, p1, p2), _point_seg(q2, p1, p2))


def _angle(p1: Point, p2: Point, q1: Point, q2: Point) -> float:
    """The angle between two segments, 0 to 90 degrees."""
    a = math.atan2(p2[1] - p1[1], p2[0] - p1[0]) - math.atan2(q2[1] - q1[1], q2[0] - q1[0])
    deg = abs(math.degrees(a)) % 180
    return min(deg, 180 - deg)


# -- checks -----------------------------------------------------------------------------------

def _max_amps_for_drop(limit_v: float, awg: int, length_m: float) -> float:
    return limit_v / (cw.ohm_per_m(awg) * length_m)


def check_run(routing: Routing, run: Run) -> List[Check]:
    group = routing.groups[run.group]
    out: List[Check] = []
    name = f"{run.id} {run.title}"
    if is_route(run):
        return [Check(name, "route", INFO, f"A route: {_cables_on(routing, run)} current-carrying conductors "
                                            "of the cables on it run together at its start (checked on each cable).")]
    if group.net == "ac":
        return [Check(name, "electrical", cc.SKIP, "Mains or power entry: not checked (Cirkitt never checks mains).")]
    length_m = run_length_in(routing, run) / IN_PER_M
    if run.awg is None:
        return [Check(name, "electrical", cc.CANNOT, "Needs a gauge (awg).")]
    bundle = shared_bundle(routing, run)
    low, high = cw.ampacity(run.awg, bundle)
    ohm = cw.ohm_per_m(run.awg) * length_m
    where = f"{cw.metres_text(length_m)} of {run.awg} AWG"
    if group.net == "dcc":
        trip = float(routing.rules.get("dcc_trip_a", 0) or 0)
        if not trip:
            out.append(Check(name, "drop at trip current", cc.CANNOT, "Needs the CSB1 trip current (rules.dcc_trip_a)."))
        else:
            drop = trip * ohm
            verdict = cc.OK if drop <= cwc.WIRE_DCC_WARN_V else cc.WARN if drop <= cwc.WIRE_DCC_FAIL_V else cc.FAIL
            out.append(Check(name, "drop at trip current", verdict,
                             f"{drop:.2f} V per conductor at {trip:g} A over {where} "
                             f"(WARN above {cwc.WIRE_DCC_WARN_V:g} V, FAIL above {cwc.WIRE_DCC_FAIL_V:g} V)"))
        if not any(c in run.colour.lower() for c in cwc.TRACK_COLOURS):
            out.append(Check(name, "colour", INFO, "Track power is red/black by convention (hardware/wiring/README.md)."))
    volts = group.volts
    trip = float(routing.rules.get("dcc_trip_a", 0) or 0)
    if group.net == "dcc" and run.current_a is None and trip:
        verdict = cc.OK if trip <= low else cc.WARN if trip <= high else cc.FAIL
        out.append(Check(name, "gauge at trip current", verdict,
                         f"{trip:g} A (worst case, the CSB1 trips there) on {run.awg} AWG, {bundle} running together "
                         f"(rated {low:.2f} A at 60 degC)"))
    elif run.current_a is not None:
        amps = run.current_a
        verdict = cc.OK if amps <= low else cc.WARN if amps <= high else cc.FAIL
        out.append(Check(name, "gauge vs current", verdict,
                         f"{amps:g} A on {run.awg} AWG, {bundle} running together (rated {low:.2f} A at 60 degC)"))
        if group.net != "dcc":
            if volts:
                pct = amps * ohm / volts * 100
                verdict = cc.OK if pct <= cwc.WIRE_DROP_WARN_PCT else cc.WARN if pct <= cwc.WIRE_DROP_FAIL_PCT else cc.FAIL
                out.append(Check(name, "voltage drop", verdict, f"{pct:.2f}% of {volts:g} V per conductor over {where}"))
            else:
                out.append(Check(name, "voltage drop", cc.CANNOT, "Needs the supply voltage of this group."))
    else:
        text = f"Current not known. {where} carries up to {low:.2f} A within the 60 degC rating ({bundle} running together)"
        if group.net != "dcc":
            if volts:
                text += f", and up to {_max_amps_for_drop(volts * cwc.WIRE_DROP_WARN_PCT / 100, run.awg, length_m):.2f} A " \
                        f"for a {cwc.WIRE_DROP_WARN_PCT:g}% drop on {volts:g} V"
            else:
                text += "; the drop needs the supply voltage"
        out.append(Check(name, "gauge vs current", cc.CANNOT, text + "."))
    return out


def check_separation(routing: Routing) -> List[Check]:
    keep = float(routing.rules.get("keep_apart_in", 0.0))
    tol = float(routing.rules.get("cross_tolerance_deg", 10.0))
    out: List[Check] = []
    dcc = [r for r in routing.runs if routing.groups[r.group].net == "dcc"]
    low = [r for r in routing.runs if r.group in LOW_VOLTAGE]
    for a in dcc:
        for b in low:
            for p1, p2 in _segments(a.path):
                for q1, q2 in _segments(b.path):
                    ang = _angle(p1, p2, q1, q2)
                    if _intersects(p1, p2, q1, q2):
                        if abs(90 - ang) > tol:
                            out.append(Check(f"{a.id} x {b.id}", "crossing", cc.WARN,
                                             f"cross at {ang:.0f} degrees; cross DCC at right angles"))
                    elif ang < 30 and _seg_distance(p1, p2, q1, q2) < keep:
                        out.append(Check(f"{a.id} x {b.id}", "separation", cc.WARN,
                                         f"{_seg_distance(p1, p2, q1, q2):.1f} in apart alongside DCC; keep {keep:g} in"))
    if not out:
        out.append(Check("all runs", "separation", cc.OK,
                         f"DCC stays {keep:g} in from logic, servo and USB runs alongside it and crosses them at right angles"))
    return out


def check_all(routing: Routing) -> List[Check]:
    out: List[Check] = []
    for run in routing.runs:
        out += check_run(routing, run)
    return out + check_separation(routing)


def worst(checks: Sequence[Check]) -> str:
    for v in (cc.FAIL, cc.WARN, cc.CANNOT, cc.OK, cc.SKIP, INFO):
        if any(c.verdict == v for c in checks):
            return v
    return cc.OK


# -- text -------------------------------------------------------------------------------------

def render_text(routing: Routing) -> str:
    lines = ["Test table wiring: proposed routes (PLAN geometry, not measured; do not wire from this)", ""]
    for run in routing.runs:
        g = routing.groups[run.group]
        length = run_length_in(routing, run)
        lines.append(f"{run.id:8} {g.id:6} {run.status:11} {run.awg or '-':>3} AWG  ~{length:5.0f} in "
                     f"({length / IN_PER_M:4.2f} m)  {run.title}")
    for item in routing.inside:
        lines.append(f"{item['id']:8} {item['group']:6} {item['status']:11}  inside the enclosure  {item['title']}")
    lines += ["", "Checks (Cirkitt thresholds, docs/cirkitt-designer.md 9.5):"]
    for c in check_all(routing):
        lines.append(f"  {c.verdict:12} {c.subject}: {c.check}: {c.text}")
    return "\n".join(lines)


# -- drawing ----------------------------------------------------------------------------------

S = 6.0                      # px per inch, as the track plan
LEGEND_NOTE_LINES = 12       # the notes under the legend (render_svg asserts the count)
OX, OY = 40.0, 70.0          # table's north-west corner on the canvas
PLAN_OX, PLAN_OY = 52.0, 60.0   # the same corner in track-plan.svg


def _xy(p: Point) -> Tuple[float, float]:
    return OX + p[0] * S, OY + p[1] * S


def _track_paths() -> List[str]:
    """The plan's track and gap paths, moved onto this canvas."""
    if not TRACK_PLAN.exists():
        return []
    text = TRACK_PLAN.read_text()
    out = []
    for m in re.finditer(r'<path data-block="[^"]+"(?: data-turnout="[^"]+" data-leg="[^"]+")? stroke="[^"]+" d="([^"]+)"/>', text):
        out.append(f'<path d="{m.group(1)}" stroke="#9A9A94" stroke-width="3" fill="none"/>')
    gaps = re.search(r'<path data-gaps="true" d="([^"]+)"', text)
    if gaps:
        out.append(f'<path d="{gaps.group(1)}" stroke="#D85A30" stroke-width="2" fill="none"/>')
    return out


def render_svg(routing: Routing) -> str:
    w_in = float(routing.table.get("width_in", 96))
    d_in = float(routing.table.get("depth_in", 48))
    checks = check_all(routing)
    rows = len(routing.runs) + len(routing.inside)
    width, table_h = 1000, OY + d_in * S + 30
    legend_bottom = OY + 6 + 18 + len(routing.groups) * 34 + 6 + LEGEND_NOTE_LINES * 14
    list_top = max(table_h, legend_bottom) + 20
    height = int(list_top + 34 + rows * 17 + 20)
    o: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        'font-family="sans-serif" font-size="11">',
        "  <title>KITT test table: proposed wiring routes (draft for the owner's review)</title>",
        f'  <rect width="{width}" height="{height}" fill="#ffffff"/>',
        '  <text x="40" y="24" font-size="15" font-weight="bold">KITT test table wiring: proposed routes</text>',
        '  <text x="40" y="42" fill="#B03A2E" font-weight="bold">PROPOSAL, NOT MEASURED. DO NOT WIRE FROM THIS. '
        'Drawn on the 4\' x 8\' plan; dashed = placeholder.</text>',
        '  <text x="40" y="58" fill="#555">Generated from hardware/wiring/test-table-routing.toml by '
        'services/pi_services/table_routing.py --write</text>',
        f'  <rect x="{OX}" y="{OY}" width="{w_in * S}" height="{d_in * S}" rx="4" fill="#F1EFE8" stroke="#888780"/>',
        f'  <g transform="translate({OX - PLAN_OX},{OY - PLAN_OY})">',
    ]
    o += ["    " + p for p in _track_paths()]
    o.append("  </g>")
    enc = routing.enclosure
    if enc:
        x, y = _xy((enc["x_in"], enc["y_in"]))
        dash = ' stroke-dasharray="5 3"' if enc.get("status") == "placeholder" else ""
        o.append(f'  <rect x="{x:.1f}" y="{y:.1f}" width="{enc["w_in"] * S:.1f}" height="{enc["h_in"] * S:.1f}" '
                 f'fill="#FFFFFF" stroke="#2C2C2A" stroke-width="1.5"{dash}/>')
        o.append(f'  <text x="{x + 4:.1f}" y="{y + 14:.1f}" font-size="10" font-weight="bold">CONTROL</text>')
        o.append(f'  <text x="{x + 4:.1f}" y="{y + 26:.1f}" font-size="10">ENCLOSURE</text>')
        o.append(f'  <text x="{x + 4:.1f}" y="{y + 38:.1f}" font-size="9" fill="#555">Pi, CSB1, Mega, Maestro,</text>')
        o.append(f'  <text x="{x + 4:.1f}" y="{y + 49:.1f}" font-size="9" fill="#555">BD20s? (draft position)</text>')
        o.append(f'  <text x="{x + 4:.1f}" y="{y + 60:.1f}" font-size="9" fill="#555">front faces south</text>')
        for ex in enc.get("exits", []):
            g = routing.groups.get(ex.get("group", ""))
            ex_x, ex_y = _xy(tuple(ex["at"]))
            o.append(f'  <rect x="{ex_x - 4:.1f}" y="{ex_y - 4:.1f}" width="8" height="8" fill="#FFFFFF" '
                     f'stroke="{g.draw if g else "#2C2C2A"}" stroke-width="2" data-exit="{escape(ex["id"])}"/>')
    for label, p in (("B1", (5, 36)), ("B2", (88, 36)), ("B3", (48, -0.4)), ("B4", (48, 1.6)),
                     ("B5", (48, 47.4)), ("B6", (48, 41.1)), ("T1", (31, -0.4)), ("T2", (63, -0.4)),
                     ("T3", (63, 47.4)), ("T4", (31, 47.4))):
        x, y = _xy(p)
        o.append(f'  <text x="{x:.1f}" y="{y:.1f}" font-size="9" fill="#5F5E5A">{label}</text>')
    for run in routing.runs:
        g = routing.groups[run.group]
        pts = " ".join(f"{_xy(p)[0]:.1f},{_xy(p)[1]:.1f}" for p in run.path)
        dash = ' stroke-dasharray="7 4"' if run.status == "placeholder" else ""
        wide = 4 if g.net == "dcc" else 2.5
        o.append(f'  <polyline points="{pts}" fill="none" stroke="{g.draw}" stroke-width="{wide}"{dash} '
                 f'stroke-linejoin="round" data-run="{run.id}" data-group="{g.id}"/>')
        ex, ey = _xy(run.path[-1])
        o.append(f'  <circle cx="{ex:.1f}" cy="{ey:.1f}" r="3" fill="{g.draw}"/>')
    for run in routing.runs:
        g = routing.groups[run.group]
        (ax, ay), (bx, by) = _xy(run.path[-2]), _xy(run.path[-1])
        mx, my = ax + (bx - ax) * run.label_at, ay + (by - ay) * run.label_at
        if abs(bx - ax) < 1:              # vertical: label beside it
            o.append(f'  <text x="{mx + 4:.1f}" y="{my:.1f}" font-size="9" fill="{g.draw}" font-weight="bold">{run.id}</text>')
        else:
            o.append(f'  <text x="{mx:.1f}" y="{my - 4:.1f}" font-size="9" fill="{g.draw}" font-weight="bold" '
                     f'text-anchor="middle">{run.id}</text>')
    # legend
    lx, ly = OX + w_in * S + 24, OY + 6
    o.append(f'  <text x="{lx}" y="{ly}" font-weight="bold">Groups (drawing colours)</text>')
    for i, g in enumerate(routing.groups.values()):
        y = ly + 18 + i * 34
        o.append(f'  <line x1="{lx}" y1="{y}" x2="{lx + 28}" y2="{y}" stroke="{g.draw}" stroke-width="4"/>')
        o.append(f'  <text x="{lx + 36}" y="{y + 4}">{escape(g.title)}</text>')
        o.append(f'  <text x="{lx + 36}" y="{y + 17}" fill="#555" font-size="10">clip: {escape(g.clip)}</text>')
    ry = ly + 18 + len(routing.groups) * 34 + 6
    rules = routing.rules
    for i, t in enumerate((f"DCC keeps {rules.get('keep_apart_in', '?')} in from low-voltage runs",
                           "and crosses them at right angles.",
                           f"{rules.get('service_loop_in', '?')} in service loop at each end.",
                           "Squares = enclosure downspouts, one group each.",
                           "All BD20s inside the enclosure (black only",
                           "through each sense hole): one black home",
                           "run per block, red common per trunk.",
                           f"Separation check: {worst(check_separation(routing))}",
                           "",
                           "Orange ticks = the PLAN's 16 gaps. The owner's",
                           "table: inside rails of T1 and T4 gapped;",
                           "the rest is not recorded.")):
        o.append(f'  <text x="{lx}" y="{ry + i * 14}" font-size="10">{escape(t)}</text>')
    assert i + 1 == LEGEND_NOTE_LINES
    # wire list
    ty = list_top
    o.append(f'  <text x="40" y="{ty}" font-weight="bold">Wire list (lengths estimated from the plan, including service loops)</text>')
    head = ("Run", "Group", "Status", "AWG", "Length", "Insulation", "Check", "What it carries")
    cols = (40, 112, 160, 232, 266, 330, 470, 560)
    for c, h in zip(cols, head):
        o.append(f'  <text x="{c}" y="{ty + 18}" font-weight="bold" font-size="10">{h}</text>')
    y = ty + 34
    by_run: Dict[str, List[Check]] = {}
    for c in checks:
        by_run.setdefault(c.subject.split(" ")[0], []).append(c)
    for run in routing.runs:
        length = run_length_in(routing, run)
        verdict = worst(by_run.get(run.id, []))
        colour = "#B03A2E" if verdict in (cc.FAIL, cc.WARN) else "#2C2C2A"
        cells = (run.id, run.group, run.status, str(run.awg or "-"), f"{length / IN_PER_M:.2f} m",
                 run.colour[:24], verdict, run.title)
        for c, t in zip(cols, cells):
            fill = colour if c == 470 else "#2C2C2A"
            o.append(f'  <text x="{c}" y="{y}" font-size="10" fill="{fill}">{escape(t)}</text>')
        y += 17
    for item in routing.inside:
        cells = (item["id"], item["group"], item["status"], "-", "inside", "", "", item["title"])
        for c, t in zip(cols, cells):
            o.append(f'  <text x="{c}" y="{y}" font-size="10" fill="#555">{escape(t)}</text>')
        y += 17
    o.append("</svg>")
    return "\n".join(o) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", type=Path, default=DEFAULT_FILE)
    ap.add_argument("--write", action="store_true", help="regenerate the SVG next to the TOML")
    args = ap.parse_args(argv)
    routing = load(args.file)
    print(render_text(routing))
    if args.write:
        out = args.file.with_suffix(".svg")
        out.write_text(render_svg(routing))
        print(f"\nwrote {out}")
    return 1 if any(c.verdict == cc.FAIL for c in check_all(routing)) else 0


if __name__ == "__main__":
    sys.exit(main())
