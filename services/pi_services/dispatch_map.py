"""Dispatch map loader and validator.

Reads the dispatch map (TOML, stdlib tomllib) and cross-checks every ID against the
EX-CSB1 sketch (kitt/ex-csb1/myAutomation.ino), parsed with regular expressions.

The loader is strict: unknown keys, wrong types, duplicate names, and any ID that does
not match the sketch are errors. Entry point: python3 -m services.pi_services.dispatch_map
validates a map and exits 0 when it is valid, or 2 when it is not. It opens no serial port.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys
import tomllib
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, Mapping, Optional, Tuple

SCHEMA_VERSION = 1
ALLOWED_BAUDS = (9600, 115200)
INTERLOCK_ROUTE_IDS = frozenset({1, 2, 3})  # P7: routes that only throw or close turnouts
LIVE_SIGNOFF_RE = re.compile(r"^\d{4}-\d{2}-\d{2} .+ \+ .+$")
DEFAULT_SKETCH = pathlib.Path(__file__).resolve().parents[2] / "kitt" / "ex-csb1" / "myAutomation.ino"

_SITE_KEYS = {
    "csb1_port", "csb1_baud", "command_timeout_s", "heartbeat_interval_s",
    "heartbeat_stale_s", "confirm_timeout_s", "request_ttl_s", "live_signoff",
    "automation_start_verified",
}
_BLOCK_KEYS = {"ex_id", "occupancy_sensor"}
_SENSOR_KEYS = {"vpin"}
_TARGET_KEYS = {
    "description", "ex_kind", "ex_id", "blocks", "confirm", "confirm_sensor",
    "enabled", "loco",
}
_TOP_KEYS = {"schema_version", "site", "blocks", "sensors", "targets"}
_EX_KINDS = ("route", "automation", "sequence")
_CONFIRMS = ("sensor", "operator")


class MapError(ValueError):
    """The dispatch map is invalid. The message names the table and key."""


@dataclass(frozen=True)
class Site:
    csb1_port: str = "/dev/kitt/csb1-serial"
    csb1_baud: int = 115200
    command_timeout_s: float = 5.0
    heartbeat_interval_s: float = 10.0
    heartbeat_stale_s: float = 30.0
    confirm_timeout_s: float = 120.0
    request_ttl_s: float = 300.0
    live_signoff: str = ""
    automation_start_verified: bool = False


@dataclass(frozen=True)
class Block:
    name: str
    ex_id: int
    occupancy_sensor: Optional[int] = None


@dataclass(frozen=True)
class Sensor:
    name: str
    vpin: int


@dataclass(frozen=True)
class Target:
    name: str
    description: str
    ex_kind: str
    ex_id: int
    blocks: Tuple[str, ...]
    confirm: str
    confirm_sensor: Optional[str]
    enabled: bool
    loco: Optional[int] = None


@dataclass(frozen=True)
class DispatchMap:
    site: Site
    blocks: Mapping[str, Block]
    sensors: Mapping[str, Sensor]
    targets: Mapping[str, Target]

    def target(self, name: str) -> Target:
        """Return a target by name. Raises MapError for names not in the map (P2)."""
        try:
            return self.targets[name]
        except KeyError:
            raise MapError(f"unknown target {name!r}") from None


@dataclass(frozen=True)
class Manifest:
    """IDs parsed from the sketch. Only what the map needs is kept."""
    aliases: Mapping[str, int]
    routes: Mapping[int, FrozenSet[str]]          # route id -> RESERVE alias names in body
    sequences: FrozenSet[int]
    automations: Mapping[int, Tuple[FrozenSet[str], Optional[str]]]  # id -> (RESERVE names, AFTER alias)


def _strip_comment(line: str) -> str:
    return line.split("//", 1)[0]


def parse_manifest(sketch_text: str) -> Manifest:
    """Parse EX-RAIL IDs from sketch text. Pure function, no I/O."""
    lines = [_strip_comment(line) for line in sketch_text.splitlines()]
    aliases: Dict[str, int] = {}
    for line in lines:
        for name, value in re.findall(r"ALIAS\(\s*([A-Z_][A-Z0-9_]*)\s*,\s*(\d+)\s*\)", line):
            aliases[name] = int(value)

    routes: Dict[int, FrozenSet[str]] = {}
    sequences = set()
    automations: Dict[int, Tuple[FrozenSet[str], Optional[str]]] = {}
    current: Optional[Tuple[str, int]] = None
    body_reserves: set = set()
    body_after: Optional[str] = None

    for line in lines:
        stripped = line.strip()
        # Definitions: ROUTE(id, "title"), AUTOMATION(id, "title") and SEQUENCE(id) at column 0.
        # Calls inside bodies (for example ROUTE(1) inside AUTOMATION(10)) are not definitions.
        define = re.match(r'(ROUTE|AUTOMATION)\(\s*(\d+)\s*,\s*"', stripped) or re.match(
            r"(SEQUENCE)\(\s*(\d+)\s*\)", line
        )
        if define:
            if current is not None:
                _store(current, body_reserves, body_after, routes, sequences, automations)
            current = (define.group(1), int(define.group(2)))
            body_reserves, body_after = set(), None
            continue
        if re.match(r"\s*DONE\b", line) and current is not None:
            _store(current, body_reserves, body_after, routes, sequences, automations)
            current = None
            continue
        if current is not None:
            # IFRESERVE takes the block too (without waiting), so it counts toward the body's RESERVE set.
            for name in re.findall(r"\b(?:IF)?RESERVE\(\s*([A-Z_][A-Z0-9_]*)\s*\)", line):
                body_reserves.add(name)
            after = re.findall(r"\bAFTER\(\s*([A-Z_][A-Z0-9_]*)\s*\)", line)
            if after:
                body_after = after[0]
    if current is not None:
        _store(current, body_reserves, body_after, routes, sequences, automations)
    return Manifest(
        aliases=dict(aliases),
        routes=dict(routes),
        sequences=frozenset(sequences),
        automations=dict(automations),
    )


def _store(current, reserves, after, routes, sequences, automations) -> None:
    kind, ident = current
    if kind == "ROUTE":
        routes[ident] = frozenset(reserves)
    elif kind == "SEQUENCE":
        sequences.add(ident)
    else:
        automations[ident] = (frozenset(reserves), after)


def load_sketch_manifest(path: pathlib.Path = DEFAULT_SKETCH) -> Manifest:
    return parse_manifest(pathlib.Path(path).read_text(encoding="utf-8"))


def _expect_table(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise MapError(f"{where} must be a table")
    return value


def _check_keys(table: dict, allowed: Iterable[str], where: str) -> None:
    unknown = set(table) - set(allowed)
    if unknown:
        raise MapError(f"{where}: unknown key(s) {sorted(unknown)}")


def _int(value, where: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MapError(f"{where} must be an integer")
    if value < minimum:
        raise MapError(f"{where} must be >= {minimum}")
    return value


def _number(value, where: str, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MapError(f"{where} must be a number")
    if value <= minimum:
        raise MapError(f"{where} must be > {minimum}")
    return float(value)


def _string(value, where: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise MapError(f"{where} must be a string")
    if not allow_empty and not value.strip():
        raise MapError(f"{where} must not be empty")
    return value


def _bool(value, where: str) -> bool:
    if not isinstance(value, bool):
        raise MapError(f"{where} must be true or false")
    return value


def _parse_site(raw: dict) -> Site:
    _check_keys(raw, _SITE_KEYS, "[site]")
    base = Site()
    baud = _int(raw.get("csb1_baud", base.csb1_baud), "[site].csb1_baud")
    if baud not in ALLOWED_BAUDS:
        raise MapError(f"[site].csb1_baud must be one of {ALLOWED_BAUDS}")
    signoff = _string(raw.get("live_signoff", ""), "[site].live_signoff", allow_empty=True)
    if signoff and not LIVE_SIGNOFF_RE.match(signoff):
        raise MapError("[site].live_signoff must be 'YYYY-MM-DD name + name' or empty")
    site = Site(
        csb1_port=_string(raw.get("csb1_port", base.csb1_port), "[site].csb1_port"),
        csb1_baud=baud,
        command_timeout_s=_number(raw.get("command_timeout_s", base.command_timeout_s), "[site].command_timeout_s"),
        heartbeat_interval_s=_number(raw.get("heartbeat_interval_s", base.heartbeat_interval_s), "[site].heartbeat_interval_s"),
        heartbeat_stale_s=_number(raw.get("heartbeat_stale_s", base.heartbeat_stale_s), "[site].heartbeat_stale_s"),
        confirm_timeout_s=_number(raw.get("confirm_timeout_s", base.confirm_timeout_s), "[site].confirm_timeout_s"),
        request_ttl_s=_number(raw.get("request_ttl_s", base.request_ttl_s), "[site].request_ttl_s"),
        live_signoff=signoff,
        automation_start_verified=_bool(
            raw.get("automation_start_verified", base.automation_start_verified),
            "[site].automation_start_verified",
        ),
    )
    if site.heartbeat_stale_s < 2 * site.heartbeat_interval_s:
        raise MapError("[site].heartbeat_stale_s must be at least 2 x heartbeat_interval_s")
    return site


def _parse_blocks(raw: dict) -> Dict[str, Block]:
    out: Dict[str, Block] = {}
    for name, table in raw.items():
        where = f"[blocks.{name}]"
        table = _expect_table(table, where)
        _check_keys(table, _BLOCK_KEYS, where)
        if "ex_id" not in table:
            raise MapError(f"{where}: ex_id is required")
        occ = table.get("occupancy_sensor")
        out[name] = Block(
            name=name,
            ex_id=_int(table["ex_id"], f"{where}.ex_id", minimum=1),
            occupancy_sensor=None if occ is None else _int(occ, f"{where}.occupancy_sensor", minimum=1),
        )
    return out


def _parse_sensors(raw: dict) -> Dict[str, Sensor]:
    out: Dict[str, Sensor] = {}
    for name, table in raw.items():
        where = f"[sensors.{name}]"
        table = _expect_table(table, where)
        _check_keys(table, _SENSOR_KEYS, where)
        if "vpin" not in table:
            raise MapError(f"{where}: vpin is required")
        out[name] = Sensor(name=name, vpin=_int(table["vpin"], f"{where}.vpin", minimum=1))
    return out


def _parse_targets(raw: dict, site: Site) -> Dict[str, Target]:
    out: Dict[str, Target] = {}
    for name, table in raw.items():
        where = f"[targets.{name}]"
        table = _expect_table(table, where)
        _check_keys(table, _TARGET_KEYS, where)
        for required in ("description", "ex_kind", "ex_id", "blocks", "confirm", "enabled"):
            if required not in table:
                raise MapError(f"{where}: {required} is required")
        kind = _string(table["ex_kind"], f"{where}.ex_kind")
        if kind not in _EX_KINDS:
            raise MapError(f"{where}.ex_kind must be one of {_EX_KINDS}")
        ex_id = _int(table["ex_id"], f"{where}.ex_id", minimum=1)
        if kind == "route" and ex_id in INTERLOCK_ROUTE_IDS:
            raise MapError(f"{where}: route {ex_id} is an interlock route and cannot be a direct target (P7)")
        blocks_raw = table["blocks"]
        if not isinstance(blocks_raw, list) or not all(isinstance(b, str) for b in blocks_raw):
            raise MapError(f"{where}.blocks must be a list of block names")
        if len(set(blocks_raw)) != len(blocks_raw):
            raise MapError(f"{where}.blocks must not repeat a block")
        confirm = _string(table["confirm"], f"{where}.confirm")
        if confirm not in _CONFIRMS:
            raise MapError(f"{where}.confirm must be one of {_CONFIRMS}")
        confirm_sensor = table.get("confirm_sensor")
        if confirm == "sensor":
            if confirm_sensor is None:
                raise MapError(f"{where}: confirm_sensor is required when confirm = sensor")
            confirm_sensor = _string(confirm_sensor, f"{where}.confirm_sensor")
        elif confirm_sensor is not None:
            raise MapError(f"{where}: confirm_sensor is only allowed when confirm = sensor")
        enabled = _bool(table["enabled"], f"{where}.enabled")
        if enabled and kind == "automation" and not site.automation_start_verified:
            raise MapError(f"{where}: enabled automation target needs [site].automation_start_verified = true (P4)")
        loco = table.get("loco")
        out[name] = Target(
            name=name,
            description=_string(table["description"], f"{where}.description"),
            ex_kind=kind,
            ex_id=ex_id,
            blocks=tuple(blocks_raw),
            confirm=confirm,
            confirm_sensor=confirm_sensor,
            enabled=enabled,
            loco=None if loco is None else _int(loco, f"{where}.loco", minimum=1),
        )
    return out


def parse_map(data: dict) -> DispatchMap:
    """Build a DispatchMap from already-parsed TOML data. Checks the map alone, not the sketch."""
    _check_keys(data, _TOP_KEYS, "top level")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise MapError(f"schema_version must be {SCHEMA_VERSION}")
    site = _parse_site(_expect_table(data.get("site", {}), "[site]"))
    blocks = _parse_blocks(_expect_table(data.get("blocks", {}), "[blocks]"))
    sensors = _parse_sensors(_expect_table(data.get("sensors", {}), "[sensors]"))
    targets = _parse_targets(_expect_table(data.get("targets", {}), "[targets]"), site)
    for target in targets.values():
        where = f"[targets.{target.name}]"
        for block_name in target.blocks:
            if block_name not in blocks:
                raise MapError(f"{where}.blocks names unknown block {block_name!r}")
        if target.confirm_sensor is not None and target.confirm_sensor not in sensors:
            raise MapError(f"{where}.confirm_sensor {target.confirm_sensor!r} is not in [sensors]")
    return DispatchMap(site=site, blocks=blocks, sensors=sensors, targets=targets)


def load_map(path, manifest: Optional[Manifest] = None) -> DispatchMap:
    """Read a TOML map from disk and validate it, optionally against a sketch manifest."""
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise MapError(f"cannot read dispatch map {path}: {exc}") from exc
    dmap = parse_map(data)
    if manifest is not None:
        check_against_manifest(dmap, manifest)
    return dmap


def check_against_manifest(dmap: DispatchMap, manifest: Manifest) -> None:
    """Every ID must exist in the sketch with the right kind, and interlock sets must match."""
    block_ids = {value for name, value in manifest.aliases.items() if name.startswith("BLOCK_")}
    sensor_ids = {value for name, value in manifest.aliases.items() if name.startswith("SENSOR_")}
    for block in dmap.blocks.values():
        if block.ex_id not in block_ids:
            raise MapError(f"[blocks.{block.name}].ex_id {block.ex_id} is not a BLOCK_ alias in the sketch")
    for sensor in dmap.sensors.values():
        if sensor.vpin not in sensor_ids:
            raise MapError(f"[sensors.{sensor.name}].vpin {sensor.vpin} is not a SENSOR_ alias in the sketch")

    for target in dmap.targets.values():
        where = f"[targets.{target.name}]"
        if target.ex_kind == "route":
            if target.ex_id not in manifest.routes:
                raise MapError(f"{where}.ex_id {target.ex_id} is not a ROUTE in the sketch")
            expected_reserves = manifest.routes[target.ex_id]
            after = None
        elif target.ex_kind == "automation":
            if target.ex_id not in manifest.automations:
                raise MapError(f"{where}.ex_id {target.ex_id} is not an AUTOMATION in the sketch")
            expected_reserves, after = manifest.automations[target.ex_id]
        else:
            if target.ex_id not in manifest.sequences:
                raise MapError(f"{where}.ex_id {target.ex_id} is not a SEQUENCE in the sketch")
            expected_reserves, after = frozenset(), None

        expected_block_ids = {manifest.aliases[name] for name in expected_reserves}
        mapped_block_ids = set()
        for block_name in target.blocks:
            if block_name not in dmap.blocks:
                raise MapError(f"{where}.blocks names unknown block {block_name!r}")
            mapped_block_ids.add(dmap.blocks[block_name].ex_id)
        if mapped_block_ids != expected_block_ids:
            raise MapError(
                f"{where}.blocks {sorted(target.blocks)} does not match the RESERVE() set of the sketch body"
            )

        if target.confirm == "sensor":
            if after is None:
                raise MapError(f"{where}: confirm = sensor but the sketch body has no AFTER() sensor")
            after_vpin = manifest.aliases.get(after)
            sensor = dmap.sensors.get(target.confirm_sensor or "")
            if sensor is None:
                raise MapError(f"{where}.confirm_sensor {target.confirm_sensor!r} is not in [sensors]")
            if sensor.vpin != after_vpin:
                raise MapError(f"{where}.confirm_sensor must be the AFTER() sensor {after} (vpin {after_vpin})")


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a KITT dispatch map (no hardware)")
    parser.add_argument("--map", required=True, help="path to the TOML dispatch map")
    parser.add_argument("--sketch", default=str(DEFAULT_SKETCH), help="EX-CSB1 sketch to cross-check")
    args = parser.parse_args(argv)
    try:
        manifest = load_sketch_manifest(args.sketch)
        dmap = load_map(args.map, manifest)
    except (MapError, OSError) as exc:
        print(f"dispatch map error: {exc}", file=sys.stderr)
        return 2
    enabled = sorted(t.name for t in dmap.targets.values() if t.enabled)
    print(f"dispatch map OK: {len(dmap.targets)} targets, enabled={enabled}, live_signoff={'set' if dmap.site.live_signoff else 'empty'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
