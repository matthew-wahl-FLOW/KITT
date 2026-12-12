"""Unit tests for the block signal indicators: layout validation, aspect logic, drivers, sensors,
controller and command line.

No hardware and no network. Pins are FixedPin objects, LED channels are RecordingOutput objects, and
the PCA9685 is tested against a byte-recording fake bus.
"""

import contextlib
import io
import logging
import os
import pathlib
import re
import tempfile
import time
import tomllib
import unittest

from services.pi_services.block_signals import __main__ as cli
from services.pi_services.block_signals import controller as ctl
from services.pi_services.block_signals import inputs as inp
from services.pi_services.block_signals import layout as lay
from services.pi_services.block_signals import logic as lg
from services.pi_services.block_signals import mega as mg
from services.pi_services.block_signals import outputs as out

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "services" / "pi_services" / "block_signals" / "layout.example.toml"

QUIET = logging.getLogger("kitt.block_signals")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False

CLEAR, OCC, UNK = lg.Occupancy.CLEAR, lg.Occupancy.OCCUPIED, lg.Occupancy.UNKNOWN
RED, YELLOW, GREEN = lg.Aspect.RED, lg.Aspect.YELLOW, lg.Aspect.GREEN
FLASHING = lg.Aspect.FLASHING
POWERED = lg.PowerReading(track=True, short=None)


def build(connections: str, blocks: str, turnouts: str = "", heads: str = "") -> lay.Layout:
    """A small layout for one test. Power and one driver are always present."""
    text = f"""
schema_version = 1
connections = {connections}

[[drivers]]
name = "led1"
kind = "pca9685"
bus = 1
address = 0x40

{blocks}
{turnouts}
{heads}

[power]
lamp = {{ driver = "led1", red = 14, green = 15 }}
"""
    return lay.parse_layout(tomllib.loads(text))


def expect_error(test: unittest.TestCase, fragment: str, text_builder):
    with test.assertRaises(lay.LayoutError) as ctx:
        text_builder()
    test.assertIn(fragment, str(ctx.exception))


EXAMPLE_LAYOUT_BLOCKS = {
    "C1": 4, "C2": 17, "MA": 27, "SA": 22, "MB": 23, "SB": 24,
}


def example_layout() -> lay.Layout:
    return lay.load_layout(EXAMPLE)


