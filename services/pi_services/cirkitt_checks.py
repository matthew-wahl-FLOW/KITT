"""Cirkitt Designer, first step: gauge, load and voltage-drop checks over KITT's wiring file.

Reads hardware/wiring/kitt-system.toml (the one wiring model, see docs/cirkitt-designer.md) and
checks every link that carries power, plus every resistor-and-LED link:

- wire current against the gauge's rating (60 degC rating, 75 degC rating, derated for bundles);
- voltage drop out and back (DC: percent of the supply; DCC: volts at the booster's trip current);
- predicted short-circuit current at the far end of a DCC wire against the booster's trip current;
- fuses against the wire they protect and the load they carry;
- resistor-and-LED current against the driving pin's limit, and the resistor's power;
- each supply's load against its rating, and a booster's trip current against its supply;
- a board's own linear regulator (an Arduino's 5 V): heat (input volts - output volts) x load against
  its rating, and two supplies on its regulated rail (USB back-feed).

Every result is OK, WARN, FAIL, CANNOT CHECK (naming the facts that are missing) or NOT CHECKED
(outside these checks, such as mains wiring). A missing fact is never filled in with a guess. The
only assumption is stated where it is used: an LED whose forward voltage is not recorded is checked
over 1.8 to 3.2 V, the range of common indicator LEDs, worst case.

The thresholds are the ones recommended in docs/cirkitt-designer.md (decision 9.5); the owner has
not decided them yet. Advice only: nothing here arms, allows or switches anything.

    python3 -m services.pi_services.cirkitt_checks            # report on kitt-system.toml
    python3 -m services.pi_services.cirkitt_checks --json     # the same, as JSON
    python3 -m services.pi_services.cirkitt_checks --system other.toml

Exit status: 0 no FAIL, 1 at least one FAIL, 2 the file cannot be read.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls

FAIL, WARN, OK, CANNOT, SKIP = "FAIL", "WARN", "OK", "CANNOT CHECK", "NOT CHECKED"
VERDICTS = (FAIL, WARN, OK, CANNOT, SKIP)

# Thresholds recommended in docs/cirkitt-designer.md 9.5, waiting for the owner's decision.
DROP_WARN_PCT, DROP_FAIL_PCT = 3.0, 5.0          # DC: voltage drop as a share of the supply
DCC_DROP_WARN_V, DCC_DROP_FAIL_V = 0.5, 1.0       # DCC: drop at the booster's trip current
SHORT_MARGIN = 2.0                                 # predicted short current >= 2 x trip current
PSU_WARN_SHARE = 0.8                               # continuous load above 80% of a supply's rating
RESISTOR_DERATE = 0.5                              # a resistor runs at no more than half its rating
REGULATOR_WARN_SHARE = 0.5                         # a linear regulator's heat above half its rating
REGULATOR_EXAMPLE_V = 9.0                          # the lower input shown as an example in the advice
LED_VF_RANGE = (1.8, 3.2)                          # common indicator LEDs, used only when Vf is missing


@dataclass
class Result:
    subject: str              # "P9 EX-CSB1 -> Main track (oval) (track A)" or a device title
    check: str                # "wire current", "voltage drop", ...
    verdict: str
    text: str
    missing: List[str] = field(default_factory=list)   # facts to record, for CANNOT CHECK


@dataclass
class Report:
    source: str
    results: List[Result]

    def count(self, verdict: str) -> int:
        return sum(1 for r in self.results if r.verdict == verdict)

    def facts_to_record(self) -> List[str]:
        """Every missing fact once, in the order first met."""
        seen: Dict[str, None] = {}
        for r in self.results:
            for fact in r.missing:
                seen.setdefault(fact, None)
        return list(seen)


# -- the electrical picture -------------------------------------------------------------------

def _is_supply(device: ls.Device) -> bool:
    """A device that makes its own output voltage (its input current is not modelled)."""
    return device.elec.supply_v is not None or device.elec.supply_a is not None


def _incoming_power(system: ls.System, ident: str) -> List[ls.Link]:
    return [l for l in system.links if l.dst == ident and l.kind == "power" and l.elec.net != "ac"]


def _outgoing_power(system: ls.System, ident: str) -> List[ls.Link]:
    return [l for l in system.links if l.src == ident and l.kind == "power" and l.elec.net != "ac"]


def link_current(system: ls.System, link: ls.Link, _seen: Optional[Set[int]] = None
                 ) -> Tuple[Optional[float], List[str]]:
    """The running current through a power link: recorded, or the sum of the loads it feeds.
    Returns (amps, []) or (None, facts that are missing)."""
    if link.elec.current_a is not None:
        return link.elec.current_a, []
    if link.kind != "power" or link.elec.net == "ac":
        return None, [f"{describe(system, link)}: running current (current_a)"]
    seen = set() if _seen is None else _seen
    if id(link) in seen:
        return None, [f"{describe(system, link)}: running current (the power links form a loop)"]
    seen.add(id(link))
    dst = system.devices[link.dst]
    if link.elec.net == "dcc" and dst.kind != "track":
        # A feeder (through a detector's sense loop, say) carries its block's share of the track
        # current; the detector draws nothing from it.
        return None, [f"{describe(system, link)}: running current through this feeder (current_a)"]
    if dst.kind == "track":
        # A track's feeders carry parts of the same current, so they are not added up.
        if dst.elec.draw_a is not None:
            return dst.elec.draw_a, []
        return None, [f"{dst.title}: worst-case draw of the trains on it (draw_a), or current_a on the link"]
    if _is_supply(dst):
        # A supply fed by DC (a buck converter, say) draws on its input what its loads need at its own
        # voltage, divided by its efficiency. That is not worked out here, so it is never counted as 0 A.
        return None, [f"{describe(system, link)}: current into {dst.title}, a supply "
                      "(current_a on this link; its input current is not worked out from its loads)"]
    total, missing = 0.0, []
    if dst.elec.draw_a is not None:
        total += dst.elec.draw_a
    elif not _outgoing_power(system, dst.id) or dst.kind != "power":
        # A power device that only passes current on (an e-stop, a fuse block) draws nothing itself.
        missing.append(f"{dst.title}: its own worst-case draw (draw_a)")
    for out in _outgoing_power(system, dst.id):
        amps, lack = link_current(system, out, seen)
        if amps is None:
            missing += lack
        else:
            total += amps
    return (None, missing) if missing else (total, [])


def supply_volts(system: ls.System, link: ls.Link, _depth: int = 0) -> Optional[float]:
    """The link's voltage: recorded on the link, or the nearest supply upstream."""
    if link.elec.volts is not None:
        return link.elec.volts
    src = system.devices[link.src]
    if src.elec.supply_v is not None:
        return src.elec.supply_v
    if _depth > len(system.links):
        return None
    for up in _incoming_power(system, src.id):
        volts = supply_volts(system, up, _depth + 1)
        if volts is not None:
            return volts
    return None


