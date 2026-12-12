"""KITT LINK's roster view (GTK 3): one widget, used twice with the same layout.

- On the Roster tab (admin mode) it is editable: a type selector, the loco's own priority and the
  priority of each type, each checked again for admin mode by the caller and logged.
- In the read-only Roster window, opened from the Monitor tab (the info card of a clicked train, or
  the button above the loco table), nothing can be changed; it shows the same table and side panel.

The table lists every loco: picture, ID, name, model, road, TYPE (in capitals: PRECIOUS CARGO, FREIGHT,
PASSENGER, NO TYPE) and priority ("1 (highest)", with the key "Priority: 1 is highest"). Clicking a
loco shows its history in the side panel; its road, model, owner and built-as entries are links that
open a short write-up (kitt/locos/writeups.toml), marked "Draft: for review" until the owner has
checked it. The source of the facts (a web address) is shown only in admin mode.

The text comes from link_roster.py and link_locos.py. Nothing here opens a device, writes a file or
sends anything: the editable view only calls the functions it is given. Python 3.11 compatible.
Needs PyGObject with GTK 3 (``roster_view_class()`` imports it).
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from services.pi_services import link_locos as llo
from services.pi_services import link_roster as lr

DIM = "#6B6B6B"
GOOD, BAD = "#1A7F37", "#C62828"
DRAFT_AMBER = "#B45309"
ADMIN_PURPLE = "#6A1B9A"
PANEL_WIDTH = 440
TABLE_PICTURE = (84, 24)
PANEL_PICTURE = (300, 80)
FROM_TYPE = "type"           # the own-priority selector's "follow its type" entry


def _esc(text: str) -> str:
    return html.escape(str(text), quote=False)


def _span(text: str, colour: Optional[str] = None, bold: bool = False, size: Optional[str] = None,
          italic: bool = False) -> str:
    attrs = []
    if colour:
        attrs.append(f'foreground="{colour}"')
    if bold:
        attrs.append('weight="bold"')
    if size:
        attrs.append(f'size="{size}"')
    if italic:
        attrs.append('style="italic"')
    return f"<span {' '.join(attrs)}>{_esc(text)}</span>" if attrs else _esc(text)


@dataclass
class RosterActions:
    """What the editable view may do. Each returns (ok, message); the caller checks admin mode first.
    ``can_edit``: whether the edit controls are usable now; ``touched``: activity (admin idle timer)."""

    set_type: Callable[[int, str], Tuple[bool, str]]
    set_loco_priority: Callable[[int, Optional[int]], Tuple[bool, str]]
    set_type_priority: Callable[[str, Optional[int]], Tuple[bool, str]]
    can_edit: Callable[[], bool]
    touched: Callable[[], None] = lambda: None


_CLASS = None


def roster_view_class():
    """The RosterView class (built once, after GTK 3 is loaded)."""
    global _CLASS
    if _CLASS is not None:
        return _CLASS
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib, Gtk, Pango

    pictures: Dict[Tuple[str, Tuple[int, int]], object] = {}
    link_css = Gtk.CssProvider()          # links sit in line with the other values: no button padding
    link_css.load_from_data(b"button { padding: 0px; min-height: 0px; border-width: 0px; }")

    def picture(path, size):
        if path is None:
            return None
        key = (str(path), size)
        if key not in pictures:
            try:
                pictures[key] = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), *size)
            except GLib.Error:
                pictures[key] = None
        return pictures[key]

    def wrapped(markup: str = "", width: Optional[int] = None):
        label = Gtk.Label(xalign=0, yalign=0)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if width:
            label.set_max_width_chars(width)
        if markup:
            label.set_markup(markup)
        return label

    class RosterView(Gtk.Box):
        """The roster table and the side panel. ``editable``: the Roster tab's edit controls (admin)."""

        def __init__(self, editable: bool, actions: Optional[RosterActions] = None) -> None:
            super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            self.set_border_width(6)
            self.editable = editable and actions is not None
            self.actions = actions
            self.roster: Dict[int, llo.RosterLoco] = {}
            self.problem = ""
            self.writeups: Dict[str, lr.Writeup] = {}
            self.writeups_problem = ""
            self.type_ranks: Dict[str, int] = dict(llo.TYPES)
            self.admin = False
            self.picked: Optional[int] = None
            self.writeup: Optional[str] = None
            self._shown_detail = None
            self._controls_for = None

            # -- left: header, key, table, rule (and, when editable, each type's priority) --
            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            head = Gtk.Label(xalign=0)
            if self.editable:
                note = ("kitt/locos/roster.toml. Changes made here are kept on the Pi in "
                        "services/data/roster_overrides.json and logged with who, when, before and after.")
            else:
                note = "kitt/locos/roster.toml · view only. Click a loco for its history."
            head.set_markup(_span("ROSTER", None, True, "large") + "   " + _span(note, DIM))
            head.set_line_wrap(True)
            left.pack_start(head, False, False, 0)
            self.key_label = Gtk.Label(xalign=0)
            self.key_label.set_markup(_span(llo.PRIORITY_KEY, None, True)
                                      + _span("   ·   click a loco for its history; click its road, model or "
                                              "owner for a short write-up", DIM))
            left.pack_start(self.key_label, False, False, 0)
            # picture, id, name, model, road, type, priority
            self.store = Gtk.ListStore(GdkPixbuf.Pixbuf, int, str, str, str, str, str)
            self.table = Gtk.TreeView(model=self.store)
            self.table.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererPixbuf(), pixbuf=0))
            for index, heading in ((1, "ID"), (2, "Name"), (3, "Model"), (4, "Road"), (5, "TYPE"), (6, "Priority")):
                renderer = Gtk.CellRendererText()
                if index in (5, 6):
                    renderer.set_property("weight", Pango.Weight.BOLD)
                column = Gtk.TreeViewColumn(heading, renderer, text=index)
                column.set_resizable(True)
                column.set_expand(index == 2)
                self.table.append_column(column)
            scroll = Gtk.ScrolledWindow()
            scroll.set_min_content_height(150)
            scroll.add(self.table)
            left.pack_start(scroll, True, True, 0)
            self.table_note = wrapped()
            left.pack_start(self.table_note, False, False, 0)
            self.rule = wrapped()
            left.pack_start(self.rule, False, False, 0)
            self.type_combos: Dict[str, object] = {}
            if self.editable:
                frame = Gtk.Frame()
                title = Gtk.Label(xalign=0)
                title.set_markup(_span("PRIORITY OF EACH TYPE", None, True) + "  "
                                 + _span("admin mode · applies to the next right-of-way decision", DIM))
                frame.set_label_widget(title)
                grid = Gtk.Grid(column_spacing=10, row_spacing=4)
                grid.set_border_width(8)
                for row, kind in enumerate(llo.TYPES):
                    name = Gtk.Label(xalign=0)
                    name.set_markup(_span(llo.type_name(kind), None, True))
                    grid.attach(name, 0, row, 1, 1)
                    combo = Gtk.ComboBoxText()
                    for ident, label in lr.priority_choices():
                        combo.append(ident, label)
                    grid.attach(combo, 1, row, 1, 1)
                    hint = Gtk.Label(xalign=0)
                    hint.set_markup(_span(f"default {llo.priority_text(llo.TYPES[kind])}", DIM))
                    grid.attach(hint, 2, row, 1, 1)
                    self.type_combos[kind] = combo
                self.type_save = Gtk.Button(label="Save type priorities")
                self.type_save.set_tooltip_text("Saves each type whose priority changed (each change is logged). "
                                                "A meet already being resolved keeps its decision.")
                self.type_save.connect("clicked", self._save_type_priorities)
                grid.attach(self.type_save, 1, len(llo.TYPES), 2, 1)
                frame.add(grid)
                left.pack_start(frame, False, False, 0)
            self.pack_start(left, True, True, 0)

            # -- right: the picked loco's picture, history, links and write-up (and edit controls) --
            right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            right.set_size_request(PANEL_WIDTH, -1)
            panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            panel.set_border_width(8)
            self.picture = Gtk.Image()
            self.picture.set_halign(Gtk.Align.START)
            panel.pack_start(self.picture, False, False, 0)
            self.picture_note = wrapped(width=56)
            panel.pack_start(self.picture_note, False, False, 0)
            self.title = wrapped(width=56)
            panel.pack_start(self.title, False, False, 0)
            self.fields = Gtk.Grid(column_spacing=8, row_spacing=2)
            panel.pack_start(self.fields, False, False, 0)
            self.writeup_frame = Gtk.Frame()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.set_border_width(8)
            self.writeup_label = wrapped(width=50)
            self.writeup_label.set_selectable(True)
            writeup_scroll = Gtk.ScrolledWindow()
            writeup_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            writeup_scroll.set_propagate_natural_height(True)
            writeup_scroll.set_max_content_height(220)      # leaves the history above it room to show
            writeup_scroll.add(self.writeup_label)
            box.pack_start(writeup_scroll, True, True, 0)
            close = Gtk.Button(label="Close write-up")
            close.set_halign(Gtk.Align.START)
            close.connect("clicked", lambda _b: self.show_writeup(None))
            box.pack_start(close, False, False, 0)
            self.writeup_frame.add(box)
            self.writeup_frame.set_no_show_all(True)
            box.show_all()
            panel_scroll = Gtk.ScrolledWindow()
            panel_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            panel_scroll.set_min_content_height(260)
            panel_scroll.add(panel)
            panel_frame = Gtk.Frame()
            panel_frame.add(panel_scroll)
            right.pack_start(panel_frame, True, True, 0)
            # The write-up opens under the history, outside its scrolled panel, so it is always in view.
            right.pack_start(self.writeup_frame, False, False, 0)
            self.type_combo = None
            self.own_combo = None
            self.result = wrapped(width=56)
            if self.editable:
                bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                bar.pack_start(Gtk.Label(label="TYPE"), False, False, 0)
                self.type_combo = Gtk.ComboBoxText()
                for kind, label in lr.type_choices():
                    self.type_combo.append(kind or "none", label)
                bar.pack_start(self.type_combo, True, True, 0)
                self.type_button = Gtk.Button(label="Change type")
                self.type_button.connect("clicked", self._change_type)
                bar.pack_start(self.type_button, False, False, 0)
                right.pack_start(bar, False, False, 0)
                bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                bar.pack_start(Gtk.Label(label="Own priority"), False, False, 0)
                self.own_combo = Gtk.ComboBoxText()
                self.own_combo.append(FROM_TYPE, "none: follow its type")
                for ident, label in lr.priority_choices():
                    self.own_combo.append(ident, label)
                bar.pack_start(self.own_combo, True, True, 0)
                self.own_button = Gtk.Button(label="Set priority")
                self.own_button.connect("clicked", self._set_own_priority)
                bar.pack_start(self.own_button, False, False, 0)
                right.pack_start(bar, False, False, 0)
            right.pack_start(self.result, False, False, 0)
            self.pack_start(right, False, False, 0)
            self._handler = self.table.get_selection().connect("changed", self._selected)

        # -- data --
        def update(self, roster: Dict[int, llo.RosterLoco], problem: str, writeups: Dict[str, lr.Writeup],
                   writeups_problem: str, type_ranks: Dict[str, int], admin: bool, pick_controls: bool = False) -> None:
            """Show ``roster``. ``admin``: admin mode is on (the source is shown). ``pick_controls``: set
            the edit controls to the picked loco's values (after a pick or a change)."""
            changed_roster = roster is not self.roster
            self.roster, self.problem = roster, problem
            self.writeups, self.writeups_problem = writeups, writeups_problem
            self.type_ranks, self.admin = dict(type_ranks), admin
            rows = lr.table_rows(roster)
            values = [[picture(roster[r[0]].picture, TABLE_PICTURE), *r] for r in rows]
            selection = self.table.get_selection()
            if [list(v)[1:] for v in self.store] != [v[1:] for v in values]:
                selection.handler_block(self._handler)       # rebuilding must not look like a new pick
                try:
                    self.store.clear()
                    for v in values:
                        self.store.append(v)
                finally:
                    selection.handler_unblock(self._handler)
            if self.picked not in roster and len(self.store):
                self.picked = self.store[0][1]                 # nothing picked yet: the first loco
                pick_controls = True
            self._select_row()
            marked = any(r[4].endswith("*") or r[5].endswith("*") for r in rows)
            self.table_note.set_markup(_span(lr.TABLE_NOTE, DIM) if marked else "")
            self.rule.set_markup(_span(lr.rule_text(self.type_ranks), DIM))
            self._detail(force=changed_roster)
            if self.editable:
                can = self.actions.can_edit()
                if self._controls_for != (self.picked, id(roster)):
                    pick_controls = True                 # a new pick, or a reloaded roster: show its values
                if pick_controls:
                    self._controls_for = (self.picked, id(roster))
                    for kind, combo in self.type_combos.items():
                        combo.set_active_id(str(self.type_ranks.get(kind, llo.TYPES[kind])))
                    entry = roster.get(self.picked)
                    if entry is not None:
                        self.type_combo.set_active_id(entry.type or "none")
                        self.own_combo.set_active_id(FROM_TYPE if entry.loco_priority is None
                                                     else str(entry.loco_priority))
                has = self.picked in roster
                for widget in (self.type_combo, self.type_button, self.own_combo, self.own_button):
                    widget.set_sensitive(can and has)
                for widget in list(self.type_combos.values()) + [self.type_save]:
                    widget.set_sensitive(can)

        def select(self, cab: Optional[int]) -> None:
            self.picked = cab
            self._select_row()
            self._detail(force=True)
            if self.editable:
                self.update(self.roster, self.problem, self.writeups, self.writeups_problem, self.type_ranks,
                            self.admin, pick_controls=True)

        def show_writeup(self, key: Optional[str]) -> None:
            """Open the write-up ``key`` under the history (None closes it)."""
            self.writeup = key if key in self.writeups else None
            w = self.writeups.get(self.writeup) if self.writeup else None
            if w is None:
                self.writeup_frame.hide()
                return
            parts = []
            for style, text in lr.writeup_lines(w):
                if style == "title":
                    parts.append(_span(text, None, True, "large"))
                elif style == "draft":
                    parts.append(f'<span background="{DRAFT_AMBER}" foreground="#FFFFFF" weight="bold"> '
                                 f'{_esc(text)} </span>')
                elif style == "check":
                    parts.append(_span(text, DIM, italic=True))
                else:
                    parts.append(_esc(text))
            self.writeup_label.set_markup("\n\n".join(parts))
            self.writeup_frame.show()

        def show_result(self, ok: bool, message: str) -> None:
            text = message[:1].upper() + message[1:]
            self.result.set_markup(_span(text, GOOD if ok else BAD, True))

        # -- internals --
        def _select_row(self) -> None:
            selection = self.table.get_selection()
            selection.handler_block(self._handler)
            try:
                for row in self.store:
                    if row[1] == self.picked:
                        selection.select_iter(row.iter)
                        break
                else:
                    selection.unselect_all()
            finally:
                selection.handler_unblock(self._handler)

        def _selected(self, selection) -> None:
            model, it = selection.get_selected()
            if it is None:
                return
            if self.actions is not None:
                self.actions.touched()
            self.picked = model[it][1]
            self.writeup = None
            self.writeup_frame.hide()
            self.result.set_markup("")
            self._detail(force=True)
            if self.editable:
                self.update(self.roster, self.problem, self.writeups, self.writeups_problem, self.type_ranks,
                            self.admin, pick_controls=True)

        def _link(self, label: str, w: lr.Writeup):
            button = Gtk.LinkButton.new_with_label(f"kitt-writeup:{w.key}", label)
            button.set_halign(Gtk.Align.START)
            button.get_style_context().add_provider(link_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            button.set_tooltip_text(f"A short write-up: {w.title}" + (f" ({lr.DRAFT_MARK})" if w.draft else ""))
            button.connect("activate-link", lambda _b, key=w.key: (self.show_writeup(key), True)[1])
            child = button.get_child()
            if child is not None and hasattr(child, "set_xalign"):
                child.set_xalign(0)
            return button

        def _detail(self, force: bool = False) -> None:
            entry = self.roster.get(self.picked) if self.picked is not None else None
            key = (self.picked, self.admin, id(self.roster), id(self.writeups))
            if key == self._shown_detail and not force:
                return
            self._shown_detail = key
            for child in self.fields.get_children():
                self.fields.remove(child)
            if entry is None:
                self.picture.clear()
                self.picture_note.set_markup("")
                self.title.set_markup(_span(self.problem or "Select a loco to see its history.", DIM))
                return
            pix = picture(entry.picture, PANEL_PICTURE)
            if pix is not None:
                self.picture.set_from_pixbuf(pix)
            else:
                self.picture.clear()
            self.picture_note.set_markup(_span(entry.picture_note, DIM, italic=True) if entry.picture_note
                                         else (_span("No picture yet.", DIM) if pix is None else ""))
            self.title.set_markup(_span(f"{entry.id}" + (f" · {entry.name}" if entry.name else ""), None, True,
                                        "x-large"))
            links = {label: (value, found) for label, value, found in lr.linked_fields(entry, self.writeups)}
            row = 0
            for line in llo.history_lines(entry, self.admin)[1:]:
                label, _, value = line.partition(": ")
                if not value:
                    label, value = "", line
                if label == "Picture":
                    continue                                 # already under the picture
                name = Gtk.Label(xalign=0, yalign=0)
                colour = ADMIN_PURPLE if label == "Source" else DIM
                name.set_markup(_span(label.upper(), colour, True))
                self.fields.attach(name, 0, row, 1, 1)
                if label in links and links[label][1]:
                    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                    found = links[label][1]
                    box.pack_start(self._link(value, found[0]), False, False, 0)
                    for extra in found[1:]:                  # "BCOL (now Canadian National)": both railways
                        box.pack_start(self._link(f"also: {extra.title}", extra), False, False, 0)
                    self.fields.attach(box, 1, row, 1, 1)
                else:
                    text = wrapped(width=44)
                    text.set_selectable(True)
                    text.set_markup(_esc(value))
                    self.fields.attach(text, 1, row, 1, 1)
                row += 1
            notes = []
            if self.problem:
                notes.append(_span(self.problem, BAD, True))
            if self.writeups_problem:
                notes.append(_span(self.writeups_problem, BAD, True))
            if notes:
                problem = wrapped("\n".join(notes), 44)
                self.fields.attach(problem, 0, row, 2, 1)
            self.fields.show_all()
            if self.writeup is not None:
                self.show_writeup(self.writeup)

        def _change_type(self, _button) -> None:
            if self.picked is None:
                return
            kind = self.type_combo.get_active_id()
            ok, message = self.actions.set_type(self.picked, "" if kind in (None, "none") else kind)
            self.show_result(ok, message)

        def _set_own_priority(self, _button) -> None:
            if self.picked is None:
                return
            ident = self.own_combo.get_active_id()
            rank = None if ident in (None, FROM_TYPE) else int(ident)
            ok, message = self.actions.set_loco_priority(self.picked, rank)
            self.show_result(ok, message)

        def _save_type_priorities(self, _button) -> None:
            messages: List[str] = []
            all_ok = True
            for kind, combo in self.type_combos.items():
                ident = combo.get_active_id()
                if ident is None or int(ident) == self.type_ranks.get(kind):
                    continue
                ok, message = self.actions.set_type_priority(kind, int(ident))
                all_ok = all_ok and ok
                messages.append(message)
                if not ok:
                    break
            self.show_result(all_ok, " ".join(messages) if messages else "No type priority changed.")

    _CLASS = RosterView
    return RosterView
