"""Tests for the wiring-to-circuit bridge (cirkitt_circuit.py): what goes into the solver, what is left
out and said so, and the DC currents that come back. Text only, no hardware."""

import contextlib
import dataclasses
import io
import unittest

from services.pi_services import cirkitt_circuit as ccir
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls
from tests.unit import test_cirkitt_checks as load_bench


def part(ident, pins, **extra):
    return cm.parse_part({"id": ident, "title": ident, "pins": [{"name": n, "type": t} for n, t in pins], **extra},
                         ident)


PARTS = {p.id: p for p in (
    part("psu", [("V_POS", "power_out"), ("V_NEG", "passive")], drives=[{"plus": "V_POS", "minus": "V_NEG"}]),
    part("station", [("IN_POS", "power_in"), ("IN_NEG", "passive"), ("OUT_1", "power_out"), ("OUT_2", "power_out")],
         drives=[{"plus": "OUT_1", "minus": "OUT_2", "kind": "dcc"}], loads=[{"plus": "IN_POS", "minus": "IN_NEG"}]),
    part("rails", [("RAIL_1", "passive"), ("RAIL_2", "passive")], loads=[{"plus": "RAIL_1", "minus": "RAIL_2"}]),
    part("sensor", [("IN", "passive"), ("OUT", "passive")], bridges=[["IN", "OUT"]]),
    part("resistor", [("1", "passive"), ("2", "passive")]),
    part("led", [("A", "passive"), ("K", "passive")]),
)}


def wiring(wires, extra_places=()):
    """The load-check bench: a 12 V supply (psu), the station drawing 0.2 A (csb1, a DCC output), the
    track drawing 1.5 A (track)."""
    system = ls.parse_system(load_bench.bench())
    places = [{"id": "psu", "part": "psu", "ref": "PS1"}, {"id": "csb1", "part": "station", "ref": "U1"},
              {"id": "track", "part": "rails", "ref": "TR1"}, *extra_places]
    data = {"schema_version": 1, "place": places,
            "wires": [dict(zip(("id", "from", "to"), w[:3]), **(w[3] if len(w) > 3 else {})) for w in wires]}
    return cm.parse_wiring(system, PARTS, [("bench.toml", data)])


