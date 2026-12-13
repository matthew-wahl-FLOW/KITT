"""KITT LINK's Cirkitt Designer tab (docs/cirkitt-designer.md).

Five panels, as designed: Design (with the draft editor and Devices & pins), Simulate and Build work;
Test and LIVE say which step brings them.

- Design: the pin-level wiring (cirkitt_model.py) drawn with Cairo. Wires in their insulation
  colour, wider for heavier gauges, dashed while a placeholder. Mouse wheel zooms, drag pans,
  click picks a part or a wire and shows its details. The wire schedule sits underneath.
- Simulate: the gauge and load checks (cirkitt_checks.py) and the electrical rules check
  (cirkitt_erc.py) in one list.

No serial port, no command, no device. It never writes the repository's files: edits go to a draft on
the Pi (cirkitt_edit.py) and exports go where the person chooses. The tab is a developer-mode tab (row X10 of
docs/permission-modes.md). Developer mode is not built yet, so KITT LINK shows it only when started
with --cirkitt-preview: a PLACEHOLDER gate, to be replaced by kitt_modes.py.

GTK 3 through the caller's gi modules (passed in, as the rest of KITT LINK does).
"""

from __future__ import annotations

import pathlib
import threading
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import cirkitt_anim as canim
from services.pi_services import cirkitt_build as cb
from services.pi_services import cirkitt_circuit as ccir
from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_edit as ed
from services.pi_services import cirkitt_editor_gui as ceg
from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_inventory as cinv
from services.pi_services import cirkitt_live as clive
from services.pi_services import kitt_inventory as ki
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_scene as cs
from services.pi_services import cirkitt_scope as cscope
from services.pi_services import cirkitt_test_gui as ctg
from services.pi_services import cirkitt_wirechecks as wc
from services.pi_services import link_admin as lad
from services.pi_services import link_system as ls

PANELS = ("Design", "Simulate", "Build", "Test", "LIVE")
VERDICT_COLOURS = {cc.FAIL: "#C62828", ce.ERROR: "#C62828", cc.WARN: "#B45309", cc.OK: "#1A7F37",
                   cc.CANNOT: "#5F5F5F", cc.SKIP: "#8A8A8A", ce.INFO: "#8A8A8A"}
VERDICT_ORDER = {v: i for i, v in enumerate((ce.ERROR, cc.FAIL, cc.WARN, cc.CANNOT, cc.OK, ce.INFO, cc.SKIP))}
# Halo around a wire whose own checks found a problem (rgba).
HALOS = {cc.FAIL: (0.78, 0.16, 0.16, 0.35), cc.WARN: (0.95, 0.60, 0.05, 0.35)}
HEADER = ("CIRKITT DESIGNER · DEVELOPER PREVIEW",
          "Shown because KITT LINK was started with --cirkitt-preview (a placeholder until developer mode "
          "exists). Edits go to a draft, never to the repository's files. Draft wiring with placeholders: "
          "do not wire from this.")


def simulate_rows(system: Optional[ls.System], wiring: Optional[cm.Wiring], inventory=None
                  ) -> List[Tuple[str, str, str, str]]:
    """(verdict, item, check, detail) from the load checks, the ERC and the inventory cross-checks,
    worst first."""
    rows: List[Tuple[str, str, str, str]] = []
    if system is not None:
        for r in cc.run_checks(system).results:
            detail = r.text if not r.missing else r.text + " Needs: " + "; ".join(r.missing)
            rows.append((r.verdict, r.subject, r.check, detail))
    if wiring is not None:
        for f in ce.run_erc(wiring):
            rows.append((f.level, f.subject, f.rule, f.text))
        for r in wc.run(wiring):
            detail = r.text if not r.missing else r.text + " Needs: " + "; ".join(r.missing)
            rows.append((r.verdict, r.subject, r.check, detail))
    for f in cinv.run(wiring, inventory):
        rows.append((f.level, f.subject, f.rule, f.text))
    return sorted(rows, key=lambda row: VERDICT_ORDER.get(row[0], 99))


class Model:
    """The files as last read, or why they could not be read."""

    def __init__(self, system_path: pathlib.Path, draft_dir: Optional[pathlib.Path] = None) -> None:
        self.system_path = system_path
        self.draft_dir = draft_dir            # where drafts are saved (services/data/cirkitt in KITT LINK)
        self.draft: Optional[ed.Draft] = None
        self.editing = False
        self.stages: Dict[str, str] = {}
        self.wire_flags: Dict[str, str] = {}      # wire id -> worst per-wire check
        self.system: Optional[ls.System] = None
        self.wiring: Optional[cm.Wiring] = None
        self.scene: Optional[cs.Scene] = None
        self.inventory: Optional[ki.Inventory] = None
        self.inventory_error = ""
        self.error = ""
        self.reload()

    def reload(self) -> None:
        """Read the files again. Never raises: whatever goes wrong is kept in ``error`` and shown."""
        self.error = ""
        try:
            self.system = ls.load_system(self.system_path)
        except ls.SystemError_ as exc:
            self.system, self.error = None, str(exc)
        except Exception as exc:      # a malformed file must not take KITT LINK down
            self.system, self.error = None, f"{type(exc).__name__}: {exc}"
        try:
            self.inventory, self.inventory_error = cinv.load()
        except Exception as exc:      # as above
            self.inventory, self.inventory_error = None, f"{type(exc).__name__}: {exc}"
        stages = {place: item.stage for place, item in cinv.stage_by_place(self.inventory).items()}
        self.stages = stages
        try:
            self.wiring = self.draft.wiring() if (self.editing and self.draft) else cm.load_wiring(self.system_path)
            self.scene = cs.build_scene(self.wiring, stages)
            self.wire_flags = wc.worst_by_wire(wc.run(self.wiring))
        except cm.ModelError as exc:
            self.wiring, self.scene = None, None
            self.error = self.error or str(exc)
        except Exception as exc:      # as above
            self.wiring, self.scene = None, None
            self.error = self.error or f"{type(exc).__name__}: {exc}"

    def start_editing(self) -> str:
        """Edit as a draft: resume the saved one, else start from the repository files. Returns a warning
        ("" if none). Raises cm.ModelError when the files cannot be read."""
        warnings: List[str] = []
        if self.draft is None and self.draft_dir is not None:
            self.draft, warnings = ed.resume(self.draft_dir, self.system_path)
        if self.draft is None:
            self.draft = ed.start(self.system_path)
        self.editing = True
        self.reload()
        return "; ".join(warnings)

    def stop_editing(self) -> None:
        self.editing = False
        self.reload()

    def after_edit(self) -> None:
        """Rebuild from the draft after a change (the change was already checked)."""
        try:
            self.wiring = self.draft.wiring()
            self.scene = cs.build_scene(self.wiring, self.stages)
            self.wire_flags = wc.worst_by_wire(wc.run(self.wiring))
            self.error = ""
        except Exception as exc:
            self.wiring, self.scene, self.error = None, None, f"{type(exc).__name__}: {exc}"


