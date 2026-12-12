"""Tests for Cirkitt Designer's wiring level: the parts library, the wiring files
(cirkitt_model.py) and the electrical rules check (cirkitt_erc.py). Text only, no hardware."""

import contextlib
import io
import pathlib
import tempfile
import unittest

from services.pi_services import cirkitt_erc as ce
from services.pi_services import cirkitt_model as cm
from services.pi_services import link_system as ls


def part(ident, pins, bridges=()):
    return cm.parse_part({"id": ident, "title": ident, "bridges": [list(b) for b in bridges],
                          "pins": [{"name": n, "type": t} for n, t in pins]}, ident)


PARTS = {p.id: p for p in (
    part("psu", [("V_POS", "power_out"), ("V_NEG", "passive")]),
    part("board", [("VIN", "power_in"), ("GND", "passive"), ("D2", "bidirectional"), ("IN", "input"),
                   ("OUT", "output"), ("NC", "no_connect")]),
    part("detector", [("GND", "passive"), ("LOGIC", "open_collector"), ("SENSE_IN", "passive"),
                      ("SENSE_OUT", "passive")], bridges=[("SENSE_IN", "SENSE_OUT")]),
    part("rail", [("RAIL", "passive")]),
    part("resistor", [("1", "passive"), ("2", "passive")]),
)}


def system() -> ls.System:
    def dev(ident, y, kind="controller"):
        return {"id": ident, "title": ident.upper(), "kind": kind, "status": "known", "x": 20, "y": y}
    return ls.parse_system({
        "schema_version": 1, "title": "t", "width": 400, "height": 600,
        "devices": [dev("psu", 60, "power"), dev("mega", 140), dev("det", 220, "sensor"), dev("track", 300, "track")],
        "links": [{"from": "psu", "to": "mega", "kind": "power", "name": "12 V", "label": "12 V", "status": "known"},
                  {"from": "track", "to": "det", "kind": "power", "name": "feed", "label": "feed", "status": "known"},
                  {"from": "mega", "to": "det", "kind": "logic", "name": "in", "label": "in", "status": "known"}],
    })


def wiring(wires, places=None):
    places = places if places is not None else [
        {"id": "psu", "part": "psu", "ref": "PS1"},
        {"id": "mega", "part": "board", "ref": "U1"},
        {"id": "det", "part": "detector", "ref": "U2"},
        {"id": "track", "part": "rail", "ref": "TR1"},
        {"id": "blk", "title": "Block rail", "part": "rail", "ref": "TR2"},
        {"id": "r1", "title": "Pull-up", "part": "resistor", "ref": "R1"},
    ]
    data = {"schema_version": 1, "place": places,
            "wires": [dict(zip(("id", "from", "to"), w[:3]), **(w[3] if len(w) > 3 else {})) for w in wires]}
    return cm.parse_wiring(system(), PARTS, [("bench.toml", data)])


def levels(findings, rule):
    return [f.level for f in findings if f.rule == rule]


class PartsLibraryTests(unittest.TestCase):
    def test_every_part_loads(self) -> None:
        parts = cm.load_parts()
        for ident in ("ex-csb1", "nce-bd20", "arduino-mega-2560", "grove-rfid-125khz", "raspberry-pi-5",
                      "track-section", "rail-section", "resistor", "led", "psu-dc"):
            self.assertIn(ident, parts)
        mega = parts["arduino-mega-2560"]
        self.assertEqual(sum(1 for p in mega.pins if p.name.startswith("D")), 54)
        self.assertEqual(mega.pin("D24").i_max_a, 0.020)
        self.assertEqual(parts["nce-bd20"].pin("LOGIC").type, "open_collector")
        self.assertEqual(parts["nce-bd20"].bridges, (("SENSE_IN", "SENSE_OUT"),))

    def test_bad_parts_are_refused(self) -> None:
        for bad in ({"pins": []}, {"pins": [{"name": "A", "type": "wobbly"}]},
                    {"pins": [{"name": "A", "type": "input"}, {"name": "A", "type": "input"}]},
                    {"pins": [{"name": "A", "type": "input"}], "bridges": [["A", "B"]]}):
            with self.assertRaises(cm.ModelError, msg=str(bad)):
                cm.parse_part({"id": "x", "title": "x", **bad}, "x")

    def test_wrong_shapes_are_model_errors(self) -> None:
        """A malformed file is a ModelError (shown as such), never an AttributeError (review of PR 66)."""
        with self.assertRaises(cm.ModelError):
            cm.parse_part({"id": "x", "title": "x", "pins": ["GND"]}, "x")
        with self.assertRaises(cm.ModelError):
            cm.parse_part({"id": "x", "title": "x", "pins": {"name": "A", "type": "input"}}, "x")
        with self.assertRaises(cm.ModelError):
            cm.parse_part({"id": "x", "title": "x", "pins": [{"name": "A", "type": "input"}], "bridges": "A"}, "x")
        for data in ({"schema_version": 1, "wires": {"id": "W1"}}, {"schema_version": 1, "place": ["csb1"]},
                     {"schema_version": 1, "wires": [{"id": "W1", "from": "a:b", "to": "c:d"}, "W2"]}):
            with self.assertRaises(cm.ModelError, msg=str(data)):
                cm.parse_wiring(system(), PARTS, [("bad.toml", data)])

    def test_part_id_must_match_its_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "good.toml").write_text('id = "other"\ntitle = "t"\n[[pins]]\nname = "A"\ntype = "input"\n')
            with self.assertRaises(cm.ModelError):
                cm.load_parts(pathlib.Path(tmp))


