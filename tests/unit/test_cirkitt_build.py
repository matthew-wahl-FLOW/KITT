"""Tests for Cirkitt Designer's Build outputs (cirkitt_build.py). Text only, no hardware."""

import contextlib
import csv
import io
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET

from services.pi_services import cirkitt_build as cb
from services.pi_services import cirkitt_model as cm
from tests.unit import test_cirkitt_erc as bench


def rows(text):
    return list(csv.reader(io.StringIO(text)))


class BuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self.wiring = bench.wiring([
            ("W1", "psu:V_POS", "mega:VIN", {"net": "12V", "colour": "red", "awg": 18, "length_m": 1.0, "status": "known"}),
            ("W2", "psu:V_NEG", "mega:GND", {"net": "GND", "colour": "black", "awg": 18, "length_m": 1.0}),
            ("W3", "track:RAIL", "det:SENSE_IN", {"net": "DCC", "colour": "red", "awg": 18, "length_m": 2.0}),
            ("W4", "det:SENSE_OUT", "blk:RAIL", {"net": "DCC"}),
        ])

    def test_wire_list(self) -> None:
        got = cb.wire_list(self.wiring)
        self.assertEqual(got[0][:3], ["wire", "from", "from part"])
        self.assertEqual(got[1][:2], ["W1", "PS1 V_POS"])
        self.assertEqual(got[1][9], "3.3")                     # 1 m in feet
        self.assertEqual(got[4][6:10], ["?", "?", "?", "?"])   # nothing recorded on W4: never guessed

    def test_cut_list_groups_by_gauge_and_colour(self) -> None:
        got = {(r.awg, r.colour): r for r in cb.cut_rows(self.wiring, slack=0.1)}
        red = got[(18, "red")]
        self.assertEqual(red.wires, 2)
        self.assertAlmostEqual(red.length_m, 3.0)
        self.assertAlmostEqual(red.with_slack_m, 3.3)
        unknown = got[(None, "")]
        self.assertIsNone(unknown.length_m)
        self.assertEqual(unknown.missing_length, 1)
        table = cb.cut_list(self.wiring, 0.1)
        self.assertIn("gauge not recorded", table[-1][-1])

    def test_bom(self) -> None:
        got = {row[0]: row for row in cb.bom(self.wiring)}
        self.assertEqual(got["rail"][1:3], ["2", "TR1 TR2"])
        self.assertEqual(got["rail"][5], "1 placeholder")
        self.assertIn("wire 18 AWG red", got)
        self.assertEqual(got["wire ? AWG ?"][5], "length not recorded")

    def test_netlist(self) -> None:
        text = cb.netlist(self.wiring)
        self.assertIn("12V: ", text)
        line = next(l for l in text.splitlines() if l.startswith("DCC:"))
        self.assertIn("U2.SENSE_IN", line)
        self.assertIn("TR2.RAIL", line)                       # through the detector's bridge

    def test_labels(self) -> None:
        texts = cb.label_texts(self.wiring)
        self.assertEqual(len(texts), 8)                       # two ends per wire
        self.assertEqual(texts[0], ("W1", "PS1 V_POS", "U1 VIN"))
        self.assertEqual(texts[1], ("W1", "U1 VIN", "PS1 V_POS"))
        svg = ET.fromstring(cb.labels_svg(self.wiring))
        rects = [e for e in svg.iter() if e.tag.endswith("rect")]
        self.assertEqual(len(rects), 8)

    def test_labels_run_onto_a_second_sheet(self) -> None:
        wires = [(f"W{i}", "track:RAIL", "blk:RAIL") for i in range(16)]   # 32 labels: 30 + 2
        svg = cb.labels_svg(bench.wiring(wires))
        self.assertIn('height="22.0in"', svg)

    def test_summary_flags_drafts_and_gaps(self) -> None:
        lines = cb.summary(self.wiring)
        self.assertTrue(any(l.startswith("DRAFT: 3 of 4 wires") for l in lines))
        self.assertTrue(any("1 without a gauge" in l for l in lines))

    def test_write_and_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            written = cb.write_outputs(self.wiring, pathlib.Path(tmp) / "out")
            self.assertEqual(sorted(p.name for p in written), sorted(cb.FILES))
            self.assertFalse(list((pathlib.Path(tmp) / "out").glob("*.tmp")))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cb.main(["--out", tmp]), 0)
            self.assertIn("DRAFT", out.getvalue())
            self.assertTrue((pathlib.Path(tmp) / "bom.csv").is_file())
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cb.main(["--out", tmp, "--slack", "2"]), 2)

    def test_real_test_track(self) -> None:
        wiring = cm.load_wiring()
        outputs = cb.outputs(wiring)
        self.assertEqual(len(rows(outputs["wire-list.csv"])), len(wiring.wires) + 1)
        self.assertIn("TRACK_A_2:", outputs["netlist.txt"])


if __name__ == "__main__":
    unittest.main()
