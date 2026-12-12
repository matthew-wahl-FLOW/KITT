"""Locomotives for KITT LINK: which locos are active, how fast and which way they are going, whether
an automation drives them, who controls them, where they are and the clear track ahead of them.

- ``LocoBook`` is fed every event (MonitorState.ingest). It keeps each loco's last report from the
  CSB1 (``<l cab reg speedbyte functions>``), the last program that commanded it (``<t ...>``), and
  an automation started for it (``</ START route>`` of a route that sends that loco out, from the
  flashed sketch).
- ``locate()`` puts a loco on a block: the block an RFID tag last labelled with it, or, when it is
  the only active loco and exactly one block is occupied, that block (marked as assumed).
- ``path_ahead()`` follows the track from the loco's block, through turnouts as they are set, and
  lists the blocks ahead until the first one that is not clear.
- ``load_roster()`` reads kitt/locos/roster.toml: names, models, pictures, train types and each
  loco's history, with what an admin changed (services/data/roster_overrides.json): train types,
  the priority of each type, and a loco's own priority.
- ``priority()`` gives a loco's right of way: its own priority if an admin gave it one, else its
  type's priority. A beer train has beer priority only while it is on a delivery (``on_delivery``);
  otherwise it ranks as freight (owner, 2026-12-12). ``row_priority()`` the same for right_of_way.Train
  (None = no type, last); ``rank_text()`` the priority as the Roster shows it;
  ``history_lines()`` its history as lines of text (the source only in admin mode);
  ``set_type()``, ``set_type_priority()`` and ``set_loco_priority()`` change them (admin only) and
  log the change to services/data/admin_audit.jsonl (who, when, before, after).
- Types are shown in capitals (``TYPE_NAMES``): the beer type is PRECIOUS CARGO (its key stays
  "beer"), then FREIGHT, PASSENGER and NO TYPE. Priorities are shown as "1 (highest)", "2",
  "3 (lowest)", with the key ``PRIORITY_KEY``.

Nothing here opens a device or sends anything. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import tempfile
import time
import tomllib
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from services.pi_services import link_decode as ld
from services.pi_services import link_layout as lay
from services.pi_services import link_schedule as lsc
from services.pi_services import link_signals as sig

REPO = pathlib.Path(__file__).resolve().parents[2]
ROSTER = REPO / "kitt" / "locos" / "roster.toml"
OVERRIDES = lsc.DATA_DIR / "roster_overrides.json"   # types and priorities an admin changed (on the Pi, not in git)
AUDIT = lsc.DATA_DIR / "admin_audit.jsonl"           # every admin edit: who, when, before, after

# Train types and their default right of way: 1 is the highest. A loco with no type comes last. In
# admin mode each type can get another priority, and one loco its own (roster_overrides.json).
TYPES: Dict[str, int] = {"beer": 1, "freight": 2, "passenger": 3}
# Owner, 2026-12-12: "beer trains when not on assignment should revert back to freight level priority".
# A beer train has the beer type's priority only while it is on a delivery (beer_orders: a train working on
# an open order). Otherwise it has the lower of the beer and freight priorities (the higher number; an admin's
# changes included): it drops to freight level, and an admin who demotes beer below freight demotes it too.
OFF_ASSIGNMENT_TYPE = {"beer": "freight"}
PRIORITIES: Tuple[int, ...] = (1, 2, 3)      # the priorities an admin can give: 1 highest, 3 lowest
NO_TYPE_PRIORITY = 9
# What KITT LINK shows for each type, always in capitals. The beer type's key stays "beer".
TYPE_NAMES = {"beer": "PRECIOUS CARGO", "freight": "FREIGHT", "passenger": "PASSENGER", "": "NO TYPE"}
TYPE_LABELS = TYPE_NAMES                     # the old name, kept for callers
PRIORITY_KEY = "Priority: 1 is highest"
_HISTORY_KEYS = ("marks", "owner", "serial", "built", "built_as", "other_numbers", "notes", "decoder", "source")
ACTIVE_S = 30 * 60          # a loco reported within this long is listed as active
AUTOMATION_MARGIN_S = 20.0  # an EX-RAIL lap is taken as running this long past its own length
_THROTTLE_RE = re.compile(r"^<t (?:-?\d{1,5} )?(\d{1,5}) (-?\d{1,3}) ([01])>$")
_START_RE = re.compile(r"^</ ?START (\d{1,5})>$")

# Control levels shown in the table.
AUTOMATION, MANUAL, UNKNOWN_CONTROL = "automation", "manual", "unknown"
# Path entries.
CLEAR, NOT_CLEAR, END = "clear", "not clear", "end"


@dataclass(frozen=True)
class RosterLoco:
    id: int
    name: str = ""
    model: str = ""
    road: str = ""
    picture: Optional[pathlib.Path] = None
    tag: str = ""            # RFID tag id (10 hex digits), "" if none
    colour: str = ""         # body colour of its map icon, "#RRGGBB"
    mute: Optional[int] = None   # the function that mutes its sound, checked on the decoder; None = not checked
    type: str = ""           # "beer", "freight", "passenger" or "" (none): the type in force
    history: Optional["LocoHistory"] = None
    roster_type: str = ""    # the type in roster.toml, before any admin change
    type_changed_by: str = ""    # who changed the type (roster_overrides.json); "" = roster.toml's type
    picture_note: str = ""   # what the picture does and does not show
    loco_priority: Optional[int] = None    # this loco's own priority (admin); None = its type's
    type_priority: Optional[int] = None    # its type's priority if an admin changed it; None = TYPES
    priority_changed_by: str = ""          # who gave the loco its own priority
    type_priority_changed_by: str = ""     # who changed its type's priority
    # The priority of OFF_ASSIGNMENT_TYPE's type if an admin changed it (freight, for a beer train off a
    # delivery); None = TYPES
    off_assignment_priority: Optional[int] = None

    @property
    def label(self) -> str:
        return self.name or str(self.id)


@dataclass(frozen=True)
class LocoHistory:
    """The prototype's history, from [locos.history] in roster.toml."""
    owner: str = ""
    serial: str = ""
    built: str = ""
    built_as: str = ""
    other_numbers: Tuple[str, ...] = ()
    notes: str = ""
    decoder: str = ""
    source: str = ""
    marks: str = ""          # reporting marks and number, "EMDX 6313"


