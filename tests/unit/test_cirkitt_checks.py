"""Tests for Cirkitt Designer's first step: wire tables (cirkitt_wire.py), the electrical facts in
the wiring file (link_system.py) and the gauge and load checks (cirkitt_checks.py).
Text only, no GTK window, no hardware."""

import ast
import contextlib
import copy
import io
import json
import tomllib
import unittest

from services.pi_services import cirkitt_checks as cc
from services.pi_services import cirkitt_wire as cw
from services.pi_services import link_system as ls
from tests.unit import test_link_debug as tld
from tests.unit import test_link_monitor as tlm

# Copper resistance per gauge, mOhm/m, as printed in the Wikipedia AWG table (read 2026-12-11):
# an independent check on the formula in cirkitt_wire.
PUBLISHED_MOHM_PER_M = {10: 3.277, 12: 5.211, 14: 8.286, 16: 13.17, 18: 20.95, 20: 33.31, 22: 52.96,
                        24: 84.22, 26: 133.9, 28: 212.9, 30: 338.6}


def device(ident, kind="controller", y=100, **extra):
    raw = {"id": ident, "title": ident.upper(), "kind": kind, "status": "known", "x": 20, "y": y}
    raw.update(extra)
    return raw


def link(src, dst, kind="power", **extra):
    raw = {"from": src, "to": dst, "kind": kind, "name": f"{src}-{dst}", "label": f"{src} to {dst}", "status": "known"}
    raw.update(extra)
    return raw


def bench(**changes) -> dict:
    """A small test bench: mains -> 12 V 3 A supply -> CSB1 -> track, plus a lamp on the Mega."""
    data = {
        "schema_version": 1, "title": "bench", "width": 400, "height": 900,
        "devices": [device("mains", "power", 60), device("psu", "power", 140, supply_v=12.0, supply_a=3.0),
                    device("csb1", y=220, draw_a=0.2), device("track", "track", 300, draw_a=1.5),
                    device("mega", y=380), device("lamp", "output", 460)],
        "links": [link("mains", "psu", net="ac"),
                  link("psu", "csb1", net="dc", awg=18, length_m=1.0),
                  link("csb1", "track", net="dcc", awg=22, length_m=3.0, trip_a=5.0),
                  link("mega", "lamp", "logic", volts=5.0, resistor_ohm=220.0, pin_limit_a=0.020)],
    }
    for key, value in changes.items():
        data[key] = value
    return data


def results(data: dict):
    report = cc.run_checks(ls.parse_system(data), "bench")
    return {(r.subject.split(" ", 1)[0] if r.subject[:1] in "PL" else r.subject, r.check): r
            for r in report.results}, report


class WireTableTests(unittest.TestCase):
    def test_diameter_follows_the_awg_definition(self) -> None:
        self.assertAlmostEqual(cw.diameter_mm(36), 0.127, places=6)
        self.assertAlmostEqual(cw.diameter_mm(0), 8.252, places=2)
        self.assertAlmostEqual(cw.diameter_mm(22), 0.644, places=3)

    def test_resistance_matches_the_published_table(self) -> None:
        for awg, mohm in PUBLISHED_MOHM_PER_M.items():
            self.assertAlmostEqual(cw.ohm_per_m(awg) * 1000 / mohm, 1.0, delta=0.005, msg=f"{awg} AWG")

    def test_resistance_rises_with_temperature(self) -> None:
        self.assertGreater(cw.ohm_per_m(22, 60.0), cw.ohm_per_m(22))

    def test_ampacity_and_bundle_derating(self) -> None:
        self.assertEqual(cw.ampacity(22), (3.0, 7.0))
        low, high = cw.ampacity(22, bundle=3)
        self.assertAlmostEqual(low, 3.0 * 0.89)
        self.assertAlmostEqual(high, 7.0 * 0.89)
        self.assertEqual(cw.derating(12), 0.76)
        self.assertEqual(cw.GAUGES, tuple(sorted(PUBLISHED_MOHM_PER_M)))

    def test_lengths_show_metres_and_feet(self) -> None:
        self.assertEqual(cw.metres_text(1.8), "1.80 m (5 ft 11 in)")
        self.assertEqual(cw.metres_text(0.15), "0.15 m (6 in)")


