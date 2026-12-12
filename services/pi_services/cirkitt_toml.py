"""A small TOML writer for Cirkitt's wiring files (tomllib only reads).

Writes the shapes Cirkitt's files use: top-level keys, then arrays of tables (``[[place]]``,
``[[wires]]``), with values that are text, whole numbers, decimals, true/false, lists of those, and
inline tables of those. Keys keep the order they were given, so a saved file diffs cleanly in git.
The comment block at the top of a file, and the comment lines just above the first ``[[name]]`` of
each array, can be kept; other comments are not (tomllib drops them).

Text only. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


class TomlWriteError(ValueError):
    """A value Cirkitt's writer does not handle."""


def _key(key: str) -> str:
    return key if _BARE_KEY.match(key) else _string(key)


def _string(text: str) -> str:
    out = ['"']
    for ch in text:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def value(item: Any) -> str:
    if isinstance(item, bool):
        return "true" if item else "false"
    if isinstance(item, int):
        return str(item)
    if isinstance(item, float):
        if math.isnan(item) or math.isinf(item):
            raise TomlWriteError("not a finite number")
        text = repr(item)
        return text if any(c in text for c in ".eE") else text + ".0"
    if isinstance(item, str):
        return _string(item)
    if isinstance(item, (list, tuple)):
        return "[" + ", ".join(value(v) for v in item) + "]"
    if isinstance(item, dict):
        return "{ " + ", ".join(f"{_key(k)} = {value(v)}" for k, v in item.items()) + " }" if item else "{}"
    raise TomlWriteError(f"cannot write {type(item).__name__}")


def dumps(data: Dict[str, Any], header: str = "", sections: Dict[str, str] = None) -> str:
    """``data``: top-level keys (scalars and lists) and arrays of tables (lists of dicts).
    ``sections``: array name -> comment lines written above its first entry."""
    sections = sections or {}
    lines: List[str] = []
    if header:
        lines += header.rstrip("\n").split("\n") + [""]
    tables = {k: v for k, v in data.items() if isinstance(v, list) and v and all(isinstance(e, dict) for e in v)}
    for key, item in data.items():
        if key in tables:
            continue
        if isinstance(item, dict):
            raise TomlWriteError(f"top-level table [{key}] is not supported")
        lines.append(f"{_key(key)} = {value(item)}")
    for key, entries in tables.items():
        for n, entry in enumerate(entries):
            if n == 0 and sections.get(key):
                lines += [""] + sections[key].split("\n")
            lines += ["", f"[[{_key(key)}]]"]
            for k, v in entry.items():
                lines.append(f"{_key(k)} = {value(v)}")
    return "\n".join(lines).strip("\n") + "\n"


def leading_comments(text: str) -> str:
    """The comment block (and blank lines) at the very top of a file."""
    kept = []
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            kept.append(line)
        else:
            break
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept)


def section_comments(text: str) -> Dict[str, str]:
    """Array name -> the comment lines just above its first ``[[name]]`` (blank lines between are
    ignored), after the top-of-file block."""
    found: Dict[str, str] = {}
    pending: List[str] = []
    started = False
    for line in text.splitlines():
        stripped = line.strip()
        if not started:
            if stripped.startswith("#") or not stripped:
                continue
            started = True
        if stripped.startswith("#"):
            pending.append(line)
        elif stripped.startswith("[[") and stripped.endswith("]]"):
            name = stripped[2:-2].strip()
            if pending and name not in found:
                found[name] = "\n".join(pending)
            pending = []
        elif stripped:
            pending = []
    return found