def render_png(scene: Optional[cs.Scene], width: int, height: int, scale: float, offset: Tuple[float, float],
               picked: Optional[Tuple[str, str]] = None, family: str = "Sans", error: str = "",
               flags: Optional[Dict[str, str]] = None, colours: Optional[Dict[str, Tuple[float, float, float]]] = None,
               dots: Optional[Dict[str, List[Tuple[float, float]]]] = None,
               box_colours: Optional[Dict[str, Tuple[float, float, float]]] = None,
               box_notes: Optional[Dict[str, str]] = None) -> bytes:
    """The Design drawing as PNG bytes, drawn with pycairo. (GTK's own Cairo hand-over needs
    python3-gi-cairo, which is not installed; a PNG shown in a Gtk.Image needs nothing extra.)
    ``flags``: wire id -> its worst per-wire check (cirkitt_wirechecks): WARN and FAIL get a halo.
    ``colours``: wire id -> a colour to draw it in instead of its insulation (voltage or current mode).
    ``dots``: wire id -> the animated current's dot centres (cirkitt_anim).
    ``box_colours`` / ``box_notes``: place id -> an outline colour and a short line (the LIVE panel)."""
    import cairo
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, max(1, width), max(1, height))
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()

    def text(x: float, y: float, words: str, size: float, rgb=(0.13, 0.13, 0.13), bold: bool = False,
             right: bool = False) -> None:
        cr.select_font_face(family, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(size)
        extents = cr.text_extents(words)
        cr.set_source_rgb(*rgb)
        cr.move_to(x - extents.x_advance if right else x, y + size)
        cr.show_text(words)

    def path(points) -> None:
        cr.move_to(*points[0])
        for point in points[1:]:
            cr.line_to(*point)

    if scene is None:
        text(16, 16, error or "No wiring loaded.", 13, (0.78, 0.16, 0.16))
    else:
        cr.translate(*offset)
        cr.scale(scale, scale)
        picked_wire = picked[1] if picked and picked[0] == "wire" else None
        picked_place = picked[1] if picked and picked[0] == "place" else None
        for trace in scene.traces:
            halo = HALOS.get((flags or {}).get(trace.wire, ""))
            if halo is not None:
                cr.set_source_rgba(*halo)
                cr.set_line_width(trace.width + 10)
                cr.set_dash([])
                path(trace.points)
                cr.stroke()
            if trace.wire == picked_wire:
                cr.set_source_rgba(1.0, 0.85, 0.2, 0.8)
                cr.set_line_width(trace.width + 6)
                cr.set_dash([])
                path(trace.points)
                cr.stroke()
            cr.set_source_rgb(*((colours or {}).get(trace.wire, trace.rgb)))
            cr.set_line_width(trace.width)
            cr.set_dash([6, 4] if trace.dashed else [])
            path(trace.points)
            cr.stroke()
        cr.set_dash([])
        for wire, centres in (dots or {}).items():          # the moving current (Falstad's yellow dots)
            for x, y in centres:
                cr.arc(x, y, 2.6, 0, 6.2832)
                cr.set_source_rgb(0.98, 0.80, 0.05)
                cr.fill_preserve()
                cr.set_source_rgb(0.45, 0.35, 0.0)
                cr.set_line_width(0.6)
                cr.stroke()
        for trace in scene.traces:
            x = trace.points[2][0]
            y = (trace.points[2][1] + trace.points[3][1]) / 2
            text(x + 3, y - 12, trace.label, 9, (0.35, 0.35, 0.35))
        for box in scene.boxes.values():
            edge = (0.62, 0.62, 0.62) if box.placeholder else (0.13, 0.13, 0.13)
            cr.rectangle(box.x, box.y, box.w, box.h)
            cr.set_source_rgb(*((0.98, 0.98, 0.98) if box.placeholder else (1, 1, 1)))
            cr.fill_preserve()
            if box.place == picked_place:
                cr.set_source_rgb(0.85, 0.6, 0.0)
                cr.set_line_width(3)
            elif box_colours and box.place in box_colours:
                cr.set_source_rgb(*box_colours[box.place])
                cr.set_line_width(3)
            else:
                cr.set_source_rgb(*edge)
                cr.set_line_width(1.2)
            cr.set_dash([5, 3] if box.placeholder else [])
            cr.stroke()
            if box_notes and box_notes.get(box.place):
                note = box_notes[box.place]
                text(box.x + 6, box.y + box.h - 14, note if len(note) <= 34 else note[:33] + "…", 9,
                     (box_colours or {}).get(box.place, (0.35, 0.35, 0.35)))
            cr.set_dash([])
            text(box.x + 6, box.y + 4, f"{box.ref}  {box.title}", 11, edge, bold=True)
            if box.stage:
                fill, ink = cinv.STAGE_RGB.get(box.stage, ((0.9, 0.9, 0.9), (0.3, 0.3, 0.3)))
                word = box.stage.upper()
                cr.select_font_face(family, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                cr.set_font_size(9)
                width = cr.text_extents(word).x_advance + 8
                cr.rectangle(box.x + box.w - width - 4, box.y + 18, width, 13)
                cr.set_source_rgb(*fill)
                cr.fill()
                text(box.x + box.w - width, box.y + 19, word, 9, ink, bold=True)
            text(box.x + 6, box.y + 19, box.part + ("  PLACEHOLDER" if box.placeholder else ""), 9, (0.45, 0.45, 0.45))
            for mark in box.pins.values():
                cr.set_source_rgb(*edge)
                cr.arc(mark.at[0], mark.at[1], 2.5, 0, 6.2832)
                cr.fill()
                if mark.left:
                    text(mark.at[0] + 6, mark.at[1] - 6, mark.name, 9, edge)
                else:
                    text(mark.at[0] - 6, mark.at[1] - 6, mark.name, 9, edge, right=True)
    import io
    out = io.BytesIO()
    surface.write_to_png(out)
    return out.getvalue()


def drawing_unavailable() -> str:
    """'' when the Design drawing can be made; otherwise why not (pycairo, python3-cairo, is missing)."""
    import importlib.util
    try:
        found = importlib.util.find_spec("cairo") is not None
    except (ImportError, ValueError):
        found = False
    if not found:
        return ("The drawing needs pycairo (the python3-cairo package), which is not installed here. "
                "The wire schedule below, Simulate and Build still work.")
    return ""


def build_export_allowed(model) -> Tuple[bool, str]:
    """Build's Export writes wire lists and labels people wire from: never from an unreviewed draft."""
    if model.wiring is None:
        return False, "Nothing to build from."
    if model.editing:
        return False, ("SHOWING AN UNREVIEWED DRAFT: Export is off while editing. Switch Edit draft off to build "
                       "from the repository files.")
    return True, ""


SCOPE_COLOURS = {"v": [(0.10, 0.60, 0.20), (0.10, 0.40, 0.80)], "i": [(0.80, 0.55, 0.0), (0.75, 0.20, 0.55)]}


def render_scope_png(result: Optional[cscope.ScopeResult], width: int, height: int, family: str = "Sans",
                     trigger: bool = True, message: str = "") -> bytes:
    """The scope screen as PNG bytes (pycairo): 10 x 8 divisions, each channel on its own per-division
    scale around the centre line (green and blue for voltages, amber and purple for currents), the
    time base along the bottom. ``trigger``: start at the first channel's first rising crossing of its
    mean, so a repeating wave stands still."""
    import cairo
    import io
    width, height = max(1, width), max(1, height)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    left, top, right, bottom = 8.0, 8.0, width - 8.0, height - 8.0
    w, h = right - left, bottom - top
    cr.select_font_face(family, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(11)
    # Grid: 10 x 8 divisions, the centre lines darker.
    for i in range(11):
        x = left + w * i / 10
        cr.set_source_rgb(*((0.70, 0.70, 0.70) if i == 5 else (0.88, 0.88, 0.88)))
        cr.move_to(x, top)
        cr.line_to(x, bottom)
        cr.stroke()
    for j in range(9):
        y = top + h * j / 8
        cr.set_source_rgb(*((0.70, 0.70, 0.70) if j == 4 else (0.88, 0.88, 0.88)))
        cr.move_to(left, y)
        cr.line_to(right, y)
        cr.stroke()
    if result is None or not result.t or not result.series:
        cr.set_source_rgb(0.4, 0.4, 0.4)
        cr.move_to(left + 6, top + 18)
        cr.show_text(message or "Pick channels and press Run.")
        out = io.BytesIO()
        surface.write_to_png(out)
        return out.getvalue()
    first = result.channels[0].label or result.channels[0].ref
    start = 0
    if trigger and first in result.series:
        values = result.series[first]
        start = cscope.trigger_index(values, result.readouts[first].mean)
    t0, t_end = result.t[start], result.t[-1]
    span = max(result.t[-1] - result.t[0], 1e-12)
    used = {"v": 0, "i": 0}
    for ch in result.channels:
        label = ch.label or ch.ref
        values = result.series.get(label)
        if values is None:
            continue
        colour = SCOPE_COLOURS[ch.kind][min(used[ch.kind], 1)]
        used[ch.kind] += 1
        per_div = result.per_div[label]
        cr.set_source_rgb(*colour)
        cr.set_line_width(1.6)
        moved = False
        for k in range(start, len(values)):
            x = left + w * (result.t[k] - t0) / span
            if x > right:
                break
            y = top + h / 2 - (values[k] / per_div) * (h / 8)
            y = min(max(y, top), bottom)
            if moved:
                cr.line_to(x, y)
            else:
                cr.move_to(x, y)
                moved = True
        cr.stroke()
    # Decoded packets: a dashed marker at each start bit, its meaning beside it.
    for n, packet in enumerate(result.decoded):
        x = left + w * (packet.start_s - t0) / span
        if not left <= x <= right:
            continue
        cr.set_source_rgb(*((0.75, 0.15, 0.15) if not packet.ok else (0.40, 0.40, 0.40)))
        cr.set_line_width(1.0)
        cr.set_dash([3, 3])
        cr.move_to(x, top)
        cr.line_to(x, bottom)
        cr.stroke()
        cr.set_dash([])
        cr.move_to(min(x + 3, right - 160), top + 28 + 14 * (n % 3))
        cr.show_text(packet.text())
    cr.set_source_rgb(0.35, 0.35, 0.35)
    cr.move_to(left + 4, top + 13)                        # inside the grid: never clipped by the panel
    cr.show_text(f"{cscope.format_value(span / 10, 's')}/div" + ("  (triggered)" if trigger and start else ""))
    out = io.BytesIO()
    surface.write_to_png(out)
    return out.getvalue()


def fit_view(scene: Optional[cs.Scene], width: int, height: int) -> Tuple[float, Tuple[float, float]]:
    """(scale, offset) that fits the whole scene in width x height, centred."""
    if scene is None or scene.width <= 0 or scene.height <= 0 or width <= 0 or height <= 0:
        return 1.0, (0.0, 0.0)
    scale = min(width / scene.width, height / scene.height, 2.0)
    return scale, ((width - scene.width * scale) / 2 - scene.left * scale,
                   (height - scene.height * scale) / 2 - scene.top * scale)


class Canvas:
    """The Design drawing: rendered to an image, with zoom (mouse wheel), pan (drag) and pick (click)."""

    def __init__(self, Gtk, Gdk, model: Model, on_pick: Callable[[Optional[Tuple[str, str]]], None],
                 family: str = "Sans", overlay: Optional[Callable[[], Dict]] = None) -> None:
        """``overlay``: a function giving render_png's overlay arguments (the LIVE panel's drawing);
        without it, the animated current view's."""
        self.overlay = overlay
        from gi.repository import GdkPixbuf
        self.Gdk, self.GdkPixbuf = Gdk, GdkPixbuf
        self.model, self.on_pick, self.family = model, on_pick, family
        self.area = Gtk.ScrolledWindow()          # EXTERNAL: the picture never asks for more room than it has
        self.area.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
        self.area.set_size_request(300, 200)
        self.events = Gtk.EventBox()
        self.image = Gtk.Image()
        # Without pycairo the drawing cannot be made: say so once, in place of the picture, instead of a
        # traceback on every resize, scroll or drag. The schedule, Simulate and Build still work.
        # Missing pycairo is the one lasting reason (it needs a package); any other drawing error is shown in
        # place of the picture and tried again on the next change (self.failed).
        self.unavailable = drawing_unavailable()
        self.failed = ""
        if self.unavailable:
            note = Gtk.Label(label=self.unavailable)
            note.set_line_wrap(True)
            self.events.add(note)
        else:
            self.events.add(self.image)
        self.area.add(self.events)
        self.events.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.BUTTON_PRESS_MASK
                               | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.events.connect("scroll-event", self._scroll)
        self.events.connect("button-press-event", self._press)
        self.events.connect("button-release-event", self._release)
        self.events.connect("motion-notify-event", self._motion)
        self.area.connect("size-allocate", self._allocated)
        self.size = (0, 0)
        self.scale: Optional[float] = None      # None: fit to the space on the next render
        self.offset = (0.0, 0.0)
        self.drag: Optional[Tuple[float, float, float, float]] = None
        self.moved = False
        self.picked: Optional[Tuple[str, str]] = None
        # The animated current view: on/off, colour mode, speed, each wire's dot phase, the DC solution.
        self.anim = {"on": False, "mode": "as built", "slider": 1.0, "phases": {}, "flows": None}

    def _allocated(self, widget, alloc) -> None:
        size = (alloc.width, alloc.height)
        if size != self.size:
            self.size = size
            self.scale = None
            self.render()

    def fit(self) -> None:
        self.scale = None
        self.render()

    def render(self) -> None:
        width, height = self.size
        if width <= 1 or height <= 1 or self.unavailable:
            return
        if self.scale is None:
            self.scale, self.offset = fit_view(self.model.scene, width, height)
        try:
            data = render_png(self.model.scene, width, height, self.scale, self.offset, self.picked, self.family,
                              self.model.error, self.model.wire_flags,
                              **(self.overlay() if self.overlay else dict(zip(("colours", "dots"), self._overlay()))))
        except Exception as exc:          # never a traceback per mouse move: show why instead
            message = (f"The drawing cannot be shown: {type(exc).__name__}: {exc}\n"
                       "It is tried again on the next change, Reload files or Fit drawing.")
            if message != self.failed:
                self.failed = message
                self._show(self._note(message))
            return
        if self.failed:                   # it works again (after Reload files, say): back to the picture
            self.failed = ""
            self._show(self.image)
        loader = self.GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(data)
        loader.close()
        self.image.set_from_pixbuf(loader.get_pixbuf())

    def _overlay(self):
        """(colours, dots) for render_png from the animated current view's state."""
        flows = self.anim["flows"]
        if flows is None or self.model.wiring is None or self.model.scene is None:
            return None, None
        colours = canim.wire_colours(self.anim["mode"], self.model.wiring.wires, flows.wire_amps, flows.pin_volts)
        dot_map = None
        if self.anim["on"]:
            dot_map = {}
            for trace in self.model.scene.traces:
                if abs(flows.wire_amps.get(trace.wire, 0.0)) >= canim.MIN_AMPS:
                    dot_map[trace.wire] = canim.dots(trace.points, self.anim["phases"].get(trace.wire, 0.0))
        return colours, dot_map

    def _note(self, text: str):
        from gi.repository import Gtk
        note = Gtk.Label(label=text)
        note.set_line_wrap(True)
        return note

    def _show(self, widget) -> None:
        child = self.events.get_child()
        if child is widget:
            return
        if child is not None:
            self.events.remove(child)
        self.events.add(widget)
        widget.show()

    def to_drawing(self, x: float, y: float) -> Tuple[float, float]:
        scale = self.scale or 1.0
        return (x - self.offset[0]) / scale, (y - self.offset[1]) / scale

    def _scroll(self, widget, event) -> bool:
        if self.scale is None:
            return True
        if event.direction == self.Gdk.ScrollDirection.SMOOTH:
            factor = 0.9 if event.delta_y > 0 else 1.1
        else:
            factor = 1.1 if event.direction == self.Gdk.ScrollDirection.UP else 0.9
        before = self.to_drawing(event.x, event.y)
        self.scale = max(0.1, min(8.0, self.scale * factor))
        self.offset = (event.x - before[0] * self.scale, event.y - before[1] * self.scale)
        self.render()
        return True

    def _press(self, widget, event) -> bool:
        if event.button == 1:
            self.drag = (event.x, event.y, *self.offset)
            self.moved = False
        return True

    def _motion(self, widget, event) -> bool:
        if self.drag is not None:
            dx, dy = event.x - self.drag[0], event.y - self.drag[1]
            if abs(dx) + abs(dy) > 3:
                self.moved = True
            if self.moved:
                self.offset = (self.drag[2] + dx, self.drag[3] + dy)
                self.render()
        return True

    def _release(self, widget, event) -> bool:
        if event.button == 1 and self.drag is not None:
            if not self.moved and self.model.scene is not None:
                self.pick(cs.hit(self.model.scene, self.to_drawing(event.x, event.y), 5.0 / (self.scale or 1.0)))
            self.drag = None
        return True

    def pick(self, picked: Optional[Tuple[str, str]]) -> None:
        self.picked = picked
        self.render()
        self.on_pick(picked)


def safe_page(Gtk, Gdk, system_path: pathlib.Path = ls.DEFAULT_SYSTEM, draft_dir: Optional[pathlib.Path] = None,
              live_source: Optional[Callable] = None):
    """build_page, but anything that goes wrong gives a page saying why instead of an exception, so the
    Cirkitt tab can never stop KITT LINK (Monitor, HALT banner, STOP LAP) from starting."""
    try:
        return build_page(Gtk, Gdk, system_path, draft_dir, live_source)
    except Exception as exc:
        note = Gtk.Label(xalign=0, yalign=0)
        note.set_line_wrap(True)
        note.set_selectable(True)
        note.set_text(unavailable_text(exc))
        return note, {}


def unavailable_text(exc: BaseException) -> str:
    return (f"Cirkitt tab not available: {type(exc).__name__}: {exc}\n\nThe rest of KITT LINK is not affected. "
            "Check the wiring and part files with: python3 -m services.pi_services.cirkitt_erc")


def build_page(Gtk, Gdk, system_path: pathlib.Path = ls.DEFAULT_SYSTEM, draft_dir: Optional[pathlib.Path] = None,
               live_source: Optional[Callable] = None):
    """``live_source()``: (KITT LINK's MonitorState, now, fmt_age), read in memory by the LIVE panel."""
    """The tab's page. Returns (page widget, helpers dict) where helpers has "reload" and "pick"
    (for tests and snapshots)."""
    model = Model(pathlib.Path(system_path), pathlib.Path(draft_dir) if draft_dir else None)
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    page.set_border_width(6)
    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    title = Gtk.Label(xalign=0)
    title.set_markup(f'<span foreground="#B45309" weight="bold">{HEADER[0]}</span>  '
                     f'<span foreground="#8A8A8A">{HEADER[1]}</span>')
    title.set_line_wrap(True)
    head.pack_start(title, True, True, 0)
    reload_button = Gtk.Button(label="Reload files")
    fit_button = Gtk.Button(label="Fit drawing")
    head.pack_end(reload_button, False, False, 0)
    head.pack_end(fit_button, False, False, 0)
    page.pack_start(head, False, False, 0)
    status = Gtk.Label(xalign=0)
    page.pack_start(status, False, False, 0)
    panels = Gtk.Notebook()
    page.pack_start(panels, True, True, 0)

    # -- Design --
    details = Gtk.Label(xalign=0, yalign=0)
    details.set_line_wrap(True)
    details.set_selectable(True)
    details.set_size_request(260, -1)

    def show_details(picked: Optional[Tuple[str, str]]) -> None:
        if picked is None or model.wiring is None:
            details.set_text("Click a part or a wire for its details.\n\nMouse wheel zooms, drag pans.")
            return
        kind, ident = picked
        item = cinv.stage_by_place(model.inventory).get(ident) if kind == "place" else None
        lines = (cs.place_details(model.wiring, ident, item) if kind == "place"
                 else cs.wire_details(model.wiring, ident))
        details.set_text("\n".join(lines))
        if kind == "wire":
            for row in schedule:
                if row[0] == ident:
                    schedule_view.get_selection().select_iter(row.iter)

    family = lad.ui_font(f.get_name() for f in page.get_pango_context().list_families()) or "Sans"
    canvas = Canvas(Gtk, Gdk, model, show_details, family)
    design_top = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
    frame = Gtk.Frame()
    frame.add(canvas.area)
    design_top.pack1(frame, True, False)
    side = Gtk.ScrolledWindow()
    side.set_size_request(280, -1)
    side.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    details.set_margin_start(8)
    side.add(details)
    design_top.pack2(side, False, False)
    schedule = Gtk.ListStore(str, str, str, str, str, str, str, str, str, str)
    schedule_view = Gtk.TreeView(model=schedule)
    for i, heading in enumerate(("Wire", "From", "To", "Net", "Colour", "Gauge", "Length", "Status", "Checks")):
        column = Gtk.TreeViewColumn(heading, Gtk.CellRendererText(), text=i, **({"foreground": 9} if i == 8 else {}))
        column.set_resizable(True)
        schedule_view.append_column(column)

    def schedule_picked(selection) -> None:
        store, it = selection.get_selected()
        if it is not None and canvas.picked != ("wire", store[it][0]):
            canvas.picked = ("wire", store[it][0])
            canvas.render()
            details.set_text("\n".join(cs.wire_details(model.wiring, store[it][0])) if model.wiring else "")

    schedule_view.get_selection().connect("changed", schedule_picked)
    schedule_scroll = Gtk.ScrolledWindow()
    schedule_scroll.set_size_request(-1, 150)
    schedule_scroll.add(schedule_view)
    editor = ceg.EditorBar(Gtk, model, lambda keep: refill(keep), lambda: canvas.picked,
                           lambda: page.get_toplevel())
    wiring_split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
    wiring_split.pack1(design_top, True, False)
    wiring_split.pack2(schedule_scroll, False, False)
    wiring_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    wiring_view.pack_start(editor.box, False, False, 0)
    # The animated current view (Falstad-style): a DC solution of the wiring, as moving dots and colours.
    from gi.repository import GLib
    view_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    animate = Gtk.ToggleButton(label="Animate current")
    view_row.pack_start(animate, False, False, 0)
    view_row.pack_start(Gtk.Label(label="Colour:"), False, False, 0)
    colour_mode = Gtk.ComboBoxText()
    for mode in canim.COLOUR_MODES:
        colour_mode.append(mode, mode)
    colour_mode.set_active_id("as built")
    view_row.pack_start(colour_mode, False, False, 0)
    view_row.pack_start(Gtk.Label(label="Speed:"), False, False, 0)
    speed_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.2, 5.0, 0.1)
    speed_scale.set_value(1.0)
    speed_scale.set_size_request(140, -1)
    view_row.pack_start(speed_scale, False, False, 0)
    flow_note = Gtk.Label(xalign=0)
    flow_note.set_line_wrap(True)
    flow_note.set_selectable(True)
    view_row.pack_start(flow_note, True, True, 0)
    wiring_view.pack_start(view_row, False, False, 0)
    anim_clock = {"last": None, "timer": None}

    def solve() -> None:
        """The DC solution of what the drawing shows (repository files, or the draft while editing)."""
        if model.wiring is None:
            canvas.anim["flows"] = None
            flow_note.set_text("")
            return
        try:
            flows = ccir.solve_dc(model.wiring)
        except Exception as exc:            # never take the tab down over a picture
            canvas.anim["flows"] = None
            flow_note.set_text(f"Cannot solve the wiring: {type(exc).__name__}: {exc}")
            return
        canvas.anim["flows"] = flows
        moving = sum(1 for a in flows.wire_amps.values() if abs(a) >= canim.MIN_AMPS)
        head = (flows.error and f"Cannot solve: {flows.error}. ") or \
            f"DC solution, advice only: current in {moving} of {len(flows.wire_amps)} wires."
        why = " ".join(flows.notes[:3]) + (f" (+{len(flows.notes) - 3} more notes)" if len(flows.notes) > 3 else "")
        flow_note.set_text(f"{head} {why}".strip())

    def view_changed(*_args) -> None:
        canvas.anim["mode"] = colour_mode.get_active_id() or "as built"
        canvas.anim["slider"] = speed_scale.get_value()
        active = animate.get_active() or canvas.anim["mode"] != "as built"
        canvas.anim["on"] = animate.get_active()
        if active:
            solve()
        else:
            canvas.anim["flows"] = None
            flow_note.set_text("")
        if animate.get_active() and anim_clock["timer"] is None:
            anim_clock["last"] = None
            anim_clock["timer"] = GLib.timeout_add(66, tick)       # about 15 frames a second
        canvas.render()

    def tick() -> bool:
        if not canvas.anim["on"]:
            anim_clock["timer"] = None
            return False                                          # stops the timer
        if not canvas.area.get_mapped() or canvas.anim["flows"] is None:
            anim_clock["last"] = None                             # hidden: no work, no catching up later
            return True
        import time as _time
        now = _time.monotonic()
        last = anim_clock["last"]
        anim_clock["last"] = now
        if last is not None:
            canvas.anim["phases"] = canim.advance(canvas.anim["phases"], canvas.anim["flows"].wire_amps,
                                                  min(now - last, 0.2), canvas.anim["slider"])
            canvas.render()
        return True

    animate.connect("toggled", view_changed)
    colour_mode.connect("changed", view_changed)
    speed_scale.connect("value-changed", view_changed)
    wiring_view.pack_start(wiring_split, True, True, 0)
    # Design holds two views: the wiring drawing, and the device inventory with the Mega pin map.
    design = Gtk.Notebook()
    design.append_page(wiring_view, Gtk.Label(label="Wiring"))
    devices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    devices_note = Gtk.Label(xalign=0)
    devices_note.set_line_wrap(True)
    devices_note.set_selectable(True)
    devices.pack_start(devices_note, False, False, 0)
    devices_split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
    device_store = Gtk.ListStore(str, str, str, str, str, str, str, str)
    device_view = Gtk.TreeView(model=device_store)
    for i, heading in enumerate(("Device", "Stage", "Since", "Board", "Pins", "Title", "Evidence")):
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn(heading, renderer, text=i, foreground=7)
        column.set_resizable(True)
        device_view.append_column(column)
    device_scroll = Gtk.ScrolledWindow()
    device_scroll.add(device_view)
    devices_split.pack1(device_scroll, True, False)
    pin_store = Gtk.ListStore(str, str, str)
    pin_view = Gtk.TreeView(model=pin_store)
    for i, heading in enumerate(("Mega pin", "Can do", "Used by")):
        column = Gtk.TreeViewColumn(heading, Gtk.CellRendererText(), text=i)
        column.set_resizable(True)
        pin_view.append_column(column)
    pin_scroll = Gtk.ScrolledWindow()
    pin_scroll.set_size_request(360, -1)
    pin_scroll.add(pin_view)
    devices_split.pack2(pin_scroll, False, False)
    devices.pack_start(devices_split, True, True, 0)
    design.append_page(devices, Gtk.Label(label="Devices & pins"))
    panels.append_page(design, Gtk.Label(label="Design"))

    def fill_devices() -> None:
        device_store.clear()
        pin_store.clear()
        inv = model.inventory
        if inv is None:
            devices_note.set_text(f"Device inventory not read: {model.inventory_error}")
            return
        for row in ki.device_rows(inv):
            device_store.append([str(row["id"]), str(row["stage_label"]), str(row["stage_date"] or "-"),
                                 str(row["board"]), str(row["pins"]), str(row["title"]) + (" ?" if row["unsure"] else ""),
                                 str(row["evidence"]), cinv.STAGE_HEX.get(str(row["stage"]), "#202020")])
        for pin, can, used in ki.pin_map_rows(inv):
            pin_store.append([pin, can, used])
        counts = ", ".join(f"{n} {ki.STAGE_LABELS[stage]}" for stage, n, _units in ki.stage_counts(inv) if n)
        lines = [f"{len(inv.items)} devices in hardware/wiring/inventory.toml: {counts}.",
                 *ki.verdict(ki.capacity(inv)),
                 "Pins marked * are proposed, not in the firmware. The inventory owns stages and pin assignments; "
                 "Cirkitt checks the wiring against them (Simulate)."]
        devices_note.set_text("\n".join(lines))


    # -- Simulate --
    results = Gtk.ListStore(str, str, str, str, str)
    results_view = Gtk.TreeView(model=results)
    for i, heading in enumerate(("Result", "Item", "Check", "Detail")):
        renderer = Gtk.CellRendererText()
        if i == 3:
            renderer.set_property("wrap-mode", 2)       # Pango.WrapMode.WORD_CHAR
            renderer.set_property("wrap-width", 620)
        column = Gtk.TreeViewColumn(heading, renderer, text=i, foreground=4)
        column.set_resizable(True)
        results_view.append_column(column)
    results_scroll = Gtk.ScrolledWindow()
    results_scroll.add(results_view)
    simulate = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    simulate_note = Gtk.Label(xalign=0)
    simulate_note.set_line_wrap(True)
    simulate_note.set_text("Gauge and load checks and the electrical rules check, over the wiring files. Advice only: "
                           "thresholds as recommended in docs/cirkitt-designer.md (9.5), not yet decided. The "
                           "animated current is on Design (Animate current); the virtual oscilloscope is the Scope tab.")
    simulate.pack_start(simulate_note, False, False, 0)
    simulate.pack_start(results_scroll, True, True, 0)
    # Simulate holds the check list and the virtual oscilloscope.
    simulate_tabs = Gtk.Notebook()
    simulate_tabs.append_page(simulate, Gtk.Label(label="Checks"))
    scope_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    scope_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    scope_a, scope_b, scope_window = Gtk.ComboBoxText(), Gtk.ComboBoxText(), Gtk.ComboBoxText()
    for seconds in cscope.WINDOWS_S:
        scope_window.append(str(seconds), f"{seconds * 1e3:g} ms")
    scope_window.set_active_id(str(1e-3))
    scope_signal = Gtk.ComboBoxText()
    for name in cscope.dcc.SIGNALS:
        scope_signal.append(name, name)
    scope_signal.set_active_id("1 bits only")
    scope_trigger = Gtk.CheckButton(label="Trigger")
    scope_trigger.set_active(True)
    scope_run = Gtk.Button(label="Run")
    for label, widget in (("Channel A", scope_a), ("Channel B", scope_b), ("Window", scope_window),
                          ("DCC signal", scope_signal)):
        scope_bar.pack_start(Gtk.Label(label=label), False, False, 0)
        scope_bar.pack_start(widget, False, False, 0)
    scope_bar.pack_start(scope_trigger, False, False, 0)
    scope_bar.pack_start(scope_run, False, False, 0)
    scope_page.pack_start(scope_bar, False, False, 0)
    scope_note = Gtk.Label(xalign=0)
    scope_note.set_line_wrap(True)
    scope_note.set_text("A simulation of the recorded wiring. DCC outputs carry the chosen signal (NMRA S-9.1/S-9.2 "
                        "timing; a speed packet to a long address takes about 9 ms, so use a 10-20 ms window), and "
                        "the first voltage channel is decoded back into packets. Advice only, not a measurement.")
    scope_page.pack_start(scope_note, False, False, 0)
    scope_screen = Gtk.ScrolledWindow()
    scope_screen.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
    scope_screen.set_size_request(300, 220)
    scope_image = Gtk.Image()
    scope_screen.add(scope_image)
    scope_page.pack_start(scope_screen, True, True, 0)
    scope_readouts = Gtk.Label(xalign=0)
    scope_readouts.set_line_wrap(True)
    scope_readouts.set_selectable(True)
    scope_page.pack_start(scope_readouts, False, False, 0)
    simulate_tabs.append_page(scope_page, Gtk.Label(label="Scope"))
    panels.append_page(simulate_tabs, Gtk.Label(label="Simulate"))
    scope_state = {"result": None, "size": (0, 0), "message": ""}

    def scope_draw() -> None:
        width, height = scope_state["size"]
        if width <= 1 or height <= 1:
            return
        if drawing_unavailable():
            return
        try:
            data = render_scope_png(scope_state["result"], width, height, family, scope_trigger.get_active(),
                                    scope_state["message"])
        except Exception as exc:
            scope_readouts.set_text(f"The scope cannot be drawn: {type(exc).__name__}: {exc}")
            return
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(data)
        loader.close()
        scope_image.set_from_pixbuf(loader.get_pixbuf())

    def scope_sized(widget, alloc) -> None:
        if (alloc.width, alloc.height) != scope_state["size"]:
            scope_state["size"] = (alloc.width, alloc.height)
            scope_draw()

    def scope_fill_channels() -> None:
        keep_a, keep_b = scope_a.get_active_id(), scope_b.get_active_id()
        scope_a.remove_all()
        scope_b.remove_all()
        scope_b.append("", "(none)")
        if model.wiring is not None:
            for ch in cscope.channels_for(model.wiring):
                key = f"{ch.kind}|{ch.ref}|{ch.label}"
                scope_a.append(key, ch.label)
                scope_b.append(key, ch.label)
        if not (keep_a and scope_a.set_active_id(keep_a)):
            scope_a.set_active(0)
        if not (keep_b and scope_b.set_active_id(keep_b)):
            scope_b.set_active_id("")

    def scope_show(result, error: str) -> bool:
        """Back on the GTK thread: show what the worker found, and allow Run again."""
        scope_run.set_sensitive(True)
        scope_run.set_label("Run")
        if result is None:
            scope_state["result"], scope_state["message"] = None, error
            scope_readouts.set_text(error)
            scope_draw()
            return False
        scope_state["result"], scope_state["message"] = result, result.error
        lines = cscope.readout_text(result) + ([f"Cannot simulate: {result.error}"] if result.error else [])
        notes = " ".join(result.notes[:3]) + (f" (+{len(result.notes) - 3} more notes)" if len(result.notes) > 3 else "")
        scope_readouts.set_text("\n".join(lines + ([notes] if notes else [])))
        scope_draw()
        return False

    def scope_go(*_args) -> None:
        if model.wiring is None:
            scope_state["result"], scope_state["message"] = None, "No wiring to simulate."
            scope_draw()
            return
        channels = []
        for combo in (scope_a, scope_b):
            key = combo.get_active_id()
            if key:
                kind, ref, label = key.split("|", 2)
                channels.append(cscope.Channel(kind, ref, label))
        if not channels or not scope_run.get_sensitive():
            return
        wiring, window = model.wiring, float(scope_window.get_active_id() or 1e-3)
        signal = scope_signal.get_active_id() or "1 bits only"

        def work() -> None:
            # A 20 ms DCC run is many solver steps: it runs here, off the GTK thread, so the window
            # keeps drawing; Run stays off until the result is back (Mom's review of PR 92).
            try:
                result, error = cscope.run(wiring, channels, window, signal=signal), ""
            except Exception as exc:                              # shown, never a crash
                result, error = None, f"Cannot simulate: {type(exc).__name__}: {exc}"
            GLib.idle_add(scope_show, result, error)

        scope_run.set_sensitive(False)
        scope_run.set_label("Running…")
        scope_state["result"], scope_state["message"] = None, "Simulating…"
        scope_draw()
        threading.Thread(target=work, name="cirkitt-scope", daemon=True).start()

    from gi.repository import GdkPixbuf
    scope_screen.connect("size-allocate", scope_sized)
    scope_run.connect("clicked", scope_go)
    scope_trigger.connect("toggled", lambda *_a: scope_draw())

    # -- Build --
    build = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    build_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    build_note = Gtk.Label(xalign=0)
    build_note.set_line_wrap(True)
    build_bar.pack_start(build_note, True, True, 0)
    export_button = Gtk.Button(label="Export files…")
    build_bar.pack_end(export_button, False, False, 0)
    build.pack_start(build_bar, False, False, 0)
    build_tabs = Gtk.Notebook()
    build.pack_start(build_tabs, True, True, 0)
    build_tables = {}
    for key, title in (("wires", "Wire list"), ("cut", "Cut list"), ("bom", "BOM")):
        holder = Gtk.ScrolledWindow()
        build_tabs.append_page(holder, Gtk.Label(label=title))
        build_tables[key] = holder
    net_view = Gtk.TextView(editable=False, monospace=True)
    net_scroll = Gtk.ScrolledWindow()
    net_scroll.add(net_view)
    build_tabs.append_page(net_scroll, Gtk.Label(label="Netlist"))
    panels.append_page(build, Gtk.Label(label="Build"))

    def fill_table(holder, rows) -> None:
        child = holder.get_child()
        if child is not None:
            holder.remove(child)
        if not rows:
            return
        store = Gtk.ListStore(*([str] * len(rows[0])))
        for row in rows[1:]:
            store.append([str(cell) for cell in row])
        view = Gtk.TreeView(model=store)
        for i, heading in enumerate(rows[0]):
            column = Gtk.TreeViewColumn(heading.replace("_", " "), Gtk.CellRendererText(), text=i)
            column.set_resizable(True)
            view.append_column(column)
        holder.add(view)
        holder.show_all()

    def fill_build() -> None:
        if model.wiring is None:
            for holder in build_tables.values():
                fill_table(holder, [])
            net_view.get_buffer().set_text("")
            build_note.set_text("Nothing to build from: the wiring files cannot be read.")
            export_button.set_sensitive(False)
            return
        fill_table(build_tables["wires"], cb.wire_list(model.wiring))
        fill_table(build_tables["cut"], cb.cut_list(model.wiring))
        fill_table(build_tables["bom"], cb.bom(model.wiring))
        net_view.get_buffer().set_text(cb.netlist(model.wiring))
        labels = len(cb.label_texts(model.wiring))
        lines = cb.summary(model.wiring)
        draft = [_escape(line) for line in lines if line.startswith("DRAFT")]
        rest = [_escape(line) for line in lines if not line.startswith("DRAFT")]
        build_note.set_markup((f'<span foreground="#B45309" weight="bold">{" ".join(draft)}</span> ' if draft else "")
                              + " ".join(rest) + f" Cut lengths include {cb.DEFAULT_SLACK:.0%} slack. Export writes "
                              f"{_escape(', '.join(cb.FILES))} ({labels} labels) into a folder you choose.")
        allowed, why = build_export_allowed(model)
        export_button.set_sensitive(allowed)
        export_button.set_tooltip_text(why or None)
        if not allowed:
            build_note.set_markup(f'<span foreground="#C62828" weight="bold">{_escape(why)}</span> '
                                  + build_note.get_label())

    def export(*_args) -> None:
        allowed, why = build_export_allowed(model)          # not only a greyed button: checked here too
        if not allowed:
            build_note.set_text(why)
            return
        dialog = Gtk.FileChooserDialog(title="Export Cirkitt build files into…", transient_for=page.get_toplevel(),
                                       action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Export here", Gtk.ResponseType.OK)
        dialog.set_create_folders(True)
        try:
            if dialog.run() != Gtk.ResponseType.OK or not dialog.get_filename():
                return
            folder = pathlib.Path(dialog.get_filename())
        finally:
            dialog.destroy()
        try:
            written = cb.write_outputs(model.wiring, folder)
        except OSError as exc:
            build_note.set_text(f"Export failed: {exc}")
            return
        build_note.set_text(f"Wrote {len(written)} files into {folder}. " + " ".join(cb.summary(model.wiring)))

    export_button.connect("clicked", export)

    # -- Test: passive commissioning (cirkitt_test.py, cirkitt_test_gui.py) --
    test_panel = ctg.TestPanel(Gtk, model, live_source, pathlib.Path(draft_dir) if draft_dir else None,
                               lambda: page.get_toplevel())
    panels.append_page(test_panel.box, Gtk.Label(label="Test"))

    # -- LIVE: the wiring coloured by what KITT LINK already hears. READ ONLY (cirkitt_live.py). --
    live_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    live_head = Gtk.Label(xalign=0)
    live_head.set_line_wrap(True)
    live_head.set_markup('<span foreground="#1565C0" weight="bold">LIVE · READ ONLY</span>  '
                         '<span foreground="#5F5F5F">Coloured by what KITT LINK already hears (the CSB1 tap, '
                         'usbmon, mega_feed): nothing is opened or sent. Green OK, amber stale, red fault, grey no '
                         'report yet or not watched. Not a safety device.</span>')
    live_box.pack_start(live_head, False, False, 0)
    live_state = {"view": None, "when": ""}

    def live_overlay() -> Dict:
        view = live_state["view"]
        if view is None:
            return {}
        return {"colours": {w: m.rgb for w, m in view.wires.items()},
                "box_colours": {p: m.rgb for p, m in view.places.items()},
                "box_notes": {p: m.text for p, m in view.places.items()}}

    live_canvas = Canvas(Gtk, Gdk, model, lambda picked: None, family, overlay=live_overlay)
    live_split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
    live_frame = Gtk.Frame()
    live_frame.add(live_canvas.area)
    live_split.pack1(live_frame, True, False)
    live_store = Gtk.ListStore(str, str, str, str)
    live_view = Gtk.TreeView(model=live_store)
    for i, heading in enumerate(("Health", "Item", "What KITT LINK hears")):
        column = Gtk.TreeViewColumn(heading, Gtk.CellRendererText(), text=i, foreground=3)
        column.set_resizable(True)
        live_view.append_column(column)
    live_scroll = Gtk.ScrolledWindow()
    live_scroll.set_size_request(-1, 150)
    live_scroll.add(live_view)
    live_split.pack2(live_scroll, False, False)
    live_box.pack_start(live_split, True, True, 0)
    live_compare = Gtk.Label(xalign=0)
    live_compare.set_line_wrap(True)
    live_compare.set_selectable(True)
    live_box.pack_start(live_compare, False, False, 0)
    panels.append_page(live_box, Gtk.Label(label="LIVE"))

    def live_refresh() -> bool:
        """Once a second, only while LIVE is showing: read KITT LINK's state (no I/O) and redraw."""
        if live_source is None:
            live_compare.set_text("LIVE needs KITT LINK's monitor state; this window has none.")
            return False
        if panels.get_current_page() != PANELS.index("LIVE") or model.wiring is None:
            return True
        try:
            state, now, fmt_age = live_source()
            flows = ccir.solve_dc(model.wiring)
            view = clive.snapshot(model.wiring, state, now, fmt_age, flows)
        except Exception as exc:                 # a picture must never take KITT LINK down
            live_compare.set_text(f"LIVE cannot read the state: {type(exc).__name__}: {exc}")
            return True
        live_state["view"] = view
        live_store.clear()
        for health, item, text, colour in clive.rows(model.wiring, view):
            live_store.append([ls.HEALTH_WORDS.get(health, health), item, text, colour])
        live_compare.set_text("Track current, reported vs the wiring's DC solution:\n" + "\n".join(
            f"{verdict}: {subject}: {text}" for verdict, subject, text in view.compare) if view.compare else "")
        live_canvas.render()
        return True

    GLib.timeout_add(1000, live_refresh)
    panels.connect("switch-page", lambda *_a: GLib.idle_add(lambda: live_refresh() and False))

    def refill(keep_view: bool = False) -> None:
        schedule.clear()
        results.clear()
        if model.wiring is not None:
            for row in cs.schedule_rows(model.wiring):
                verdict = model.wire_flags.get(row[0], "")
                schedule.append(list(row) + [verdict, VERDICT_COLOURS.get(verdict, "#202020")])
        for verdict, item, check, detail in simulate_rows(model.system, model.wiring, model.inventory):
            results.append([verdict, item, check, detail, VERDICT_COLOURS.get(verdict, "#202020")])
        if model.error:
            status.set_markup(f'<span foreground="#C62828" weight="bold">Cannot read the wiring: </span>'
                              f'<span foreground="#C62828">{_escape(model.error)}</span>')
        elif model.wiring is not None:
            files = ", ".join(model.wiring.files) or "no wiring files"
            status.set_text(f"{len(model.wiring.places)} parts, {len(model.wiring.wires)} wires from {files} "
                            f"and {model.system_path.name}.")
        fill_build()
        test_panel.refresh()                                      # the wiring changed: steps again
        scope_fill_channels()                                     # the wiring changed: new channel lists
        scope_state["result"], scope_state["message"] = None, ""
        scope_draw()
        if canvas.anim["on"] or canvas.anim["mode"] != "as built":
            solve()                                               # the wiring changed: solve it again
        fill_devices()
        show_details(None)
        canvas.picked = None
        if keep_view:
            canvas.render()
        else:
            canvas.fit()

    def reload(*_args) -> None:
        model.reload()
        refill()
        editor.update()

    reload_button.connect("clicked", reload)
    fit_button.connect("clicked", lambda *_a: canvas.fit())
    refill()
    def open_view(name: str) -> bool:
        """Open a panel by name, or "Devices" for Design's Devices & pins view. False if unknown."""
        if name == "Devices":
            panels.set_current_page(PANELS.index("Design"))
            design.set_current_page(1)
            return True
        if name in PANELS:
            panels.set_current_page(PANELS.index(name))
            return True
        return False

    def open_view_or_edit(name: str) -> bool:
        """TEST ONLY (--snapshot): also "Edit" (the draft editor on), "Animate" (the animated current on) and
        "Voltage" (voltage colours on)."""
        if name == "ScopeDCC":                                    # a speed packet to loco 6313, 20 ms
            scope_window.set_active_id(str(20e-3))
            scope_signal.set_active_id("loco 6313, forward speed 28")
            name = "Scope"
        if name == "Scope":                                       # first wire's current and a rail's voltage
            panels.set_current_page(PANELS.index("Simulate"))
            simulate_tabs.set_current_page(1)
            if model.wiring is not None and model.wiring.wires:
                first = model.wiring.wires[0]
                scope_a.set_active_id(f"v|{first.b[0]}:{first.b[1]}|V {model.wiring.places[first.b[0]].ref} {first.b[1]}")
                scope_b.set_active_id(f"i|{first.id}|I {first.id}")
            scope_go()
            return True
        if name in ("Animate", "Voltage"):
            panels.set_current_page(PANELS.index("Design"))
            if name == "Animate":
                animate.set_active(True)
            else:
                colour_mode.set_active_id("voltage")
            return True
        if name == "Edit":
            panels.set_current_page(PANELS.index("Design"))
            editor.toggle.set_active(True)
            return True
        return open_view(name)

    return page, {"reload": reload, "pick": canvas.pick, "panels": panels, "model": model, "open": open_view_or_edit,
                  "editor": editor}


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