class ElectricalFactsTests(unittest.TestCase):
    def test_facts_are_optional_and_default_to_unknown(self) -> None:
        system = ls.parse_system(bench())
        self.assertIsNone(system.devices["mega"].elec.draw_a)
        self.assertEqual(system.links[1].elec.awg, 18)
        self.assertEqual(system.links[1].elec.net, "dc")
        self.assertIsNone(system.links[3].elec.awg)

    def test_bad_facts_are_refused(self) -> None:
        for bad in ({"awg": 23}, {"awg": True}, {"awg": 22.0}, {"length_m": 0}, {"length_m": -1.0}, {"length_m": "2 m"},
                    {"net": "mains"}, {"bundle": 0}, {"bundle": 1.5}, {"trip_a": False}):
            data = bench()
            data["links"][1].update(bad)
            with self.assertRaises(ls.SystemError_, msg=str(bad)):
                ls.parse_system(data)
        data = bench()
        data["devices"][1]["supply_a"] = -3
        with self.assertRaises(ls.SystemError_):
            ls.parse_system(data)

    def test_the_drawings_do_not_change(self) -> None:
        """The facts are for the checks; the System and Wiring drawings stay as they were."""
        plain = bench()
        for raw in plain["links"]:
            for key in list(raw):
                if key not in ("from", "to", "kind", "name", "label", "status"):
                    del raw[key]
        for raw in plain["devices"]:
            raw.pop("supply_v", None), raw.pop("supply_a", None), raw.pop("draw_a", None)
        for mode in ls.MODES:
            self.assertEqual(ls.render_svg(ls.parse_system(bench()), mode),
                             ls.render_svg(ls.parse_system(plain), mode))


