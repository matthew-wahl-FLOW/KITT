"""Tests for Cirkitt Designer's drawing (cirkitt_scene.py) and the tab's non-GTK parts
(cirkitt_gui.py: the PNG render, fitting, the Simulate list). No window, no hardware."""

import importlib.util
import unittest

from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_gui as cgui
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_scene as cs
from services.pi_services import link_system as ls
from tests.unit import test_cirkitt_erc as bench


class SceneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.wiring = bench.wiring([("W1", "track:RAIL", "det:SENSE_IN", {"net": "DCC", "colour": "red/black", "awg": 14}),
                                    ("W2", "det:SENSE_OUT", "blk:RAIL", {"net": "DCC"}),
                                    ("W3", "det:LOGIC", "mega:D2", {"status": "known"})])
        self.scene = cs.build_scene(self.wiring)

    def test_system_devices_keep_their_system_page_place(self) -> None:
        det = self.wiring.system.devices["det"]
        box = self.scene.boxes["det"]
        self.assertEqual((box.x, box.y), (det.x, det.y))
        self.assertEqual(set(box.pins), {"SENSE_IN", "SENSE_OUT", "LOGIC"})

    def test_wiring_only_items_sit_beside_what_they_are_wired_to(self) -> None:
        det, blk = self.scene.boxes["det"], self.scene.boxes["blk"]
        self.assertGreater(blk.x, det.x + det.w)
        self.assertTrue(blk.placeholder)          # a wiring-only item is a placeholder until marked known

    def test_wires_start_and_end_on_their_pins(self) -> None:
        trace = next(t for t in self.scene.traces if t.wire == "W1")
        self.assertEqual(trace.points[0], self.scene.boxes["track"].pins["RAIL"].at)
        self.assertEqual(trace.points[-1], self.scene.boxes["det"].pins["SENSE_IN"].at)
        self.assertEqual(trace.rgb, cs.COLOURS["red"])
        self.assertAlmostEqual(trace.width, cs.wire_width(14))
        self.assertTrue(trace.dashed)                                  # a placeholder wire
        self.assertFalse(next(t for t in self.scene.traces if t.wire == "W3").dashed)
        self.assertIn("14 AWG", trace.label)

    def test_colours_and_widths(self) -> None:
        self.assertEqual(cs.wire_rgb(""), cs.UNKNOWN_RGB)
        self.assertEqual(cs.wire_rgb("Yellow, black"), cs.COLOURS["yellow"])
        self.assertEqual(cs.wire_rgb("teal"), cs.UNKNOWN_RGB)
        self.assertLess(cs.wire_width(30), cs.wire_width(12))

    def test_hits(self) -> None:
        box = self.scene.boxes["det"]
        self.assertEqual(cs.hit(self.scene, (box.x + box.w / 2, box.y + 5)), ("place", "det"))
        trace = next(t for t in self.scene.traces if t.wire == "W2")
        a, b = trace.points[2], trace.points[3]
        self.assertEqual(cs.hit(self.scene, ((a[0] + b[0]) / 2 + 2, (a[1] + b[1]) / 2)), ("wire", "W2"))
        self.assertIsNone(cs.hit(self.scene, (self.scene.left - 50, self.scene.top - 50)))

    def test_details_and_schedule(self) -> None:
        text = "\n".join(cs.place_details(self.wiring, "det"))
        self.assertIn("U2  DET", text)
        self.assertIn("W1: SENSE_IN -> TR1 RAIL (DCC)", text)
        text = "\n".join(cs.wire_details(self.wiring, "W1"))
        self.assertIn("Colour: red/black", text)
        self.assertIn("Gauge: 14 AWG", text)
        self.assertIn("Length: not recorded", text)
        rows = cs.schedule_rows(self.wiring)
        self.assertEqual(rows[0][0], "W1")
        self.assertEqual(rows[1][4:7], ("?", "?", "?"))

    def test_the_real_test_track_lays_out(self) -> None:
        wiring = cm.load_wiring()
        scene = cs.build_scene(wiring)
        self.assertEqual(len(scene.traces), len(wiring.wires))
        boxes = list(scene.boxes.values())
        for i, a in enumerate(boxes):                         # nothing drawn on top of anything else
            for b in boxes[i + 1:]:
                self.assertTrue(a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y,
                                (a.place, b.place))
        self.assertGreater(scene.width, 0)


class TabPartsTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("cairo"), "pycairo (python3-cairo) is not installed")
    def test_render_is_a_png(self) -> None:
        wiring = cm.load_wiring()
        scene = cs.build_scene(wiring)
        scale, offset = cgui.fit_view(scene, 800, 500)
        data = cgui.render_png(scene, 800, 500, scale, offset, ("wire", "W003"))
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertTrue(cgui.render_png(None, 200, 100, 1.0, (0, 0), error="cannot read").startswith(b"\x89PNG"))

    def test_fit_keeps_the_whole_drawing_in_view(self) -> None:
        scene = cs.build_scene(cm.load_wiring())
        scale, (ox, oy) = cgui.fit_view(scene, 1000, 600)
        self.assertGreaterEqual(scene.left * scale + ox, -0.01)
        self.assertLessEqual((scene.left + scene.width) * scale + ox, 1000.01)
        self.assertGreaterEqual(scene.top * scale + oy, -0.01)
        self.assertLessEqual((scene.top + scene.height) * scale + oy, 600.01)

    def test_simulate_list_is_worst_first(self) -> None:
        rows = cgui.simulate_rows(ls.load_system(), cm.load_wiring())
        order = [cgui.VERDICT_ORDER[r[0]] for r in rows]
        self.assertEqual(order, sorted(order))
        verdicts = {r[0] for r in rows}
        self.assertIn(cc.OK, verdicts)
        self.assertIn(ce.INFO, verdicts)
        self.assertTrue(any("Needs:" in r[3] for r in rows if r[0] == cc.CANNOT))
        self.assertEqual(cgui.simulate_rows(None, None), [])

    def test_model_reports_a_bad_file(self) -> None:
        model = cgui.Model(ls.REPO / "no-such-file.toml")
        self.assertIsNone(model.scene)
        self.assertIn("cannot read", model.error)


class BuildExportTests(unittest.TestCase):
    def test_no_build_export_from_an_unreviewed_draft(self) -> None:
        model = cgui.Model(ls.DEFAULT_SYSTEM)
        self.assertEqual(cgui.build_export_allowed(model), (True, ""))
        model.editing = True
        allowed, why = cgui.build_export_allowed(model)
        self.assertFalse(allowed)
        self.assertIn("UNREVIEWED DRAFT", why)
        model.editing, model.wiring = False, None
        self.assertFalse(cgui.build_export_allowed(model)[0])


class NoPycairoTests(unittest.TestCase):
    def test_drawing_unavailable_says_why(self) -> None:
        from unittest import mock
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertIn("python3-cairo", cgui.drawing_unavailable())
        if importlib.util.find_spec("cairo") is not None:
            self.assertEqual(cgui.drawing_unavailable(), "")


if __name__ == "__main__":
    unittest.main()
