"""KITT Link Monitor, graphical window (GTK 3): the layout's track plan on the top half, the CSB1
and RFID link panes side by side on the bottom half.

The plan is the layout's own SVG drawing (for example kitt/layouts/oval-4x8/track-plan.svg),
recoloured live by services/pi_services/link_plan.py from the same tapped lines the panes show.
Everything else (sources, log, port holders, decoding) is shared with link_monitor.py.

Read-only like the terminal monitor: it never opens a serial port, never writes to a board and
has no control that changes power or motion. NOT A SAFETY DEVICE.

    python3 -m services.pi_services.link_monitor --gui          # live
    python3 -m services.pi_services.link_monitor --gui --demo   # scripted fake traffic

Keys: p pause, f filter, q quit. Needs PyGObject with GTK 3 and the GdkPixbuf SVG loader
(python3-gi, gir1.2-gtk-3.0, librsvg2-common), all part of Raspberry Pi OS desktop.
"""

from __future__ import annotations

import html
import signal
import sys
import time
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import link_decode as ld
from services.pi_services import link_monitor as lm
from services.pi_services import link_plan as lp
from services.pi_services import link_tap as lt

TICK_MS = 100
REFRESH_S = 0.5
PANE_LINES = 400
SIDE_WIDTH = 330
DEFAULT_SIZE = (1800, 1000)

# Colours for a light window background.
TEXT_COLOURS = {"tx": "#0B6E99", "rx": "#1A7F37", "refused": "#C62828", "open": "#9A6700",
                "close": "#9A6700", "linkdown": "#B45309"}
DIM = "#8A8A8A"
HOLDER_COLOURS = {"green": "#1A7F37", "dim": DIM, "bold yellow": "#B45309"}


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _span(text: str, colour: Optional[str] = None, bold: bool = False, size: Optional[str] = None,
          background: Optional[str] = None) -> str:
    attrs = []
    if colour:
        attrs.append(f'foreground="{colour}"')
    if background:
        attrs.append(f'background="{background}"')
    if bold:
        attrs.append('weight="bold"')
    if size:
        attrs.append(f'size="{size}"')
    return f"<span {' '.join(attrs)}>{_esc(text)}</span>" if attrs else _esc(text)


def header_markup(state: lm.MonitorState, now: float) -> Tuple[str, str]:
    """(status line, facts line) as Pango markup."""
    status = _span(" KITT LINK ", "#FFFFFF", True, background="#0B6E99") + "  "
    colour = {"green": "#1A7F37", "bold yellow": "#B45309", "bold magenta": "#8E24AA"}.get(state.status_style, DIM)
    status += _span(state.status, colour, state.status_style.startswith("bold"))
    if state.paused:
        status += "   " + _span(f" PAUSED ({state.new_while_paused} new) ", "#000000", True, background="#FFD54F")
    status += "   " + _span(f"filter: {state.filter}", None if state.filter != "all" else DIM, state.filter != "all")
    if state.log_error:
        status += "   " + _span(state.log_error, "#B45309")

    last = state.last

    def fact(label: str, value: Optional[ld.Fact], colour_of: Callable[[str], str]) -> str:
        text = _span(f"{label}: ", DIM)
        if value is None:
            return text + _span("not seen", DIM)
        return text + _span(value.value, colour_of(value.value), True) + _span(f"  {lm.fmt_age(now - value.ts)}", DIM)

    def power_colour(v: str) -> str:
        return "#C62828" if v.startswith("ON") else "#1A7F37" if v.startswith("OFF") else "#B45309"

    facts = "     ".join((
        fact("TRACK POWER (last seen)", last.power, power_colour),
        fact(f"LOCO {ld.WATCH_LOCO} (last seen)", last.loco, lambda v: "#C62828" if "EMERGENCY" in v else "#0B6E99"),
        fact("LAST RFID TAG", last.tag, lambda v: lp.TRAIN_MAGENTA),
        _span("CSB1 restart / e-stop sent: ", DIM)
        + _span(lm.fmt_age(now - last.csb1_restart.ts) if last.csb1_restart else "none seen",
                "#B45309" if last.csb1_restart else DIM)
        + _span(" / ", DIM)
        + _span(lm.fmt_age(now - last.estop_sent.ts) if last.estop_sent else "none seen",
                "#B45309" if last.estop_sent else DIM),
    ))
    return status, facts