class LayoutTests(unittest.TestCase):
    def test_example_is_valid_with_one_expected_warning(self) -> None:
        layout = example_layout()
        self.assertEqual(len(layout.blocks), 6)
        self.assertEqual(len(layout.turnouts), 4)
        self.assertEqual(len(layout.heads), 12)
        self.assertEqual(len(layout.lamps()), 13)
        self.assertEqual(
            layout.warnings,
            ("short detection is not wired; the yellow (short) lamp never lights",),
        )

    def test_unknown_key_is_named(self) -> None:
        expect_error(
            self,
            "unknown key(s): colour",
            lambda: build("[]", '[[blocks]]\nid = "C1"\ncolour = "red"'),
        )

    def test_port_used_twice_is_rejected(self) -> None:
        blocks = '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"\n[[blocks]]\nid = "Z"'
        expect_error(
            self,
            "already connected",
            lambda: build('[["X.A", "Y.A"], ["X.A", "Z.A"]]', blocks),
        )

    def test_turnout_leg_names_are_checked(self) -> None:
        blocks = '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"'
        turnouts = '[[turnouts]]\nid = "T1"'
        expect_error(
            self,
            "trunk, straight or diverging",
            lambda: build('[["X.A", "T1.left"]]', blocks, turnouts),
        )

    def test_head_on_dead_end_is_rejected(self) -> None:
        blocks = '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"'
        heads = '[[heads]]\nblock = "X"\nend = "B"\nlamp = { driver = "led1", red = 0, green = 1 }'
        expect_error(self, "dead end", lambda: build('[["X.A", "Y.A"]]', blocks, heads=heads))

    def test_duplicate_gpio_pin_is_rejected(self) -> None:
        blocks = (
            '[[blocks]]\nid = "X"\noccupancy = { kind = "gpio", pin = 5 }\n'
            '[[blocks]]\nid = "Y"\noccupancy = { kind = "gpio", pin = 5 }'
        )
        expect_error(self, "GPIO 5 is already used", lambda: build('[["X.A", "Y.A"]]', blocks))

    def test_duplicate_lamp_channel_is_rejected(self) -> None:
        blocks = '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"'
        heads = (
            '[[heads]]\nblock = "X"\nend = "B"\nlamp = { driver = "led1", red = 0, green = 1 }\n'
            '[[heads]]\nblock = "Y"\nend = "A"\nlamp = { driver = "led1", red = 1, green = 2 }'
        )
        expect_error(
            self,
            "channel 1 on driver 'led1' is already used",
            lambda: build('[["X.B", "Y.A"]]', blocks, heads=heads),
        )

    def test_block_and_turnout_cannot_share_an_id(self) -> None:
        blocks = '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"'
        turnouts = '[[turnouts]]\nid = "X"'
        expect_error(self, "already used by a block", lambda: build('[["X.A", "Y.A"]]', blocks, turnouts))

    def test_bad_address_is_rejected(self) -> None:
        text = """
schema_version = 1
connections = []
[[drivers]]
name = "led1"
kind = "pca9685"
bus = 1
address = 0x80
[[blocks]]
id = "X"
[power]
lamp = { driver = "led1", red = 0, green = 1 }
"""
        expect_error(self, "address must be between", lambda: lay.parse_layout(tomllib.loads(text)))

    def test_wrong_schema_version_is_rejected(self) -> None:
        expect_error(
            self,
            "schema_version must be 1",
            lambda: lay.parse_layout(tomllib.loads('schema_version = 2\n[power]\nlamp = {driver="x",red=0,green=1}')),
        )

    def test_unwired_block_and_track_are_warned(self) -> None:
        layout = build('[["X.A", "Y.A"]]', '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"')
        text = " | ".join(layout.warnings)
        self.assertIn("block X has no occupancy sensor", text)
        self.assertIn("block Y has no occupancy sensor", text)
        self.assertIn("the power lamp flashes red", text)

    def test_connected_end_without_head_is_warned(self) -> None:
        layout = build('[["X.A", "Y.A"]]', '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"')
        self.assertIn("block end X.A is connected but has no signal head", " | ".join(layout.warnings))


