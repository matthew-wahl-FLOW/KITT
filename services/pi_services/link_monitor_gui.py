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
READER_COLOUR = "#7B3FA0"     # bytes the RFID reader sent to the Mega, forwarded by the Mega
EMPTY_NOTES = {
    "csb1": "no traffic seen",
    "rfid": ("no traffic seen. Pi ↔ Mega lines appear once the RFID bridge has the tap hook (PR 20);\n"
             "reader → Mega bytes also need the Mega sketch to forward them as BYTES: lines."),
}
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

    def board_fact(label: str, value: Optional[ld.Fact], colour_of: Callable[[str], str], why: bool) -> str:
        """Power and loco: shown while the CSB1 link is watched (usbmon, or a tapped program with the
        port open) and the board has reported since. Otherwise the board may have changed without
        the monitor seeing it, so say so and dim the old value."""
        view, reason = state.board_view("csb1", value)
        if view == "live":
            return fact(f"{label} (last seen)", value, colour_of)
        word = "NOT VISIBLE" if view == "blind" else "NOT REPORTED YET"
        text = _span(f"{label}: ", DIM) + _span(word, "#B45309", True)
        if why:
            text += _span(f" ({reason})", "#B45309")
        if value is not None:
            text += _span(f"  was {value.value} {lm.fmt_age(now - value.ts)}", DIM)
        return text

    facts = "     ".join((
        board_fact("TRACK POWER", last.power, power_colour, True),
        board_fact(f"LOCO {ld.WATCH_LOCO}", last.loco, lambda v: "#C62828" if "EMERGENCY" in v else "#0B6E99", False),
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
    """The list beside the plan: block states, turnouts, signals, reader."""
    layout = state.layout
    if layout is None:
        return _span(f"layout not shown: {state.layout_error}", "#B45309")
    return "\n".join(_span(text, colour, bold) for text, colour, bold in lp.info_lines(layout, now, lm.fmt_age))


def key_markup(state: lm.MonitorState) -> str:
    """The colour key, in its own column beside the list. It never scrolls, so it is always in view."""
    layout = state.layout
    if layout is None:
        return ""
    lines = [_span("KEY", None, True)]
    for colour, meaning in lp.KEY:
        lines.append(_span("━━ ", colour, True) + _span(meaning, DIM))
    if layout.diagram.signals is not None:
        for colour, meaning in lp.SIGNAL_KEY:
            lines.append((_span(" ●  ", colour, True) if colour else "    ") + _span(meaning, DIM))
    return "\n".join(lines)


def watch_markup(state: lm.MonitorState) -> str:
    layout = state.layout
    if layout is None:
        return ""
    if state.usb_watching("csb1"):
        return _span("CSB1 watched over USB (usbmon): detector and turnout replies are live", "#1A7F37")
    if state.untapped["csb1"]:
        return _span(f"CSB1: {state.blind_reason('csb1')}: showing LAST SEEN, may be stale", "#B45309", True)
    if layout.csb1_link == "open":
        return _span("CSB1 port open: detector and turnout replies are live", "#1A7F37")
    if layout.csb1_link is None:
        return _span("nothing seen from the CSB1 yet", "#B45309", True)
    return _span(f"CSB1 port {layout.csb1_link}: showing LAST SEEN, may be stale", "#B45309", True)


def event_runs(event: lm.Event) -> List[Tuple[str, str]]:
    """One pane line as (text, tag name) runs."""
    tag = "dim" if event.history or (event.dir in ("tx", "rx") and event.meaning.noise) else event.dir
    if tag == "rx" and event.meaning.kind == ld.READER:
        tag = "reader"
    runs = [(lm.fmt_ts(event.ts) + " ", "ts"), (f"{lm.ARROWS[event.dir]} ", tag)]
    if event.line:
        runs.append((event.line + "  ", tag))
    meaning = event.meaning.text
    if meaning:
        runs.append((meaning, "dim" if event.history or event.meaning.noise
                     else "refused" if event.dir == "refused" else "meaning"))
    return runs


def new_events(shown_key, last_seq: int, state: lm.MonitorState, link: str):
    """What a pane must do to catch up: ("same", []), ("append", events) or ("rebuild", events).

    The pane only appends lines it has not shown, so it never blanks and redraws (which made the
    view jump every time the port holders were rescanned). It rebuilds only when the filter or
    pause changes."""
    key = (state.filter, state.paused)
    events = state.visible(link, PANE_LINES)
    if key != shown_key:
        return "rebuild", events
    fresh = [e for e in events if e.seq > last_seq]
    return ("append", fresh) if fresh else ("same", [])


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
            # Long lines wrap, indented under the line text, so nothing needs sideways scrolling.
            self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            layout = self.view.create_pango_layout(lm.fmt_ts(0.0) + " → ")
            indent = layout.get_pixel_size()[0]
            self.view.set_left_margin(4)
            self.view.set_indent(-indent)
            buf = self.view.get_buffer()
            for name, colour in TEXT_COLOURS.items():
                buf.create_tag(name, foreground=colour, weight=Pango.Weight.BOLD if name == "refused" else Pango.Weight.NORMAL)
            buf.create_tag("ts", foreground=DIM)
            buf.create_tag("dim", foreground=DIM)
            buf.create_tag("meaning", foreground="#202020")
            buf.create_tag("reader", foreground=READER_COLOUR)
            self.end = buf.create_mark("end", buf.get_end_iter(), False)
            self.scroll = Gtk.ScrolledWindow()
            self.scroll.add(self.view)
            box.pack_start(self.scroll, True, True, 0)
            self.shown_key = None       # (filter, paused) the text was built for
            self.last_seq = 0           # newest event shown
            self.lines = 0              # event lines in the buffer (0: the "no traffic" note)
            self.unseen = 0             # lines added while scrolled up
            self.marks = ("", "")
            self.counts = Gtk.Label(xalign=1)
            box.pack_start(self.counts, False, False, 0)
            self.add(box)

        def following(self) -> bool:
            """True while the view is at (or near) the newest line, so new lines should keep it there."""
            adj = self.scroll.get_vadjustment()
            return adj.get_value() >= adj.get_upper() - adj.get_page_size() - 40

        def refresh(self, state: lm.MonitorState) -> None:
            text, style = state.holders[self.link]
            counts = state.counts[self.link]
            count_text = f"tx {counts['tx']} · rx {counts['rx']} · refused {counts['refused']}"
            action, events = new_events(self.shown_key, self.last_seq, state, self.link)
            buf = self.view.get_buffer()
            follow = action == "rebuild" or self.following()
            if action == "rebuild" or (action == "append" and self.lines == 0):
                self.shown_key = (state.filter, state.paused)
                buf.set_text("")
                self.lines = 0
                self.unseen = 0
                if not events:
                    buf.insert_with_tags_by_name(buf.get_end_iter(), EMPTY_NOTES[self.link], "dim")
            for event in events:
                if self.lines:
                    buf.insert(buf.get_end_iter(), "\n")
                for run, tag in event_runs(event):
                    buf.insert_with_tags_by_name(buf.get_end_iter(), run, tag)
                self.lines += 1
                self.last_seq = max(self.last_seq, event.seq)
            if events and not follow:
                self.unseen += len(events)
            elif follow:
                self.unseen = 0
            # Trim the oldest lines, but not while someone is reading back (the text would shift).
            extra = self.lines - PANE_LINES
            if extra > 0 and (follow or extra > PANE_LINES):
                buf.delete(buf.get_start_iter(), buf.get_iter_at_line(extra))
                self.lines -= extra
            if events and follow:
                buf.move_mark(self.end, buf.get_end_iter())
                # Newest line at the bottom (once the view has laid it out).
                GLib.idle_add(lambda: (self.view.scroll_to_mark(self.end, 0.0, True, 0.0, 1.0), False)[1])
            if self.unseen and not self.following():
                count_text = f"↓ {self.unseen} newer line(s) below · " + count_text
            else:
                self.unseen = 0
            marks = (_span(text, HOLDER_COLOURS.get(style, DIM), style.startswith("bold")), _span(count_text, DIM))
            if marks != self.marks:     # relabel only on change
                self.marks = marks
                self.holder.set_markup(marks[0])
                self.counts.set_markup(marks[1])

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
    # The key: a column of its own beside the list, outside any scrolled window, so the window
    # cannot hide it at any size (it is part of the window's minimum size).
    key_label = Gtk.Label(xalign=0, yalign=0)
    key_label.set_markup(key_markup(state))
    top_box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
    top_box.pack_start(key_label, False, False, 0)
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
        if state.usb is not None:
            state.usb.close()
        if log is not None:
            log.close()
    return result["code"]
