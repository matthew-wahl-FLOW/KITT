"""Tests for KITT's device inventory (services/pi_services/kitt_inventory.py, hardware/wiring/inventory.toml).
Text only: a fake sketch string stands in for the Mega firmware; no board, no serial port."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

from services.pi_services import kitt_inventory as inv
from services.pi_services import link_system as ls

FAKE_SKETCH = """
const char kHello[] = "READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31";
Detector detectors[] = {
  {"B1", 24, false, false, 0},
};
const uint8_t kRfidRxPin = 17;
const uint8_t kGreenPin = 33;
const uint8_t kRedPin = 32;
const uint8_t kYellowPin = 31;
"""


def item(ident="x", **over) -> dict:
    base = {"id": ident, "title": ident, "kind": "sensor", "stage": "planned", "board": "mega"}
    base.update(over)
    return base


def pin(p, role="digital-in", assigned="proposed", **over) -> dict:
    return {"board": "mega", "pin": p, "role": role, "assigned": assigned, "item_pin": "OUT", **over}


def build(*items) -> inv.Inventory:
    return inv.parse({"schema_version": 1, "items": list(items)})


def levels(findings):
    return [(f.level, f.text) for f in findings]


class RealFileTests(unittest.TestCase):
    def test_loads_and_passes_checks_with_the_sketch(self):
        data = inv.load()
        system = ls.load_system()
        findings = inv.check(data, system, FAKE_SKETCH)
        self.assertFalse(inv.failed(findings), levels(findings))

    def test_every_device_link_is_in_the_system_model(self):
        system = ls.load_system()
        for it in inv.load().items:
            if it.device:
                self.assertIn(it.device, system.devices, it.id)

    def test_firmware_pins_match_kitt_mega(self):
        data = inv.load()
        fw = {u.firmware: u.pin for u in inv.mega_uses(data) if u.assigned == "firmware"}
        self.assertEqual(fw, {"kGreenPin": "D33", "kRedPin": "D32", "kYellowPin": "D31",
                              "detectors:B1": "D24", "kRfidRxPin": "D17"})

    def test_confirmed_items_have_evidence_and_a_date(self):
        for it in inv.load().items:
            if it.stage in inv.NEEDS_EVIDENCE:
                self.assertTrue(it.evidence, it.id)
                self.assertTrue(it.stage_date, it.id)

    def test_the_lamp_is_confirmed_and_bd20_is_not(self):
        data = inv.load()
        for ident in ("lamp_green", "lamp_red", "lamp_yellow"):
            self.assertEqual(data.item(ident).stage, "confirmed")
        self.assertEqual(data.item("bd20_b1").stage, "acquired")   # owner 2026-12-11: not wired

    def test_report_runs_and_has_every_section(self):
        text = inv.report(inv.load(), ls.load_system(), FAKE_SKETCH)
        for heading in ("Stages", "Devices", "Arduino Mega 2560 pin map", "Capacity", "Options", "Checks"):
            self.assertIn(heading, text)
        for label in inv.STAGE_LABELS.values():
            self.assertIn(label, text)

    def test_capacity_answer_today(self):
        cap = inv.capacity(inv.load())
        self.assertEqual(cap.short["sensors and lights"], {"uart_rx": 6})   # readers 3-8; D19 is the DCC input
        self.assertEqual(cap.reader_uarts, 2)
        self.assertNotIn("digital", cap.short["plus actuators"])
        self.assertLessEqual(cap.servos, inv.MAESTRO_CHANNELS)

    def test_cli_exit_codes(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(inv.main(["--pins"]), 0)
        self.assertIn("D24", out.getvalue())

    def test_fault_losses_are_retired_and_replacements_confirm_first(self):
        data = inv.load()
        for ident in ("pi", "csb1"):
            self.assertEqual(data.item(ident).retired, "2026-12-15", ident)
            self.assertIn("D-206", data.item(ident).retired_reason, ident)
            self.assertIsNone(data.active().item(ident), ident)
        for ident in ("pi_2", "csb1_2"):
            new = data.item(ident)
            self.assertEqual(new.stage, "planned", ident)
            self.assertFalse(new.part_choice or new.choice_confirmed, ident)   # H3: the owner confirms first
            self.assertEqual(new.procurement, "outstanding", ident)
            self.assertEqual(new.confirmation, "confirm first", ident)
        for ident in ("psu_pi", "psu_csb1"):
            self.assertEqual(data.item(ident).stage, "acquired", ident)   # check in H6 before reuse
        self.assertEqual(data.item("mega").stage, "tested")
        shopping = inv.shopping_text(data)
        self.assertIn("pi_2", shopping)
        self.assertNotIn("[pi]", shopping)

    def test_next_stage_hut_and_lift_rows_are_planned_and_name_their_question(self):
        data = inv.load()
        for it in data.items:
            boards = {it.board} | {p.board for p in it.pins}
            if any(b.startswith("hut") for b in boards):
                self.assertEqual(it.stage, "planned", it.id)
                self.assertTrue(any("Q-044" in n for n in it.notes), it.id)
            if "lift" in boards or it.id.startswith("lift_"):
                self.assertEqual(it.stage, "planned", it.id)
                self.assertTrue(any("Q-054" in n for n in it.notes), it.id)
        self.assertIn("Q-054", " ".join(data.item("lift_relays").notes))

    def test_missing_sketch_named_on_the_command_line_is_an_error(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(inv.main(["--sketch", "/nonexistent/kitt_mega.ino"]), 2)
        self.assertIn("cannot read --sketch", err.getvalue())


class ParseTests(unittest.TestCase):
    def test_unknown_stage_is_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "stage"):
            build(item(stage="working"))

    def test_bad_pin_name_is_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "not a Mega 2560 pin"):
            build(item(pins=[pin("D54")]))

    def test_firmware_pin_needs_its_constant(self):
        with self.assertRaisesRegex(inv.InventoryError, "constant"):
            build(item(pins=[pin("D24", assigned="firmware")]))

    def test_duplicate_ids_are_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "twice"):
            build(item("a"), item("a"))

    def test_qty_question_mark_is_unknown(self):
        self.assertIsNone(build(item(qty="?")).items[0].qty)

    def test_bad_date_is_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "YYYY-MM-DD"):
            build(item(stage="acquired", stage_date="12/12/2026"))

    def test_item_pin_is_required(self):
        row = pin("D24")
        del row["item_pin"]
        with self.assertRaisesRegex(inv.InventoryError, "item_pin"):
            build(item(pins=[row]))

    def test_retired_takes_a_date_and_a_reason(self):
        it = build(item(stage="confirmed", stage_date="2026-12-10", evidence="seen",
                        retired="2026-12-15", retired_reason="burnt")).items[0]
        self.assertEqual((it.retired, it.retired_reason), ("2026-12-15", "burnt"))

    def test_retired_toml_date_is_read(self):
        import datetime
        it = build(item(retired=datetime.date(2026, 12, 15), retired_reason="burnt")).items[0]
        self.assertEqual(it.retired, "2026-12-15")

    def test_retired_without_a_reason_is_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "retired"):
            build(item(retired="2026-12-15"))
        with self.assertRaisesRegex(inv.InventoryError, "retired"):
            build(item(retired_reason="burnt"))

    def test_retired_bad_date_is_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "retired"):
            build(item(retired="15/12/2026", retired_reason="burnt"))

    def test_unknown_need_is_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "needs.relay"):
            build(item(needs={"relay": 1}))


class CheckTests(unittest.TestCase):
    def test_confirmed_without_evidence_is_an_error(self):
        found = inv.check(build(item(stage="confirmed", stage_date="2026-12-12")))
        self.assertIn(inv.ERROR, [f.level for f in found])

    def test_duplicate_pin_is_a_conflict(self):
        found = inv.check(build(item("a", pins=[pin("D24")]), item("b", pins=[pin("D24")])))
        self.assertTrue(any(f.level == inv.CONFLICT and "D24 is used twice" in f.text for f in found))

    def test_shared_i2c_bus_is_fine(self):
        found = inv.check(build(item("a", pins=[pin("D20", "i2c-sda")]), item("b", pins=[pin("D20", "i2c-sda")])))
        self.assertFalse(inv.failed(found), levels(found))

    def test_wrong_capability_is_a_conflict(self):
        cases = [("D24", "pwm"), ("D24", "analog-in"), ("D24", "serial-rx"), ("D22", "interrupt"),
                 ("D22", "i2c-sda")]
        for p, role in cases:
            with self.subTest(pin=p, role=role):
                self.assertTrue(inv.failed(inv.check(build(item(pins=[pin(p, role)])))))

    def test_usb_pins_are_reserved(self):
        self.assertTrue(inv.failed(inv.check(build(item(pins=[pin("D0")])))))

    def test_tx_of_a_used_uart_cannot_be_a_plain_pin(self):
        found = inv.check(build(item("rfid", pins=[pin("D17", "serial-rx")]), item("led", pins=[pin("D16", "digital-out")])))
        self.assertTrue(any("taken by Serial2" in f.text for f in found))

    def test_tx_of_a_used_uart_may_send(self):
        found = inv.check(build(item("rfid", pins=[pin("D19", "serial-rx")]),
                                item("maestro", pins=[pin("D18", "serial-tx")])))
        self.assertFalse(inv.failed(found), levels(found))

    def test_firmware_mismatch_is_a_conflict(self):
        data = build(item(pins=[pin("D30", assigned="firmware", firmware="kRedPin")]))
        found = inv.check(data, sketch_text=FAKE_SKETCH)
        self.assertTrue(any("kRedPin is D32" in f.text for f in found))

    def test_missing_constant_is_an_error(self):
        data = build(item(pins=[pin("D30", assigned="firmware", firmware="kBluePin")]))
        self.assertTrue(inv.failed(inv.check(data, sketch_text=FAKE_SKETCH)))

    def test_ready_line_pins_not_listed_are_warned(self):
        found = inv.check(build(item()), sketch_text=FAKE_SKETCH)
        warned = [f.text for f in found if f.level == inv.WARN]
        self.assertEqual(len(warned), 5)

    def test_no_sketch_is_only_a_note(self):
        data = build(item(pins=[pin("D24", assigned="firmware", firmware="detectors:B1")]))
        found = inv.check(data, sketch_text=None)
        self.assertEqual([f.level for f in found], [inv.NOTE])

    def test_unknown_system_device_is_an_error(self):
        found = inv.check(build(item(device="no_such_device")), ls.load_system())
        self.assertTrue(inv.failed(found))

    def test_item_with_pins_is_one_unit(self):
        found = inv.check(build(item(qty=2, pins=[pin("D24")])))
        self.assertTrue(any("qty 1" in f.text for f in found))

    def test_place_gives_device_and_part(self):
        found = inv.check(build(item(place="bd20", part="nce-bd20")))
        self.assertTrue(any("leave them out" in f.text for f in found))
        self.assertFalse(inv.failed(inv.check(build(item(place="bd20")))))

    def test_too_many_servos(self):
        found = inv.check(build(item(board="?", kind="servo", needs={"servo": 13})))
        self.assertTrue(any("Maestro" in f.text for f in found))


class SketchTests(unittest.TestCase):
    def test_firmware_pin(self):
        self.assertEqual(inv.firmware_pin(FAKE_SKETCH, "kYellowPin"), "D31")
        self.assertEqual(inv.firmware_pin(FAKE_SKETCH, "detectors:B1"), "D24")
        self.assertIsNone(inv.firmware_pin(FAKE_SKETCH, "detectors:B2"))

    def test_ready_pins_skip_channels_and_addresses(self):
        text = '"READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5"'
        self.assertEqual(inv.ready_pins(text), ["D24", "D17", "D33", "D32", "D31", "D5"])
        lights = '"READY kitt_mega 3 lamp 33,32,31 lights 0x46:0,1,2 lights_oe 4 pilost 12 megalost 14"'
        self.assertEqual(inv.ready_pins(lights), ["D33", "D32", "D31", "D4"])

    def test_ready_pins(self):
        self.assertEqual(inv.ready_pins(FAKE_SKETCH), ["D24", "D17", "D33", "D32", "D31"])


class CapacityTests(unittest.TestCase):
    def test_interrupt_on_a_uart_rx_leaves_fewer_reader_ports(self):
        data = build(item("dcc", pins=[pin("D19", "interrupt")]), item("r", needs={"uart_rx": 3}))
        cap = inv.capacity(data)
        self.assertEqual((cap.reader_uarts, cap.short["sensors and lights"]), (2, {"uart_rx": 1}))
        self.assertTrue(any("2 of them are left" in line for line in inv.verdict(cap)))


    def test_four_readers_overflow_three_uarts(self):
        data = build(item("r", needs={"uart_rx": 4}))
        self.assertEqual(inv.capacity(data).short["sensors and lights"], {"uart_rx": 1})

    def test_reader_on_a_uart_leaves_two(self):
        data = build(item("r1", pins=[pin("D17", "serial-rx")]), item("r", needs={"uart_rx": 2}))
        cap = inv.capacity(data)
        self.assertEqual(cap.short["sensors and lights"], {})
        self.assertEqual(cap.free["uart_rx"], ["D19", "D15"])

    def test_too_many_digital_pins(self):
        data = build(item("lots", needs={"digital": 70}))
        self.assertIn("digital", inv.capacity(data).short["sensors and lights"])

    def test_undecided_board_counts_only_with_actuators(self):
        data = build(item("relay", board="?", kind="actuator", needs={"digital": 70}))
        cap = inv.capacity(data)
        self.assertEqual(cap.short["sensors and lights"], {})
        self.assertIn("digital", cap.short["plus actuators"])

    def test_unknown_counts_are_listed_not_guessed(self):
        data = build(item("stock", qty="?"))
        cap = inv.capacity(data)
        self.assertEqual([i.id for i in cap.uncounted], ["stock"])
        self.assertTrue(any("Not counted" in line for line in inv.verdict(cap)))

    def test_pin_map_covers_every_pin(self):
        rows = inv.pin_map_rows(build(item(pins=[pin("A8")])))
        self.assertEqual(len(rows), 70)
        self.assertIn("x", dict((r[0], r[2]) for r in rows)["A8"])


class RowTests(unittest.TestCase):
    def test_device_rows_are_plain_and_sorted(self):
        rows = inv.device_rows(inv.load())
        self.assertEqual(rows[0]["stage"], "confirmed")
        self.assertEqual(rows[-1]["stage"], "planned")
        bd20 = next(r for r in rows if r["id"] == "bd20_b1")
        self.assertEqual((bd20["panel"], bd20["place"], bd20["pins"]), ("Design", "bd20", "D24"))

    def test_real_file_pins_name_the_device_pin(self):
        uses = {u.item: u.item_pin for u in inv.mega_uses(inv.load())}
        self.assertEqual(uses["bd20_b1"], "LOGIC")
        self.assertEqual(uses["rfid_1"], "TX")


class ProcurementTests(unittest.TestCase):
    def test_acquired_follows_the_stage(self):
        self.assertEqual(build(item(stage="acquired", stage_date="2026-12-11")).items[0].procurement, "acquired")

    def test_planned_without_a_confirmed_choice_is_outstanding(self):
        it = build(item(part_choice="Some IR sensor")).items[0]
        self.assertEqual((it.procurement, it.confirmation), ("outstanding", "confirm first"))
        self.assertTrue(it.questions)          # a default question, never silence

    def test_confirmed_choice_is_to_buy(self):
        it = build(item(part_choice="Pololu Mini Maestro 12", choice_confirmed="owner, 2026-12-12")).items[0]
        self.assertEqual((it.procurement, it.confirmation, it.questions), ("to buy", "confirmed", ()))

    def test_an_open_question_blocks_buying(self):
        it = build(item(part_choice="X", choice_confirmed="owner, 2026-12-12", confirm=["Pin 17 or 19?"])).items[0]
        self.assertEqual(it.procurement, "outstanding")

    def test_on_hold(self):
        it = build(item(on_hold="owner: not for now")).items[0]
        self.assertEqual((it.procurement, it.questions), ("on hold", ()))

    def test_price_on_an_unconfirmed_part_is_warned(self):
        found = inv.check(build(item(part_choice="X", source="https://example.com", price="CAD 9")))
        self.assertTrue(any("never suggest buying" in f.text for f in found))

    def test_confirmed_without_a_part_is_an_error(self):
        self.assertTrue(inv.failed(inv.check(build(item(choice_confirmed="owner")))))

    def test_confirm_must_be_a_list(self):
        with self.assertRaisesRegex(inv.InventoryError, "confirm"):
            build(item(confirm="Which one?"))

    def test_questions_are_listed_once_with_their_items(self):
        data = build(item("a", confirm=["Which IR?"]), item("b", confirm=["Which IR?"]), item("c", on_hold="later"))
        self.assertEqual(inv.open_questions(data), [("Which IR?", ["a", "b"])])

    def test_real_file_buys_nothing_unconfirmed(self):
        data = inv.load()
        for it in data.items:
            if it.procurement == "to buy":
                self.assertTrue(it.part_choice and it.choice_confirmed and not it.confirm, it.id)
            if it.stage == "planned" and it.procurement == "outstanding":
                self.assertTrue(it.confirm, f"{it.id}: write the question for the owner")

    def test_shopping_text_and_cli(self):
        text = inv.shopping_text(inv.load())
        for heading in ("TO BUY", "CONFIRM FIRST", "ON HOLD", "ACQUIRED"):
            self.assertIn(heading, text)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(inv.main(["--shopping"]), 0)
        self.assertIn("never buy", out.getvalue())

    def test_device_rows_carry_procurement(self):
        row = next(r for r in inv.device_rows(inv.load()) if r["id"] == "rfid_1")
        self.assertEqual((row["procurement"], row["confirmation"]), ("acquired", "confirm first"))


class I2cTests(unittest.TestCase):
    BUS = [pin("D20", "i2c-sda"), pin("D21", "i2c-scl")]

    def test_same_address_twice_is_a_conflict(self):
        found = inv.check(build(item("a", i2c=["0x40"], pins=self.BUS), item("b", i2c=["0x40"], pins=self.BUS)))
        self.assertTrue(any(f.level == inv.CONFLICT and "0x40" in f.text for f in found))

    def test_different_addresses_share_the_bus(self):
        found = inv.check(build(item("a", i2c=["0x40"], pins=self.BUS), item("b", i2c=["0x58", "0x59"], pins=self.BUS)))
        self.assertFalse(inv.failed(found), levels(found))

    def test_address_needs_the_bus_pins(self):
        self.assertTrue(inv.failed(inv.check(build(item(i2c=["0x40"])))))

    def test_bad_address_is_refused(self):
        for bad in ("0x80", "64", "0x03", 64):
            with self.subTest(addr=bad), self.assertRaisesRegex(inv.InventoryError, "7-bit"):
                build(item(i2c=[bad]))

    def test_real_file_addresses(self):
        data = inv.load()
        self.assertEqual(data.item("pca9685_led1").i2c, (0x40,))
        self.assertIn("0x41 pca9685_led2", inv.pin_map_text(data))


class HutBoardTests(unittest.TestCase):
    def hut(self, ident, board, *pins):
        return item(ident, board=board, pins=[dict(pin(p, role), board=board) for p, role in pins])

    def test_same_pin_on_two_huts_is_fine(self):
        data = build(self.hut("a", "hut1", ("D22", "digital-out")), self.hut("b", "hut2", ("D22", "digital-out")))
        self.assertFalse(inv.failed(inv.check(data)), levels(inv.check(data)))

    def test_duplicate_on_one_hut_is_a_conflict(self):
        data = build(self.hut("a", "hut1", ("D22", "digital-out")), self.hut("b", "hut1", ("D22", "digital-in")))
        self.assertTrue(any("hut1 D22 is used twice" in f.text for f in inv.check(data)))

    def test_serial0_on_a_hut_is_refused(self):
        data = build(self.hut("rs485", "hut3", ("D0", "digital-in")))
        self.assertTrue(any("bootloader" in f.text for f in inv.check(data)))

    def test_hut_pins_do_not_touch_hut0_capacity(self):
        data = build(self.hut("rs485", "hut1", ("D18", "serial-tx"), ("D19", "serial-rx")))
        self.assertEqual(inv.capacity(data).used, 0)
        self.assertIn("rs485", dict((r[0], r[2]) for r in inv.pin_map_rows(data, "hut1"))["D19"])

    def test_same_i2c_address_on_two_huts_is_fine(self):
        bus = lambda b: [dict(pin("D20", "i2c-sda"), board=b), dict(pin("D21", "i2c-scl"), board=b)]
        data = build(item("s1", board="hut1", i2c=["0x42"], pins=bus("hut1")),
                     item("s2", board="hut2", i2c=["0x42"], pins=bus("hut2")))
        self.assertFalse(inv.failed(inv.check(data)), levels(inv.check(data)))
        same = build(item("s1", board="hut1", i2c=["0x42"], pins=bus("hut1")),
                     item("s2", board="hut1", i2c=["0x42"], pins=bus("hut1")))
        self.assertTrue(any("0x42 on hut1" in f.text for f in inv.check(same)))

    def test_bad_board_names_are_refused(self):
        with self.assertRaisesRegex(inv.InventoryError, "board"):
            build(item(board="hut0"))
        with self.assertRaisesRegex(inv.InventoryError, "board"):
            build(item(pins=[dict(pin("D22"), board="mega2")]))

    def test_real_file_huts_reserve_rs485_on_serial1(self):
        data = inv.load()
        for h in range(1, 7):
            uses = {u.pin: u.role for u in inv.mega_uses(data, f"hut{h}")}
            self.assertEqual({p: uses[p] for p in ("D18", "D19", "D22")},
                             {"D18": "serial-tx", "D19": "serial-rx", "D22": "digital-out"})
        for h in (1, 2):                      # the huts with turnouts: hut map DCC in and servo board
            uses = {u.pin: u.role for u in inv.mega_uses(data, f"hut{h}")}
            self.assertEqual((uses["D2"], uses["D46"]), ("interrupt", "digital-out"))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(inv.main(["--pins", "--board", "hut3"]), 0)
        self.assertIn("hut3 (next stage", out.getvalue())


class Pca9685Tests(unittest.TestCase):
    BUS = [pin("D20", "i2c-sda"), pin("D21", "i2c-scl")]

    def board(self, ident="sig1", addr="0x48"):
        return item(ident, kind="board", i2c=[addr], pins=self.BUS)

    def ch(self, n, driver="sig1"):
        return {"board": "pca9685", "pin": f"CH{n}", "role": "pwm-channel", "driver": driver,
                "item_pin": "R", "assigned": "proposed"}

    def test_channels_on_a_board_pass(self):
        data = build(self.board(), item("head", board="pca9685", kind="light", pins=[self.ch(0)]),
                     item("head2", board="pca9685", kind="light", pins=[self.ch(1)]))
        self.assertFalse(inv.failed(inv.check(data)), levels(inv.check(data)))
        self.assertIn("2 of 16 channels used", inv.pin_map_text(data))

    def test_same_channel_twice_is_a_conflict(self):
        data = build(self.board(), item("a", board="pca9685", pins=[self.ch(3)]),
                     item("b", board="pca9685", pins=[self.ch(3)]))
        self.assertTrue(any("sig1 CH3 is used twice" in f.text for f in inv.check(data)))

    def test_shared_channel_for_parallel_leds(self):
        rows = [dict(self.ch(12), shared=True)]
        data = build(self.board(), item("b1_l4", board="pca9685", pins=rows), item("b2_l4", board="pca9685", pins=rows))
        self.assertFalse(inv.failed(inv.check(data)), levels(inv.check(data)))
        self.assertIn("1 of 16 channels used", inv.pin_map_text(data))   # two LEDs, one channel
        half = build(self.board(), item("b1_l4", board="pca9685", pins=rows),
                     item("b2_l4", board="pca9685", pins=[self.ch(12)]))
        self.assertTrue(inv.failed(inv.check(half)))
        with self.assertRaisesRegex(inv.InventoryError, "shared"):
            build(item(pins=[dict(pin("D22"), shared=True)]))

    def test_same_channel_on_two_boards_is_fine(self):
        data = build(self.board(), self.board("sig2", "0x49"), item("a", board="pca9685", pins=[self.ch(3)]),
                     item("b", board="pca9685", pins=[self.ch(3, "sig2")]))
        self.assertFalse(inv.failed(inv.check(data)))

    def test_unknown_driver_or_no_address_is_an_error(self):
        self.assertTrue(inv.failed(inv.check(build(item("a", board="pca9685", pins=[self.ch(0, "nope")])))))
        no_addr = item("sig1", kind="board", pins=self.BUS)
        self.assertTrue(inv.failed(inv.check(build(no_addr, item("a", board="pca9685", pins=[self.ch(0)])))))

    def test_bad_channel_rows_are_refused(self):
        bad = [dict(self.ch(0), pin="CH16"), dict(self.ch(0), role="digital-out"), dict(self.ch(0), driver="")]
        for row in bad:
            with self.subTest(row=row), self.assertRaisesRegex(inv.InventoryError, "PCA9685"):
                build(item(board="pca9685", pins=[row]))
        with self.assertRaisesRegex(inv.InventoryError, "only for board pca9685"):
            build(item(pins=[pin("D22", "pwm-channel")]))

    def test_0x70_with_a_pca9685_is_warned(self):
        mux = item("mux", kind="board", title="TCA9548A I2C mux", i2c=["0x70"], pins=self.BUS)
        pca = item("sig1", kind="board", title="PCA9685 board", i2c=["0x48"], pins=self.BUS)
        found = inv.check(build(pca, mux))
        self.assertTrue(any(f.level == inv.WARN and "All Call" in f.text for f in found))
        self.assertFalse(any("All Call" in f.text for f in inv.check(build(mux))))

    def test_channel_rows_do_not_hide_firmware_pins(self):
        # Found by Block Occupancy Lights: the channel loop once rebound the Mega pin list.
        lamp = item("lamp", kind="light", pins=[pin("D33", "digital-out", assigned="firmware", firmware="kGreenPin"),
                                                pin("D32", "digital-out", assigned="firmware", firmware="kRedPin"),
                                                pin("D31", "digital-out", assigned="firmware", firmware="kYellowPin")])
        b1 = item("b1", pins=[pin("D24", assigned="firmware", firmware="detectors:B1")])
        rfid = item("rfid", pins=[pin("D17", "serial-rx", assigned="firmware", firmware="kRfidRxPin")])
        data = build(self.board(), item("a", board="pca9685", pins=[self.ch(0)]), lamp, b1, rfid)
        found = inv.check(data, sketch_text=FAKE_SKETCH)
        self.assertFalse(any("READY line" in f.text for f in found), levels(found))

    def test_channels_do_not_touch_the_mega_map(self):
        data = build(self.board(), item("a", board="pca9685", pins=[self.ch(0)]))
        self.assertEqual(inv.capacity(data).used, 2)          # only D20/D21


class Hut0MapTests(unittest.TestCase):
    """Owner approved the hut-0 map on 2026-12-12: hut 0's planned pins follow the hut standard."""

    def test_hut0_standard_pins(self):
        data = inv.load()
        by_pin = {u.pin: (u.item, u.role) for u in inv.mega_uses(data)}
        self.assertEqual(by_pin["D2"], ("dcc_in_t1", "interrupt"))
        self.assertEqual(by_pin["D23"][0], "ir_t1_emitter")
        self.assertEqual(by_pin["D46"], ("pca9685_servo_h0", "digital-out"))
        self.assertEqual(by_pin["D22"], ("rs485_h0", "digital-out"))
        for n in range(3, 14):                # the temp bar left D3-D13 (D2 is DCC in)
            self.assertNotIn(f"D{n}", by_pin if n != 5 else {})
        self.assertEqual(by_pin["D5"], ("pi_temp_board", "digital-out"))

    def test_temp_bar_on_its_own_board(self):
        data = inv.load()
        self.assertEqual(data.item("pi_temp_board").i2c, (0x43,))
        self.assertEqual([c for c, _ in inv.pca9685_use(data)["pi_temp_board"]], [f"CH{n}" for n in range(12)])

    def test_readers_lose_serial1_to_rs485(self):
        self.assertEqual(inv.capacity(inv.load()).reader_uarts, 2)


