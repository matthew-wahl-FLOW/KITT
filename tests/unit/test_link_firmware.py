"""Tests for KITT LINK's firmware check (services/pi_services/link_firmware.py): which sketch the Mega
and the CSB1 say they run, from tapped lines only. No device, no window."""

import pathlib
import unittest

from services.pi_services import link_firmware as lfw
from services.pi_services import link_monitor as lm
from services.pi_services import link_sensors as lsn
from services.pi_services import link_system as ls
from services.pi_services import link_xref as lx

REPO = pathlib.Path(__file__).resolve().parents[2]
SKETCH_ROUTES = (1, 2, 3, 101, 10, 20, 30)
KITT_MEGA = "READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5"
FLASHED = "<iDCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z>"


RESET_NOTE = ("the Mega has been silent for 3 s: lamp letters held, resetting it (DTR), reset 1 of at most 3 "
              "in 60 s")          # mega_feed's note when it resets a silent Mega (PR 83)


def book(*lines, history=False):
    """A FirmwareBook fed (link, direction, line, ts[, note]) tuples, live unless ``history`` (reloaded
    from the log)."""
    b = lfw.FirmwareBook(SKETCH_ROUTES)
    for link, direction, line, ts, *note in lines:
        b.update(link, direction, line, ts, history, note[0] if note else "")
    return b


def live_occ(b, start, end):
    """The Mega's OCC line every second, live."""
    t = start
    while t <= end:
        b.update("rfid", "rx", "OCC B1 CLEAR", t)
        t += 1.0


class ParseTests(unittest.TestCase):
    def test_ready_lines(self) -> None:
        self.assertEqual(lfw.parse_ready(KITT_MEGA), ("kitt_mega", 2))
        self.assertEqual(lfw.parse_ready("READY mega_io B1 pin 24 power 33 32 31"), ("mega_io", None))
        self.assertEqual(lfw.parse_ready("READY rfid_reader_mega"), ("rfid_reader_mega", None))
        self.assertIsNone(lfw.parse_ready("OCC B1 CLEAR"))

    def test_banner_and_route_list(self) -> None:
        self.assertEqual(lfw.parse_banner(FLASHED), lfw.CSB1_BUILD)
        self.assertIsNone(lfw.parse_banner("<p0>"))
        self.assertEqual(lfw.parse_routes("<jA 1 2 3 101 10 20 30>"), SKETCH_ROUTES)
        self.assertEqual(lfw.parse_routes("<jA>"), ())
        self.assertIsNone(lfw.parse_routes('<jA 101 R "Lap test (6313)">'))     # one route's details, not the list

    def test_expectations_match_the_recorded_flash_and_the_mega_sketch(self) -> None:
        # docs/lap-test.md records the CSB1's line after the flash; the expected build must be that line.
        self.assertIn(FLASHED, (REPO / "docs" / "lap-test.md").read_text())
        self.assertIn("<jA 1 2 3 101 10 20 30>", (REPO / "docs" / "lap-test.md").read_text())
        sketch = REPO / "firmware" / "arduino" / "kitt_mega" / "kitt_mega.ino"
        if sketch.exists():          # PR 64 (kitt_mega) may not be merged yet
            self.assertIn(f'"READY {lfw.MEGA_FIRMWARE} {lfw.MEGA_VERSION} ', sketch.read_text())


