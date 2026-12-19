"""Cirkitt Designer's editor (step 8 of docs/cirkitt-designer.md): changes to the wiring files as a
DRAFT, with undo, never written into the repository files.

A draft is a copy of every wiring file ``kitt-system.toml`` includes. Each change (place a part,
add or change a wire, delete one) is applied to the copy and the whole model is checked again
(cirkitt_model.parse_wiring): a change that would make it unreadable is refused with the reason and
nothing changes. Undo and redo step through the changes.

Saving writes the draft to a folder on the Pi (``services/data/cirkitt/draft/`` in KITT LINK: not in
git), with the files' original contents remembered, so a change made to the repository files
meanwhile is noticed. Export writes a patch (unified diff) of the draft against the repository files,
to apply in a worktree and send as a pull request. The repository files are never written here.

The system level (``kitt-system.toml``: devices and links) and the parts library are not edited by
the draft. The device inventory (stages, pin assignments) is not either: it is its own file.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import copy
import datetime
import difflib
import hashlib
import json
import os
import pathlib
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_toml as ct
from services.pi_services import link_system as ls

DRAFT_DIR = "draft"
META = "draft.json"
WIRE_FIELDS = ("net", "colour", "awg", "length_m", "current_a", "status", "link", "notes")
PLACE_FIELDS = ("title", "status", "pullups", "notes")


class EditError(ValueError):
    """A change was refused; the draft is unchanged."""


@dataclass
class Source:
    name: str                 # file name, as in include
    path: pathlib.Path        # the repository file
    text: str                 # its contents when the draft was started
    header: str               # its leading comment block, kept when written
    sections: Dict[str, str] = field(default_factory=dict)   # comments above each array, kept too


@dataclass
class Draft:
    system_path: pathlib.Path
    system: ls.System
    parts: Dict[str, cm.Part]
    sources: List[Source]
    data: Dict[str, Dict[str, Any]]                       # file name -> its tables, being edited
    undo_stack: List[Tuple[str, Dict[str, Dict[str, Any]]]] = field(default_factory=list)
    redo_stack: List[Tuple[str, Dict[str, Dict[str, Any]]]] = field(default_factory=list)
    log: List[str] = field(default_factory=list)          # what was changed, newest last

    # -- reading ---------------------------------------------------------------------------------

    def wiring(self) -> cm.Wiring:
        return cm.parse_wiring(self.system, self.parts, [(s.name, self.data[s.name]) for s in self.sources])

    def changed_files(self) -> List[str]:
        return [s.name for s in self.sources if tomllib.loads(s.text) != self.data[s.name]]

    @property
    def dirty(self) -> bool:
        return bool(self.changed_files())

    def file_of_place(self, ident: str) -> str:
        for s in self.sources:
            if any(p.get("id") == ident for p in self.data[s.name].get("place", [])):
                return s.name
        raise EditError(f"{ident!r} is not placed in any wiring file")

    def file_of_wire(self, ident: str) -> str:
        for s in self.sources:
            if any(w.get("id") == ident for w in self.data[s.name].get("wires", [])):
                return s.name
        raise EditError(f"there is no wire {ident}")

    def next_wire_id(self) -> str:
        used = [int(m.group(1)) for s in self.sources for w in self.data[s.name].get("wires", [])
                if (m := re.fullmatch(r"W(\d+)", str(w.get("id", ""))))]
        return f"W{max(used, default=0) + 1:03d}"

    def next_ref(self, prefix: str) -> str:
        used = [int(m.group(1)) for s in self.sources for p in self.data[s.name].get("place", [])
                if (m := re.fullmatch(re.escape(prefix) + r"(\d+)", str(p.get("ref", ""))))]
        return f"{prefix}{max(used, default=0) + 1}"

    # -- changing --------------------------------------------------------------------------------

    def _apply(self, what: str, change) -> None:
        """Run ``change`` on a copy; keep it only if the whole model still reads."""
        before = copy.deepcopy(self.data)
        try:
            change(self.data)
            self.wiring()
        except (cm.ModelError, EditError, KeyError, TypeError, ValueError) as exc:
            self.data = before
            raise EditError(str(exc)) from exc
        self.undo_stack.append((what, before))
        self.redo_stack.clear()
        self.log.append(what)

    def place_part(self, file: str, ident: str, part: str, ref: str = "", title: str = "",
                   status: str = ls.PLACEHOLDER) -> None:
        if file not in self.data:
            raise EditError(f"{file} is not one of the wiring files")
        ref = ref or self.next_ref("X")
        entry: Dict[str, Any] = {"id": ident, "part": part, "ref": ref}
        if title:
            entry["title"] = title
        entry["status"] = status
        self._apply(f"placed {ident} ({part}, {ref}) in {file}",
                    lambda data: data[file].setdefault("place", []).append(entry))

    def update_place(self, ident: str, **changes: Any) -> None:
        self._check_fields(changes, PLACE_FIELDS)
        file = self.file_of_place(ident)

        def change(data):
            entry = next(p for p in data[file]["place"] if p.get("id") == ident)
            self._merge(entry, changes)
        self._apply(f"changed {ident}: " + ", ".join(sorted(changes)), change)

    def remove_place(self, ident: str) -> None:
        file = self.file_of_place(ident)
        users = [w.get("id") for s in self.sources for w in self.data[s.name].get("wires", [])
                 if ident in (str(w.get("from", "")).split(":")[0], str(w.get("to", "")).split(":")[0])]
        if users:
            raise EditError(f"{ident} still has wires ({', '.join(users)}): delete them first")
        self._apply(f"removed {ident}", lambda data: data[file].__setitem__(
            "place", [p for p in data[file]["place"] if p.get("id") != ident]))

    def add_wire(self, file: str, src: str, dst: str, ident: str = "", **fields: Any) -> str:
        if file not in self.data:
            raise EditError(f"{file} is not one of the wiring files")
        self._check_fields(fields, WIRE_FIELDS)
        ident = ident or self.next_wire_id()
        entry: Dict[str, Any] = {"id": ident, "from": src, "to": dst}
        fields.setdefault("status", ls.PLACEHOLDER)
        self._merge(entry, fields)
        self._apply(f"added wire {ident} {src} -> {dst}", lambda data: data[file].setdefault("wires", []).append(entry))
        return ident

    def update_wire(self, ident: str, **changes: Any) -> None:
        self._check_fields(changes, WIRE_FIELDS + ("from", "to"))
        file = self.file_of_wire(ident)

        def change(data):
            entry = next(w for w in data[file]["wires"] if w.get("id") == ident)
            self._merge(entry, changes)
        self._apply(f"changed wire {ident}: " + ", ".join(sorted(changes)), change)

    def remove_wire(self, ident: str) -> None:
        file = self.file_of_wire(ident)
        self._apply(f"removed wire {ident}", lambda data: data[file].__setitem__(
            "wires", [w for w in data[file]["wires"] if w.get("id") != ident]))

    @staticmethod
    def _check_fields(changes: Dict[str, Any], allowed: Sequence[str]) -> None:
        unknown = sorted(set(changes) - set(allowed))
        if unknown:
            raise EditError(f"cannot set {', '.join(unknown)} here")

    @staticmethod
    def _merge(entry: Dict[str, Any], changes: Dict[str, Any]) -> None:
        """Set each field; None or "" removes it (back to "not recorded")."""
        for key, val in changes.items():
            if val is None or val == "" or val == []:
                entry.pop(key, None)
            else:
                entry[key] = val

    def undo(self) -> str:
        if not self.undo_stack:
            raise EditError("nothing to undo")
        what, before = self.undo_stack.pop()
        self.redo_stack.append((what, copy.deepcopy(self.data)))
        self.data = before
        self.log.append(f"undo: {what}")
        return what

    def redo(self) -> str:
        if not self.redo_stack:
            raise EditError("nothing to redo")
        what, after = self.redo_stack.pop()
        self.undo_stack.append((what, copy.deepcopy(self.data)))
        self.data = after
        self.log.append(f"redo: {what}")
        return what

    # -- saving and exporting --------------------------------------------------------------------

    def file_text(self, name: str) -> str:
        source = next(s for s in self.sources if s.name == name)
        return ct.dumps(self.data[name], source.header, source.sections)

    def diff(self) -> str:
        """A patch of the draft against the repository files (paths relative to the repository)."""
        out = []
        for s in self.sources:
            if s.name not in self.changed_files():
                continue
            new = self.file_text(s.name)
            rel = _rel(s.path)
            out += difflib.unified_diff(s.text.splitlines(True), new.splitlines(True),
                                        fromfile=f"a/{rel}", tofile=f"b/{rel}")
        return "".join(out)

    def save(self, folder: pathlib.Path) -> pathlib.Path:
        """Write the draft into ``folder/draft/``; returns that folder."""
        target = pathlib.Path(folder) / DRAFT_DIR
        target.mkdir(parents=True, exist_ok=True)
        for s in self.sources:
            _write(target / s.name, self.file_text(s.name))
        meta = {"system": str(self.system_path), "saved": _now(),
                "files": {s.name: _digest(s.text) for s in self.sources}, "log": self.log[-200:]}
        _write(target / META, json.dumps(meta, indent=2) + "\n")
        return target

    def export_patch(self, path: pathlib.Path) -> pathlib.Path:
        """Write the patch. Refused (nothing written) for a path inside the repository, so an export can
        never land on a tracked file, and for a name that does not end in .patch or .diff."""
        target = check_patch_path(path)
        _write(target, self.diff())
        return target


PATCH_SUFFIXES = (".patch", ".diff")
PATCH_DIR = pathlib.Path.home() / "cirkitt-patches"     # where Export patch offers to save: outside any checkout


def main_checkout(repo: pathlib.Path = ls.REPO) -> Optional[pathlib.Path]:
    """The main working tree of ``repo``'s repository, worked out from its ``.git`` entry without running
    git: a ``.git`` folder is the main checkout's own; a ``.git`` file ("gitdir: ...") marks a linked
    worktree, whose ``commondir`` leads to the shared ``.git`` folder, whose parent is the main checkout."""
    dot_git = pathlib.Path(repo) / ".git"
    try:
        if dot_git.is_dir():
            return dot_git.resolve().parent
        text = dot_git.read_text().strip()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    gitdir = (dot_git.parent / text.split(":", 1)[1].strip()).resolve()
    try:
        common = (gitdir / (gitdir / "commondir").read_text().strip()).resolve()
    except OSError:
        common = gitdir
    return common.parent


def _inside_a_working_tree(target: pathlib.Path) -> Optional[pathlib.Path]:
    """The working tree ``target`` would land in: any folder above it with a ``.git`` entry (folder or
    file: the main checkout or any worktree, of this repository or another)."""
    for folder in target.parents:
        if (folder / ".git").exists():
            return folder
    return None


def check_patch_path(path: pathlib.Path, repo: pathlib.Path = ls.REPO) -> pathlib.Path:
    """The resolved path to write a patch to, or EditError: only a .patch or .diff file, and never inside a
    git working tree: not this checkout (``repo``), not the main checkout or any sibling worktree (KITT
    LINK may run from a run-vX.Y worktree), not any other repository."""
    target = pathlib.Path(path).expanduser().resolve()
    if target.suffix.lower() not in PATCH_SUFFIXES:
        raise EditError(f"a patch must be saved as a .patch or .diff file, not {target.name!r}")
    roots = [pathlib.Path(repo).resolve()]
    main = main_checkout(repo)
    if main is not None:
        roots.append(main)
    for root in roots:
        if target == root or root in target.parents:
            raise EditError(f"{target} is inside a KITT checkout ({root}): save the patch outside it, "
                            f"for example in {PATCH_DIR}")
    tree = _inside_a_working_tree(target)
    if tree is not None:
        raise EditError(f"{target} is inside a git working tree ({tree}): save the patch outside it, "
                        f"for example in {PATCH_DIR}")
    return target


def _rel(path: pathlib.Path) -> str:
    try:
        return str(path.resolve().relative_to(ls.REPO))
    except ValueError:
        return path.name


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _write(path: pathlib.Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically: a new temporary file made in the same folder with
    tempfile.mkstemp (a fresh, unpredictable name created exclusively, so a symlink planted at
    "<path>.tmp" or anywhere else is never followed), then os.replace over the target."""
    write_atomic(path, text)


