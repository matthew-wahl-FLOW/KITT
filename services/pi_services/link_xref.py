"""Where each sensor is used: a cross-reference index for KITT LINK's Sensors tab.

``build()`` reads the configuration and code files that name sensors and returns an ``Index``:

- ``Index.specs``: one ``SensorSpec`` per sensor, keyed like the Sensors tab rows (link_sensors):
  what it is, the board and pin it is wired to, the block or turnout it serves, and whether it is
  still a placeholder;
- ``Index.where_used(key)``: every reference to that sensor, as ``Ref`` lines in four groups:
  the wiring diagram (hardware/wiring/kitt-system.toml devices and connections), logic (the layout's
  block_signals.toml, map.toml, automation.toml, diagram.toml, occupancy.toml when it exists, and
  the IR foul check rule). occupancy.toml's own RFID readers and IR sensors (``rfid:<id>``,
  ``ir:<id>``) become sensors too (``occupancy_specs``), routes and EX-RAIL (kitt/routes/routes.toml, the flashed and the
  candidate myAutomation.ino), and firmware pin lines;
- ``Index.line_links(source, line)``: the sensor and turnout ids in one line of EX-RAIL code, so a
  code view can make them clickable;
- ``job_code(index, job_key)``: the EX-RAIL code behind a Schedule tab job, read-only.

New configuration files are added by naming them in ``LOGIC_FILES`` (layout folder): each line that
names a sensor's id, block or channel is listed for that sensor.

Text only: no GUI toolkit, no device, nothing is written. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import link_layout as lay
from services.pi_services import link_system as ls
from services.pi_services import link_lights as lights

REPO = pathlib.Path(__file__).resolve().parents[2]
FLASHED = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"
ROUTES = REPO / "kitt" / "routes" / "routes.toml"
RULES = (REPO / "services" / "pi_services" / "throttle_modes.py",)
FIRMWARE = REPO / "firmware"

WIRING, LOGIC, ROUTES_GROUP, FIRMWARE_GROUP = "wiring", "logic", "routes", "firmware"
CATEGORIES = (WIRING, LOGIC, ROUTES_GROUP, FIRMWARE_GROUP)
CATEGORY_TITLES = {WIRING: "Wiring diagram", LOGIC: "Logic", ROUTES_GROUP: "Routes and EX-RAIL",
                   FIRMWARE_GROUP: "Firmware pins"}
CATEGORY_SHORT = {WIRING: "wiring", LOGIC: "logic", ROUTES_GROUP: "routes and EX-RAIL", FIRMWARE_GROUP: "firmware"}

# Layout files scanned line by line for a sensor's tokens (its key, block, channel, turnout id).
# Add a new configuration file here; a missing file is skipped.
LOGIC_FILES = (
    ("block_signals.toml", "block signal controller: blocks, connections and lamp heads"),
    ("map.toml", "dispatch map: blocks and their detectors"),
    ("automation.toml", "speed zones for automated runs"),
    ("diagram.toml", "KITT LINK track diagram"),
    ("occupancy.toml", "occupancy logic"),
)

# Sensor groups for the Sensors tab, in display order.
GROUPS = (
    ("track", "Track power and current"),
    ("detector", "Block detectors"),
    ("rfid", "RFID readers"),
    ("turnout", "Turnout positions"),
    ("ir", "IR sensors"),
    ("exrail", "EX-RAIL sensors (flashed sketch)"),
    ("planned", "Lift, elevator, fridge and load cell"),
    ("lights", "Lights"),
    ("link", "Board links"),
    ("other", "Other"),
)
GROUP_TITLES = dict(GROUPS)

_COMMENT_RE = re.compile(r"//.*$")
_ALIAS_RE = re.compile(r"^\s*ALIAS\(\s*(\w+)\s*,\s*(-?\d+)\s*\)")
_ENTRY_RE = re.compile(r"^\s*(ROUTE|AUTOMATION|SEQUENCE)\((\d+)")
_DONE_RE = re.compile(r"^\s*DONE\b")
_SENDLOCO_RE = re.compile(r"\bSENDLOCO\(\s*\d+\s*,\s*(\d+)\s*\)")
_TURNOUT_CMD = ("CLOSE", "THROW", "TURNOUT", "VIRTUAL_TURNOUT", "SERVO_TURNOUT", "PIN_TURNOUT", "IFCLOSED",
                "IFTHROWN")
_SENSOR_CMD = ("AT", "AFTER", "ATTIMEOUT", "IF", "IFNOT", "ATGTE", "ATLT")
_NUMBER_ARG_RE = re.compile(r"\b(" + "|".join(_TURNOUT_CMD + _SENSOR_CMD) + r")\(\s*(\d+)")
_WORD_RE = re.compile(r"\b[A-Z][A-Z0-9_]*\b")
_PIN_RE = re.compile(r"^\s*(k\w*Pin)\s*=\s*(\d+)")
# Boards that connect to many things: only their links that name the sensor (live = key), or that join
# two devices of the sensor, are listed for it.
_RULE_RE = re.compile(r"IR foul sensor(?: to confirm|; only True)")    # where the IR foul check rule is stated
HUBS = ("csb1", "mega", "pi", "track_main", "track_prog")


NOT_FITTED = "nothing yet"    # the board of a sensor that is not fitted yet (a PLACEHOLDER)


@dataclass(frozen=True)
class SensorSpec:
    key: str                     # as the Sensors tab row: "occ:B1", "block:north_main", "turnout:T1", ...
    name: str
    group: str                   # a GROUPS key
    what: str                    # one line: what it is
    board: str                   # the board it is wired to, or NOT_FITTED
    pin: str                     # pin, VPIN or link, or "?"
    serves: str                  # the block or turnout it serves
    placeholder: bool
    tokens: Tuple[str, ...] = ()     # words that name it in configuration files


@dataclass(frozen=True)
class Ref:
    key: str
    category: str                # a CATEGORIES value
    source: str                  # repo-relative path
    line: int                    # 1-based
    text: str                    # the line itself, stripped
    note: str = ""               # what this file or line is
    tab: Optional[str] = None    # KITT LINK tab a Go button opens: "wiring", "schedule"; None: a file view
    target: str = ""             # wiring: device id; schedule: job key
    mode: str = ""               # wiring: "power" or "logic"


@dataclass(frozen=True)
class CodeSection:
    source: str                  # repo-relative path
    start: int                   # line number of lines[0]
    lines: Tuple[str, ...]
    title: str = ""


@dataclass(frozen=True)
class CodeView:
    title: str
    sections: Tuple[CodeSection, ...]
    note: str = ""               # why there is no code, or what the code is

    def text_lines(self) -> List[Tuple[str, str, int]]:
        """(text, source, line number) per line to show; headers and gaps have source ""."""
        out: List[Tuple[str, str, int]] = []
        for i, section in enumerate(self.sections):
            if i:
                out.append(("", "", 0))
            end = section.start + len(section.lines) - 1
            out.append((f"// {section.source}, lines {section.start}-{end}"
                        + (f": {section.title}" if section.title else ""), "", 0))
            for j, text in enumerate(section.lines):
                out.append((text, section.source, section.start + j))
        return out


@dataclass
class Index:
    specs: Dict[str, SensorSpec] = field(default_factory=dict)
    refs: List[Ref] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)
    # source -> {word: sensor key}: aliases in each sketch (SENSOR_X, T_X, BLOCK_X)
    words: Dict[str, Dict[str, str]] = field(default_factory=dict)
    # EX-RAIL turnout id -> sensor key, and sensor VPIN -> sensor key
    turnout_ids: Dict[int, str] = field(default_factory=dict)
    vpins: Dict[int, str] = field(default_factory=dict)
    texts: Dict[str, List[str]] = field(default_factory=dict)   # source -> its lines, as read
    flashed: str = ""            # repo-relative path of the flashed sketch
    routes: str = ""             # repo-relative path of routes.toml

    def where_used(self, key: str) -> List[Ref]:
        order = {c: i for i, c in enumerate(CATEGORIES)}
        seen = set()
        out = []
        for ref in self.refs:
            if ref.key != key or (ref.source, ref.line) in seen:
                continue
            seen.add((ref.source, ref.line))
            out.append(ref)
        return sorted(out, key=lambda r: (order.get(r.category, 99), r.source, r.line))

    def line_links(self, source: str, line: str) -> List[Tuple[int, int, str]]:
        """(start, end, sensor key) for each sensor or turnout id in a line of code. Comments are left plain."""
        code_end = len(line)
        comment = _COMMENT_RE.search(line)
        if comment is not None:
            code_end = comment.start()
        code = line[:code_end]
        out: List[Tuple[int, int, str]] = []
        words = self.words.get(source, {})
        for match in _WORD_RE.finditer(code):
            key = words.get(match.group(0))
            if key is not None and key in self.specs:
                out.append((match.start(), match.end(), key))
        if source in self.words:            # bare numbers only in EX-RAIL code
            for match in _NUMBER_ARG_RE.finditer(code):
                number = int(match.group(2))
                key = (self.turnout_ids if match.group(1) in _TURNOUT_CMD else self.vpins).get(number)
                if key is not None and key in self.specs:
                    out.append((match.start(2), match.end(2), key))
        return sorted(out)

    def line_text(self, source: str, line: int) -> str:
        lines = self.texts.get(source, [])
        return lines[line - 1] if 0 < line <= len(lines) else ""


def group_for(key: str) -> str:
    """The Sensors tab group of a sensor key."""
    if key in ("power", "prog") or key.startswith("current:"):
        return "track"
    if key.startswith(("occ:", "block:")):
        return "detector"
    if key == "rfid" or key.startswith("rfid:"):
        return "rfid"
    if key.startswith("turnout:") or key == "turnouts":
        return "turnout"
    if key == "device:ir" or key.startswith("ir:"):
        return "ir"
    if key.startswith("vpin:"):
        return "exrail"
    if key.startswith("device:"):
        return "planned"
    if key.startswith("light:"):
        return "lights"
    if key == "mega" or key.startswith("firmware:"):
        return "link"
    return "other"


# -- reading --------------------------------------------------------------------------------------

def _rel(path: pathlib.Path, repo: pathlib.Path) -> str:
    path = pathlib.Path(path)
    try:
        return str(path.resolve().relative_to(pathlib.Path(repo).resolve()))
    except ValueError:
        return str(path)


def _read(path: pathlib.Path, index: Index, repo: pathlib.Path, required: bool = False) -> List[str]:
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        if required:
            index.problems.append(f"{_rel(path, repo)} is not there")
        return []
    except (OSError, UnicodeDecodeError) as exc:
        index.problems.append(f"cannot read {_rel(path, repo)}: {exc}")
        return []
    index.texts[_rel(path, repo)] = lines
    return lines


def _toml_code(line: str) -> str:
    """A TOML line without its comment (a # outside quotes)."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return line[:i]
    return line


def _token_re(token: str) -> re.Pattern:
    return re.compile(r"(?<![\w:])" + re.escape(token) + r"(?![\w:])")


def _system_lines(lines: Sequence[str]) -> Tuple[Dict[str, int], List[Tuple[int, Dict[str, str]]]]:
    """Line numbers in kitt-system.toml: device id -> its ``id =`` line; [(``label =`` line, link fields)] per link."""
    devices: Dict[str, int] = {}
    links: List[Tuple[int, Dict[str, str]]] = []
    table, start, fields, at = "", 0, {}, {}

    def close() -> None:
        if table == "devices" and "id" in fields:
            devices[fields["id"]] = at.get("id", start)
        elif table == "links" and "from" in fields:
            links.append((at.get("label", start), dict(fields)))

    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if line.startswith("[["):
            close()
            table, start, fields, at = line.strip("[] "), number, {}, {}
            continue
        match = re.match(r'^(\w+)\s*=\s*"([^"]*)"', line)
        if match:
            fields[match.group(1)] = match.group(2)
            at[match.group(1)] = number
    close()
    return devices, links


def _entries(lines: Sequence[str]) -> List[Tuple[str, int, int, int]]:
    """(kind, id, first line, last line) per ROUTE, AUTOMATION and SEQUENCE in a sketch (1-based)."""
    out = []
    current = None
    for number, raw in enumerate(lines, 1):
        code = _COMMENT_RE.sub("", raw)
        match = _ENTRY_RE.match(code)
        if match:
            if current is not None:
                out.append((current[0], current[1], current[2], number - 1))
            current = (match.group(1), int(match.group(2)), number)
            continue
        if current is not None and _DONE_RE.match(code):
            out.append((current[0], current[1], current[2], number))
            current = None
    if current is not None:
        out.append((current[0], current[1], current[2], len(lines)))
    return out


def _sends(lines: Sequence[str], first: int, last: int) -> List[int]:
    """Sequences an entry starts with SENDLOCO."""
    body = "\n".join(_COMMENT_RE.sub("", l) for l in lines[first - 1:last])
    return [int(m.group(1)) for m in _SENDLOCO_RE.finditer(body)]


def _route_entries(lines: Sequence[str]) -> List[Tuple[str, int, int, int]]:
    """(kind, id, first line, last line) per [[routes]] table in routes.toml."""
    out = []
    start, fields = 0, {}

    def close(end: int) -> None:
        if start and "id" in fields:
            out.append((fields.get("kind", "ROUTE").upper(), int(fields["id"]), start, end))

    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if line.startswith("[["):
            close(number - 1)
            start, fields = (number if line == "[[routes]]" else 0), {}
            continue
        match = re.match(r'^(id|kind)\s*=\s*"?([\w]+)"?', line)
        if match and start:
            fields[match.group(1)] = match.group(2)
    close(len(lines))
    trimmed = []
    for kind, ident, first, last in out:
        while last > first and not lines[last - 1].strip():
            last -= 1
        trimmed.append((kind, ident, first, last))
    return trimmed


def _job_for_line(entries: Sequence[Tuple[str, int, int, int]], lines: Sequence[str], line: int) -> str:
    """The Schedule tab job a sketch line belongs to: the ROUTE or AUTOMATION around it, or the ROUTE that
    starts the SEQUENCE around it. "" outside every entry."""
    for kind, ident, first, last in entries:
        if first <= line <= last:
            if kind != "SEQUENCE":
                return f"exrail:{kind}:{ident}"
            for k2, i2, f2, l2 in entries:
                if k2 != "SEQUENCE" and ident in _sends(lines, f2, l2):
                    return f"exrail:{k2}:{i2}"
            return ""
    return ""


# -- building --------------------------------------------------------------------------------------

def _link_pin(system: Optional[ls.System], device: str) -> Tuple[str, str]:
    """(board, pin) from the logic link into a device: the other end's title and the link's label."""
    if system is None or device not in system.devices:
        return "?", "?"
    for link in system.links_of(device):
        if link.kind == "logic":
            other = link.src if link.dst == device else link.dst
            return system.devices[other].title, link.label
    return "?", "?"


def _device_for(system: Optional[ls.System], key: str) -> Optional[str]:
    if system is None:
        return None
    for device in system.devices.values():
        if device.live == key:
            return device.id
    if key.startswith("device:") and key[7:] in system.devices:
        return key[7:]
    # occupancy.toml's own sensors: drawn as the wiring diagram's one RFID reader and one IR sensors box
    for prefix, device in (("rfid:", "rfid"), ("ir:", "ir")):
        if key.startswith(prefix) and device in system.devices:
            return device
    return None


def build(diagram=None, system: Optional[ls.System] = None, layout_dir: pathlib.Path = lay.DEFAULT_LAYOUT,
          system_path: pathlib.Path = ls.DEFAULT_SYSTEM, flashed: pathlib.Path = FLASHED,
          routes: pathlib.Path = ROUTES, rules: Sequence[pathlib.Path] = RULES,
          firmware: pathlib.Path = FIRMWARE, repo: pathlib.Path = REPO) -> Index:
    """The index of every sensor and every place it is named. ``diagram``: a link_layout.Diagram (read
    from ``layout_dir`` when None); ``system``: the parsed kitt-system.toml (read when None)."""
    index = Index()
    layout_dir = pathlib.Path(layout_dir)
    if diagram is None:
        try:
            diagram = lay.load_layout(layout_dir)
        except (lay.LayoutError, OSError, ValueError) as exc:
            index.problems.append(f"layout not read: {exc}")
    if system is None:
        try:
            system = ls.load_system(system_path)
        except ls.SystemError_ as exc:
            index.problems.append(str(exc))

    def add(spec: SensorSpec) -> None:
        index.specs[spec.key] = spec

    # -- the sensors ------------------------------------------------------------------------------
    prog_track = "B"
    if diagram is not None and diagram.prog is not None:
        prog_track = diagram.prog.track
    add(SensorSpec("power", "Track power", "track", "what the CSB1 says about track power (<p…> replies)",
                   "EX-CSB1", "track outputs A and B", "every track", False))
    add(SensorSpec("current:A", "Main track current", "track", "track A current, reported once after power-on",
                   "EX-CSB1", "track A output", "main track (the oval)", False))
    add(SensorSpec(f"current:{prog_track}", "PROG track current", "track",
                   f"track {prog_track} current, reported once after power-on", "EX-CSB1",
                   f"track {prog_track} output", "programming track", False))
    if diagram is not None and diagram.prog is not None:
        add(SensorSpec("prog", "Loco on the PROG track", "track", "address read (<R>) and current on the PROG track",
                       "EX-CSB1", f"track {prog_track} output", "programming track", False, ("prog",)))

    block_keys: Dict[str, str] = {}
    if diagram is not None:
        for name, info in diagram.blocks.items():
            channel = diagram.mega_channels.get(name)
            if channel:
                key = f"occ:{channel}"
                device = _device_for(system, key)
                board, pin = _link_pin(system, device) if device else ("Arduino Mega", "?")
                add(SensorSpec(key, f"{info.title} detector", "detector", "block detector on the Arduino Mega "
                               f"(OCC {channel} lines)", board, pin, f"block {info.title}", False,
                               (key, channel, name, f"mega:{channel}")))
            elif info.sensor is not None:
                key = f"block:{name}"
                add(SensorSpec(key, f"{info.title} detector", "detector", "block detector on a CSB1 sensor input",
                               "EX-CSB1", f"VPIN {info.sensor}", f"block {info.title}", False,
                               (key, name, f"csb1:{info.sensor}")))
                index.vpins[info.sensor] = key
            else:
                key = f"block:{name}"
                add(SensorSpec(key, f"{info.title} detector", "detector", "block detector: none fitted yet",
                               NOT_FITTED, "?", f"block {info.title}", True, (key, name)))
            block_keys[name] = key

    rfid_block = diagram.blocks[diagram.rfid_block].title if diagram is not None and diagram.rfid_block else ""
    board, pin = _link_pin(system, _device_for(system, "rfid") or "rfid")
    add(SensorSpec("rfid", "RFID reader", "rfid", "reads the tag on a passing train", board, pin,
                   f"block {rfid_block}" if rfid_block else "no block set yet ([rfid] block in diagram.toml)",
                   False, ("rfid",)))
    add(SensorSpec("mega", "Mega link", "link", "the USB serial link from the Arduino Mega",
                   "Raspberry Pi 5", "USB /dev/ttyACM0", "every sensor on the Mega", False))
    # The layout's lights (link_lights.py), shown on the Sensors tab in their own group.
    for light in lights.light_keys(lights.inventory_lights(), lights.block_list(diagram)):
        add(SensorSpec(light.key, light.name, "lights", light.details[0] if light.details else "a light",
                       light.where, "?" if light.health == lights.NOT_BUILT else light.where, "the layout",
                       light.health == lights.NOT_BUILT))
    # KITT LINK checks the firmware (link_firmware.py): what each board says it runs, never asked.
    add(SensorSpec("firmware:mega", "Mega firmware", "link", "the sketch the Mega says it runs (its READY line)",
                   "Arduino Mega 2560", "USB /dev/ttyACM0", "every sensor on the Mega", False))
    add(SensorSpec("firmware:csb1", "CSB1 firmware", "link", "the DCC-EX build the CSB1 says it runs (<iDCC-EX ...>)",
                   "EX-CSB1", "USB /dev/ttyUSB0", "track power, locos, turnouts and routes", False))
    add(SensorSpec("firmware:csb1-sketch", "CSB1 sketch (routes)", "link",
                   "the routes the CSB1 lists (<jA ...>), against the flashed sketch file", "EX-CSB1",
                   "USB /dev/ttyUSB0", "the EX-RAIL routes and automations", False))

    if diagram is not None:
        board, pin = _link_pin(system, "turnouts") if system is not None and "turnouts" in system.devices \
            else ("EX-CSB1", "?")
        for name, ident in diagram.turnouts.items():
            key = f"turnout:{name}"
            add(SensorSpec(key, f"Turnout {name}", "turnout",
                           f"turnout position as the CSB1 reports it (<H {ident} 0|1>)"
                           + ("" if diagram.turnouts_reported else "; not reported yet, shown as closed (assumed)"),
                           board if board != "?" else "EX-CSB1", pin, f"turnout {name} (EX-RAIL id {ident})",
                           not diagram.turnouts_reported, (key, name)))
            index.turnout_ids[ident] = key

    if system is not None:
        for device in system.devices.values():
            if not device.sensor or device.status != ls.PLACEHOLDER or device.id == "detectors":
                continue
            key = f"device:{device.id}"
            board, pin = _link_pin(system, device.id)
            add(SensorSpec(key, device.title, group_for(key), device.spec or device.title, board, pin,
                           "IR foul checks at the turnouts" if device.id == "ir" else device.title.lower(),
                           True, (key,)))

    # -- the occupancy engine's own sensors (occupancy.toml): RFID readers and IR sensors ------------
    for spec in occupancy_specs(layout_dir / "occupancy.toml", diagram, index):
        add(spec)

    # -- wiring: kitt-system.toml ---------------------------------------------------------------------
    sys_lines = _read(system_path, index, repo, required=True)
    sys_rel = _rel(system_path, repo)
    device_lines, link_lines = _system_lines(sys_lines)
    if system is not None:
        for key, spec in index.specs.items():
            devices = set()
            device = _device_for(system, key)
            if device:
                devices.add(device)
            if key in ("power", "current:A"):
                devices.update({"csb1", "track_main"} if key == "current:A" else {"csb1"})
            if key in (f"current:{prog_track}", "prog"):
                devices.update({"csb1", "track_prog"})
            if spec.group == "detector" and spec.placeholder and "detectors" in system.devices:
                devices.add("detectors")
            if spec.group == "turnout" and "turnouts" in system.devices:
                devices.add("turnouts")
            if key.startswith("vpin:"):
                devices.add("csb1")
            for dev in sorted(devices):
                if dev not in system.devices:
                    continue
                d = system.devices[dev]
                logic = any(l.kind == "logic" for l in system.links_of(dev))
                index.refs.append(Ref(key, WIRING, sys_rel, device_lines.get(dev, 1), f"device: {d.title} ({d.spec})",
                                      "PLACEHOLDER" if d.status == ls.PLACEHOLDER else "", "wiring", dev,
                                      "logic" if logic else "power"))
            for line, fields in link_lines:
                ends = (fields.get("from", ""), fields.get("to", ""))
                own = [e for e in ends if e in devices and e not in HUBS]
                if not (fields.get("live") == key or own or all(e in devices for e in ends)):
                    continue
                src, dst = system.devices.get(ends[0]), system.devices.get(ends[1])
                text = (f"{fields.get('kind', '?')} link {src.title if src else '?'} -> "
                        f"{dst.title if dst else '?'}: {fields.get('label', '')}")
                index.refs.append(Ref(key, WIRING, sys_rel, line, text,
                                      "PLACEHOLDER" if fields.get("status") == ls.PLACEHOLDER else "",
                                      "wiring", (own or [ends[1]])[0], fields.get("kind", "logic")))

    # -- logic: the layout's configuration files --------------------------------------------------------
    for name, about in LOGIC_FILES:
        path = layout_dir / name
        lines = _read(path, index, repo)
        rel = _rel(path, repo)
        patterns = {key: [_token_re(t) for t in spec.tokens] for key, spec in index.specs.items() if spec.tokens}
        in_string = False
        for number, raw in enumerate(lines, 1):
            if raw.count("'''") % 2 == 1:
                in_string = not in_string
                continue
            if in_string:
                continue
            code = _toml_code(raw).strip()
            if not code:
                continue
            for key, regexes in patterns.items():
                if any(r.search(code) for r in regexes):
                    index.refs.append(Ref(key, LOGIC, rel, number, raw.strip(), about))
    for path in rules:
        lines = _read(path, index, repo)
        rel = _rel(path, repo)
        hits = [(n, l.strip()) for n, l in enumerate(lines, 1) if _RULE_RE.search(l)][:4]
        for key, spec in index.specs.items():
            if spec.group in ("turnout", "ir"):
                for number, text in hits:
                    index.refs.append(Ref(key, LOGIC, rel, number, text,
                                          "IR foul check: a turnout throws only when its IR sensor says clear "
                                          "(none fitted: every throw refused)"))

    # -- routes and EX-RAIL ---------------------------------------------------------------------------
    flashed_lines = _read(flashed, index, repo, required=True)
    index.flashed = _rel(flashed, repo)
    candidate = layout_dir / "myAutomation.ino"
    sketches = [(flashed, flashed_lines, True)]
    if pathlib.Path(candidate).resolve() != pathlib.Path(flashed).resolve():
        sketches.append((candidate, _read(candidate, index, repo), False))
    route_lines = _read(routes, index, repo)
    index.routes = _rel(routes, repo)
    route_tables = _route_entries(route_lines)
    for path, lines, is_flashed in sketches:
        rel = _rel(path, repo)
        words: Dict[str, str] = {}
        entries = _entries(lines)
        for raw in lines:
            match = _ALIAS_RE.match(_COMMENT_RE.sub("", raw))
            if not match:
                continue
            alias, number = match.group(1), int(match.group(2))
            if alias.startswith("SENSOR_"):
                key = index.vpins.get(number) or f"vpin:{number}"
                if key not in index.specs:
                    pretty = alias[7:].replace("_", " ").lower()
                    note = ("the flashed sketch's own track plan (main loop, staging siding, delivery spur), "
                            "not the oval" if is_flashed else "the oval's candidate sketch")
                    add(SensorSpec(key, f"EX-RAIL sensor {number} ({pretty})", "exrail",
                                   f"{alias}: a CSB1 sensor (VPIN {number}) the sketch waits for", "EX-CSB1",
                                   f"VPIN {number}", note, True, (key,)))
                    index.vpins[number] = key
                words[alias] = key
            elif alias.startswith("T_") or alias.startswith("TURNOUT_"):
                key = index.turnout_ids.get(number)
                if key is not None and not is_flashed:
                    words[alias] = key
            elif alias.startswith("BLOCK_") and not is_flashed and diagram is not None:
                for name, info in diagram.blocks.items():
                    if info.ex_id == number and name in block_keys:
                        words[alias] = block_keys[name]
        index.words[rel] = words
        note_plan = ("flashed sketch (its own track plan: main loop, staging siding, delivery spur)" if is_flashed
                     else "candidate sketch for the oval (not flashed)")
        for number, raw in enumerate(lines, 1):
            for start, end, key in index.line_links(rel, raw):
                job = _job_for_line(entries, lines, number) if is_flashed else ""
                index.refs.append(Ref(key, ROUTES_GROUP, rel, number, raw.strip(), note_plan,
                                      "schedule" if job else None, job))
        if is_flashed:
            # routes.toml: each named route whose sketch entry uses the sensor
            for kind, ident, first, last in entries:
                if kind == "SEQUENCE":
                    continue
                keys = set()
                spans = [(first, last)] + [(f2, l2) for k2, i2, f2, l2 in entries
                                           if k2 == "SEQUENCE" and i2 in _sends(lines, first, last)]
                for f, l in spans:
                    for raw in lines[f - 1:l]:
                        keys.update(k for _, _, k in index.line_links(rel, raw))
                for rkind, rident, rfirst, rlast in route_tables:
                    if (rkind, rident) == (kind, ident):
                        name_line = next((n for n in range(rfirst, rlast + 1)
                                          if route_lines[n - 1].strip().startswith("name")), rfirst)
                        for key in keys:
                            index.refs.append(Ref(key, ROUTES_GROUP, index.routes, name_line,
                                                  route_lines[name_line - 1].strip(),
                                                  f"descriptive name of {kind} {ident} (flashed sketch)",
                                                  "schedule", f"exrail:{kind}:{ident}"))

    # -- firmware pins ----------------------------------------------------------------------------------
    for key, folder in (("device:lift", "lift_controller"), ("device:elevator", "elevator_controller"),
                        ("device:fridge", "fridge_controller"), ("rfid", "rfid_reader")):
        if key not in index.specs:
            continue
        for path in sorted((pathlib.Path(firmware) / folder).glob("*.ino")):
            lines = _read(path, index, repo)
            rel = _rel(path, repo)
            for number, raw in enumerate(lines, 1):
                if _PIN_RE.match(raw):
                    index.refs.append(Ref(key, FIRMWARE_GROUP, rel, number, raw.strip(),
                                          "pin constant in the firmware (pseudocode, not flashed)"))
    return index


# -- the code behind a Schedule tab job ---------------------------------------------------------------

def wired_to(spec: SensorSpec) -> str:
    """"<board>, <pin>" for a sensor, or "nothing yet (PLACEHOLDER)" for one that is not fitted."""
    if spec.board == NOT_FITTED:
        return f"{NOT_FITTED} (PLACEHOLDER)"
    return f"{spec.board}, {spec.pin}"


def occupancy_specs(path: pathlib.Path, diagram, index: Optional[Index] = None) -> List[SensorSpec]:
    """The sensors the occupancy engine names in occupancy.toml that have no row of their own yet: its RFID
    readers (``rfid:<id>``), turnout foul IR sensors and bypass siding IR sensors (``ir:<id>``). Each is
    found by its id in every file scanned. A file that is missing gives none; one that cannot be read is
    a problem on ``index``, never an error."""
    try:
        data = tomllib.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        if index is not None:
            index.problems.append(f"{pathlib.Path(path).name} not read for sensors: {exc}")
        return []

    def title(block: str) -> str:
        info = diagram.blocks.get(block) if diagram is not None and block else None
        return info.title if info is not None else block

    def entries(name: str) -> List[dict]:
        found = data.get(name, [])
        return [e for e in found if isinstance(e, dict) and str(e.get("id", "")).strip()] \
            if isinstance(found, list) else []

    out: List[SensorSpec] = []
    for e in entries("rfid_readers"):
        ident, block = str(e["id"]).strip(), str(e.get("block", "")).strip()
        placeholder = bool(e.get("placeholder", False)) or not block
        out.append(SensorSpec(f"rfid:{ident}", f"RFID reader {ident}", "rfid",
                              "RFID reader for the occupancy engine (direction pairs, train identity)"
                              + (f": {e['position']}" if e.get("position") else ""),
                              "Arduino Mega" if not placeholder else NOT_FITTED, "?",
                              f"block {title(block)}" if block else "no block yet (PLACEHOLDER)", placeholder,
                              (ident,)))
    for e in entries("foul_ir"):
        ident, turnout = str(e["id"]).strip(), str(e.get("turnout", "")).strip()
        out.append(SensorSpec(f"ir:{ident}", f"Foul IR {ident}", "ir",
                              "IR foul sensor: a turnout throws only when it says the turnout is clear",
                              NOT_FITTED if e.get("placeholder", False) else "Arduino Mega", "?",
                              f"turnout {turnout}" if turnout else "no turnout yet",
                              bool(e.get("placeholder", False)), (ident,)))
    for e in entries("siding_ir"):
        ident, block = str(e["id"]).strip(), str(e.get("block", "")).strip()
        end = str(e.get("end", "")).strip()
        out.append(SensorSpec(f"ir:{ident}", f"Siding IR {ident}", "ir",
                              "IR sensor in a bypass: stops a yielding train before it leaves the siding",
                              NOT_FITTED if e.get("placeholder", False) else "Arduino Mega", "?",
                              f"block {title(block)}" + (f", end {end}" if end else ""),
                              bool(e.get("placeholder", False)), (ident,)))
    return out


def occupancy_rows(index: Index) -> List[Tuple[str, str, str, str]]:
    """(key, name, where, what) for the Sensors tab: the occupancy.toml sensors (link_sensors.sensor_rows)."""
    return [(k, s.name, s.serves, s.what) for k, s in index.specs.items() if k.startswith(("rfid:", "ir:"))]


def job_code(index: Index, job_key: str) -> CodeView:
    """The EX-RAIL code (flashed sketch) and the routes.toml entry behind a Schedule tab job, read-only."""
    if job_key in ("lap_timed", "lap_supervised"):
        job_key, lead = "exrail:ROUTE:101", "The lap test runs ROUTE 101 of the flashed sketch, which starts SEQUENCE 201."
    else:
        lead = ""
    match = re.match(r"^exrail:(ROUTE|AUTOMATION):(\d+)$", job_key)
    if match is None:
        why = {"prog_reader": "The PROG track reader is a Pi program (prog_reader.py) with no EX-RAIL code: "
                              "it sends only <R>.",
               "delivery": "PLACEHOLDER: the beer delivery is not built yet, so it has no code."}
        return CodeView("No code", (), why.get(job_key, "This job has no EX-RAIL code."))
    kind, ident = match.group(1), int(match.group(2))
    lines = index.texts.get(index.flashed, [])
    entries = _entries(lines)
    sections = []
    for k, i, first, last in entries:
        if (k, i) == (kind, ident):
            sections.append(CodeSection(index.flashed, first, tuple(lines[first - 1:last]), f"{kind} {ident}"))
            for k2, i2, f2, l2 in entries:
                if k2 == "SEQUENCE" and i2 in _sends(lines, first, last):
                    sections.append(CodeSection(index.flashed, f2, tuple(lines[f2 - 1:l2]),
                                                f"SEQUENCE {i2}, started by {kind} {ident}"))
    route_lines = index.texts.get(index.routes, [])
    for k, i, first, last in _route_entries(route_lines):
        if (k, i) == (kind, ident):
            sections.append(CodeSection(index.routes, first, tuple(route_lines[first - 1:last]),
                                        "descriptive name (Pi only)"))
    if not sections:
        return CodeView(f"{kind} {ident}", (), f"{kind} {ident} is not in {index.flashed}.")
    note = lead or f"{kind} {ident} from the flashed sketch, read-only. Changing it means reflashing the CSB1."
    return CodeView(f"{kind} {ident}", tuple(sections), note)


def code_line_for(view: CodeView, source: str, line: int) -> Optional[int]:
    """The row in ``view.text_lines()`` that shows ``source`` line ``line``, or None."""
    for row, (_, src, number) in enumerate(view.text_lines()):
        if src == source and number == line:
            return row
    return None


def popover_lines(spec: Optional[SensorSpec], refs: Sequence[Ref]) -> List[Tuple[str, str]]:
    """(label, value) lines for the small info popover on the Monitor tab (readings are added by the window)."""
    if spec is None:
        return [("What", "not in the cross-reference index")]
    lines = [("What", spec.what), ("Wired to", wired_to(spec)), ("Serves", spec.serves),
             ("Status", "PLACEHOLDER: not wired or not known yet" if spec.placeholder else "in use")]
    counts = {c: sum(1 for r in refs if r.category == c) for c in CATEGORIES}
    used = ", ".join(f"{CATEGORY_SHORT[c]} {n}" for c, n in counts.items() if n)
    lines.append(("Used in", used or "nothing found"))
    return lines


def groups_in(keys: Iterable[str]) -> List[Tuple[str, str, List[str]]]:
    """(group key, title, sensor keys in it) for the keys given, in GROUPS order, empty groups left out."""
    out = []
    keys = list(keys)
    for group, title in GROUPS:
        members = [k for k in keys if group_for(k) == group]
        if members:
            out.append((group, title, members))
    return out