class WiringFileTests(unittest.TestCase):
    def test_bad_wiring_is_refused(self) -> None:
        cases = (
            ([("W1", "mega:VIN", "nowhere:X")], None),
            ([("W1", "mega:VIN", "psu:NOPE")], None),
            ([("W1", "mega-VIN", "psu:V_POS")], None),
            ([("W1", "mega:VIN", "psu:V_POS"), ("W1", "mega:GND", "psu:V_NEG")], None),
            ([("W1", "mega:VIN", "psu:V_POS", {"awg": 23})], None),
            ([("W1", "mega:VIN", "psu:V_POS", {"link": "psu -> track"})], None),
            ([("W1", "mega:VIN", "psu:V_POS", {"status": "maybe"})], None),
            ([], [{"id": "a", "part": "psu", "ref": "X1", "title": "A"}, {"id": "b", "part": "psu", "ref": "X1", "title": "B"}]),
            ([], [{"id": "a", "part": "nothing", "ref": "X1", "title": "A"}]),
            ([], [{"id": "a", "part": "psu", "ref": "X1"}]),          # not a system device, so it needs a title
            ([], [{"id": "mega", "part": "board", "ref": "U1", "pullups": ["D99"]}]),
            ([], [{"id": "mega", "part": "board", "ref": "U1", "status": "verified"}]),   # stage is the inventory's
        )
        for wires, places in cases:
            with self.assertRaises(cm.ModelError, msg=str((wires, places))):
                wiring(wires, places)

    def test_system_devices_take_their_title_and_status(self) -> None:
        w = wiring([])
        self.assertEqual(w.places["mega"].title, "MEGA")
        self.assertTrue(w.places["mega"].system)
        self.assertFalse(w.places["blk"].system)
        self.assertEqual(w.places["blk"].status, ls.PLACEHOLDER)

    def test_nets_follow_wires_and_bridges(self) -> None:
        w = wiring([("W1", "track:RAIL", "det:SENSE_IN", {"net": "DCC"}),
                    ("W2", "det:SENSE_OUT", "blk:RAIL", {"net": "DCC"}),
                    ("W3", "psu:V_POS", "mega:VIN")])
        nets = {n.name: n for n in w.nets()}
        self.assertEqual(set(nets["DCC"].pins), {("track", "RAIL"), ("det", "SENSE_IN"), ("det", "SENSE_OUT"),
                                                  ("blk", "RAIL")})
        self.assertEqual(nets["DCC"].wires, ("W1", "W2"))
        self.assertIn("N?mega:VIN", nets)


