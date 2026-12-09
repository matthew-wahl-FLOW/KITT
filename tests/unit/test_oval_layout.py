"""Checks for the 4' x 8' oval plan in kitt/layouts/oval-4x8. Text and TOML only; no hardware."""

import pathlib
import re
import unittest
import xml.dom.minidom

from services.pi_services import dispatch_map as dm

REPO = pathlib.Path(__file__).resolve().parents[2]
LAYOUT = REPO / "kitt" / "layouts" / "oval-4x8"
SKETCH = LAYOUT / "myAutomation.ino"
MAP = LAYOUT / "map.toml"

BLOCKS = {
    "BLOCK_WEST_CURVE": 1, "BLOCK_EAST_CURVE": 2,
    "BLOCK_NORTH_MAIN": 3, "BLOCK_NORTH_BYPASS": 4,
    "BLOCK_SOUTH_MAIN": 5, "BLOCK_SOUTH_BYPASS": 6,
}


def code_lines():
    return [line.split("//", 1)[0] for line in SKETCH.read_text().splitlines()]


class OvalLayoutTests(unittest.TestCase):
    def test_map_validates_against_the_candidate_sketch(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        dmap = dm.load_map(MAP, manifest)
        self.assertEqual({b.ex_id for b in dmap.blocks.values()}, set(BLOCKS.values()))
        self.assertEqual(dmap.targets, {})
        self.assertEqual(dmap.site.live_signoff, "")
        self.assertTrue(all(b.occupancy_sensor is None for b in dmap.blocks.values()))

    def test_six_blocks(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        blocks = {k: v for k, v in manifest.aliases.items() if k.startswith("BLOCK_")}
        self.assertEqual(blocks, BLOCKS)

    def test_each_route_sets_both_turnouts_of_one_straight_the_same_way(self) -> None:
        text = "\n".join(code_lines())
        routes = dict(re.findall(r'ROUTE\((\d+), "[^"]*"\)(.*?)DONE', text, re.S))
        expected = {
            "11": ("CLOSE", {"T_NORTH_WEST", "T_NORTH_EAST"}),
            "12": ("THROW", {"T_NORTH_WEST", "T_NORTH_EAST"}),
            "13": ("CLOSE", {"T_SOUTH_WEST", "T_SOUTH_EAST"}),
            "14": ("THROW", {"T_SOUTH_WEST", "T_SOUTH_EAST"}),
        }
        self.assertEqual(set(routes), set(expected))
        for route_id, (verb, turnouts) in expected.items():
            steps = re.findall(r"\b([A-Z]+)\((\w+)\)", routes[route_id])
            self.assertEqual({v for v, _ in steps}, {verb}, route_id)
            self.assertEqual({t for _, t in steps}, turnouts, route_id)

    def test_candidate_sketch_moves_nothing(self) -> None:
        text = "\n".join(code_lines())
        for macro in ("FWD", "REV", "SPEED", "STOP", "ESTOP", "SETLOCO", "SENDLOCO", "POWERON", "POWEROFF",
                      "AUTOSTART", "AUTOMATION", "SEQUENCE", "START", "FON", "FOFF", "SET_TRACK",
                      "TURNOUT", "SERVO_TURNOUT", "PIN_TURNOUT"):
            self.assertIsNone(re.search(rf"(?<![A-Z_]){macro}\(|(?<![A-Z_]){macro}\b(?!_)", text), macro)
        self.assertEqual(len(re.findall(r"\bVIRTUAL_TURNOUT\(", text)), 4)

    def test_track_plan_is_valid_svg(self) -> None:
        doc = xml.dom.minidom.parse(str(LAYOUT / "track-plan.svg"))
        self.assertEqual(doc.documentElement.tagName, "svg")


if __name__ == "__main__":
    unittest.main()
