"""The Mega feed (mega_feed.py): lines are read whole, tapped, and the port is reopened after a failure;
lamp letters from the one lamp client reach the Mega, and nothing else does.

Pipes and socket pairs stand in for the serial port, and a socket in a temporary folder for the lamp
socket. No hardware: nothing here opens a device.
"""

import os
import pathlib
import signal
import socket
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

from services.pi_services import mega_feed as mf
from services.pi_services import power_lamp as pl


class RecordingTap:
    def __init__(self) -> None:
        self.events = []

    def emit(self, direction: str, line: str = "", note: str = "") -> None:
        self.events.append((direction, line, note))


def wait_for(check, timeout: float = 3.0) -> bool:
    end = threading.Event()
    for _ in range(int(timeout / 0.01)):
        if check():
            return True
        end.wait(0.01)
    return False


class MegaFeedTests(unittest.TestCase):
    def test_lines_arrive_whole_and_empty_lines_are_dropped(self) -> None:
        read_fd, write_fd = os.pipe()
        stop, got = threading.Event(), []
        reader = threading.Thread(target=mf.read_lines, args=(read_fd, stop, got.append), daemon=True)
        reader.start()
        try:
            os.write(write_fd, b"READY bd20_occupancy B1 pin 24\r\nOCC B1 OC")
            os.write(write_fd, b"CUPIED\n\n")
            self.assertTrue(wait_for(lambda: len(got) == 2))
        finally:
            stop.set()
            reader.join(3)
            os.close(read_fd)
            os.close(write_fd)
        self.assertEqual(got, ["READY bd20_occupancy B1 pin 24", "OCC B1 OCCUPIED"])

    def test_the_port_is_tapped_and_reopened_after_it_closes(self) -> None:
        tap, stop, writers = RecordingTap(), threading.Event(), []

        def open_fn(path: str, baud: int) -> int:
            read_fd, write_fd = os.pipe()
            writers.append(write_fd)
            return read_fd

        runner = threading.Thread(target=mf.run, args=("/dev/fake", 115200, tap, stop, open_fn, 0.01), daemon=True)
        runner.start()
        try:
            self.assertTrue(wait_for(lambda: len(writers) == 1))
            os.write(writers[0], b"OCC B1 CLEAR\n")
            self.assertTrue(wait_for(lambda: ("rx", "OCC B1 CLEAR", "") in tap.events))
            os.close(writers[0])                     # the port closes: end of file
            self.assertTrue(wait_for(lambda: len(writers) == 2))
            os.write(writers[1], b"OCC B1 OCCUPIED\n")
            self.assertTrue(wait_for(lambda: ("rx", "OCC B1 OCCUPIED", "") in tap.events))
        finally:
            stop.set()
            runner.join(3)
            for fd in writers:
                try:
                    os.close(fd)
                except OSError:
                    pass
        kinds = [event[0] for event in tap.events]
        self.assertEqual(kinds[0], "open")
        self.assertIn("linkdown", kinds)
        self.assertEqual(kinds.count("open"), 2)
        self.assertEqual(kinds.count("close"), 2)

    def test_a_port_that_cannot_be_opened_is_reported_and_retried(self) -> None:
        tap, stop, calls = RecordingTap(), threading.Event(), []
        writers = []

        def open_fn(path: str, baud: int) -> int:
            calls.append(path)
            if len(calls) == 1:
                raise BlockingIOError("port held by another program")
            read_fd, write_fd = os.pipe()
            writers.append(write_fd)
            return read_fd

        runner = threading.Thread(target=mf.run, args=("/dev/fake", 115200, tap, stop, open_fn, 0.01), daemon=True)
        runner.start()
        try:
            self.assertTrue(wait_for(lambda: any(e[0] == "open" for e in tap.events)))
        finally:
            stop.set()
            runner.join(3)
            for fd in writers:
                os.close(fd)
        self.assertEqual(tap.events[0][0], "linkdown")
        self.assertIn("cannot open", tap.events[0][1] + tap.events[0][2])
        self.assertEqual(len(calls), 2)


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class MegaEnd:
    """A socket pair standing in for the Mega's port: ``fd`` is what mega_feed holds, ``mega`` plays the Mega."""

    def __init__(self) -> None:
        self.ours, self.mega = socket.socketpair()
        self.mega.settimeout(2)
        self.fd = self.ours.fileno()
        self.pending = b""

    def line(self) -> str:
        while b"\n" not in self.pending:
            chunk = self.mega.recv(64)
            if not chunk:
                raise AssertionError("closed")
            self.pending += chunk
        text, self.pending = self.pending.split(b"\n", 1)
        return text.decode()

    def nothing(self, wait: float = 0.2) -> bool:
        self.mega.settimeout(wait)
        try:
            self.mega.recv(64)
            return False
        except socket.timeout:
            return True
        finally:
            self.mega.settimeout(2)

    def close(self) -> None:
        self.ours.close()
        self.mega.close()