class LogicTests(unittest.TestCase):
    def setUp(self) -> None:
        self.layout = example_layout()

    def _readings(self, occupancy, turnouts=None, power=POWERED):
        full = {block: CLEAR for block in self.layout.blocks}
        full.update(occupancy)
        return lg.Readings(occupancy=full, power=power, turnouts=turnouts or {})

    def test_power_aspects(self) -> None:
        self.assertIs(lg.power_aspect(lg.PowerReading(True, None)), GREEN)
        self.assertIs(lg.power_aspect(lg.PowerReading(False, None)), RED)
        self.assertIs(lg.power_aspect(lg.PowerReading(None, None)), FLASHING)
        self.assertIs(lg.power_aspect(lg.PowerReading(False, True)), YELLOW)
        self.assertIs(lg.power_aspect(lg.PowerReading(True, True)), YELLOW)

    def test_lamp_drive_mapping(self) -> None:
        self.assertEqual(lg.lamp_drive(RED), (True, False))
        self.assertEqual(lg.lamp_drive(GREEN), (False, True))
        self.assertEqual(lg.lamp_drive(YELLOW), (True, True))
        self.assertEqual(lg.lamp_drive(FLASHING, True), (True, False))
        self.assertEqual(lg.lamp_drive(FLASHING, False), (False, False))

    def test_all_clear_with_turnouts_unknown(self) -> None:
        # Heads on the paired blocks enter a turnout by a branch, so each stays red until its turnout is known.
        aspects = lg.compute_aspects(self.layout, self._readings({}))
        branch_heads = {"MA-A", "MA-B", "SA-A", "SA-B", "MB-A", "MB-B", "SB-A", "SB-B"}
        for head in self.layout.heads:
            expected = RED if head.name in branch_heads else GREEN
            self.assertIs(aspects[head.name], expected, head.name)
        self.assertIs(aspects["power"], GREEN)

    def test_all_clear_with_turnouts_set(self) -> None:
        # Every turnout straight. Main-line heads are green. Each siding head is red, because its route
        # enters a turnout by the branch that turnout is set away from.
        straight = {"T1": "straight", "T2": "straight", "T3": "straight", "T4": "straight"}
        aspects = lg.compute_aspects(self.layout, self._readings({}, turnouts=straight))
        self.assertEqual(
            {name: a for name, a in aspects.items() if name != "power"},
            {
                "C1-A": GREEN, "C1-B": GREEN, "C2-A": GREEN, "C2-B": GREEN,
                "MA-A": GREEN, "MA-B": GREEN, "MB-A": GREEN, "MB-B": GREEN,
                "SA-A": RED, "SA-B": RED, "SB-A": RED, "SB-B": RED,
            },
        )

    def test_occupied_block_ahead_turns_trunk_side_head_yellow(self) -> None:
        # C2-A looks at MA and SA through T1. T1 is unknown, so both count.
        aspects = lg.compute_aspects(self.layout, self._readings({"MA": OCC}))
        self.assertIs(aspects["C2-A"], YELLOW)
        self.assertIs(aspects["MA-A"], RED)  # own block occupied
        self.assertIs(aspects["C2-B"], GREEN)  # looks at MB and SB through T4, both clear
        self.assertIs(aspects["C1-A"], GREEN)  # looks at MB and SB through T3, both clear

    def test_branch_heads_are_red_while_their_turnout_is_unknown(self) -> None:
        aspects = lg.compute_aspects(self.layout, self._readings({"C1": OCC}))
        self.assertIs(aspects["C1-A"], RED)
        self.assertIs(aspects["C1-B"], RED)
        # Each of these enters a turnout by a branch, so it is red until that turnout is known.
        for name in ("MA-A", "SA-A", "MB-B", "SB-B"):
            self.assertIs(aspects[name], RED, name)
        self.assertIs(aspects["C2-A"], GREEN)  # looks at MA and SA, both clear

    def test_known_turnout_passes_only_its_route(self) -> None:
        # T2 straight: a train on MA leaves through T2 straight towards C1. SA's route enters T2 by the
        # diverging branch, which is set away, so SA is red.
        straight = self._readings({"C1": OCC}, turnouts={"T2": "straight"})
        aspects = lg.compute_aspects(self.layout, straight)
        self.assertIs(aspects["MA-A"], YELLOW)
        self.assertIs(aspects["SA-A"], RED)
        # T2 diverging: the reverse.
        diverging = self._readings({"C1": OCC}, turnouts={"T2": "diverging"})
        aspects = lg.compute_aspects(self.layout, diverging)
        self.assertIs(aspects["MA-A"], RED)
        self.assertIs(aspects["SA-A"], YELLOW)

    def test_head_on_a_branch_set_away_is_red_even_when_clear(self) -> None:
        # MB-A faces trains coming down MB towards T4. With T4 set diverging, that route is closed.
        set_away = self._readings({}, turnouts={"T4": "diverging"})
        self.assertIs(lg.compute_aspects(self.layout, set_away)["MB-A"], RED)
        set_for_it = self._readings({}, turnouts={"T4": "straight"})
        self.assertIs(lg.compute_aspects(self.layout, set_for_it)["MB-A"], GREEN)

    def test_closed_branch_further_along_the_route_makes_the_head_red(self) -> None:
        # X-A faces trains entering X at A. Its route runs X -> T1 trunk -> T1 straight -> T2 diverging.
        layout = build(
            '[["X.A", "W.B"], ["X.B", "T1.trunk"], ["T1.straight", "T2.diverging"], ["T1.diverging", "Z.A"],'
            ' ["T2.trunk", "Y.A"], ["T2.straight", "V.A"]]',
            '[[blocks]]\nid = "X"\n[[blocks]]\nid = "W"\n[[blocks]]\nid = "Y"\n'
            '[[blocks]]\nid = "Z"\n[[blocks]]\nid = "V"',
            turnouts='[[turnouts]]\nid = "T1"\n[[turnouts]]\nid = "T2"',
            heads='[[heads]]\nblock = "X"\nend = "A"\nlamp = { driver = "led1", red = 0, green = 1 }',
        )
        clear = {block: CLEAR for block in layout.blocks}

        def aspect(t1, t2):
            readings = lg.Readings(occupancy=clear, power=POWERED, turnouts={"T1": t1, "T2": t2})
            return lg.compute_aspects(layout, readings)["X-A"]

        self.assertIs(aspect("straight", "diverging"), GREEN)  # reaches Y
        self.assertIs(aspect("straight", "straight"), RED)  # T2 set away from the train
        self.assertIs(aspect("straight", None), RED)  # T2 unknown
        self.assertIs(aspect("diverging", "straight"), GREEN)  # reaches Z; T2 is not on the route

    def test_occupied_siding_matters_only_when_it_is_on_the_route(self) -> None:
        aspects = lg.compute_aspects(
            self.layout, self._readings({"SA": OCC}, turnouts={"T1": "straight"})
        )
        self.assertIs(aspects["C2-A"], GREEN)  # C2-A looks at MA while T1 is straight
        aspects = lg.compute_aspects(
            self.layout, self._readings({"SA": OCC}, turnouts={"T1": "diverging"})
        )
        self.assertIs(aspects["C2-A"], YELLOW)

    def test_unknown_next_block_is_yellow(self) -> None:
        # MB is not known (no reading at all), and C1-A may reach MB through T3.
        readings = lg.Readings(
            occupancy={block: CLEAR for block in self.layout.blocks if block != "MB"},
            power=POWERED,
        )
        self.assertIs(lg.compute_aspects(self.layout, readings)["C1-A"], YELLOW)

    def test_unknown_own_block_is_red(self) -> None:
        readings = lg.Readings(occupancy={b: CLEAR for b in self.layout.blocks if b != "C2"}, power=POWERED)
        self.assertIs(lg.compute_aspects(self.layout, readings)["C2-A"], RED)

    def test_dead_end_ahead_is_green(self) -> None:
        layout = build(
            '[["X.B", "Y.A"]]',
            '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"',
            heads='[[heads]]\nblock = "Y"\nend = "A"\nlamp = { driver = "led1", red = 0, green = 1 }',
        )
        readings = lg.Readings(occupancy={"X": CLEAR, "Y": CLEAR}, power=POWERED)
        self.assertIs(lg.compute_aspects(layout, readings)["Y-A"], GREEN)

    def test_turnout_cycle_terminates_and_finds_the_block(self) -> None:
        layout = build(
            '[["X.A", "T1.trunk"], ["T1.straight", "T2.trunk"], ["T2.straight", "T1.diverging"], ["T2.diverging", "X.B"]]',
            '[[blocks]]\nid = "X"',
            turnouts='[[turnouts]]\nid = "T1"\n[[turnouts]]\nid = "T2"',
        )
        self.assertEqual(lg.next_blocks(layout, lay.Port("X", "A"), {}), frozenset({"X"}))


