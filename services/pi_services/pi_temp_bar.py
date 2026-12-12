"""The Pi temperature LED bar: the Raspberry Pi's CPU temperature as a line of LEDs on the Arduino Mega.

The LEDs sit in one line, coolest first (owner, 2026-12-11: 2 blue, 2 green, 3 yellow, 3 red). They light
one by one as the Pi gets hotter, and the top lit LED blinks when it is very very hot. Which LED lights at
which temperature is in the data file kitt/pi_temp_bar.toml, not here.

This module only works things out: it reads the temperature from sysfs, turns it into a bar level (how many
LEDs are lit, and whether the top one blinks) with a little hysteresis so the bar doesn't flicker, and
turns the level into the one-letter command for the Mega. It never opens a serial port. mega_feed, the
Mega's only port owner, sends the letter (see firmware/arduino/kitt_mega, version 2 and later).

Bar letters, one byte each (lowercase, so they never collide with the lamp letters G B R F Y O or "?"):
    a .. m   0 .. 12 LEDs lit, steady        ("a" = none lit, "k" = 10 lit)
    n .. y   1 .. 12 LEDs lit, the top lit LED blinking   ("w" = 10 lit, top blinking)
    z        unknown: the Pi can't read its temperature. The Mega shows all off with LED 1 slow-blinking,
             which is also what it shows at power-up and after 5 s with no bar letter.

Run from the repo root to see what the bar would show (reads only the temperature file):

    python3 -m services.pi_services.pi_temp_bar                 # now
    python3 -m services.pi_services.pi_temp_bar --watch 2       # every 2 s, Ctrl+C to stop
    python3 -m services.pi_services.pi_temp_bar --temp 81.5     # a made-up temperature
    python3 -m services.pi_services.pi_temp_bar --table         # which LED lights when

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import math
import pathlib
import os
import re
import stat
import sys
import time
import tomllib
from dataclasses import dataclass
from typing import Callable, Optional, Sequence, Tuple

REPO = pathlib.Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO / "kitt" / "pi_temp_bar.toml"
SENSOR_PATH = pathlib.Path("/sys/class/thermal/thermal_zone0/temp")   # millidegrees C

MAX_LEDS = 12                     # bar pins kitt_mega 2 reserves; the letters cover 0..12
STEADY_LETTERS = "abcdefghijklm"  # index = LEDs lit
BLINK_LETTERS = "nopqrstuvwxy"    # index + 1 = LEDs lit, top one blinking
UNKNOWN_LETTER = "z"
BAR_LETTERS = frozenset(STEADY_LETTERS + BLINK_LETTERS + UNKNOWN_LETTER)

# Colours in the order they may appear along the line: blue and green (either order) before yellow before red.
COLOUR_RANK = {"blue": 0, "green": 0, "yellow": 1, "red": 2}
SANE_C = (0.0, 125.0)             # outside this (0 included) is a broken sensor: a Pi 5 indoors is never at 0 C
MAX_HYSTERESIS_C = 10.0

_BAR_PINS_RE = re.compile(r"\bbar\s+(\d+(?:,\d+)*)\b")


class ConfigError(ValueError):
    """The bar's data file is missing, unreadable or doesn't make sense."""


@dataclass(frozen=True)
class BarConfig:
    colours: Tuple[str, ...]      # one per LED, LED 1 first
    on_at_c: Tuple[float, ...]    # the temperature each LED lights at, strictly rising
    blink_at_c: float             # the top lit LED blinks at this and above
    hysteresis_c: float           # a lit LED goes dark only this far below its value

    @property
    def count(self) -> int:
        return len(self.on_at_c)


@dataclass(frozen=True)
class Level:
    lit: int                      # LEDs lit, from LED 1
    blink: bool = False           # the top lit LED blinks


# ---- the data file ----------------------------------------------------------------------------------
def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{where} must be a number of degrees C, not {value!r}")
    return float(value)


def parse_config(data: dict) -> BarConfig:
    """Check the parsed data file and return the bar it describes. Raises ConfigError."""
    if not isinstance(data, dict):
        raise ConfigError("the data file must be a TOML table")
    unknown = set(data) - {"blink_at_c", "hysteresis_c", "band"}
    if unknown:
        raise ConfigError(f"unknown setting(s): {', '.join(sorted(unknown))}")
    for key in ("blink_at_c", "hysteresis_c", "band"):
        if key not in data:
            raise ConfigError(f"missing setting: {key}")
    blink_at = _number(data["blink_at_c"], "blink_at_c")
    hysteresis = _number(data["hysteresis_c"], "hysteresis_c")
    if not 0.0 <= hysteresis <= MAX_HYSTERESIS_C:
        raise ConfigError(f"hysteresis_c must be between 0 and {MAX_HYSTERESIS_C:g}, not {hysteresis:g}")
    bands = data["band"]
    if not isinstance(bands, list) or not bands:
        raise ConfigError("there must be at least one [[band]]")

    colours = []
    on_at = []
    last_rank = -1
    for number, band in enumerate(bands, start=1):
        where = f"band {number}"
        if not isinstance(band, dict):
            raise ConfigError(f"{where} must be a [[band]] table")
        unknown = set(band) - {"colour", "on_at_c"}
        if unknown:
            raise ConfigError(f"{where}: unknown setting(s): {', '.join(sorted(unknown))}")
        colour = band.get("colour")
        if colour not in COLOUR_RANK:
            raise ConfigError(f"{where}: colour must be one of {', '.join(COLOUR_RANK)}, not {colour!r}")
        if COLOUR_RANK[colour] < last_rank:
            raise ConfigError(f"{where}: {colour} can't come after a hotter colour "
                              "(the line is blue/green, then yellow, then red)")
        last_rank = COLOUR_RANK[colour]
        temps = band.get("on_at_c")
        if not isinstance(temps, list) or not temps:
            raise ConfigError(f"{where} ({colour}): on_at_c must list at least one temperature")
        for temp in temps:
            on_at.append(_number(temp, f"{where} ({colour}) on_at_c"))
            colours.append(colour)

    if len(on_at) > MAX_LEDS:
        raise ConfigError(f"{len(on_at)} LEDs, but the bar has at most {MAX_LEDS}")
    for i in range(1, len(on_at)):
        if on_at[i] <= on_at[i - 1]:
            raise ConfigError(f"LED {i + 1} lights at {on_at[i]:g} C, which must be above LED {i}'s "
                              f"{on_at[i - 1]:g} C (the LEDs light in order along the line)")
    if blink_at < on_at[-1]:
        raise ConfigError(f"blink_at_c ({blink_at:g}) must be at or above the top LED's {on_at[-1]:g} C")
    return BarConfig(tuple(colours), tuple(on_at), blink_at, hysteresis)


def not_a_plain_file(path: pathlib.Path) -> str:
    """Why ``path`` must not be opened, or "" if it is an ordinary file. Checked before opening, so a device
    node such as /dev/ttyACM0 (opening a serial port can reset the board) is never opened by mistake.
    This guards against a wrong path, not an attacker: a file swapped for a device between this check and the
    open isn't covered (and no open flag could stop that open from reaching the device)."""
    try:
        real = pathlib.Path(os.path.realpath(path))
        if real == pathlib.Path("/dev") or pathlib.Path("/dev") in real.parents:
            return f"{path} is under /dev: not opened"
        if not stat.S_ISREG(os.stat(real).st_mode):
            return f"{path} is not an ordinary file: not opened"
    except OSError as exc:
        return f"cannot read {path}: {exc}"
    return ""


