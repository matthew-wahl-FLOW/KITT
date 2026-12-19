"""The Cirkitt Designer tab's editor bar: edit the wiring as a DRAFT (cirkitt_edit.py).

Buttons: Edit draft (on/off), Place part…, Add wire…, Edit selected…, Delete selected, Undo, Redo,
Save draft, Export patch…, Discard draft. Every change is checked against the whole model before it
is kept; a refused change says why and changes nothing. The repository's wiring files are never
written: Save keeps the draft on the Pi (``services/data/cirkitt/draft/``), Export writes a patch to
make a pull request from.

A developer-mode feature (docs/permission-modes.md, X11). Until developer mode exists it is shown
only with --cirkitt-preview, like the rest of the tab. No serial port, no command, no device.

GTK 3 through the caller's gi modules.
"""

from __future__ import annotations

import math
import pathlib
from typing import Callable, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_edit as ed
from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls

STATUSES = (ls.PLACEHOLDER, ls.KNOWN)
# Reference designator prefix by part (KiCad habits): U boards/ICs, R resistors, D LEDs, TR track, PS supplies.
REF_PREFIX = {"resistor": "R", "led": "D", "track-section": "TR", "rail-section": "TR", "psu-dc": "PS"}


def ref_prefix(part: str) -> str:
    return REF_PREFIX.get(part, "U")


def parse_length(text: str) -> Optional[float]:
    """'1.8' or '1.8 m' -> 1.8 metres; '6 ft' or "6'" -> metres; '' -> None. ValueError if unreadable."""
    words = text.strip().lower().replace("'", " ft").split()
    if not words:
        return None
    number = float(words[0])
    if not math.isfinite(number):
        raise ValueError("a length must be a finite number")
    unit = words[1] if len(words) > 1 else "m"
    if unit in ("m", "metre", "metres", "meter", "meters"):
        metres = number
    elif unit in ("ft", "foot", "feet"):
        metres = number * 0.3048
    elif unit in ("in", "inch", "inches", '"'):
        metres = number * 0.0254
    elif unit in ("cm",):
        metres = number / 100
    else:
        raise ValueError(f"unknown unit {unit!r} (use m, cm, ft or in)")
    if metres <= 0:
        raise ValueError("a length must be above 0")
    return round(metres, 4)


def parse_number(text: str) -> Optional[float]:
    """A plain positive, finite number ('470', '2.1', '0.02'); '' -> None (not recorded)."""
    text = text.strip()
    if not text:
        return None
    number = float(text)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{text!r} must be a number above 0")
    return number


def parse_current(text: str) -> Optional[float]:
    """'1.5' or '1.5 A' or '300 mA' -> amps; '' -> None. ValueError if unreadable or not above 0."""
    words = text.strip().lower().split()
    if not words:
        return None
    number = float(words[0])
    if not math.isfinite(number):
        raise ValueError("a current must be a finite number")
    unit = words[1] if len(words) > 1 else "a"
    if unit not in ("a", "ma"):
        raise ValueError(f"unknown unit {unit!r} (use A or mA)")
    amps = number / 1000 if unit == "ma" else number
    if amps <= 0:
        raise ValueError("a current must be above 0")
    return amps