def upstream_supplies(system: ls.System, ident: str) -> List[ls.Device]:
    """The supplies feeding a device: the first device upstream that is a supply, or that has no
    DC feed of its own (a supply whose rating is not recorded yet)."""
    found: List[ls.Device] = []
    stack, seen = [ident], set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        device = system.devices[current]
        incoming = _incoming_power(system, current)
        if current != ident and (_is_supply(device) or not incoming):
            found.append(device)
            continue
        stack += [l.src for l in incoming]
    return found


# -- wording ----------------------------------------------------------------------------------

def _numbers(system: ls.System) -> Dict[int, str]:
    numbers: Dict[int, str] = {}
    for mode in ls.LINK_KINDS:
        for number, link in ls.wire_numbers(system, mode):
            numbers[id(link)] = number
    return numbers


def describe(system: ls.System, link: ls.Link) -> str:
    number = _numbers(system).get(id(link), "")
    text = f"{system.devices[link.src].title} -> {system.devices[link.dst].title} ({link.name})"
    if link.status == ls.PLACEHOLDER:
        text += " [placeholder]"
    return f"{number} {text}".strip()


def _amps(a: float) -> str:
    return f"{a * 1000:.1f} mA" if a < 1 else f"{a:.2f} A"


def _need(system: ls.System, link: ls.Link, names: Sequence[str]) -> List[str]:
    return [f"{describe(system, link)}: {name}" for name in names]