def load_config(path: pathlib.Path = CONFIG_PATH) -> BarConfig:
    """Read and check the data file. Raises ConfigError. Never opens anything but an ordinary file."""
    path = pathlib.Path(path)
    refused = not_a_plain_file(path)
    if refused:
        raise ConfigError(refused)
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, ValueError) as exc:   # ValueError covers TOMLDecodeError and a file that isn't UTF-8
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    try:
        return parse_config(data)
    except ConfigError as exc:
        raise ConfigError(f"{path.name}: {exc}") from None


# ---- the temperature -----------------------------------------------------------------------------
def read_temp_c(path: pathlib.Path = SENSOR_PATH) -> Optional[float]:
    """The Pi's temperature in degrees C, or None if it can't be read or makes no sense (0 C or below, or
    above 125 C). Never opens anything but an ordinary file (sysfs attributes are ordinary files)."""
    if not_a_plain_file(pathlib.Path(path)):
        return None
    try:
        text = pathlib.Path(path).read_text(encoding="ascii").strip()
        milli = int(text)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    temp = milli / 1000.0
    if not SANE_C[0] < temp <= SANE_C[1]:
        return None
    return temp


# ---- the bar --------------------------------------------------------------------------------------
class TempBar:
    """Turns temperatures into bar levels. Remembers the last level, for the hysteresis."""

    def __init__(self, config: BarConfig) -> None:
        self.config = config
        self._level: Optional[Level] = None

    @property
    def level(self) -> Optional[Level]:
        """The last level worked out, or None (unknown) before the first reading or after a failed one."""
        return self._level

    def update(self, temp_c: Optional[float]) -> Optional[Level]:
        """The level for this reading. None (unknown) if the temperature couldn't be read.

        An LED lights when the temperature reaches its value, and goes dark only when it drops
        hysteresis_c below it. Blinking starts at blink_at_c and stops hysteresis_c below it."""
        if temp_c is None or not math.isfinite(temp_c) or not SANE_C[0] < temp_c <= SANE_C[1]:
            self._level = None   # unreadable, or a reading no Pi 5 gives (0 C or below): unknown, never a cool bar
            return None
        cfg = self.config
        up = sum(1 for t in cfg.on_at_c if temp_c >= t)                       # lit going up
        keep = sum(1 for t in cfg.on_at_c if temp_c >= t - cfg.hysteresis_c)  # still lit going down
        if self._level is None:
            lit = up
            was_blinking = False
        else:
            lit = min(max(self._level.lit, up), keep)
            was_blinking = self._level.blink
        blink_from = cfg.blink_at_c - cfg.hysteresis_c if was_blinking else cfg.blink_at_c
        blink = lit > 0 and temp_c >= blink_from
        self._level = Level(lit, blink)
        return self._level

    def letter(self, temp_c: Optional[float]) -> str:
        """update(), then the letter to send to the Mega."""
        return encode(self.update(temp_c))