def side_markup(state: lm.MonitorState, now: float) -> str:
    """The text beside the plan: block states, turnouts, reader, colour key."""
    layout = state.layout
    if layout is None:
        return _span(f"layout not shown: {state.layout_error}", "#B45309")
    lines = []
    for text, colour, bold in lp.info_lines(layout, now, lm.fmt_age):
        lines.append(_span(text, colour, bold))
    lines.append("")
    lines.append(_span("KEY", None, True))
    for colour, meaning in lp.KEY:
        lines.append(_span("━━ ", colour, True) + _span(meaning, DIM))
    return "\n".join(lines)


def watch_markup(state: lm.MonitorState) -> str:
    layout = state.layout
    if layout is None:
        return ""
    if layout.csb1_link == "open":
        return _span("CSB1 port open: detector and turnout replies are live", "#1A7F37")
    if layout.csb1_link is None:
        return _span("nothing seen from the CSB1 yet", "#B45309", True)
    return _span(f"CSB1 port {layout.csb1_link}: showing LAST SEEN, may be stale", "#B45309", True)


def pane_lines(state: lm.MonitorState, link: str) -> List[List[Tuple[str, str]]]:
    """Lines of (text, tag name) runs for one pane."""
    out = []
    for event in state.visible(link, PANE_LINES):
        tag = "dim" if event.history or (event.dir in ("tx", "rx") and event.meaning.noise) else event.dir
        runs = [(lm.fmt_ts(event.ts) + " ", "ts"), (f"{lm.ARROWS[event.dir]} ", tag)]
        if event.line:
            runs.append((event.line + "  ", tag))
        meaning = event.meaning.text
        if meaning:
            runs.append((meaning, "dim" if event.history or event.meaning.noise
                         else "refused" if event.dir == "refused" else "meaning"))
        out.append(runs)
    return out


