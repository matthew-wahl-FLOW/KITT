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
- with a ``Focus`` (a loco picked in the loco table): its block outlined in magenta with the loco's
  number, the clear blocks on its path ahead in green, and the first block that is not clear in
  amber.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from services.pi_services import link_layout as lay
from services.pi_services import link_signals as sig

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

OCCUPIED_RED = "#D62728"
CLOSED_BLUE = "#1565C0"
THROWN_AMBER = "#E69500"
UNSET_GREY = "#C9C7BF"
UNKNOWN_GREY = "#9A9890"
TRAIN_MAGENTA = "#8E24AA"
PATH_GREEN = "#2E9E44"
STOP_AMBER = "#E69500"
FOCUS_MAGENTA = TRAIN_MAGENTA
# For the key beside the plan when a loco is picked.
FOCUS_KEY: Tuple[Tuple[str, str], ...] = (
    (FOCUS_MAGENTA, "picked loco's block"),
    (PATH_GREEN, "clear block on its path ahead"),
    (STOP_AMBER, "first block ahead not clear"),
)


@dataclass(frozen=True)
class LocoMark:
    """An active loco drawn on its block: a small side view, nose ``facing`` "right" or "left"."""

    label: str
    block: str
    facing: str = "right"
    colour: str = ""
    picked: bool = False


LOCO_GREY = "#5F6B78"
ICON_SCALE = 1.3


def _loco_icon(parent: ET.Element, x: float, y: float, mark: LocoMark, side: str) -> None:
    """A 30 x 10 side view centred on (x, y), nose to the right unless facing left, number beside it."""
    group = ET.SubElement(parent, _tag("g"))
    group.set("data-loco", mark.label)
    flip = -1 if mark.facing == "left" else 1
    group.set("transform", f"translate({x:g},{y:g}) scale({flip * ICON_SCALE:g},{ICON_SCALE:g})")
    body = mark.colour or LOCO_GREY
    edge = FOCUS_MAGENTA if mark.picked else "#1C1C1C"
    width = "1.4" if mark.picked else "0.5"
    parts = (
        ("rect", {"x": "-15", "y": "1.6", "width": "30", "height": "1.8", "fill": "#1C1C1C"}),     # frame
        ("rect", {"x": "-14", "y": "-3.4", "width": "19", "height": "5", "fill": body}),          # long hood
        ("rect", {"x": "5", "y": "-5", "width": "5", "height": "6.6", "fill": body}),             # cab
        ("rect", {"x": "10", "y": "-1.4", "width": "4.2", "height": "3", "fill": body}),          # nose
        ("rect", {"x": "6", "y": "-4", "width": "3", "height": "1.6", "fill": "#CFE3F5"}),        # window
        ("rect", {"x": "-12", "y": "3.4", "width": "8", "height": "1.8", "fill": "#262626"}),     # trucks
        ("rect", {"x": "4", "y": "3.4", "width": "8", "height": "1.8", "fill": "#262626"}),
    )
    for name, attrs in parts:
        el = ET.SubElement(group, _tag(name))
        for key, value in attrs.items():
            el.set(key, value)
        if name == "rect" and attrs.get("fill") == body:
            el.set("stroke", edge)
            el.set("stroke-width", width)
    text = ET.SubElement(parent, _tag("text"))
    text.set("x", f"{x + (22 if side == 'right' else -22):g}")
    text.set("y", f"{y + 3.5:g}")
    text.set("font-size", "9")
    text.set("font-weight", "bold")
    text.set("fill", FOCUS_MAGENTA if mark.picked else "#202020")
    text.set("text-anchor", "start" if side == "right" else "end")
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
    (OCCUPIED_RED, "block occupied (thick)"),
    (CLOSED_BLUE, "turnout set closed (main)"),
    (THROWN_AMBER, "turnout set thrown (bypass)"),
    (UNSET_GREY, "turnout leg not set"),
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


def _style_track(el: ET.Element, state: lay.LayoutState) -> None:
    block = el.get("data-block")
    turnout = el.get("data-turnout")
    block_state = state.block_state(block)
    if turnout is not None:
        seen = state.turnouts.get(turnout)
        if seen is not None:
            if (el.get("data-leg") == "thrown") != seen.thrown:
                el.set("stroke", UNSET_GREY)
                return
            if block_state != lay.OCCUPIED:
                el.set("stroke", THROWN_AMBER if seen.thrown else CLOSED_BLUE)
                el.set("stroke-width", "4")
                return
    if block_state == lay.OCCUPIED:
        el.set("stroke", OCCUPIED_RED)
        el.set("stroke-width", "5")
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


