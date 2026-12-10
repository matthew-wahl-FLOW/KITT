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


if __name__ == "__main__":
    unittest.main()