class BarSource:
    """What mega_feed calls: the next bar letter to send, worked out from the data file and the sensor.

    next_letter() never raises. It returns None only when the Mega's firmware has no bar (nothing to send);
    otherwise a letter, which is "z" (unknown) whenever something is wrong: the data file can't be read, has
    more LEDs than the firmware's bar pins, or the temperature can't be read. ``problem`` then says why, in
    words for KITT LINK ("" when all is well). The data file is read again when it changes on disk, so an
    edited threshold takes effect without restarting mega_feed.
    """

    def __init__(self, config_path: pathlib.Path = CONFIG_PATH, sensor_path: pathlib.Path = SENSOR_PATH,
                 read: Callable[[pathlib.Path], Optional[float]] = read_temp_c) -> None:
        self.config_path = pathlib.Path(config_path)
        self.sensor_path = pathlib.Path(sensor_path)
        self._read = read
        self._loaded = False
        self._stamp: Optional[Tuple[int, int]] = None   # (mtime_ns, size) of the data file last loaded
        self._bar: Optional[TempBar] = None
        self._config_problem = ""
        self.problem = ""
        self.temp_c: Optional[float] = None
        self.level: Optional[Level] = None

    @property
    def config(self) -> Optional[BarConfig]:
        return self._bar.config if self._bar is not None else None

    def _load(self) -> None:
        try:
            st = self.config_path.stat()
            stamp: Optional[Tuple[int, int]] = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if self._loaded and stamp == self._stamp:
            return
        try:
            self._bar = TempBar(load_config(self.config_path))
            self._config_problem = ""
        except Exception as exc:   # whatever went wrong, never keep the old thresholds or lose the reason
            self._bar = None
            self._config_problem = str(exc) if isinstance(exc, ConfigError) else f"cannot read {self.config_path}: {exc}"
        self._loaded = True        # recorded only once this attempt has set _bar and _config_problem
        self._stamp = stamp

    def next_letter(self, bar_pins: Optional[Sequence[int]]) -> Optional[str]:
        """The letter to send now, for firmware whose READY line listed ``bar_pins`` (parse_bar_pins);
        None if it listed none. Never raises."""
        try:
            if bar_pins is None:
                self.problem = fit_problem(self.config or _ANY, None)
                return None
            self._load()
            self.temp_c, self.level = None, None
            if self._bar is None:
                self.problem = self._config_problem
                return UNKNOWN_LETTER
            fit = fit_problem(self._bar.config, bar_pins)
            if fit:
                self.problem = fit
                return UNKNOWN_LETTER
            self.temp_c = self._read(self.sensor_path)
            self.level = self._bar.update(self.temp_c)
            self.problem = "" if self.temp_c is not None else f"can't read the Pi's temperature ({self.sensor_path})"
            return encode(self.level)
        except Exception as exc:   # never into mega_feed's reader loop
            self.problem = f"temperature bar: {exc}"
            self.level = None
            return UNKNOWN_LETTER


_ANY = BarConfig(("blue",), (0.0,), 0.0, 0.0)   # stands in for a config when only the firmware matters


def encode(level: Optional[Level]) -> str:
    """The one-letter Mega command for a level (None = unknown)."""
    if level is None:
        return UNKNOWN_LETTER
    if not 0 <= level.lit <= MAX_LEDS:
        raise ValueError(f"a bar level has 0 to {MAX_LEDS} LEDs lit, not {level.lit}")
    if level.blink and level.lit > 0:
        return BLINK_LETTERS[level.lit - 1]
    return STEADY_LETTERS[level.lit]


