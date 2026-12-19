"""Block occupancy lights (block_lights.py): lights 2 (sensor) and 3 (logic) of each block.

Meanings approved by the owner 2026-12-12: steady = occupied, fast blink = a train about to enter,
wink = unknown, dark = known clear only; ON beats APPROACHING beats UNKNOWN. Nothing here opens a device:
reports are built in memory or written to a temporary folder.
"""

from __future__ import annotations

import ast
import json
import pathlib
import tempfile
import tomllib
import unittest

from services.pi_services import block_lights as bl
from services.pi_services import link_occupancy as lo
from services.pi_services import occupancy as oc
from tests.unit.test_occupancy import line, tracker

REPO = pathlib.Path(__file__).resolve().parents[2]
OVAL = REPO / "kitt" / "layouts" / "oval-4x8"
SIX = ("west_curve", "east_curve", "north_main", "north_bypass", "south_main", "south_bypass")


def block(name, state, source, trains=()):
    return oc.BlockReport(name, state, source, "test", tuple(trains))


def report(blocks, ts=100.0):
    return oc.Report({b.block: b for b in blocks}, {}, (), None, ts)


class MeaningTests(unittest.TestCase):
    def test_sensor_light(self) -> None:
        cases = [
            (block("b", oc.OCCUPIED, oc.SENSOR), bl.ON),                      # detector says occupied, no train known
            (block("b", oc.OCCUPIED, oc.SENSOR_LOGIC, ["6313"]), bl.ON),      # detector and logic agree
            (block("b", oc.CLEAR, oc.SENSOR), bl.OFF),                        # trusted detector reads clear
            (block("b", oc.OCCUPIED, oc.LOGIC, ["6313"]), bl.UNKNOWN),        # logic only (no / uncommissioned detector)
            (block("b", oc.CLEAR, oc.LOGIC), bl.UNKNOWN),                     # proven clear by an admin, no detector
            (block("b", oc.UNKNOWN, oc.UNKNOWN), bl.UNKNOWN),                 # no detector, stale, uncommissioned CLEAR
            (block("b", oc.UNKNOWN, oc.UNKNOWN, ["6313"]), bl.UNKNOWN),       # sensor clear, logic disagrees
            (None, bl.UNKNOWN),
        ]
        for found, want in cases:
            self.assertEqual(bl.sensor_light(found), want, found)

    def test_logic_light(self) -> None:
        cases = [
            (block("b", oc.OCCUPIED, oc.SENSOR), bl.UNKNOWN),                 # a detection no train accounts for
            (block("b", oc.OCCUPIED, oc.SENSOR_LOGIC, ["6313"]), bl.ON),
            (block("b", oc.OCCUPIED, oc.LOGIC, ["6313"]), bl.ON),
            (block("b", oc.UNKNOWN, oc.UNKNOWN, ["6313"]), bl.ON),            # logic says a train may be here
            (block("b", oc.CLEAR, oc.SENSOR), bl.OFF),
            (block("b", oc.CLEAR, oc.LOGIC), bl.OFF),
            (block("b", oc.UNKNOWN, oc.UNKNOWN), bl.UNKNOWN),
            (None, bl.UNKNOWN),
        ]
        for found, want in cases:
            self.assertEqual(bl.logic_light(found), want, found)

    def test_occupied_beats_approaching_beats_unknown_and_clear(self) -> None:
        self.assertEqual(bl.with_approach(bl.ON, True), bl.ON)
        self.assertEqual(bl.with_approach(bl.UNKNOWN, True), bl.APPROACHING)
        self.assertEqual(bl.with_approach(bl.OFF, True), bl.APPROACHING)
        for state in bl.STATES:
            self.assertEqual(bl.with_approach(state, False), state)

    def test_lights_per_block_in_order(self) -> None:
        rep = report([block("a", oc.OCCUPIED, oc.SENSOR_LOGIC, ["6313"]), block("b", oc.CLEAR, oc.SENSOR),
                      block("c", oc.UNKNOWN, oc.UNKNOWN)])
        self.assertEqual(bl.lights(rep, ["b", "a"], ["a", "b", "c", "missing"]),
                         [(bl.ON, bl.ON), (bl.APPROACHING, bl.APPROACHING), (bl.UNKNOWN, bl.UNKNOWN),
                          (bl.UNKNOWN, bl.UNKNOWN)])

    def test_no_report_is_all_unknown_even_when_approaching(self) -> None:
        self.assertEqual(bl.lights(None, ["a"], ["a", "b"]), [(bl.UNKNOWN, bl.UNKNOWN)] * 2)

    def test_encode(self) -> None:
        self.assertEqual(bl.encode([(bl.ON, bl.OFF), (bl.APPROACHING, bl.UNKNOWN)]), "L1023\n")
        self.assertEqual(bl.encode(bl.all_unknown(6)), "L" + "3" * 12 + "\n")

    def test_parse_light_pins(self) -> None:
        ready = "READY kitt_mega 3 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 2,3 lights A0,A1,A2,A3,D44,D45"
        self.assertEqual(bl.parse_light_pins(ready), ("A0", "A1", "A2", "A3", "D44", "D45"))
        self.assertIsNone(bl.parse_light_pins("READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31"))
        pca = "READY kitt_mega 3 occ B1:24 lights " + ",".join(f"0x40:{c}" for c in range(12)) + " bar 2,3"
        self.assertEqual(bl.parse_light_pins(pca), tuple(f"0x40:{c}" for c in range(12)))


