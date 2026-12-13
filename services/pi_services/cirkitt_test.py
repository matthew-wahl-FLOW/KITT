"""Cirkitt Designer's Test panel (docs/cirkitt-designer.md 5.4): PASSIVE commissioning.

A person does each step at the layout; KITT only watches what KITT LINK already hears (LIVE's
in-memory state) or takes a reading the person types. Nothing is sent to any board and no traffic is
added. Steps are made from the device inventory (``inventory.toml``: items that are ``installed`` or
``tested``), the wiring files and the layout's ``occupancy.toml``:

- a block detector: the block reads CLEAR with nothing on it; it changes to OCCUPIED after a loco or
  a resistor wheelset is put on it (and no other detector changes meanwhile); it goes back to CLEAR
  when it is lifted off (docs/commissioning.md);
- an RFID reader: a tag is read after a tagged loco passes it;
- each of the item's wires whose gauge and length are recorded: its resistance, typed from a meter,
  against gauge x length (open or far too high fails);
- otherwise a by-eye step the person answers yes or no, with a note.

Stage changes follow the owner's rules: ``installed`` -> ``tested`` once every step of the item has
passed in this session, with the steps' evidence; ``tested`` -> ``confirmed`` only with the OWNER's
name and the owner's own evidence: never from readings alone. Changes are never written into the
repository: they go into a test draft (copies of inventory.toml and occupancy.toml, edited as text
so every comment stays), each with a strict audit line (who, when, item, from, to, evidence: if the
line cannot be written, the change is not recorded), and are exported as a patch outside every git
working tree, like the editor's. A detector confirmed working is also marked commissioned in the
draft occupancy.toml, so the occupancy engine and the inventory agree once the patch is applied.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime
import difflib
import json
import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_edit as ed
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_wire as cw
from services.pi_services import kitt_inventory as ki
from services.pi_services import link_layout as lay
from services.pi_services import link_system as ls
from services.pi_services import occupancy as occ

WATCH_TIMEOUT_S = 30.0          # a watch step fails if what it waits for has not happened by then
CONTINUITY_FACTOR = 1.5          # a measured wire may be this many times its expected resistance ...
CONTACT_OHM = 0.2                # ... plus this much for meter leads and terminals
PASS, FAIL, WAITING, NOT_RUN = "PASS", "FAIL", "WAITING", "NOT RUN"
TESTABLE = ("installed", "tested")


class TestError(ValueError):
    """A stage change was refused; nothing was recorded."""


@dataclass(frozen=True)
class Step:
    id: str                     # "bd20_b1:occupied"
    item: str
    kind: str                   # "watch" | "typed" | "manual"
    title: str
    do: str                     # what the person does
    expect: str                 # what KITT must see (or what the reading must be)
    channel: str = ""           # watch steps: "occ:B1" or "tag"
    want: str = ""              # watch steps: "CLEAR", "OCCUPIED", "TAG"
    others: Tuple[str, ...] = ()   # other detector channels that must not change meanwhile
    expected_ohm: Optional[float] = None


@dataclass
class Outcome:
    result: str                 # PASS / FAIL
    when: str
    evidence: str


# -- steps ------------------------------------------------------------------------------------

def detector_channel(item: ki.Item) -> Optional[str]:
    for use in item.pins:
        if use.board == "mega" and use.firmware.startswith("detectors:"):
            return use.firmware.split(":", 1)[1]
    return None


def is_reader(item: ki.Item) -> bool:
    return any(use.role == "serial-rx" for use in item.pins) and "rfid" in (item.id + item.title).lower()


def steps_for(inv: ki.Inventory, wiring: Optional[cm.Wiring], detectors: Dict[str, str]) -> List[Step]:
    """``detectors``: Mega channel -> block name (from occupancy.toml)."""
    out: List[Step] = []
    channels = sorted({ch for item in inv.items if (ch := detector_channel(item))})
    for item in sorted(inv.items, key=lambda i: i.id):
        if item.stage not in TESTABLE:
            continue
        own: List[Step] = []
        channel = detector_channel(item)
        if channel:
            block = detectors.get(channel, f"the block on channel {channel}")
            others = tuple(f"occ:{c}" for c in channels if c != channel)
            key = f"occ:{channel}"
            own += [
                Step(f"{item.id}:clear", item.id, "watch", f"{block} reads CLEAR",
                     f"Make sure nothing is on {block} (check by eye).", f"{key} reports CLEAR.", key, "CLEAR"),
                Step(f"{item.id}:occupied", item.id, "watch", f"{block} reads OCCUPIED",
                     f"Press Start, then put one loco or a resistor wheelset on {block} only.",
                     f"{key} changes to OCCUPIED, and no other detector changes.", key, "OCCUPIED", others),
                Step(f"{item.id}:clear-again", item.id, "watch", f"{block} back to CLEAR",
                     f"Press Start, then lift it off {block}.", f"{key} changes back to CLEAR.", key, "CLEAR"),
            ]
        elif is_reader(item):
            own.append(Step(f"{item.id}:tag", item.id, "watch", "a tag is read",
                            f"Press Start, then pass a tagged loco slowly over {item.title}.",
                            "A TAG line arrives (KITT LINK cannot tell readers apart yet: one at a time).", "tag", "TAG"))
        if wiring is not None and item.place in wiring.places:
            for wire in wiring.wires:
                if item.place not in (wire.a[0], wire.b[0]):
                    continue
                if wire.awg is not None and wire.length_m is not None:
                    ohm = cw.ohm_per_m(wire.awg) * wire.length_m
                    own.append(Step(f"{item.id}:wire:{wire.id}", item.id, "typed", f"wire {wire.id} continuity",
                                    f"Power OFF. Meter wire {wire.id} end to end ({cm.describe_pin(wiring, wire.a)} to "
                                    f"{cm.describe_pin(wiring, wire.b)}) and type the reading in ohms.",
                                    f"About {ohm:.3f} ohm ({wire.awg} AWG x {wire.length_m:g} m); open or more than "
                                    f"{ohm * CONTINUITY_FACTOR + CONTACT_OHM:.2f} ohm fails.", expected_ohm=ohm))
        if not own:
            own.append(Step(f"{item.id}:by-eye", item.id, "manual", f"{item.title} works",
                            f"Check {item.title} against its wiring and that it does its job.",
                            "Answer yes or no, and say what you saw in the note."))
        out += own
    return out


def watch(step: Step, state, started: float, now: float) -> Tuple[str, str]:
    """(PASS / FAIL / WAITING, evidence) for a watch step started at ``started``, from KITT LINK's
    in-memory state only."""
    if step.channel == "tag":
        tag = state.last.tag
        if tag is not None and tag.ts >= started:
            return PASS, f"TAG {tag.value} read {tag.ts - started:.1f} s after Start"
    else:
        reading = state.sensors.reading(step.channel)
        for other in step.others:
            seen = state.sensors.reading(other)
            if seen is not None and seen.since >= started and seen.value == "OCCUPIED":
                return FAIL, f"{other} changed to OCCUPIED as well ({seen.since - started:.1f} s after Start)"
        if reading is not None and reading.value == step.want:
            if step.want == "CLEAR" and step.id.endswith(":clear") and reading.ts >= started:
                return PASS, f"{step.channel} CLEAR reported {reading.ts - started:.1f} s after Start"
            if reading.since >= started:
                return PASS, (f"{step.channel} changed to {step.want} {reading.since - started:.1f} s after Start "
                              f"({_clock(reading.since)})")
    if now - started > WATCH_TIMEOUT_S:
        heard = state.sensors.reading(step.channel) if step.channel != "tag" else state.last.tag
        last = f"last report: {heard.value}" if heard is not None else "nothing reported"
        return FAIL, f"not seen within {WATCH_TIMEOUT_S:.0f} s ({last})"
    return WAITING, ""


def check_reading(step: Step, measured_ohm: Optional[float]) -> Tuple[str, str]:
    """A typed continuity reading: PASS / FAIL with the evidence. ``None`` means open."""
    if measured_ohm is None:
        return FAIL, "open circuit"
    limit = (step.expected_ohm or 0.0) * CONTINUITY_FACTOR + CONTACT_OHM
    verdict = PASS if 0 <= measured_ohm <= limit else FAIL
    return verdict, f"measured {measured_ohm:g} ohm, expected about {step.expected_ohm:.3f} (limit {limit:.2f})"


def _clock(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def _now_text() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


# -- the test draft: stage changes as text edits, audit, patch -------------------------------

def _block(text: str, header: str, key: str, value: str) -> Tuple[int, int]:
    """(start, end) of the ``[[header]]`` table whose ``key = "value"`` line it holds."""
    pattern = re.compile(rf'^\[\[{re.escape(header)}\]\]\s*$', re.M)
    starts = [m.start() for m in pattern.finditer(text)] + [len(text)]
    for begin, end in zip(starts, starts[1:]):
        chunk = text[begin:end]
        body = chunk.find("\n") + 1                     # after this table's own [[header]] line
        nxt = re.search(r"^\[", chunk[body:], re.M) if body else None
        if nxt:
            end = begin + body + nxt.start()
            chunk = text[begin:end]
        if re.search(rf'^{re.escape(key)}\s*=\s*"{re.escape(value)}"\s*$', chunk, re.M):
            return begin, end
    raise TestError(f"no [[{header}]] with {key} = {value!r}")


def _set_line(chunk: str, key: str, rendered: str, after: str) -> str:
    """Replace ``key = ...`` (one line) in a table's text, or add it after the ``after`` key's line."""
    line = f"{key} = {rendered}"
    pattern = re.compile(rf"^{re.escape(key)}\s*=.*$", re.M)
    if pattern.search(chunk):
        return pattern.sub(lambda _m: line, chunk, count=1)
    anchor = re.search(rf"^{re.escape(after)}\s*=.*$", chunk, re.M)
    if anchor is None:
        raise TestError(f"cannot place {key} in the table")
    return chunk[:anchor.end()] + "\n" + line + chunk[anchor.end():]


def _toml_string(text: str) -> str:
    from services.pi_services import cirkitt_toml as ct
    return ct.value(text)


def set_stage(inventory_text: str, item: str, stage: str, date: str, evidence: str) -> str:
    begin, end = _block(inventory_text, "items", "id", item)
    chunk = inventory_text[begin:end]
    chunk = _set_line(chunk, "stage", _toml_string(stage), "kind")
    chunk = _set_line(chunk, "stage_date", _toml_string(date), "stage")
    chunk = _set_line(chunk, "evidence", _toml_string(evidence), "stage_date")
    new = inventory_text[:begin] + chunk + inventory_text[end:]
    inv = ki.parse(tomllib.loads(new))                 # must still read, and say what was meant
    got = inv.item(item)
    if got is None or got.stage != stage:
        raise TestError(f"the edited inventory does not show {item} as {stage}")
    return new


def set_commissioned(occupancy_text: str, sensor: str, date: str) -> str:
    begin, end = _block(occupancy_text, "detectors", "sensor", sensor)
    chunk = occupancy_text[begin:end]
    chunk = _set_line(chunk, "commissioned", "true", "sensor")
    chunk = _set_line(chunk, "date", _toml_string(date), "commissioned")
    new = occupancy_text[:begin] + chunk + occupancy_text[end:]
    tomllib.loads(new)
    return new


@dataclass
class TestDraft:
    inventory_path: pathlib.Path
    occupancy_path: pathlib.Path
    inventory_text: str                  # the draft (starts as the repository file)
    occupancy_text: str
    inventory_base: str = ""
    occupancy_base: str = ""
    changes: List[Dict[str, str]] = field(default_factory=list)

    def inventory(self) -> ki.Inventory:
        return ki.parse(tomllib.loads(self.inventory_text))

    def change_stage(self, item: str, to: str, evidence: str, who: str, audit: pathlib.Path,
                     owner: str = "", step_results: Optional[Dict[str, Outcome]] = None,
                     steps: Sequence[Step] = (), sensor: str = "") -> Dict[str, str]:
        """installed -> tested (every step passed), or tested -> confirmed (the owner's name and evidence).
        The audit line is written first; if it cannot be, nothing changes."""
        inv = self.inventory()
        current = inv.item(item)
        if current is None:
            raise TestError(f"{item} is not in the inventory")
        evidence = evidence.strip()
        if to == "tested":
            if current.stage != "installed":
                raise TestError(f"{item} is {current.stage}: only an installed item becomes tested")
            mine = [s for s in steps if s.item == item]
            if not mine:
                raise TestError(f"{item} has no steps")
            missing = [s.title for s in mine if (step_results or {}).get(s.id) is None
                       or step_results[s.id].result != PASS]
            if missing:
                raise TestError("every step must pass first; not yet: " + ", ".join(missing))
            evidence = evidence or "; ".join(f"{s.title}: {step_results[s.id].evidence}" for s in mine)
        elif to == "confirmed":
            if current.stage != "tested":
                raise TestError(f"{item} is {current.stage}: only a tested item can be confirmed working")
            if not owner.strip() or not evidence:
                raise TestError("confirmed working needs the owner's name and the owner's own evidence")
            evidence = f"{evidence} (confirmed by {owner.strip()})"
        else:
            raise TestError("the Test panel moves an item to tested or confirmed only")
        date = datetime.date.today().isoformat()
        new_inventory = set_stage(self.inventory_text, item, to, date, evidence)
        new_occupancy = self.occupancy_text
        if to == "confirmed" and sensor:
            new_occupancy = set_commissioned(self.occupancy_text, sensor, date)
        line = {"when": _now_text(), "who": who, "item": item, "from": current.stage, "to": to,
                "evidence": evidence, "owner": owner.strip(), "commissioned": sensor if new_occupancy != self.occupancy_text else ""}
        try:
            audit.parent.mkdir(parents=True, exist_ok=True)
            with open(audit, "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        except OSError as exc:
            raise TestError(f"the audit line could not be written ({exc}): nothing was recorded") from exc
        self.inventory_text, self.occupancy_text = new_inventory, new_occupancy
        self.changes.append(line)
        return line

    def diff(self) -> str:
        out = []
        for path, base, new in ((self.inventory_path, self.inventory_base, self.inventory_text),
                                (self.occupancy_path, self.occupancy_base, self.occupancy_text)):
            if base != new:
                rel = ed._rel(path)
                out += difflib.unified_diff(base.splitlines(True), new.splitlines(True),
                                            fromfile=f"a/{rel}", tofile=f"b/{rel}")
        return "".join(out)

    def export_patch(self, path: pathlib.Path) -> pathlib.Path:
        target = ed.check_patch_path(path)            # outside every git working tree, .patch or .diff
        ed._write(target, self.diff())
        return target

    def save(self, folder: pathlib.Path) -> pathlib.Path:
        folder.mkdir(parents=True, exist_ok=True)
        ed._write(folder / "inventory.toml", self.inventory_text)
        ed._write(folder / "occupancy.toml", self.occupancy_text)
        ed._write(folder / "test.json", json.dumps({"changes": self.changes, "inventory_base": ed._digest(self.inventory_base),
                                                    "occupancy_base": ed._digest(self.occupancy_base)}, indent=2) + "\n")
        return folder


def start_draft(inventory_path: pathlib.Path = ki.DEFAULT_INVENTORY,
                layout: pathlib.Path = lay.DEFAULT_LAYOUT) -> TestDraft:
    occupancy_path = pathlib.Path(layout) / occ.CONFIG_FILE
    inv_text = pathlib.Path(inventory_path).read_text()
    occ_text = occupancy_path.read_text()
    return TestDraft(pathlib.Path(inventory_path), occupancy_path, inv_text, occ_text, inv_text, occ_text)


def detector_blocks(layout: pathlib.Path = lay.DEFAULT_LAYOUT) -> Dict[str, str]:
    """Mega channel -> block name, from the layout's occupancy.toml ({} if it cannot be read)."""
    try:
        config = occ.load_config(pathlib.Path(layout) / occ.CONFIG_FILE)
    except (occ.OccupancyConfigError, OSError):
        return {}
    return {d.sensor.split(":", 1)[1]: block for block, d in config.detectors.items() if d.sensor.startswith("mega:")}
