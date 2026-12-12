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

    def test_lamp_letters_sent_by_mega_feed(self) -> None:
        self.assertEqual(ld.describe_rfid("tx", "G").text, "track-power lamp: green steady (track power on)")
        self.assertEqual(ld.describe_rfid("tx", "F").kind, ld.POWER)
        self.assertEqual(ld.describe_rfid("tx", "?").text, "ask the Mega which firmware it runs")
        refused = ld.describe("rfid", "refused", "G", "the Mega runs rfid_reader_mega, which has no lamp")
        self.assertTrue(refused.text.startswith("REFUSED, not sent: track-power lamp: green steady"))

    def test_lamp_replies_from_the_mega(self) -> None:
        self.assertEqual(ld.describe_rfid("rx", "OK blink").text,
                         "lamp shows green blinking (track power on, train running)")
        self.assertIn("watchdog", ld.describe_rfid("rx", "WATCHDOG flash").text)
        bad = ld.describe_rfid("rx", "BAD 0x58")
        self.assertEqual(bad.kind, ld.ERROR)
        self.assertIn("0x58", bad.text)
        self.assertNotIn("reader", bad.text)       # never read as an RFID reader error

    def test_a_received_letter_is_not_a_lamp_command(self) -> None:
        self.assertNotEqual(ld.describe_rfid("rx", "G").kind, ld.POWER)

    def test_ready_is_a_mega_restart(self) -> None:
        meaning = ld.describe_rfid("rx", "READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31")
        self.assertEqual(meaning.kind, ld.RESTART)
        self.assertIn("kitt_mega", meaning.text)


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