def type_name(kind: Optional[str]) -> str:
    """What KITT LINK shows for a type key: 'PRECIOUS CARGO' for "beer", 'NO TYPE' for none."""
    kind = kind or ""
    return TYPE_NAMES.get(kind, kind.upper())


def priority(entry: Optional[RosterLoco], on_delivery: bool = False) -> int:
    """Right of way, 1 highest: the loco's own priority if an admin gave it one, else its type's (by
    default beer 1, freight 2, passenger 3). A beer train ranks as beer only ``on_delivery``; otherwise at
    the lower of the beer and freight priorities (OFF_ASSIGNMENT_TYPE). No type and no own priority:
    NO_TYPE_PRIORITY, last."""
    if entry is None:
        return NO_TYPE_PRIORITY
    if entry.loco_priority is not None:
        return entry.loco_priority
    if entry.type not in TYPES:
        return NO_TYPE_PRIORITY
    own_type = entry.type_priority if entry.type_priority is not None else TYPES[entry.type]
    if not on_delivery and entry.type in OFF_ASSIGNMENT_TYPE:
        instead = OFF_ASSIGNMENT_TYPE[entry.type]
        level = entry.off_assignment_priority if entry.off_assignment_priority is not None else TYPES[instead]
        return max(own_type, level)          # the lower priority of the two (1 is highest)
    return own_type


def row_priority(entry: Optional[RosterLoco], on_delivery: bool = False) -> Optional[int]:
    """The priority to give right_of_way.Train: as priority(), but None for a loco with none (last)."""
    rank = priority(entry, on_delivery)
    return None if rank == NO_TYPE_PRIORITY else rank


def rank_text(entry: Optional[RosterLoco]) -> str:
    """The priority as the Roster shows it. A beer train with no own priority, whose rank differs on a
    delivery: '2 (1 on a delivery)'."""
    off = priority(entry)
    text = priority_text(None if off == NO_TYPE_PRIORITY else off)
    if entry is not None and entry.loco_priority is None and entry.type in OFF_ASSIGNMENT_TYPE:
        on = priority(entry, on_delivery=True)
        if on != off:
            text += f" ({on} on a delivery)"
    return text


def priority_text(rank: Optional[int]) -> str:
    """'1 (highest)', '2', '3 (lowest)'; 'none (last)' for no priority. Shown with PRIORITY_KEY."""
    if rank is None or rank == NO_TYPE_PRIORITY:
        return "none (last)"
    if rank == min(PRIORITIES):
        return f"{rank} (highest)"
    if rank == max(PRIORITIES):
        return f"{rank} (lowest)"
    return str(rank)