class ParseReadyTests(unittest.TestCase):
    def test_firmware_names_and_versions(self) -> None:
        self.assertEqual(mf.parse_ready("READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31"), ("kitt_mega", 1))
        self.assertEqual(mf.parse_ready("READY mega_io B1 pin 24 power 33 32 31"), ("mega_io", None))
        self.assertEqual(mf.parse_ready("READY rfid_reader_mega"), ("rfid_reader_mega", None))
        self.assertIsNone(mf.parse_ready("OCC B1 CLEAR"))


HELLO = "READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31"


class LampRelayTests(unittest.TestCase):
    """The relay after the Mega has said what it runs (a READY line for this port opening)."""

    def setUp(self) -> None:
        self.mega = MegaEnd()
        self.tap = RecordingTap()
        self.clock = FakeClock()
        self.relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30)
        self.relay.port_open(self.mega.fd)
        self.relay.mega_line(HELLO)

    def tearDown(self) -> None:
        self.relay.port_closed()
        self.mega.close()

    def test_lamp_letters_are_written_and_nothing_else(self) -> None:
        self.assertTrue(self.relay.letter("G"))
        self.assertEqual(self.mega.line(), "G")
        for junk in ("X", "", "GG", "?", "<1>", "g", "\x00"):
            self.assertFalse(self.relay.letter(junk), junk)
        self.assertTrue(self.mega.nothing())

    def test_each_heartbeat_is_written_but_tapped_once(self) -> None:
        for _ in range(3):
            self.relay.letter("G")
        self.assertEqual([self.mega.line() for _ in range(3)], ["G", "G", "G"])
        self.assertEqual([e for e in self.tap.events if e[0] == "tx"], [("tx", "G", "track-power lamp")])
        self.assertTrue(self.relay.mega_line("OK green"))
        self.assertFalse(self.relay.mega_line("OK green"))   # the reply to a heartbeat: shown once
        self.assertTrue(self.relay.mega_line("OK red"))
        self.assertTrue(self.relay.mega_line("TAG 0A1B2C3D4E"))

    def test_a_mega_restart_gets_the_current_letter_again(self) -> None:
        self.relay.letter("B")
        self.assertEqual(self.mega.line(), "B")
        self.assertTrue(self.relay.mega_line(HELLO))
        self.assertEqual(self.mega.line(), "B")
        self.assertEqual(self.relay.firmware, ("kitt_mega", 1))

    def test_a_stale_letter_is_not_sent_after_a_restart(self) -> None:
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")
        self.clock.now += mf.FRESH_S + 1      # the client stopped sending: the Mega's watchdog showed unknown
        self.relay.mega_line("READY kitt_mega 1")
        self.assertTrue(self.mega.nothing())

    def test_the_client_going_shows_unknown(self) -> None:
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")
        self.relay.client_gone()
        self.assertEqual(self.mega.line(), "F")
        self.relay.client_gone()                # no client: nothing more
        self.assertTrue(self.mega.nothing())

    def test_a_bare_err_is_only_hidden_as_the_answer_to_a_question(self) -> None:
        self.assertTrue(self.relay.mega_line("ERR"))            # nothing asked: passed on as it is
        self.assertTrue(self.relay.mega_line("ERR checksum"))   # an RFID reader error is always shown

    def test_firmware_without_a_lamp_gets_no_letters(self) -> None:
        self.relay.mega_line("READY rfid_reader_mega")
        self.relay.letter("G")
        self.relay.letter("G")
        self.assertTrue(self.mega.nothing())
        refused = [e for e in self.tap.events if e[0] == "refused"]
        self.assertEqual(len(refused), 1)
        self.assertIn("rfid_reader_mega", refused[0][2])

    def test_older_lamp_firmware_still_gets_letters(self) -> None:
        self.relay.mega_line("READY mega_io B1 pin 24 power 33 32 31")
        self.relay.letter("R")
        self.assertEqual(self.mega.line(), "R")

    def test_no_port_no_write_and_no_error(self) -> None:
        self.relay.port_closed()
        self.relay.letter("G")
        self.relay.client_gone()
        self.assertTrue(self.mega.nothing())

    def test_letters_wait_for_the_ready_line_after_the_port_opens(self) -> None:
        """A byte during the bootloader's wait after a reset can keep the sketch from starting, so nothing is
        written until the Mega says what it runs; then the newest letter goes out at once."""
        mega = MegaEnd()
        tap = RecordingTap()
        relay = mf.LampRelay(tap, clock=self.clock, hello_wait_s=30)
        try:
            relay.port_open(mega.fd)
            self.assertTrue(relay.letter("G"))
            relay.letter("B")
            self.assertTrue(mega.nothing())
            held = [e for e in tap.events if e[0] == "refused"]
            self.assertEqual(len(held), 1)                    # said once, not for every heartbeat
            self.assertIn("READY", held[0][2])
            relay.mega_line(HELLO)
            self.assertEqual(mega.line(), "B")
        finally:
            relay.port_closed()
            mega.close()

    def test_a_reopened_port_holds_letters_again(self) -> None:
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")
        self.relay.port_closed()
        self.relay.port_open(self.mega.fd)    # a USB glitch, or the port back after an upload
        self.relay.letter("G")
        self.assertTrue(self.mega.nothing())

    def test_an_older_sketch_answering_the_question_is_not_a_reader_error(self) -> None:
        mega = MegaEnd()
        relay = mf.LampRelay(self.tap, hello_wait_s=0.05)
        try:
            relay.port_open(mega.fd)
            self.assertEqual(mega.line(), "?")
            self.assertFalse(relay.mega_line("ERR"))         # mega_io's reply to "?"
            self.assertTrue(relay.mega_line("ERR checksum"))
        finally:
            relay.port_closed()
            mega.close()

    def test_the_firmware_is_asked_for_when_no_ready_line_came(self) -> None:
        relay = mf.LampRelay(self.tap, hello_wait_s=0.05)
        try:
            relay.port_open(self.mega.fd)
            self.assertEqual(self.mega.line(), mf.HELLO_QUERY)
            # The byte reaches the port inside the relay's lock and the tap event is emitted just after it,
            # on the timer's thread: wait for the event rather than reading it at once.
            self.assertTrue(wait_for(lambda: ("tx", "?", "ask which firmware runs") in self.tap.events))
        finally:
            relay.port_closed()

    def test_an_old_hello_timer_does_not_fire_into_a_reopened_port(self) -> None:
        """The reopened port gets the same fd number; the first opening's timer must not ask on it."""
        mega = MegaEnd()
        relay = mf.LampRelay(self.tap, hello_wait_s=0.3)
        try:
            relay.port_open(mega.fd)
            time.sleep(0.1)
            relay.port_closed()                  # the link drops about 0.1 s after opening
            relay.port_open(mega.fd)             # reopened: same fd; the old timer would fire 0.2 s from now
            self.assertTrue(mega.nothing(0.25))  # nothing before this opening's own 0.3 s
            self.assertEqual(mega.line(), "?")   # this opening's own question, once
            self.assertTrue(mega.nothing(0.3))
        finally:
            relay.port_closed()
            mega.close()

    def test_closing_the_port_cancels_the_question(self) -> None:
        mega = MegaEnd()
        relay = mf.LampRelay(self.tap, hello_wait_s=0.05)
        try:
            relay.port_open(mega.fd)
            relay.port_closed()
            self.assertTrue(mega.nothing(0.2))
        finally:
            mega.close()

    def test_the_firmware_is_not_asked_for_after_a_ready_line(self) -> None:
        relay = mf.LampRelay(self.tap, hello_wait_s=0.1)
        try:
            relay.port_open(self.mega.fd)
            relay.mega_line("READY kitt_mega 1")
            self.assertTrue(self.mega.nothing(0.3))
        finally:
            relay.port_closed()