class CheckTests(unittest.TestCase):
    def test_bench(self) -> None:
        got, report = results(bench())
        # psu -> csb1 carries the CSB1's own 0.2 A plus the track's 1.5 A.
        self.assertEqual(got["P2", "wire current"].verdict, cc.OK)
        self.assertIn("1.70 A on 18 AWG", got["P2", "wire current"].text)
        self.assertEqual(got["PSU", "supply load"].verdict, cc.OK)
        self.assertIn("57%", got["PSU", "supply load"].text)
        # 5 A over 3 m of 22 AWG, out and back: 0.318 ohm, 1.59 V.
        self.assertEqual(got["P3", "voltage drop at trip current"].verdict, cc.FAIL)
        self.assertIn("1.59 V", got["P3", "voltage drop at trip current"].text)
        self.assertEqual(got["P3", "short at the far end"].verdict, cc.OK)
        # A 3 A supply cannot drive a 5 A trip.
        trip = got["P3", "supply vs trip current"]
        self.assertEqual(trip.verdict, cc.WARN)
        self.assertIn("2.70 A", trip.text)
        self.assertEqual(got["P1", "mains"].verdict, cc.SKIP)
        lamp = got["L1", "resistor and LED"]
        self.assertEqual(lamp.verdict, cc.OK)
        self.assertIn("8.2 mA to 14.5 mA", lamp.text)
        self.assertIn("LED Vf not recorded", lamp.text)
        self.assertTrue(any("led_vf" in fact for fact in lamp.missing))
        self.assertEqual(report.count(cc.FAIL), 1)

    def test_gauge_limits(self) -> None:
        for amps, verdict in ((2.9, cc.OK), (5.0, cc.WARN), (8.0, cc.FAIL)):
            data = bench()
            data["links"][1].update(awg=22, current_a=amps)
            got, _ = results(data)
            self.assertEqual(got["P2", "wire current"].verdict, verdict, amps)

    def test_dc_voltage_drop(self) -> None:
        data = bench()
        data["links"][1].update(awg=22, length_m=1.0, current_a=1.0)   # 0.106 V of 12 V: 0.9%
        got, _ = results(data)
        self.assertEqual(got["P2", "voltage drop"].verdict, cc.OK)
        data["links"][1].update(length_m=5.0)                              # 0.53 V: 4.4%
        got, _ = results(data)
        self.assertEqual(got["P2", "voltage drop"].verdict, cc.WARN)

    def test_short_that_may_not_trip(self) -> None:
        data = bench()
        data["links"][2].update(awg=30, length_m=6.0)   # 4.06 ohm loop: 12 V gives about 3 A, under 5 A
        got, _ = results(data)
        self.assertEqual(got["P3", "short at the far end"].verdict, cc.FAIL)

    def test_fuse(self) -> None:
        data = bench()
        data["links"][1].update(awg=22, fuse_a=5.0)
        got, _ = results(data)
        self.assertEqual(got["P2", "fuse"].verdict, cc.FAIL)
        self.assertIn("will not protect", got["P2", "fuse"].text)
        data["links"][1].update(fuse_a=1.0)
        got, _ = results(data)
        self.assertEqual(got["P2", "fuse"].verdict, cc.FAIL)
        self.assertIn("will blow", got["P2", "fuse"].text)
        data["links"][1].update(fuse_a=2.5)
        got, _ = results(data)
        self.assertEqual(got["P2", "fuse"].verdict, cc.OK)

    def test_led_over_the_pin_limit(self) -> None:
        data = bench()
        data["links"][3].update(resistor_ohm=100.0)
        got, _ = results(data)
        self.assertEqual(got["L1", "resistor and LED"].verdict, cc.FAIL)
        data["links"][3].update(resistor_ohm=150.0, led_vf=2.0, resistor_w=0.125)
        got, _ = results(data)
        lamp = got["L1", "resistor and LED"]
        self.assertEqual(lamp.verdict, cc.OK)
        self.assertEqual(lamp.missing, [])
        self.assertIn("20.0 mA", lamp.text)

    def test_missing_facts_are_named_never_guessed(self) -> None:
        data = bench()
        del data["links"][1]["awg"]
        del data["devices"][2]["draw_a"]
        got, report = results(data)
        current = got["P2", "wire current"]
        self.assertEqual(current.verdict, cc.CANNOT)
        self.assertTrue(any("awg" in fact for fact in current.missing))
        self.assertTrue(any("CSB1: its own worst-case draw" in fact for fact in current.missing))
        self.assertEqual(got["PSU", "supply load"].verdict, cc.CANNOT)
        self.assertTrue(any(fact.startswith("P2 ") and "awg" in fact for fact in report.facts_to_record()))

    def test_a_supply_fed_by_dc_is_never_counted_as_zero(self) -> None:
        """A 5 V converter on the 12 V supply: its input current is unknown, so the 12 V wire and the
        12 V supply's load cannot be checked (they must not read OK on 0 A)."""
        data = bench()
        data["devices"].append(device("buck", "power", 540, supply_v=5.0, supply_a=1.0))
        data["devices"].append(device("servo", "output", 620, draw_a=0.5))
        data["links"] += [link("psu", "buck", net="dc", awg=22, length_m=0.5),
                          link("buck", "servo", net="dc", awg=22, length_m=0.5)]
        got, _ = results(data)
        feed = got["P4", "wire current"]
        self.assertEqual(feed.verdict, cc.CANNOT)
        self.assertTrue(any("current into BUCK, a supply" in fact for fact in feed.missing))
        self.assertEqual(got["PSU", "supply load"].verdict, cc.CANNOT)
        self.assertEqual(got["BUCK", "supply load"].verdict, cc.OK)         # 0.5 A of 1 A
        self.assertEqual(got["P5", "wire current"].verdict, cc.OK)
        data["links"][4]["current_a"] = 0.3                                  # measured: now it adds up
        got, _ = results(data)
        self.assertEqual(got["P4", "wire current"].verdict, cc.OK)
        self.assertIn("2.00 A", got["PSU", "supply load"].text)             # 0.2 + 1.5 + 0.3

    def test_feeders_need_their_own_current(self) -> None:
        data = bench()
        data["devices"].append(device("bd20", "sensor", 540))
        data["links"].append(link("track", "bd20", net="dcc", awg=22, length_m=0.3, trip_a=5.0))
        got, _ = results(data)
        feeder = got["P4", "wire current"]
        self.assertEqual(feeder.verdict, cc.CANNOT)
        self.assertTrue(any("through this feeder" in fact for fact in feeder.missing))

    def test_a_loop_of_power_links_does_not_hang(self) -> None:
        data = bench()
        data["devices"][4]["draw_a"] = 0.1
        data["links"] += [link("csb1", "mega", net="dc"), link("mega", "csb1", net="dc")]
        got, _ = results(data)
        current = got["P2", "wire current"]
        self.assertEqual(current.verdict, cc.CANNOT)
        self.assertTrue(any("loop" in fact for fact in current.missing))