def priority_source(entry: Optional[RosterLoco]) -> str:
    """Where the loco's priority comes from, in words."""
    if entry is None:
        return "not on the roster"
    if entry.loco_priority is not None:
        return "its own priority" + (f", set by {entry.priority_changed_by}" if entry.priority_changed_by else "")
    if entry.type not in TYPES:
        return "no type"
    text = f"from its type {type_name(entry.type)}"
    if entry.type_priority is not None and entry.type_priority_changed_by:
        text += f" (type priority changed by {entry.type_priority_changed_by})"
    return text


def type_text(entry: Optional[RosterLoco]) -> str:
    """'PRECIOUS CARGO · priority 2 (1 on a delivery)', 'FREIGHT · priority 2', or 'NO TYPE · priority none
    (last)'."""
    kind = entry.type if entry is not None else ""
    return f"{type_name(kind)} · priority {rank_text(entry)}"


def history_lines(entry: Optional[RosterLoco], admin: bool = False) -> List[str]:
    """The loco's model and history as lines of text, for KITT LINK. Says so when nothing is known.
    The source (where the facts came from: a web address) is listed only in admin mode."""
    if entry is None:
        return ["Not in kitt/locos/roster.toml: model and history not known."]
    h = entry.history
    out = [f"{entry.id}" + (f" · {entry.name}" if entry.name else "")]
    if h is not None and h.marks:
        out.append(f"Marks: {h.marks}")
    out.append(f"Model: {entry.model}" if entry.model else "Model: not known yet")
    if entry.road:
        out.append(f"Road: {entry.road}")
    out.append(f"Train type: {type_name(entry.type)}"
               + (f", changed by {entry.type_changed_by}" if entry.type_changed_by else ""))
    out.append(f"Priority: {rank_text(entry)}, {priority_source(entry)}")
    if h is None or not any((h.owner, h.serial, h.built, h.built_as, h.other_numbers, h.notes, h.decoder)):
        out.append("History: not known yet.")
    else:
        for label, value in (("Owner", h.owner), ("Serial number", h.serial), ("Built", h.built),
                             ("Built as", h.built_as), ("Later numbers", ", ".join(h.other_numbers)),
                             ("Decoder", h.decoder), ("Notes", h.notes)):
            if value:
                out.append(f"{label}: {value}")
    if entry.picture_note:
        out.append(f"Picture: {entry.picture_note}")
    if admin and h is not None and h.source:
        out.append(f"Source: {h.source}")
    return out


def _history(raw) -> Optional[LocoHistory]:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("history must be a table")
    unknown = set(raw) - set(_HISTORY_KEYS)
    if unknown:
        raise ValueError(f"history has unknown keys: {', '.join(sorted(unknown))}")
    others = raw.get("other_numbers", [])
    if isinstance(others, str):
        others = [others]
    if not isinstance(others, list):
        raise ValueError("history other_numbers must be a list of strings")
    return LocoHistory(*(str(raw.get(k, "")) for k in ("owner", "serial", "built", "built_as")),
                       tuple(str(n) for n in others),
                       *(str(raw.get(k, "")) for k in ("notes", "decoder", "source", "marks")))


def _check_type(kind) -> str:
    kind = "" if kind is None else kind
    if not isinstance(kind, str) or (kind and kind not in TYPES):
        raise ValueError(f"type must be one of {', '.join(TYPES)} (or left out), not {kind!r}")
    return kind


def _check_priority(rank) -> int:
    if isinstance(rank, bool) or not isinstance(rank, int) or rank not in PRIORITIES:
        raise ValueError(f"priority must be one of {', '.join(str(p) for p in PRIORITIES)}, not {rank!r}")
    return rank


# roster_overrides.json, written only by the set_* functions below:
#   {"types":         {"<loco id>": {"type": "freight", "by": ..., "when": ...}},
#    "type_priority": {"<type>":    {"priority": 2, "by": ..., "when": ...}},
#    "loco_priority": {"<loco id>": {"priority": 1, "by": ..., "when": ...}}}
# Every section is optional. A damaged file changes nothing and is reported as a problem.
_SECTIONS = ("types", "type_priority", "loco_priority")