class OutputTests(unittest.TestCase):
    class Bus:
        def __init__(self) -> None:
            self.sent = []

        def write(self, address, data):
            self.sent.append((address, bytes(data)))

        def close(self):
            pass

    def test_pca9685_init_and_on_off_registers(self) -> None:
        bus = self.Bus()
        board = out.Pca9685(bus, 0x40)
        self.assertEqual(bus.sent[:2], [(0x40, b"\x00\x10"), (0x40, b"\x00\x00")])
        bus.sent.clear()
        board.set_channel(3, True)  # register base 0x06 + 4 * 3 = 0x12
        self.assertEqual(
            bus.sent,
            [(0x40, b"\x12\x00"), (0x40, b"\x13\x10"), (0x40, b"\x14\x00"), (0x40, b"\x15\x00")],
        )
        bus.sent.clear()
        board.set_channel(3, False)
        self.assertEqual(
            bus.sent,
            [(0x40, b"\x12\x00"), (0x40, b"\x13\x00"), (0x40, b"\x14\x00"), (0x40, b"\x15\x10")],
        )

    def test_pca9685_invert_swaps_the_levels(self) -> None:
        bus = self.Bus()
        board = out.Pca9685(bus, 0x41, invert=True)
        bus.sent.clear()
        board.set_channel(0, True)  # lit, but inverted: the chip's full-off register is written
        self.assertEqual(bus.sent[-1], (0x41, b"\x09\x10"))

    def test_pca9685_rejects_channel_outside_range(self) -> None:
        board = out.Pca9685(self.Bus(), 0x40)
        with self.assertRaises(ValueError):
            board.set_channel(16, True)

    def test_open_outputs_one_board_per_driver(self) -> None:
        layout = example_layout()
        created = []

        class FakeI2C(self.Bus):
            def __init__(self, bus):
                super().__init__()
                created.append(bus)

        original = out.LinuxI2C
        out.LinuxI2C = FakeI2C
        try:
            outputs, writers = out.open_outputs(layout)
        finally:
            out.LinuxI2C = original
        self.assertEqual(set(outputs), {"led1", "led2"})
        self.assertEqual(created, [1])  # both boards share bus 1, so one writer
        self.assertEqual(len(writers), 1)


