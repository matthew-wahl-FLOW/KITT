"""Tests for the joins between Cirkitt's wiring and the device inventory (cirkitt_inventory.py).
Text only, no hardware."""

import pathlib
import re
import tempfile
import unittest

from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_inventory as cinv
from services.pi_services import cirkitt_scene as cs
from services.pi_services import kitt_inventory as ki
from services.pi_services import occupancy as occ
from tests.unit import test_cirkitt_erc as bench


def inventory(*items) -> ki.Inventory:
    return ki.parse({"schema_version": 1, "items": [dict(i) for i in items]})


def detector(stage="installed", pin="D2", item_pin="LOGIC", place="det", **extra):
    raw = {"id": "det_1", "title": "Detector", "kind": "sensor", "stage": stage, "place": place, "board": "mega",
           "pins": [{"board": "mega", "pin": pin, "role": "digital-in", "item_pin": item_pin, "assigned": "proposed"}]}
    if stage in ki.NEEDS_EVIDENCE:
        raw["evidence"] = "seen on the bench"
    raw.update(extra)
    return raw


def levels(findings, rule):
    return [f.level for f in findings if f.rule == rule]


class ItemCheckTests(unittest.TestCase):
    def test_wired_as_assigned(self) -> None:
        w = bench.wiring([("W1", "det:LOGIC", "mega:D2")])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector())), "wired as assigned"), [ce.OK])

    def test_through_a_series_resistor(self) -> None:
        w = bench.wiring([("W1", "det:LOGIC", "r1:1"), ("W2", "r1:2", "mega:D2")])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector())), "wired as assigned"), [ce.OK])

    def test_wired_to_another_pin(self) -> None:
        w = bench.wiring([("W1", "det:LOGIC", "mega:IN")])
        found = cinv.check_items(w, inventory(detector()))
        self.assertEqual(levels(found, "wired as assigned"), [ce.ERROR])
        self.assertIn("mega:IN", found[0].text)

    def test_not_wired_yet_depends_on_the_stage(self) -> None:
        w = bench.wiring([])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector("planned"))), "wired as assigned"), [ce.INFO])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector("installed"))), "wired as assigned"), [ce.WARN])

    def test_names_must_exist(self) -> None:
        w = bench.wiring([])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector(place="nowhere"))), "inventory place"),
                         [ce.ERROR])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector(item_pin="NOPE"))), "inventory pin"),
                         [ce.ERROR])
        self.assertEqual(levels(cinv.check_items(w, inventory(detector(pin="D40"))), "inventory pin"), [ce.ERROR])

    def test_an_unplaced_board_cannot_be_checked(self) -> None:
        w = bench.wiring([], places=[{"id": "det", "part": "detector", "ref": "U2"}])
        found = cinv.check_items(w, inventory(detector()))
        self.assertEqual([(f.level, f.subject) for f in found], [(ce.CANNOT, "board mega")])


class DetectorStageTests(unittest.TestCase):
    """Each test writes its own occupancy.toml (a copy of the oval's, with mega:B1 at west_curve
    commissioned or not), so the real file's state does not matter."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.layout = pathlib.Path(self.tmp.name)
        self.real = (cinv.DEFAULT_LAYOUT / occ.CONFIG_FILE).read_text()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def layout_with(self, commissioned: bool) -> pathlib.Path:
        text = re.sub(r'(sensor = "mega:B1"[^\[]*?commissioned = )(true|false)',
                      lambda m: m.group(1) + ("true" if commissioned else "false"), self.real, count=1)
        self.assertIn("mega:B1", text)
        (self.layout / occ.CONFIG_FILE).write_text(text)
        return self.layout

    def item(self, stage):
        raw = {"id": "bd20_b1", "title": "BD20 B1", "kind": "sensor", "stage": stage, "board": "mega",
               "pins": [{"board": "mega", "pin": "D24", "role": "digital-in", "item_pin": "LOGIC",
                         "assigned": "firmware", "firmware": "detectors:B1"}]}
        if stage in ki.NEEDS_EVIDENCE:
            raw["evidence"] = "on the layout"
        return raw

    def test_commissioned_and_confirmed_agree(self) -> None:
        found = cinv.check_detectors(inventory(self.item("confirmed")), self.layout_with(True))
        self.assertEqual(levels(found, "detector stage"), [ce.OK])

    def test_commissioned_but_only_tested_is_an_error(self) -> None:
        found = cinv.check_detectors(inventory(self.item("tested")), self.layout_with(True))
        self.assertEqual(levels(found, "detector stage"), [ce.ERROR])
        self.assertIn("owner decides", found[0].text)

    def test_confirmed_but_not_commissioned_is_a_warning(self) -> None:
        found = cinv.check_detectors(inventory(self.item("confirmed")), self.layout_with(False))
        self.assertEqual(levels(found, "detector stage"), [ce.WARN])
        found = cinv.check_detectors(inventory(self.item("tested")), self.layout_with(False))
        self.assertEqual(levels(found, "detector stage"), [ce.OK])

    def test_a_detector_with_no_item(self) -> None:
        self.assertEqual(levels(cinv.check_detectors(inventory(), self.layout_with(True)), "detector stage"),
                         [ce.WARN])

    def test_unreadable_layout(self) -> None:
        found = cinv.check_detectors(inventory(), self.layout / "no-such-folder")
        self.assertEqual(found[0].level, ce.CANNOT)


class SceneStageTests(unittest.TestCase):
    def test_stage_badges_and_details(self) -> None:
        w = bench.wiring([("W1", "det:LOGIC", "mega:D2")])
        inv = inventory(detector("tested"))
        stages = {p: i.stage for p, i in cinv.stage_by_place(inv).items()}
        scene = cs.build_scene(w, stages)
        self.assertEqual(scene.boxes["det"].stage, "tested")
        self.assertEqual(scene.boxes["mega"].stage, "")
        text = "\n".join(cs.place_details(w, "det", inv.items[0]))
        self.assertIn("Stage: tested", text)
        self.assertIn("Assigned: LOGIC -> mega:D2", text)
        self.assertIn("Stage: not in the device inventory", "\n".join(cs.place_details(w, "mega")))

    def test_real_files(self) -> None:
        inv, problem = cinv.load()
        self.assertIsNotNone(inv, problem)
        self.assertEqual(cinv.stage_by_place(inv)["bd20"].id, "bd20_b1")
        self.assertEqual(cinv.stage_by_place(inv)["csb1"].stage, "confirmed")


if __name__ == "__main__":
    unittest.main()