def _read_raw(path: pathlib.Path) -> Tuple[Optional[dict], str]:
    """(the file's data, or None if there is no file; problem)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError) as exc:
        return None, f"cannot read {path.name}: {exc}"
    if not isinstance(data, dict):
        return None, f"{path.name}: must be a table"
    for section in _SECTIONS:
        if not isinstance(data.get(section, {}), dict):
            return None, f"{path.name}: '{section}' must be a table"
    return data, ""


def read_overrides(path=OVERRIDES) -> Tuple[Dict[int, Tuple[str, str]], str]:
    """({loco id: (type, changed by)}, problem). No file means no changes; a damaged file means no
    changes and a problem to show."""
    path = pathlib.Path(path)
    data, problem = _read_raw(path)
    if data is None:
        return {}, problem
    out: Dict[int, Tuple[str, str]] = {}
    for key, value in data.get("types", {}).items():
        try:
            kind = value.get("type") if isinstance(value, dict) else value
            out[int(key)] = (_check_type(kind), str(value.get("by", "")) if isinstance(value, dict) else "")
        except (TypeError, ValueError) as exc:
            return {}, f"{path.name}: loco {key}: {exc}"
    return out, ""


@dataclass(frozen=True)
class PriorityOverrides:
    """Priorities an admin changed: per type, and per loco. Each value is (priority, changed by)."""
    types: Dict[str, Tuple[int, str]] = field(default_factory=dict)
    locos: Dict[int, Tuple[int, str]] = field(default_factory=dict)


def read_priorities(path=OVERRIDES) -> Tuple[PriorityOverrides, str]:
    """(the priorities an admin changed, problem). No file: none; a damaged file: none, and a problem."""
    path = pathlib.Path(path)
    data, problem = _read_raw(path)
    if data is None:
        return PriorityOverrides(), problem
    types: Dict[str, Tuple[int, str]] = {}
    locos: Dict[int, Tuple[int, str]] = {}
    try:
        for key, value in data.get("type_priority", {}).items():
            if key not in TYPES:
                raise ValueError(f"type_priority: {key!r} is not a type")
            if not isinstance(value, dict):
                raise ValueError(f"type_priority {key}: must be a table")
            types[key] = (_check_priority(value.get("priority")), str(value.get("by", "")))
        for key, value in data.get("loco_priority", {}).items():
            if not isinstance(value, dict):
                raise ValueError(f"loco_priority {key}: must be a table")
            locos[int(key)] = (_check_priority(value.get("priority")), str(value.get("by", "")))
    except (TypeError, ValueError) as exc:
        return PriorityOverrides(), f"{path.name}: {exc}"
    return PriorityOverrides(types, locos), ""


def type_priorities(path=OVERRIDES) -> Dict[str, int]:
    """Each type's priority in force: the admin's change, else the default (TYPES)."""
    changed, _ = read_priorities(path)
    return {kind: changed.types.get(kind, (default, ""))[0] for kind, default in TYPES.items()}


def _write_json_atomic(path: pathlib.Path, data) -> None:
    """A whole new file replaces the old one, so a reader never sees half a file. Raises OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def append_audit(record: Dict[str, object], path=AUDIT) -> None:
    """Add one line to the admin audit log (JSON lines; never rewritten). Raises OSError."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def set_type(loco: int, kind: str, by: str, roster_path=ROSTER, overrides_path=OVERRIDES,
             audit_path=AUDIT, clock: Callable[[], float] = time.time) -> Tuple[bool, str]:
    """Change a loco's train type (admin only: the caller checks admin mode). Saved in
    roster_overrides.json and logged to admin_audit.jsonl with who, when, before and after. Setting
    it back to roster.toml's type removes the change. (ok, message)."""
    by = str(by).strip()[:80]
    if not by:
        return False, "who made the change is required"
    try:
        kind = _check_type(kind)
    except ValueError as exc:
        return False, str(exc)
    roster, problem = load_roster(roster_path, overrides_path)
    if problem:
        return False, f"not changed: {problem}"
    entry = roster.get(int(loco))
    if entry is None:
        return False, f"{loco} is not in {pathlib.Path(roster_path).name}"
    before = entry.type
    if kind == before:
        return True, f"{loco} is already {type_name(kind)}: nothing changed"
    value = None if kind == entry.roster_type else {"type": kind, "by": by}
    ok, problem = _change(pathlib.Path(overrides_path), "types", str(entry.id), value,
                          {"what": "roster type", "loco": entry.id, "before": before, "after": kind},
                          by, audit_path, clock)
    if not ok:
        return False, problem
    return True, f"{entry.id} is now {type_name(kind)} (was {type_name(before)})"


