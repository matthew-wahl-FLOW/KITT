"""The text behind KITT LINK's roster views: the write-ups linked from a loco's road, model, owner and
built-as entries (kitt/locos/writeups.toml), the roster table's rows, and the small info card shown
when a train is clicked on the Monitor tab's plan. No GTK here, so all of it can be tested;
link_roster_view.py draws it.

- ``load_writeups()`` reads writeups.toml. A write-up whose status is "draft" is shown with the
  marker ``DRAFT_MARK`` ("Draft: for review") and what still needs checking.
- ``writeups_for()`` finds the write-ups a roster value links to: those whose ``matches`` it
  contains as a whole word (any capitals). "BCOL (now Canadian National)" links to both BC Rail and
  Canadian National.
- ``linked_fields()`` lists a loco's road, model, owner and built-as values with their write-ups.
- ``table_rows()`` gives the roster table (types in capitals, priorities as "1 (highest)").
- ``card_lines()`` gives the info card. The source (a web address) is listed only in admin mode,
  everywhere: the table never has it, the card and the history only with ``admin=True``.

Nothing here opens a device or sends anything. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import link_locos as llo

REPO = pathlib.Path(__file__).resolve().parents[2]
WRITEUPS = REPO / "kitt" / "locos" / "writeups.toml"
DRAFT_MARK = "Draft: for review"
STATUSES = ("draft", "reviewed")
KINDS = ("railway", "lessor", "locomotive")
_KEYS = ("key", "title", "kind", "matches", "status", "text", "check")
# The roster entries that link to write-ups, in the order the side panel lists them.
LINKED = (("Road", "road"), ("Model", "model"), ("Owner", "owner"), ("Built as", "built_as"))


@dataclass(frozen=True)
class Writeup:
    key: str
    title: str
    kind: str
    matches: Tuple[str, ...]
    status: str
    text: str
    check: str = ""

    @property
    def draft(self) -> bool:
        return self.status != "reviewed"


def load_writeups(path=WRITEUPS) -> Tuple[Dict[str, Writeup], str]:
    """({key: write-up} in file order, problem). A missing file is no write-ups and no problem."""
    path = pathlib.Path(path)
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return {}, ""
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, f"cannot read {path.name}: {exc}"
    out: Dict[str, Writeup] = {}
    for i, raw in enumerate(data.get("writeups", [])):
        try:
            if not isinstance(raw, dict):
                raise ValueError("must be a table")
            unknown = set(raw) - set(_KEYS)
            if unknown:
                raise ValueError(f"unknown keys: {', '.join(sorted(unknown))}")
            key = str(raw["key"]).strip()
            if not key or key in out:
                raise ValueError(f"key {key!r} is empty or used twice")
            matches = raw.get("matches")
            if not isinstance(matches, list) or not matches or not all(isinstance(m, str) and m.strip()
                                                                        for m in matches):
                raise ValueError("matches must be a list of words")
            kind = str(raw.get("kind", ""))
            if kind not in KINDS:
                raise ValueError(f"kind must be one of {', '.join(KINDS)}")
            status = str(raw.get("status", "draft"))
            if status not in STATUSES:
                raise ValueError(f"status must be one of {', '.join(STATUSES)}")
            text = " ".join(str(raw.get("text", "")).split())
            if not text:
                raise ValueError("text is empty")
            out[key] = Writeup(key, str(raw.get("title", key)), kind, tuple(m.strip() for m in matches), status,
                               text, " ".join(str(raw.get("check", "")).split()))
        except (KeyError, TypeError, ValueError) as exc:
            return out, f"{path.name} writeups[{i}]: {exc}"
    return out, ""


def _found_at(value: str, word: str) -> int:
    """Where ``word`` first appears in ``value`` as a whole word (any capitals), or -1."""
    m = re.search(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", value, re.IGNORECASE)
    return m.start() if m else -1


def writeups_for(writeups: Dict[str, Writeup], value: str) -> List[Writeup]:
    """The write-ups ``value`` links to, in the order they appear in it."""
    found = []
    for w in writeups.values():
        places = [p for p in (_found_at(value or "", m) for m in w.matches) if p >= 0]
        if places:
            found.append((min(places), w))
    return [w for _, w in sorted(found, key=lambda pair: pair[0])]


def field_values(entry: llo.RosterLoco) -> List[Tuple[str, str]]:
    """(label, value) of the loco's road, model, owner and built-as entries that are given."""
    h = entry.history
    values = {"road": entry.road, "model": entry.model,
              "owner": h.owner if h is not None else "", "built_as": h.built_as if h is not None else ""}
    return [(label, values[name]) for label, name in LINKED if values[name]]


