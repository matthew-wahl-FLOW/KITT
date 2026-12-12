"""The RFID reader sketch (firmware/arduino/rfid_reader_mega) and KITT LINK agree on its lines.

mega_feed passes the Mega's lines to KITT LINK unchanged, so every line the sketch can print must be
one link_decode understands. Reads the sketch as text. No hardware.
"""

import pathlib
import re
import unittest

from services.pi_services import link_decode as ld

SKETCH = pathlib.Path(__file__).resolve().parents[2] / "firmware/arduino/rfid_reader_mega/rfid_reader_mega.ino"


class SketchLinesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SKETCH.read_text()

    def test_every_error_code_is_named(self) -> None:
        codes = re.findall(r'Serial\.println\(F\("ERR (\w+)"\)\)', self.text)
        self.assertEqual(sorted(codes), ["checksum", "frame_length", "frame_overflow"])
        for code in codes:
            meaning = ld.describe_rfid("rx", f"ERR {code}")
            self.assertEqual(meaning.kind, ld.ERROR)
            self.assertNotEqual(meaning.text, f"reader error: {code}")   # a plain-English reason, not the raw code

    def test_ready_and_tag_lines(self) -> None:
        ready = re.search(r'Serial\.println\(F\("(READY [^"]+)"\)\)', self.text).group(1)
        self.assertEqual(ld.describe_rfid("rx", ready).kind, ld.RESTART)
        self.assertIn('Serial.print(F("TAG "));', self.text)
        self.assertIn("kIdChars = 10", self.text)
        meaning = ld.describe_rfid("rx", "TAG 0A1B2C3D4E")
        self.assertEqual((meaning.kind, meaning.text), (ld.TAG, "tag 0A1B2C3D4E read"))

    def test_usb_baud_matches_mega_feed(self) -> None:
        from services.pi_services import mega_feed as mf
        baud = int(re.search(r"kUsbBaud = (\d+);", self.text).group(1))
        self.assertIn(baud, mf.BAUDS)
        self.assertEqual(baud, 115200)                  # mega_feed's default --baud


if __name__ == "__main__":
    unittest.main()