class ErcTests(unittest.TestCase):
    def test_a_clean_bench(self) -> None:
        w = wiring([("W1", "psu:V_POS", "mega:VIN", {"net": "12V", "link": "psu -> mega"}),
                    ("W2", "psu:V_NEG", "mega:GND", {"net": "GND", "link": "psu -> mega"}),
                    ("W3", "det:LOGIC", "mega:D2", {"net": "OCC"}),
                    ("W4", "det:GND", "mega:GND", {"net": "GND"})],
                   places=[{"id": "psu", "part": "psu", "ref": "PS1"},
                           {"id": "mega", "part": "board", "ref": "U1", "pullups": ["D2"]},
                           {"id": "det", "part": "detector", "ref": "U2"}])
        findings = ce.run_erc(w)
        self.assertFalse([f for f in findings if f.level in (ce.ERROR, ce.WARN)], findings)
        self.assertEqual(levels(findings, "pull-up"), [ce.OK])
        self.assertEqual(levels(findings, "link detail"), [ce.OK, ce.INFO])

    def test_open_collector_without_pull_up(self) -> None:
        findings = ce.run_erc(wiring([("W1", "det:LOGIC", "mega:D2", {"net": "OCC"})]))
        self.assertEqual(levels(findings, "pull-up"), [ce.WARN])
        findings = ce.run_erc(wiring([("W1", "det:LOGIC", "mega:D2", {"net": "OCC"}),
                                      ("W2", "r1:1", "mega:D2", {"net": "OCC"})]))
        self.assertEqual(levels(findings, "pull-up"), [ce.OK])

    def test_fights_and_floating(self) -> None:
        findings = ce.run_erc(wiring([("W1", "psu:V_POS", "mega:OUT", {"net": "X"})]))
        self.assertEqual(levels(findings, "two outputs"), [ce.ERROR])
        findings = ce.run_erc(wiring([("W1", "mega:IN", "track:RAIL")]))
        self.assertEqual(levels(findings, "floating input"), [ce.WARN])
        findings = ce.run_erc(wiring([("W1", "mega:VIN", "track:RAIL")]))
        self.assertEqual(levels(findings, "no supply"), [ce.WARN])
        findings = ce.run_erc(wiring([("W1", "mega:NC", "track:RAIL")]))
        self.assertEqual(levels(findings, "no-connect"), [ce.ERROR])
        findings = ce.run_erc(wiring([("W1", "mega:GND", "mega:GND")]))
        self.assertEqual(levels(findings, "wire"), [ce.ERROR])

    def test_two_supplies_on_one_net(self) -> None:
        places = [{"id": "psu", "part": "psu", "ref": "PS1"}, {"id": "mega", "part": "psu", "ref": "PS2"}]
        findings = ce.run_erc(wiring([("W1", "psu:V_POS", "mega:V_POS")], places))
        self.assertEqual(levels(findings, "two supplies"), [ce.ERROR])

    def test_one_net_one_name(self) -> None:
        findings = ce.run_erc(wiring([("W1", "track:RAIL", "det:SENSE_IN", {"net": "A"}),
                                      ("W2", "det:SENSE_OUT", "blk:RAIL", {"net": "B"})]))
        self.assertEqual(levels(findings, "net name"), [ce.ERROR])

    def test_wires_must_join_the_link_they_detail(self) -> None:
        findings = ce.run_erc(wiring([("W1", "track:RAIL", "blk:RAIL", {"link": "track -> det"})]))
        self.assertIn(ce.ERROR, levels(findings, "link detail"))
        findings = ce.run_erc(wiring([("W1", "track:RAIL", "det:SENSE_IN", {"link": "track -> det"})]))
        self.assertEqual(levels(findings, "link detail")[0], ce.OK)


class RealFileTests(unittest.TestCase):
    def test_test_track_wiring(self) -> None:
        w = cm.load_wiring()
        self.assertIn("test-track.toml", w.files)
        findings = ce.run_erc(w)
        self.assertFalse([f for f in findings if f.level == ce.ERROR], findings)
        # Only the track-power lamp's wires are known (confirmed working, owner 2026-12-12); the rest are drafts.
        known = {wire.id for wire in w.wires if wire.status != ls.PLACEHOLDER}
        lamp = {wire.id for wire in w.wires
                if any(w.places[end[0]].of == "power_leds" for end in (wire.a, wire.b))}
        self.assertEqual(known, lamp)
        self.assertEqual(len(lamp), 9)
        # The Mega is placed (kitt_mega's pin map, PR 64), with the BD20's output on its pulled-up D24.
        self.assertIn("D24", w.places["mega"].pullups)
        self.assertTrue(any({w2.a, w2.b} == {("bd20", "LOGIC"), ("mega", "D24")} for w2 in w.wires))

    def test_command_line(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = ce.main(["--nets"])
        self.assertIn("TRACK_A_2", out.getvalue())
        # 1 exactly when an ERROR is listed (the inventory cross-checks run on the real files too).
        self.assertEqual(status, 1 if "== ERROR" in out.getvalue() else 0)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ce.main(["--system", "/nonexistent/kitt.toml"]), 2)


if __name__ == "__main__":
    unittest.main()