def _change(path: pathlib.Path, section: str, key: str, value: Optional[dict], record: Dict[str, object],
            by: str, audit_path, clock: Callable[[], float]) -> Tuple[bool, str]:
    """Set (``value``) or remove (None) one entry of roster_overrides.json, keeping every other entry
    exactly as saved (its "when" included), with an atomic write; then log ``record`` to the audit log
    with who and when. If the audit line cannot be written, the change is undone. (ok, problem)."""
    try:
        old_text: Optional[str] = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        old_text = None
    except OSError as exc:
        return False, f"not changed: cannot read {path.name}: {exc}"
    data, problem = _read_raw(path)
    if problem:
        return False, f"not changed: {problem}"
    data = dict(data or {})
    entries = dict(data.get(section, {}))
    now = clock()
    stamp = dt.datetime.fromtimestamp(now).isoformat(timespec="seconds")
    if value is None:
        entries.pop(key, None)
    else:
        entries[key] = dict(value, when=stamp)
    data[section] = entries
    try:
        _write_json_atomic(path, data)
    except OSError as exc:
        return False, f"not changed: cannot write {path.name}: {exc}"
    try:
        append_audit(dict(record, ts=now, when=stamp, by=by), audit_path)
    except OSError as exc:              # every admin edit is logged: undo the change if it cannot be
        try:
            if old_text is None:
                path.unlink()
            else:
                _write_json_atomic(path, json.loads(old_text))
        except (OSError, ValueError):
            pass
        return False, f"not changed: cannot write the audit log: {exc}"
    return True, ""


NEXT_DECISION = ("It applies to the next right-of-way decision; a meet already being resolved keeps its "
                 "decision until both trains are clear, and no turnout is thrown because of it.")


def _who(by) -> str:
    return str(by).strip()[:80]


def set_type_priority(kind: str, rank: Optional[int], by: str, roster_path=ROSTER, overrides_path=OVERRIDES,
                      audit_path=AUDIT, clock: Callable[[], float] = time.time) -> Tuple[bool, str]:
    """Give a train type another priority (admin only: the caller checks admin mode). ``rank`` None,
    or the type's default, removes the change. Saved in roster_overrides.json and logged with who,
    when, before and after. (ok, message)."""
    by = _who(by)
    if not by:
        return False, "who made the change is required"
    if kind not in TYPES:
        return False, f"{kind!r} is not a type ({', '.join(TYPES)})"
    try:
        if rank is not None:
            _check_priority(rank)
    except ValueError as exc:
        return False, str(exc)
    _, problem = load_roster(roster_path, overrides_path)
    if problem:
        return False, f"not changed: {problem}"
    before = type_priorities(overrides_path)[kind]
    after = TYPES[kind] if rank is None else rank
    if after == before:
        return True, f"{type_name(kind)} already has priority {priority_text(after)}: nothing changed"
    value = None if after == TYPES[kind] else {"priority": after, "by": by}
    ok, problem = _change(pathlib.Path(overrides_path), "type_priority", kind, value,
                          {"what": "type priority", "type": kind, "before": before, "after": after},
                          by, audit_path, clock)
    if not ok:
        return False, problem
    return True, (f"{type_name(kind)} now has priority {priority_text(after)} (was {priority_text(before)}). "
                  + NEXT_DECISION)


def set_loco_priority(loco: int, rank: Optional[int], by: str, roster_path=ROSTER, overrides_path=OVERRIDES,
                      audit_path=AUDIT, clock: Callable[[], float] = time.time) -> Tuple[bool, str]:
    """Give one loco its own priority, or (``rank`` None) take it away so the loco follows its type
    again (admin only: the caller checks admin mode). Saved in roster_overrides.json and logged with
    who, when, before and after (the priority in force, and the loco's own priority). (ok, message)."""
    by = _who(by)
    if not by:
        return False, "who made the change is required"
    try:
        if rank is not None:
            _check_priority(rank)
    except ValueError as exc:
        return False, str(exc)
    roster, problem = load_roster(roster_path, overrides_path)
    if problem:
        return False, f"not changed: {problem}"
    entry = roster.get(int(loco))
    if entry is None:
        return False, f"{loco} is not in {pathlib.Path(roster_path).name}"
    if rank == entry.loco_priority:
        return True, f"{entry.id} already has {'that priority' if rank is not None else 'no priority of its own'}: " \
                     "nothing changed"
    before = priority(entry)
    after_entry = replace(entry, loco_priority=rank)
    after = priority(after_entry)
    value = None if rank is None else {"priority": rank, "by": by}
    ok, problem = _change(pathlib.Path(overrides_path), "loco_priority", str(entry.id), value,
                          {"what": "loco priority", "loco": entry.id, "before": before, "after": after,
                           "own_before": entry.loco_priority, "own_after": rank,
                           # before/after: the rank off a delivery; the texts also give a beer train's rank on one
                           "shown_before": rank_text(entry), "shown_after": rank_text(after_entry)},
                          by, audit_path, clock)
    if not ok:
        return False, problem
    how = "its own priority" if rank is not None else f"its type's priority again ({type_name(entry.type)})"
    return True, (f"{entry.id} now has priority {rank_text(after_entry)}, {how} (was {rank_text(entry)}). "
                  + NEXT_DECISION)