class MegaTests(unittest.TestCase):
    def test_the_expected_sketch_needs_no_attention(self) -> None:
        check = book(("rfid", "open", "/dev/ttyACM0", 1.0), ("rfid", "rx", KITT_MEGA, 2.0)).mega(30.0)
        self.assertEqual(check.status, lfw.MATCH)
        self.assertFalse(check.attention)
        self.assertEqual(check.seen, "kitt_mega 2")

    def test_an_older_sketch_or_version_says_what_it_is_and_what_was_expected(self) -> None:
        for line, seen, words in (("READY mega_io B1 pin 24 power 33 32 31", "mega_io", "older sketch"),
                                  ("READY rfid_reader_mega", "rfid_reader_mega", "RFID reader only"),
                                  ("READY kitt_mega 9 occ B1:24", "kitt_mega 9", "version 9")):
            check = book(("rfid", "rx", line, 2.0)).mega(3.0)
            self.assertEqual(check.status, lfw.DIFFERENT, line)
            self.assertTrue(check.attention)
            self.assertEqual(check.seen, seen)
            self.assertIn(words, check.text)
            self.assertIn("expects kitt_mega 2", check.text)
            self.assertIn("may be wrong", check.text)

    def test_the_previous_version_gets_a_note_not_an_alert(self) -> None:
        """The Mega stays on kitt_mega 1 until the owner approves flashing kitt_mega 2: no top-bar alert."""
        check = book(("rfid", "rx", "READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31", 2.0)).mega(3.0)
        self.assertEqual(check.status, lfw.MATCH)
        self.assertFalse(check.attention)
        self.assertEqual(check.seen, "kitt_mega 1")
        self.assertIn("older firmware", check.text)
        self.assertIn("temperature bar", check.text)
        self.assertNotIn(lfw.MEGA_VERSION, lfw.MEGA_OLDER_OK)

    def test_no_answer_to_mega_feeds_question_waits_a_little_then_says_so(self) -> None:
        self.assertFalse(book().mega(100.0).attention)            # nothing heard: the link row says so
        b = book(("rfid", "open", "/dev/ttyACM0", 1.0), ("rfid", "rx", "OCC B1 CLEAR", 2.0),
                 ("rfid", "tx", "?", 4.0, "ask which firmware runs"))
        self.assertEqual((b.mega(5.0).status, b.mega(5.0).attention), (lfw.WAITING, False))
        live_occ(b, 5.0, 20.0)                                    # the link is alive, but no READY
        late = b.mega(20.0)
        self.assertEqual(late.status, lfw.UNKNOWN)
        self.assertTrue(late.attention)
        self.assertIn("older sketch", late.text)

    def test_a_bare_open_makes_no_ready_due(self) -> None:
        # mega_feed --no-lamp (or a lamp socket nobody serves) never asks ?: no amber, however long.
        b = book(("rfid", "open", "/dev/ttyACM0", 1.0))
        live_occ(b, 2.0, 120.0)
        self.assertEqual((b.mega(120.0).status, b.mega(120.0).attention), (lfw.UNKNOWN, False))

    def test_a_normal_mega_feed_stop_is_not_amber(self) -> None:
        b = book(("rfid", "open", "/dev/ttyACM0", 100.0), ("rfid", "tx", "?", 103.0),
                 ("rfid", "rx", KITT_MEGA, 103.1))
        live_occ(b, 104.0, 200.0)
        self.assertEqual(b.mega(200.0).status, lfw.MATCH)
        b.update("rfid", "close", "/dev/ttyACM0", 201.0)
        check = b.mega(1000.0)
        self.assertEqual((check.status, check.attention), (lfw.UNKNOWN, False))
        self.assertIn("last said kitt_mega 2", check.text)
        self.assertEqual(lfw.top_bar_text(b.attention(1000.0)), "")
        b.update("rfid", "open", "/dev/ttyACM0", 1001.0)              # restarted: nothing flashes
        live_occ(b, 1002.0, 1003.0)
        self.assertFalse(b.mega(1003.0).attention)

    def test_a_dtr_reset_makes_a_ready_due_other_link_downs_do_not(self) -> None:
        b = book(("rfid", "rx", KITT_MEGA, 1.0), ("rfid", "linkdown", "", 50.0, RESET_NOTE))
        self.assertEqual(b.mega(52.0).status, lfw.WAITING)
        self.assertIn("no longer counts", b.mega(52.0).text)
        live_occ(b, 53.0, 70.0)                                   # running again, but it never said READY
        self.assertTrue(b.mega(70.0).attention)
        b.update("rfid", "rx", "READY mega_io B1 pin 24 power 33 32 31", 71.0)
        self.assertEqual(b.mega(72.0).status, lfw.DIFFERENT)
        for note in ("cannot open /dev/ttyACM0: [Errno 2] No such file; retrying",
                     "the Mega did not keep running after 3 resets in 60 s: lamp letters held",
                     "serial port closed (EOF)"):
            b = book(("rfid", "rx", KITT_MEGA, 1.0), ("rfid", "linkdown", "", 50.0, note))
            self.assertEqual((b.mega(500.0).status, b.mega(500.0).attention), (lfw.UNKNOWN, False), note)

    def test_a_due_ready_is_quiet_while_the_mega_link_is_down_or_silent(self) -> None:
        b = book(("rfid", "rx", "OCC B1 CLEAR", 1.0), ("rfid", "tx", "?", 2.0))
        check = b.mega(30.0)                                      # asked, then the Mega went silent
        self.assertEqual((check.status, check.attention), (lfw.UNKNOWN, False))
        self.assertIn("Mega link row", check.text)
        b = book(("rfid", "tx", "?", 2.0), ("rfid", "rx", "OCC B1 CLEAR", 3.0),
                 ("rfid", "linkdown", "", 4.0, RESET_NOTE), ("rfid", "linkdown", "", 5.0, "serial port closed (EOF)"))
        self.assertFalse(b.mega(30.0).attention)                  # the link went down for good

    def test_kitt_link_opened_while_mega_feed_runs_is_never_amber(self) -> None:
        # The normal case: the reloaded log holds only OCC lines (the READY came long before), then
        # live OCC lines every second, and no port open. Not known, but nothing to warn about.
        b = lfw.FirmwareBook(SKETCH_ROUTES)
        for i in range(200):
            b.update("rfid", "rx", "OCC B1 CLEAR", 1000.0 + i, history=True)
        for i in range(60):
            b.update("rfid", "rx", "OCC B1 CLEAR", 1300.0 + i)
        check = b.mega(1360.0)
        self.assertEqual(check.status, lfw.UNKNOWN)
        self.assertFalse(check.attention)
        self.assertIn("started after the Mega", check.text)
        self.assertIn("never asks", check.text)
        self.assertEqual(lfw.top_bar_text(b.attention(1360.0)), "")

    def test_a_ready_reloaded_from_the_log_is_what_it_last_said_not_confirmed(self) -> None:
        b = book(("rfid", "rx", KITT_MEGA, 100.0), ("rfid", "rx", "OCC B1 CLEAR", 101.0), history=True)
        check = b.mega(400.0)
        self.assertEqual(check.status, lfw.UNKNOWN)              # never "as expected" from the log
        self.assertFalse(check.attention)
        self.assertIn("last said kitt_mega 2 5 min ago, before KITT LINK started", check.text)
        old = book(("rfid", "rx", "READY mega_io B1 pin 24 power 33 32 31", 100.0), history=True).mega(200.0)
        self.assertEqual((old.status, old.attention), (lfw.UNKNOWN, False))
        self.assertIn("last said mega_io", old.text)

    def test_a_live_ready_without_an_open_still_counts(self) -> None:
        # The Mega reset by itself (power blip), or mega_feed's ? answered: the live line is what it runs.
        b = book(("rfid", "rx", "OCC B1 CLEAR", 1.0), ("rfid", "rx", KITT_MEGA, 2.0))
        self.assertEqual(b.mega(100.0).status, lfw.MATCH)


