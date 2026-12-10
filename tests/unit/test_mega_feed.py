"""The Mega feed (mega_feed.py): lines are read whole, tapped, and the port is reopened after a failure.

Pipes stand in for the serial port. No hardware.
"""

import os
import threading
import unittest

from services.pi_services import mega_feed as mf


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


if __name__ == "__main__":
    unittest.main()