class SilentMegaTests(unittest.TestCase):
    """A Mega reset while lamp letters flow stays in its bootloader (bench, 2026-12-12). kitt_mega reports every
    second, so silence is noticed, letters are held and the Mega is reset with nothing else on the line."""

    def setUp(self) -> None:
        self.mega = MegaEnd()
        self.tap = RecordingTap()
        self.clock = FakeClock()
        self.pulses = []
        self.relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30, pulse_fn=self.pulses.append)
        self.relay.port_open(self.mega.fd)
        self.relay.mega_line(HELLO)

    def tearDown(self) -> None:
        self.relay.port_closed()
        self.mega.close()

    def downs(self):
        return [e for e in self.tap.events if e[0] == "linkdown"]

    def test_a_reporting_mega_is_not_reset(self) -> None:
        for _ in range(10):
            self.clock.now += 1.0
            self.relay.mega_line("OCC B1 CLEAR")
            self.relay.tick()
        self.assertEqual(self.pulses, [])

    def test_silence_holds_letters_and_resets_the_mega(self) -> None:
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")
        self.clock.now += mf.SILENT_S - 0.1
        self.relay.tick()
        self.assertEqual(self.pulses, [])
        self.clock.now += 0.2
        self.relay.tick()
        self.assertEqual(self.pulses, [self.mega.fd])
        self.assertIn("resetting it (DTR)", self.downs()[0][2])
        self.relay.letter("G")                      # the lap's heartbeat
        self.assertTrue(self.mega.nothing())        # held while the Mega restarts
        self.relay.mega_line(HELLO)
        self.assertEqual(self.mega.line(), "G")     # the sketch is back: the letter goes out

    def test_resets_are_spaced_and_limited(self) -> None:
        for _ in range(mf.RESET_TRIES + 2):
            self.clock.now += mf.RESET_RETRY_S + mf.SILENT_S
            self.relay.tick()
            self.relay.tick()
        self.assertEqual(len(self.pulses), mf.RESET_TRIES)
        self.assertIn("did not keep running", self.downs()[-1][2])
        self.assertIn("RESET button", self.downs()[-1][2])
        self.assertEqual(len(self.downs()), mf.RESET_TRIES + 1)   # the give-up note is said once

    def test_a_ready_line_starts_the_count_again(self) -> None:
        self.clock.now += mf.SILENT_S + 1
        self.relay.tick()
        self.relay.mega_line(HELLO)
        self.clock.now += mf.SILENT_S + 1
        self.relay.tick()
        self.assertEqual(len(self.pulses), 2)

    def test_ready_then_silence_ends_at_the_bound(self) -> None:
        """A Mega that restarts and goes quiet again is not reset forever."""
        for _ in range(6):
            self.clock.now += mf.SILENT_S + 0.5
            self.relay.tick()
            self.clock.now += 1.0
            self.relay.mega_line(HELLO)
        self.assertEqual(len(self.pulses), mf.RESET_TRIES)
        give_up = [e for e in self.downs() if "did not keep running" in e[2]]
        self.assertEqual(len(give_up), 6 - mf.RESET_TRIES)   # each fresh silence after a READY is said once

    def give_up_after_ready_then_silence(self) -> None:
        """READY, then silence, RESET_TRIES times (each one reset), then a silence that gives up."""
        for _ in range(mf.RESET_TRIES):
            self.clock.now += mf.SILENT_S + 0.5
            self.relay.tick()
            self.clock.now += 1.0
            self.relay.mega_line(HELLO)
        self.clock.now += mf.SILENT_S + 0.5
        self.relay.tick()
        self.assertEqual(len(self.pulses), mf.RESET_TRIES)
        self.assertTrue(any("did not keep running" in e[2] for e in self.downs()))

    def test_after_giving_up_a_talking_mega_is_still_asked(self) -> None:
        """A Mega that talks again without a READY after a give-up is asked "?", and the lamp letters are
        released once it answers."""
        self.give_up_after_ready_then_silence()
        for _ in range(int(mf.HELLO_AFTER_RESET_S) + 2):      # OCC flows, but no READY
            self.clock.now += 1.0
            self.relay.mega_line("OCC B1 CLEAR")
            self.relay.tick()
        self.assertEqual(self.mega.line(), "?")
        self.relay.mega_line(HELLO)
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")
        self.assertEqual(len(self.pulses), mf.RESET_TRIES)

    def test_after_giving_up_a_new_silence_after_ready_is_said_again(self) -> None:
        """A manual RESET after a give-up: READY, then silence within STABLE_S gives a new LINK DOWN note,
        once."""
        self.give_up_after_ready_then_silence()
        before = len([e for e in self.downs() if "did not keep running" in e[2]])
        self.clock.now += 1.0
        self.relay.mega_line(HELLO)                  # the owner pressed RESET
        self.clock.now += mf.SILENT_S + 0.5          # and it went quiet again within STABLE_S
        self.relay.tick()
        self.relay.tick()
        after = len([e for e in self.downs() if "did not keep running" in e[2]])
        self.assertEqual(after, before + 1)
        self.assertEqual(len(self.pulses), mf.RESET_TRIES)   # still no more resets inside the bound

    def test_each_quiet_spell_is_said_once(self) -> None:
        for _ in range(2):
            self.clock.now += mf.HOLD_S + 0.1
            self.relay.tick()
            self.relay.letter("G")
            self.relay.letter("G")
            self.relay.mega_line("OCC B1 CLEAR")     # the quiet spell ends
        quiet = [e for e in self.tap.events if e[0] == "refused" and "quiet" in e[2]]
        self.assertEqual(len(quiet), 2)

    def test_letters_are_held_before_the_reset_while_the_mega_is_quiet(self) -> None:
        """At HOLD_S without a line no lamp letter is sent, so none is in flight when DTR drops."""
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")
        self.clock.now += mf.HOLD_S + 0.1
        self.relay.tick()
        self.assertEqual(self.pulses, [])            # not reset yet
        self.relay.letter("G")
        self.assertTrue(self.mega.nothing())         # but held
        self.relay.mega_line("OCC B1 CLEAR")         # it was only slow
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")

    def test_resets_older_than_the_window_stop_counting(self) -> None:
        for _ in range(mf.RESET_TRIES):
            self.clock.now += mf.SILENT_S + 0.5
            self.relay.tick()
            self.relay.mega_line(HELLO)
        for _ in range(int(mf.RESET_WINDOW_S) + 2):  # reporting every second for over a minute
            self.clock.now += 1.0
            self.relay.mega_line("OCC B1 CLEAR")
            self.relay.tick()
        self.clock.now += mf.SILENT_S + 0.5
        self.relay.tick()
        self.assertEqual(len(self.pulses), mf.RESET_TRIES + 1)

    def test_a_mega_that_hangs_12_s_after_each_start_is_bounded(self) -> None:
        """Stable reporting (READY + 10 s) must not wipe the window: at most 3 resets in any 60 s, then the
        give-up note."""
        pulse_times = []
        relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30,
                             pulse_fn=lambda fd: pulse_times.append(self.clock.now))
        relay.port_open(self.mega.fd)
        relay.mega_line(HELLO)
        end = self.clock.now + 300
        while self.clock.now < end:
            for _ in range(12):                      # reports for 12 s, then hangs
                self.clock.now += 1.0
                relay.mega_line("OCC B1 CLEAR")
                relay.tick()
            for _ in range(8):                       # silent; reset (if allowed) brings READY back
                self.clock.now += 0.5
                if relay.tick():
                    self.clock.now += 1.0
                    relay.mega_line(HELLO)
                    break
        relay.port_closed()
        for t in pulse_times:
            self.assertLessEqual(len([u for u in pulse_times if t <= u < t + mf.RESET_WINDOW_S]), mf.RESET_TRIES)
        self.assertGreater(len(pulse_times), 0)
        self.assertTrue(any("did not keep running" in e[2] for e in self.downs()))

    def test_a_mega_talking_without_ready_after_a_reset_is_asked_not_reset(self) -> None:
        """The READY can be lost glued to a half line; a Mega sending well-formed lines is running."""
        self.clock.now += mf.SILENT_S + 0.5
        self.assertTrue(self.relay.tick())
        self.assertEqual(len(self.pulses), 1)
        for _ in range(int(mf.RESET_RETRY_S) * 3):
            self.clock.now += 1.0
            self.relay.mega_line("OCC B1 CLEAR")
            self.assertFalse(self.relay.tick())
        self.assertEqual(len(self.pulses), 1)          # never reset again while it talks
        asked = [self.mega.line() for _ in range(3)]  # asked once per RESET_RETRY_S while no READY comes
        self.assertEqual(asked, ["?", "?", "?"])
        self.relay.mega_line(HELLO)
        self.relay.letter("G")
        self.assertEqual(self.mega.line(), "G")

    def test_a_waiting_line_is_read_before_silence_is_judged(self) -> None:
        """A slow reader must not reset a healthy Mega whose lines are waiting in the buffer."""
        self.clock.now += mf.SILENT_S + 5            # the reader was held up; the Mega kept printing
        read_fd, write_fd = os.pipe()
        stop = threading.Event()
        os.write(write_fd, b"OCC B1 CLEAR\n")
        reader = threading.Thread(target=mf.read_lines,
                                  args=(read_fd, stop, self.relay.mega_line, self.relay.tick), daemon=True)
        reader.start()
        try:
            time.sleep(0.3)
        finally:
            stop.set()
            reader.join(3)
            os.close(read_fd)
            os.close(write_fd)
        self.assertEqual(self.pulses, [])

    def test_a_reset_drops_the_half_read_line(self) -> None:
        read_fd, write_fd = os.pipe()
        stop, got, ticks = threading.Event(), [], []

        def tick():
            ticks.append(1)
            return len(ticks) == 1                    # the first tick "reset the Mega"

        os.write(write_fd, b"OCC B1 CL")             # cut off by the reset
        reader = threading.Thread(target=mf.read_lines, args=(read_fd, stop, got.append, tick), daemon=True)
        reader.start()
        try:
            self.assertTrue(wait_for(lambda: len(ticks) >= 1))
            os.write(write_fd, b"READY kitt_mega 1\n")
            self.assertTrue(wait_for(lambda: len(got) == 1))
        finally:
            stop.set()
            reader.join(3)
            os.close(read_fd)
            os.close(write_fd)
        self.assertEqual(got, ["READY kitt_mega 1"])

    def test_a_sketch_that_does_not_report_every_second_is_left_alone(self) -> None:
        self.relay.mega_line("READY rfid_reader_mega")
        self.clock.now += 60
        self.relay.tick()
        self.assertEqual(self.pulses, [])

    def test_before_any_ready_line_nothing_is_reset(self) -> None:
        relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30, pulse_fn=self.pulses.append)
        relay.port_open(self.mega.fd)
        self.clock.now += 60
        relay.tick()
        relay.port_closed()
        self.assertEqual(self.pulses, [])

    def test_a_failing_pulse_does_not_stop_the_feed(self) -> None:
        def broken(fd):
            raise OSError("port gone")

        relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30, pulse_fn=broken)
        relay.port_open(self.mega.fd)
        relay.mega_line(HELLO)
        self.clock.now += mf.SILENT_S + 1
        relay.tick()                                # must not raise
        relay.port_closed()

    def test_the_pulse_flushes_then_drops_and_raises_dtr(self) -> None:
        calls = []
        with mock.patch.object(mf.termios, "tcflush", lambda fd, q: calls.append(("flush", q))), \
                mock.patch.object(mf.fcntl, "ioctl", lambda fd, req, arg: calls.append(("ioctl", req))), \
                mock.patch.object(mf.time, "sleep", lambda s: calls.append(("sleep", s))):
            mf.pulse_dtr(7)
        self.assertEqual(calls, [("flush", mf.termios.TCIOFLUSH), ("ioctl", mf.termios.TIOCMBIC),
                                 ("sleep", mf.DTR_LOW_S), ("ioctl", mf.termios.TIOCMBIS)])

    def test_the_reader_ticks_while_the_line_is_quiet(self) -> None:
        read_fd, write_fd = os.pipe()
        stop, ticks = threading.Event(), []
        reader = threading.Thread(target=mf.read_lines, args=(read_fd, stop, lambda line: None, lambda: ticks.append(1)),
                                  daemon=True)
        reader.start()
        try:
            self.assertTrue(wait_for(lambda: len(ticks) >= 2, timeout=3))
        finally:
            stop.set()
            reader.join(3)
            os.close(read_fd)
            os.close(write_fd)