def write_atomic(path: pathlib.Path, text: str) -> None:
    path = pathlib.Path(path)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def start(system_path: pathlib.Path = ls.DEFAULT_SYSTEM, parts_dir: pathlib.Path = cm.PARTS_DIR) -> Draft:
    """A fresh draft: the repository's wiring files as they are now."""
    system = cm.load_system(system_path)
    sources, data = [], {}
    for path in cm.included_files(system_path):
        try:
            text = path.read_text()
            parsed = tomllib.loads(text)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise cm.ModelError(f"cannot read {path}: {exc}") from exc
        sources.append(Source(path.name, path, text, ct.leading_comments(text), ct.section_comments(text)))
        data[path.name] = parsed
    draft = Draft(pathlib.Path(system_path), system, cm.load_parts(parts_dir), sources, data)
    draft.wiring()            # the repository files must read before anything is edited
    return draft


def resume(folder: pathlib.Path, system_path: pathlib.Path = ls.DEFAULT_SYSTEM,
           parts_dir: pathlib.Path = cm.PARTS_DIR) -> Tuple[Optional[Draft], List[str]]:
    """The saved draft in ``folder/draft/``, if any, and warnings: a repository file that changed
    since the draft was started (the draft would undo that change if exported as is)."""
    target = pathlib.Path(folder) / DRAFT_DIR
    meta_path = target / META
    if not meta_path.is_file():
        return None, []
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError) as exc:
        return None, [f"the saved draft cannot be read ({exc}); starting from the repository files"]
    if (not isinstance(meta, dict) or not isinstance(meta.get("files", {}), dict)
            or not isinstance(meta.get("log", []), list)):
        return None, ["the saved draft's draft.json is not in the expected shape; starting from the repository "
                      "files (Discard draft clears it)"]
    draft = start(system_path, parts_dir)
    warnings = []
    for s in draft.sources:
        saved = target / s.name
        if not saved.is_file():
            continue
        if meta.get("files", {}).get(s.name) not in (None, _digest(s.text)):
            warnings.append(f"{s.name} changed in the repository since this draft was started: check the "
                            "exported patch before using it")
        try:
            draft.data[s.name] = tomllib.loads(saved.read_text())
        except (OSError, tomllib.TOMLDecodeError) as exc:
            warnings.append(f"the saved draft of {s.name} cannot be read ({exc}); using the repository file")
    try:
        draft.wiring()
    except cm.ModelError as exc:
        return start(system_path, parts_dir), [f"the saved draft does not read ({exc}); starting afresh"]
    draft.log = list(meta.get("log", []))
    return draft, warnings


def discard(folder: pathlib.Path) -> None:
    """Delete the saved draft (only the files this module writes)."""
    target = pathlib.Path(folder) / DRAFT_DIR
    if not target.is_dir():
        return
    for path in target.iterdir():
        if path.suffix in (".toml", ".json") and path.is_file():
            path.unlink()
    try:
        target.rmdir()
    except OSError:
        pass
