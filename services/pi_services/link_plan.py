"""Recolour a layout's track-plan SVG from what the Link Monitor last saw.

The plan (for example kitt/layouts/oval-4x8/track-plan.svg) is the same drawing as in the layout's
README. Its track pieces carry ``data-block``; turnout legs also carry ``data-turnout`` and
``data-leg`` (closed or thrown); labels carry ``data-label`` or ``data-turnout-label``.
``styled_svg()`` returns a copy with:

- an occupied block drawn red and thicker, its label red and bold, with the train name if known;
- a block with a detector but no report yet drawn faded; free and no-detector blocks as drawn;
- for each turnout, the leg it is set to in the turnout's colour (blue closed, amber thrown) and
  the other leg pale grey, with the turnout's name in the same colour. A turnout that is reported
  but not yet seen keeps the drawing's colours and a grey name;
- no signal lamps: the plan file marks where the real block-entrance lamps will stand
  (``data-signal``), but trains run both ways, so KITT LINK leaves them off its map;
- each active loco's ID on its block (``LocoMark``);
- with a ``Focus`` (a loco picked in the loco table): its block outlined in magenta, the clear blocks on its path ahead in green, and the first block that is not clear in
  amber;
- with ``occupancy`` (the occupancy engine's view, occupancy.py): after each block's label, where its
  state comes from ([S] sensor, [L] logic, [S+L] both, [?] unknown); a block OCCUPIED by logic only drawn
  red and dashed; a block whose occupancy is UNKNOWN hatched in amber (``OCCUPANCY_KEY`` explains them).

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from services.pi_services import link_layout as lay
from services.pi_services import link_signals as sig

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

# Track colours (owner, 2026-12-11): every block one washed-out Flow Engineering blue; an occupied block
# solid Flow blue (#0000DD, flowengineering.ca); the next block ahead of a train mid blue; the leg a
# turnout is not set for thin and dashed. Turnout labels are plain text. Colour is kept for meaning.
OCCUPIED_BLUE = "#0000DD"
TRACK_WASHED = "#C4C4F4"
PENDING_BLUE = "#7070EA"
UNSET_GREY = "#B9B7AF"
UNKNOWN_GREY = "#9A9890"
TURNOUT_TEXT = "#202020"
GAP_BLACK = "#111111"
TRAIN_MAGENTA = "#8E24AA"
PATH_GREEN = "#2E9E44"
STOP_AMBER = "#E69500"
FOCUS_MAGENTA = TRAIN_MAGENTA
# For the key beside the plan when a loco is picked.
FOCUS_KEY: Tuple[Tuple[str, str], ...] = (
    (FOCUS_MAGENTA, "picked loco"),
    (PATH_GREEN, "clear path ahead"),
    (STOP_AMBER, "ahead not clear"),
)


@dataclass(frozen=True)
class LocoMark:
    """An active loco shown on its block by its ID. ``facing`` is kept for when the map shows which
    way a loco points; the map does not use it now."""

    label: str
    block: str
    facing: str = "right"
    colour: str = ""
    picked: bool = False


LOCO_GREY = "#3D4752"


def _loco_icon(parent: ET.Element, x: float, y: float, mark: LocoMark, side: str) -> None:
    """The loco's ID on its block, centred on the anchor (no picture: that is in the loco table)."""
    text = ET.SubElement(parent, _tag("text"))
    text.set("data-loco", mark.label)
    text.set("x", f"{x:g}")
    text.set("y", f"{y + 4:g}")
    text.set("font-size", "12")
    text.set("font-weight", "bold")
    text.set("text-anchor", "middle")
    text.set("fill", FOCUS_MAGENTA if mark.picked else (mark.colour or LOCO_GREY))
    text.set("stroke", "#FFFFFF")
    text.set("stroke-width", "3")
    text.set("paint-order", "stroke")
    text.text = mark.label


@dataclass
class Focus:
    """A loco picked in the table: where it is and its path ahead (see link_locos.paths)."""

    loco: str
    block: Optional[str]
    clear: List[str] = field(default_factory=list)
    stop: List[str] = field(default_factory=list)

# For the key beside the plan: (colour, meaning).
KEY: Tuple[Tuple[str, str], ...] = (
    (OCCUPIED_BLUE, "occupied"),
    (PENDING_BLUE, "next block ahead of a train"),
    (TRACK_WASHED, "track (not occupied, or not known)"),
    (UNSET_GREY, "turnout leg not set (dashed)"),
    (GAP_BLACK, "block boundary (gap)"),
)