@dataclass
class Automation:
    name: str
    route: int
    since: float
    until: float


@dataclass
class LocoSeen:
    cab: int
    state: Optional[ld.LocoState] = None
    ts: Optional[float] = None
    commanded_by: str = ""
    commanded_ts: Optional[float] = None
    automation: Optional[Automation] = None
    block: Optional[str] = None
    previous_block: Optional[str] = None


@dataclass
class Location:
    block: Optional[str]
    how: str              # "RFID tag", "assumed: only active loco, one block occupied", "unknown: ..."
    heading_from: Optional[str] = None   # the block it came from, which fixes the direction of travel


def load_roster(path=ROSTER, overrides=OVERRIDES) -> Tuple[Dict[int, RosterLoco], str]:
    """(roster by loco id, problem). A missing file is an empty roster. Train types an admin changed
    (``overrides``, roster_overrides.json; None = ignore) win over the types in the file; a damaged
    overrides file keeps the file's types and is reported as a problem."""
    path = pathlib.Path(path)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}, ""
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, f"cannot read {path.name}: {exc}"
    out: Dict[int, RosterLoco] = {}
    for i, raw in enumerate(data.get("locos", [])):
        try:
            ident = int(raw["id"])
            if not 1 <= ident <= 10239:
                raise ValueError("DCC address out of range")
            picture = raw.get("picture")
            pic = (path.parent / picture) if picture else None
            colour = str(raw.get("colour", ""))
            if colour and not re.fullmatch(r"#[0-9A-Fa-f]{6}", colour):
                raise ValueError(f"colour {colour!r} is not #RRGGBB")
            mute = raw.get("mute")
            if mute is not None and (isinstance(mute, bool) or not isinstance(mute, int) or not 0 <= mute <= 68):
                raise ValueError(f"mute must be a function number 0-68, not {mute!r}")
            kind = _check_type(raw.get("type"))
            out[ident] = RosterLoco(ident, str(raw.get("name", "")), str(raw.get("model", "")),
                                    str(raw.get("road", "")), pic, str(raw.get("tag", "")).upper(), colour, mute,
                                    kind, _history(raw.get("history")), kind,
                                    picture_note=str(raw.get("picture_note", "")))
        except (KeyError, TypeError, ValueError) as exc:
            return out, f"{path.name} locos[{i}]: {exc}"
    if overrides is None:
        return out, ""
    changed, problem = read_overrides(overrides)
    for ident, (kind, by) in changed.items():
        if ident in out:
            out[ident] = replace(out[ident], type=kind, type_changed_by=by or "an admin")
    ranks, rank_problem = read_priorities(overrides)
    for ident, entry in out.items():
        type_rank = ranks.types.get(entry.type)
        own = ranks.locos.get(ident)
        off_rank = ranks.types.get(OFF_ASSIGNMENT_TYPE.get(entry.type, ""))
        out[ident] = replace(entry, type_priority=type_rank[0] if type_rank else None,
                             off_assignment_priority=off_rank[0] if off_rank else None,
                             type_priority_changed_by=(type_rank[1] or "an admin") if type_rank else "",
                             loco_priority=own[0] if own else None,
                             priority_changed_by=(own[1] or "an admin") if own else "")
    return out, problem or rank_problem


