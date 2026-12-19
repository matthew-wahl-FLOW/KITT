"""EPICAC: a panel of lights that blink at random while KITT's devices talk to each other.

The Pi is one end of every link (Pi - CSB1, Pi - Mega, and later the block huts' RS-485 bus and the
fridge, lift and elevator boards), and on the Pi's side every one of those links is USB. The kernel's USB monitor (usbmon) hands a copy
of every USB transfer to a reader of ``/dev/usbmon0`` (all buses). EPICAC counts the bytes each device
sends and receives, turns that into an activity level per group of lights (0 = quiet, 1..9 = busier),
and blinks the group's lights at random at that pace, like a 1950s computer's console.

What this module does NOT do, because the CSB1 and the Mega each have one port owner:
- it never opens ``/dev/tty*`` (the CSB1's or the Mega's port, or any other);
- it never writes to any device and adds no traffic to any link;
- the only device it opens is ``/dev/usbmon0``, read-only, through ``link_usbmon._open_readonly``
  (the same capture KITT LINK uses; each reader gets its own copy, so readers do not disturb each other).

The lights themselves (which board, which driver chip, how many, which colours) are the owner's choice
and are not built yet: docs/epicac.md. Until then ``--preview`` draws the panel in a terminal.

    python3 -m services.pi_services.epicac --status            # which USB devices feed which group
    python3 -m services.pi_services.epicac --preview           # the panel, live, in this terminal
    python3 -m services.pi_services.epicac --preview --simulate   # made-up traffic, no usbmon

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import errno
import math
import os
import pathlib
import random
import sys
import time
import tomllib
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from services.pi_services import beer_signal as bs
from services.pi_services import kitt_users as ku
from services.pi_services import link_usbmon as um

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "kitt" / "epicac.toml"
USBMON_ALL = "/dev/usbmon0"        # usbmon's node for every bus at once
MAX_LEVEL = 9
MAX_GROUPS = 16                    # a frame carries one level digit per group
SETUP_BYTES = 8                    # a control transfer's setup packet
RESCAN_S = 3.0                     # look for plugged/unplugged devices this often
TICK_S = 0.1                       # the preview's (and the board's) blink step

Device = Tuple[int, int]           # (bus number, device address): how usbmon names a device


class ConfigError(ValueError):
    pass


# --------------------------------------------------------------------------------------------
# Configuration (kitt/epicac.toml)


@dataclass(frozen=True)
class Group:
    id: str
    title: str
    usb: Tuple[Tuple[str, str], ...]      # (vendor, product), lower-case hex
    usb_serial: str = ""
    usb_port: str = ""
    leds: int = 8
    colour: str = ""


@dataclass(frozen=True)
class Config:
    groups: Tuple[Group, ...]
    quiet_after_s: float = 1.5
    decay_s: float = 1.0
    min_bytes_per_s: float = 0.0
    board: Optional[Group] = None         # EPICAC's own board, never counted as activity
    beer_row: Optional["BeerRow"] = None  # the blue "beer being ordered" row (beer_signal.py)


@dataclass(frozen=True)
class BeerRow:
    leds: int = 8
    colour: str = "blue"
    whole_row: bool = False               # True: the row dims all together (one PWM pin + transistor)


def _parse_ids(value, where: str) -> Tuple[Tuple[str, str], ...]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: usb must be a list of \"vvvv:pppp\" strings")
    ids = []
    for text in value:
        parts = str(text).strip().lower().split(":")
        if len(parts) != 2 or not all(len(p) == 4 and all(c in "0123456789abcdef" for c in p) for p in parts):
            raise ConfigError(f"{where}: {text!r} is not a USB id like \"2341:0042\"")
        ids.append((parts[0], parts[1]))
    return tuple(ids)


def _parse_group(raw: dict, where: str) -> Group:
    gid = str(raw.get("id", "")).strip()
    if not gid:
        raise ConfigError(f"{where}: id is missing")
    leds = raw.get("leds", 8)
    if not isinstance(leds, int) or isinstance(leds, bool) or not 0 <= leds <= 512:
        raise ConfigError(f"{where} ({gid}): leds must be a whole number from 0 to 512")
    return Group(id=gid, title=str(raw.get("title", gid)), usb=_parse_ids(raw.get("usb", []), f"{where} ({gid})"),
                 usb_serial=str(raw.get("usb_serial", "")).strip(), usb_port=str(raw.get("usb_port", "")).strip(),
                 leds=leds, colour=str(raw.get("colour", "")).strip())


def parse_config(data: dict) -> Config:
    if data.get("schema_version") != 1:
        raise ConfigError("schema_version must be 1")
    raw_groups = data.get("groups", [])
    if not isinstance(raw_groups, list) or not raw_groups:
        raise ConfigError("at least one [[groups]] entry is needed")
    if len(raw_groups) > MAX_GROUPS:
        raise ConfigError(f"at most {MAX_GROUPS} groups")
    groups = tuple(_parse_group(g, f"groups[{i}]") for i, g in enumerate(raw_groups))
    ids = [g.id for g in groups]
    if len(set(ids)) != len(ids):
        raise ConfigError("group ids must be different")
    activity = data.get("activity", {})
    quiet = float(activity.get("quiet_after_s", 1.5))
    decay = float(activity.get("decay_s", 1.0))
    floor_bps = float(activity.get("min_bytes_per_s", 0))
    if quiet <= 0 or decay <= 0 or floor_bps < 0:
        raise ConfigError("activity: quiet_after_s and decay_s must be above 0, min_bytes_per_s 0 or more")
    board = _parse_group({"id": "board", **data["board"]}, "board") if "board" in data else None
    beer_row = None
    if "beer_row" in data:
        raw = data["beer_row"]
        if not isinstance(raw, dict):
            raise ConfigError("beer_row must be a table ([beer_row])")
        leds = raw.get("leds", 8)
        if not isinstance(leds, int) or isinstance(leds, bool) or not 0 <= leds <= 64:
            raise ConfigError("beer_row: leds must be a whole number from 0 to 64")
        whole_row = raw.get("whole_row", False)
        if not isinstance(whole_row, bool):
            raise ConfigError("beer_row: whole_row must be true or false")
        beer_row = BeerRow(leds=leds, colour=str(raw.get("colour", "blue")), whole_row=whole_row)
    return Config(groups=groups, quiet_after_s=quiet, decay_s=decay, min_bytes_per_s=floor_bps, board=board,
                  beer_row=beer_row)


def load_config(path=DEFAULT_CONFIG) -> Config:
    """Read the data file. Anything under /dev, or anything that is not a regular file (a tty, a pipe),
    is refused before it is opened: --config must never become a way to open a port."""
    real = pathlib.Path(path).resolve()
    if str(real) == "/dev" or str(real).startswith("/dev/") or not real.is_file():
        raise ConfigError(f"refusing {path}: not a regular file outside /dev")
    try:
        with open(real, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    try:
        return parse_config(data)
    except ConfigError:
        raise
    except (TypeError, ValueError, AttributeError, KeyError) as exc:
        # A value of the wrong type (a string where a number goes, a group that is not a table):
        # a clean message and exit 2, not a traceback.
        raise ConfigError(f"{path}: a value has the wrong type: {exc}") from exc


# --------------------------------------------------------------------------------------------
# Which USB device belongs to which group (from /sys, read only)


@dataclass(frozen=True)
class UsbDevice:
    port: str          # the /sys/bus/usb/devices name, e.g. "3-1"
    vendor: str
    product: str
    serial: str
    bus: int
    dev: int


def scan_usb(sys_root: str = um.SYS_USB) -> List[UsbDevice]:
    """Every USB device the kernel lists, from /sys (reads text files only)."""
    out = []
    try:
        entries = sorted(pathlib.Path(sys_root).iterdir())
    except OSError:
        return out
    for entry in entries:
        try:
            vendor = (entry / "idVendor").read_text().strip().lower()
            product = (entry / "idProduct").read_text().strip().lower()
            bus = int((entry / "busnum").read_text())
            dev = int((entry / "devnum").read_text())
        except (OSError, ValueError):
            continue
        try:
            serial = (entry / "serial").read_text().strip()
        except OSError:
            serial = ""
        out.append(UsbDevice(entry.name, vendor, product, serial, bus, dev))
    return out


def _matches(group: Group, device: UsbDevice) -> bool:
    if (device.vendor, device.product) not in group.usb:
        return False
    if group.usb_serial and device.serial != group.usb_serial:
        return False
    if group.usb_port and device.port != group.usb_port:
        return False
    return True


@dataclass
class DeviceMap:
    by_device: Dict[Device, str] = field(default_factory=dict)      # (bus, dev) -> group id
    found: Dict[str, List[UsbDevice]] = field(default_factory=dict)   # group id -> its devices


def map_devices(config: Config, devices: Sequence[UsbDevice]) -> DeviceMap:
    """Each device goes to the first group it matches. EPICAC's own board is never mapped: the panel's
    own traffic must not light the panel."""
    result = DeviceMap(found={g.id: [] for g in config.groups})
    for device in devices:
        if config.board is not None and config.board.usb and _matches(config.board, device):
            continue
        for group in config.groups:
            if _matches(group, device):
                result.by_device[(device.bus, device.dev)] = group.id
                result.found[group.id].append(device)
                break
    return result


# --------------------------------------------------------------------------------------------
# Counting bytes from usbmon


def transfer_bytes(packet: um.Packet) -> int:
    """How many bytes of real communication one usbmon record shows, counted once per transfer:
    data coming in is counted when it completes, data going out when it is submitted, and a control
    request by its setup packet plus any data. Errors and empty
    polls count 0."""
    if packet.kind == "E" or (packet.kind == "C" and packet.status != 0):
        return 0
    if packet.xfer_type == 2:                                   # control
        return SETUP_BYTES + len(packet.data) if packet.kind == "S" else 0
    if packet.endpoint & um.DIR_IN:
        return len(packet.data) if packet.kind == "C" else 0
    return len(packet.data) if packet.kind == "S" else 0


class UsbActivity:
    """Reads /dev/usbmon0 and returns bytes per group since the last drain. Never raises for setup
    problems: ``error`` says what is wrong (usbmon not loaded, no permission)."""

    def __init__(self, config: Config, sys_root: str = um.SYS_USB, node: str = USBMON_ALL,
                 opener: Optional[Callable[[str], int]] = None, reader: Optional[Callable[[int, int], bytes]] = None,
                 scanner: Callable[[str], List[UsbDevice]] = scan_usb) -> None:
        self.config = config
        self.sys_root = sys_root
        self.node = node
        self._open = opener or um._open_readonly
        self._read = reader or os.read
        self._scan = scanner
        self.fd: Optional[int] = None
        self.map = DeviceMap(found={g.id: [] for g in config.groups})
        self.error = "not started"
        self._next_scan = 0.0

    def _ensure(self, now: float) -> None:
        if now >= self._next_scan:
            self._next_scan = now + RESCAN_S
            self.map = map_devices(self.config, self._scan(self.sys_root))
        if self.fd is not None:
            return
        try:
            self.fd = self._open(self.node)
            self.error = ""
        except FileNotFoundError:
            self.error = f"{self.node} missing: the usbmon module is not loaded (deploy/link-monitor/setup-usbmon.sh)"
        except PermissionError:
            self.error = f"no permission to read {self.node} (deploy/link-monitor/setup-usbmon.sh)"
        except OSError as exc:
            self.error = f"cannot read {self.node}: {exc.strerror or exc}"

    def drain(self, now: float) -> Dict[str, int]:
        self._ensure(now)
        counts: Dict[str, int] = {}
        if self.fd is None:
            return counts
        for _ in range(um.MAX_EVENTS_PER_DRAIN):
            try:
                raw = self._read(self.fd, um.READ_SIZE)
            except BlockingIOError:
                break
            except InterruptedError:
                continue
            except OSError as exc:
                if exc.errno == errno.EAGAIN:
                    break
                self.close()
                self.error = f"usbmon read failed: {exc.strerror or exc}"
                break
            if not raw:
                break
            packet = um.parse_packet(raw)
            if packet is None:
                continue
            group = self.map.by_device.get((packet.busnum, packet.devnum))
            if group is None:
                continue
            n = transfer_bytes(packet)
            if n:
                counts[group] = counts.get(group, 0) + n
        return counts

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None


# --------------------------------------------------------------------------------------------
# Activity level per group


class Meter:
    """Bytes per second for one group, smoothed, and the level (0..9) it shows."""

    def __init__(self, quiet_after_s: float, decay_s: float, min_bytes_per_s: float = 0.0) -> None:
        self.quiet_after_s = quiet_after_s
        self.decay_s = decay_s
        self.min_bytes_per_s = min_bytes_per_s
        self._rate = 0.0
        self._at: Optional[float] = None
        self.last_traffic: Optional[float] = None

    def add(self, now: float, nbytes: int) -> None:
        self._rate = self.rate(now) + nbytes / self.decay_s
        self._at = now
        if nbytes > 0:
            self.last_traffic = now

    def rate(self, now: float) -> float:
        if self._at is None:
            return 0.0
        return self._rate * math.exp(-max(0.0, now - self._at) / self.decay_s)

    def level(self, now: float) -> int:
        if self.last_traffic is None or now - self.last_traffic > self.quiet_after_s:
            return 0
        rate = self.rate(now)
        if rate < max(self.min_bytes_per_s, 1e-9):
            return 0
        return level_for_rate(rate)


def level_for_rate(bytes_per_s: float) -> int:
    """1 for any traffic up to 8 B/s, then one step per doubling: 16 B/s -> 2, 64 -> 4, 1 KB/s -> 8,
    2 KB/s and more -> 9. (The Mega's one-second report is about 25 B/s: level 2.)"""
    if bytes_per_s <= 0:
        return 0
    return max(1, min(MAX_LEVEL, 1 + int(math.floor(math.log2(max(bytes_per_s, 8.0) / 8.0)))))


# --------------------------------------------------------------------------------------------
# The blinking (the board sketch does the same; the preview shows it)


def flip_chance(level: int) -> float:
    """Chance that one light changes state in one 0.1 s step. Level 1 is a lazy twinkle, level 9 a
    busy flicker. Level 0: the group is dark."""
    if level <= 0:
        return 0.0
    return min(0.6, 0.04 + 0.06 * level)


class Panel:
    def __init__(self, config: Config, rng: Optional[random.Random] = None) -> None:
        self.config = config
        self.rng = rng or random.Random()
        self.lights: Dict[str, List[bool]] = {g.id: [False] * g.leds for g in config.groups}

    def step(self, levels: Dict[str, int]) -> Dict[str, List[bool]]:
        for group in self.config.groups:
            lights = self.lights[group.id]
            level = levels.get(group.id, 0)
            if level <= 0:
                lights[:] = [False] * len(lights)
                continue
            chance = flip_chance(level)
            for i in range(len(lights)):
                if self.rng.random() < chance:
                    lights[i] = not lights[i]
        return self.lights


def encode_frame(config: Config, levels: Dict[str, int], beer: Optional[bs.Signal] = None) -> bytes:
    """Proposed Pi -> board line: ``E`` and one level digit per group, in the data file's order.
    With the six groups in kitt/epicac.toml, ``E520000`` = CSB1 at 5, Mega at 2, the rest quiet.
    With a blue beer row, ``B`` and the beer signal's letter follow (``E520000Bq`` = orders queued);
    no signal yet is sent as ``Bu`` (unknown: the row stays off). Final once the owner picks the board."""
    digits = "".join(str(max(0, min(MAX_LEVEL, int(levels.get(g.id, 0))))) for g in config.groups)
    beer_part = ""
    if config.beer_row is not None:
        beer_part = "B" + (beer.letter if beer is not None else bs.LETTERS[bs.UNKNOWN])
    return f"E{digits}{beer_part}\n".encode("ascii")


# --------------------------------------------------------------------------------------------
# Command line: --status and the terminal preview


COLOURS = {"amber": "38;5;214", "red": "31", "green": "32", "white": "97", "warm-white": "38;5;230",
           "blue": "34", "yellow": "33", "orange": "38;5;208"}


def status_text(config: Config, source: UsbActivity) -> str:
    lines = [f"EPICAC: {len(config.groups)} groups, {sum(g.leds for g in config.groups)} lights"]
    for group in config.groups:
        found = source.map.found.get(group.id, [])
        if not group.usb:
            where = "not connected yet (no USB id in kitt/epicac.toml)"
        elif not found:
            where = "not plugged in (" + ", ".join(f"{v}:{p}" for v, p in group.usb) + ")"
        else:
            where = ", ".join(f"USB {d.port} (bus {d.bus} device {d.dev})" for d in found)
            if len(found) > 1:
                where += "  NOTE: more than one device matches; set usb_serial or usb_port"
        lines.append(f"  {group.id:<9} {group.leds:>3} lights  {where}")
    lines.append("usbmon: " + (source.error or f"reading {source.node}"))
    return "\n".join(lines)


SHADES = " ░▒▓█"


def render_beer_row(config: Config, signal: Optional[bs.Signal], t: float, colour: bool = True) -> str:
    row = config.beer_row
    if row is None:
        return ""
    sig = signal or bs.Signal(bs.UNKNOWN)
    cells = []
    for value in bs.row_brightness(sig, t, row.leds, row.whole_row):
        mark = SHADES[min(len(SHADES) - 1, int(round(value * (len(SHADES) - 1))))] if value > 0 else "·"
        cells.append(f"\x1b[{COLOURS.get(row.colour, '37')}m{mark}\x1b[0m" if colour and value > 0 else mark)
    label = sig.state + (" + NEW ORDER" if sig.new else "")
    return f"{'beer':<9} {' '.join(cells)}  {label}"


def render(config: Config, lights: Dict[str, List[bool]], levels: Dict[str, int], rates: Dict[str, float],
           colour: bool = True) -> str:
    rows = []
    for group in config.groups:
        code = COLOURS.get(group.colour, "37")
        cells = []
        for on in lights[group.id]:
            mark = "●" if on else "·"
            cells.append(f"\x1b[{code}m{mark}\x1b[0m" if colour and on else mark)
        rows.append(f"{group.id:<9} {' '.join(cells)}  L{levels.get(group.id, 0)} {rates.get(group.id, 0.0):7.0f} B/s")
    return "\n".join(rows)


class Simulated:
    """Made-up traffic for --simulate: bursts on random groups, so the look can be judged anywhere."""

    def __init__(self, config: Config, rng: random.Random) -> None:
        self.config, self.rng = config, rng
        self.busy: Dict[str, float] = {}
        self.error = ""
        self.node = "simulated"
        self.map = DeviceMap(found={g.id: [] for g in config.groups})

    def drain(self, now: float) -> Dict[str, int]:
        counts = {}
        for group in self.config.groups:
            if self.busy.get(group.id, 0.0) < now and self.rng.random() < 0.01:
                self.busy[group.id] = now + self.rng.uniform(1.0, 6.0)
            if self.busy.get(group.id, 0.0) >= now:
                counts[group.id] = int(self.rng.expovariate(1 / 40))
        return counts

    def close(self) -> None:
        pass


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m services.pi_services.epicac",
                                     description="EPICAC: lights that blink while KITT's devices talk (read only).")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="show which USB devices feed which group, then exit")
    mode.add_argument("--preview", action="store_true", help="draw the panel in this terminal (Ctrl-C stops)")
    parser.add_argument("--simulate", action="store_true", help="made-up traffic instead of usbmon")
    parser.add_argument("--no-colour", action="store_true")
    parser.add_argument("--duration", type=float, help="stop the preview after this many seconds")
    parser.add_argument("--data-dir", default=str(ku.DATA_DIR), help="where beer_queue.json is (read only)")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"epicac: {exc}", file=sys.stderr)
        return 2
    rng = random.Random()
    source = Simulated(config, rng) if args.simulate else UsbActivity(config)
    if not args.preview:
        source.drain(time.monotonic())
        print(status_text(config, source) if isinstance(source, UsbActivity) else "EPICAC: simulated traffic")
        source.close()
        return 0
    meters = {g.id: Meter(config.quiet_after_s, config.decay_s, config.min_bytes_per_s) for g in config.groups}
    panel = Panel(config, rng)
    watcher = bs.Watcher(args.data_dir) if config.beer_row is not None else None
    beer: Optional[bs.Signal] = None
    next_beer_poll = 0.0
    end = None if args.duration is None else time.monotonic() + args.duration
    try:
        sys.stdout.write("\x1b[2J")
        while end is None or time.monotonic() < end:
            now = time.monotonic()
            counts = source.drain(now)
            for gid, meter in meters.items():
                meter.add(now, counts.get(gid, 0))
            levels = {gid: m.level(now) for gid, m in meters.items()}
            rates = {gid: m.rate(now) for gid, m in meters.items()}
            if watcher is not None and now >= next_beer_poll:
                beer, next_beer_poll = watcher.poll(now), now + 0.5
            frame = render(config, panel.step(levels), levels, rates, colour=not args.no_colour)
            if config.beer_row is not None:
                frame += "\n" + render_beer_row(config, beer, now, colour=not args.no_colour) + "\x1b[K"
            note = source.error or f"source: {source.node}"
            sys.stdout.write(f"\x1b[H EPICAC  {encode_frame(config, levels, beer).decode().strip()}\x1b[K\n\n"
                             f"{frame}\n\n {note}\x1b[K\n")
            sys.stdout.flush()
            time.sleep(TICK_S)
    except KeyboardInterrupt:
        pass
    finally:
        source.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
