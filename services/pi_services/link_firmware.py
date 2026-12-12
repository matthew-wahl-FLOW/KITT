"""KITT LINK checks the firmware (owner, 2026-12-11): which sketch the Mega and the CSB1 say they run,
compared with what this KITT LINK expects. Two KITT LINK versions (Stable and Dev) share the one Mega
and the one CSB1, so a board flashed for one may not match the other.

VIEW ONLY. Everything here comes from lines KITT LINK already sees on the tapped links. Nothing is
sent to ask a board: a board that has not said what it runs is "not known yet", never guessed.

- **Mega.** The Mega prints ``READY <firmware> <version> ...`` when it starts (kitt_mega also answers
  mega_feed's ``?`` with it). Opening its port resets it, so a READY line from before the last port
  open no longer counts. The older sketches say ``READY mega_io ...`` or ``READY rfid_reader_mega``
  (no version number). Expected: MEGA_FIRMWARE, MEGA_VERSION.
- **CSB1, build.** ``<iDCC-EX V-5.6.6 / ESP32 / EXCSB1 G-...>``, printed when it starts and in reply to
  ``<s>`` from whichever program owns the port. It names the DCC-EX build, not the EX-RAIL sketch.
  Expected: CSB1_BUILD, the build recorded in docs/lap-test.md ("Flashed build").
- **CSB1, sketch.** ``<jA 1 2 3 101 ...>``, its reply to ``<JA>``: the ROUTE and AUTOMATION ids of the
  sketch on the board. Compared with the flashed sketch file (kitt/ex-csb1/myAutomation.ino). A list
  seen before the CSB1's last restart no longer counts.

Python 3.11 compatible. Standard library only. No GTK.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

# Keep in step with the Mega sketch's READY line (firmware/arduino/kitt_mega, PR 64):
#   READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31
MEGA_FIRMWARE = "kitt_mega"
MEGA_VERSION = 1
# Keep in step with docs/lap-test.md, "Flashed build" (the CSB1's <iDCC-EX ...> line after the flash).
CSB1_BUILD = "DCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z"
SKETCH_FILE = "kitt/ex-csb1/myAutomation.ino"

MEGA_READY_WAIT_S = 10.0     # after the port opens (or KITT LINK starts watching): kitt_mega says READY in ~2 s
OLD_MEGA_SKETCHES = {
    "mega_io": "the older sketch for the BD20 detector and the power lamp",
    "rfid_reader_mega": "the older sketch for the RFID reader only",
}

MATCH, DIFFERENT, UNKNOWN, WAITING = "match", "different", "unknown", "waiting"

_READY_RE = re.compile(r"^READY\s+(\S+)(?:\s+(\d+)\b)?")
_BANNER_RE = re.compile(r"^<i(DCC-EX\b.*?)\s*>$")
_ROUTES_RE = re.compile(r"^<jA((?:\s+\d{1,5})*)\s*>$")


def parse_ready(line: str) -> Optional[Tuple[str, Optional[int]]]:
    """("kitt_mega", 1) for "READY kitt_mega 1 occ ...", ("mega_io", None) for "READY mega_io B1 pin 24 ...",
    None for anything else."""
    match = _READY_RE.match(line.strip())
    if not match:
        return None
    return match.group(1), int(match.group(2)) if match.group(2) else None


def parse_banner(line: str) -> Optional[str]:
    """ "DCC-EX V-5.6.6 / ESP32 / EXCSB1 G-..." from the CSB1's ``<iDCC-EX ...>`` line, else None."""
    match = _BANNER_RE.match(line.strip())
    return " ".join(match.group(1).split()) if match else None


def parse_routes(line: str) -> Optional[Tuple[int, ...]]:
    """The ids in the CSB1's ``<jA 1 2 3 ...>`` (its route list), else None. A one-route reply
    (``<jA 101 R "Lap test">``) is not a list and gives None."""
    match = _ROUTES_RE.match(line.strip())
    if not match:
        return None
    return tuple(int(n) for n in match.group(1).split())