HELLO_2 = "READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5"


class StubBarSource:
    """Stands in for pi_temp_bar.BarSource: hands out the letters given, records what it was asked."""

    def __init__(self, letters="g", problem="", temp_c=61.5) -> None:
        self.letters = list(letters)
        self.problem = problem
        self.temp_c = temp_c
        self.asked = []

    def next_letter(self, bar_pins):
        self.asked.append(bar_pins)
        if bar_pins is None:
            return None
        return self.letters.pop(0) if len(self.letters) > 1 else self.letters[0]


class BarFeedTests(unittest.TestCase):
    """The Pi temperature bar's letters (kitt_mega 2), sent by mega_feed under the lamp letters' holds."""

    def setUp(self) -> None:
        self.mega = MegaEnd()
        self.tap = RecordingTap()
        self.clock = FakeClock()
        self.pulses = []
        self.source = StubBarSource("g")
        self.relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30, pulse_fn=self.pulses.append,
                                  feeds=[mf.BarFeed(self.source)])
        self.relay.port_open(self.mega.fd)

    def tearDown(self) -> None:
        self.relay.port_closed()
        self.mega.close()

    def test_nothing_before_ready(self) -> None:
        self.relay.mega_line("OCC B1 CLEAR")
        self.assertTrue(self.mega.nothing())
        self.assertEqual(self.source.asked, [])

    def test_a_bar_letter_follows_a_line_at_most_once_a_second(self) -> None:
        self.relay.mega_line(HELLO_2)
        self.assertEqual(self.mega.line(), "g")              # right after the READY line
        self.assertEqual(self.source.asked, [tuple(range(12))])
        self.clock.now += 0.5
        self.relay.mega_line("OCC B1 CLEAR")
        self.assertTrue(self.mega.nothing())                  # too soon
        self.clock.now += 0.6
        self.relay.mega_line("OCC B1 CLEAR")
        self.assertEqual(self.mega.line(), "g")

    def test_no_bar_letters_to_firmware_without_a_bar(self) -> None:
        self.relay.mega_line(HELLO)                            # kitt_mega 1
        self.clock.now += 2
        self.relay.mega_line("OCC B1 CLEAR")
        self.assertTrue(self.mega.nothing())
        self.relay.mega_line("READY rfid_reader_mega")
        self.relay.mega_line("TAG 0A1B2C3D4E")
        self.assertTrue(self.mega.nothing())

    def test_bar_letters_are_held_while_the_mega_is_quiet_or_being_reset(self) -> None:
        self.relay.mega_line(HELLO_2)
        self.assertEqual(self.mega.line(), "g")
        self.clock.now += mf.SILENT_S + 0.5
        self.assertTrue(self.relay.tick())                    # a silent Mega is reset
        self.relay._run_feeds()                               # nothing may follow the reset
        self.relay.mega_line("x")                             # a stray half line after the reset
        self.assertTrue(self.mega.nothing())
        self.relay.mega_line(HELLO_2)                         # back: the bar letter goes out again
        self.assertEqual(self.mega.line(), "g")

    def test_the_monitor_sees_each_change_once_with_the_reason(self) -> None:
        self.source.letters = ["g", "g", "z"]
        self.relay.mega_line(HELLO_2)
        self.clock.now += 1.1
        self.relay.mega_line("OCC B1 CLEAR")
        self.source.problem = "can't read the Pi's temperature"
        self.clock.now += 1.1
        self.relay.mega_line("OCC B1 CLEAR")
        sent = [e for e in self.tap.events if e[0] == "tx"]
        self.assertEqual([e[1] for e in sent], ["g", "z"])
        self.assertIn("61.5", sent[0][2])
        self.assertIn("can't read", sent[1][2])

    def test_a_moving_temperature_alone_is_not_shown_every_second(self) -> None:
        self.relay.mega_line(HELLO_2)
        for temp in (61.6, 61.9, 62.3):
            self.source.temp_c = temp
            self.clock.now += 1.1
            self.relay.mega_line("OCC B1 CLEAR")
            self.assertEqual(self.mega.line(), "g")   # still sent every second
        self.assertEqual(self.mega.line(), "g")
        self.assertEqual(len([e for e in self.tap.events if e[0] == "tx"]), 1)

    def test_a_failing_source_sends_nothing_and_does_not_stop_the_feed(self) -> None:
        class Broken:
            problem = ""

            def next_letter(self, pins):
                raise RuntimeError("sensor gone")

        relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30, feeds=[mf.BarFeed(Broken())])
        relay.port_open(self.mega.fd)
        self.assertTrue(relay.mega_line(HELLO_2))
        relay.port_closed()
        self.assertTrue(self.mega.nothing())

    def test_lamp_and_bar_replies_are_each_shown_once(self) -> None:
        self.relay.mega_line(HELLO_2)
        shown = [self.relay.mega_line(line) for line in ("OK green", "OK bar 6", "OK green", "OK bar 6",
                                                          "OK bar 7", "OK green")]
        self.assertEqual(shown, [True, True, False, False, True, False])

    def test_ok_kind(self) -> None:
        self.assertEqual(mf.ok_kind("OK bar 6 blink"), "bar")
        self.assertEqual(mf.ok_kind("OK bar unknown"), "bar")
        self.assertEqual(mf.ok_kind("OK green"), "lamp")
        self.assertEqual(mf.ok_kind("OK lights 103333333333"), "lights")


