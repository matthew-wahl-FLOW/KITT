"""Tests for the Pi temperature LED bar (services/pi_services/pi_temp_bar.py). No device is opened: the
temperature comes from temporary files or plain numbers."""

import contextlib
import io
import os
import pathlib
import tempfile
import unittest

from services.pi_services import pi_temp_bar as tb


def cfg(**over):
    data = {
        "blink_at_c": 85.0,
        "hysteresis_c": 1.0,
        "band": [
            {"colour": "blue", "on_at_c": [0.0, 45.0]},
            {"colour": "green", "on_at_c": [50.0, 55.0]},
            {"colour": "yellow", "on_at_c": [60.0, 65.0, 70.0]},
            {"colour": "red", "on_at_c": [75.0, 78.0, 80.0]},
        ],
    }
    data.update(over)
    return data


class DataFileTests(unittest.TestCase):
    def test_repo_data_file_is_the_owners_bar(self):
        config = tb.load_config()
        self.assertEqual(config.colours, ("blue",) * 2 + ("green",) * 2 + ("yellow",) * 3 + ("red",) * 3)
        self.assertEqual(config.on_at_c, (0.0, 45.0, 50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 78.0, 80.0))
        self.assertEqual(config.blink_at_c, 85.0)
        self.assertEqual(config.hysteresis_c, 1.0)
        self.assertLessEqual(config.count, tb.MAX_LEDS)

    def test_counts_come_from_the_lists(self):
        data = cfg(band=[{"colour": "green", "on_at_c": [0, 40, 50, 60]}, {"colour": "red", "on_at_c": [70]}])
        config = tb.parse_config(data)
        self.assertEqual(config.count, 5)
        self.assertEqual(config.colours, ("green",) * 4 + ("red",))

    def test_bad_files_are_refused(self):
        bad = [
            cfg(colour="x"),                                                     # unknown top-level key
            {k: v for k, v in cfg().items() if k != "blink_at_c"},               # missing key
            cfg(band=[]),
            cfg(band=[{"colour": "purple", "on_at_c": [0]}]),
            cfg(band=[{"colour": "red", "on_at_c": [0]}, {"colour": "blue", "on_at_c": [50]}]),   # order
            cfg(band=[{"colour": "blue", "on_at_c": []}]),
            cfg(band=[{"colour": "blue", "on_at_c": [0, 50, 50]}]),             # not rising
            cfg(band=[{"colour": "blue", "on_at_c": [0, 60]}, {"colour": "red", "on_at_c": [55]}]),
            cfg(band=[{"colour": "blue", "on_at_c": ["hot"]}]),
            cfg(band=[{"colour": "blue", "on_at_c": [True]}]),
            cfg(band=[{"colour": "blue", "on_at_c": [0], "pin": 2}]),
            cfg(band=[{"colour": "blue", "on_at_c": list(range(0, 13 * 5, 5))}]),   # 13 LEDs
            cfg(blink_at_c=79.0),                                                # below the top LED
            cfg(hysteresis_c=-1.0),
            cfg(hysteresis_c=20.0),
            cfg(blink_at_c=float("nan")),
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(tb.ConfigError):
                tb.parse_config(data)

    def test_blue_and_green_may_swap(self):
        data = cfg(band=[{"colour": "green", "on_at_c": [0]}, {"colour": "blue", "on_at_c": [40]}])
        self.assertEqual(tb.parse_config(data).colours, ("green", "blue"))

    def test_load_config_reports_unreadable_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = pathlib.Path(tmp) / "nope.toml"
            with self.assertRaises(tb.ConfigError):
                tb.load_config(missing)
            broken = pathlib.Path(tmp) / "broken.toml"
            broken.write_text("blink_at_c = = 3\n")
            with self.assertRaises(tb.ConfigError):
                tb.load_config(broken)


class SensorTests(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "temp"
            path.write_text(text)
            return tb.read_temp_c(path)

    def test_millidegrees(self):
        self.assertAlmostEqual(self.read("67750\n"), 67.75)
        self.assertAlmostEqual(self.read("125000"), 125.0)

    def test_unreadable_or_silly_is_none(self):
        for text in ("", "warm", "67.5", "999000", "-100000", "-5000", "0"):   # 0 C or below: broken
            with self.subTest(text=text):
                self.assertIsNone(self.read(text))
        self.assertIsNone(tb.read_temp_c(pathlib.Path("/nonexistent/kitt/temp")))

    def test_device_nodes_and_specials_are_never_opened(self):
        # /dev/null is only stat'ed, never opened. A FIFO would block forever if it were opened, so
        # returning at all shows the check happens before any open.
        self.assertIsNone(tb.read_temp_c(pathlib.Path("/dev/null")))
        with tempfile.TemporaryDirectory() as tmp:
            fifo = pathlib.Path(tmp) / "fifo"
            os.mkfifo(fifo)
            self.assertIsNone(tb.read_temp_c(fifo))
            self.assertIsNone(tb.read_temp_c(pathlib.Path(tmp)))       # a directory
            link = pathlib.Path(tmp) / "link"
            link.symlink_to("/dev/null")
            self.assertIsNone(tb.read_temp_c(link))                    # a link into /dev
            for path in (fifo, link, pathlib.Path("/dev/null")):
                with self.subTest(path=path), self.assertRaises(tb.ConfigError):
                    tb.load_config(path)
            self.assertIn("/dev", tb.not_a_plain_file(link))
            self.assertEqual(tb.not_a_plain_file(tb.CONFIG_PATH), "")

    def test_cli_refuses_a_device_path(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(tb.main(["--config", "/dev/null"]), 2)
        self.assertIn("/dev", err.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tb.main(["--sensor", "/dev/null"]), 0)
        self.assertIn("unreadable", out.getvalue())


class LevelTests(unittest.TestCase):
    def setUp(self):
        self.config = tb.parse_config(cfg())

    def fresh(self, temp):
        return tb.TempBar(self.config).update(temp)

    def test_owner_thresholds(self):
        cases = [
            (20.0, 1, False),    # LED 1 always lit while running
            (44.9, 1, False),
            (45.0, 2, False),
            (50.0, 3, False),
            (65.0, 6, False),    # 2026-12-11 reading: blue 2, green 2, yellow 2
            (67.75, 6, False),
            (80.0, 10, False),
            (84.9, 10, False),
            (85.0, 10, True),    # very very hot: top red blinks
            (95.0, 10, True),
        ]
        for temp, lit, blink in cases:
            with self.subTest(temp=temp):
                self.assertEqual(self.fresh(temp), tb.Level(lit, blink))

    def test_unknown(self):
        bar = tb.TempBar(self.config)
        bar.update(60.0)
        self.assertIsNone(bar.update(None))
        self.assertIsNone(bar.level)
        self.assertIsNone(bar.update(float("nan")))
        for silly in (0.0, -5.0, 130.0):
            with self.subTest(temp=silly):
                self.assertIsNone(bar.update(silly))
                self.assertEqual(bar.letter(silly), "z")

    def test_hysteresis_going_down(self):
        bar = tb.TempBar(self.config)
        self.assertEqual(bar.update(60.0).lit, 5)
        self.assertEqual(bar.update(59.5).lit, 5)   # within 1 C of 60: stays lit
        self.assertEqual(bar.update(59.0).lit, 5)   # exactly 1 C below: still lit
        self.assertEqual(bar.update(58.9).lit, 4)
        self.assertEqual(bar.update(59.9).lit, 4)   # going back up needs the full 60
        self.assertEqual(bar.update(60.0).lit, 5)

    def test_big_jumps_are_not_slowed(self):
        bar = tb.TempBar(self.config)
        self.assertEqual(bar.update(40.0).lit, 1)
        self.assertEqual(bar.update(82.0).lit, 10)
        self.assertEqual(bar.update(30.0).lit, 1)

    def test_blink_hysteresis(self):
        bar = tb.TempBar(self.config)
        self.assertTrue(bar.update(85.0).blink)
        self.assertTrue(bar.update(84.2).blink)
        self.assertFalse(bar.update(83.9).blink)
        self.assertFalse(bar.update(84.5).blink)
        self.assertTrue(bar.update(85.0).blink)

    def test_after_unknown_starts_fresh(self):
        bar = tb.TempBar(self.config)
        bar.update(60.0)
        bar.update(None)
        self.assertEqual(bar.update(59.5).lit, 4)   # no memory of the 60 C reading

    def test_nothing_lit_below_the_first_led(self):
        config = tb.parse_config(cfg(band=[{"colour": "green", "on_at_c": [40, 50]}]))
        level = tb.TempBar(config).update(30.0)
        self.assertEqual(level, tb.Level(0, False))
        self.assertEqual(tb.encode(level), "a")


class LetterTests(unittest.TestCase):
    def test_letters(self):
        self.assertEqual(tb.encode(None), "z")
        self.assertEqual(tb.encode(tb.Level(0)), "a")
        self.assertEqual(tb.encode(tb.Level(6)), "g")
        self.assertEqual(tb.encode(tb.Level(10)), "k")
        self.assertEqual(tb.encode(tb.Level(12)), "m")
        self.assertEqual(tb.encode(tb.Level(1, True)), "n")
        self.assertEqual(tb.encode(tb.Level(10, True)), "w")
        self.assertEqual(tb.encode(tb.Level(12, True)), "y")
        self.assertEqual(tb.encode(tb.Level(0, True)), "a")   # nothing to blink

    def test_round_trip_and_set(self):
        levels = [tb.Level(n) for n in range(13)] + [tb.Level(n, True) for n in range(1, 13)]
        letters = [tb.encode(level) for level in levels]
        self.assertEqual(len(set(letters)), len(letters))
        for level, letter in zip(levels, letters):
            self.assertEqual(tb.decode(letter), level)
        self.assertEqual(set(letters) | {"z"}, set(tb.BAR_LETTERS))
        self.assertIsNone(tb.decode("z"))

    def test_never_a_lamp_letter_or_question(self):
        for lamp in "GBRFYO?":
            self.assertNotIn(lamp, tb.BAR_LETTERS)
        for letter in tb.BAR_LETTERS:
            self.assertTrue(letter.islower() and letter.isascii())

    def test_bad(self):
        with self.assertRaises(ValueError):
            tb.encode(tb.Level(13))
        for text in ("G", "", "ab", "A"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                tb.decode(text)

    def test_letter_method(self):
        bar = tb.TempBar(tb.parse_config(cfg()))
        self.assertEqual(bar.letter(65.0), "g")
        self.assertEqual(bar.letter(90.0), "w")
        self.assertEqual(bar.letter(None), "z")


class FirmwareFitTests(unittest.TestCase):
    def test_ready_lines(self):
        v1 = "READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31"
        v2 = v1.replace(" 1 ", " 2 ") + " bar 2,3,4,5,6,7,8,9,10,11,12,13"
        self.assertIsNone(tb.parse_bar_pins(v1))
        self.assertIsNone(tb.parse_bar_pins("READY mega_io B1 pin 24"))
        self.assertEqual(tb.parse_bar_pins(v2), tuple(range(2, 14)))

    def test_fit(self):
        config = tb.parse_config(cfg())
        self.assertIn("kitt_mega 2", tb.fit_problem(config, None))
        self.assertEqual(tb.fit_problem(config, tuple(range(2, 14))), "")
        self.assertEqual(tb.fit_problem(config, tuple(range(2, 12))), "")
        self.assertIn("10 LEDs", tb.fit_problem(config, (2, 3, 4)))


class WordsTests(unittest.TestCase):
    def setUp(self):
        self.config = tb.parse_config(cfg())

    def test_describe(self):
        self.assertEqual(tb.describe(tb.Level(6), self.config), "6 of 10 lit (blue 2, green 2, yellow 2)")
        self.assertEqual(tb.describe(tb.Level(10, True), self.config),
                         "10 of 10 lit (blue 2, green 2, yellow 3, red 3), top red blinking")
        self.assertEqual(tb.describe(tb.Level(0), self.config), "0 of 10 lit")
        self.assertIn("unknown", tb.describe(None, self.config))

    def test_bar_text(self):
        self.assertEqual(tb.bar_text(tb.Level(6), self.config), "BBGGYY----")
        self.assertEqual(tb.bar_text(tb.Level(10, True), self.config), "BBGGYYYRR*")
        self.assertEqual(tb.bar_text(None, self.config), "?---------")

    def test_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tb.main(["--temp", "65"]), 0)
            self.assertEqual(tb.main(["--table"]), 0)
        text = out.getvalue()
        self.assertIn("[BBGGYY----]", text)
        self.assertIn("letter g", text)
        self.assertIn("always (while running)", text)
        self.assertIn("85 C", text)

    def test_cli_reads_a_sensor_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            sensor = pathlib.Path(tmp) / "temp"
            sensor.write_text("86000\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(tb.main(["--sensor", str(sensor)]), 0)
        self.assertIn("letter w", out.getvalue())

    def test_cli_bad_config(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(tb.main(["--config", "/nonexistent/kitt/bar.toml"]), 2)
        self.assertIn("cannot read", err.getvalue())


class BarSourceTests(unittest.TestCase):
    """What mega_feed calls. Temperatures come from a fake reader; the data file is a temp copy."""

    PINS = tuple(range(2, 14))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name) / "bar.toml"
        self.path.write_bytes(tb.CONFIG_PATH.read_bytes())
        self.temps = [65.0]
        self.source = tb.BarSource(self.path, pathlib.Path("/nonexistent/kitt/temp"),
                                   read=lambda path: self.temps[0])

    def test_letters_and_state(self):
        self.assertEqual(self.source.next_letter(self.PINS), "g")
        self.assertEqual(self.source.problem, "")
        self.assertEqual(self.source.temp_c, 65.0)
        self.assertEqual(self.source.level, tb.Level(6))
        self.temps[0] = 86.0
        self.assertEqual(self.source.next_letter(self.PINS), "w")

    def test_no_bar_firmware_sends_nothing(self):
        self.assertIsNone(self.source.next_letter(None))
        self.assertIn("kitt_mega 2", self.source.problem)

    def test_unreadable_temperature_is_unknown(self):
        self.temps[0] = None
        self.assertEqual(self.source.next_letter(self.PINS), "z")
        self.assertIn("temperature", self.source.problem)

    def test_too_few_pins_is_unknown(self):
        self.assertEqual(self.source.next_letter((2, 3, 4)), "z")
        self.assertIn("10 LEDs", self.source.problem)

    def test_bad_or_missing_file_is_unknown_then_recovers(self):
        good = self.path.read_bytes()
        self.path.write_text("blink_at_c = = 1\n")
        self.assertEqual(self.source.next_letter(self.PINS), "z")
        self.assertIn("cannot read", self.source.problem)
        self.path.unlink()
        self.assertEqual(self.source.next_letter(self.PINS), "z")
        self.assertIn("cannot read", self.source.problem)
        self.path.write_bytes(good)
        self.assertEqual(self.source.next_letter(self.PINS), "g")
        self.assertEqual(self.source.problem, "")

    def test_file_that_is_not_utf8(self):
        self.assertEqual(self.source.next_letter(self.PINS), "g")   # a good file loaded first
        self.path.write_bytes(b"\xff\xfe blink_at_c = 85\n")
        for _ in range(2):   # the second call must not fall back to the old thresholds or drop the reason
            self.assertEqual(self.source.next_letter(self.PINS), "z")
            self.assertIn("cannot read", self.source.problem)
        fresh = tb.BarSource(self.path, read=lambda path: 65.0)
        for _ in range(2):
            self.assertEqual(fresh.next_letter(self.PINS), "z")
            self.assertIn("cannot read", fresh.problem)
        with self.assertRaises(tb.ConfigError):
            tb.load_config(self.path)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(tb.main(["--config", str(self.path)]), 2)

    def test_missing_file_from_the_start(self):
        source = tb.BarSource(pathlib.Path(self.tmp.name) / "none.toml", read=lambda path: 50.0)
        self.assertEqual(source.next_letter(self.PINS), "z")
        self.assertIn("cannot read", source.problem)

    def test_edited_file_takes_effect(self):
        self.assertEqual(self.source.next_letter(self.PINS), "g")
        text = self.path.read_text().replace("on_at_c = [60.0, 65.0, 70.0]", "on_at_c = [60.0, 66.0, 70.0]")
        self.path.write_text(text + "\n")   # a different size, so the change is seen whatever the mtime
        self.assertEqual(self.source.next_letter(self.PINS), "f")

    def test_never_raises(self):
        def boom(path):
            raise RuntimeError("sensor exploded")
        source = tb.BarSource(self.path, read=boom)
        self.assertEqual(source.next_letter(self.PINS), "z")
        self.assertIn("sensor exploded", source.problem)

    def test_default_reader_is_the_sysfs_file(self):
        sensor = pathlib.Path(self.tmp.name) / "temp"
        sensor.write_text("45500\n")
        source = tb.BarSource(self.path, sensor)
        self.assertEqual(source.next_letter(self.PINS), "c")


if __name__ == "__main__":
    unittest.main()