# The occupancy engine's marks (occupancy.py): source tag colours, and the key beside the plan.
SOURCE_COLOURS = {"SENSOR": "#1B5E20", "LOGIC": "#1565C0", "SENSOR+LOGIC": "#00695C", "UNKNOWN": "#B45309"}
SOURCE_TAGS = {"SENSOR": "S", "LOGIC": "L", "SENSOR+LOGIC": "S+L", "UNKNOWN": "?"}
HATCH_AMBER = "#E69500"
HATCH_ID = "kitt-unknown-hatch"
OCCUPANCY_KEY: Tuple[Tuple[str, str, str], ...] = (
    ("[S]", SOURCE_COLOURS["SENSOR"], "detector"),
    ("[L]", SOURCE_COLOURS["LOGIC"], "logic (blue dashed: a train may be here)"),
    ("[S+L]", SOURCE_COLOURS["SENSOR+LOGIC"], "both"),
    ("[?]", SOURCE_COLOURS["UNKNOWN"], "UNKNOWN (amber hatching)"),
)


class PlanError(ValueError):
    """The plan SVG cannot be read or does not name the layout's blocks and turnouts."""


def _tag(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


def load_plan(path: pathlib.Path, diagram: lay.Diagram) -> str:
    """Read the plan and check it draws every block and both legs of every turnout."""
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8")
        root = ET.fromstring(text)
    except (OSError, ET.ParseError) as exc:
        raise PlanError(f"cannot read plan {path}: {exc}") from exc
    if root.tag != _tag("svg"):
        raise PlanError(f"{path} is not an SVG drawing")
    blocks, legs, lamps = set(), set(), set()
    heads = {h.name for h in diagram.signals.heads} if diagram.signals is not None else set()
    for el in root.iter():
        lamp = el.get("data-signal")
        if lamp is not None:
            if lamp not in heads or lamp in lamps:
                raise PlanError(f"{path}: data-signal {lamp!r} is not a block end in [signals], or is drawn twice")
            lamps.add(lamp)
        block = el.get("data-block")
        if block is not None:
            if block not in diagram.blocks:
                raise PlanError(f"{path}: data-block {block!r} is not in map.toml")
            blocks.add(block)
        turnout = el.get("data-turnout")
        if turnout is not None:
            if turnout not in diagram.turnouts or el.get("data-leg") not in ("closed", "thrown"):
                raise PlanError(f"{path}: turnout leg {turnout!r}/{el.get('data-leg')!r} is not valid")
            legs.add((turnout, el.get("data-leg")))
    missing = set(diagram.blocks) - blocks
    if missing:
        raise PlanError(f"{path}: block(s) {sorted(missing)} are not drawn")
    missing_legs = {(t, leg) for t in diagram.turnouts for leg in ("closed", "thrown")} - legs
    if missing_legs:
        raise PlanError(f"{path}: turnout legs {sorted(missing_legs)} are not drawn")
    if diagram.prog is not None and root.find(f".//*[@data-prog='track']") is None:
        raise PlanError(f"{path}: the programming track (data-prog=\"track\") is not drawn")
    if heads - lamps:
        raise PlanError(f"{path}: signal lamps {sorted(heads - lamps)} are not drawn")
    return text


def _style_track(el: ET.Element, state: lay.LayoutState, pending: Sequence[str] = ()) -> None:
    """One piece of track: washed blue; the leg a turnout is not set for thin and dashed; an occupied
    block solid Flow blue; the next block ahead of a train (``pending``) mid blue; UNKNOWN faded."""
    block = el.get("data-block")
    turnout = el.get("data-turnout")
    block_state = state.block_state(block)
    el.set("stroke", TRACK_WASHED)
    el.set("stroke-width", "5")
    if turnout is not None:
        seen = state.turnouts.get(turnout)
        if seen is not None and (el.get("data-leg") == "thrown") != seen.thrown:
            el.set("stroke", UNSET_GREY)
            el.set("stroke-width", "2")
            el.set("stroke-dasharray", "4 3")
            return
    if block_state == lay.OCCUPIED:
        el.set("stroke", OCCUPIED_BLUE)
        el.set("stroke-width", "7")
    elif block in pending:
        el.set("stroke", PENDING_BLUE)
        el.set("stroke-width", "6")
        if block_state == lay.UNKNOWN:
            el.set("stroke-opacity", "0.6")
    elif block_state == lay.UNKNOWN:
        el.set("stroke-opacity", "0.35")


def _strip_signals(root: ET.Element) -> None:
    for parent in list(root.iter()):
        for child in list(parent):
            if child.get("data-signal") is not None or child.get("data-signals") is not None \
                    or child.get("data-legend") == "signal":
                parent.remove(child)


def _style_focus(el: ET.Element, state: lay.LayoutState, focus: Focus) -> None:
    block = el.get("data-block")
    turnout = el.get("data-turnout")
    if turnout is not None:
        seen = state.turnouts.get(turnout)
        if seen is not None and (el.get("data-leg") == "thrown") != seen.thrown:
            return                              # the leg the points are not set for
    if block == focus.block:
        el.set("stroke", FOCUS_MAGENTA)
        el.set("stroke-width", "7")
        el.set("stroke-opacity", "1")
    elif block in focus.clear:
        el.set("stroke", PATH_GREEN)
        el.set("stroke-width", "6")
        el.set("stroke-opacity", "1")
    elif block in focus.stop:
        el.set("stroke", STOP_AMBER)
        el.set("stroke-width", "6")
        el.set("stroke-dasharray", "6 4")
        el.set("stroke-opacity", "1")


def _placements(root: ET.Element, locos: Tuple[LocoMark, ...]) -> List[Tuple[LocoMark, float, float, str]]:
    """(mark, x, y, text side) for each loco drawn: at its block's ``data-loco-anchor``; a second loco
    in the same block sits 40 units beside the first."""
    anchors = {el.get("data-loco-anchor"): el for el in root.iter() if el.get("data-loco-anchor")}
    placed: Dict[str, int] = {}
    out = []
    for mark in locos:
        anchor = anchors.get(mark.block)
        if anchor is None:
            continue
        n = placed.get(mark.block, 0)
        placed[mark.block] = n + 1
        side = anchor.get("data-text-side", "right")
        x = float(anchor.get("cx")) + (40 * n if side == "left" else -40 * n)
        out.append((mark, x, float(anchor.get("cy")), side))
    return out


MARK_HIT = 22.0         # a click this close (drawing units) to a loco's ID picks it


def mark_positions(svg_text: str, locos: Tuple[LocoMark, ...]) -> Dict[str, Tuple[float, float]]:
    """Where each loco's ID is drawn on the plan (drawing units), by its label, as styled_svg draws it."""
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError:
        return {}
    return {mark.label: (x, y) for mark, x, y, _side in _placements(root, locos)}


def hit_mark(positions: Dict[str, Tuple[float, float]], x: float, y: float, radius: float = MARK_HIT) -> Optional[str]:
    """The label of the loco whose ID is nearest a click at (x, y), within ``radius``; None if none."""
    best: Optional[Tuple[float, str]] = None
    for label, (mx, my) in positions.items():
        d = ((mx - x) ** 2 + (my - y) ** 2) ** 0.5
        if d <= radius and (best is None or d < best[0]):
            best = (d, label)
    return best[1] if best else None


def _set_leg(el: ET.Element, state: lay.LayoutState) -> bool:
    """False for a turnout leg the points are not set to (drawn grey, left alone)."""
    turnout = el.get("data-turnout")
    seen = state.turnouts.get(turnout) if turnout is not None else None
    return seen is None or (el.get("data-leg") == "thrown") == seen.thrown


def _occupancy_layer(root: ET.Element, occupancy: Mapping[str, Tuple[str, str]], state: lay.LayoutState) -> None:
    """Amber hatching under every block whose occupancy is UNKNOWN (only the legs a turnout is set to)."""
    unknown = {b for b, (st, _) in occupancy.items() if st == "UNKNOWN"}
    if not unknown:
        return
    defs = ET.Element(_tag("defs"))
    pattern = ET.SubElement(defs, _tag("pattern"), {"id": HATCH_ID, "patternUnits": "userSpaceOnUse", "width": "6",
                                                    "height": "6", "patternTransform": "rotate(45)"})
    ET.SubElement(pattern, _tag("rect"), {"width": "3", "height": "6", "fill": HATCH_AMBER})
    layer = ET.Element(_tag("g"), {"data-occupancy-hatch": "true", "fill": "none"})
    for el in list(root.iter()):
        if el.get("data-block") in unknown and el.get("d") is not None and _set_leg(el, state):
            ET.SubElement(layer, _tag("path"), {"d": el.get("d"), "stroke": f"url(#{HATCH_ID})",
                                                "stroke-width": "11", "stroke-opacity": "0.8"})
    tracks = next((i for i, child in enumerate(root) if child.tag == _tag("g")), len(root))
    root.insert(tracks, layer)                 # under the track, so the rails stay on top
    root.insert(0, defs)


def _style_occupancy(el: ET.Element, occupancy: Mapping[str, Tuple[str, str]], state: lay.LayoutState) -> None:
    """A block the engine says is OCCUPIED, but no detector shows, is drawn Flow blue; dashed when only logic
    says so."""
    block = el.get("data-block")
    found = occupancy.get(block)
    if found is None or found[0] != "OCCUPIED" or state.block_state(block) == lay.OCCUPIED or not _set_leg(el, state):
        return
    el.set("stroke", OCCUPIED_BLUE)
    el.set("stroke-width", "5")
    el.set("stroke-opacity", "1")
    if found[1] == "LOGIC":
        el.set("stroke-dasharray", "9 5")


def _source_tag(el: ET.Element, source: str) -> None:
    """[S] / [L] / [S+L] / [?] after a block's label: where its occupancy comes from."""
    tag = ET.SubElement(el, _tag("tspan"))
    tag.set("data-occupancy-source", source)
    tag.set("fill", SOURCE_COLOURS.get(source, UNKNOWN_GREY))
    tag.set("font-weight", "bold")
    tag.set("font-size", "11")
    tag.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    tag.text = f" [{SOURCE_TAGS.get(source, '?')}]"


def _num(value: Optional[str]) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def panel_svg(svg_text: str, pad: float = 12.0) -> str:
    """The plan cropped for KITT LINK's Monitor panel, so the track fills it: the legend row is dropped (the
    panel's Key button says the same) and the viewBox shrinks to the drawn track and its labels (the
    board's rectangles across, the topmost label to the bottom of the drawing above the legend). The
    viewBox keeps drawing units, so click positions only need its origin added (PlanView does)."""
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError:
        return svg_text
    box = [_num(v) for v in (root.get("viewBox") or "").replace(",", " ").split()]
    if len(box) != 4 or any(v is None for v in box):
        return svg_text
    vx, vy, vw, vh = box
    legend_top = None
    for child in list(root):
        if child.get("data-legend") == "true":
            ys = [_num(el.get(a)) for el in child.iter() for a in ("y", "y1", "y2", "cy")]
            ys = [y for y in ys if y is not None]
            if ys:
                legend_top = min(ys) if legend_top is None else min(legend_top, min(ys))
            root.remove(child)
    rects = []
    for el in root.iter(_tag("rect")):
        x, y, w, h = (_num(el.get(a)) for a in ("x", "y", "width", "height"))
        if w is None or h is None or (w >= vw and h >= vh):        # the white page behind everything
            continue
        rects.append((x or 0.0, y or 0.0, w, h))
    tops = [_num(el.get("y")) for el in root.iter(_tag("text"))]
    tops = [t - 14 for t in tops if t is not None]                  # a 12 px label's top is about 14 above
    if not rects:
        return ET.tostring(root, encoding="unicode")
    left = max(vx, min(r[0] for r in rects) - pad)
    right = min(vx + vw, max(r[0] + r[2] for r in rects) + pad)
    top = max(vy, min([r[1] for r in rects] + tops) - 2)
    bottom = vy + vh if legend_top is None else min(vy + vh, legend_top - pad)
    if right - left < 10 or bottom - top < 10:
        return ET.tostring(root, encoding="unicode")
    root.set("viewBox", f"{left:g} {top:g} {right - left:g} {bottom - top:g}")
    root.set("width", f"{right - left:g}")
    root.set("height", f"{bottom - top:g}")
    return ET.tostring(root, encoding="unicode")


def styled_svg(svg_text: str, state: lay.LayoutState, focus: Optional[Focus] = None,
               locos: Tuple[LocoMark, ...] = (), occupancy: Optional[Mapping[str, Tuple[str, str]]] = None,
               pending: Sequence[str] = ()) -> str:
    """A copy of the plan coloured for ``state``, with ``focus`` (a picked loco) and every active
    loco with a known block (``locos``) on top. ``occupancy``: block -> (state, source) from the
    occupancy engine (occupancy.py, link_occupancy.plan_marks): source tags, logic-only occupation and
    UNKNOWN hatching. ``pending``: the next block ahead of each train, only where nothing is guessed
    (link_locos.next_block)."""
    root = ET.fromstring(svg_text)
    _strip_signals(root)
    if locos:
        layer = ET.SubElement(root, _tag("g"))
        layer.set("data-locos", "true")
        for mark, x, y, side in _placements(root, locos):
            _loco_icon(layer, x, y, mark, side)
    trains: Dict[str, str] = {name: seen.train for name, seen in state.blocks.items() if seen.train}
    for el in root.iter():
        if el.get("data-gaps") is not None:
            el.set("stroke", GAP_BLACK)
            el.set("stroke-width", "3")
        if el.get("data-block") is not None:
            _style_track(el, state, pending)
            if occupancy:
                _style_occupancy(el, occupancy, state)
            if focus is not None:
                _style_focus(el, state, focus)
        label = el.get("data-label")
        if label is not None and label in state.diagram.blocks:
            if state.block_state(label) == lay.OCCUPIED:
                el.set("fill", OCCUPIED_BLUE)
                el.set("font-weight", "bold")
            if focus is not None and label == focus.block:
                el.set("fill", FOCUS_MAGENTA)          # the picked loco's ID is drawn on the block itself
                el.set("font-weight", "bold")
            elif label in trains:
                train = ET.SubElement(el, _tag("tspan"))
                train.set("fill", TRAIN_MAGENTA)
                train.set("font-weight", "bold")
                train.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                train.text = f" · {trains[label]}"
            if occupancy and label in occupancy:
                _source_tag(el, occupancy[label][1])
        if el.get("data-prog") == "track":
            state_prog = state.prog_state() if state.diagram.prog else None
            if state_prog == lay.PROG_LOCO:
                el.set("stroke", OCCUPIED_BLUE)
                el.set("stroke-width", "5")
            elif state_prog == lay.PROG_UNKNOWN:
                el.set("stroke-opacity", "0.35")
        if el.get("data-prog-state") is not None and state.diagram.prog is not None:
            prog = state.prog_state()
            el.text = {lay.PROG_LOCO: state.prog_text(), lay.PROG_EMPTY: "empty"}.get(prog, "?")
            el.set("fill", OCCUPIED_BLUE if prog == lay.PROG_LOCO else UNKNOWN_GREY)
            el.set("font-weight", "bold" if prog == lay.PROG_LOCO else "normal")
        turnout_label = el.get("data-turnout-label")
        if turnout_label is not None and turnout_label in state.turnouts:
            seen = state.turnouts[turnout_label]
            el.set("font-weight", "bold")
            if seen is None:
                el.set("fill", UNKNOWN_GREY)
                el.text = f"{turnout_label} ?"
            else:
                el.set("fill", TURNOUT_TEXT)
                el.text = f"{turnout_label} {'thrown' if seen.thrown else 'closed'}{'*' if seen.assumed else ''}"
    if occupancy:
        _occupancy_layer(root, occupancy, state)
    return ET.tostring(root, encoding="unicode")


def info_lines(state: lay.LayoutState, now: float, fmt_age) -> List[Tuple[str, Optional[str], bool]]:
    """(text, colour or None, bold) lines for the panel beside the plan."""
    out: List[Tuple[str, Optional[str], bool]] = [("BLOCKS", None, True)]
    for title, block_state, ts, train in state.block_lines():
        age = f"  {fmt_age(now - ts)}" if ts is not None else ""
        colour = OCCUPIED_BLUE if block_state == lay.OCCUPIED else UNKNOWN_GREY if block_state != lay.FREE else None
        out.append((f"{title:<16} {block_state}{'  ' + train if train else ''}{age}", colour,
                    block_state == lay.OCCUPIED))
    if state.diagram.prog is not None:
        out.append(("", None, False))
        out.append(("PROG TRACK", None, True))
        prog, seen = state.prog_state(), state.prog
        age = f"  {fmt_age(now - seen.ts)}" if seen.ts is not None else ""
        if prog == lay.PROG_LOCO:
            out.append((f"{state.prog_text()} on it ({seen.how}){age}", OCCUPIED_BLUE, True))
        elif prog == lay.PROG_EMPTY:
            out.append((f"empty ({seen.how}){age}", None, False))
        else:
            out.append(("unknown: read the address (R) or switch power on", UNKNOWN_GREY, False))
    out.append(("", None, False))
    out.append(("TURNOUTS", None, True))
    for name in state.turnouts:
        seen = state.turnouts[name]
        colour = UNKNOWN_GREY if seen is None else TURNOUT_TEXT
        out.append((state.turnout_word(name), colour, True))
    if not state.diagram.turnouts_reported:
        out.append(("* assumed: no turnout servos yet", UNKNOWN_GREY, False))
    out.append(("", None, False))
    reader = state.diagram.rfid_block
    out.append((f"RFID reader in {state.diagram.blocks[reader].title}" if reader
                else "RFID reader: not placed yet", UNKNOWN_GREY, False))
    return out