# -- checks -----------------------------------------------------------------------------------

def check_wire_current(system: ls.System, link: ls.Link) -> Optional[Result]:
    if link.kind != "power" and link.elec.awg is None:
        return None
    subject = describe(system, link)
    amps, missing = link_current(system, link)
    if link.elec.awg is None:
        missing = _need(system, link, ["wire gauge (awg)"]) + missing
    if missing:
        return Result(subject, "wire current", CANNOT, "Needs the gauge and the current.", missing)
    low, high = cw.ampacity(link.elec.awg, link.elec.bundle)
    where = f"{_amps(amps)} on {link.elec.awg} AWG (rated {low:.2f} A at 60 degC, {high:.2f} A at 75 degC"
    where += f", {link.elec.bundle} in a bundle)" if link.elec.bundle and link.elec.bundle > 1 else ")"
    if amps <= low:
        return Result(subject, "wire current", OK, where)
    if amps <= high:
        return Result(subject, "wire current", WARN, where + ": above the 60 degC rating. Use a heavier gauge.")
    return Result(subject, "wire current", FAIL, where + ": above the 75 degC rating. Use a heavier gauge.")


def _loop_ohm(link: ls.Link) -> float:
    return cw.ohm_per_m(link.elec.awg) * link.elec.length_m * 2


def check_voltage_drop(system: ls.System, link: ls.Link) -> Optional[Result]:
    if link.kind != "power":
        return None
    subject = describe(system, link)
    e = link.elec
    missing = _need(system, link, [name for name, value in (("wire gauge (awg)", e.awg),
                                                            ("one-way length (length_m)", e.length_m))
                                   if value is None])
    volts = supply_volts(system, link)
    if volts is None:
        missing += _need(system, link, ["voltage (volts on the link, or supply_v on its supply)"])
    if e.net == "dcc":
        if e.trip_a is None:
            missing += _need(system, link, ["the booster output's trip current (trip_a)"])
        if missing:
            return Result(subject, "voltage drop at trip current", CANNOT,
                          "Needs gauge, length, voltage and trip current.", missing)
        drop = e.trip_a * _loop_ohm(link)
        text = (f"{drop:.2f} V lost out and back at {_amps(e.trip_a)} over {cw.metres_text(e.length_m)} "
                f"of {e.awg} AWG")
        verdict = OK if drop <= DCC_DROP_WARN_V else WARN if drop <= DCC_DROP_FAIL_V else FAIL
        if verdict != OK:
            text += f" (limit {DCC_DROP_WARN_V} V, fail above {DCC_DROP_FAIL_V} V). Shorter run or heavier gauge."
        return Result(subject, "voltage drop at trip current", verdict, text)
    amps, lack = link_current(system, link)
    missing += lack
    if missing:
        return Result(subject, "voltage drop", CANNOT, "Needs gauge, length, voltage and current.", missing)
    drop = amps * _loop_ohm(link)
    pct = drop / volts * 100
    text = (f"{drop:.3f} V ({pct:.1f}% of {volts:g} V) lost out and back at {_amps(amps)} over "
            f"{cw.metres_text(e.length_m)} of {e.awg} AWG")
    verdict = OK if pct <= DROP_WARN_PCT else WARN if pct <= DROP_FAIL_PCT else FAIL
    if verdict != OK:
        text += f" (limit {DROP_WARN_PCT:g}%, fail above {DROP_FAIL_PCT:g}%). Shorter run or heavier gauge."
    return Result(subject, "voltage drop", verdict, text)