def run_gui(args, clock: Callable[[], float] = time.time) -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
    except (ImportError, ValueError) as exc:
        print(f"KITT Link Monitor: the graphical window needs GTK 3 (python3-gi): {exc}", file=sys.stderr)
        return 1
    if args.snapshot is None and not Gtk.init_check(sys.argv)[0]:
        print("KITT Link Monitor: no display for the graphical window", file=sys.stderr)
        return 1
    try:
        state, source, log, ports = lm.prepare(args, clock)
    except lm.SetupError as exc:
        print(exc, file=sys.stderr)
        return 1

    plan_text = ""
    if state.layout is not None:
        diagram = state.layout.diagram
        try:
            if diagram.plan is None:
                raise lp.PlanError("diagram.toml names no plan SVG")
            plan_text = lp.load_plan(diagram.plan, diagram)
        except lp.PlanError as exc:
            state.layout_error = f"plan not drawn: {exc}"

    class PlanView(Gtk.ScrolledWindow):
        """Shows the recoloured SVG, rendered to fit the space it is given and centred. A scrolled
        window with external scrolling lets the space shrink as well as grow (the picture never
        asks for more room than it has)."""

        def __init__(self) -> None:
            super().__init__()
            self.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
            self.set_shadow_type(Gtk.ShadowType.NONE)
            self.image = Gtk.Image()
            self.add(self.image)
            self.svg = ""
            self._size = (0, 0)
            self._shown: Tuple[str, Tuple[int, int]] = ("", (0, 0))
            self.connect("size-allocate", self._on_size)

        def set_svg(self, svg: str) -> None:
            self.svg = svg
            self._render()

        def _on_size(self, _widget, alloc) -> None:
            size = (alloc.width, alloc.height)
            if size != self._size:
                self._size = size
                GLib.idle_add(self._render)

        def _render(self) -> bool:
            width, height = self._size
            if not self.svg or width < 10 or height < 10 or self._shown == (self.svg, self._size):
                return False
            self._shown = (self.svg, self._size)
            loader = GdkPixbuf.PixbufLoader.new_with_type("svg")

            def size_prepared(_loader, w, h):
                scale = min((width - 2) / max(w, 1), (height - 2) / max(h, 1))
                _loader.set_size(max(1, int(w * scale)), max(1, int(h * scale)))

            loader.connect("size-prepared", size_prepared)
            try:
                loader.write(self.svg.encode("utf-8"))
                loader.close()
                self.image.set_from_pixbuf(loader.get_pixbuf())
            except GLib.Error:
                pass
            return False

    class Pane(Gtk.Frame):
        def __init__(self, link: str) -> None:
            super().__init__()
            self.link = link
            title = Gtk.Label(xalign=0)
            title.set_markup(_span(lm.TITLES[link], None, True))
            self.set_label_widget(title)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_border_width(4)
            self.holder = Gtk.Label(xalign=0)
            self.holder.set_ellipsize(Pango.EllipsizeMode.END)
            box.pack_start(self.holder, False, False, 0)
            self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
            self.view.set_wrap_mode(Gtk.WrapMode.NONE)
            buf = self.view.get_buffer()
            for name, colour in TEXT_COLOURS.items():
                buf.create_tag(name, foreground=colour, weight=Pango.Weight.BOLD if name == "refused" else Pango.Weight.NORMAL)
            buf.create_tag("ts", foreground=DIM)
            buf.create_tag("dim", foreground=DIM)
            buf.create_tag("meaning", foreground="#202020")
            self.end = buf.create_mark("end", buf.get_end_iter(), False)
            scroll = Gtk.ScrolledWindow()
            scroll.add(self.view)
            box.pack_start(scroll, True, True, 0)
            self.counts = Gtk.Label(xalign=1)
            box.pack_start(self.counts, False, False, 0)
            self.add(box)

        def refresh(self, state: lm.MonitorState) -> None:
            text, style = state.holders[self.link]
            self.holder.set_markup(_span(text, HOLDER_COLOURS.get(style, DIM), style.startswith("bold")))
            counts = state.counts[self.link]
            self.counts.set_markup(_span(f"tx {counts['tx']} · rx {counts['rx']} · refused {counts['refused']}", DIM))
            buf = self.view.get_buffer()
            buf.set_text("")
            lines = pane_lines(state, self.link)
            if not lines:
                hint = "" if self.link == "csb1" else " (the RFID bridge needs the tap hook from PR 20)"
                buf.insert_with_tags_by_name(buf.get_end_iter(), f"no traffic seen{hint}", "dim")
            for i, runs in enumerate(lines):
                for text, tag in runs:
                    buf.insert_with_tags_by_name(buf.get_end_iter(), text, tag)
                if i < len(lines) - 1:
                    buf.insert(buf.get_end_iter(), "\n")
            last_line = buf.get_end_iter()
            last_line.set_line_offset(0)
            buf.move_mark(self.end, last_line)
            # Newest line at the bottom, start of the lines at the left (once the view has laid out).
            GLib.idle_add(lambda: (self.view.scroll_to_mark(self.end, 0.0, True, 0.0, 1.0), False)[1])

    # -- the window --
    window = Gtk.OffscreenWindow() if args.snapshot is not None else Gtk.Window(title="KITT LINK")
    if args.snapshot is not None:
        window.set_size_request(*DEFAULT_SIZE)
    else:
        window.set_default_size(*DEFAULT_SIZE)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    outer.set_border_width(6)
    window.add(outer)

    status_label = Gtk.Label(xalign=0)
    facts_label = Gtk.Label(xalign=0)
    facts_label.set_ellipsize(Pango.EllipsizeMode.END)
    outer.pack_start(status_label, False, False, 0)
    outer.pack_start(facts_label, False, False, 0)

    halves = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, homogeneous=True)
    outer.pack_start(halves, True, True, 0)

    top = Gtk.Frame()
    top_title = Gtk.Label(xalign=0)
    top.set_label_widget(top_title)
    top_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    top_box.set_border_width(4)
    plan_view = PlanView()
    top_box.pack_start(plan_view, True, True, 0)
    side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    side.set_size_request(SIDE_WIDTH, -1)
    side_label = Gtk.Label(xalign=0, yalign=0)
    side_label.set_line_wrap(True)
    side_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    side_scroll = Gtk.ScrolledWindow()      # so the list never makes the window taller than the screen
    side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    side_scroll.set_shadow_type(Gtk.ShadowType.NONE)
    side_scroll.add(side_label)
    side.pack_start(side_scroll, True, True, 0)
    watch_label = Gtk.Label(xalign=0)
    watch_label.set_line_wrap(True)
    side.pack_end(watch_label, False, False, 0)
    top_box.pack_start(side, False, False, 0)
    top.add(top_box)
    halves.pack_start(top, True, True, 0)

    bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
    panes: Dict[str, Pane] = {link: Pane(link) for link in lt.LINKS}
    for link in lt.LINKS:
        bottom.pack_start(panes[link], True, True, 0)
    halves.pack_start(bottom, True, True, 0)

    footer = Gtk.Label(xalign=0)
    footer.set_ellipsize(Pango.EllipsizeMode.END)
    footer.set_markup(_span(lm.DISCLAIMER, "#C62828", True) + "     "
                      + _span("p", None, True) + " pause   " + _span("f", None, True) + " filter   "
                      + _span("q", None, True) + " quit     "
                      + _span("→ Pi to board  ", TEXT_COLOURS["tx"]) + _span("← board to Pi  ", TEXT_COLOURS["rx"])
                      + _span("✖ refused  ", TEXT_COLOURS["refused"]) + _span("◆◇⚠ link", TEXT_COLOURS["open"]))
    outer.pack_start(footer, False, False, 0)

    # -- updating --
    timing = {"start": time.monotonic(), "next_scan": 0.0, "refreshed": -1.0, "panes_version": -1}

    def refresh(now: float, force: bool = False) -> None:
        mono = time.monotonic()
        if not force and state.version == timing["panes_version"] and mono - timing["refreshed"] < REFRESH_S:
            return
        timing["refreshed"] = mono
        status, facts = header_markup(state, now)
        status_label.set_markup(status)
        facts_label.set_markup(facts)
        title = state.layout.diagram.title if state.layout is not None else "no layout"
        top_title.set_markup(_span(f"LAYOUT · {title}", None, True))
        side_label.set_markup(side_markup(state, now))
        watch_label.set_markup(watch_markup(state))
        if state.layout is not None and plan_text:
            plan_view.set_svg(lp.styled_svg(plan_text, state.layout))
        if state.version != timing["panes_version"]:
            timing["panes_version"] = state.version
            for pane in panes.values():
                pane.refresh(state)

    def tick() -> bool:
        now = clock()
        lm.pump(state, source, log, now)
        mono = time.monotonic()
        if isinstance(source, lm.SocketSource) and mono >= timing["next_scan"]:
            lm.scan_holders(state, ports)
            timing["next_scan"] = mono + lm.HOLDER_SCAN_S
        refresh(now)
        if args.duration is not None and mono - timing["start"] >= args.duration:
            finish()
            return False
        return True

    result = {"code": 0, "done": False}

    def finish() -> None:
        if result["done"]:
            return
        result["done"] = True
        refresh(clock(), force=True)
        if args.snapshot is not None:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            pixbuf = window.get_pixbuf()
            if pixbuf is None:
                result["code"] = 1
            else:
                pixbuf.savev(str(args.snapshot), "png", [], [])
        Gtk.main_quit()

    def on_key(_widget, event) -> bool:
        name = (Gdk.keyval_name(event.keyval) or "").lower()
        if name == "q":
            finish()
        elif name in ("p", "space"):
            state.toggle_pause()
            refresh(clock(), force=True)
        elif name == "f":
            state.cycle_filter()
            refresh(clock(), force=True)
        return True

    window.connect("key-press-event", on_key)
    window.connect("destroy", lambda *_: finish())
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *_: (finish(), False)[1])
    GLib.timeout_add(TICK_MS, tick)

    refresh(clock(), force=True)
    window.show_all()
    try:
        Gtk.main()
    finally:
        source.close()
        if log is not None:
            log.close()
    return result["code"]