class SensorTests(unittest.TestCase):
    def test_levels_become_occupancy_and_power(self) -> None:
        layout = example_layout()
        # Optocoupler pulls the pin low when occupied (active low): C1 low means occupied.
        levels = {pin: True for pin in EXAMPLE_LAYOUT_BLOCKS.values()}
        levels[EXAMPLE_LAYOUT_BLOCKS["C1"]] = False
        levels[25] = True  # track sense, active high: power present
        bank = inp.SensorBank(layout, lambda pin, pull_up: inp.FixedPin(levels[pin]))
        readings = bank.read({"T1": "straight"})
        self.assertIs(readings.occupancy["C1"], OCC)
        self.assertIs(readings.occupancy["MA"], CLEAR)
        self.assertIs(readings.power.track, True)
        self.assertIsNone(readings.power.short)
        self.assertEqual(readings.turnouts, {"T1": "straight"})

    def test_a_failing_read_is_unknown_not_clear(self) -> None:
        class Broken:
            def read(self):
                raise OSError("no bus")

            def close(self):
                pass

        layout = example_layout()
        bank = inp.SensorBank(layout, lambda pin, pull_up: Broken())
        readings = bank.read({})
        self.assertTrue(all(state is UNK for state in readings.occupancy.values()))
        self.assertIsNone(readings.power.track)

    def test_unwired_sensors_are_unknown(self) -> None:
        layout = build('[["X.A", "Y.A"]]', '[[blocks]]\nid = "X"\n[[blocks]]\nid = "Y"')
        bank = inp.SensorBank(layout, lambda pin, pull_up: inp.FixedPin(True))
        readings = bank.read({})
        self.assertEqual(readings.occupancy, {"X": UNK, "Y": UNK})
        self.assertIsNone(readings.power.track)


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def reading(state: mg.MegaOccupancy, name: str = "B1"):
    """True, False, or None when the channel has no fresh report."""
    try:
        return state.condition(name)
    except mg.SensorUnavailable:
        return None


def wait_for(check, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.01)
    return False


MEGA_BLOCK = '[[blocks]]\nid = "X"\noccupancy = { kind = "mega", port = "/dev/ttyACM0", name = "B1" }\n'