def expected_mega() -> str:
    return f"{MEGA_FIRMWARE} {MEGA_VERSION}"


def _ids(ids: Iterable[int]) -> str:
    return " ".join(str(i) for i in ids) or "none"


@dataclass(frozen=True)
class Check:
    """One firmware check, for the Sensors and System tabs and the top bar."""

    key: str              # "firmware:mega", "firmware:csb1", "firmware:csb1-sketch"
    name: str             # "Mega firmware"
    status: str           # MATCH, DIFFERENT, UNKNOWN or WAITING
    seen: str             # what the board said ("" when nothing yet)
    expected: str
    text: str             # one plain sentence: what it is, what was expected, what it means
    ts: Optional[float] = None
    attention: bool = False    # shown along the top: a different firmware, or a Mega that has not said

    @property
    def short(self) -> str:
        """For a table cell."""
        if self.status == MATCH:
            return f"{self.seen}, as expected"
        if self.status == DIFFERENT:
            return f"DIFFERENT: {self.seen}"
        return "not known yet" if self.status == UNKNOWN else "waiting for it to say"


class FirmwareBook:
    """What each board last said about its firmware. Fed every event by MonitorState.ingest."""

    def __init__(self, sketch_routes: Iterable[int] = ()) -> None:
        self.sketch_routes = tuple(sorted(set(sketch_routes)))
        self.ready: Optional[Tuple[str, float]] = None          # the Mega's READY line, and when
        self.mega_since: Optional[float] = None                 # port opened, or first line heard
        self.mega_heard = False
        self.banner: Optional[Tuple[str, float]] = None         # the CSB1's build line, and when
        self.routes: Optional[Tuple[Tuple[int, ...], float]] = None

    def update(self, link: str, direction: str, line: str, ts: float) -> None:
        if link == "rfid":
            if direction == "open":                 # opening the port resets the Mega: it will say again
                self.ready, self.mega_since = None, ts
            elif direction == "rx":
                if self.mega_since is None:
                    self.mega_since = ts
                self.mega_heard = True
                if parse_ready(line) is not None:
                    self.ready = (line.strip(), ts)
        elif link == "csb1" and direction == "rx":
            banner = parse_banner(line)
            if banner is not None:
                self.banner = (banner, ts)
                return
            ids = parse_routes(line)
            if ids is not None:
                self.routes = (ids, ts)

    # -- the checks -------------------------------------------------------------------------
    def mega(self, now: float) -> Check:
        key, name, want = "firmware:mega", "Mega firmware", expected_mega()
        if self.ready is not None:
            line, ts = self.ready
            firmware, version = parse_ready(line)
            seen = f"{firmware} {version}" if version is not None else firmware
            if (firmware, version) == (MEGA_FIRMWARE, MEGA_VERSION):
                return Check(key, name, MATCH, seen, want, f"The Mega runs {seen}, as this KITT LINK expects.", ts)
            if firmware == MEGA_FIRMWARE:
                what = f"version {version}" if version is not None else "with no version number"
                text = (f"The Mega runs {MEGA_FIRMWARE} {what}, but this KITT LINK expects {want}. Its "
                        f"readings may be wrong or missing.")
            else:
                about = OLD_MEGA_SKETCHES.get(firmware)
                text = (f"The Mega runs {firmware}" + (f" ({about})" if about else "") +
                        f", but this KITT LINK expects {want}. Its readings may be wrong or missing.")
            return Check(key, name, DIFFERENT, seen, want, text, ts, attention=True)
        if not self.mega_heard:
            return Check(key, name, UNKNOWN, "", want,
                         f"Nothing heard from the Mega yet, so its firmware is not known. This KITT LINK "
                         f"expects {want}.")
        if self.mega_since is not None and now - self.mega_since < MEGA_READY_WAIT_S:
            return Check(key, name, WAITING, "", want,
                         "Waiting for the Mega to say which firmware it runs (it does when it starts).")
        return Check(key, name, UNKNOWN, "", want,
                     f"The Mega has not said which firmware it runs (no READY line since its port was opened "
                     f"or KITT LINK started watching). This KITT LINK expects {want}; until the Mega says so, "
                     f"its readings may be wrong.", attention=True)

    def csb1(self, now: float) -> Check:
        key, name = "firmware:csb1", "CSB1 firmware"
        if self.banner is None:
            return Check(key, name, UNKNOWN, "", CSB1_BUILD,
                         "Not seen yet. The CSB1 says its build when it starts, or when the program that has "
                         "its port asks (<s>); KITT LINK never asks.")
        seen, ts = self.banner
        if seen == CSB1_BUILD:
            return Check(key, name, MATCH, seen, CSB1_BUILD,
                         "The CSB1 runs the build recorded in docs/lap-test.md (Flashed build).", ts)
        return Check(key, name, DIFFERENT, seen, CSB1_BUILD,
                     f"The CSB1 reports {seen}, but the build recorded in docs/lap-test.md is {CSB1_BUILD}. It "
                     f"may have been reflashed: its routes and sensors may not match what KITT LINK shows.",
                     ts, attention=True)

    def csb1_sketch(self, now: float) -> Check:
        key, name, want = "firmware:csb1-sketch", "CSB1 sketch (routes)", _ids(self.sketch_routes)
        if self.routes is None:
            return Check(key, name, UNKNOWN, "", want,
                         f"Not seen yet. The CSB1 lists its routes when the program that has its port asks "
                         f"(<JA>); KITT LINK never asks. {SKETCH_FILE} has routes {want}.")
        ids, ts = self.routes
        if self.banner is not None and self.banner[1] > ts:
            return Check(key, name, UNKNOWN, "", want,
                         f"The last route list was seen before the CSB1 restarted, so it no longer counts. "
                         f"{SKETCH_FILE} has routes {want}.")
        seen = _ids(sorted(set(ids)))
        if tuple(sorted(set(ids))) == self.sketch_routes:
            return Check(key, name, MATCH, seen, want, f"The CSB1's routes match {SKETCH_FILE}.", ts)
        missing = sorted(set(self.sketch_routes) - set(ids))
        extra = sorted(set(ids) - set(self.sketch_routes))
        parts = []
        if missing:
            parts.append(f"missing {_ids(missing)}")
        if extra:
            parts.append(f"not in the file: {_ids(extra)}")
        return Check(key, name, DIFFERENT, seen, want,
                     f"The CSB1 lists routes {seen}, but {SKETCH_FILE} has {want} ({'; '.join(parts)}). The "
                     f"sketch on the CSB1 may not be the one in the repository.", ts, attention=True)

    def checks(self, now: float) -> List[Check]:
        return [self.mega(now), self.csb1(now), self.csb1_sketch(now)]

    def attention(self, now: float) -> List[Check]:
        """The checks to show along the top: a different firmware, or a Mega that has not said."""
        return [c for c in self.checks(now) if c.attention]


def top_bar_text(checks: List[Check]) -> str:
    """One short line for the top bar ("" when nothing needs saying). The full sentences are on the
    Sensors tab (Board links) and the System tab."""
    short = {"firmware:mega": lambda c: (f"Mega runs {c.seen}, expected {c.expected}" if c.status == DIFFERENT
                                         else f"Mega has not said its firmware (expected {c.expected})"),
             "firmware:csb1": lambda c: f"CSB1 build {c.seen.split()[-1]} is not the flashed build",
             "firmware:csb1-sketch": lambda c: "CSB1 routes differ from the flashed sketch"}
    parts = [short[c.key](c) for c in checks if c.attention]
    if not parts:
        return ""
    return "FIRMWARE: " + " · ".join(parts) + " · readings may be wrong (see Sensors, Board links)"