def styled_svg(svg_text: str, state: lay.LayoutState, focus: Optional[Focus] = None,
               locos: Tuple[LocoMark, ...] = ()) -> str:
    """A copy of the plan coloured for ``state``, with ``focus`` (a picked loco) and every active
    loco with a known block (``locos``) on top."""
    root = ET.fromstring(svg_text)
    _strip_signals(root)
    anchors = {el.get("data-loco-anchor"): el for el in root.iter() if el.get("data-loco-anchor")}
    if locos:
        layer = ET.SubElement(root, _tag("g"))
        layer.set("data-locos", "true")
        placed: Dict[str, int] = {}
        for mark in locos:
            anchor = anchors.get(mark.block)
            if anchor is None:
                continue
            n = placed.get(mark.block, 0)          # a second loco in the same block sits beside the first
            placed[mark.block] = n + 1
            side = anchor.get("data-text-side", "right")
            x = float(anchor.get("cx")) + (44 * n if side == "left" else -44 * n)
            _loco_icon(layer, x, float(anchor.get("cy")), mark, side)
    trains: Dict[str, str] = {name: seen.train for name, seen in state.blocks.items() if seen.train}
    for el in root.iter():
        if el.get("data-block") is not None:
            _style_track(el, state)
            if focus is not None:
                _style_focus(el, state, focus)
        label = el.get("data-label")
        if label is not None and label in state.diagram.blocks:
            if state.block_state(label) == lay.OCCUPIED:
                el.set("fill", OCCUPIED_RED)
                el.set("font-weight", "bold")
            if focus is not None and label == focus.block:
                el.set("fill", FOCUS_MAGENTA)
                el.set("font-weight", "bold")
                picked = ET.SubElement(el, _tag("tspan"))
                picked.set("fill", FOCUS_MAGENTA)
                picked.set("font-weight", "bold")
                picked.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                picked.text = f" ◆ {focus.loco}"
            elif label in trains:
                train = ET.SubElement(el, _tag("tspan"))
                train.set("fill", TRAIN_MAGENTA)
                train.set("font-weight", "bold")
                train.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                train.text = f" · {trains[label]}"
        if el.get("data-prog") == "track":
            state_prog = state.prog_state() if state.diagram.prog else None
            if state_prog == lay.PROG_LOCO:
                el.set("stroke", OCCUPIED_RED)
                el.set("stroke-width", "5")
            elif state_prog == lay.PROG_UNKNOWN:
                el.set("stroke-opacity", "0.35")
        if el.get("data-prog-state") is not None and state.diagram.prog is not None:
            prog = state.prog_state()
            el.text = {lay.PROG_LOCO: state.prog_text(), lay.PROG_EMPTY: "empty"}.get(prog, "?")
            el.set("fill", OCCUPIED_RED if prog == lay.PROG_LOCO else UNKNOWN_GREY)
            el.set("font-weight", "bold" if prog == lay.PROG_LOCO else "normal")
        turnout_label = el.get("data-turnout-label")
        if turnout_label is not None and turnout_label in state.turnouts:
            seen = state.turnouts[turnout_label]
            el.set("font-weight", "bold")
            if seen is None:
                el.set("fill", UNKNOWN_GREY)
                el.text = f"{turnout_label} ?"
            else:
                el.set("fill", THROWN_AMBER if seen.thrown else CLOSED_BLUE)
                el.text = f"{turnout_label} {'thrown' if seen.thrown else 'closed'}{'*' if seen.assumed else ''}"
    return ET.tostring(root, encoding="unicode")


def info_lines(state: lay.LayoutState, now: float, fmt_age) -> List[Tuple[str, Optional[str], bool]]:
    """(text, colour or None, bold) lines for the panel beside the plan."""
    out: List[Tuple[str, Optional[str], bool]] = [("BLOCKS", None, True)]
    for title, block_state, ts, train in state.block_lines():
        age = f"  {fmt_age(now - ts)}" if ts is not None else ""
        colour = OCCUPIED_RED if block_state == lay.OCCUPIED else UNKNOWN_GREY if block_state != lay.FREE else None
        out.append((f"{title:<16} {block_state}{'  ' + train if train else ''}{age}", colour,
                    block_state == lay.OCCUPIED))
    if state.diagram.prog is not None:
        out.append(("", None, False))
        out.append(("PROG TRACK", None, True))
        prog, seen = state.prog_state(), state.prog
        age = f"  {fmt_age(now - seen.ts)}" if seen.ts is not None else ""
        if prog == lay.PROG_LOCO:
            out.append((f"{state.prog_text()} on it ({seen.how}){age}", OCCUPIED_RED, True))
        elif prog == lay.PROG_EMPTY:
            out.append((f"empty ({seen.how}){age}", None, False))
        else:
            out.append(("unknown: read the address (R) or switch power on", UNKNOWN_GREY, False))
    out.append(("", None, False))
    out.append(("TURNOUTS", None, True))
    for name in state.turnouts:
        seen = state.turnouts[name]
        colour = UNKNOWN_GREY if seen is None else THROWN_AMBER if seen.thrown else CLOSED_BLUE
        out.append((state.turnout_word(name), colour, True))
    if not state.diagram.turnouts_reported:
        out.append(("* assumed: no turnout servos yet", UNKNOWN_GREY, False))
    out.append(("", None, False))
    reader = state.diagram.rfid_block
    out.append((f"RFID reader in {state.diagram.blocks[reader].title}" if reader
                else "RFID reader: not placed yet", UNKNOWN_GREY, False))
    return out