HELLO_LIGHTS = (HELLO_2 + " lights " + ",".join(f"0x46:{ch}" for ch in range(12))
                + " pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15 lights_oe 4")


class StubLightsSource:
    def __init__(self, line="L103333333333\n", problem="") -> None:
        self.line = line
        self.problem = problem
        self.asked = []

    def next_command(self, caps):
        self.asked.append(caps)
        return None if caps is None else self.line


class LightsFeedTests(unittest.TestCase):
    """The block occupancy lights' line (kitt_mega 2), sent like the bar's letters."""

    def setUp(self) -> None:
        self.mega = MegaEnd()
        self.tap = RecordingTap()
        self.clock = FakeClock()
        self.source = StubLightsSource()
        self.relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30, pulse_fn=lambda fd: None,
                                  feeds=[mf.LightsFeed(self.source)])
        self.relay.port_open(self.mega.fd)

    def tearDown(self) -> None:
        self.relay.port_closed()
        self.mega.close()

    def test_the_line_goes_out_whole_with_one_line_end(self) -> None:
        self.relay.mega_line(HELLO_LIGHTS)
        self.assertEqual(self.mega.line(), "L103333333333")
        self.assertTrue(self.mega.nothing())             # no second, empty line
        self.assertEqual(self.source.asked, [tuple(f"0x46:{ch}" for ch in range(12))])

    def test_nothing_to_firmware_without_block_lights(self) -> None:
        self.relay.mega_line(HELLO_2)
        self.clock.now += 2
        self.relay.mega_line("OCC B1 CLEAR")
        self.assertTrue(self.mega.nothing())

    def test_a_malformed_command_is_never_sent(self) -> None:
        for bad in ("X103333333333", "L1034", "L10333333333a", "", "L\nG"):
            self.source.line = bad
            self.clock.now += 1.1
            self.relay.mega_line(HELLO_LIGHTS)
            self.assertTrue(self.mega.nothing(), bad)

    def test_bar_and_lights_share_the_feed_hook(self) -> None:
        bar = StubBarSource("g")
        relay = mf.LampRelay(self.tap, clock=self.clock, hello_wait_s=30,
                             feeds=[mf.BarFeed(bar), mf.LightsFeed(StubLightsSource())])
        mega = MegaEnd()
        try:
            relay.port_open(mega.fd)
            relay.mega_line(HELLO_LIGHTS)
            self.assertEqual([mega.line(), mega.line()], ["g", "L103333333333"])
        finally:
            relay.port_closed()
            mega.close()

    def test_lights_replies_are_shown_once_and_board_lines_always(self) -> None:
        self.relay.mega_line(HELLO_LIGHTS)
        shown = [self.relay.mega_line(line) for line in ("OK lights 103333333333", "OK lights 103333333333",
                                                          "OK lights i2c 0x46", "OK lights i2c 0x46")]
        self.assertEqual(shown, [True, False, True, True])


