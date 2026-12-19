"""KITT LINK checks the firmware (owner, 2026-12-11): which sketch the Mega and the CSB1 say they run,
compared with what this KITT LINK expects. Two KITT LINK versions (Stable and Dev) share the one Mega
and the one CSB1, so a board flashed for one may not match the other.

VIEW ONLY. Everything here comes from lines KITT LINK already sees on the tapped links. Nothing is
sent to ask a board: a board that has not said what it runs is "not known yet", never guessed.

- **Mega.** The Mega prints ``READY <firmware> <version> ...`` when it starts or resets; kitt_mega also
  answers ``?``. The older sketches say ``READY mega_io ...`` or ``READY rfid_reader_mega`` (no version
  number) and don't answer ``?``. Expected: MEGA_FIRMWARE, MEGA_VERSION.
  KITT LINK usually starts after the Mega, and its log rarely still holds the READY line, so "not
  known yet" is grey and never shown along the top. Only two things make a READY due, and only when
  KITT LINK sees them live: mega_feed asking ``?`` (tapped as tx ``?``, 3 s after it opens the port
  with no READY; not sent with ``--no-lamp``) and mega_feed resetting a silent Mega with DTR (a
  link-down note naming DTR, PR 83). If no READY follows within MEGA_READY_WAIT_S while the Mega link
  is alive, that is shown along the top. While the link is closed, down or silent, the Mega link row
  says so and the firmware check stays quiet. A close, a link-down or a port open means an earlier
  READY no longer counts; a READY reloaded from the log is what the Mega last said, never confirmed.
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

# Keep in step with the Mega sketch's READY line (firmware/arduino/kitt_mega; version 2 adds the Pi temperature bar):
#   READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5
MEGA_FIRMWARE = "kitt_mega"
MEGA_VERSION = 2
# Earlier kitt_mega versions this KITT LINK still works with, and what they lack. The Mega keeps running one of
# these until the owner approves a flash, so it gets a note, not an alert along the top.
MEGA_OLDER_OK = {1: "no Pi temperature bar or block lights yet; they need kitt_mega 2 flashed"}
# Keep in step with docs/lap-test.md, "Flashed build" (the CSB1's <iDCC-EX ...> line after the flash).
CSB1_BUILD = "DCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z"
SKETCH_FILE = "kitt/ex-csb1/myAutomation.ino"

MEGA_READY_WAIT_S = 10.0     # after mega_feed's live ? or DTR reset: kitt_mega answers at once, a reset takes ~2 s
MEGA_SILENT_S = 5.0          # the Mega sends a line every second: silent longer, its link row says so
HELLO_QUERY = "?"            # mega_feed's question (mega_feed.HELLO_QUERY), tapped as tx on the Mega link
RESET_NOTE_MARK = "(DTR)"    # in mega_feed's link-down note when it resets a silent Mega (PR 83)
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


def _ago(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 120:
        return f"{seconds:.0f} s ago"
    if seconds < 7200:
        return f"{seconds / 60:.0f} min ago"
    return f"{seconds / 3600:.0f} h ago"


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
    attention: bool = False    # shown along the top: a different firmware, or no READY when one was due

    @property
    def short(self) -> str:
        """For a table cell."""
        if self.status == MATCH:
            return f"{self.seen}, as expected"
        if self.status == DIFFERENT:
            return f"DIFFERENT: {self.seen}"
        return "not known yet" if self.status == UNKNOWN else "waiting for it to say"


class FirmwareBook:
    """What each board last said about its firmware. Fed every event by MonitorState.ingest; ``history``
    is True for lines reloaded from the log when KITT LINK starts."""

    def __init__(self, sketch_routes: Iterable[int] = ()) -> None:
        self.sketch_routes = tuple(sorted(set(sketch_routes)))
        self.ready: Optional[Tuple[str, float]] = None          # a live READY since the last open / close / link-down
        self.said: Optional[Tuple[str, float, str]] = None      # an earlier READY that no longer counts, and why
        self.mega_since: Optional[float] = None                 # a live ? or DTR reset: a READY is due
        self.mega_heard = False                                 # any live line from the Mega this session
        self.mega_rx: Optional[float] = None                    # the newest live line from the Mega
        self.mega_down = False                                  # the last live link event was a close or link-down
        self.banner: Optional[Tuple[str, float]] = None         # the CSB1's build line, and when
        self.routes: Optional[Tuple[Tuple[int, ...], float]] = None

    def _stale(self, why: str) -> None:
        if self.ready is not None:                  # what it said before no longer counts
            self.said = (self.ready[0], self.ready[1], why)
            self.ready = None

    def update(self, link: str, direction: str, line: str, ts: float, history: bool = False,
               note: str = "") -> None:
        if link == "rfid":
            if direction in ("open", "close", "linkdown"):
                self._stale("before its link was last opened, closed or went down")
                if history:
                    return
                reset = direction == "linkdown" and RESET_NOTE_MARK in note
                self.mega_since = ts if reset else None     # only a reset makes a READY due here
                self.mega_down = direction != "open"
            elif direction == "tx" and line.strip() == HELLO_QUERY and not history:
                self.mega_since = ts                        # mega_feed asked: kitt_mega answers with READY
            elif direction == "rx":
                if not history:
                    self.mega_heard, self.mega_rx, self.mega_down = True, ts, False
                if parse_ready(line) is not None:
                    if history:
                        self.said = (line.strip(), ts, "before KITT LINK started")
                    else:
                        self.ready, self.said, self.mega_since = (line.strip(), ts), None, None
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
            if firmware == MEGA_FIRMWARE and version in MEGA_OLDER_OK:
                return Check(key, name, MATCH, seen, want,
                             f"The Mega runs {seen}, older firmware that this KITT LINK still works with: "
                             f"{MEGA_OLDER_OK[version]}.", ts)
            if firmware == MEGA_FIRMWARE:
                what = f"version {version}" if version is not None else "with no version number"
                text = (f"The Mega runs {MEGA_FIRMWARE} {what}, but this KITT LINK expects {want}. Its "
                        f"readings may be wrong or missing.")
            else:
                about = OLD_MEGA_SKETCHES.get(firmware)
                text = (f"The Mega runs {firmware}" + (f" ({about})" if about else "") +
                        f", but this KITT LINK expects {want}. Its readings may be wrong or missing.")
            return Check(key, name, DIFFERENT, seen, want, text, ts, attention=True)
        last = ""
        if self.said is not None:
            said_line, said_ts, when = self.said
            firmware, version = parse_ready(said_line)
            last = (f" It last said {firmware}{f' {version}' if version is not None else ''} "
                    f"{_ago(now - said_ts)}, {when}; that no longer counts.")
        if self.mega_since is not None:              # mega_feed asked (?) or reset the Mega: READY is due
            if now - self.mega_since < MEGA_READY_WAIT_S:
                return Check(key, name, WAITING, "", want,
                             "Waiting for the Mega to say which firmware it runs (mega_feed asked, or reset it)."
                             + last)
            alive = not self.mega_down and self.mega_rx is not None and now - self.mega_rx <= MEGA_SILENT_S
            if alive:
                return Check(key, name, UNKNOWN, "", want,
                             f"The Mega has not said which firmware it runs, although mega_feed asked or reset it "
                             f"{_ago(now - self.mega_since)}. kitt_mega answers at once, so it may run an older "
                             f"sketch. This KITT LINK expects {want}; until the Mega says so, its readings may be "
                             f"wrong." + last, attention=True)
            return Check(key, name, UNKNOWN, "", want,
                         "Not known: the Mega link is down or silent (see the Mega link row), so it cannot say "
                         f"which firmware it runs. This KITT LINK expects {want}." + last)
        if not self.mega_heard:
            return Check(key, name, UNKNOWN, "", want,
                         f"Nothing heard from the Mega yet, so its firmware is not known. This KITT LINK "
                         f"expects {want}." + last)
        return Check(key, name, UNKNOWN, "", want,
                     f"Not known yet: KITT LINK started after the Mega, which says its firmware only when it "
                     f"resets or when mega_feed asks (?) after opening its port. KITT LINK never asks. This KITT "
                     f"LINK expects {want}." + last)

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
        """The checks to show along the top: a different firmware, or a Mega that has not answered
        mega_feed's ? or reset within MEGA_READY_WAIT_S while its link is alive."""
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
