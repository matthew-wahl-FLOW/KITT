"""KITT LINK's side of the occupancy engine (occupancy.py): it feeds the engine what the boards said,
keeps the HALT latch, and shares the newest report with the Throttle window. VIEW ONLY: it reads the
tapped lines KITT LINK already has and writes two small files in services/data. It never opens a
device and never sends anything to a board.

- Detector lines: CSB1 ``<Q n>`` / ``<q n>`` for a detector ``csb1:<n>``, and the Mega's
  ``OCC <channel> OCCUPIED|CLEAR`` for a detector ``mega:<channel>`` (occupancy.toml). Lines reloaded
  from the log when KITT LINK starts only give each detector's first reading: they never halt.
- RFID: ``TAG <hex>`` from the reader link, for a reader occupancy.toml places (none on the test
  track yet). The tag's loco comes from the roster (``tag``) or the layout's ``[rfid.tags]``.
- Trains: every loco the CSB1 reported lately (speed step and direction bit).
- Turnouts: as the CSB1 reported them. A turnout shown "closed (assumed)" counts as UNKNOWN here:
  the engine never takes an assumption as a fact.
- The CSB1 reports a sensor only when it changes, so its detectors' readings never go stale by time.
  While KITT LINK cannot see the CSB1 link (``MonitorState.blind_reason``: no usbmon, the port held by
  a program it does not tap, or not open), every ``csb1:<n>`` detector's reading is void (UNKNOWN). Once
  the link is visible again, each detector counts again from its next report (a first report never
  halts). Only for a live tap (``watch_csb1``): a demo or a replay has no link to lose.

Files (both in KITT LINK's data folder, services/data, which git ignores):
- ``occupancy_halt.json``: the HALT latch, so a restart of KITT LINK does not forget a halt nobody
  acknowledged. Cleared only by ``Tracker.acknowledge`` (admin mode).
- ``occupancy_report.json``: the newest report (blocks, trains, warnings, halt), rewritten at least
  every ``REPORT_EVERY_S``. The Throttle window reads it (``read_report``) for the halt banner and the
  occupancy of the blocks ahead. It also lists ``approaching``: the blocks KITT LINK draws as the next
  block ahead of a train (link_locos.next_block), for the block occupancy lights (block_lights.py).

Python 3.11 compatible. Standard library only. No GTK.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import tempfile
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from services.pi_services import occupancy as oc
from services.pi_services.dccex_serial import parse_sensor_event

HALT_FILE = "occupancy_halt.json"
REPORT_FILE = "occupancy_report.json"
REPORT_EVERY_S = 2.0            # the report is rewritten at least this often, so a reader can tell it is live
APPROACHING_KEY = "approaching"  # the report file's list of blocks a train is about to enter (block_lights.py)
REPORT_STALE_S = 10.0           # older than this: KITT LINK is not updating it (closed or stuck)

_OCC_RE = re.compile(r"^OCC ([A-Za-z][A-Za-z0-9_-]{0,31}) (OCCUPIED|CLEAR)$")
_TAG_RE = re.compile(r"^TAG ([0-9A-Fa-f]{10})$")


def write_json_atomic(path: pathlib.Path, data) -> None:
    """A whole new file replaces the old one, so a reader never sees half a file. Raises OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_halt(data_dir: Optional[pathlib.Path]) -> Optional[oc.Halt]:
    """The HALT latch saved by KITT LINK, or None (none saved, or the file is damaged)."""
    if data_dir is None:
        return None
    try:
        raw = json.loads((pathlib.Path(data_dir) / HALT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return oc.halt_from_dict(raw.get("halt") if isinstance(raw, dict) else None)


def read_report(data_dir: Optional[pathlib.Path], now: float) -> Tuple[Optional[oc.Report], str]:
    """(report, problem) from KITT LINK's shared file. A report older than REPORT_STALE_S comes back
    with every block UNKNOWN (nobody is watching the detectors), keeping its HALT: a latched halt holds
    until an admin acknowledges it. (None, why) when there is no usable report."""
    if data_dir is None:
        return None, "no data folder"
    path = pathlib.Path(data_dir) / REPORT_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "KITT LINK has not written an occupancy report (is it running?)"
    except (OSError, ValueError) as exc:
        return None, f"cannot read {REPORT_FILE}: {exc}"
    report = oc.report_from_dict(raw)
    if report is None:
        return None, f"{REPORT_FILE} is damaged"
    age = now - report.ts
    if age > REPORT_STALE_S:
        return blind(report, f"KITT LINK's occupancy report is {age:.0f} s old"), (
            f"KITT LINK's occupancy report is {age:.0f} s old: every block counts as UNKNOWN")
    return report, ""


def blind(report: oc.Report, why: str) -> oc.Report:
    """``report`` with every block UNKNOWN (``why``), the trains' locations unknown, and its HALT kept."""
    blocks = {b: oc.BlockReport(b, oc.UNKNOWN, oc.UNKNOWN, why) for b in report.blocks}
    trains = {k: oc.TrainReport(k, t.cab, oc.UNKNOWN, None, (), None, t.facing, why) for k, t in report.trains.items()}
    return oc.Report(blocks, trains, (why,) + tuple(report.warnings), report.halt, report.ts)


# -- display helpers (text only; the GUI draws them) ---------------------------------------------

def halt_banner(report: Optional[oc.Report]) -> str:
    """The red banner's text while KITT is halted, else ""."""
    return report.halt.text if report is not None and report.halt is not None else ""


def unknown_text(report: Optional[oc.Report]) -> str:
    """"Occupancy unknown in N blocks: ..." with what it means, or ""."""
    if report is None:
        return ""
    line = oc.unknown_line(report)
    if not line:
        return ""
    return line + ". Driving by hand there is allowed with a warning; nothing automatic may use them."


def other_warnings(report: Optional[oc.Report]) -> List[str]:
    """The report's warnings other than the unknown-occupancy line (``unknown_text`` says that one)."""
    if report is None:
        return []
    return [w for w in report.warnings if not w.startswith("Occupancy unknown in ")]


def plan_marks(report: Optional[oc.Report]) -> Dict[str, Tuple[str, str]]:
    """block -> (state, source) for the plan drawing (link_plan.styled_svg ``occupancy``)."""
    if report is None:
        return {}
    return {b: (r.state, r.source) for b, r in report.blocks.items()}


# -- the tracker ----------------------------------------------------------------------------------

class Tracker:
    """The engine, fed from KITT LINK's MonitorState. One per KITT LINK window."""

    def __init__(self, diagram, config: oc.Config, data_dir: Optional[pathlib.Path] = None,
                 roster: Optional[Mapping[int, object]] = None, persist: bool = True, watch_csb1: bool = True) -> None:
        if diagram.signals is None:
            raise oc.OccupancyConfigError("the layout has no track connections (block_signals.toml)")
        self.diagram = diagram
        self.config = config
        self.topo = oc.Topo(diagram.signals, config)
        self.data_dir = pathlib.Path(data_dir) if data_dir is not None else None
        self.persist = persist and self.data_dir is not None
        self.watch_csb1 = watch_csb1
        self.csb1_blind = ""                      # why the CSB1 link cannot be seen now ("" while it can)
        self.state = oc.EngineState()
        saved = load_halt(self.data_dir)
        if saved is not None:                    # a halt nobody acknowledged before KITT LINK closed
            self.state.halt, self.state.serial = saved, saved.serial
        self.report: Optional[oc.Report] = None
        self.error = ""
        self.seq = 0
        self.started = False
        self._last_saved: Optional[str] = None
        self._saved_ts = -1e18
        self._halt_saved = json.dumps(oc.halt_to_dict(self.state.halt), sort_keys=True)
        self._turnouts_now: Dict[str, Optional[str]] = {}    # as last fed, for a report after an admin change
        self.approaching: Tuple[str, ...] = ()               # next block ahead of a train, as last fed
        self._csb1: Dict[int, str] = {}
        self._mega: Dict[str, str] = {}
        for block, det in config.detectors.items():
            kind, _, ident = det.sensor.partition(":")
            if kind == "csb1" and ident.isdigit():
                self._csb1[int(ident)] = block
            elif kind == "mega":
                self._mega[ident] = block
        placed = [r for r in config.readers.values() if r.block and not r.placeholder]
        at_reader = [r for r in placed if r.block == diagram.rfid_block]
        # The reader link carries one reader's TAG lines: the one in the layout's reader block, or the only one placed.
        self._reader = at_reader[0] if at_reader else placed[0] if len(placed) == 1 else None
        self._tags: Dict[str, int] = {}
        for tag, name in diagram.tags.items():
            if str(name).isdigit():
                self._tags[tag.upper()] = int(name)
        for cab, entry in (roster or {}).items():
            tag = str(getattr(entry, "tag", "") or "").upper()
            if tag:
                self._tags[tag] = int(cab)

    @classmethod
    def build(cls, diagram, folder: pathlib.Path, demo: bool, data_dir: Optional[pathlib.Path],
              roster: Optional[Mapping[int, object]] = None, persist: bool = True,
              watch_csb1: bool = True) -> Tuple[Optional["Tracker"], str]:
        """(tracker, problem). ``demo``: made-up detectors on every block, as the demo wiring has.
        ``watch_csb1``: void the CSB1 detectors while the CSB1 link cannot be seen (a live tap only)."""
        if diagram is None:
            return None, "no layout loaded"
        try:
            config = oc.load_config(pathlib.Path(folder) / oc.CONFIG_FILE, list(diagram.blocks), list(diagram.turnouts))
            if demo:
                config = config.with_demo_detectors(
                    {b: f"csb1:{info.sensor}" for b, info in diagram.blocks.items() if info.sensor is not None},
                    diagram.rfid_block)
            return cls(diagram, config, data_dir, roster, persist, watch_csb1), ""
        except oc.OccupancyConfigError as exc:
            return None, f"occupancy not tracked: {exc}"

    # what the boards said
    def _parse(self, event) -> Tuple[Optional[oc.DetectorReading], Optional[oc.RfidRead], bool]:
        """(detector reading, RFID read, CSB1 restart) for one tapped event."""
        if event.dir != "rx":
            return None, None, False
        line = event.line.strip()
        if event.link == "csb1":
            if line.startswith("<iDCC-EX"):
                return None, None, True
            found = parse_sensor_event(line)
            if found is not None and found[0] in self._csb1:
                return oc.DetectorReading(self._csb1[found[0]], found[1] == "ACTIVE", event.ts), None, False
            return None, None, False
        if event.link == "rfid":
            occ = _OCC_RE.match(line)
            if occ:
                block = self._mega.get(occ.group(1))
                if block is not None:
                    return oc.DetectorReading(block, occ.group(2) == "OCCUPIED", event.ts), None, False
                return None, None, False
            tag = _TAG_RE.match(line)
            if tag and self._reader is not None:
                cab = self._tags.get(tag.group(1).upper())
                if cab is not None:
                    return None, oc.RfidRead(self._reader.id, cab, event.ts), False
        return None, None, False

    def _new_events(self, mstate) -> Tuple[List[object], bool]:
        """Events since the last feed, in order, and whether some were lost (the panes overflowed)."""
        events = [e for pane in mstate.panes.values() for e in pane if e.seq > self.seq]
        events.sort(key=lambda e: e.seq)
        lost = len(events) < mstate.seq - self.seq
        self.seq = mstate.seq
        return events, lost

    def _trains(self, mstate, now: float) -> Tuple[oc.TrainIn, ...]:
        out = []
        for seen in mstate.locos.active(now):
            st = seen.state
            if st is None:
                out.append(oc.TrainIn(seen.cab))                  # commanded, not reported: may be moving
            else:
                out.append(oc.TrainIn(seen.cab, 0 if st.estop else st.speed_step, st.forward))
        return tuple(out)

    @staticmethod
    def _turnouts(layout) -> Dict[str, Optional[str]]:
        if layout is None:
            return {}
        return {name: None if seen is None or seen.assumed else oc.DIVERGING if seen.thrown else oc.STRAIGHT
                for name, seen in layout.turnouts.items()}

    def feed(self, mstate, now: float, approaching: Sequence[str] = ()) -> Optional[oc.Report]:
        """Apply what arrived since the last call; returns the new report. Never raises for bad data:
        a problem is kept in ``error`` and the last report stays. ``approaching``: the blocks KITT LINK
        shows as the next block ahead of a train; only saved with the report, never fed to the engine."""
        try:
            self.approaching = tuple(sorted({str(b) for b in approaching if b}))
            events, lost = self._new_events(mstate)
            first = not self.started
            self.started = True
            trains = self._trains(mstate, now)
            turnouts = self._turnouts(mstate.layout)
            self._turnouts_now = turnouts
            if first and not lost:               # lines reloaded from the log, then live ones (or a replay)
                old = [e for e in events if e.history]
                events = [e for e in events if not e.history]
            else:
                old, events = (events, []) if lost else ([], events)
            if first or lost:
                # Readings reloaded from the log (or after missed lines): each detector's newest reading
                # counts as its first report, which never halts. RFID reads from then are not used.
                latest: Dict[str, oc.DetectorReading] = {}
                for event in old:
                    reading, _, restart = self._parse(event)
                    if restart:
                        latest = {b: r for b, r in latest.items() if b not in self._csb1.values()}
                    elif reading is not None:
                        latest[reading.block] = reading
                resets = tuple(self.config.detectors) if lost else ()
                inputs = oc.Inputs(tuple(latest.values()), (), turnouts, trains, resets)
                self.state, self.report = oc.update(self.topo, self.state, inputs, now)
                self.error = "some tapped lines were missed: detector readings restarted" if lost and not first else ""
            chunk_d: List[oc.DetectorReading] = []
            chunk_r: List[oc.RfidRead] = []
            resets: Tuple[str, ...] = ()
            blind = mstate.blind_reason("csb1") if self.watch_csb1 and self._csb1 else ""
            if blind:                            # the CSB1 link is not seen: its detectors' readings are void
                resets = tuple(self._csb1.values())
                events = [e for e in events if e.link != "csb1"]
            self.csb1_blind = blind
            for event in events:
                reading, read, restart = self._parse(event)
                if restart:                      # the CSB1 restarted: its sensors' readings are void from here
                    self._apply(chunk_d, chunk_r, resets, turnouts, trains, now)
                    chunk_d, chunk_r = [], []
                    resets = tuple(self._csb1.values())
                elif reading is not None:
                    chunk_d.append(reading)
                elif read is not None:
                    chunk_r.append(read)
            self._apply(chunk_d, chunk_r, resets, turnouts, trains, now)
            if not (first or lost):
                self.error = ""
            self._save(now)
        except (OSError, ValueError, KeyError, TypeError) as exc:      # never take KITT LINK down
            self.error = f"occupancy engine: {exc}"
        return self.report

    def _apply(self, detectors, reads, resets, turnouts, trains, now: float) -> None:
        inputs = oc.Inputs(tuple(detectors), tuple(reads), turnouts, trains, tuple(resets))
        self.state, report = oc.update(self.topo, self.state, inputs, now)
        self.report = self._with_blind(report)

    def _with_blind(self, report: Optional[oc.Report]) -> Optional[oc.Report]:
        """The report with the "CSB1 link not visible" warning first, while it cannot be seen."""
        if not self.csb1_blind or report is None:
            return report
        why = f"CSB1 link not visible ({self.csb1_blind}): its detectors count as UNKNOWN"
        return oc.Report(report.blocks, report.trains, (why,) + tuple(report.warnings), report.halt, report.ts)

    # the latch and the shared report
    def _save(self, now: float) -> None:
        if not self.persist or self.report is None:
            return
        halt = json.dumps(oc.halt_to_dict(self.state.halt), sort_keys=True)
        if halt != self._halt_saved:
            write_json_atomic(self.data_dir / HALT_FILE, {"halt": oc.halt_to_dict(self.state.halt)})
            self._halt_saved = halt
        body = oc.report_to_dict(self.report)
        body[APPROACHING_KEY] = list(self.approaching)
        stamped = dict(body)
        body.pop("ts", None)
        text = json.dumps(body, sort_keys=True)
        if text != self._last_saved or now - self._saved_ts >= REPORT_EVERY_S:
            write_json_atomic(self.data_dir / REPORT_FILE, stamped)
            self._last_saved, self._saved_ts = text, now

    def acknowledge(self, admin: bool, by: str, now: float, note: str = "",
                    log: Optional[Callable[[dict], None]] = None) -> Tuple[bool, str, Optional[dict]]:
        """Clear the HALT latch (admin mode only). Returns (ok, message, audit record). ``log`` writes the
        record to the admin audit log BEFORE the latch is cleared: if it raises OSError, nothing is
        changed and the halt stays latched (logged or not done). Without ``log`` the caller writes it."""
        return self._admin_change(oc.acknowledge_halt(self.state, admin, by, now, note), now, log,
                                  "KITT stays halted.")

    # an admin's check by eye (Monitor tab, admin mode): logged or not done, like acknowledge
    def confirm_clear(self, block: str, admin: bool, by: str, now: float,
                      log: Optional[Callable[[dict], None]] = None) -> Tuple[bool, str, Optional[dict]]:
        """An admin has looked: ``block`` is empty (occupancy.confirm_clear). Kept until KITT LINK closes."""
        return self._admin_change(oc.confirm_clear(self.topo, self.state, block, admin, by, now), now, log,
                                  f"{block} is not confirmed clear.")

    def place_train(self, cab: int, block: str, direction: Optional[str], admin: bool, by: str, now: float,
                    log: Optional[Callable[[dict], None]] = None) -> Tuple[bool, str, Optional[dict]]:
        """An admin has looked: loco ``cab`` is in ``block``, heading ``direction`` (CW, CCW or None for
        not known) (occupancy.place_train)."""
        ok, message, record = self._admin_change(
            oc.place_train(self.topo, self.state, cab, block, admin, by, now, direction or None), now, log,
            f"{cab} is not placed.")
        placed = self.state.trains.get(str(cab))
        if ok and placed is not None and (placed.speed is None or placed.speed > 0):
            message += (f" The CSB1 has not reported {cab} stopped, so KITT counts it as possibly moving: every "
                        f"block it could reach stays occupied until the CSB1 reports it at speed 0.")
        return ok, message, record

    def drop_train(self, key: str, admin: bool, by: str, now: float,
                   log: Optional[Callable[[dict], None]] = None) -> Tuple[bool, str, Optional[dict]]:
        """An admin has looked: the unidentified train ``key`` ("?2") is not on the track
        (occupancy.drop_train)."""
        return self._admin_change(oc.drop_train(self.state, key, admin, by, now), now, log,
                                  f"KITT still tracks {key}.")

    def unidentified(self) -> List[Tuple[str, List[str]]]:
        """[(key, blocks it may be in)] for every unidentified train KITT tracks ("?1" ...), for the
        "not on the track" choice."""
        return [(tr.key, sorted(tr.footprint())) for tr in self.state.trains.values() if tr.ghost]

    def _admin_change(self, result, now: float, log: Optional[Callable[[dict], None]],
                      unchanged: str) -> Tuple[bool, str, Optional[dict]]:
        """Apply an admin call's (new state, ok, message, audit record). The record is written with ``log``
        first; if that raises OSError nothing changes ("logged or not done")."""
        new, ok, message, record = result
        if not ok:
            return False, message, None
        if log is not None and record is not None:
            try:
                log(record)
            except OSError as exc:
                return False, f"Cannot write the admin audit log ({exc}), so nothing was changed: {unchanged}", None
        self.state = new
        self.report = self._with_blind(oc.report(self.topo, self.state, now, self._turnouts_now))
        try:
            self._save(now)
        except OSError as exc:
            message += f" (could not save it: {exc})"
        return True, message, record
