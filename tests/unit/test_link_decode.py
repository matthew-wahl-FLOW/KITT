"""The Link Monitor's plain-English reading of a Mega detector line (link_decode.py)."""

import unittest

from services.pi_services import link_decode as ld


class MegaLineTests(unittest.TestCase):
    def test_occ_lines_are_read_as_detector_reports(self) -> None:
        self.assertEqual(ld.describe_rfid("rx", "OCC B1 OCCUPIED").text, "block detector B1 reports occupied")
        self.assertEqual(ld.describe_rfid("rx", "OCC B1 CLEAR").text, "block detector B1 reports clear")
        self.assertEqual(ld.describe_rfid("rx", "OCC B1 CLEAR").kind, ld.SENSOR)

    def test_tags_are_still_tags(self) -> None:
        self.assertEqual(ld.describe_rfid("rx", "TAG 0A1B2C3D4E").kind, ld.TAG)


class LocoReportTests(unittest.TestCase):
    """A received <l cab reg speedbyte fn> line is the CSB1's status of a loco it knows. After <!> (the lap's
    clear step) the CSB1 reports every loco it remembers, so the text must not read as a lap choosing it."""

    def test_loco_line_reads_as_a_status_report(self) -> None:
        meaning = ld.describe_csb1("rx", "<l 6313 0 128 1>")
        self.assertEqual(meaning.text, "status of loco 6313 (CSB1 report): FWD stopped, F0")
        self.assertEqual(meaning.kind, ld.LOCO)

    def test_every_cab_gets_the_same_wording(self) -> None:
        for cab in (6313, 3176, 645, 688):
            with self.subTest(cab=cab):
                text = ld.describe("csb1", "rx", f"<l {cab} 0 0 0>").text
                self.assertTrue(text.startswith(f"status of loco {cab} (CSB1 report): "), text)
                self.assertNotIn("lap", text.lower())


if __name__ == "__main__":
    unittest.main()