class Csb1Tests(unittest.TestCase):
    def test_build_and_routes_as_flashed(self) -> None:
        b = book(("csb1", "rx", FLASHED, 1.0), ("csb1", "rx", "<jA 1 2 3 101 10 20 30>", 2.0))
        self.assertEqual([c.status for c in b.checks(3.0)][1:], [lfw.MATCH, lfw.MATCH])
        self.assertEqual(b.attention(3.0), [])

    def test_nothing_seen_is_not_known_and_never_shown_along_the_top(self) -> None:
        b = book()
        self.assertEqual((b.csb1(1.0).status, b.csb1_sketch(1.0).status), (lfw.UNKNOWN, lfw.UNKNOWN))
        self.assertEqual([c.key for c in b.attention(1.0)], [])
        self.assertIn("never asks", b.csb1(1.0).text)

    def test_a_different_build_or_route_list_is_shown(self) -> None:
        b = book(("csb1", "rx", "<iDCC-EX V-5.6.7 / ESP32 / EXCSB1 G-master-202701010000Z>", 1.0),
                 ("csb1", "rx", "<jA 1 2 3 101 10 20 40>", 2.0))
        build, sketch = b.csb1(3.0), b.csb1_sketch(3.0)
        self.assertEqual((build.status, sketch.status), (lfw.DIFFERENT, lfw.DIFFERENT))
        self.assertIn(lfw.CSB1_BUILD, build.text)
        self.assertIn("missing 30", sketch.text)
        self.assertIn("not in the file: 40", sketch.text)
        text = lfw.top_bar_text(b.attention(3.0))
        self.assertIn("G-master-202701010000Z is not the flashed build", text)
        self.assertIn("routes differ", text)

    def test_a_route_list_from_before_a_restart_no_longer_counts(self) -> None:
        b = book(("csb1", "rx", "<jA 1 2>", 1.0), ("csb1", "rx", FLASHED, 2.0))
        self.assertEqual(b.csb1_sketch(3.0).status, lfw.UNKNOWN)