class RealFileTests(unittest.TestCase):
    def test_todays_file(self) -> None:
        report = cc.run_checks(ls.load_system(), "kitt-system.toml")
        self.assertEqual(report.count(cc.FAIL), 0)
        lamps = [r for r in report.results if r.check == "resistor and LED"]
        self.assertEqual(len(lamps), 1)
        self.assertEqual(lamps[0].verdict, cc.OK)
        self.assertTrue(report.facts_to_record())

    def test_command_line(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cc.main([]), 0)
        self.assertIn("CANNOT CHECK", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cc.main(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(set(data["counts"]), set(cc.VERDICTS))

    def test_unreadable_file(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cc.main(["--system", "/nonexistent/kitt.toml"]), 2)

    def test_fail_exit_status(self) -> None:
        with open(ls.DEFAULT_SYSTEM, "rb") as f:
            data = tomllib.load(f)
        data = copy.deepcopy(data)
        for raw in data["links"]:
            if raw.get("to") == "power_leds":
                raw["resistor_ohm"] = 47.0
        report = cc.run_checks(ls.parse_system(data))
        self.assertEqual(report.count(cc.FAIL), 1)


class CirkittStaticSafetyTests(tlm.StaticSafetyTests):
    """Cirkitt's modules obey the same rules as KITT LINK's viewer: no serial, no command path,
    no device opened."""
    MODULES = ("cirkitt_wire.py", "cirkitt_checks.py", "cirkitt_model.py", "cirkitt_erc.py", "cirkitt_scene.py",
               "cirkitt_build.py", "cirkitt_inventory.py", "kitt_inventory.py", "cirkitt_edit.py", "cirkitt_toml.py",
               "cirkitt_editor_gui.py", "cirkitt_wirechecks.py", "cirkitt_mna.py", "cirkitt_circuit.py",
               "cirkitt_gui.py")
    # kitt_inventory.py is the device inventory's module, but KITT LINK imports it through Cirkitt, so it is
    # held to the same view-only rules here.

    def _trees(self):
        import ast
        for name in self.MODULES:
            source = (tlm.PI / name).read_text()
            yield name, source, ast.parse(source)


class CirkittLaunchSafetyTests(unittest.TestCase):
    """KITT LINK imports cirkitt_gui, so Cirkitt runs inside the viewer process. The viewer's launch check
    (test_link_debug.LaunchSafetyTests) covers only VIEWER_MODULES; this applies the same rules, with the
    same name lists, to Cirkitt's modules. Cirkitt starts no program and signals none: any new start or
    signal needs the owner's say-so."""
    LST = tld.LaunchSafetyTests
    MODULES = CirkittStaticSafetyTests.MODULES

    def calls(self, name: str):
        return self.LST.calls(self, name)

    def test_every_cirkitt_module_is_checked(self) -> None:
        # A new cirkitt_*.py must be added to MODULES, or it would skip the static and launch checks.
        on_disk = {p.name for p in tlm.PI.glob("cirkitt_*.py")}
        self.assertTrue(on_disk)
        self.assertLessEqual(on_disk, set(self.MODULES))

    def test_no_process_starts(self) -> None:
        starts = {(name, fn, func) for name in self.MODULES for fn, func, _ in self.calls(name)
                  if self.LST.last_name(func) in self.LST.STARTERS or func in self.LST.QUALIFIED}
        self.assertEqual(starts, set())

    def test_no_signals(self) -> None:
        signals = {(name, fn, func) for name in self.MODULES for fn, func, _ in self.calls(name)
                   if self.LST.last_name(func) in self.LST.SIGNALLERS}
        self.assertEqual(signals, set())

    def test_no_process_module_imports(self) -> None:
        for name in self.MODULES:
            for node in ast.walk(ast.parse((tlm.PI / name).read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    found = {a.name for a in node.names} & self.LST.PROCESS_MODULES
                elif isinstance(node, ast.ImportFrom):
                    found = {node.module} & self.LST.PROCESS_MODULES
                else:
                    continue
                self.assertEqual(found, set(), f"{name} imports {found}")


if __name__ == "__main__":
    unittest.main()
