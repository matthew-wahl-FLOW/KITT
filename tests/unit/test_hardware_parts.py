"""The hardware parts library (hardware/parts/*.toml) against its sources.

Owner, 2026-12-12: the pins of the Arduino, the Mini Maestro and the Pi "need to be perfectly
representative ... can't have any errors in this". These tests hold the part files to that:
every fact is cited, every connector agrees with its pins, and the boards' pin tables match the
reference tables they were built from (ArduinoCore-avr, the Microchip and RP1 datasheets). They
read files only; nothing here opens a port or a device. Design: docs/hardware-reference.md.
"""
import pathlib
import re
import sys
import tomllib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from services.pi_services import cirkitt_model as cm  # noqa: E402
from services.pi_services import kitt_inventory as ki  # noqa: E402

PARTS = REPO / "hardware" / "parts"
SKETCH = REPO / "firmware" / "arduino" / "kitt_mega" / "kitt_mega.ino"

# ArduinoCore-avr 1.8.8, variants/mega/pins_arduino.h, digital_pin_to_port_PGM / _bit_mask_PGM:
# the port pin of Arduino pins 0..69, in order. A second copy, independent of the part file.
CORE_PORTS = (
    "PE0 PE1 PE4 PE5 PG5 PE3 PH3 PH4 PH5 PH6 PB4 PB5 PB6 PB7 PJ1 PJ0 PH1 PH0 PD3 PD2 PD1 PD0 "
    "PA0 PA1 PA2 PA3 PA4 PA5 PA6 PA7 PC7 PC6 PC5 PC4 PC3 PC2 PC1 PC0 PD7 PG2 PG1 PG0 PL7 PL6 PL5 PL4 "
    "PL3 PL2 PL1 PL0 PB3 PB2 PB1 PB0 PF0 PF1 PF2 PF3 PF4 PF5 PF6 PF7 PK0 PK1 PK2 PK3 PK4 PK5 PK6 PK7"
).split()
LOCAL_CORE = pathlib.Path.home() / ".arduino15/packages/arduino/hardware/avr/1.8.8/variants/mega/pins_arduino.h"

# Microchip DS40002211A tables 13-12..13-27 and the Arduino pinout PDF: the serial, I2C, SPI and
# external-interrupt functions on the Mega's header pins.
MEGA_FUNCTIONS = {
    "D0": "RXD0", "D1": "TXD0", "D19": "RXD1", "D18": "TXD1", "D17": "RXD2", "D16": "TXD2",
    "D15": "RXD3", "D14": "TXD3", "D20": "SDA", "D21": "SCL", "D50": "MISO", "D51": "MOSI",
    "D52": "SCK", "D53": "SS", "D2": "INT4", "D3": "INT5", "D18-int": "INT3", "D19-int": "INT2",
    "D20-int": "INT1", "D21-int": "INT0",
}
MEGA_PWM = {f"D{n}" for n in list(range(2, 14)) + [44, 45, 46]}   # DOC/DS: 15 PWM; CORE digitalPinHasPWM

# RP1 datasheet Table 4 and the Raspberry Pi GPIO header table.
PI_HEADER_POWER = {1: "3V3", 17: "3V3_2", 2: "5V", 4: "5V_2"}
PI_HEADER_GND = {6, 9, 14, 20, 25, 30, 34, 39}
PI_FUNCTIONS = {"GPIO14": "UART0_TX", "GPIO15": "UART0_RX", "GPIO2": "I2C1_SDA", "GPIO3": "I2C1_SCL",
                "GPIO12": "PWM0[0]", "GPIO13": "PWM0[1]", "GPIO10": "SPI0_SIO[0]", "GPIO11": "SPI0_SCLK"}

# An inventory pin role and the pin function it needs (Mega): checked against the part's functions.
ROLE_NEEDS = {"serial-rx": r"RXD\d", "serial-tx": r"TXD\d", "i2c-sda": r"SDA", "i2c-scl": r"SCL",
              "spi-miso": r"MISO", "spi-mosi": r"MOSI", "spi-sck": r"SCK", "spi-ss": r"SS",
              "interrupt": r"INT\d", "analog-in": r"ADC\d+", "pwm": r"OC\d[ABC]"}