def check_short(system: ls.System, link: ls.Link) -> Optional[Result]:
    """Predicted 'quarter test': a short at the far end of this wire must draw well over the trip
    current. Wire resistance only: rail, joiners, contacts and the supply's sag make the real short
    current lower, which is why the margin is two times."""
    if link.kind != "power" or link.elec.net != "dcc":
        return None
    subject = describe(system, link)
    e = link.elec
    volts = supply_volts(system, link)
    missing = _need(system, link, [name for name, value in (("wire gauge (awg)", e.awg),
                                                            ("one-way length (length_m)", e.length_m),
                                                            ("the booster output's trip current (trip_a)", e.trip_a))
                                   if value is None])
    if volts is None:
        missing += _need(system, link, ["peak track voltage (volts, or supply_v on its supply)"])
    if missing:
        return Result(subject, "short at the far end", CANNOT, "Needs gauge, length, voltage and trip current.",
                      missing)
    amps = volts / _loop_ohm(link)
    text = (f"a short at the far end would draw about {_amps(amps)} through the wire alone, "
            f"against a {_amps(e.trip_a)} trip (wiring only: rail and joiners not included)")
    if amps >= SHORT_MARGIN * e.trip_a:
        return Result(subject, "short at the far end", OK, text)
    if amps >= e.trip_a:
        return Result(subject, "short at the far end", WARN,
                      text + f": under {SHORT_MARGIN:g} x the trip current. Do the quarter test there.")
    return Result(subject, "short at the far end", FAIL, text + ": a short there may never trip the booster.")


def check_fuse(system: ls.System, link: ls.Link) -> Optional[Result]:
    e = link.elec
    if e.fuse_a is None:
        return None
    subject = describe(system, link)
    if e.awg is None:
        return Result(subject, "fuse", CANNOT, f"{_amps(e.fuse_a)} fuse: needs the wire gauge.",
                      _need(system, link, ["wire gauge (awg)"]))
    low, _ = cw.ampacity(e.awg, e.bundle)
    if e.fuse_a > low:
        return Result(subject, "fuse", FAIL, f"{_amps(e.fuse_a)} fuse is above what {e.awg} AWG may carry "
                      f"({low:.2f} A): it will not protect this wire.")
    amps, missing = link_current(system, link)
    if amps is None:
        return Result(subject, "fuse", CANNOT, f"{_amps(e.fuse_a)} fuse protects the wire; needs the load to "
                      "check it will not blow in normal running.", missing)
    if e.fuse_a < amps:
        return Result(subject, "fuse", FAIL, f"{_amps(e.fuse_a)} fuse is below the load ({_amps(amps)}): "
                      "it will blow in normal running.")
    return Result(subject, "fuse", OK, f"{_amps(e.fuse_a)} fuse: above the load ({_amps(amps)}), within "
                  f"the wire's rating ({low:.2f} A).")


