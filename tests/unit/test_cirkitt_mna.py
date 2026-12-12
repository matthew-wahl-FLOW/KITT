"""Tests for Cirkitt's circuit solver (cirkitt_mna.py) against results worked out by hand.
Text only, no hardware."""

import math
import time
import unittest

from services.pi_services import cirkitt_mna as m
from services.pi_services import cirkitt_wire as cw


class DcTests(unittest.TestCase):
    def test_divider(self) -> None:
        c = m.Circuit()
        c.vsource("V1", "a", "0", 12.0)
        c.resistor("R1", "a", "b", 1000)
        c.resistor("R2", "b", "gnd", 2000)
        s = c.dc()
        self.assertAlmostEqual(s.v("b"), 8.0, places=6)
        self.assertAlmostEqual(s.delivered("V1"), 0.004, places=9)
        self.assertAlmostEqual(s.currents["R1"], 0.004, places=9)
        self.assertEqual(s.v("0"), 0.0)

    def test_current_source(self) -> None:
        c = m.Circuit()
        c.isource("I1", "0", "a", 0.002)            # 2 mA out of the source into a
        c.resistor("R1", "a", "0", 1000)
        self.assertAlmostEqual(c.dc().v("a"), 2.0, places=6)

    def test_wire_drop_matches_the_wire_checks(self) -> None:
        """5 A through 1 m of 22 AWG each way: the solver and cirkitt_wire agree on the drop."""
        r = cw.ohm_per_m(22) * 1.0
        c = m.Circuit()
        c.vsource("V1", "s", "0", 15.0)
        c.resistor("out", "s", "t", r)
        c.resistor("load", "t", "u", (15.0 - 5 * 2 * r) / 5)
        c.resistor("back", "u", "0", r)
        s = c.dc()
        self.assertAlmostEqual(s.currents["load"], 5.0, places=6)
        self.assertAlmostEqual(s.v("s") - s.v("t"), 5 * r, places=6)

    def test_led_on_a_mega_pin(self) -> None:
        """5 V, 220 ohm, a red LED rated 2.0 V at 20 mA: 13-15 mA, as the load check says."""
        c = m.Circuit()
        c.vsource("pin", "p", "0", 5.0)
        c.resistor("R", "p", "a", 220)
        c.led("D", "a", "0", vf=2.0, if_a=0.020)
        s = c.dc()
        self.assertTrue(0.013 < s.currents["D"] < 0.0145, s.currents["D"])
        self.assertAlmostEqual(s.currents["D"], s.currents["R"], places=6)
        self.assertTrue(1.9 < s.v("a") < 2.0)

    def test_diode_blocks_backwards(self) -> None:
        c = m.Circuit()
        c.vsource("V1", "a", "0", -5.0)
        c.resistor("R", "a", "b", 1000)
        c.diode("D", "b", "0")
        self.assertLess(abs(c.dc().currents["D"]), 1e-9)

    def test_switch(self) -> None:
        for closed, volts in ((True, 0.0), (False, 5.0)):
            c = m.Circuit()
            c.vsource("V1", "a", "0", 5.0)
            c.resistor("R", "a", "b", 1000)
            c.switch("S", "b", "0", closed)
            self.assertAlmostEqual(c.dc().v("b"), volts, places=2)

    def test_floating_and_refused(self) -> None:
        c = m.Circuit()
        c.vsource("V1", "a", "0", 5.0)
        c.resistor("R1", "a", "b", 100)
        c.resistor("R2", "c", "d", 100)                # not connected to anything: 0 V, no failure
        self.assertEqual(c.dc().v("c"), 0.0)
        c = m.Circuit()
        c.vsource("V1", "a", "0", 5.0)
        c.vsource("V2", "a", "0", 6.0)
        with self.assertRaises(m.SolverError):
            c.dc()
        c = m.Circuit()
        c.resistor("R1", "a", "0", 1)
        with self.assertRaises(m.SolverError):
            c.resistor("R1", "b", "0", 1)
        with self.assertRaises(m.SolverError):
            c.resistor("R2", "a", "a", 1)
        with self.assertRaises(m.SolverError):
            c.resistor("R3", "a", "0", 0)

    def test_inductor_is_a_short_at_dc(self) -> None:
        c = m.Circuit()
        c.vsource("V1", "a", "0", 12.0)
        c.resistor("R", "a", "b", 10)
        c.inductor("L", "b", "0", 0.01)
        self.assertAlmostEqual(c.dc().currents["L"], 1.2, places=6)