def raw_parts():
    return {p.stem: tomllib.loads(p.read_text()) for p in sorted(PARTS.glob("*.toml"))}


def pins_by_name(raw):
    return {p["name"]: p for p in raw.get("pins", [])}


class EveryPartTests(unittest.TestCase):
    def setUp(self):
        self.parts = raw_parts()

    def test_loads_through_cirkitt(self):
        loaded = cm.load_parts()
        self.assertEqual(sorted(loaded), sorted(self.parts))

    def test_every_specific_part_cites_dated_sources(self):
        for pid, raw in self.parts.items():
            if raw.get("generic"):
                continue
            with self.subTest(part=pid):
                sources = raw.get("sources")
                self.assertTrue(sources, "a specific part needs sources")
                for s in sources:
                    self.assertIsInstance(s, str)
                    self.assertRegex(s, r"https?://|survey on KITT's Pi", s)
                    self.assertRegex(s, r"(?i)20\d\d|rev|release|version|commit|07/01/02", f"no revision or date: {s}")
                self.assertTrue(raw.get("licence"), "say whether the source may be copied")

    def test_connectors_agree_with_pins(self):
        for pid, raw in self.parts.items():
            pins = pins_by_name(raw)
            seen = {}
            for conn in raw.get("connectors", []):
                for i, name in enumerate(conn["pins"], 1):
                    with self.subTest(part=pid, connector=conn["id"], pin=name):
                        self.assertIn(name, pins)
                        self.assertNotIn(name, seen, "pin listed in two connectors")
                        seen[name] = conn["id"]
                        self.assertEqual(pins[name].get("connector"), conn["id"])
                        if "position" in pins[name]:
                            self.assertEqual(pins[name]["position"], i)
            for name, pin in pins.items():
                if "connector" in pin:
                    with self.subTest(part=pid, pin=name):
                        self.assertIn(name, seen, "pin names a connector that does not list it")

    def test_mechanical_holes(self):
        for pid, raw in self.parts.items():
            for h in raw.get("mechanical", {}).get("holes", []):
                with self.subTest(part=pid, hole=h):
                    self.assertGreater(h["d"], 0)
                    self.assertGreaterEqual(h["x"], 0)
                    size = raw["mechanical"].get("size_mm")
                    if size:
                        self.assertLessEqual(h["x"], size[0])
                        if "y" in h:
                            self.assertLessEqual(h["y"], size[1])

    def test_duplicate_power_pins_are_passive(self):
        # Cirkitt's rules check flags two power_out pins on one net; extra copies are passive.
        for pid, raw in self.parts.items():
            pins = pins_by_name(raw)
            for a, b in raw.get("bridges", []):
                with self.subTest(part=pid, bridge=(a, b)):
                    self.assertFalse(pins[a]["type"] == pins[b]["type"] == "power_out")