class KittLinkTests(unittest.TestCase):
    def state(self, *lines):
        state = lm.MonitorState()
        for link, direction, line, ts in lines:
            state.ingest(lm.Event(ts=ts, link=link, dir=direction, line=line))
        return state

    def test_monitor_state_feeds_the_book_from_the_flashed_sketch(self) -> None:
        state = self.state(("csb1", "rx", "<jA 1 2 3 101 10 20 30>", 1.0))
        self.assertEqual(state.firmware.csb1_sketch(2.0).status, lfw.MATCH)

    def test_monitor_state_passes_history_on(self) -> None:
        state = lm.MonitorState()
        event = lm.Event(ts=1.0, link="rfid", dir="rx", line=KITT_MEGA)
        event.history = True
        state.ingest(event)
        self.assertEqual(state.firmware.mega(2.0).status, lfw.UNKNOWN)

    def test_sensors_rows_sit_in_board_links_and_system_turns_amber(self) -> None:
        state = self.state(("rfid", "rx", "READY mega_io B1 pin 24 power 33 32 31", 1.0))
        rows = {r.key: r for r in lsn.sensor_rows(state, 2.0, lm.fmt_age)}
        mega = rows["firmware:mega"]
        self.assertEqual(mega.health, lsn.STALE)                  # amber: not alarming
        self.assertIn("expects kitt_mega 2", mega.details[0])
        self.assertEqual(rows["firmware:csb1"].health, lsn.WAITING)
        self.assertEqual({lx.group_for(k) for k in rows if k.startswith("firmware:")}, {"link"})
        health = ls.live_health(state, 2.0, lm.fmt_age)
        self.assertEqual(health["mega"].health, ls.STALE)
        self.assertTrue(any("Mega firmware" in fact for fact in health["mega"].facts))

    def test_the_demo_shows_the_expected_firmware(self) -> None:
        # The demo ends with the Mega's link going down and starts again (port open, READY).
        script = list(lm.DEMO_SCRIPT) + list(lm.DEMO_SCRIPT[:2])
        state = self.state(*[(link, direction, line, float(i)) for i, (_, link, direction, line, _note)
                             in enumerate(script)])
        self.assertEqual(state.firmware.mega(1000.0).status, lfw.MATCH)
        self.assertEqual(state.firmware.csb1(1000.0).status, lfw.MATCH)


if __name__ == "__main__":
    unittest.main()
