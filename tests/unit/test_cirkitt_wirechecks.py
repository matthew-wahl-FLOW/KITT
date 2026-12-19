"""Tests for Cirkitt's per-wire checks (cirkitt_wirechecks.py): gauge, voltage drop on each conductor,
terminal gauges and the track-power colour note. Text only, no hardware."""

import unittest

from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_model as cm
from services.pi_services import cirkitt_wirechecks as wc
from services.pi_services import link_system as ls
from tests.unit import test_cirkitt_checks as load_bench


def parts():
    def part(ident, pins, **extra):
        return cm.parse_part({"id": ident, "title": ident, "pins": [{"name": n, "type": t} for n, t in pins], **extra}, ident)
    return {p.id: p for p in (
        part("psu", [("V_POS", "power_out"), ("V_NEG", "passive")]),
        part("station", [("IN_POS", "power_in"), ("IN_NEG", "passive"), ("OUT_1", "power_out"), ("OUT_2", "power_out"),
                         ("JACK", "power_in")],
             ratings={"wire_awg": [16, 28], "terminal_pins": ["IN_POS", "IN_NEG", "OUT_1", "OUT_2"]}),
        part("rail", [("RAIL_1", "passive"), ("RAIL_2", "passive")]),
    )}


def wiring(*wires):
    """The load-check bench (12 V 3 A supply -> CSB1 drawing 0.2 A -> track drawing 1.5 A, DCC trip 5 A)
    with its supply, station and track placed."""
    system = ls.parse_system(load_bench.bench())
    data = {"schema_version": 1,
            "place": [{"id": "psu", "part": "psu", "ref": "PS1"}, {"id": "csb1", "part": "station", "ref": "U1"},
                      {"id": "track", "part": "rail", "ref": "TR1"}],
            "wires": [dict(zip(("id", "from", "to"), w[:3]), **w[3]) for w in wires]}
    return cm.parse_wiring(system, parts(), [("bench.toml", data)])


def by_check(results, wire):
    return {r.check: r for r in results if r.subject.startswith(wire + " ")}