class LocoBook:
    """Every loco the CSB1 has reported or been told about."""

    def __init__(self, sketch: pathlib.Path = lsc.SKETCH) -> None:
        self.locos: Dict[int, LocoSeen] = {}
        self._routes = {ident: (title, int(train)) for kind, ident, title, train in lsc.sketch_entries(sketch)
                        if kind == "ROUTE" and train}
        lap_ms, _ = lsc.read_lap_settings(sketch)
        self._run_s = (lap_ms / 1000 if lap_ms else 60.0) + AUTOMATION_MARGIN_S

    def _get(self, cab: int) -> LocoSeen:
        return self.locos.setdefault(cab, LocoSeen(cab))

    def update(self, link: str, direction: str, line: str, ts: float, prog: str = "") -> None:
        if link != "csb1":
            return
        line = line.strip()
        if direction == "rx":
            state = ld.parse_loco(line)
            if state is not None:
                seen = self._get(state.cab)
                seen.state, seen.ts = state, ts
                return
            if line.startswith("<iDCC-EX"):                # restart: every automation ended
                for seen in self.locos.values():
                    seen.automation = None
            elif line in ("<p0>", "<p0 MAIN>"):
                for seen in self.locos.values():
                    seen.automation = None
            return
        if direction != "tx":
            return
        throttle = _THROTTLE_RE.match(line)
        if throttle:
            seen = self._get(int(throttle.group(1)))
            seen.commanded_by, seen.commanded_ts = prog or "a program", ts
            return
        start = _START_RE.match(line)
        if start and int(start.group(1)) in self._routes:
            title, cab = self._routes[int(start.group(1))]
            self._get(cab).automation = Automation(title, int(start.group(1)), ts, ts + self._run_s)
            return
        if line in ("</ KILL ALL>", "<!>"):
            for seen in self.locos.values():
                seen.automation = None

    def active(self, now: float) -> List[LocoSeen]:
        """Locos reported or commanded within ACTIVE_S, or with an automation running, newest first."""
        out = []
        for seen in self.locos.values():
            last = max(t for t in (seen.ts, seen.commanded_ts, seen.automation.since if seen.automation else None,
                                   -1.0) if t is not None)
            if now - last <= ACTIVE_S or self.automation(seen, now) is not None:
                out.append((last, seen))
        return [seen for _, seen in sorted(out, key=lambda p: -p[0])]

    @staticmethod
    def automation(seen: LocoSeen, now: float) -> Optional[Automation]:
        auto = seen.automation
        return auto if auto is not None and now <= auto.until else None


def control(seen: LocoSeen, now: float, holders: Sequence[str] = ()) -> Tuple[str, str]:
    """(level, text): who has the loco now."""
    auto = LocoBook.automation(seen, now)
    if auto is not None:
        return AUTOMATION, f"automation (EX-RAIL route {auto.route})"
    who = seen.commanded_by
    if who == "usbmon":                 # a program that opened the port itself
        names = ", ".join(holders)
        who = f"another program ({names})" if names else "another program"
    if who:
        return MANUAL, f"manual: {who}"
    return UNKNOWN_CONTROL, "unknown (not commanded since KITT LINK started)"


def locate(seen: LocoSeen, roster: Dict[int, RosterLoco], layout: Optional[lay.LayoutState],
           active: Sequence[LocoSeen]) -> Location:
    """Where the loco is. Updates seen.block / seen.previous_block when it moves."""
    if layout is None:
        return Location(None, "unknown: no layout loaded")
    names = {str(seen.cab)}
    entry = roster.get(seen.cab)
    if entry is not None:
        names |= {entry.name} - {""}
        if entry.tag:
            names.add(layout.diagram.tags.get(entry.tag, ""))
    tagged = [b for b, s in layout.blocks.items() if s.train and s.train in names and s.occupied]
    occupied = [b for b in layout.diagram.blocks if layout.block_state(b) == lay.OCCUPIED]
    if len(tagged) == 1:
        block, how = tagged[0], "RFID tag"
    elif len(active) == 1 and len(occupied) == 1:
        block, how = occupied[0], "assumed: the only active loco, and the only occupied block"
    else:
        return Location(None, "unknown: no RFID tag read for it, and no single occupied block")
    if block != seen.block:
        seen.previous_block, seen.block = seen.block, block
    return Location(block, how, seen.previous_block)


def _occupancy(layout: lay.LayoutState) -> Dict[str, str]:
    return {name: {lay.OCCUPIED: sig.OCCUPIED, lay.FREE: sig.CLEAR}.get(layout.block_state(name), sig.UNKNOWN)
            for name in layout.diagram.blocks}


def _turnouts(layout: lay.LayoutState) -> Dict[str, Optional[str]]:
    return {name: None if seen is None else sig.DIVERGING if seen.thrown else sig.STRAIGHT
            for name, seen in layout.turnouts.items()}


def _reached(track: sig.Track, block: str, end: str, turnouts) -> Tuple[set, bool]:
    found: set = set()
    blocked = sig._walk(track, sig.Port(block, end), turnouts, found, set())
    return found, blocked