def decode(letter: str) -> Optional[Level]:
    """The level a bar letter asks for (None = unknown). Raises ValueError for anything else."""
    if len(letter) == 1:
        if letter in STEADY_LETTERS:
            return Level(STEADY_LETTERS.index(letter), False)
        if letter in BLINK_LETTERS:
            return Level(BLINK_LETTERS.index(letter) + 1, True)
        if letter == UNKNOWN_LETTER:
            return None
    raise ValueError(f"not a bar letter: {letter!r}")


def parse_bar_pins(ready_line: str) -> Optional[Tuple[int, ...]]:
    """The bar's Mega pins from a READY line (``... lamp 33,32,31 bar 2,3,4`` gives (2, 3, 4)), LED 1 first.
    None if the firmware has no bar (kitt_mega 1, mega_io)."""
    match = _BAR_PINS_RE.search(ready_line)
    if match is None:
        return None
    return tuple(int(pin) for pin in match.group(1).split(","))


def fit_problem(config: BarConfig, bar_pins: Optional[Sequence[int]]) -> str:
    """Why the bar can't be shown on this firmware, or "" if it can."""
    if bar_pins is None:
        return "the Mega's firmware has no temperature bar (it needs kitt_mega 2 or later)"
    if config.count > len(bar_pins):
        return (f"the data file has {config.count} LEDs but the firmware drives only {len(bar_pins)} bar pins")
    return ""


# ---- words for people -----------------------------------------------------------------------------
def describe(level: Optional[Level], config: BarConfig) -> str:
    """'6 of 10 lit (blue 2, green 2, yellow 2)', '... top red blinking', or 'unknown ...'."""
    if level is None:
        return "unknown (temperature not readable): all off, LED 1 slow-blinking"
    if level.lit == 0:
        return f"0 of {config.count} lit"
    counts: list = []
    for colour in config.colours[:level.lit]:
        if counts and counts[-1][0] == colour:
            counts[-1][1] += 1
        else:
            counts.append([colour, 1])
    parts = ", ".join(f"{colour} {n}" for colour, n in counts)
    text = f"{level.lit} of {config.count} lit ({parts})"
    if level.blink:
        text += f", top {config.colours[level.lit - 1]} blinking"
    return text


def bar_text(level: Optional[Level], config: BarConfig) -> str:
    """The bar as text, LED 1 on the left: a lit LED is its colour's capital letter, a dark one '-', a
    blinking one '*'. Unknown is '?' then dashes."""
    if level is None:
        return "?" + "-" * (config.count - 1)
    cells = []
    for i, colour in enumerate(config.colours):
        if i < level.lit:
            cells.append("*" if level.blink and i == level.lit - 1 else colour[0].upper())
        else:
            cells.append("-")
    return "".join(cells)


def table(config: BarConfig) -> str:
    lines = ["LED  colour  lights at"]
    for i, (colour, temp) in enumerate(zip(config.colours, config.on_at_c), start=1):
        when = "always (while running)" if temp <= 0.0 else f"{temp:g} C"
        lines.append(f"{i:>3}  {colour:<6}  {when}")
    lines.append(f"Top lit LED blinks at {config.blink_at_c:g} C and above. "
                 f"Hysteresis {config.hysteresis_c:g} C.")
    return "\n".join(lines)


def _line(temp: Optional[float], bar: TempBar) -> str:
    level = bar.update(temp)
    shown = "unreadable" if temp is None else f"{temp:5.1f} C"
    return f"{shown}  [{bar_text(level, bar.config)}]  {describe(level, bar.config)}  (letter {encode(level)})"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Show what the Pi temperature LED bar would light. "
                                                 "Reads the temperature only; never opens a port.")
    parser.add_argument("--config", type=pathlib.Path, default=CONFIG_PATH, help="the bar's data file")
    parser.add_argument("--sensor", type=pathlib.Path, default=SENSOR_PATH, help="temperature file (millidegrees C)")
    parser.add_argument("--temp", type=float, default=None, help="use this temperature instead of the sensor")
    parser.add_argument("--watch", type=float, default=None, metavar="S", help="repeat every S seconds")
    parser.add_argument("--table", action="store_true", help="print which LED lights at which temperature")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"pi_temp_bar: {exc}", file=sys.stderr)
        return 2
    if args.table:
        print(table(config))
        return 0
    bar = TempBar(config)
    if args.temp is not None:
        print(_line(args.temp, bar))
        return 0
    try:
        while True:
            print(_line(read_temp_c(args.sensor), bar), flush=True)
            if args.watch is None:
                return 0
            time.sleep(max(args.watch, 0.2))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