class ModelTests(unittest.TestCase):
    def test_tables_cover_every_stage(self):
        self.assertEqual(set(inv.STAGE_LABELS), set(inv.STAGES))
        self.assertEqual(set(inv.STAGE_PANEL), set(inv.STAGES))


if __name__ == "__main__":
    unittest.main()


class RetiredTests(unittest.TestCase):
    """Retired items stay as a record, but Inventory.active() drops them from every count."""

    def setUp(self):
        self.data = build(
            item("burnt_unit", stage="confirmed", stage_date="2026-12-10", evidence="seen", retired="2026-12-15",
                 retired_reason="burnt (made-up test reason)", pins=[pin("D24")]),
            item("new", pins=[pin("D24")], confirm=["Which model?"]),
            item("spare", kind="board", stage="planned", board="none", qty=2),
        )

    def test_active_drops_retired_and_keeps_them_in_items(self):
        self.assertEqual([i.id for i in self.data.active().items], ["new", "spare"])
        self.assertEqual([i.id for i in self.data.items], ["burnt_unit", "new", "spare"])
        self.assertEqual([i.id for i in self.data.retired_items()], ["burnt_unit"])
        active = self.data.active()
        self.assertIs(active.active(), active)

    def test_a_retired_item_holds_no_pin(self):
        self.assertFalse(inv.failed(inv.check(self.data)), levels(inv.check(self.data)))
        self.assertEqual([u.item for u in inv.mega_uses(self.data)], ["new"])
        self.assertNotIn("D24", inv.free_pins(self.data))

    def test_counts_leave_retired_out(self):
        stages = {stage: n for stage, n, _ in inv.stage_counts(self.data)}
        self.assertEqual(stages["confirmed"], 0)
        self.assertEqual(stages["planned"], 2)
        procurement = {state: n for state, n, _ in inv.procurement_counts(self.data)}
        self.assertEqual(procurement["acquired"], 0)
        self.assertEqual([r["id"] for r in inv.device_rows(self.data)], ["new", "spare"])
        self.assertEqual(inv.capacity(self.data).used, 1)

    def test_report_and_shopping(self):
        text = inv.report(self.data)
        self.assertIn("Retired", text)
        self.assertIn("burnt (made-up test reason)", text)
        shopping = inv.shopping_text(self.data)
        self.assertNotIn("burnt_unit", shopping)
        self.assertIn("Which model?", shopping)

    def test_no_retired_items_means_no_section(self):
        self.assertNotIn("Retired", inv.report(build(item("a"))))