def path_ahead(layout: lay.LayoutState, block: str, leaving: str) -> List[Tuple[str, str]]:
    """Blocks ahead of a train leaving ``block`` by its ``leaving`` end ("A"/"B"), as (block, CLEAR /
    NOT_CLEAR) up to and including the first block that is not clear, or (reason, END) where the
    track ends, a turnout is set against the train or its position is unknown."""
    track = layout.diagram.signals
    if track is None:
        return [("no track connections in block_signals.toml", END)]
    turnouts, occupancy = _turnouts(layout), _occupancy(layout)
    out: List[Tuple[str, str]] = []
    current, end, seen = block, leaving, {block}
    while True:
        found, blocked = _reached(track, current, end, turnouts)
        if blocked:
            out.append(("a turnout ahead is not set for this way", END))
            return out
        if not found:
            out.append(("end of track", END))
            return out
        if len(found) > 1:
            out.append(("a turnout ahead is in an unknown position", END))
            return out
        nxt = found.pop()
        if nxt in seen:            # round the loop and back
            return out
        if occupancy.get(nxt) != sig.CLEAR:
            out.append((nxt, NOT_CLEAR))
            return out
        out.append((nxt, CLEAR))
        entered = next((e for e in sig.BLOCK_ENDS if current in _reached(track, nxt, e, turnouts)[0]), None)
        if entered is None:
            return out
        seen.add(nxt)
        current, end = nxt, "B" if entered == "A" else "A"


def paths(layout: lay.LayoutState, location: Location) -> Dict[str, List[Tuple[str, str]]]:
    """The path ahead for each way the loco may be heading: one way when it is known which block it
    came from, else both ends ("A" and "B")."""
    track = layout.diagram.signals
    if location.block is None or track is None:
        return {}
    if location.heading_from is not None:
        for end in sig.BLOCK_ENDS:
            if location.heading_from in _reached(track, location.block, end, _turnouts(layout))[0]:
                leaving = "B" if end == "A" else "A"
                return {leaving: path_ahead(layout, location.block, leaving)}
    return {end: path_ahead(layout, location.block, end) for end in sig.BLOCK_ENDS
            if sig.Port(location.block, end) in track.peers}


def reported_turnouts(layout: lay.LayoutState) -> Dict[str, Optional[str]]:
    """Turnout positions as reported by the CSB1; one only assumed (no servos yet) counts as unknown."""
    return {name: None if seen is None or seen.assumed else sig.DIVERGING if seen.thrown else sig.STRAIGHT
            for name, seen in layout.turnouts.items()}


def next_block(layout: lay.LayoutState, location: Location) -> Optional[str]:
    """The block a train enters next, for the plan's "next block ahead" colour, but only when nothing is
    guessed: the train was placed by its RFID tag, the block it came from (its direction of travel) is
    known, and the way into the next block does not depend on a turnout that is unknown or only assumed.
    None otherwise, and when the next block is already occupied (it is drawn as occupied)."""
    track = layout.diagram.signals
    if (track is None or location.block is None or location.how != "RFID tag"
            or location.heading_from is None):
        return None
    turnouts = reported_turnouts(layout)
    leaving = None
    for end in sig.BLOCK_ENDS:
        if location.heading_from in _reached(track, location.block, end, turnouts)[0]:
            leaving = "B" if end == "A" else "A"
            break
    if leaving is None:
        return None
    found, blocked = _reached(track, location.block, leaving, turnouts)
    if blocked or len(found) != 1:
        return None
    nxt = found.pop()
    return None if nxt == location.block or layout.block_state(nxt) == lay.OCCUPIED else nxt


RIGHT, LEFT = "right", "left"


def facing(seen: LocoSeen, location: Location) -> str:
    """Which way the loco's nose points on the map. The rule (owner, 2026-12-10): forward and
    counter-clockwise round the oval faces left, reverse counter-clockwise faces right, and the
    mirror for clockwise. That needs the way the loco travels round the oval and which end of it
    leads, and neither can be checked on the test track yet, so every loco faces right for now."""
    return RIGHT


def speed_text(seen: LocoSeen) -> Tuple[str, str]:
    """(speed, direction) for the table."""
    if seen.state is None:
        return "not reported", "—"
    if seen.state.estop:
        speed = "E-STOP"
    elif seen.state.speed_step == 0:
        speed = "stopped"
    else:
        speed = f"{seen.state.speed_step}/126"
    return speed, "FWD" if seen.state.forward else "REV"