class MegaTests(unittest.TestCase):
    def setUp(self):
        self.raw = raw_parts()["arduino-mega-2560"]
        self.pins = pins_by_name(self.raw)
        self.io = {n: p for n, p in self.pins.items() if "arduino" in p}

    def test_seventy_io_pins_named_as_arduino(self):
        self.assertEqual(len(self.io), 70)
        want = {f"D{n}" for n in range(54)} | {f"A{n}" for n in range(16)}
        self.assertEqual(set(self.io), want)
        for name, p in self.io.items():
            n = p["arduino"]
            self.assertEqual(name, f"D{n}" if n < 54 else f"A{n - 54}")

    def test_ports_match_arduino_core(self):
        for name, p in self.io.items():
            self.assertEqual(p["port"], CORE_PORTS[p["arduino"]], name)

    @unittest.skipUnless(LOCAL_CORE.exists(), "ArduinoCore-avr 1.8.8 not installed here")
    def test_embedded_core_table_matches_installed_core(self):
        text = LOCAL_CORE.read_text()
        rows = re.findall(r"//\s*(P[A-L])\s*(\d)\s*\*\*\s*(\d+)\s*\*\*",
                          text.split("digital_pin_to_port_PGM")[1].split("};")[0])
        self.assertEqual([f"{p}{b}" for p, b, _ in rows], CORE_PORTS)

    def test_alternate_functions(self):
        for key, fn in MEGA_FUNCTIONS.items():
            name = key.split("-")[0]
            self.assertIn(fn, self.pins[name]["functions"], key)

    def test_pwm_pins(self):
        pwm = {n for n, p in self.io.items() if any(re.fullmatch(r"OC\d[ABC]", f) for f in p["functions"])}
        self.assertEqual(pwm, MEGA_PWM)
        timer = {n for n, p in self.io.items() if any("PWM via" in x for x in p.get("notes", []))}
        self.assertEqual(timer, MEGA_PWM)

    def test_analog_pins(self):
        for n in range(16):
            self.assertIn(f"ADC{n}", self.pins[f"A{n}"]["functions"])

    def test_mcu_pins_unique(self):
        tq = [p["mcu_pin"] for p in self.io.values()]
        self.assertEqual(len(tq), len(set(tq)))
        self.assertTrue(all(1 <= t <= 100 for t in tq))

    def test_headers(self):
        conns = {c["id"]: c["pins"] for c in self.raw["connectors"]}
        sizes = {"POWER": 8, "ADCL": 8, "ADCH": 8, "JP6": 10, "PWML": 8, "COMMUNICATION": 8, "XIO": 36,
                 "ICSP": 6, "ICSP1": 6}
        for cid, n in sizes.items():
            self.assertEqual(len(conns[cid]), n, cid)
        self.assertEqual(conns["POWER"], ["NC", "IOREF", "RESET", "3V3", "5V", "GND1", "GND2", "VIN"])
        self.assertEqual(conns["XIO"][:4], ["5V_2", "5V_3", "D22", "D23"])
        self.assertEqual(conns["XIO"][-2:], ["GND4", "GND5"])
        every = [p for ps in conns.values() for p in ps]
        self.assertEqual(sum(1 for p in every if p in self.io), 70, "every I/O pin on exactly one header")

    def test_power_nets(self):
        nets = {}
        for a, b in self.raw["bridges"]:
            ra, rb = nets.get(a, {a}), nets.get(b, {b})
            merged = ra | rb
            for x in merged:
                nets[x] = merged
        self.assertEqual(len([p for p in nets["5V"] if p in self.pins]), 6)       # 5V x3, IOREF, 2 ICSP
        self.assertEqual(len([p for p in nets["GND1"] if p.startswith(("GND", "ICSP"))]), 7)

    def test_kitt_mega_uses_the_right_pins(self):
        if not SKETCH.exists():
            self.skipTest("kitt_mega not in this checkout")
        text = SKETCH.read_text()
        serial = re.search(r"#define\s+RFID_SERIAL\s+Serial(\d)", text).group(1)
        rx = int(re.search(r"kRfidRxPin\s*=\s*(\d+)", text).group(1))
        self.assertIn(f"RXD{serial}", self.pins[f"D{rx}"]["functions"])
        self.assertEqual((serial, rx), ("2", 17))


class InventoryAgainstPartsTests(unittest.TestCase):
    def test_mega_pin_roles_fit_the_pin(self):
        mega = pins_by_name(raw_parts()["arduino-mega-2560"])
        inv = ki.load()
        for item in inv.items:
            for use in item.pins:
                if use.board != "mega" or use.role not in ROLE_NEEDS:
                    continue
                with self.subTest(item=item.id, pin=use.pin, role=use.role):
                    self.assertTrue(any(re.fullmatch(ROLE_NEEDS[use.role], f) for f in mega[use.pin]["functions"]))

    def test_item_pins_exist_on_the_item_part(self):
        parts = raw_parts()
        inv = ki.load()
        for item in inv.items:
            if not item.part or item.part not in parts:
                continue
            names = set(pins_by_name(parts[item.part]))
            for use in item.pins:
                if use.item_pin:
                    with self.subTest(item=item.id, item_pin=use.item_pin):
                        self.assertIn(use.item_pin, names)


