"""Tests for the "beer being ordered" signal (services/pi_services/beer_signal.py).

The beer queue is a temporary file; nothing in services/data is read or written, and no device is opened.
"""

import json
import pathlib
import tempfile
import unittest

from services.pi_services import beer_signal as bs
from services.pi_services import epicac as ep
from tests.unit import test_epicac as te
from tests.unit import test_link_monitor as tlm


def order(oid, state="queued", attention=""):
    return {"id": oid, "name": "Test", "ordered": 1, "seq": oid, "state": state, "attention": attention}


class SignalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir))
        self.watcher = bs.Watcher(self.dir)

    def write(self, *orders) -> None:
        (self.dir / "beer_queue.json").write_text(json.dumps({"orders": {str(o["id"]): o for o in orders}}))

    def test_states_in_order_of_precedence(self) -> None:
        self.assertEqual(self.watcher.poll(0.0).state, bs.IDLE)          # no file yet: no orders
        for orders, state, oid in (([order(1, "delivered")], bs.IDLE, None),
                                   ([order(1), order(2)], bs.QUEUED, 1),
                                   ([order(1), order(2, "dispensing")], bs.DELIVERING, 2),
                                   ([order(1, "released mid-order", attention="look"), order(2, "in progress")],
                                    bs.ATTENTION, 1)):
            self.write(*orders)
            signal = bs.Watcher(self.dir).poll(0.0)
            self.assertEqual((signal.state, signal.order_id), (state, oid))

    def test_damaged_queue_is_unknown_never_a_guess(self) -> None:
        (self.dir / "beer_queue.json").write_text("{not json")
        signal = self.watcher.poll(0.0)
        self.assertEqual((signal.state, signal.letter), (bs.UNKNOWN, "u"))
        self.assertEqual(bs.row_brightness(signal, 1.0, 4), [0.0] * 4)

    def test_wrongly_typed_fields_are_unknown_not_a_crash(self) -> None:
        for raw in ({"orders": {"1": {**order(1), "attention": 5, "seq": "x"}}},   # seq a string
                    {"orders": {"1": order(1), "2": {**order(2), "seq": "x"}}},    # TypeError in load()
                    {"orders": ["not", "a", "table"]},
                    {"orders": {"1": "not a table"}},
                    {"orders": {"x": order(1)}},                                   # id not a number
                    [1, 2, 3]):
            (self.dir / "beer_queue.json").write_text(json.dumps(raw))
            signal = bs.Watcher(self.dir).poll(0.0)
            self.assertEqual(signal.state, bs.UNKNOWN, raw)
            self.assertIn("unreadable", signal.why)

    def test_a_new_order_is_announced_for_three_seconds(self) -> None:
        self.write(order(1))
        self.assertFalse(self.watcher.poll(0.0).new)                    # already there at start: not new
        self.write(order(1), order(2))
        signal = self.watcher.poll(10.0)
        self.assertEqual((signal.new, signal.letter, signal.order_id), (True, "n", 2))
        self.assertTrue(self.watcher.poll(12.9).new)
        later = self.watcher.poll(13.1)
        self.assertEqual((later.new, later.letter), (False, "q"))

    def test_the_watcher_never_writes(self) -> None:
        self.write(order(1))
        before = sorted(p.name for p in self.dir.iterdir()), (self.dir / "beer_queue.json").read_text()
        for t in range(5):
            self.watcher.poll(float(t))
        self.assertEqual((sorted(p.name for p in self.dir.iterdir()), (self.dir / "beer_queue.json").read_text()),
                         before)


class LightTests(unittest.TestCase):
    def test_breathing(self) -> None:
        queued, delivering = bs.Signal(bs.QUEUED), bs.Signal(bs.DELIVERING)
        self.assertAlmostEqual(bs.row_brightness(queued, 0.0, 3)[0], bs.FLOOR)
        self.assertAlmostEqual(bs.row_brightness(queued, 2.5, 3)[0], 1.0)       # top of a 5 s breath
        self.assertAlmostEqual(bs.row_brightness(delivering, 1.0, 3)[0], 1.0)   # top of a 2 s breath
        self.assertEqual(len(set(bs.row_brightness(queued, 1.0, 5))), 1)        # the row breathes together
        self.assertEqual(bs.row_brightness(bs.Signal(bs.IDLE), 1.0, 3), [0.0] * 3)

    def test_new_order_sweep_or_pulses(self) -> None:
        new = bs.Signal(bs.QUEUED, new=True)
        sweep = bs.row_brightness(new, 0.25, 8)                # the bright spot is halfway along
        self.assertEqual(max(range(8), key=sweep.__getitem__), 4)
        pulses = [bs.row_brightness(new, t / 100, 2, whole_row=True)[0] for t in range(100)]
        rises = sum(1 for a, b in zip(pulses, pulses[1:]) if b > a)
        self.assertEqual(rises, 2)                              # pulses at 1/6 and 2/6 s, plus one at 0

    def test_attention_pulses(self) -> None:
        sig = bs.Signal(bs.ATTENTION)
        self.assertEqual([bs.row_brightness(sig, t, 1)[0] for t in (0.1, 0.2, 0.35, 1.0)], [1.0, 0.0, 1.0, 0.0])


class EpicacBeerRowTests(unittest.TestCase):
    def test_frame_carries_the_beer_letter(self) -> None:
        cfg = te.config('[beer_row]\nleds = 4\n')
        self.assertEqual(ep.encode_frame(cfg, {"csb1": 1}, bs.Signal(bs.DELIVERING)), b"E100Bd\n")
        self.assertEqual(ep.encode_frame(cfg, {}, None), b"E000Bu\n")
        self.assertEqual(ep.encode_frame(cfg, {}, bs.Signal(bs.QUEUED, new=True)), b"E000Bn\n")
        self.assertIn("queued", ep.render_beer_row(cfg, bs.Signal(bs.QUEUED), 2.5, colour=False))

    def test_repo_data_file_has_a_blue_row(self) -> None:
        row = ep.load_config().beer_row
        self.assertEqual((row.colour, row.whole_row), ("blue", False))


class ViewerRulesTests(tlm.StaticSafetyTests):
    """KITT LINK's viewer rules applied to beer_signal.py: no ports, no write paths."""

    def _trees(self):
        import ast
        source = (te.PI / "beer_signal.py").read_text()
        yield "beer_signal.py", source, ast.parse(source)


if __name__ == "__main__":
    unittest.main()