def check_led(system: ls.System, link: ls.Link) -> Optional[Result]:
    e = link.elec
    if e.resistor_ohm is None:
        return None
    subject = describe(system, link)
    if e.volts is None:
        return Result(subject, "resistor and LED", CANNOT, f"{e.resistor_ohm:g} ohm: needs the driving voltage.",
                      _need(system, link, ["driving voltage (volts)"]))
    if e.led_vf is not None:
        low_vf, high_vf, assumed = e.led_vf, e.led_vf, False
    else:
        (low_vf, high_vf), assumed = LED_VF_RANGE, True
    worst = max(0.0, (e.volts - low_vf) / e.resistor_ohm)
    least = max(0.0, (e.volts - high_vf) / e.resistor_ohm)
    shown = (f"{_amps(least)} to {_amps(worst)} (LED Vf not recorded: assumed {low_vf:g} to {high_vf:g} V)"
             if assumed else _amps(worst))
    text = f"{e.volts:g} V through {e.resistor_ohm:g} ohm: {shown}"
    problems, warnings, missing = [], [], []
    if e.pin_limit_a is not None:
        if worst > e.pin_limit_a:
            problems.append(f"above the pin's {_amps(e.pin_limit_a)} limit")
        else:
            text += f"; within the pin's {_amps(e.pin_limit_a)} limit"
    else:
        missing += _need(system, link, ["the driving pin's current limit (pin_limit_a)"])
    if e.led_if_a is not None:
        if worst > e.led_if_a:
            problems.append(f"above the LED's {_amps(e.led_if_a)} rating")
    watts = worst ** 2 * e.resistor_ohm
    if e.resistor_w is not None:
        if watts > e.resistor_w * RESISTOR_DERATE:
            warnings.append(f"the resistor dissipates {watts * 1000:.0f} mW, over half its {e.resistor_w:g} W rating")
        else:
            text += f"; resistor {watts * 1000:.0f} mW of {e.resistor_w:g} W"
    else:
        text += f"; resistor dissipates {watts * 1000:.0f} mW (rating not recorded)"
    if assumed:
        missing += _need(system, link, ["the LED's forward voltage (led_vf) or part number"])
    if problems:
        return Result(subject, "resistor and LED", FAIL, text + ": " + "; ".join(problems) + ".", missing)
    if warnings:
        return Result(subject, "resistor and LED", WARN, text + ": " + "; ".join(warnings) + ".", missing)
    if e.pin_limit_a is None:
        return Result(subject, "resistor and LED", CANNOT, text + ".", missing)
    return Result(subject, "resistor and LED", OK, text + ".", missing)


def check_supply(system: ls.System, device: ls.Device) -> Optional[Result]:
    if device.kind != "power" or not _outgoing_power(system, device.id):
        return None
    if _incoming_power(system, device.id) and not _is_supply(device):
        return None    # fed by DC and no supply facts: it passes current on (an e-stop), it is not a supply
    subject = device.title + (" [placeholder]" if device.status == ls.PLACEHOLDER else "")
    missing = [] if device.elec.supply_a is not None else [f"{device.title}: current rating (supply_a)"]
    total = 0.0
    for out in _outgoing_power(system, device.id):
        amps, lack = link_current(system, out)
        if amps is None:
            missing += lack
        else:
            total += amps
    if missing:
        return Result(subject, "supply load", CANNOT, "Needs the supply's rating and every load it feeds.", missing)
    share = total / device.elec.supply_a
    text = f"{_amps(total)} of {_amps(device.elec.supply_a)} ({share * 100:.0f}%)"
    if share <= PSU_WARN_SHARE:
        return Result(subject, "supply load", OK, text)
    if share <= 1.0:
        return Result(subject, "supply load", WARN, text + f": above {PSU_WARN_SHARE * 100:.0f}% for continuous use.")
    return Result(subject, "supply load", FAIL, text + ": over the supply's rating.")


def _rail_advice(device: ls.Device, load: Optional[float]) -> str:
    """The safer ways to power a board whose regulator runs hot."""
    reg = device.elec.regulator_v
    lower = ""
    if load is not None and REGULATOR_EXAMPLE_V > reg:
        lower = f" (at {REGULATOR_EXAMPLE_V:g} V in: {(REGULATOR_EXAMPLE_V - reg) * load:.2f} W)"
    return (f"Safer: a regulated {reg:g} V supply into the {reg:g} V rail pin, with VBUS cut on any USB "
            f"cable that also feeds that rail (data only), so nothing back-feeds the Pi; or a lower input "
            f"voltage into the regulator{lower}.")