class ConfigTests(unittest.TestCase):
    def test_the_oval_file_lists_the_six_blocks_in_order(self) -> None:
        config = bl.load_config(bl.CONFIG_PATH)
        self.assertEqual(config.ids, SIX)
        self.assertEqual([b.label for b in config.blocks], ["B1", "B2", "B3", "B4", "B5", "B6"])
        with open(OVAL / "block_signals.toml", "rb") as fh:
            layout_blocks = {b["id"] for b in tomllib.load(fh)["blocks"]}
        self.assertTrue(set(config.ids) <= layout_blocks)

    def test_bad_files_are_refused(self) -> None:
        bad = [
            {},
            {"schema_version": 1},
            {"schema_version": 1, "lights": [{"block": "a"}]},
            {"schema_version": 1, "lights": [{"block": "a", "label": "B1"}, {"block": "a", "label": "B2"}]},
            {"schema_version": 1, "lights": [{"block": "a", "label": "B1"}, {"block": "b", "label": "B1"}]},
            {"schema_version": 1, "lights": [{"block": "", "label": "B1"}]},
            {"schema_version": 1, "lights": [{"block": f"b{i}", "label": f"B{i}"} for i in range(17)]},
        ]
        for data in bad:
            with self.assertRaises(bl.ConfigError, msg=data):
                bl.parse_config(data)


class SharedReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, rep, approaching=None) -> None:
        body = oc.report_to_dict(rep)
        if approaching is not None:
            body[bl.APPROACHING_KEY] = approaching
        lo.write_json_atomic(self.dir / lo.REPORT_FILE, body)

    def test_fresh_report_with_approaching(self) -> None:
        self.write(report([block("a", oc.CLEAR, oc.SENSOR)]), ["a"])
        rep, ahead, problem = bl.read_shared(self.dir, 101.0)
        self.assertEqual((ahead, problem), (("a",), ""))
        self.assertEqual(bl.lights(rep, ahead, ["a"]), [(bl.APPROACHING, bl.APPROACHING)])

    def test_stale_report_is_all_unknown_and_nothing_blinks(self) -> None:
        self.write(report([block("a", oc.OCCUPIED, oc.SENSOR_LOGIC, ["6313"])]), ["b"])
        rep, ahead, problem = bl.read_shared(self.dir, 100.0 + lo.REPORT_STALE_S + 1)
        self.assertIn("old", problem)
        self.assertEqual(ahead, ())
        self.assertEqual(bl.lights(rep, ahead, ["a", "b"]), [(bl.UNKNOWN, bl.UNKNOWN)] * 2)

    def test_missing_or_damaged(self) -> None:
        rep, ahead, problem = bl.read_shared(self.dir, 100.0)
        self.assertIsNone(rep)
        self.assertTrue(problem)
        self.write(report([block("a", oc.CLEAR, oc.SENSOR)]), "a")
        rep, ahead, problem = bl.read_shared(self.dir, 100.5)
        self.assertEqual(ahead, ())
        self.assertIn("damaged", problem)

    def test_an_old_report_without_approaching_is_read(self) -> None:
        self.write(report([block("a", oc.CLEAR, oc.SENSOR)]))
        self.assertEqual(bl.read_shared(self.dir, 100.5)[1:], ((), ""))


class SourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.now = [100.0]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def source(self) -> bl.LightsSource:
        return bl.LightsSource(bl.CONFIG_PATH, self.dir, clock=lambda: self.now[0])

    PINS = tuple(f"P{i}" for i in range(12))

    def test_no_light_pins_sends_nothing(self) -> None:
        src = self.source()
        for caps in (None, (), {}, {"lights": []}, "READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31"):
            self.assertIsNone(src.next_command(caps), caps)
            self.assertIn("no block lights", src.problem)

    def test_caps_as_a_ready_line_or_a_mapping(self) -> None:
        ready = "READY kitt_mega 2 occ B1:24 lamp 33,32,31 bar 2,3 lights 54,55,56,57,58,59,60,61,22,23,30,49"
        self.assertEqual(len(bl.light_pins(ready)), 12)
        self.assertEqual(bl.light_pins({"lights": [54, 55]}), ("54", "55"))
        self.assertEqual(self.source().next_command(ready), "L" + "3" * 12 + "\n")

    def test_no_report_sends_all_unknown(self) -> None:
        src = self.source()
        self.assertEqual(src.next_command(self.PINS), "L" + "3" * 12 + "\n")
        self.assertTrue(src.problem)

    def test_pin_count_mismatch_sends_unknown_for_the_mega_pins(self) -> None:
        src = self.source()
        self.assertEqual(src.next_command(self.PINS[:4]), "L3333\n")
        self.assertIn("4 block-light pins", src.problem)

    def test_report_to_line(self) -> None:
        blocks = [block("west_curve", oc.OCCUPIED, oc.SENSOR_LOGIC, ["6313"]),
                  block("east_curve", oc.UNKNOWN, oc.UNKNOWN)] + [block(b, oc.UNKNOWN, oc.UNKNOWN) for b in SIX[2:]]
        body = oc.report_to_dict(report(blocks, ts=100.0))
        body[bl.APPROACHING_KEY] = ["east_curve"]
        lo.write_json_atomic(self.dir / lo.REPORT_FILE, body)
        src = self.source()
        self.assertEqual(src.next_command(self.PINS), "L11" + "22" + "33" * 4 + "\n")
        self.assertEqual(src.problem, "")
        self.now[0] += lo.REPORT_STALE_S + 1                   # KITT LINK stopped writing: all unknown
        self.assertEqual(src.next_command(self.PINS), "L" + "3" * 12 + "\n")
        self.assertIn("old", src.problem)

    def test_a_bad_data_file_sends_all_unknown(self) -> None:
        bad = self.dir / "bad.toml"
        bad.write_text("schema_version = 2\n")
        src = bl.LightsSource(bad, self.dir, clock=lambda: 100.0)
        self.assertEqual(src.next_command(self.PINS), "L" + "3" * 12 + "\n")
        self.assertIn("schema_version", src.problem)


class TrackerSharesApproachingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_kitt_link_writes_the_approaching_blocks(self) -> None:
        state, track = tracker(self.dir)
        line(state, "rfid", "OCC B1 OCCUPIED", 100.0)
        track.feed(state, 100.2, ["east_curve", "", "east_curve"])
        raw = json.loads((self.dir / lo.REPORT_FILE).read_text())
        self.assertEqual(raw[lo.APPROACHING_KEY], ["east_curve"])
        rep, ahead, problem = bl.read_shared(self.dir, 100.5)
        self.assertEqual((ahead, problem), (("east_curve",), ""))
        # B1's BD20 is uncommissioned, but its OCCUPIED is trusted (light 2 on). The engine tracks the detection as
        # an unidentified train, so the logic light is on too.
        self.assertEqual(rep.blocks["west_curve"].trains, ("?1",))
        self.assertEqual(bl.lights(rep, ahead, SIX)[0], (bl.ON, bl.ON))
        # A change in the approaching blocks alone rewrites the file.
        track.feed(state, 100.4)
        self.assertEqual(json.loads((self.dir / lo.REPORT_FILE).read_text())[lo.APPROACHING_KEY], [])


class OpensNoDeviceTests(unittest.TestCase):
    def test_block_lights_imports_no_port_code(self) -> None:
        tree = ast.parse((REPO / "services" / "pi_services" / "block_lights.py").read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
        for forbidden in ("serial", "termios", "fcntl", "socket", "services.pi_services.mega_feed",
                          "services.pi_services.dccex_serial"):
            self.assertNotIn(forbidden, names)
        calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertNotIn("write_json_atomic", calls)          # it only reads KITT LINK's file


if __name__ == "__main__":
    unittest.main()
