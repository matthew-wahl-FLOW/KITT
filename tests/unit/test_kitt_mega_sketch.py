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
from services.pi_services import block_lights as bl
from services.pi_services import mega_feed as mf
from services.pi_services import pi_temp_bar as ptb
from services.pi_services import power_lamp as pl

REPO = pathlib.Path(__file__).resolve().parents[2]
SKETCH = REPO / "firmware/arduino/kitt_mega/kitt_mega.ino"
WIRING = REPO / "hardware/wiring/kitt-system.toml"

# Mega 2560 pins nothing may use: USB serial, Serial1 (kept free), I2C (for the signal drivers).
# Mega 2560 pins nothing here may use: USB serial, Serial1 (kept free), and pins the owner-approved hut-0 pin map
# (2026-12-12) gives to other jobs: 2 DCC in, 46 the servo board's OE, 67 (A13) the turnout lights' OE,
# 18, 19, 22 RS-485 on hut 0 (Serial1 + DE/RE).
RESERVED = {0, 1, 18, 19, 22, 2, 46, 67}
I2C_PINS = {20: "I2C SDA", 21: "I2C SCL"}
SERIAL_PINS = {"Serial1": (18, 19), "Serial2": (16, 17), "Serial3": (14, 15)}   # (TX, RX)


class SketchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SKETCH.read_text()
        self.code = re.sub(r"//[^\n]*", "", self.text)   # without comments

    def hello(self) -> str:
        body = re.search(r'const char kHello\[\] =((?:\s*"[^"]*")+)\s*;', self.code).group(1)
        return "".join(re.findall(r'"([^"]*)"', body))   # adjacent C string pieces join into one line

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
        for pin, job in I2C_PINS.items():
            used.setdefault(pin, []).append(job)
        for name, addr, oe in self.boards():
            used.setdefault(oe, []).append(f"OE of the {name} board ({addr:#04x})")
        return used

    def boards(self) -> list:
        """(name, I2C address, OE pin) of every PCA9685 LED board the sketch drives."""
        found = re.findall(r'LedBoard \w+ = \{"(\w+)", (\w+), (\w+), (\w+), false, false(?:, 0)+\};', self.code)
        boards = []
        for name, addr, oe, _mode in found:
            addr_v = int(re.search(rf"\b{addr} = (0x[0-9A-Fa-f]+);", self.code).group(1), 16)
            boards.append((name, addr_v, self.int_const(oe)))
        return boards

    # ---- lines to the Pi ------------------------------------------------------------------------
    def test_every_printed_line_is_understood(self) -> None:
        printed = [line for line in re.findall(r'Serial\.println\(F\("([^"]+)"\)\)', self.code)
                   if not line.startswith(" ")]   # " no_answer" etc. end a FAULT line; tested on their own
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
    def test_the_bar_is_on_its_pca9685_as_in_the_hut_0_map(self) -> None:
        """Owner-approved hut-0 pin map (2026-12-12): the bar's PCA9685 at 0x43, its OE on D5, channels 0..11."""
        self.assertIn(("bar", 0x43, 5), self.boards())
        self.assertEqual(self.int_const("kBarOePin"), 5)          # Pin Map's inventory reads these constants
        self.assertIn("kBarAddr = 0x43;", self.code)
        self.assertEqual(ptb.parse_bar_pins(self.hello()), tuple(range(12)))   # channels, LED 1 first
        self.assertEqual(self.int_const("kBarCount"), ptb.MAX_LEDS)
        self.assertIn("bar_board 0x43 bar_oe 5", self.hello())
        self.assertNotIn("kBarPins", self.code)                               # no bar LED on a Mega pin

    def test_led_boards_are_dark_unless_the_mega_drives_them(self) -> None:
        """Sourced LEDs + MODE2 OUTNE=00: dark at power-up and while OE is high. OE is held high until every
        channel is written, and let go again when the board stops answering."""
        self.assertIn("kMode2SourcedDark = 0x04", self.code)
        setup = self.code[self.code.index("void setup()"):]
        self.assertLess(setup.index("digitalWrite(barBoard.oePin, HIGH);"), setup.index("pinMode(barBoard.oePin, OUTPUT);"))
        start = self.code[self.code.index("void boardStart("):self.code.index("void tickBoard(")]
        self.assertLess(start.index("pcaChannel(b, ch"), start.index("digitalWrite(b.oePin, LOW);"))
        fault = self.code[self.code.index("void boardFault("):self.code.index("void boardStart(")]
        self.assertIn("digitalWrite(b.oePin, HIGH);", fault)
        self.assertIn("Wire.setWireTimeout(kI2cTimeoutUs, true);", self.code)
        self.assertLessEqual(self.int_const("kI2cTimeoutUs"), 10000)

    # ---- block occupancy lights -----------------------------------------------------------------
    def test_the_block_lights_board_is_as_in_the_hut_0_map(self) -> None:
        self.assertIn(("lights", 0x46, 4), self.boards())
        self.assertEqual(self.int_const("kLightsOePin"), 4)
        hello = self.hello()
        self.assertEqual(bl.parse_light_pins(hello), tuple(f"0x46:{ch}" for ch in range(12)))
        self.assertIn(" pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15 lights_oe 4", hello)
        self.assertEqual(self.int_const("kLightCount"), 12)

    def test_light_5_is_held_dark_only_while_the_mega_drives_the_board(self) -> None:
        """Channels 14, 15 drive sunk self-flashing LEDs: always HIGH (dark) in the Mega's picture, so they light
        only when OE is let go or the board is not driven. Lights 2, 3 and 4 are sourced: dark then."""
        self.assertIn("kMegaLostBits = 0xC000", self.code)
        tick = self.code[self.code.index("void tickLights("):self.code.index("void applyLights(")]
        self.assertIn("uint16_t want = kMegaLostBits;", tick)
        setup = self.code[self.code.index("void setup()"):]
        self.assertLess(setup.index("digitalWrite(lightsBoard.oePin, HIGH);"),
                        setup.index("pinMode(lightsBoard.oePin, OUTPUT);"))
        self.assertLess(setup.index("tickLights(millis());"), setup.index("boardStart(lightsBoard);"))

    def test_the_lights_line_is_strict(self) -> None:
        self.assertEqual(self.int_const("kLightsLineMs"), 50)
        self.assertEqual(self.int_const("kLightsWatchdogMs"), 5000)
        byte = self.code[self.code.index("bool lightsByte("):self.code.index("void printHex2(")]
        self.assertIn("c >= '0' && c <= '3'", byte)
        self.assertIn("lightsLen == kLightCount && lineEnd", byte)
        self.assertIn('Serial.println(F("BAD lights"));', byte)
        poll = self.code[self.code.index("void pollPi()"):]
        self.assertLess(poll.index("lightsByte(c)"), poll.index("switch (c)"))
        for reply in ("OK lights 103333333333", "WATCHDOG lights"):
            self.assertEqual(ld.describe_rfid("rx", reply).kind, ld.DIAG)
        self.assertEqual(ld.describe_rfid("rx", "BAD lights").kind, ld.ERROR)
        self.assertEqual(ld.describe_rfid("tx", "L103333333333").kind, ld.DIAG)

    def test_the_lights_blink_rates_match_the_owners_meanings(self) -> None:
        tick = self.code[self.code.index("void tickLights("):self.code.index("void applyLights(")]
        self.assertIn("(now / 250) % 2 == 0", tick)      # fast blink 0.25 s on / off: a train about to enter
        self.assertIn("now % 2000 < 100", tick)          # wink 0.1 s every 2 s: unknown
        self.assertIn("(now / 500) % 2 == 0", tick)      # light 4 (Pi lost) 0.5 s on / off

    def test_a_board_that_lost_power_is_noticed_and_set_up_again(self) -> None:
        """A PCA9685 that power-cycles on its own comes back asleep with every channel off, yet still answers:
        MODE1 is read every second and a wrong value re-runs the board's start-up."""
        self.assertEqual(self.int_const("kBoardCheckMs"), 1000)
        tick = self.code[self.code.index("void tickBoard("):]
        self.assertIn("pcaRead(b.addr, kPcaMode1, &mode1)", tick)
        self.assertIn("if (err == kErrBoardReset) boardStart(b);", tick)

    def test_board_fault_lines_are_decoded_and_never_err(self) -> None:
        for reason in ("no_answer", "refused", "timeout", "bus_error", "reset"):
            self.assertIn(f'F(" {reason}")', self.code)
            self.assertEqual(ld.describe_rfid("rx", f"FAULT bar i2c 0x43 {reason}").kind, ld.ERROR)
        self.assertEqual(ld.describe_rfid("rx", "OK bar i2c 0x43").kind, ld.DIAG)
        self.assertNotIn('F("ERR ', self.code.replace('F("ERR frame_length")', "").replace('F("ERR checksum")', "")
                         .replace('F("ERR frame_overflow")', ""))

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