class FirmwareCheckAgreementTests(unittest.TestCase):
    def test_the_reset_note_carries_kitt_links_marker(self) -> None:
        """KITT LINK's firmware check (link_firmware) waits for READY after a note with this marker."""
        from services.pi_services import link_firmware as lfw
        mega, tap, clock = MegaEnd(), RecordingTap(), FakeClock()
        relay = mf.LampRelay(tap, clock=clock, hello_wait_s=30, pulse_fn=lambda fd: None)
        try:
            relay.port_open(mega.fd)
            relay.mega_line(HELLO)
            clock.now += mf.SILENT_S + 0.5
            self.assertTrue(relay.tick())
        finally:
            relay.port_closed()
            mega.close()
        notes = [e[2] for e in tap.events if e[0] == "linkdown"]
        self.assertTrue(notes and lfw.RESET_NOTE_MARK in notes[0])
        self.assertEqual(lfw.HELLO_QUERY, mf.HELLO_QUERY)


class RecordingRelay:
    def __init__(self) -> None:
        self.letters = []
        self.gone = 0

    def letter(self, text: str) -> bool:
        self.letters.append(text)
        return True

    def client_gone(self) -> None:
        self.gone += 1


class MainTests(unittest.TestCase):
    def setUp(self) -> None:
        # main() installs its own SIGINT/SIGTERM handlers: put the test process's back afterwards.
        saved = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
        self.addCleanup(lambda: [signal.signal(sig, handler) for sig, handler in saved.items()])

    def test_a_lamp_socket_that_cannot_be_served_leaves_the_sensors_running(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            blocker = os.path.join(folder, "lamp.sock")
            pathlib.Path(blocker).write_text("not a socket")
            calls = []

            def fake_run(path, baud, tap, stop, relay=None):
                calls.append(relay)

            original = mf.run
            mf.run = fake_run
            try:
                code = mf.main(["--port", "/dev/fake", "--socket", os.path.join(folder, "tap.sock"),
                                "--lamp-socket", blocker, "--duration", "0.01"])
            finally:
                mf.run = original
        self.assertEqual(code, 0)
        self.assertEqual(calls, [None])           # the feed still runs, read-only


class LampServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "lamp.sock")
        self.relay = RecordingRelay()
        self.server = mf.LampServer(self.path, self.relay)

    def tearDown(self) -> None:
        self.server.close()
        self.dir.cleanup()

    def test_a_lap_lamp_reaches_the_relay_and_leaving_shows_unknown(self) -> None:
        self.server.start()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        lamp = pl.FeedLamp(self.path, heartbeat_s=30)
        lamp.open()
        self.assertTrue(wait_for(lambda: self.relay.letters[-1:] == ["F"]))
        lamp.show("G")
        self.assertTrue(wait_for(lambda: self.relay.letters[-1:] == ["G"]))
        lamp.close()
        self.assertTrue(wait_for(lambda: self.relay.gone == 1))
        self.assertEqual(self.relay.letters[-1], "F")
        self.assertTrue(set(self.relay.letters) <= set(pl.LAMP_LETTERS))

    def test_a_second_client_is_turned_away(self) -> None:
        self.server.start()
        first = pl.connect_feed(self.path)
        first.sendall(b"G\n")
        self.assertTrue(wait_for(lambda: self.relay.letters == ["G"]))
        second = pl.connect_feed(self.path)
        try:
            self.assertEqual(second.recv(16), b"BUSY\n")
            self.assertEqual(second.recv(16), b"")
        finally:
            second.close()
            first.close()
        self.assertTrue(wait_for(lambda: self.relay.gone == 1))

    def test_a_client_that_sends_a_long_line_is_dropped(self) -> None:
        self.server.start()
        client = pl.connect_feed(self.path)
        try:
            client.sendall(b"x" * (mf.CLIENT_MAX_BYTES + 10))
            self.assertTrue(wait_for(lambda: self.relay.gone == 1))
        finally:
            client.close()

    def test_a_stale_socket_is_replaced_and_a_live_one_is_not(self) -> None:
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(self.path)
        stale.close()                           # the file stays, nobody listens
        self.server.start()
        other = mf.LampServer(self.path, RecordingRelay())
        with self.assertRaises(OSError):
            other.start()                       # a second mega_feed must not steal the lamp

    def test_a_file_that_is_not_a_socket_is_left_alone(self) -> None:
        pathlib.Path(self.path).write_text("keep me")
        with self.assertRaises(OSError):
            self.server.start()
        self.assertEqual(pathlib.Path(self.path).read_text(), "keep me")
        os.unlink(self.path)