class MegaTests(unittest.TestCase):
    def test_layout_accepts_a_mega_channel_for_block_occupancy(self) -> None:
        layout = build('[["X.A", "Y.A"]]', MEGA_BLOCK + '[[blocks]]\nid = "Y"')
        sensor = layout.blocks["X"].occupancy
        self.assertEqual((sensor.kind, sensor.port, sensor.name, sensor.active), ("mega", "/dev/ttyACM0", "B1", "high"))
        self.assertEqual(inp.mega_ports(layout), ["/dev/ttyACM0"])
        self.assertTrue(any("block Y has no occupancy sensor" in w for w in layout.warnings))

    def test_mega_sensor_needs_port_and_name(self) -> None:
        no_port = '[[blocks]]\nid = "X"\noccupancy = { kind = "mega", name = "B1" }\n[[blocks]]\nid = "Y"'
        no_name = '[[blocks]]\nid = "X"\noccupancy = { kind = "mega", port = "/dev/ttyACM0" }\n[[blocks]]\nid = "Y"'
        expect_error(self, "port is required", lambda: build('[["X.A", "Y.A"]]', no_port))
        expect_error(self, "name is required", lambda: build('[["X.A", "Y.A"]]', no_name))

    def test_mega_sensor_takes_no_pin_or_active_level(self) -> None:
        with_pin = MEGA_BLOCK.replace('name = "B1" }', 'name = "B1", pin = 5 }')
        with_active = MEGA_BLOCK.replace('name = "B1" }', 'name = "B1", active = "low" }')
        expect_error(self, "kind 'mega' takes no pin", lambda: build('[["X.A", "Y.A"]]', with_pin + '[[blocks]]\nid = "Y"'))
        expect_error(self, "kind 'mega' takes no active", lambda: build('[["X.A", "Y.A"]]', with_active + '[[blocks]]\nid = "Y"'))

    def test_power_sensors_cannot_be_mega(self) -> None:
        text = """
schema_version = 1
connections = []

[[drivers]]
name = "led1"
kind = "pca9685"
bus = 1
address = 0x40

[[blocks]]
id = "X"

[power]
track = { kind = "mega", port = "/dev/ttyACM0", name = "T" }
lamp = { driver = "led1", red = 14, green = 15 }
"""
        expect_error(self, "must be one of gpio, none", lambda: lay.parse_layout(tomllib.loads(text)))

    def test_one_mega_channel_cannot_serve_two_blocks(self) -> None:
        second = '[[blocks]]\nid = "Y"\noccupancy = { kind = "mega", port = "/dev/ttyACM0", name = "B1" }'
        expect_error(self, "already used by block X", lambda: build('[["X.A", "Y.B"]]', MEGA_BLOCK + second))

    def test_occ_lines_are_read_and_other_lines_ignored(self) -> None:
        state = mg.MegaOccupancy("/dev/ttyACM0", clock=FakeClock())
        self.assertFalse(state.feed("READY bd20_occupancy B1 pin 24"))
        self.assertFalse(state.feed("ERR checksum"))
        self.assertFalse(state.feed("OCC B1 MAYBE"))
        self.assertTrue(state.feed("OCC B1 OCCUPIED\r"))
        self.assertIs(reading(state), True)

    def test_a_report_goes_stale_after_three_seconds(self) -> None:
        clock = FakeClock()
        state = mg.MegaOccupancy("/dev/ttyACM0", stale_after=3.0, clock=clock)
        state.feed("OCC B1 CLEAR")
        clock.now += 2.0
        self.assertIs(reading(state), False)
        clock.now += 1.5  # 3.5 s after the report
        self.assertIsNone(reading(state))
        state.feed("OCC B1 OCCUPIED")
        self.assertIs(reading(state), True)

    def test_a_channel_never_reported_is_unknown(self) -> None:
        state = mg.MegaOccupancy("/dev/ttyACM0", clock=FakeClock())
        self.assertIsNone(reading(state))

    def test_bank_reads_the_mega_and_goes_unknown_when_silent(self) -> None:
        layout = build('[["X.A", "Y.A"]]', MEGA_BLOCK + '[[blocks]]\nid = "Y"')
        clock = FakeClock()
        state = mg.MegaOccupancy("/dev/ttyACM0", clock=clock)
        bank = inp.SensorBank(layout, lambda pin, pull_up: inp.FixedPin(True), megas={"/dev/ttyACM0": state})
        state.feed("OCC B1 OCCUPIED")
        readings = bank.read({})
        self.assertIs(readings.occupancy["X"], OCC)
        self.assertIs(readings.occupancy["Y"], UNK)
        clock.now += 10.0
        self.assertIs(bank.read({}).occupancy["X"], UNK)

    def test_bank_needs_a_feed_for_each_mega_port(self) -> None:
        layout = build('[["X.A", "Y.A"]]', MEGA_BLOCK + '[[blocks]]\nid = "Y"')
        with self.assertRaises(lay.LayoutError):
            inp.SensorBank(layout, lambda pin, pull_up: inp.FixedPin(True))

    def test_reader_thread_feeds_lines_split_across_reads(self) -> None:
        read_fd, write_fd = os.pipe()
        state = mg.MegaOccupancy("/dev/ttyACM0")
        reader = mg.MegaSerialReader(state, open_port=lambda port: read_fd, retry_s=0.01)
        reader.start()
        try:
            os.write(write_fd, b"READY bd20_occupancy B1 pin 24\r\nOCC B1 OCC")
            os.write(write_fd, b"UPIED\n")
            self.assertTrue(wait_for(lambda: reading(state) is True))
        finally:
            reader.stop()  # the reader closes read_fd when it stops
            os.close(write_fd)

    def test_reader_retries_until_the_port_opens(self) -> None:
        read_fd, write_fd = os.pipe()
        calls = []

        def open_port(port: str) -> int:
            calls.append(port)
            if len(calls) == 1:
                raise BlockingIOError("port held by another program")
            return read_fd

        state = mg.MegaOccupancy("/dev/ttyACM0")
        reader = mg.MegaSerialReader(state, open_port=open_port, retry_s=0.01)
        reader.start()
        try:
            os.write(write_fd, b"OCC B1 CLEAR\n")
            self.assertTrue(wait_for(lambda: reading(state) is False))
        finally:
            reader.stop()
            os.close(write_fd)
        self.assertGreaterEqual(len(calls), 2)


