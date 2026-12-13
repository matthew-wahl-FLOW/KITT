"""Tests for the animated current view's maths (cirkitt_anim.py). No GTK, no hardware."""

import math
import unittest
from types import SimpleNamespace

from services.pi_services import cirkitt_anim as canim


class SpeedTests(unittest.TestCase):
    def test_speed_grows_with_current_and_keeps_direction(self) -> None:
        self.assertEqual(canim.speed(0.0), 0.0)
        self.assertEqual(canim.speed(5e-7), 0.0)                       # below the threshold: still
        small, big = canim.speed(0.005), canim.speed(3.0)
        self.assertGreater(big, small)
        self.assertLess(big / small, 10)                               # log scale: both visible
        self.assertLess(canim.speed(-1.0), 0)
        self.assertAlmostEqual(canim.speed(-1.0), -canim.speed(1.0))
        self.assertAlmostEqual(canim.speed(1.0, slider=2.0), 2 * canim.speed(1.0))

    def test_advance_wraps_and_skips_still_wires(self) -> None:
        phases = canim.advance({}, {"W1": 1.0, "W2": 0.0}, 0.1)
        self.assertGreater(phases["W1"], 0)
        self.assertLess(phases["W1"], canim.DOT_SPACING)
        self.assertEqual(phases["W2"], 0.0)
        backwards = canim.advance({"W1": 1.0}, {"W1": -1.0}, 0.01)
        self.assertNotEqual(backwards["W1"], 1.0)


class DotTests(unittest.TestCase):
    def test_dots_along_a_bent_wire(self) -> None:
        points = [(0.0, 0.0), (32.0, 0.0), (32.0, 32.0)]
        self.assertEqual(canim.polyline_length(points), 64.0)
        dots = canim.dots(points, 0.0)
        self.assertEqual(dots[0], (0.0, 0.0))
        self.assertEqual(len(dots), 5)                                 # 0, 16, 32, 48, 64
        self.assertEqual(dots[3], (32.0, 16.0))
        shifted = canim.dots(points, 8.0 + 16.0 * 3)                   # phase wraps by the spacing
        self.assertEqual(shifted[0], (8.0, 0.0))
        self.assertEqual(canim.dots([(1.0, 1.0), (1.0, 1.0)], 0.0), [])
        self.assertEqual(canim.point_at(points, 999), (32.0, 32.0))


class ColourTests(unittest.TestCase):
    def test_voltage_colours(self) -> None:
        self.assertEqual(canim.voltage_rgb(0.0, 12.0), canim.GREY)
        self.assertEqual(canim.voltage_rgb(12.0, 12.0), canim.GREEN)
        self.assertEqual(canim.voltage_rgb(-12.0, 12.0), canim.RED)
        self.assertEqual(canim.voltage_rgb(None, 12.0), canim.GREY)
        self.assertEqual(canim.voltage_rgb(99.0, 12.0), canim.GREEN)   # clamped

    def test_current_colours(self) -> None:
        self.assertEqual(canim.current_rgb(0.0, 22), canim.GREY)
        self.assertEqual(canim.current_rgb(1.0, None), canim.BLUE)     # flowing, rating unknown
        self.assertEqual(canim.current_rgb(5.0, 22), canim.RED)        # above 22 AWG's 3 A
        cool, warm = canim.current_rgb(0.3, 22), canim.current_rgb(2.5, 22)
        self.assertGreater(warm[0] - warm[2], cool[0] - cool[2])

    def test_wire_colours_by_mode(self) -> None:
        wires = [SimpleNamespace(id="W1", a=("p", "A"), b=("q", "B"), awg=22),
                 SimpleNamespace(id="W2", a=("q", "C"), b=("r", "D"), awg=None)]
        volts = {("p", "A"): 12.0, ("q", "B"): 12.0, ("q", "C"): 0.0}
        self.assertEqual(canim.wire_colours("as built", wires, {}, volts), {})
        by_volts = canim.wire_colours("voltage", wires, {}, volts)
        self.assertEqual(by_volts["W1"], canim.GREEN)
        self.assertEqual(by_volts["W2"], canim.GREY)
        by_amps = canim.wire_colours("current", wires, {"W1": 5.0, "W2": 0.5}, volts)
        self.assertEqual(by_amps, {"W1": canim.RED, "W2": canim.BLUE})


if __name__ == "__main__":
    unittest.main()
