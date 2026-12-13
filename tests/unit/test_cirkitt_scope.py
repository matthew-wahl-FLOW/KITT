"""Tests for the virtual oscilloscope (cirkitt_scope.py) and the circuit builder's transient mode.
No GTK, no hardware."""

import importlib.util
import unittest

from services.pi_services import cirkitt_circuit as ccir
from services.pi_services import cirkitt_gui as cgui
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_scope as sc
from tests.unit import test_cirkitt_circuit as bench


def track_wiring():
    return bench.wiring([("W1", "csb1:OUT_1", "track:RAIL_1", {"awg": 16, "length_m": 1.0}),
                         ("W2", "csb1:OUT_2", "track:RAIL_2", {"awg": 16, "length_m": 1.0})])


class MathsTests(unittest.TestCase):
    def test_ones_wave(self) -> None:
        self.assertEqual(sc.ones_wave(10e-6), 1.0)
        self.assertEqual(sc.ones_wave(70e-6), -1.0)
        self.assertEqual(sc.ones_wave(120e-6), 1.0)

    def test_measure(self) -> None:
        t = [i * 1e-6 for i in range(1000)]
        square = [1.0 if (i // 50) % 2 == 0 else -1.0 for i in range(1000)]
        r = sc.measure(square, t)
        self.assertEqual((r.minimum, r.maximum, r.peak_to_peak), (-1.0, 1.0, 2.0))
        self.assertAlmostEqual(r.rms, 1.0)
        self.assertAlmostEqual(r.frequency, 10_000, delta=50)               # 100 us period
        flat = sc.measure([3.0] * 10, t[:10])
        self.assertIsNone(flat.frequency)
        self.assertEqual(sc.measure([], []).maximum, 0.0)

    def test_per_division_1_2_5(self) -> None:
        self.assertEqual(sc.per_division(12.0), 5)
        self.assertEqual(sc.per_division(1.5), 0.5)
        self.assertEqual(sc.per_division(0.003), 0.001)
        self.assertEqual(sc.per_division(0.0), 1.0)

    def test_trigger(self) -> None:
        self.assertEqual(sc.trigger_index([-1, -1, 1, 1, -1, 1], 0), 2)
        self.assertEqual(sc.trigger_index([1, 1, 1], 0), 0)

    def test_formatting(self) -> None:
        self.assertEqual(sc.format_value(12.0, "V"), "12 V")
        self.assertEqual(sc.format_value(0.0015, "A"), "1.5 mA")
        self.assertEqual(sc.format_value(1e-4, "s"), "100 us")
        self.assertEqual(sc.format_value(1.24e-11, "A"), "12.4 pA")          # never e-notation
        self.assertEqual(sc.format_value(5e-9, "A"), "5 nA")
        self.assertEqual(sc.format_value(-3e-20, "A"), "~0 A")


class RunTests(unittest.TestCase):
    def test_dcc_on_the_track(self) -> None:
        w = track_wiring()
        r = sc.run(w, [sc.Channel("v", "track:RAIL_1", "rail"), sc.Channel("i", "W1", "feed")], 1e-3)
        self.assertEqual(r.error, "")
        rail, feed = r.readouts["rail"], r.readouts["feed"]
        self.assertAlmostEqual(rail.maximum, 12.0, delta=0.1)
        self.assertAlmostEqual(rail.minimum, -12.0, delta=0.1)
        self.assertAlmostEqual(rail.frequency, 1 / (2 * sc.ONE_HALF_BIT_S), delta=100)
        # The track load reverses with the track voltage (a resistor in transient mode).
        self.assertAlmostEqual(feed.maximum, 1.5, delta=0.01)
        self.assertAlmostEqual(feed.minimum, -1.5, delta=0.01)
        self.assertEqual(r.per_div["rail"], 5)
        self.assertTrue(any("waveform" in n for n in r.notes))
        self.assertTrue(sc.readout_text(r)[0].startswith("rail: 5 V/div"))

    def test_unknown_channels_are_noted(self) -> None:
        r = sc.run(track_wiring(), [sc.Channel("i", "W99", "x"), sc.Channel("v", "csb1:IN_POS", "y")], 0.5e-3)
        self.assertEqual(r.series, {})
        self.assertEqual(len([n for n in r.notes if "not in the circuit" in n]), 2)

    def test_builder_transient_mode(self) -> None:
        dc = ccir.build(track_wiring())
        wave = ccir.build(track_wiring(), dcc_wave=sc.ones_wave)
        self.assertTrue(any(e.kind == "I" for e in dc.circuit.elements))      # DC: a constant-current load
        self.assertFalse(any(e.kind == "I" for e in wave.circuit.elements))   # transient: a resistor
        load = next(e for e in wave.circuit.elements if e.name.startswith("load"))
        self.assertAlmostEqual(load.value, 12.0 / 1.5)

    def test_channels_for(self) -> None:
        chans = sc.channels_for(track_wiring())
        self.assertIn(sc.Channel("i", "W1", "I W1"), chans)
        self.assertTrue(any(c.kind == "v" and c.ref == "track:RAIL_1" for c in chans))

    def test_real_test_track_runs(self) -> None:
        w = cm.load_wiring()
        r = sc.run(w, sc.channels_for(w)[:2], 0.5e-3)
        self.assertEqual(r.error, "")

    @unittest.skipUnless(importlib.util.find_spec("cairo"), "pycairo (python3-cairo) is not installed")
    def test_screen_renders(self) -> None:
        r = sc.run(track_wiring(), [sc.Channel("v", "track:RAIL_1", "rail")], 1e-3)
        self.assertTrue(cgui.render_scope_png(r, 400, 240).startswith(b"\x89PNG"))
        self.assertTrue(cgui.render_scope_png(None, 400, 240, message="none").startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
