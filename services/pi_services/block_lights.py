"""Block occupancy lights: two of each block's three trackside lights, worked out on the Pi for the Mega.

The owner (2026-12-12) wants three white lights in a row beside every block:

- **Light 1, current draw:** wired straight to the block's NCE BD20 (its relay/lamp driver, terminals 4 and 3,
  per the BD20 manual). Lit by the detector alone, with no Pi or software in the way. Nothing here drives it.
- **Light 2, sensor:** lit when the Pi/Arduino detection says the block is occupied: a fresh reading from the
  block's detector, as KITT's occupancy engine (occupancy.py) reports it.
- **Light 3, logic:** lit when KITT's train logic (spans, tails, routes) puts a train in the block.

- **Lights 4 and 5 (red):** 4 blinks when the Pi is lost, 5 blinks when the Mega is lost (owner, 2026-12-12).
  They are the Mega's and the light board's own; nothing here drives them (docs/block-lights.md).

Lights 2 and 3 each show one of four states (meanings approved by the owner 2026-12-12):

    ON           steady            occupied
    APPROACHING  fast blink        a train is about to enter (the track map's "next block ahead")
    UNKNOWN      short wink        not known: no detector, not commissioned, stale, sensor and logic
                                   disagree, KITT LINK's report missing or old, or the Pi silent
    OFF          dark              known clear, and nothing else

When two apply, ON beats APPROACHING, which beats UNKNOWN. OFF is shown only for a known clear block.

**Never guess.** Every state comes from KITT LINK's shared occupancy report (``occupancy_report.json``,
link_occupancy.py), which already labels each block SENSOR / LOGIC / SENSOR+LOGIC / UNKNOWN. A report that
is missing, damaged or older than ``link_occupancy.REPORT_STALE_S`` makes every light UNKNOWN. The blocks
about to be entered are the ones KITT LINK draws mid blue (``link_locos.next_block``: the train was placed by
RFID, its direction is known, and no unknown or assumed turnout is on the way); KITT LINK writes them into
the same report file as ``approaching``.

This module only works things out. It never opens a serial port: ``mega_feed``, the Mega's one port owner,
calls ``LightsSource.next_command`` and sends the line (the Mega Firmware session owns kitt_mega and mega_feed).

The line, agreed with the Mega Firmware session 2026-12-12: exactly "L" + one digit per light + "\n", light 2
then light 3 of each block in the data file's order; 0 dark, 1 steady, 2 fast blink, 3 unknown. kitt_mega
applies it only when every digit arrives (else "BAD lights", lights unchanged), answers "OK lights <digits>",
and shows every light UNKNOWN at power-up and after 5 s with no line ("WATCHDOG lights"). Its READY line
lists the pins in Arduino numbers: "lights 54,55,...".

Which blocks have lights, in the order the Mega's pins are listed, is in the layout's data file
``kitt/layouts/oval-4x8/block_lights.toml``.

    python3 -m services.pi_services.block_lights                # what the lights would show now
    python3 -m services.pi_services.block_lights --watch 2      # every 2 s, Ctrl+C to stop

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time
import tomllib
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from services.pi_services import link_occupancy as lo
from services.pi_services import occupancy as oc

REPO = pathlib.Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO / "kitt" / "layouts" / "oval-4x8" / "block_lights.toml"
DATA_DIR = REPO / "services" / "data"
SCHEMA_VERSION = 1

OFF, ON, APPROACHING, UNKNOWN = "off", "on", "approaching", "unknown"
STATES = (OFF, ON, APPROACHING, UNKNOWN)
DIGIT = {OFF: "0", ON: "1", APPROACHING: "2", UNKNOWN: "3"}
SHOWN = {OFF: "dark", ON: "STEADY", APPROACHING: "fast blink", UNKNOWN: "wink (unknown)"}

APPROACHING_KEY = lo.APPROACHING_KEY          # the report file's list of blocks a train is about to enter
LIGHTS_PREFIX = "L"                      # Pi -> Mega: "L" + two digits per block (light 2, light 3) + "\n"
MAX_BLOCKS = 16

_LIGHT_OUT = r"[0-9A-Za-z]+(?::[0-9A-Za-z]+)?"     # a pin ("54", "A0") or a board channel ("0x46:3")
_LIGHTS_RE = re.compile(r"\blights\s+(" + _LIGHT_OUT + r"(?:," + _LIGHT_OUT + r")*)")
_LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,15}$")


class ConfigError(ValueError):
    pass


# -- the meanings -----------------------------------------------------------------------------------

def sensor_light(block: Optional[oc.BlockReport]) -> str:
    """Light 2 before any blink: ON when a detector's reading says occupied, OFF only when a trusted
    (fresh, commissioned) detector reads clear and logic agrees, else UNKNOWN."""
    if block is None:
        return UNKNOWN
    if block.state == oc.OCCUPIED and block.source in (oc.SENSOR, oc.SENSOR_LOGIC):
        return ON
    if block.state == oc.CLEAR and block.source == oc.SENSOR:
        return OFF
    return UNKNOWN


def logic_light(block: Optional[oc.BlockReport]) -> str:
    """Light 3 before any blink: ON when the train logic says a train may be in the block, OFF only when
    the block is known clear with no train in it, else UNKNOWN."""
    if block is None:
        return UNKNOWN
    if block.trains:
        return ON
    if block.state == oc.CLEAR:
        return OFF
    return UNKNOWN


def with_approach(state: str, approaching: bool) -> str:
    """ON beats APPROACHING, which beats UNKNOWN and OFF."""
    if state == ON or not approaching:
        return state
    return APPROACHING


def lights(report: Optional[oc.Report], approaching: Iterable[str], blocks: Sequence[str]) -> List[Tuple[str, str]]:
    """(light 2, light 3) for each block in ``blocks``, in order. No report: every light UNKNOWN."""
    if report is None:
        return [(UNKNOWN, UNKNOWN) for _ in blocks]
    ahead = set(approaching)
    out = []
    for block in blocks:
        found = report.blocks.get(block)
        near = block in ahead
        out.append((with_approach(sensor_light(found), near), with_approach(logic_light(found), near)))
    return out


def encode(states: Sequence[Tuple[str, str]]) -> str:
    """The line for the Mega: "L", then light 2 and light 3 of each block as digits, then a newline."""
    return LIGHTS_PREFIX + "".join(DIGIT[a] + DIGIT[b] for a, b in states) + "\n"


def all_unknown(count: int) -> List[Tuple[str, str]]:
    return [(UNKNOWN, UNKNOWN)] * count


# -- the data file ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class LightBlock:
    block: str          # the layout's block id, as in occupancy.toml ("west_curve")
    label: str          # the name on the fixture ("B1")


@dataclass(frozen=True)
class Config:
    blocks: Tuple[LightBlock, ...]

    @property
    def ids(self) -> Tuple[str, ...]:
        return tuple(b.block for b in self.blocks)


def parse_config(data: Mapping) -> Config:
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ConfigError(f"schema_version must be {SCHEMA_VERSION}")
    rows = data.get("lights")
    if not isinstance(rows, list) or not rows:
        raise ConfigError("no [[lights]] rows")
    if len(rows) > MAX_BLOCKS:
        raise ConfigError(f"at most {MAX_BLOCKS} blocks")
    out: List[LightBlock] = []
    for i, row in enumerate(rows, start=1):
        if not isinstance(row, Mapping):
            raise ConfigError(f"[[lights]] row {i} is not a table")
        block, label = row.get("block"), row.get("label")
        if not isinstance(block, str) or not block.strip():
            raise ConfigError(f"[[lights]] row {i}: block missing")
        if not isinstance(label, str) or not _LABEL_RE.match(label):
            raise ConfigError(f"[[lights]] row {i}: label must be a short name like B1")
        if any(b.block == block for b in out) or any(b.label == label for b in out):
            raise ConfigError(f"[[lights]] row {i}: {block} / {label} listed twice")
        out.append(LightBlock(block, label))
    return Config(tuple(out))


def load_config(path: pathlib.Path = CONFIG_PATH) -> Config:
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
    return parse_config(data)


# -- the shared report ------------------------------------------------------------------------------

def read_shared(data_dir: Optional[pathlib.Path], now: float) -> Tuple[Optional[oc.Report], Tuple[str, ...], str]:
    """(report, blocks about to be entered, problem) from KITT LINK's report file. A stale report comes
    back with every block UNKNOWN and nothing approaching (link_occupancy.read_report)."""
    report, problem = lo.read_report(data_dir, now)
    if report is None or problem:
        return report, (), problem
    try:
        raw = json.loads((pathlib.Path(data_dir) / lo.REPORT_FILE).read_text(encoding="utf-8"))
        ahead = raw.get(APPROACHING_KEY, []) if isinstance(raw, dict) else []
    except (OSError, ValueError):
        return None, (), f"cannot read {lo.REPORT_FILE} again"
    if not isinstance(ahead, list) or not all(isinstance(b, str) for b in ahead):
        return report, (), f"{lo.REPORT_FILE}: '{APPROACHING_KEY}' is damaged, so no block blinks"
    return report, tuple(ahead), ""


def parse_light_pins(ready: str) -> Optional[Tuple[str, ...]]:
    """The light outputs a kitt_mega READY line lists after "lights" (two per block), or None: Arduino pins
    ("54,55,...") or PCA9685 channels ("0x46:0,0x46:1,..."; address:channel). Only their number matters here."""
    found = _LIGHTS_RE.search(ready or "")
    return tuple(found.group(1).split(",")) if found else None


# -- what mega_feed calls ---------------------------------------------------------------------------

def light_pins(caps) -> Optional[Tuple[str, ...]]:
    """The block-light pins from ``caps``: a READY line (text), a mapping with a "lights" entry, or a
    sequence of pins. None when the firmware has no block lights."""
    if caps is None:
        return None
    if isinstance(caps, str):
        return parse_light_pins(caps)
    if isinstance(caps, Mapping):
        found = caps.get("lights")
        return tuple(str(p) for p in found) if found else None
    pins = tuple(str(p) for p in caps)
    return pins or None


class LightsSource:
    """What mega_feed calls (the same shape as pi_temp_bar.BarSource): the next block-lights line to send.

    ``next_command(caps)`` never raises. It returns None when the Mega's firmware has no block lights (its
    READY line lists no "lights" pins). Otherwise exactly one line, "L" + two digits per block + "\n", with
    every light UNKNOWN whenever something is wrong (the data file, KITT LINK's report, the pin count):
    ``problem`` then says why, in words for KITT LINK ("" when all is well). It has no timer of its own:
    mega_feed calls it at most once a second, right after a line from the Mega, never before READY or during
    a DTR recovery.
    """

    def __init__(self, config_path: pathlib.Path = CONFIG_PATH, data_dir: Optional[pathlib.Path] = DATA_DIR,
                 clock: Callable[[], float] = time.time) -> None:
        self.config_path = pathlib.Path(config_path)
        self.data_dir = data_dir
        self.clock = clock
        self.problem = ""
        self.states: List[Tuple[str, str]] = []

    def compute(self, pin_count: int) -> Tuple[List[Tuple[str, str]], str]:
        """(states for ``pin_count`` // 2 blocks, problem)."""
        count = pin_count // 2
        try:
            config = load_config(self.config_path)
        except ConfigError as exc:
            return all_unknown(count), str(exc)
        if pin_count != 2 * len(config.blocks):
            return all_unknown(count), (f"the Mega has {pin_count} block-light pins, the data file lists "
                                        f"{len(config.blocks)} blocks (needs {2 * len(config.blocks)})")
        report, ahead, problem = read_shared(self.data_dir, self.clock())
        if report is not None:
            missing = [b.block for b in config.blocks if b.block not in report.blocks]
            if missing:
                problem = problem or f"not in the occupancy report: {', '.join(missing)}"
        return lights(report, ahead, config.ids), problem

    def next_command(self, caps) -> Optional[str]:
        pins: Optional[Tuple[str, ...]] = None
        try:
            pins = light_pins(caps)
            if not pins:
                self.problem = "the Mega's firmware has no block lights"
                self.states = []
                return None
            self.states, self.problem = self.compute(len(pins))
            return encode(self.states)
        except Exception as exc:          # never take mega_feed down; the Mega shows UNKNOWN on its own
            self.problem = f"block lights: {exc}"
            self.states = all_unknown(len(pins) // 2 if pins else 0)
            return encode(self.states) if pins else None


# -- the command line (reads files only) -------------------------------------------------------------

def table(config: Config, states: Sequence[Tuple[str, str]]) -> List[str]:
    lines = [f"{'block':<6} {'layout id':<14} {'light 2 (sensor)':<18} light 3 (logic)"]
    for entry, (sensor, logic) in zip(config.blocks, states):
        lines.append(f"{entry.label:<6} {entry.block:<14} {SHOWN[sensor]:<18} {SHOWN[logic]}")
    lines.append("Light 1 (current draw) is wired to each block's BD20 and is not driven by KITT.")
    return lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Show what the block occupancy lights would show. Opens no port.")
    parser.add_argument("--config", type=pathlib.Path, default=CONFIG_PATH)
    parser.add_argument("--data-dir", type=pathlib.Path, default=DATA_DIR,
                        help="KITT LINK's data folder, with occupancy_report.json (default services/data)")
    parser.add_argument("--watch", type=float, metavar="S", help="repeat every S seconds")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    source = LightsSource(args.config, args.data_dir)
    while True:
        line = source.next_command(tuple(str(i) for i in range(2 * len(config.blocks)))) or ""
        print("\n".join(table(config, source.states)))
        print(f"line for the Mega: {line.strip()}" + (f"   ({source.problem})" if source.problem else ""))
        if not args.watch:
            return 0
        try:
            time.sleep(max(args.watch, 0.5))
        except KeyboardInterrupt:
            return 0
        print()


if __name__ == "__main__":
    raise SystemExit(main())