def check_regulator(system: ls.System, device: ls.Device) -> List[Result]:
    """A board's own linear regulator turns (input volts - output volts) x load into heat. Too much
    and it overheats and shuts down, which resets the board (a Mega mid-lap). Two supplies on its
    regulated rail (a 5 V supply and the USB cable's 5 V) back-feed each other."""
    reg = device.elec.regulator_v
    if reg is None:
        return []
    subject = device.title + (" [placeholder]" if device.status == ls.PLACEHOLDER else "")
    results: List[Result] = []
    rail: List[ls.Link] = []
    for link in _incoming_power(system, device.id):
        source = system.devices[link.src].title
        if link.elec.into == "rail":
            rail.append(link)
            continue
        if link.elec.into != "regulator":
            results.append(Result(subject, "regulator heat", CANNOT,
                                  f"Fed by {source}: which input is not recorded.",
                                  [f"{describe(system, link)}: which input it feeds "
                                   "(into = \"regulator\" for VIN or the barrel jack, \"rail\" for the "
                                   f"{reg:g} V pin or USB)"]))
            continue
        vin = supply_volts(system, link)
        load, lack = link_current(system, link)
        missing = list(lack)
        if vin is None:
            missing.append(f"{describe(system, link)}: the supply's voltage (supply_v, or volts on the link)")
        if vin is not None and vin <= reg:
            results.append(Result(subject, "regulator heat", WARN,
                                  f"{source} gives {vin:g} V, not above the regulator's {reg:g} V output: "
                                  "it cannot regulate.", missing))
            continue
        if missing:
            results.append(Result(subject, "regulator heat", CANNOT,
                                  f"Fed by {source} into the regulator: needs the input voltage and the load.",
                                  missing))
            continue
        heat = (vin - reg) * load
        text = f"({vin:g} V - {reg:g} V) x {_amps(load)} = {heat:.2f} W"
        if device.elec.regulator_w is None:
            results.append(Result(subject, "regulator heat", CANNOT,
                                  f"{text}; the regulator's rating is not recorded. {_rail_advice(device, load)}",
                                  [f"{device.title}: its regulator's safe dissipation (regulator_w), cited"]))
            continue
        share = heat / device.elec.regulator_w
        text += f" of {device.elec.regulator_w:g} W ({share * 100:.0f}%)"
        if share <= REGULATOR_WARN_SHARE:
            results.append(Result(subject, "regulator heat", OK, text + "."))
        elif share <= 1.0:
            results.append(Result(subject, "regulator heat", WARN,
                                  f"{text}: above {REGULATOR_WARN_SHARE * 100:.0f}% of its rating; it runs hot "
                                  f"and may shut down and reset the board. {_rail_advice(device, load)}"))
        else:
            results.append(Result(subject, "regulator heat", FAIL,
                                  f"{text}: over its rating; it will overheat and reset the board. "
                                  f"{_rail_advice(device, load)}"))
    if len(rail) > 1:
        names = ", ".join(system.devices[l.src].title for l in rail)
        results.append(Result(subject, "regulated rail", WARN,
                              f"Two supplies feed the {reg:g} V rail directly ({names}): they back-feed each "
                              "other. Cut VBUS on the USB cable (data only) or feed the board one way."))
    return results


def check_trip_vs_supply(system: ls.System, link: ls.Link) -> Optional[Result]:
    """A supply weaker than the booster's trip current sags before the booster sees a short, so the
    short is never detected (DCC-EX guidance: lower the trip to about 90% of the supply)."""
    if link.elec.trip_a is None:
        return None
    subject = describe(system, link)
    supplies = upstream_supplies(system, link.src)
    if not supplies:
        return Result(subject, "supply vs trip current", CANNOT, "No supply found upstream of this output.",
                      [f"{system.devices[link.src].title}: the power link from its supply"])
    for supply in supplies:
        if supply.elec.supply_a is None:
            return Result(subject, "supply vs trip current", CANNOT,
                          f"{_amps(link.elec.trip_a)} trip: needs the rating of {supply.title}.",
                          [f"{supply.title}: current rating (supply_a)"])
        if supply.elec.supply_a < link.elec.trip_a:
            return Result(subject, "supply vs trip current", WARN,
                          f"{supply.title} is rated {_amps(supply.elec.supply_a)}, under the {_amps(link.elec.trip_a)} "
                          f"trip: a short may sag the supply instead of tripping. Lower the trip to about "
                          f"{_amps(0.9 * supply.elec.supply_a)} (90% of the supply) or fit a bigger supply.")
    return Result(subject, "supply vs trip current", OK,
                  f"{_amps(link.elec.trip_a)} trip is within the supply's rating.")