OVAL_SIGNALS = REPO / "kitt" / "layouts" / "oval-4x8" / "block_signals.toml"
BD20_SKETCH = REPO / "firmware" / "arduino" / "bd20_occupancy" / "bd20_occupancy.ino"


class OvalLayoutTests(unittest.TestCase):
    def test_the_oval_draft_loads_with_six_blocks_and_b1_on_the_mega(self) -> None:
        layout = lay.load_layout(OVAL_SIGNALS)
        self.assertEqual(sorted(layout.blocks), ["east_curve", "north_bypass", "north_main", "south_bypass", "south_main", "west_curve"])
        self.assertEqual(sorted(layout.turnouts), ["T1", "T2", "T3", "T4"])
        self.assertEqual(len(layout.heads), 12)
        self.assertEqual(layout.blocks["west_curve"].occupancy.kind, "mega")
        self.assertEqual(inp.mega_ports(layout), ["/dev/ttyACM0"])

    def test_every_block_end_has_a_head_and_every_turnout_leg_is_wired(self) -> None:
        layout = lay.load_layout(OVAL_SIGNALS)
        unwired = [w for w in layout.warnings if "not connected" in w or "no signal head" in w]
        self.assertEqual(unwired, [])

    def test_the_mega_channel_name_matches_the_sketch(self) -> None:
        layout = lay.load_layout(OVAL_SIGNALS)
        sketch = BD20_SKETCH.read_text(encoding="utf-8")
        match = re.search(r'kBlockName\[\] = "([^"]+)"', sketch)
        self.assertIsNotNone(match)
        self.assertEqual(layout.blocks["west_curve"].occupancy.name, match.group(1))


class ControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.layout = example_layout()
        self.outputs = {name: out.RecordingOutput() for name in self.layout.drivers}
        self.occupancy = {block: CLEAR for block in self.layout.blocks}
        self.turnouts = {}
        self.power = POWERED
        self.fail = False

    def _read(self):
        if self.fail:
            raise RuntimeError("sensor bus down")
        return lg.Readings(occupancy=dict(self.occupancy), power=self.power, turnouts=dict(self.turnouts))

    def _writes(self) -> int:
        return sum(len(recorder.writes) for recorder in self.outputs.values())

    def test_first_cycle_writes_every_lamp_then_only_changes(self) -> None:
        controller = ctl.Controller(self.layout, self.outputs, self._read, refresh_every=0)
        controller.cycle()
        self.assertEqual(self._writes(), 13 * 2)  # 13 lamps, 2 channels each
        before = self._writes()
        controller.cycle()
        self.assertEqual(self._writes(), before)  # nothing changed, nothing written
        self.occupancy["C1"] = OCC
        controller.cycle()
        # Only C1-A and C1-B change. The heads that look into C1 are already red, since their turnouts are
        # unknown. Each lamp is two channel writes.
        self.assertEqual(self._writes() - before, 2 * 2)

    def test_refresh_rewrites_everything(self) -> None:
        controller = ctl.Controller(self.layout, self.outputs, self._read, refresh_every=2)
        controller.cycle()
        controller.cycle()  # second cycle is a refresh
        self.assertEqual(self._writes(), 2 * 13 * 2)

    def test_sensor_failure_shows_all_red(self) -> None:
        controller = ctl.Controller(self.layout, self.outputs, self._read, refresh_every=0)
        controller.cycle()
        self.fail = True
        aspects = controller.cycle()
        self.assertTrue(all(aspect is RED for aspect in aspects.values()))
        for lamp in self.layout.lamps().values():
            recorder = self.outputs[lamp.driver]
            self.assertTrue(recorder.lit[lamp.red])
            self.assertFalse(recorder.lit[lamp.green])

    def test_unknown_power_flashes_red(self) -> None:
        self.power = lg.PowerReading(track=None, short=None)
        controller = ctl.Controller(self.layout, self.outputs, self._read, refresh_every=0)
        lamp = self.layout.lamps()["power"]
        recorder = self.outputs[lamp.driver]
        shown = []
        for _ in range(4):
            controller.cycle()
            shown.append((recorder.lit[lamp.red], recorder.lit[lamp.green]))
        self.assertEqual(shown, [(True, False), (False, False), (True, False), (False, False)])
        self.assertIs(controller.aspects["power"], FLASHING)

    def test_flashing_power_is_the_only_lamp_rewritten_each_cycle(self) -> None:
        self.power = lg.PowerReading(track=None, short=None)
        controller = ctl.Controller(self.layout, self.outputs, self._read, refresh_every=0)
        controller.cycle()
        before = self._writes()
        controller.cycle()
        self.assertEqual(self._writes() - before, 2)  # the power lamp's two channels, nothing else

    def test_all_red_on_shutdown(self) -> None:
        controller = ctl.Controller(self.layout, self.outputs, self._read, refresh_every=0)
        controller.cycle()
        controller.all_red()
        for lamp in self.layout.lamps().values():
            recorder = self.outputs[lamp.driver]
            self.assertTrue(recorder.lit[lamp.red])
            self.assertFalse(recorder.lit[lamp.green])

    def test_missing_driver_output_is_rejected(self) -> None:
        with self.assertRaises(lay.LayoutError):
            ctl.Controller(self.layout, {}, self._read)


class CommandLineTests(unittest.TestCase):
    def _run(self, *argv: str):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def test_validate_example(self) -> None:
        code, text = self._run("validate", str(EXAMPLE))
        self.assertEqual(code, 0)
        self.assertIn("OK:", text)
        self.assertIn("12 heads", text)

    def test_simulate_shows_yellow_for_head_facing_an_occupied_block(self) -> None:
        code, text = self._run("simulate", str(EXAMPLE), "--occupied", "MA")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"C2-A\s+yellow")  # C2-A looks at MA through T1, position unknown
        self.assertRegex(text, r"MA-A\s+red")  # own block occupied

    def test_explain_marks_a_head_whose_branch_is_set_away(self) -> None:
        code, text = self._run("explain", str(EXAMPLE), "--turnout", "T4=diverging")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"MB-A .*red: a turnout branch")

    def test_simulate_shows_power_flashing_when_track_state_unknown(self) -> None:
        code, text = self._run("simulate", str(EXAMPLE), "--power", "unknown")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"power\s+flashing")

    def test_simulate_rejects_unknown_block(self) -> None:
        code, _ = self._run("simulate", str(EXAMPLE), "--occupied", "NOPE")
        self.assertEqual(code, 2)

    def test_invalid_layout_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "bad.toml"
            path.write_text("schema_version = 1\nbogus = true\n", encoding="utf-8")
            code, _ = self._run("validate", str(path))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
