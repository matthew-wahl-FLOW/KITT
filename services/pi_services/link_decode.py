"""Plain-English meanings for the lines on KITT's serial links, for the KITT Link Monitor.

``describe(link, direction, line)`` turns one line into a short meaning, a category and a noise
flag. ``LastSeen`` keeps the few facts the monitor's header shows (track power, loco 6313, last
RFID tag, last CSB1 restart). These are what was last seen on the link, not live truth: a board
can change state without saying so, and nothing is seen while no tapped program holds the port.

This module only reads text. It reuses the reply parsers in dccex_serial and never imports a
transport or opens a device.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from services.pi_services.dccex_serial import parse_power, parse_sensor_event, parse_sensor_list

WATCH_LOCO = 6313

# Categories. The monitor colours by direction and dims "noise".
POWER = "power"
LOCO = "loco"
ESTOP = "estop"
EXRAIL = "exrail"
FUNCTION = "function"
TURNOUT = "turnout"
SENSOR = "sensor"
RESTART = "restart"
ERROR = "error"
DIAG = "diag"
TAG = "tag"
READER = "reader"      # bytes the RFID reader sent the Mega, forwarded by the Mega
LINK = "link"
OTHER = "other"


@dataclass(frozen=True)
class Meaning:
    text: str
    kind: str = OTHER
    noise: bool = False


_POWER_CMD_RE = re.compile(r"^<([01])(?: (MAIN|PROG|JOIN|[A-H]))?>$")
_POWER_REPLY_RE = re.compile(r"^<p([012])(?: (MAIN|PROG|JOIN|[A-H]))?>$")
_LOCO_RE = re.compile(r"^<l (\d{1,5}) (-?\d{1,3}) (\d{1,3}) (\d{1,10})>$")
_FUNC_RE = re.compile(r"^<F (\d{1,5}) (\d{1,2}) ([01])>$")
_TURNOUT_RE = re.compile(r"^<H (\d{1,5}) ([01])>$")
_EXRAIL_RE = re.compile(r"^</ ?(START|FREE|RESERVE|KILL|PAUSE|RESUME|LATCH|UNLATCH)(?: (.*))?>$")
_THROTTLE_RE = re.compile(r"^<t (\d{1,5}) (-?\d{1,3}) ([01])>$")
_TAG_RE = re.compile(r"^TAG ([0-9A-Fa-f]{10})$")
_PROG_READ_RE = re.compile(r"^<r (-?\d{1,5})>$")
_OCC_RE = re.compile(r"^OCC ([A-Za-z][A-Za-z0-9_-]{0,31}) (OCCUPIED|CLEAR)$")
_BYTES_RE = re.compile(r"^BYTES:((?:\s+[0-9A-Fa-f]{2})+)\s*$")
_STX, _ETX = 0x02, 0x03

# The track-power lamp on the Mega (firmware/arduino/kitt_mega): letters mega_feed sends, replies the Mega prints.
_LAMP_LETTERS = {
    "G": "green steady (track power on)",
    "B": "green blinking (track power on, train running)",
    "R": "red steady (track power off)",
    "F": "red flashing (track power unknown)",
    "Y": "yellow steady (track short)",
    "O": "dark",
}
_LAMP_REPLIES = {"green": "G", "blink": "B", "red": "R", "flash": "F", "yellow": "Y", "dark": "O"}
_BAD_RE = re.compile(r"^BAD (0x[0-9A-Fa-f]{2})$")
# The Pi temperature bar (kitt_mega 2, docs/pi-temp-bar.md): a..m steady, n..y top blinking, z unknown.
_BAR_STEADY, _BAR_BLINK = "abcdefghijklm", "nopqrstuvwxy"
_BAR_OK_RE = re.compile(r"^OK bar (?:(\d{1,2})( blink)?|unknown)$")
# A PCA9685 LED board on the Mega's I2C (kitt_mega): "FAULT bar i2c 0x43 no_answer", "OK bar i2c 0x43".
_BOARD_RE = re.compile(r"^(FAULT|OK) ([a-z_]+) i2c 0x([0-9A-Fa-f]{2})(?: ([a-z_]+))?$")
_LIGHTS_TX_RE = re.compile(r"^L([0-3]{2,32})$")
_LIGHTS_OK_RE = re.compile(r"^OK lights ([0-3]{2,32})$")
_LIGHT_WORDS = {"0": "off", "1": "steady", "2": "fast blink", "3": "unknown"}


def _lights_words(digits: str) -> str:
    """'1033...' -> 'block 1: sensor steady, logic off; block 2: ...' (lights 2 and 3 of each block, in order)."""
    pairs = [digits[i:i + 2] for i in range(0, len(digits) - 1, 2)]
    return "; ".join(f"block {n}: sensor {_LIGHT_WORDS[p[0]]}, logic {_LIGHT_WORDS[p[1]]}"
                     for n, p in enumerate(pairs, start=1))


_BOARD_REASONS = {"no_answer": "it does not answer", "refused": "it refused the data", "timeout": "the I2C bus timed out",
                  "bus_error": "I2C bus error",
                  "reset": "it had lost its settings (a power cut?) and is being set up again"}


def _bar_words(lit: Optional[int], blink: bool = False) -> str:
    if lit is None:
        return "unknown (LED 1 slow-blinking)"
    words = f"{lit} LED{'s' if lit != 1 else ''} lit"
    return words + (", the top one blinking (very hot)" if blink else "")

_RFID_ERRORS = {
    "frame_length": "a tag frame had the wrong length",
    "checksum": "a tag frame failed its checksum",
    "frame_overflow": "a tag frame was too long",
}


@dataclass(frozen=True)
class LocoState:
    cab: int
    forward: bool
    speed_step: int      # 0 = stopped; DCC 128-step speed 1..126
    estop: bool
    functions: int       # bit n = function n on

    def describe(self) -> str:
        if self.estop:
            motion = "EMERGENCY STOPPED"
        elif self.speed_step == 0:
            motion = "stopped"
        else:
            motion = f"speed {self.speed_step}/126"
        on = [f"F{n}" for n in range(29) if self.functions >> n & 1]
        funcs = " ".join(on) if on else "no functions"
        return f"{'FWD' if self.forward else 'REV'} {motion}, {funcs}"


def parse_loco(line: str) -> Optional[LocoState]:
    """'<l cab reg speedbyte functmap>'. Speed byte: bit 7 is forward, the rest is 0 stop, 1 e-stop,
    2..127 for speed steps 1..126."""
    match = _LOCO_RE.match(line)
    if not match:
        return None
    speed_byte = int(match.group(3))
    if not 0 <= speed_byte <= 255:
        return None
    raw = speed_byte & 0x7F
    return LocoState(cab=int(match.group(1)), forward=bool(speed_byte & 0x80),
                     speed_step=max(0, raw - 1), estop=raw == 1, functions=int(match.group(4)))


def _district(name: Optional[str]) -> str:
    return name if name else "all tracks"


def describe_csb1(direction: str, line: str) -> Meaning:
    line = line.strip()
    to_board = direction in ("tx", "refused")

    match = _POWER_CMD_RE.match(line)
    if match and to_board:
        state = "ON" if match.group(1) == "1" else "OFF"
        return Meaning(f"turn track power {state} ({_district(match.group(2))})", POWER)

    power = parse_power(line)
    if power:
        return Meaning(f"track power is {power}", POWER)
    match = _POWER_REPLY_RE.match(line)
    if match:
        state = {"0": "OFF", "1": "ON", "2": "ON (JOIN)"}[match.group(1)]
        return Meaning(f"track power {state}: {_district(match.group(2))}", POWER)

    if line == "<!>":
        return Meaning("EMERGENCY STOP all locos", ESTOP)

    loco = parse_loco(line)
    if loco:
        # The CSB1's report of a loco it knows (after a command to it, or after <!> for every loco it
        # remembers). It says nothing about which loco a lap or a throttle is driving.
        return Meaning(f"status of loco {loco.cab} (CSB1 report): {loco.describe()}", LOCO)

    match = _THROTTLE_RE.match(line)
    if match:
        return Meaning(f"throttle loco {match.group(1)} speed {match.group(2)} "
                       f"{'FWD' if match.group(3) == '1' else 'REV'}", LOCO)

    match = _EXRAIL_RE.match(line)
    if match:
        verb, arg = match.group(1), (match.group(2) or "").strip()
        if verb == "KILL" and arg == "ALL":
            return Meaning("EX-RAIL: kill all running tasks", EXRAIL)
        if verb == "START":
            return Meaning(f"EX-RAIL: start route/sequence {arg}", EXRAIL)
        if verb == "FREE":
            return Meaning(f"EX-RAIL: free block {arg}", EXRAIL)
        return Meaning(f"EX-RAIL: {verb.lower()} {arg}".rstrip(), EXRAIL)

    match = _FUNC_RE.match(line)
    if match:
        return Meaning(f"loco {match.group(1)} F{match.group(2)} {'ON' if match.group(3) == '1' else 'OFF'}",
                       FUNCTION)

    match = _TURNOUT_RE.match(line)
    if match:
        return Meaning(f"turnout {match.group(1)} {'THROWN' if match.group(2) == '1' else 'CLOSED'}", TURNOUT)

    if line.startswith("<iDCC-EX"):
        return Meaning(f"CSB1 started/restarted: {line[2:-1].strip()}", RESTART)

    if line == "<R>" and to_board:
        return Meaning("read the loco address on the PROG track", LOCO)
    match = _PROG_READ_RE.match(line)
    if match and not to_board:
        cab = int(match.group(1))
        return Meaning(f"PROG track loco address: {cab}" if cab > 0
                       else "PROG track: no loco answered the address read", LOCO)

    if line == "<X>":
        return Meaning("CSB1 error: last command not understood or failed", ERROR)

    if line.startswith("<") and line.endswith("…"):
        body = line[1:-1].lstrip("*").strip()
        return Meaning(f"cut off by the next message: {body}" if body else "cut off by the next message",
                       DIAG, noise=not body.upper().startswith(("TRACK", "ERROR", "OVERLOAD")))

    if line.startswith("<*") and line.endswith(">"):
        body = line[2:-1].rstrip("*").strip()
        return Meaning(f"diagnostic: {body}", DIAG, noise=True)

    if line == "<Q>":
        return Meaning("ask for all sensor states", SENSOR, noise=True)
    if line == "<S>":
        return Meaning("ask for the defined-sensor list", SENSOR, noise=True)
    sensor = parse_sensor_event(line)
    if sensor:
        return Meaning(f"sensor {sensor[0]} {sensor[1]}", SENSOR)
    listed = parse_sensor_list(line)
    if listed:
        return Meaning(f"sensor {listed[0]} defined on vpin {listed[1]}", SENSOR, noise=True)

    return Meaning("", OTHER)


def describe_reader_bytes(data: bytes) -> str:
    """What raw reader bytes say. The Grove 125 kHz reader (RDM6300 style) sends STX, 10 ASCII hex
    ID characters, 2 ASCII hex checksum characters (XOR of the five ID bytes), ETX."""
    start = data.find(bytes([_STX]))
    end = data.find(bytes([_ETX]), start + 1) if start >= 0 else -1
    if start < 0 or end < 0:
        return f"reader → Mega: {len(data)} byte(s), no complete tag frame"
    payload = data[start + 1:end].replace(b"\r", b"").replace(b"\n", b"")
    try:
        text = payload.decode("ascii")
        values = bytes.fromhex(text) if len(text) == 12 else None
    except (UnicodeDecodeError, ValueError):
        values = None
    if values is None:
        return f"reader → Mega: tag frame with a bad payload ({len(payload)} characters)"
    check = 0
    for b in values[:5]:
        check ^= b
    verdict = "checksum ok" if check == values[5] else f"checksum BAD (sent {values[5]:02X}, expected {check:02X})"
    return f"reader → Mega: tag frame {text[:10].upper()}, {verdict}"


def describe_rfid(direction: str, line: str) -> Meaning:
    line = line.strip()
    if direction in ("tx", "refused"):
        if line in _LAMP_LETTERS:
            return Meaning(f"track-power lamp: {_LAMP_LETTERS[line]}", POWER)
        if line == "?":
            return Meaning("ask the Mega which firmware it runs", OTHER)
        lights = _LIGHTS_TX_RE.match(line)
        if lights:
            return Meaning(f"block lights: {_lights_words(lights.group(1))}", DIAG)
        if len(line) == 1 and line in _BAR_STEADY:
            return Meaning(f"Pi temperature bar: {_bar_words(_BAR_STEADY.index(line))}", DIAG)
        if len(line) == 1 and line in _BAR_BLINK:
            return Meaning(f"Pi temperature bar: {_bar_words(_BAR_BLINK.index(line) + 1, True)}", DIAG)
        if line == "z":
            return Meaning(f"Pi temperature bar: {_bar_words(None)}", DIAG)
    if direction == "rx":
        if line.startswith("OK ") and line[3:] in _LAMP_REPLIES:
            return Meaning(f"lamp shows {_LAMP_LETTERS[_LAMP_REPLIES[line[3:]]]}", POWER)
        board = _BOARD_RE.match(line)
        if board:
            what, name, addr, reason = board.groups()
            if what == "FAULT":
                why = _BOARD_REASONS.get(reason or "", reason or "unknown reason")
                return Meaning(f"{name} LED board (0x{addr.upper()}) fault: {why}; its lights are off until it answers",
                               ERROR)
            return Meaning(f"{name} LED board (0x{addr.upper()}) answers again; its lights are back", DIAG)
        lights_ok = _LIGHTS_OK_RE.match(line)
        if lights_ok:
            return Meaning(f"block lights show {_lights_words(lights_ok.group(1))}", DIAG)
        if line == "WATCHDOG lights":
            return Meaning("block lights watchdog: no update from the Pi for 5 s; every light unknown, "
                           "the Pi-lost lights blinking", DIAG)
        if line == "BAD lights":
            return Meaning("the Mega refused a block-lights line (not exactly L + 12 digits); lights unchanged",
                           ERROR)
        bar = _BAR_OK_RE.match(line)
        if bar:
            lit = int(bar.group(1)) if bar.group(1) is not None else None
            return Meaning(f"temperature bar shows {_bar_words(lit, bool(bar.group(2)))}", DIAG)
        if line == "WATCHDOG bar":
            return Meaning("temperature bar watchdog: no letter for 5 s, now unknown", DIAG)
        if line == "WATCHDOG flash":
            return Meaning("lamp watchdog: no letter for 3 s, now red flashing (unknown)", POWER)
        bad = _BAD_RE.match(line)
        if bad:
            return Meaning(f"the Mega did not understand a byte from the Pi ({bad.group(1)})", ERROR)
    raw = _BYTES_RE.match(line) if direction == "rx" else None
    if raw:
        return Meaning(describe_reader_bytes(bytes(int(h, 16) for h in raw.group(1).split())), READER)
    occ = _OCC_RE.match(line)
    if occ:
        state = "occupied" if occ.group(2) == "OCCUPIED" else "clear"
        return Meaning(f"block detector {occ.group(1)} reports {state}", SENSOR)
    match = _TAG_RE.match(line)
    if match:
        return Meaning(f"tag {match.group(1).upper()} read", TAG)
    if line.startswith("READY"):
        return Meaning(f"Mega started/restarted ({line[5:].strip() or 'ready'})", RESTART)
    if line.startswith("ERR"):
        code = line[3:].strip()
        return Meaning(f"reader error: {_RFID_ERRORS.get(code, code or 'unknown')}", ERROR)
    if not line:
        return Meaning("", OTHER, noise=True)
    return Meaning("", OTHER)


_LINK_EVENTS = {
    "open": "port opened",
    "close": "port closed",
    "linkdown": "LINK DOWN",
}


def describe(link: str, direction: str, line: str, note: str = "") -> Meaning:
    """The meaning of one tapped event."""
    if direction in _LINK_EVENTS:
        text = _LINK_EVENTS[direction]
        if line and not line.startswith("("):
            text += f" {line}" if direction != "linkdown" else f" while sending {line}"
        if note:
            text += f": {note}"
        return Meaning(text, LINK)
    meaning = describe_rfid(direction, line) if link == "rfid" else describe_csb1(direction, line)
    if direction == "refused":
        reason = f" ({note})" if note else ""
        what = meaning.text or "command"
        return Meaning(f"REFUSED, not sent: {what}{reason}", meaning.kind)
    return meaning


@dataclass
class Fact:
    value: str
    ts: float


@dataclass
class LastSeen:
    """Header facts. Updated only from what the board said (rx), except where noted."""

    power: Optional[Fact] = None
    loco: Optional[Fact] = None
    tag: Optional[Fact] = None
    csb1_restart: Optional[Fact] = None
    estop_sent: Optional[Fact] = None
    links: dict = field(default_factory=dict)   # link -> Fact("open"/"closed"/"LINK DOWN")
    power_tracks: dict = field(default_factory=dict)   # "" (all tracks) or a track -> "ON"/"OFF"

    def _power_text(self) -> str:
        """One power word for the header. The CSB1 answers a power change with a burst such as
        <p1 A> <p1 B> <p1> <p1 MAIN> <p1 PROG>; a bare <p1>/<p0> covers every track, so the burst
        reads "ON", not "ON PROG". Tracks that differ are listed: "ON, PROG OFF"."""
        states = set(self.power_tracks.values())
        if len(states) == 1:
            state = states.pop()
            tracks = [t for t in self.power_tracks if t]
            return state if "" in self.power_tracks else f"{state} {' '.join(tracks)}"
        overall = self.power_tracks.get("")
        parts = [overall] if overall else []
        parts += [f"{t} {v}" for t, v in self.power_tracks.items() if t and v != overall]
        return ", ".join(parts)

    def update(self, link: str, direction: str, line: str, ts: float) -> None:
        line = line.strip()
        if direction in ("open", "close", "linkdown"):
            self.links[link] = Fact({"open": "open", "close": "closed", "linkdown": "LINK DOWN"}[direction], ts)
            return
        if link == "csb1" and direction == "tx" and line == "<!>":
            self.estop_sent = Fact("e-stop sent", ts)
            return
        if direction != "rx":
            return
        if link == "csb1":
            power = parse_power(line)
            match = _POWER_REPLY_RE.match(line)
            if power or match:
                state = power or {"0": "OFF", "1": "ON", "2": "ON"}[match.group(1)]
                track = "" if power or not match.group(2) else match.group(2)
                if not track:
                    self.power_tracks = {}
                self.power_tracks[track] = state
                self.power = Fact(self._power_text(), ts)
            elif line.startswith("<iDCC-EX"):
                self.csb1_restart = Fact("restart seen", ts)
                self.power_tracks = {}
                self.power = Fact("unknown (CSB1 restarted)", ts)
            else:
                loco = parse_loco(line)
                if loco and loco.cab == WATCH_LOCO:
                    self.loco = Fact(loco.describe(), ts)
        elif link == "rfid":
            match = _TAG_RE.match(line)
            if match:
                self.tag = Fact(match.group(1).upper(), ts)