class EditorBar:
    def __init__(self, Gtk, model, changed: Callable[[bool], None], selection: Callable[[], Optional[Tuple[str, str]]],
                 parent: Callable[[], object]) -> None:
        """``changed(keep_view)``: refresh the tab after a change. ``selection()``: the picked
        ("place"|"wire", id). ``parent()``: the window, for dialogs."""
        self.Gtk, self.model, self.changed, self.selection, self.parent = Gtk, model, changed, selection, parent
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.toggle = Gtk.ToggleButton(label="Edit draft")
        self.toggle.set_tooltip_text("Edit the wiring as a draft. The repository's wiring files are never changed here.")
        row.pack_start(self.toggle, False, False, 0)
        self.buttons = {}
        for key, label in (("place", "Place part…"), ("wire", "Add wire…"), ("edit", "Edit selected…"),
                           ("delete", "Delete selected"), ("undo", "Undo"), ("redo", "Redo"), ("save", "Save draft"),
                           ("export", "Export patch…"), ("discard", "Discard draft")):
            button = Gtk.Button(label=label)
            button.connect("clicked", getattr(self, f"_{key}"))
            row.pack_start(button, False, False, 0)
            self.buttons[key] = button
        self.box.pack_start(row, False, False, 0)
        self.note = Gtk.Label(xalign=0)
        self.note.set_line_wrap(True)
        self.box.pack_start(self.note, False, False, 0)
        self.toggle.connect("toggled", self._toggled)
        self.update()

    # -- state -----------------------------------------------------------------------------------

    def update(self, message: str = "", error: bool = False) -> None:
        on = self.model.editing and self.model.draft is not None
        for key, button in self.buttons.items():
            button.set_sensitive(on)
        if on:
            draft = self.model.draft
            self.buttons["undo"].set_sensitive(bool(draft.undo_stack))
            self.buttons["redo"].set_sensitive(bool(draft.redo_stack))
            changed = draft.changed_files()
            state = (f"DRAFT: changes in {', '.join(changed)}." if changed else "DRAFT: no changes yet.")
            text = (f'<span foreground="#B45309" weight="bold">{_esc(state)}</span> The repository\'s wiring files '
                    "are not changed here: Save keeps the draft on the Pi, Export patch makes a .patch for a pull request.")
        else:
            text = '<span foreground="#5F5F5F">Showing the repository\'s wiring files. Edit draft to change them as a draft.</span>'
        if message:
            colour = "#C62828" if error else "#1A7F37"
            text += f'  <span foreground="{colour}" weight="bold">{_esc(message)}</span>'
        self.note.set_markup(text)

    def _toggled(self, button) -> None:
        if button.get_active():
            try:
                warning = self.model.start_editing()
            except Exception as exc:           # a broken file: say so, and do not start a draft
                button.set_active(False)
                self.update(f"Cannot start a draft: {exc}", error=True)
                return
            self.changed(False)              # the draft may hold parts the view has not seen: fit again
            self.update(warning, error=bool(warning))
        else:
            self.model.stop_editing()
            self.changed(False)
            self.update("Back to the repository files (the draft is kept: Edit draft resumes it).")

    def _do(self, action: Callable[[], str]) -> None:
        try:
            message = action()
        except ed.EditError as exc:
            self.update(f"Refused: {exc}", error=True)
            return
        self.model.after_edit()
        self.changed(True)
        self.update(message)

    # -- dialogs ---------------------------------------------------------------------------------

    def _dialog(self, title: str, rows: Sequence[Tuple[str, object]], ok: str):
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title=title, transient_for=self.parent(), modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, ok, Gtk.ResponseType.OK)
        grid = Gtk.Grid(row_spacing=6, column_spacing=10)
        grid.set_border_width(10)
        for i, (label, widget) in enumerate(rows):
            grid.attach(Gtk.Label(label=label, xalign=1), 0, i, 1, 1)
            grid.attach(widget, 1, i, 1, 1)
        dialog.get_content_area().add(grid)
        dialog.show_all()
        return dialog

    def _combo(self, items: Sequence[Tuple[str, str]], active: str = "", entry: bool = False):
        Gtk = self.Gtk
        combo = Gtk.ComboBoxText.new_with_entry() if entry else Gtk.ComboBoxText()
        for ident, text in items:
            combo.append(ident, text)
        if active:
            combo.set_active_id(active) or (entry and combo.get_child().set_text(active))
        elif items and not entry:
            combo.set_active(0)
        return combo

    @staticmethod
    def _text_of(combo) -> str:
        child = combo.get_child() if hasattr(combo, "get_child") else None
        if child is not None and hasattr(child, "get_text"):
            return child.get_text().strip()
        return combo.get_active_id() or ""

    def _entry(self, text: str = "", hint: str = ""):
        entry = self.Gtk.Entry()
        entry.set_text(text)
        entry.set_placeholder_text(hint)
        entry.set_width_chars(32)
        return entry

    def _files(self) -> List[Tuple[str, str]]:
        return [(s.name, s.name) for s in self.model.draft.sources]

    def _place(self, *_args) -> None:
        draft = self.model.draft
        parts = sorted(draft.parts.values(), key=lambda p: p.id)
        file_combo = self._combo(self._files())
        part_combo = self._combo([(p.id, f"{p.id} · {p.title}") for p in parts])
        ident = self._entry(hint="e.g. bd20_b2 (a kitt-system.toml device id, or a new one)")
        ref = self._entry(draft.next_ref(ref_prefix(parts[0].id)) if parts else "")
        part_combo.connect("changed", lambda c: ref.set_text(draft.next_ref(ref_prefix(c.get_active_id() or ""))))
        title = self._entry(hint="needed when the id is not a kitt-system.toml device")
        status = self._combo([(s, s) for s in STATUSES])
        dialog = self._dialog("Place a part", [("File", file_combo), ("Part", part_combo), ("Id", ident), ("Ref", ref),
                                               ("Title", title), ("Status", status)], "Place")
        try:
            if dialog.run() != self.Gtk.ResponseType.OK:
                return
            values = (file_combo.get_active_id(), ident.get_text().strip(), part_combo.get_active_id(),
                      ref.get_text().strip(), title.get_text().strip(), status.get_active_id())
        finally:
            dialog.destroy()
        file, ident_text, part, ref_text, title_text, status_text = values
        if not ident_text:
            self.update("Refused: a part needs an id.", error=True)
            return
        self._do(lambda: (draft.place_part(file, ident_text, part, ref_text, title_text, status_text),
                          f"Placed {ident_text}.")[1])

    def _wire_dialog(self, title: str, ok: str, wire=None):
        draft = self.model.draft
        wiring = draft.wiring()
        places = sorted(wiring.places.values(), key=lambda p: p.ref)
        place_items = [(p.id, f"{p.ref} · {p.title}") for p in places]
        widgets = {}
        if wire is None:
            widgets["file"] = self._combo(self._files())
        for end, ref in (("from", wire.a if wire else None), ("to", wire.b if wire else None)):
            place_combo = self._combo(place_items, ref[0] if ref else "")
            pin_combo = self._combo([])

            def fill(combo, pins=pin_combo, keep=(ref[1] if ref else "")):
                pins.remove_all()
                ident = combo.get_active_id()
                if ident:
                    for pin in wiring.part_of(ident).pins:
                        pins.append(pin.name, f"{pin.name} ({pin.type})")
                if keep and pins.set_active_id(keep):
                    return
                pins.set_active(0)
            place_combo.connect("changed", fill)
            fill(place_combo)
            widgets[end] = (place_combo, pin_combo)
        widgets["net"] = self._entry(wire.net if wire else "", "net name, e.g. TRACK_A_1")
        widgets["colour"] = self._entry(wire.colour if wire else "", "e.g. red, black, red/black")
        widgets["awg"] = self._combo([("", "not recorded")] + [(str(g), f"{g} AWG") for g in cw.GAUGES],
                                     str(wire.awg) if wire and wire.awg else "")
        widgets["length"] = self._entry(f"{wire.length_m:g}" if wire and wire.length_m else "", "one way: 1.8, 1.8 m, 6 ft, 30 in")
        widgets["current"] = self._entry(f"{wire.current_a:g}" if wire and wire.current_a else "",
                                         "amps, when known or measured; else from the link")
        widgets["status"] = self._combo([(s, s) for s in STATUSES], wire.status if wire else ls.PLACEHOLDER)
        links = [("", "none")] + [(f"{l.src} -> {l.dst}", f"{l.src} -> {l.dst} ({l.name})") for l in draft.system.links]
        widgets["link"] = self._combo(links, f"{wire.link[0]} -> {wire.link[1]}" if wire and wire.link else "")
        rows = ([("File", widgets["file"])] if "file" in widgets else []) + [
            ("From", self._pair(widgets["from"])), ("To", self._pair(widgets["to"])), ("Net", widgets["net"]),
            ("Colour", widgets["colour"]), ("Gauge", widgets["awg"]), ("Length", widgets["length"]),
            ("Current", widgets["current"]),
            ("Status", widgets["status"]), ("Details link", widgets["link"])]
        return self._dialog(title, rows, ok), widgets

    def _pair(self, pair):
        box = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(pair[0], True, True, 0)
        box.pack_start(pair[1], True, True, 0)
        return box

    def _wire_values(self, widgets) -> dict:
        awg = widgets["awg"].get_active_id()
        return {"from": f"{widgets['from'][0].get_active_id()}:{widgets['from'][1].get_active_id()}",
                "to": f"{widgets['to'][0].get_active_id()}:{widgets['to'][1].get_active_id()}",
                "net": widgets["net"].get_text().strip(), "colour": widgets["colour"].get_text().strip(),
                "awg": int(awg) if awg else None, "length_m": parse_length(widgets["length"].get_text()),
                "current_a": parse_current(widgets["current"].get_text()),
                "status": widgets["status"].get_active_id(), "link": widgets["link"].get_active_id() or None}

    def _wire(self, *_args) -> None:
        draft = self.model.draft
        dialog, widgets = self._wire_dialog("Add a wire", "Add")
        try:
            if dialog.run() != self.Gtk.ResponseType.OK:
                return
            file = widgets["file"].get_active_id()
            try:
                values = self._wire_values(widgets)
            except ValueError as exc:
                self.update(f"Refused: {exc}", error=True)
                return
        finally:
            dialog.destroy()
        src, dst = values.pop("from"), values.pop("to")
        self._do(lambda: f"Added wire {draft.add_wire(file, src, dst, **values)}.")

    def _edit(self, *_args) -> None:
        picked = self.selection()
        draft = self.model.draft
        if picked is None:
            self.update("Pick a part or a wire first (click it in the drawing or the wire schedule).", error=True)
            return
        kind, ident = picked
        if kind == "wire":
            wire = next(w for w in draft.wiring().wires if w.id == ident)
            dialog, widgets = self._wire_dialog(f"Edit wire {ident}", "Save", wire)
            try:
                if dialog.run() != self.Gtk.ResponseType.OK:
                    return
                try:
                    values = self._wire_values(widgets)
                except ValueError as exc:
                    self.update(f"Refused: {exc}", error=True)
                    return
            finally:
                dialog.destroy()
            self._do(lambda: (draft.update_wire(ident, **values), f"Changed wire {ident}.")[1])
            return
        place = draft.wiring().places[ident]
        title = self._entry(place.title)
        status = self._combo([(s, s) for s in STATUSES], place.status)
        pullups = self._entry(", ".join(place.pullups), "pins with a pull-up, e.g. D24, D25")
        rows = [("Title", title), ("Status", status), ("Pull-ups", pullups)]
        values_entries = {}
        if place.part == "resistor":
            values_entries["ohms"] = self._entry(f"{place.ohms:g}" if place.ohms else "", "ohms, e.g. 470")
            rows.append(("Value (ohms)", values_entries["ohms"]))
        elif place.part == "led":
            values_entries["vf"] = self._entry(f"{place.vf:g}" if place.vf else "", "volts at If, from the datasheet")
            values_entries["if_a"] = self._entry(f"{place.if_a:g}" if place.if_a else "", "amps, e.g. 0.02")
            rows += [("Vf (V)", values_entries["vf"]), ("If (A)", values_entries["if_a"])]
        dialog = self._dialog(f"Edit {place.ref} {ident}", rows, "Save")
        try:
            if dialog.run() != self.Gtk.ResponseType.OK:
                return
            values = {"title": title.get_text().strip() if not place.system else None,
                      "status": status.get_active_id(),
                      "pullups": [p.strip() for p in pullups.get_text().split(",") if p.strip()]}
            if place.system:
                values.pop("title")            # a system device's title comes from kitt-system.toml
            try:
                for key, entry in values_entries.items():
                    values[key] = parse_number(entry.get_text())
            except ValueError as exc:
                self.update(f"Refused: {exc}", error=True)
                return
        finally:
            dialog.destroy()
        self._do(lambda: (draft.update_place(ident, **values), f"Changed {ident}.")[1])

    def _confirm(self, text: str) -> bool:
        Gtk = self.Gtk
        dialog = Gtk.MessageDialog(transient_for=self.parent(), modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.OK_CANCEL, text=text)
        try:
            return dialog.run() == Gtk.ResponseType.OK
        finally:
            dialog.destroy()

    def _delete(self, *_args) -> None:
        picked = self.selection()
        if picked is None:
            self.update("Pick a part or a wire first.", error=True)
            return
        kind, ident = picked
        draft = self.model.draft
        if not self._confirm(f"Delete {kind} {ident} from the draft? (Undo brings it back.)"):
            return
        if kind == "wire":
            self._do(lambda: (draft.remove_wire(ident), f"Deleted wire {ident}.")[1])
        else:
            self._do(lambda: (draft.remove_place(ident), f"Deleted {ident}.")[1])

    def _undo(self, *_args) -> None:
        self._do(lambda: f"Undid: {self.model.draft.undo()}.")

    def _redo(self, *_args) -> None:
        self._do(lambda: f"Redid: {self.model.draft.redo()}.")

    def _save(self, *_args) -> None:
        if self.model.draft_dir is None:
            self.update("No folder to save drafts in.", error=True)
            return
        try:
            folder = self.model.draft.save(self.model.draft_dir)
        except (OSError, ValueError) as exc:      # ValueError: a value the TOML writer cannot write
            self.update(f"Save failed: {exc}", error=True)
            return
        self.update(f"Draft saved in {folder}.")

    def _export(self, *_args) -> None:
        Gtk = self.Gtk
        try:
            diff = self.model.draft.diff()
        except ValueError as exc:
            self.update(f"Export failed: {exc}", error=True)
            return
        if not diff:
            self.update("Nothing to export: the draft has no changes.", error=True)
            return
        dialog = Gtk.FileChooserDialog(title="Export the draft as a patch", transient_for=self.parent(),
                                       action=Gtk.FileChooserAction.SAVE)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Export", Gtk.ResponseType.OK)
        dialog.set_current_name("cirkitt-draft.patch")
        try:                                                  # outside every checkout (check_patch_path)
            ed.PATCH_DIR.mkdir(parents=True, exist_ok=True)
            dialog.set_current_folder(str(ed.PATCH_DIR))
        except OSError:
            pass
        dialog.set_do_overwrite_confirmation(True)
        try:
            if dialog.run() != Gtk.ResponseType.OK or not dialog.get_filename():
                return
            path = pathlib.Path(dialog.get_filename())
        finally:
            dialog.destroy()
        try:
            self.model.draft.export_patch(path)
        except ed.EditError as exc:
            self.update(f"Refused: {exc}", error=True)
            return
        except (OSError, ValueError) as exc:
            self.update(f"Export failed: {exc}", error=True)
            return
        self.update(f"Patch written to {path}. Apply it in a worktree (git apply) and open a pull request.")

    def _discard(self, *_args) -> None:
        if not self._confirm("Discard the draft and its saved copy? The repository files are not touched."):
            return
        if self.model.draft_dir is not None:
            ed.discard(self.model.draft_dir)
        self.model.draft = None
        self.model.editing = False
        self.toggle.handler_block_by_func(self._toggled)
        self.toggle.set_active(False)
        self.toggle.handler_unblock_by_func(self._toggled)
        self.model.reload()
        self.changed(False)
        self.update("Draft discarded.")


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
