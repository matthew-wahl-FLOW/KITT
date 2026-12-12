"""The combined Mega sketch (firmware/arduino/kitt_mega) agrees with the Pi and with the wiring file.

mega_feed passes the Mega's lines to KITT LINK unchanged, so every line the sketch can print must be one
link_decode understands; the lamp letters must be the ones power_lamp and mega_feed send; the pins must
not clash and must match hardware/wiring/kitt-system.toml. Reads the files as text. No hardware.
"""

import pathlib
import re
import tomllib
import unittest

from services.pi_services import link_decode as ld
from services.pi_services import mega_feed as mf
from services.pi_services import pi_temp_bar as ptb
from services.pi_services import power_lamp as pl

REPO = pathlib.Path(__file__).resolve().parents[2]
SKETCH = REPO / "firmware/arduino/kitt_mega/kitt_mega.ino"
WIRING = REPO / "hardware/wiring/kitt-system.toml"

# Mega 2560 pins nothing may use: USB serial, Serial1 (kept free), I2C (for the signal drivers).
RESERVED = {0, 1, 18, 19, 20, 21}
SERIAL_PINS = {"Serial1": (18, 19), "Serial2": (16, 17), "Serial3": (14, 15)}   # (TX, RX)


class SketchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SKETCH.read_text()
        self.code = re.sub(r"//[^\n]*", "", self.text)   # without comments

    def hello(self) -> str:
        return re.search(r'const char kHello\[\] = "([^"]+)";', self.code).group(1)

    def int_const(self, name: str) -> int:
        return int(re.search(rf"\b{name} = (\d+);", self.code).group(1))

    def pins(self) -> dict:
        """Every pin the sketch uses, with its job."""
        used = {}
        for name, job in (("kGreenPin", "green lamp"), ("kRedPin", "red lamp"), ("kYellowPin", "yellow lamp")):
            used.setdefault(self.int_const(name), []).append(job)
        for block, pin in re.findall(r'\{"([A-Za-z][A-Za-z0-9_-]*)", (\d+), false, false, 0\}', self.code):
            used.setdefault(int(pin), []).append(f"detector {block}")
        port = re.search(r"#define RFID_SERIAL (Serial\d)", self.code).group(1)
        tx, rx = SERIAL_PINS[port]
        used.setdefault(tx, []).append("RFID serial TX (claimed, unconnected)")
        used.setdefault(rx, []).append("RFID reader TX")
        for i, pin in enumerate(self.bar_pins(), start=1):
            used.setdefault(pin, []).append(f"temperature bar LED {i}")
        return used

    def bar_pins(self) -> list:
        text = re.search(r"const uint8_t kBarPins\[\] = \{([^}]*)\};", self.code).group(1)
        return [int(n) for n in text.split(",")]

    # ---- lines to the Pi ------------------------------------------------------------------------
    def test_every_printed_line_is_understood(self) -> None:
        printed = re.findall(r'Serial\.println\(F\("([^"]+)"\)\)', self.code)
        self.assertTrue(printed)
        for line in printed:
            meaning = ld.describe_rfid("rx", line)
            self.assertNotEqual(meaning.kind, ld.OTHER, line)
        errors = sorted(line[4:] for line in printed if line.startswith("ERR "))
        self.assertEqual(errors, ["checksum", "frame_length", "frame_overflow"])
        self.assertNotIn("ERR", [line for line in printed if not line.startswith("ERR ")])
        for code in errors:
            self.assertEqual(ld.describe_rfid("rx", f"ERR {code}").kind, ld.ERROR)

    def test_tag_occ_and_bad_lines(self) -> None:
        self.assertIn('Serial.print(F("TAG "));', self.code)
        self.assertIn("kIdChars = 10", self.code)
        self.assertEqual(ld.describe_rfid("rx", "TAG 0A1B2C3D4E").kind, ld.TAG)
        self.assertIn('Serial.print(F("OCC "));', self.code)
        self.assertIn('F(" OCCUPIED") : F(" CLEAR")', self.code)
        self.assertEqual(ld.describe_rfid("rx", "OCC B1 OCCUPIED").kind, ld.SENSOR)
        self.assertIn('Serial.print(F("BAD 0x"));', self.code)
        self.assertEqual(ld.describe_rfid("rx", "BAD 0x41").kind, ld.ERROR)

    def test_hello_line_names_the_firmware_and_version(self) -> None:
        hello = self.hello()
        self.assertEqual(mf.parse_ready(hello), ("kitt_mega", 2))
        self.assertIn("kitt_mega", mf.LAMP_FIRMWARE)
        self.assertEqual(ld.describe_rfid("rx", hello).kind, ld.RESTART)
        self.assertEqual(self.code.count("Serial.println(kHello);"), 2)   # at start-up and in reply to "?"
        self.assertIn(f"case '{mf.HELLO_QUERY}': Serial.println(kHello);", self.code)

    def test_usb_baud_matches_mega_feed(self) -> None:
        self.assertEqual(self.int_const("kUsbBaud"), 115200)
        self.assertIn(115200, mf.BAUDS)

    # ---- lamp letters from the Pi ---------------------------------------------------------------
    def test_lamp_letters_match_the_pi(self) -> None:
        handled = set(re.findall(r"case '([A-Z])': lastLetterMs = millis\(\);", self.code))
        self.assertEqual(handled, set(pl.LAMP_LETTERS))
        self.assertTrue(set(pl.LETTER.values()) | {pl.BLINK_GREEN} <= handled)

    def test_each_lamp_reply_is_decoded(self) -> None:
        replies = re.findall(r'Serial\.println\(F\("(OK \w+)"\)\)', self.code)
        self.assertEqual(len(replies), len(pl.LAMP_LETTERS))
        for reply in replies:
            self.assertEqual(ld.describe_rfid("rx", reply).kind, ld.POWER, reply)

    def test_the_heartbeat_beats_the_watchdog(self) -> None:
        watchdog_s = self.int_const("kWatchdogMs") / 1000
        self.assertLess(pl.HEARTBEAT_S * 2, watchdog_s)   # one lost heartbeat does not trip it
        self.assertLessEqual(mf.FRESH_S, watchdog_s)

    def test_power_up_shows_unknown(self) -> None:
        setup = self.code[self.code.index("void setup()"):]
        self.assertLess(setup.index("setMode(RED_FLASH);"), setup.index("Serial.begin"))

    # ---- pins --------------------------------------------------------------------------------
    def test_no_pin_is_used_twice_or_reserved(self) -> None:
        for pin, jobs in self.pins().items():
            self.assertEqual(len(jobs), 1, f"pin {pin}: {jobs}")
            self.assertNotIn(pin, RESERVED, f"pin {pin}: {jobs}")

    def test_the_rfid_rx_pin_idles_high_without_a_reader(self) -> None:
        port = re.search(r"#define RFID_SERIAL (Serial\d)", self.code).group(1)
        self.assertEqual(self.int_const("kRfidRxPin"), SERIAL_PINS[port][1])
        setup = self.code[self.code.index("void setup()"):]
        self.assertLess(setup.index("RFID_SERIAL.begin"), setup.index("pinMode(kRfidRxPin, INPUT_PULLUP);"))

    # ---- the Pi temperature bar (version 2) ------------------------------------------------------
    def test_the_bar_pins_are_in_the_hello_line_led_1_first(self) -> None:
        self.assertEqual(self.bar_pins(), list(range(2, 14)))           # D2..D13 (owner's Pin Map, PR 85)
        self.assertEqual(ptb.parse_bar_pins(self.hello()), tuple(self.bar_pins()))
        self.assertEqual(len(self.bar_pins()), ptb.MAX_LEDS)

    def test_every_bar_letter_is_handled_and_nothing_else_collides(self) -> None:
        self.assertIn("if (c >= 'a' && c <= 'z') handleBar(c);", self.code)
        self.assertEqual(ptb.BAR_LETTERS, frozenset("abcdefghijklmnopqrstuvwxyz"))
        self.assertFalse(set(pl.LAMP_LETTERS) & ptb.BAR_LETTERS)
        self.assertNotIn(mf.HELLO_QUERY, ptb.BAR_LETTERS)
        for letter in sorted(ptb.BAR_LETTERS):
            self.assertEqual(ld.describe_rfid("tx", letter).kind, ld.DIAG, letter)

    def test_bar_replies_are_decoded(self) -> None:
        self.assertIn('Serial.print(F("OK bar "));', self.code)
        self.assertIn('Serial.print(F(" blink"));', self.code)
        for reply in ("OK bar 0", "OK bar 6", "OK bar 10 blink", "OK bar 12 blink", "OK bar unknown", "WATCHDOG bar"):
            self.assertEqual(ld.describe_rfid("rx", reply).kind, ld.DIAG, reply)

    def test_the_bar_starts_unknown_and_has_its_own_watchdog(self) -> None:
        setup = self.code[self.code.index("void setup()"):]
        self.assertLess(setup.index("setBar(true, 0, false);"), setup.index("Serial.begin"))
        self.assertEqual(self.int_const("kBarWatchdogMs"), 5000)
        self.assertEqual(self.int_const("kBarBlinkMs"), 500)
        self.assertEqual(self.int_const("kBarUnknownMs"), 1000)
        self.assertLess(mf.FEED_EVERY_S * 2, self.int_const("kBarWatchdogMs") / 1000)

    def test_the_hello_line_states_the_pins(self) -> None:
        hello = self.hello()
        pins = self.pins()
        for pin, jobs in pins.items():
            if jobs[0].startswith("detector "):
                self.assertIn(f"{jobs[0].split()[1]}:{pin}", hello)
        self.assertIn("rfid serial2:17", hello)
        self.assertIn(f"lamp {self.int_const('kGreenPin')},{self.int_const('kRedPin')},{self.int_const('kYellowPin')}",
                      hello)

    def test_pins_match_the_wiring_file(self) -> None:
        wiring = tomllib.loads(WIRING.read_text())
        links = {(link["from"], link["to"], link["kind"]): link for link in wiring["links"]}
        devices = {device["id"]: device for device in wiring["devices"]}
        self.assertIn("kitt_mega", devices["mega"]["spec"])
        pins = self.pins()
        bd20 = links[("mega", "bd20", "logic")]
        self.assertIn("pin 24", bd20["label"])
        self.assertEqual(pins[24], ["detector B1"])
        rfid = links[("mega", "rfid", "logic")]
        self.assertIn("pin 17", rfid["label"])
        self.assertEqual(pins[17], ["RFID reader TX"])
        lamp = links[("mega", "power_leds", "logic")]
        for name in ("kGreenPin", "kRedPin", "kYellowPin"):
            self.assertIn(str(self.int_const(name)), lamp["label"])
        self.assertIn(f"green {self.int_const('kGreenPin')}", devices["power_leds"]["spec"])


if __name__ == "__main__":
    unittest.main()