class CircuitTests(unittest.TestCase):
    def test_track_load_through_its_feeders(self) -> None:
        w = wiring([("W1", "csb1:OUT_1", "track:RAIL_1", {"awg": 16, "length_m": 1.0}),
                    ("W2", "csb1:OUT_2", "track:RAIL_2", {"awg": 16, "length_m": 1.0})])
        flows = ccir.solve_dc(w)
        self.assertEqual(flows.error, "")
        self.assertAlmostEqual(flows.wire_amps["W1"], 1.5, places=6)
        self.assertAlmostEqual(flows.wire_amps["W2"], -1.5, places=6)          # back to the station
        drop = flows.pin_volts[("csb1", "OUT_1")] - flows.pin_volts[("track", "RAIL_1")]
        self.assertAlmostEqual(drop, 1.5 * cw.ohm_per_m(16), places=6)
        self.assertAlmostEqual(flows.drive_amps["csb1 OUT_1/OUT_2"], 1.5, places=6)
        # The station's volts come from upstream (the 12 V supply); DCC is shown at one polarity.
        self.assertAlmostEqual(flows.pin_volts[("csb1", "OUT_1")] - flows.pin_volts[("csb1", "OUT_2")], 12.0)
        self.assertTrue(any("DCC" in n for n in flows.notes))

    def test_station_draw_from_the_supply(self) -> None:
        w = wiring([("W1", "psu:V_POS", "csb1:IN_POS", {"awg": 18, "length_m": 0.5}),
                    ("W2", "psu:V_NEG", "csb1:IN_NEG", {"awg": 18, "length_m": 0.5})])
        flows = ccir.solve_dc(w)
        self.assertAlmostEqual(flows.wire_amps["W1"], 0.2, places=6)
        self.assertAlmostEqual(flows.pin_volts[("psu", "V_NEG")], 0.0)        # the first drive's minus is ground

    def test_an_open_loop_never_makes_up_a_voltage(self) -> None:
        w = wiring([("W1", "csb1:OUT_1", "track:RAIL_1")])                     # no return wire
        flows = ccir.solve_dc(w)
        self.assertTrue(any("not in a closed loop" in n for n in flows.notes))
        self.assertAlmostEqual(flows.wire_amps["W1"], 0.0, places=9)
        self.assertLess(max(abs(v) for v in flows.pin_volts.values()), 13.0)

    def test_a_load_behind_an_unvalued_part_is_left_out(self) -> None:
        """A resistor or LED with no values is open, so a load behind it is not in a closed loop
        (Mom's review of PR 91: it passed the loop check and the solver showed 7.33e11 V)."""
        for extra in ([{"id": "r1", "title": "R", "part": "resistor", "ref": "R1"}],
                      [{"id": "r1", "title": "LED", "part": "led", "ref": "D1", "vf": 2.0}]):
            pins = ("1", "2") if extra[0]["part"] == "resistor" else ("A", "K")
            w = wiring([("W1", "csb1:OUT_1", "track:RAIL_1"), ("W2", "track:RAIL_2", f"r1:{pins[0]}"),
                        ("W3", f"r1:{pins[1]}", "csb1:OUT_2")], extra)
            flows = ccir.solve_dc(w)
            self.assertEqual(flows.error, "")
            self.assertTrue(any("not in a closed loop" in n for n in flows.notes), flows.notes)
            self.assertLess(max(abs(v) for v in flows.pin_volts.values()), 13.0)

    def test_ideal_wires_are_listed(self) -> None:
        w = wiring([("W1", "csb1:OUT_1", "track:RAIL_1"), ("W2", "csb1:OUT_2", "track:RAIL_2")])
        built = ccir.build(w)
        self.assertEqual(built.ideal_wires, ["W1", "W2"])
        self.assertTrue(any("taken as ideal" in n for n in built.notes))

    def test_bridges_carry_current(self) -> None:
        w = wiring([("W1", "csb1:OUT_1", "det:IN"), ("W2", "det:OUT", "track:RAIL_1"), ("W3", "csb1:OUT_2", "track:RAIL_2")],
                   [{"id": "det", "title": "Detector", "part": "sensor", "ref": "U9"}])
        flows = ccir.solve_dc(w)
        self.assertAlmostEqual(flows.wire_amps["W1"], 1.5, places=6)
        self.assertAlmostEqual(flows.wire_amps["W2"], 1.5, places=6)

    def test_resistor_and_led_values(self) -> None:
        extra = [{"id": "r1", "title": "R", "part": "resistor", "ref": "R1", "ohms": 470.0},
                 {"id": "d1", "title": "LED", "part": "led", "ref": "D1", "vf": 2.0, "if_a": 0.02}]
        w = wiring([("W1", "psu:V_POS", "r1:1"), ("W2", "r1:2", "d1:A"), ("W3", "d1:K", "psu:V_NEG")], extra)
        amps = ccir.solve_dc(w).wire_amps["W1"]
        self.assertTrue(0.020 < amps < 0.0215, amps)          # (12 - ~2 V) / 470 ohm
        extra[0].pop("ohms")
        w = wiring([("W1", "psu:V_POS", "r1:1"), ("W2", "r1:2", "d1:A"), ("W3", "d1:K", "psu:V_NEG")], extra)
        flows = ccir.solve_dc(w)
        self.assertTrue(any("resistor value (ohms) not recorded" in n for n in flows.notes))
        self.assertAlmostEqual(flows.wire_amps["W1"], 0.0, places=9)

    def test_bad_led_values_never_crash(self) -> None:
        """A huge vf overflowed the diode model and a tiny one divided by zero (Mom's review of PR 89):
        the model refuses them, and anything that still slips through comes back as an error."""
        loop = [("W1", "psu:V_POS", "r1:1"), ("W2", "r1:2", "d1:A"), ("W3", "d1:K", "psu:V_NEG")]
        for vf in (40.0, 210.0, 1e-320, 0.1):
            extra = [{"id": "r1", "title": "R", "part": "resistor", "ref": "R1", "ohms": 470.0},
                     {"id": "d1", "title": "LED", "part": "led", "ref": "D1", "vf": vf, "if_a": 0.02}]
            with self.assertRaises(cm.ModelError, msg=str(vf)):
                wiring(loop, extra)
        extra = [{"id": "r1", "title": "R", "part": "resistor", "ref": "R1", "ohms": 470.0},
                 {"id": "d1", "title": "LED", "part": "led", "ref": "D1", "vf": 2.0, "if_a": 0.02}]
        w = wiring(loop, extra)
        for vf in (40.0, 1e-320):                                   # past the model's check
            w.places["d1"] = dataclasses.replace(w.places["d1"], vf=vf)
            flows = ccir.solve_dc(w)
            self.assertTrue(flows.error, vf)
            self.assertEqual(flows.wire_amps, {})

    def test_an_led_shorted_on_itself_is_left_out(self) -> None:
        """A and K on one node (here through a bridge) used to raise from build: now it is left out."""
        parts = dict(PARTS, led=part("led", [("A", "passive"), ("K", "passive")], bridges=[["A", "K"]]))
        data = {"schema_version": 1,
                "place": [{"id": "psu", "part": "psu", "ref": "PS1"},
                          {"id": "d1", "title": "LED", "part": "led", "ref": "D1", "vf": 2.0, "if_a": 0.02}],
                "wires": [{"id": "W1", "from": "psu:V_POS", "to": "d1:A"}, {"id": "W2", "from": "d1:K", "to": "psu:V_NEG"}]}
        w = cm.parse_wiring(ls.parse_system(load_bench.bench()), parts, [("bench.toml", data)])
        flows = ccir.solve_dc(w)
        self.assertTrue(any("wired together" in n for n in flows.notes), flows.notes)

    def test_no_supply_says_so(self) -> None:
        system = ls.parse_system(load_bench.bench())
        w = cm.parse_wiring(system, PARTS, [("bench.toml", {"schema_version": 1,
                                                            "place": [{"id": "track", "part": "rails", "ref": "TR1"}]})])
        self.assertTrue(any("No supply" in n for n in ccir.solve_dc(w).notes))

    def test_ports_and_values_are_checked(self) -> None:
        for bad in ({"drives": [{"plus": "A", "minus": "NOPE"}]}, {"drives": [{"plus": "A", "minus": "A"}]},
                    {"loads": [{"plus": "A", "minus": "B", "kind": "ac"}]}, {"drives": {"plus": "A"}}):
            with self.assertRaises(cm.ModelError, msg=str(bad)):
                part("x", [("A", "passive"), ("B", "passive")], **bad)
        with self.assertRaises(cm.ModelError):
            wiring([], [{"id": "r1", "title": "R", "part": "resistor", "ref": "R1", "ohms": -5}])

    def test_real_test_track(self) -> None:
        wiring_real = cm.load_wiring()
        flows = ccir.solve_dc(wiring_real)
        self.assertEqual(flows.error, "")
        self.assertEqual(set(flows.wire_amps), {w.id for w in wiring_real.wires})
        self.assertTrue(any("draw_a" in n for n in flows.notes))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ccir.main([]), 0)
        self.assertIn("W001", out.getvalue())


if __name__ == "__main__":
    unittest.main()