class PiTests(unittest.TestCase):
    def setUp(self):
        self.raw = raw_parts()["raspberry-pi-5"]
        self.pins = pins_by_name(self.raw)

    def test_header(self):
        header = next(c for c in self.raw["connectors"] if c["id"] == "J8")["pins"]
        self.assertEqual(len(header), 40)
        for pos, name in PI_HEADER_POWER.items():
            self.assertEqual(header[pos - 1], name)
        self.assertEqual({i for i, n in enumerate(header, 1) if n.startswith("GND")}, PI_HEADER_GND)
        gpios = {self.pins[n]["bcm"] for n in header if n.startswith("GPIO")}
        self.assertEqual(gpios, set(range(28)))
        for n in header:
            if n.startswith("GPIO"):
                self.assertEqual(self.pins[n]["v_max"], 3.3, n)
                self.assertEqual(len(self.pins[n]["functions"]), 9, n)   # a0..a8, '' = reserved

    def test_functions(self):
        for name, fn in PI_FUNCTIONS.items():
            self.assertIn(fn, self.pins[name]["functions"], name)

    def test_existing_names_kept(self):
        for name in ("PWR_IN", "GND", "USB_1", "USB_2", "USB_3", "USB_4"):
            self.assertIn(name, self.pins)


class MaestroTests(unittest.TestCase):
    def test_channels_and_logic_header(self):
        raw = raw_parts()["pololu-mini-maestro-12"]
        conns = {c["id"]: c["pins"] for c in raw["connectors"]}
        self.assertEqual(conns["J_LOGIC"], ["GND", "VIN", "RX", "TX", "RST", "ERR", "TXIN"])
        self.assertEqual(len(conns["J_SERVO"]), 36)
        self.assertEqual([conns["J_SERVO"][3 * c] for c in range(12)], [f"CH{c}_SIG" for c in range(12)])
        pins = pins_by_name(raw)
        self.assertEqual((pins["VIN"]["v_min"], pins["VIN"]["v_max"]), (5.0, 16.0))


class CandidateAndChipTests(unittest.TestCase):
    def setUp(self):
        self.parts = raw_parts()

    def test_candidates_say_so(self):
        # Owner/Mom: never guess a model; a part not chosen is labelled a candidate everywhere it shows.
        for pid, raw in self.parts.items():
            if raw.get("candidate"):
                with self.subTest(part=pid):
                    self.assertIn("CANDIDATE", raw["title"])
                    self.assertTrue(any(n.startswith("CANDIDATE") for n in raw.get("notes", [])))

    def test_inventory_does_not_trust_candidates(self):
        inv = ki.load()
        for item in inv.items:
            if item.part and self.parts.get(item.part, {}).get("candidate"):
                with self.subTest(item=item.id):
                    self.assertIn(item.stage, ("planned", "acquired"))

    def test_optocoupler_pinouts(self):
        conn = {c["id"]: c["pins"] for c in self.parts["optocoupler-6n137"]["connectors"]}
        self.assertEqual(conn["DIP8"], ["NC1", "ANODE", "CATHODE", "NC4", "GND", "VO", "VE", "VCC"])
        conn = {c["id"]: c["pins"] for c in self.parts["optocoupler-h11l1"]["connectors"]}
        self.assertEqual(conn["DIP6"], ["ANODE", "CATHODE", "NC3", "VO", "GND", "VCC"])
        for pid in ("optocoupler-6n137", "optocoupler-h11l1"):
            self.assertEqual(pins_by_name(self.parts[pid])["VO"]["type"], "open_collector")

    def test_pca9685(self):
        chip = self.parts["nxp-pca9685"]
        order = next(c for c in chip["connectors"] if c["id"] == "TSSOP28")["pins"]
        self.assertEqual(len(order), 28)
        self.assertEqual((order[22], order[24], order[13], order[27]), ("OE", "EXTCLK", "VSS", "VDD"))   # pins 23, 25, 14, 28
        board = self.parts["adafruit-pca9685-815"]
        pins = pins_by_name(board)
        self.assertEqual(sum(1 for n in pins if n.endswith("_PWM")), 16)
        for n, p in pins.items():
            x, y = p["xy"]
            self.assertTrue(0 <= x <= board["mechanical"]["size_mm"][0] and 0 <= y <= board["mechanical"]["size_mm"][1], n)


if __name__ == "__main__":
    unittest.main()