def linked_fields(entry: llo.RosterLoco, writeups: Dict[str, Writeup]) -> List[Tuple[str, str, List[Writeup]]]:
    """(label, value, write-ups it links to) for the side panel."""
    return [(label, value, writeups_for(writeups, value)) for label, value in field_values(entry)]


def writeup_lines(w: Writeup) -> List[Tuple[str, str]]:
    """(style, text) lines for showing a write-up: "title", "draft", "text", "check"."""
    out = [("title", w.title)]
    if w.draft:
        out.append(("draft", DRAFT_MARK))
    out.append(("text", w.text))
    if w.draft and w.check:
        out.append(("check", f"To check: {w.check}"))
    return out


def table_rows(roster: Dict[int, llo.RosterLoco]) -> List[Tuple[int, str, str, str, str, str]]:
    """(id, name, model, road, TYPE, priority) per loco, by priority then id. No history and no
    source: those are in the side panel."""
    rows = []
    for entry in sorted(roster.values(), key=lambda e: (llo.priority(e), e.id)):
        kind = llo.type_name(entry.type)
        if entry.type_changed_by:
            kind += " *"
        rank = llo.priority_text(llo.priority(entry)) + (" *" if entry.loco_priority is not None else "")
        rows.append((entry.id, entry.name or str(entry.id), entry.model or "not known yet", entry.road or "",
                     kind, rank))
    return rows


TABLE_NOTE = "* changed in admin mode (type changed, or the loco's own priority)"


def card_lines(cab: int, entry: Optional[llo.RosterLoco], where: str, speed: str, admin: bool = False
               ) -> List[Tuple[str, str]]:
    """(label, value) lines for the info card of a train clicked on the plan: id, name, TYPE,
    priority, model, road, where it is and its speed. The source only in admin mode."""
    if entry is None:
        return [("ID", str(cab)), ("TYPE", llo.type_name("")), ("Priority", llo.priority_text(None)),
                ("Model", "not on the roster"), ("Where", where or "unknown"), ("Speed", speed or "not reported")]
    lines = [("ID", str(entry.id)), ("Name", entry.name or "—"), ("TYPE", llo.type_name(entry.type)),
             ("Priority", llo.priority_text(llo.priority(entry))), ("Model", entry.model or "not known yet"),
             ("Road", entry.road or "—"), ("Where", where or "unknown"), ("Speed", speed or "not reported")]
    if admin and entry.history is not None and entry.history.source:
        lines.append(("Source", entry.history.source))
    return lines


def priority_choices() -> List[Tuple[str, str]]:
    """(id, label) for a priority selector: '1 (highest)', '2', '3 (lowest)'."""
    return [(str(p), llo.priority_text(p)) for p in llo.PRIORITIES]


def type_choices() -> List[Tuple[str, str]]:
    """(type, label) for the type selector: the types in capitals, then NO TYPE."""
    return [(k, llo.type_name(k)) for k in llo.TYPES] + [("", llo.type_name(""))]


def rule_text(type_ranks: Dict[str, int]) -> str:
    """The right-of-way line under the table, with each type's priority in force."""
    parts = ", ".join(f"{llo.type_name(k)} {llo.priority_text(p)}"
                      for k, p in sorted(type_ranks.items(), key=lambda kv: (kv[1], list(llo.TYPES).index(kv[0]))))
    return (f"Right of way by type: {parts}; NO TYPE last. A loco may have its own priority instead. "
            "Two trains head-on: the lower priority waits in a bypass. Same direction: no overtaking.")


def missing_writeups(roster: Dict[int, llo.RosterLoco], writeups: Dict[str, Writeup],
                     fields: Sequence[str] = ("Road", "Model", "Owner")) -> List[Tuple[int, str, str]]:
    """(loco, label, value) for every road, model or owner entry with no write-up."""
    out = []
    for entry in roster.values():
        for label, value in field_values(entry):
            if label in fields and not writeups_for(writeups, value):
                out.append((entry.id, label, value))
    return out