class RunWithLampTests(unittest.TestCase):
    def test_letters_go_out_on_the_port_the_feed_reads(self) -> None:
        mega = MegaEnd()
        tap, stop = RecordingTap(), threading.Event()
        relay = mf.LampRelay(tap, hello_wait_s=30)

        def open_fn(path: str, baud: int) -> int:
            return os.dup(mega.fd)

        runner = threading.Thread(target=mf.run, args=("/dev/fake", 115200, tap, stop, open_fn, 0.01, relay),
                                  daemon=True)
        runner.start()
        try:
            self.assertTrue(wait_for(lambda: any(e[0] == "open" for e in tap.events)))
            relay.letter("G")
            self.assertTrue(mega.nothing())       # held: the Mega has not said what it runs
            mega.mega.sendall(b"READY kitt_mega 1 occ B1:24\r\nOK green\r\nOCC B1 CLEAR\r\n")
            self.assertTrue(wait_for(lambda: ("rx", "OCC B1 CLEAR", "") in tap.events))
            self.assertEqual(mega.line(), "G")    # sent once the READY line was read
            relay.letter("R")
            self.assertEqual(mega.line(), "R")
            self.assertIn(("rx", "READY kitt_mega 1 occ B1:24", ""), tap.events)
        finally:
            stop.set()
            runner.join(3)
            mega.close()


if __name__ == "__main__":
    unittest.main()
