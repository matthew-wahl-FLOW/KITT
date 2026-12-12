"""Command line for the block signal indicators.

    python3 -m services.pi_services.block_signals validate LAYOUT
        Check the layout file. Exit 0 when valid, 2 when not. Prints warnings for anything unwired.

    python3 -m services.pi_services.block_signals explain LAYOUT [--turnout T1=diverging ...]
        List what each signal head protects, for the turnout positions given.

    python3 -m services.pi_services.block_signals simulate LAYOUT [--occupied B ...] [--unknown B ...]
                                                              [--power on|off|short|unknown]
                                                              [--turnout T1=straight ...]
        Print every lamp's aspect for one snapshot. Opens no hardware.

    python3 -m services.pi_services.block_signals selftest LAYOUT
        Pi only. Lights every lamp red, yellow, then green, one at a time. Use it to check the wiring
        and the driver polarity before connecting any detector.

    python3 -m services.pi_services.block_signals run LAYOUT [--interval 0.5] [--turnout ...]
        Pi only. Reads the block and power inputs and drives the lamps until Ctrl-C. On exit every
        lamp goes red.

Turnout positions default to unknown. A head whose route enters a turnout by a branch then shows red,
because that branch is not known to be set for the train. Heads whose route enters from a turnout's
trunk show the more cautious of the two routes. A live turnout feed is not wired yet; use --turnout
until it is.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time
from typing import Dict, List, Mapping, Optional, Sequence

from .controller import Controller, darken_lamp, drive_lamp
from .inputs import GpioPin, SensorBank, mega_ports
from .layout import Layout, LayoutError, Port, load_layout, opposite_end
from .logic import Aspect, Occupancy, PowerReading, Readings, route_from
from .mega import MegaOccupancy, MegaSerialReader
from .outputs import RecordingOutput, open_outputs

TURNOUT_STATES = ("straight", "diverging")
POWER_CHOICES: Dict[str, PowerReading] = {
    "on": PowerReading(track=True, short=False),
    "off": PowerReading(track=False, short=False),
    "short": PowerReading(track=False, short=True),
    "unknown": PowerReading(track=None, short=None),
}


def parse_turnouts(values: Sequence[str], layout: Layout) -> Dict[str, Optional[str]]:
    """--turnout T1=straight, repeated. Raises ValueError with a message for the user."""
    states: Dict[str, Optional[str]] = {}
    for item in values:
        turnout_id, sep, state = item.partition("=")
        if not sep or state not in TURNOUT_STATES:
            raise ValueError(f"--turnout expects ID=straight or ID=diverging, got '{item}'")
        if turnout_id not in layout.turnouts:
            raise ValueError(f"turnout '{turnout_id}' is not in the layout")
        states[turnout_id] = state
    return states


def _describe_turnouts(turnouts: Mapping[str, Optional[str]]) -> str:
    if not turnouts:
        return "all unknown"
    return ", ".join(f"{turnout}={state}" for turnout, state in sorted(turnouts.items()))


def _check_blocks(layout: Layout, names: Sequence[str]) -> None:
    unknown = [name for name in names if name not in layout.blocks]
    if unknown:
        raise ValueError(f"block(s) not in the layout: {', '.join(unknown)}")


def cmd_validate(layout: Layout) -> int:
    print(
        f"OK: {layout.name}: {len(layout.blocks)} blocks, {len(layout.turnouts)} turnouts, "
        f"{len(layout.heads)} heads, {len(layout.lamps())} lamps, {len(layout.drivers)} driver board(s)"
    )
    for warning in layout.warnings:
        print(f"warning: {warning}")
    return 0


def cmd_explain(layout: Layout, turnouts: Mapping[str, Optional[str]]) -> int:
    print(f"{layout.name}: turnouts {_describe_turnouts(turnouts)}")
    for head in layout.heads:
        route = route_from(layout, Port(head.block, opposite_end(head.end)), turnouts)
        protects = ", ".join(sorted({head.block} | set(route.blocks)))
        if not route.set_for_train:
            note = "  (red: a turnout branch on its route is set the other way, or unknown)"
        elif not route.blocks:
            note = "  (nothing ahead: a dead end)"
        else:
            note = ""
        print(f"{head.name:<8} faces trains entering {head.block} at {head.end}; protects {protects}{note}")
    return 0


def cmd_simulate(
    layout: Layout,
    occupied: Sequence[str],
    unknown: Sequence[str],
    power: str,
    turnouts: Mapping[str, Optional[str]],
) -> int:
    _check_blocks(layout, list(occupied) + list(unknown))
    occupancy = {block: Occupancy.CLEAR for block in layout.blocks}
    for block in occupied:
        occupancy[block] = Occupancy.OCCUPIED
    for block in unknown:
        occupancy[block] = Occupancy.UNKNOWN
    readings = Readings(occupancy=occupancy, power=POWER_CHOICES[power], turnouts=dict(turnouts))
    outputs = {name: RecordingOutput() for name in layout.drivers}
    controller = Controller(layout, outputs, lambda: readings, refresh_every=0)
    aspects = controller.cycle()
    print(f"{'lamp':<10} {'aspect':<8} red    green")
    for name, lamp in layout.lamps().items():
        recorder = outputs[lamp.driver]
        red = "on " if recorder.lit.get(lamp.red) else "off"
        green = "on " if recorder.lit.get(lamp.green) else "off"
        print(f"{name:<10} {aspects[name].value:<8} {red}    {green}")
    return 0


def cmd_selftest(layout: Layout) -> int:
    outputs, writers = open_outputs(layout)
    try:
        print("Each lamp goes red, then yellow, then green, one second each. Watch every lamp.")
        print("If a lamp is dark when it should be lit, set invert = true on its driver and run again.")
        for name, lamp in layout.lamps().items():
            for aspect in (Aspect.RED, Aspect.YELLOW, Aspect.GREEN):
                print(f"{name}: {aspect.value}")
                drive_lamp(outputs, lamp, aspect)
                time.sleep(1.0)
            darken_lamp(outputs, lamp)
        print("done; all lamps dark")
    finally:
        for writer in writers:
            writer.close()
    return 0


def cmd_run(layout: Layout, turnouts: Mapping[str, Optional[str]], interval: float) -> int:
    outputs, writers = open_outputs(layout)
    bank: Optional[SensorBank] = None
    controller: Optional[Controller] = None
    feeds: Dict[str, MegaOccupancy] = {port: MegaOccupancy(port) for port in mega_ports(layout)}
    readers: List[MegaSerialReader] = [MegaSerialReader(state) for state in feeds.values()]
    try:
        for reader in readers:
            reader.start()
        bank = SensorBank(layout, lambda pin, pull_up: GpioPin(pin, pull_up), megas=feeds)
        controller = Controller(layout, outputs, lambda: bank.read(turnouts))  # bank is set above
        stop = threading.Event()

        def request_stop(signum: int, frame: object) -> None:
            stop.set()

        signal.signal(signal.SIGINT, request_stop)
        signal.signal(signal.SIGTERM, request_stop)
        logging.getLogger("kitt.block_signals").info("running; %d lamps", len(layout.lamps()))
        controller.run(interval, stop)
        return 0
    finally:
        if controller is not None:
            controller.all_red()  # leave every lamp red on the way out
        if bank is not None:
            bank.close()
        for reader in readers:
            reader.stop()
        for writer in writers:
            writer.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m services.pi_services.block_signals",
        description="Block signal indicators: validate a layout, explain or simulate it, or drive the lamps.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="check the layout file")
    p.add_argument("layout")

    p = sub.add_parser("explain", help="list what each head protects")
    p.add_argument("layout")
    p.add_argument("--turnout", action="append", default=[], metavar="ID=STATE")

    p = sub.add_parser("simulate", help="print every lamp aspect for one snapshot (no hardware)")
    p.add_argument("layout")
    p.add_argument("--occupied", action="append", default=[], metavar="BLOCK")
    p.add_argument("--unknown", action="append", default=[], metavar="BLOCK")
    p.add_argument("--power", choices=sorted(POWER_CHOICES), default="on")
    p.add_argument("--turnout", action="append", default=[], metavar="ID=STATE")

    p = sub.add_parser("selftest", help="light every lamp in turn (Pi, hardware)")
    p.add_argument("layout")

    p = sub.add_parser("run", help="drive the lamps from the sensors (Pi, hardware)")
    p.add_argument("layout")
    p.add_argument("--interval", type=float, default=0.5, help="seconds between cycles (default 0.5)")
    p.add_argument("--turnout", action="append", default=[], metavar="ID=STATE")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    try:
        layout = load_layout(args.layout)
        turnouts = parse_turnouts(getattr(args, "turnout", []), layout)
        if args.command == "validate":
            return cmd_validate(layout)
        if args.command == "explain":
            return cmd_explain(layout, turnouts)
        if args.command == "simulate":
            return cmd_simulate(layout, args.occupied, args.unknown, args.power, turnouts)
        if args.command == "selftest":
            return cmd_selftest(layout)
        if args.command == "run":
            return cmd_run(layout, turnouts, args.interval)
    except (LayoutError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError) as exc:
        print(f"hardware error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