class WireCheckTests(unittest.TestCase):
    def test_current_from_the_link(self) -> None:
        w = wiring(("W1", "psu:V_POS", "csb1:IN_POS", {"awg": 18, "length_m": 1.0, "link": "psu -> csb1"}))
        got = by_check(wc.run(w), "W1")
        self.assertEqual(got["wire current"].verdict, cc.OK)
        self.assertIn("1.70 A on 18 AWG", got["wire current"].text)        # 0.2 A station + 1.5 A track
        # 1.7 A x 20.95 mOhm/m x 1 m = 0.036 V = 0.30% of 12 V, one conductor: OK
        self.assertEqual(got["wire voltage drop"].verdict, cc.OK)
        self.assertIn("0.30% of 12 V", got["wire voltage drop"].text)

    def test_thin_wire_fails(self) -> None:
        w = wiring(("W1", "psu:V_POS", "csb1:IN_POS", {"awg": 28, "length_m": 2.0, "current_a": 3.0, "link": "psu -> csb1"}))
        got = by_check(wc.run(w), "W1")
        self.assertEqual(got["wire current"].verdict, cc.FAIL)              # 28 AWG: 0.83 / 1.4 A
        self.assertEqual(got["wire voltage drop"].verdict, cc.FAIL)         # 3 A x 0.213 x 2 = 1.28 V = 10.6%
        self.assertEqual(wc.worst_by_wire(wc.run(w)), {"W1": cc.FAIL})

    def test_dcc_drop_at_trip_current(self) -> None:
        w = wiring(("W1", "csb1:OUT_1", "track:RAIL_1", {"awg": 22, "length_m": 1.0, "link": "csb1 -> track"}))
        got = by_check(wc.run(w), "W1")
        # 5 A x 52.96 mOhm/m x 1 m = 0.26 V: above one conductor's 0.25 V share
        self.assertEqual(got["wire voltage drop"].verdict, cc.WARN)
        self.assertIn("0.26 V on this conductor at 5.00 A (trip)", got["wire voltage drop"].text)

    def test_terminal_gauge(self) -> None:
        w = wiring(("W1", "psu:V_POS", "csb1:IN_POS", {"awg": 14, "current_a": 1.0}),
                   ("W2", "psu:V_NEG", "csb1:IN_NEG", {"awg": 30, "current_a": 0.1}),
                   ("W3", "csb1:OUT_1", "track:RAIL_1", {"awg": 18, "current_a": 1.0}))
        results = wc.run(w)
        self.assertIn("too thick", by_check(results, "W1")["terminal gauge"].text)
        self.assertIn("too thin", by_check(results, "W2")["terminal gauge"].text)
        self.assertNotIn("terminal gauge", by_check(results, "W3"))

    def test_terminal_gauge_only_on_terminal_pins(self) -> None:
        w = wiring(("W1", "psu:V_POS", "csb1:JACK", {"awg": 12, "current_a": 1.0}))
        self.assertNotIn("terminal gauge", by_check(wc.run(w), "W1"))
        self.assertEqual(cm.load_parts()["ex-csb1"].terminal_pins, ("TRACK_A_1", "TRACK_A_2", "TRACK_B_1", "TRACK_B_2"))
        with self.assertRaises(cm.ModelError):
            cm.parse_part({"id": "x", "title": "x", "pins": [{"name": "A", "type": "input"}],
                           "ratings": {"terminal_pins": ["B"]}}, "x")

    def test_bundle_derating_from_the_link(self) -> None:
        """A wire on a link that records a bundle is derated like the link: no OK here while the link warns."""
        data = load_bench.bench()
        data["links"][1].update(bundle=5)                  # psu -> csb1
        system = ls.parse_system(data)
        w = cm.parse_wiring(system, parts(), [("bench.toml", {
            "schema_version": 1,
            "place": [{"id": "psu", "part": "psu", "ref": "PS1"}, {"id": "csb1", "part": "station", "ref": "U1"},
                      {"id": "track", "part": "rail", "ref": "TR1"}],
            "wires": [{"id": "W1", "from": "psu:V_POS", "to": "csb1:IN_POS", "awg": 22, "current_a": 2.5,
                       "link": "psu -> csb1"}]})])
        got = by_check(wc.run(w), "W1")["wire current"]
        self.assertEqual(got.verdict, cc.WARN)              # 2.5 A > 3 A x 0.76 = 2.28 A
        self.assertIn("5 in a bundle", got.text)

    def test_missing_facts_are_named(self) -> None:
        w = wiring(("W1", "psu:V_POS", "csb1:IN_POS", {}))
        got = by_check(wc.run(w), "W1")
        self.assertEqual(got["wire current"].verdict, cc.CANNOT)
        self.assertTrue(any("awg" in m for m in got["wire current"].missing))
        self.assertTrue(any("link" in m for m in got["wire voltage drop"].missing))
        self.assertEqual(wc.worst_by_wire(wc.run(w)), {"W1": cc.CANNOT})

    def test_track_colour_note(self) -> None:
        w = wiring(("W1", "csb1:OUT_1", "track:RAIL_1", {"colour": "green", "link": "csb1 -> track"}),
                   ("W2", "csb1:OUT_2", "track:RAIL_2", {"colour": "black/red", "link": "csb1 -> track"}))
        results = wc.run(w)
        self.assertEqual(by_check(results, "W1")["colour convention"].verdict, ce.INFO)
        self.assertNotIn("colour convention", by_check(results, "W2"))
        self.assertNotEqual(wc.worst_by_wire(results).get("W1"), ce.INFO)    # a note never colours a wire

    def test_real_test_track(self) -> None:
        wiring = cm.load_wiring()
        results = wc.run(wiring)
        self.assertEqual({r.subject.split()[0] for r in results}, {w.id for w in wiring.wires})
        self.assertFalse([r for r in results if r.verdict == cc.FAIL])

    def test_part_ratings(self) -> None:
        self.assertEqual(cm.load_parts()["ex-csb1"].wire_awg, (16, 28))
        with self.assertRaises(cm.ModelError):
            cm.parse_part({"id": "x", "title": "x", "pins": [{"name": "A", "type": "input"}],
                           "ratings": {"wire_awg": [16]}}, "x")


if __name__ == "__main__":
    unittest.main()