def run_checks(system: ls.System, source: str = "") -> Report:
    results: List[Result] = []
    for link in system.links:
        if link.kind == "power" and link.elec.net == "ac":
            results.append(Result(describe(system, link), "mains", SKIP,
                                  "Mains wiring follows the electrical code; it is outside these checks."))
            continue
        for check in (check_wire_current, check_voltage_drop, check_short, check_fuse, check_led,
                      check_trip_vs_supply):
            result = check(system, link)
            if result is not None:
                results.append(result)
    for device in system.devices.values():
        result = check_supply(system, device)
        if result is not None:
            results.append(result)
        results += check_regulator(system, device)
    return Report(source, results)


# -- output -----------------------------------------------------------------------------------

def render_text(report: Report) -> str:
    lines = [f"Cirkitt Designer: gauge and load checks for {report.source}",
             "Thresholds as recommended in docs/cirkitt-designer.md (9.5), not yet decided by the owner.",
             "Advice only. Nothing here was measured on the layout.",
             " · ".join(f"{v} {report.count(v)}" for v in VERDICTS), ""]
    for verdict in (FAIL, WARN, OK, SKIP):
        chosen = [r for r in report.results if r.verdict == verdict]
        if chosen:
            lines.append(f"== {verdict} ({len(chosen)})")
            for r in chosen:
                lines += [f"  {r.subject}", f"      {r.check}: {r.text}"]
            lines.append("")
    # CANNOT CHECK: one entry per wire or device, with every fact it still needs.
    grouped: Dict[str, Tuple[List[str], Dict[str, None]]] = {}
    for r in report.results:
        if r.verdict == CANNOT:
            checks, facts = grouped.setdefault(r.subject, ([], {}))
            checks.append(r.check)
            for fact in r.missing:
                facts.setdefault(fact, None)
    if grouped:
        lines.append(f"== {CANNOT} ({report.count(CANNOT)} checks on {len(grouped)} wires and devices)")
        for subject, (checks, facts) in grouped.items():
            lines.append(f"  {subject}: {', '.join(checks)}")
            for fact in facts:
                own, _, rest = fact.partition(": ")
                lines.append(f"      needs {rest}" if own == subject else f"      needs {fact}")
        lines.append("")
    lines.append(f"{len(report.facts_to_record())} facts to record in the wiring file "
                 "(hardware/wiring/README.md lists the fields).")
    return "\n".join(lines).rstrip() + "\n"


def render_json(report: Report) -> str:
    return json.dumps({"source": report.source,
                       "counts": {v: report.count(v) for v in VERDICTS},
                       "results": [asdict(r) for r in report.results],
                       "facts_to_record": report.facts_to_record()}, indent=2) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--system", default=str(ls.DEFAULT_SYSTEM), help="the wiring file to check")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    try:
        system = ls.load_system(args.system)
    except ls.SystemError_ as exc:
        print(f"cirkitt_checks: {exc}", file=sys.stderr)
        return 2
    try:
        source = str(ls.pathlib.Path(args.system).resolve().relative_to(ls.REPO))
    except ValueError:
        source = args.system
    report = run_checks(system, source)
    sys.stdout.write(render_json(report) if args.json else render_text(report))
    return 1 if report.count(FAIL) else 0


if __name__ == "__main__":
    sys.exit(main())