class TransientTests(unittest.TestCase):
    def test_rc_charge(self) -> None:
        for method in ("trap", "be"):
            c = m.Circuit()
            c.vsource("V1", "a", "0", 5.0)
            c.resistor("R", "a", "b", 1000)
            c.capacitor("C", "b", "0", 1e-6)
            tr = c.transient(1e-3, 1e-6, method=method, start="zero", probes=["b"])
            self.assertAlmostEqual(tr.voltages["b"][-1], 5 * (1 - math.exp(-1)), delta=0.01, msg=method)

    def test_rl_rise(self) -> None:
        c = m.Circuit()
        c.vsource("V1", "a", "0", 12.0)
        c.resistor("R", "a", "b", 10)
        c.inductor("L", "b", "0", 0.01)
        tr = c.transient(1e-3, 1e-6, start="zero", probes=["L"])
        self.assertAlmostEqual(tr.currents["L"][-1], 1.2 * (1 - math.exp(-1)), delta=0.002)

    def test_capacitor_starts_from_v0(self) -> None:
        c = m.Circuit()
        c.resistor("R", "b", "0", 1000)
        c.capacitor("C", "b", "0", 1e-6, v0=5.0)
        tr = c.transient(1e-3, 1e-6, start="zero", probes=["b"])
        self.assertAlmostEqual(tr.voltages["b"][-1], 5 * math.exp(-1), delta=0.01)

    def test_square_wave_and_switch_timing(self) -> None:
        """A +/-15 V source switching every 58 us (a DCC '1' half-bit) into a load."""
        c = m.Circuit()
        c.vsource("V", "a", "0", lambda t: 15.0 if (t // 58e-6) % 2 == 0 else -15.0)
        c.resistor("R", "a", "0", 100)
        tr = c.transient(232e-6, 1e-6, probes=["a"])
        self.assertEqual(tr.voltages["a"][10], 15.0)
        self.assertEqual(tr.voltages["a"][70], -15.0)
        self.assertEqual(len(tr.t), 233)

    def test_led_in_transient(self) -> None:
        c = m.Circuit()
        c.vsource("pin", "p", "0", lambda t: 5.0 if t > 50e-6 else 0.0)
        c.resistor("R", "p", "a", 470)
        c.led("D", "a", "0", vf=2.0, if_a=0.020)
        tr = c.transient(100e-6, 1e-6, probes=["D"])
        self.assertLess(abs(tr.currents["D"][10]), 1e-6)
        self.assertTrue(0.005 < tr.currents["D"][-1] < 0.0068)

    def test_speed_of_a_100_node_ladder(self) -> None:
        c = m.Circuit()
        c.vsource("V", "n0", "0", lambda t: 15.0 if (t // 58e-6) % 2 == 0 else -15.0)
        for i in range(100):
            c.resistor(f"R{i}", f"n{i}", f"n{i + 1}", 0.01)
            c.capacitor(f"C{i}", f"n{i + 1}", "0", 1e-9)
        c.resistor("RL", "n100", "0", 10)
        start = time.perf_counter()
        tr = c.transient(200e-6, 2e-6, probes=["n100"])
        self.assertLess(time.perf_counter() - start, 10.0)      # ~0.2 s on the Pi 5; generous for CI
        self.assertEqual(len(tr.voltages["n100"]), 101)

    def test_bad_arguments(self) -> None:
        c = m.Circuit()
        c.resistor("R", "a", "0", 1)
        with self.assertRaises(m.SolverError):
            c.transient(1e-3, 0)
        with self.assertRaises(m.SolverError):
            c.transient(1e-3, 1e-6, method="euler")


class LuTests(unittest.TestCase):
    def test_lu_with_pivoting(self) -> None:
        A = [[0.0, 2.0, 1.0], [1.0, 1.0, 0.0], [2.0, 0.0, 3.0]]
        x = m.lu_solve(m.lu_factor(A), [5.0, 3.0, 8.0])
        for row, b in zip(A, [5.0, 3.0, 8.0]):
            self.assertAlmostEqual(sum(a * v for a, v in zip(row, x)), b, places=9)
        with self.assertRaises(ZeroDivisionError):
            m.lu_factor([[1.0, 2.0], [2.0, 4.0]])


if __name__ == "__main__":
    unittest.main()
