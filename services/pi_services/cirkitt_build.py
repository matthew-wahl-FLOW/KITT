"""Cirkitt Designer's Build outputs (step 4 of docs/cirkitt-designer.md): everything needed to
build the wiring, made from the wiring files, never typed twice.

- wire list (CSV): one row per wire, both ends, net, colour, gauge, length, status;
- cut list (CSV): total wire to buy per gauge and colour, with a slack allowance;
- labels (SVG): one label per wire end, on a plain Letter sheet of 3 x 10 labels (2.625 x 1 in)
  with cut lines, for printing and cutting out (decision 9.6: a label printer's size later);
- BOM (CSV): the placed parts, by part, with references and datasheet, then the wire from the cut
  list;
- netlist (text): every net and the pins on it (KITT's own format; KiCad export comes later).

A fact that is not recorded is shown as "?" and named in the summary; nothing is guessed. Wires
still marked placeholder are included and flagged, because the lists are drafts until the wiring
is verified. Writes only into the folder it is given.

    python3 -m services.pi_services.cirkitt_build              # into build/cirkitt/ (not in git)
    python3 -m services.pi_services.cirkitt_build --out DIR --slack 0.2

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import pathlib
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_edit as ced
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls

DEFAULT_OUT = ls.REPO / "build" / "cirkitt"
DEFAULT_SLACK = 0.15          # 15% extra on every cut length, for routing and stripping
FEET_PER_M = 1 / 0.3048
# Plain Letter sheet: 3 columns x 10 rows of 2.625 x 1 in labels (the common 30-up layout).
SHEET_W_IN, SHEET_H_IN = 8.5, 11.0
LABEL_W_IN, LABEL_H_IN = 2.625, 1.0
COLUMNS, ROWS = 3, 10
LEFT_IN, TOP_IN, GAP_IN = 0.1875, 0.5, 0.125
FILES = ("wire-list.csv", "cut-list.csv", "labels.svg", "bom.csv", "netlist.txt")


@dataclass
class CutRow:
    awg: Optional[int]
    colour: str
    wires: int
    length_m: Optional[float]        # None when any wire in the group has no length
    missing_length: int
    with_slack_m: Optional[float]


def _end(wiring: cm.Wiring, ref: cm.PinRef) -> str:
    place = wiring.places[ref[0]]
    return f"{place.ref} {ref[1]}"


def _csv(rows: Sequence[Sequence[object]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerows(rows)
    return out.getvalue()


def _q(value: object) -> str:
    return "?" if value in (None, "") else str(value)


def wire_list(wiring: cm.Wiring) -> List[List[str]]:
    rows = [["wire", "from", "from part", "to", "to part", "net", "colour", "awg", "length_m", "length_ft",
             "status", "link", "notes"]]
    for w in wiring.wires:
        rows.append([w.id, _end(wiring, w.a), wiring.places[w.a[0]].title, _end(wiring, w.b),
                     wiring.places[w.b[0]].title, _q(w.net), _q(w.colour), _q(w.awg),
                     _q(f"{w.length_m:g}" if w.length_m else None),
                     _q(f"{w.length_m * FEET_PER_M:.1f}" if w.length_m else None),
                     w.status, f"{w.link[0]} -> {w.link[1]}" if w.link else "", " ".join(w.notes)])
    return rows


def cut_rows(wiring: cm.Wiring, slack: float = DEFAULT_SLACK) -> List[CutRow]:
    groups: Dict[Tuple[Optional[int], str], List[cm.Wire]] = {}
    for w in wiring.wires:
        groups.setdefault((w.awg, w.colour.strip().lower()), []).append(w)
    rows = []
    for (awg, colour), wires in sorted(groups.items(), key=lambda kv: (kv[0][0] is None, kv[0][0] or 0, kv[0][1])):
        missing = sum(1 for w in wires if not w.length_m)
        total = None if missing else sum(w.length_m for w in wires)
        rows.append(CutRow(awg, colour, len(wires), total, missing,
                           None if total is None else total * (1 + slack)))
    return rows


def cut_list(wiring: cm.Wiring, slack: float = DEFAULT_SLACK) -> List[List[str]]:
    rows = [["awg", "colour", "wires", "total_m", "to_buy_m", "to_buy_ft", "note"]]
    for r in cut_rows(wiring, slack):
        note = f"{r.missing_length} wire(s) without a length" if r.missing_length else ""
        if r.awg is None:
            note = (note + "; " if note else "") + "gauge not recorded"
        rows.append([_q(r.awg), _q(r.colour), str(r.wires), _q(f"{r.length_m:.2f}" if r.length_m is not None else None),
                     _q(f"{r.with_slack_m:.2f}" if r.with_slack_m is not None else None),
                     _q(f"{r.with_slack_m * FEET_PER_M:.1f}" if r.with_slack_m is not None else None), note])
    return rows


def bom(wiring: cm.Wiring, slack: float = DEFAULT_SLACK) -> List[List[str]]:
    rows = [["item", "quantity", "references", "part", "datasheet", "status"]]
    by_part: Dict[str, List[cm.Place]] = {}
    for place in wiring.places.values():
        by_part.setdefault(place.part, []).append(place)
    for part_id in sorted(by_part):
        places = sorted(by_part[part_id], key=lambda p: p.ref)
        part = wiring.parts[part_id]
        placeholders = sum(1 for p in places if p.status == ls.PLACEHOLDER)
        rows.append([part_id, str(len(places)), " ".join(p.ref for p in places), part.title, part.datasheet,
                     f"{placeholders} placeholder" if placeholders else ""])
    for r in cut_rows(wiring, slack):
        rows.append([f"wire {_q(r.awg)} AWG {_q(r.colour)}",
                     _q(f"{r.with_slack_m:.2f} m" if r.with_slack_m is not None else None), "", "hook-up wire", "",
                     "length not recorded" if r.with_slack_m is None else ""])
    return rows


def netlist(wiring: cm.Wiring) -> str:
    lines = [f"# KITT netlist from {', '.join(wiring.files) or 'no wiring files'} (Cirkitt Designer).",
             "# net: ref.pin (part pin number) ...", ""]
    for net in wiring.nets():
        pins = " ".join(f"{wiring.places[p].ref}.{pin}({wiring.pin((p, pin)).number})" for p, pin in net.pins)
        lines.append(f"{net.name}: {pins}")
    return "\n".join(lines) + "\n"


def label_texts(wiring: cm.Wiring) -> List[Tuple[str, str, str]]:
    """(wire id, this end, other end) for both ends of every wire: each label says where it is and
    where the other end goes."""
    out = []
    for w in wiring.wires:
        out.append((w.id, _end(wiring, w.a), _end(wiring, w.b)))
        out.append((w.id, _end(wiring, w.b), _end(wiring, w.a)))
    return out


def labels_svg(wiring: cm.Wiring) -> str:
    """Printable sheets of labels (one SVG with as many pages stacked as needed), 1 unit = 1/100 in."""
    texts = label_texts(wiring)
    per_sheet = COLUMNS * ROWS
    sheets = max(1, -(-len(texts) // per_sheet))
    w, h = SHEET_W_IN * 100, SHEET_H_IN * 100
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{SHEET_W_IN}in" height="{SHEET_H_IN * sheets}in" '
             f'viewBox="0 0 {w:g} {h * sheets:g}" font-family="D-DIN, DejaVu Sans, sans-serif">']
    for i, (wire, here, there) in enumerate(texts):
        sheet, slot = divmod(i, per_sheet)
        row, col = divmod(slot, COLUMNS)
        x = (LEFT_IN + col * (LABEL_W_IN + GAP_IN)) * 100
        y = sheet * h + (TOP_IN + row * LABEL_H_IN) * 100
        parts.append(f'<rect x="{x:g}" y="{y:g}" width="{LABEL_W_IN * 100:g}" height="{LABEL_H_IN * 100:g}" '
                     'fill="none" stroke="#9E9E9E" stroke-width="0.5" stroke-dasharray="4 3"/>')
        parts.append(f'<text x="{x + 8:g}" y="{y + 34:g}" font-size="26" font-weight="bold">{html.escape(wire)}</text>')
        parts.append(f'<text x="{x + 8:g}" y="{y + 60:g}" font-size="15">{html.escape(here)}</text>')
        parts.append(f'<text x="{x + 8:g}" y="{y + 84:g}" font-size="15">to {html.escape(there)}</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def summary(wiring: cm.Wiring) -> List[str]:
    placeholder = sum(1 for w in wiring.wires if w.status == ls.PLACEHOLDER)
    missing = {"gauge": sum(1 for w in wiring.wires if w.awg is None),
               "colour": sum(1 for w in wiring.wires if not w.colour),
               "length": sum(1 for w in wiring.wires if not w.length_m)}
    lines = [f"{len(wiring.wires)} wires, {len(wiring.places)} parts placed, {len(wiring.nets())} nets."]
    if placeholder:
        lines.append(f"DRAFT: {placeholder} of {len(wiring.wires)} wires are placeholders. Do not wire from these lists.")
    gaps = [f"{count} without a {name}" for name, count in missing.items() if count]
    if gaps:
        lines.append("Not recorded yet: " + ", ".join(gaps) + " (shown as ?).")
    unplaced = [d.title for d in wiring.system.devices.values() if d.id not in wiring.places]
    if unplaced:
        lines.append(f"{len(unplaced)} system devices are not in any wiring file yet, so not in the BOM.")
    return lines


def outputs(wiring: cm.Wiring, slack: float = DEFAULT_SLACK) -> Dict[str, str]:
    return {"wire-list.csv": _csv(wire_list(wiring)), "cut-list.csv": _csv(cut_list(wiring, slack)),
            "labels.svg": labels_svg(wiring), "bom.csv": _csv(bom(wiring, slack)), "netlist.txt": netlist(wiring)}


def write_outputs(wiring: cm.Wiring, folder: pathlib.Path, slack: float = DEFAULT_SLACK) -> List[pathlib.Path]:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in outputs(wiring, slack).items():
        path = folder / name
        ced.write_atomic(path, text)             # mkstemp + os.replace: never follows a planted .tmp symlink
        written.append(path)
    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--system", default=str(ls.DEFAULT_SYSTEM), help="the system file whose wiring to use")
    parser.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT, help="folder to write into")
    parser.add_argument("--slack", type=float, default=DEFAULT_SLACK, help="extra share on cut lengths (0.15 = 15%%)")
    args = parser.parse_args(argv)
    if not 0 <= args.slack <= 1:
        print("cirkitt_build: --slack must be between 0 and 1", file=sys.stderr)
        return 2
    try:
        wiring = cm.load_wiring(pathlib.Path(args.system))
    except cm.ModelError as exc:
        print(f"cirkitt_build: {exc}", file=sys.stderr)
        return 2
    for path in write_outputs(wiring, args.out, args.slack):
        print(f"wrote {path}")
    for line in summary(wiring):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
