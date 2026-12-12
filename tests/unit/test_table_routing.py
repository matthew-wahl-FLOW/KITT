"""Test table wiring routes (services/pi_services/table_routing.py): data, checks, drawing. No hardware."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from services.pi_services import cirkitt_checks as cc
from services.pi_services import table_routing as tr

HEAD = """
schema_version = 1
[rules]
keep_apart_in = 3.0
cross_tolerance_deg = 10.0
service_loop_in = 4.0
dcc_trip_a = 5.0
[[groups]]
id = "dcc"
title = "DCC"
draw = "#C0392B"
net = "dcc"
[[groups]]
id = "logic"
title = "Logic"
draw = "#1F5FBF"
net = "logic"
volts = 5.0
"""


def run(ident, group, path, awg=16, extra=""):
    return f"""
[[runs]]
id = "{ident}"
group = "{group}"
title = "{ident}"
path = {path}
awg = {awg}
conductors = ["a", "b"]
colour = "red/black"
status = "placeholder"
{extra}
"""


def load_text(text):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "r.toml"
        f.write_text(text)
        return tr.load(f)


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.routing = tr.load()

    def test_every_run_is_a_placeholder_until_the_owner_confirms(self):
        # Nothing on the real table has been measured yet: flip this test when the owner confirms runs.
        self.assertTrue(all(r.status == "placeholder" for r in self.routing.runs))

    def test_no_check_fails_and_dcc_and_logic_stay_apart(self):
        checks = tr.check_all(self.routing)
        self.assertFalse([c for c in checks if c.verdict in (cc.FAIL, cc.WARN)])
        self.assertEqual(tr.worst(tr.check_separation(self.routing)), cc.OK)

    def test_dcc_runs_fit_the_csb1_terminals(self):
        for r in self.routing.runs:
            if self.routing.groups[r.group].net == "dcc" and not tr.is_route(r):
                self.assertTrue(16 <= r.awg <= 28, r.id)

    def test_svg_is_up_to_date(self):
        self.assertEqual(tr.DEFAULT_SVG.read_text(), tr.render_svg(self.routing),
                         "run: python3 -m services.pi_services.table_routing --write")

    def test_svg_says_it_is_a_proposal(self):
        svg = tr.render_svg(self.routing)
        ET.fromstring(svg)
        self.assertIn("DO NOT WIRE FROM THIS", svg)
        self.assertIn("NOT MEASURED", svg)


class GeometryTests(unittest.TestCase):
    def test_branch_length_adds_the_parent_share_and_both_loops(self):
        r = load_text(HEAD + run("A", "logic", "[[0, 0], [10, 0]]", 22)
                      + run("B", "logic", "[[4, 0], [4, 6]]", 22, 'continues = "A"'))
        self.assertAlmostEqual(tr.run_length_in(r, r.run("B")), 4 + 6 + 8)
        self.assertAlmostEqual(tr.run_length_in(r, r.run("A")), 10 + 8)

    def test_right_angle_crossing_is_ok(self):
        r = load_text(HEAD + run("D", "dcc", "[[0, 5], [20, 5]]") + run("L", "logic", "[[10, 0], [10, 10]]", 22))
        self.assertEqual(tr.worst(tr.check_separation(r)), cc.OK)

    def test_slanted_crossing_warns(self):
        r = load_text(HEAD + run("D", "dcc", "[[0, 5], [20, 5]]") + run("L", "logic", "[[0, 0], [20, 10]]", 22))
        self.assertEqual([c.check for c in tr.check_separation(r)], ["crossing"])

    def test_parallel_too_close_warns(self):
        r = load_text(HEAD + run("D", "dcc", "[[0, 5], [20, 5]]") + run("L", "logic", "[[0, 7], [20, 7]]", 22))
        checks = tr.check_separation(r)
        self.assertEqual([c.check for c in checks], ["separation"])
        self.assertIn("2.0 in apart", checks[0].text)


class BundleTests(unittest.TestCase):
    SPINE = """
[[runs]]
id = "SP"
group = "logic"
title = "spine"
path = [[0, 0], [40, 0]]
status = "placeholder"
"""

    def test_cables_tied_along_a_spine_derate_together(self):
        r = load_text(HEAD + self.SPINE
                      + run("A", "logic", "[[10, 0], [10, 9]]", 22, 'continues = "SP"\ncarrying = 2')
                      + run("B", "logic", "[[30, 0], [30, 9]]", 22, 'continues = "SP"\ncarrying = 2'))
        self.assertEqual(tr.shared_bundle(r, r.run("A")), 4)
        (c,) = tr.check_run(r, r.run("A"))
        self.assertIn("4 running together", c.text)
        (spine,) = tr.check_run(r, r.run("SP"))
        self.assertEqual(spine.verdict, tr.INFO)

    def test_a_cable_continued_is_not_counted_twice(self):
        r = load_text(HEAD + run("N", "dcc", "[[0, 0], [10, 0]]", 16)
                      + run("E", "dcc", "[[10, 0], [20, 0]]", 16, 'continues = "N"'))
        self.assertEqual(tr.shared_bundle(r, r.run("E")), 2)

    def test_each_route_leaves_by_a_downspout_of_its_own_group(self):
        r = tr.load()
        exits = {tuple(e["at"]): e["group"] for e in r.enclosure.get("exits", [])}
        for run in r.runs:
            if not run.continues and tuple(run.path[0]) in exits:
                self.assertEqual(exits[tuple(run.path[0])], run.group, run.id)
        self.assertEqual(tr.shared_bundle(r, r.run("DCC-N")), 9)

    def test_proposal_servo_leads_count_all_four(self):
        r = tr.load()
        self.assertEqual(tr.shared_bundle(r, r.run("S-T2")), 8)


class CheckTests(unittest.TestCase):
    def test_long_thin_dcc_run_fails_at_trip_current(self):
        r = load_text(HEAD + run("D", "dcc", "[[0, 0], [400, 0]]", 24))
        verdicts = {c.check: c.verdict for c in tr.check_run(r, r.run("D"))}
        self.assertEqual(verdicts["drop at trip current"], cc.FAIL)

    def test_unknown_current_is_never_guessed(self):
        r = load_text(HEAD + run("L", "logic", "[[0, 0], [40, 0]]", 22))
        (c,) = tr.check_run(r, r.run("L"))
        self.assertEqual(c.verdict, cc.CANNOT)
        self.assertIn("carries up to", c.text)

    def test_known_logic_current_is_checked(self):
        r = load_text(HEAD + run("L", "logic", "[[0, 0], [40, 0]]", 22, "current_a = 0.1"))
        verdicts = {c.check: c.verdict for c in tr.check_run(r, r.run("L"))}
        self.assertEqual(verdicts, {"gauge vs current": cc.OK, "voltage drop": cc.OK})

    def test_bad_data_is_refused(self):
        with self.assertRaises(tr.RoutingError):
            load_text(HEAD + run("L", "nope", "[[0, 0], [1, 0]]"))
        with self.assertRaises(tr.RoutingError):
            load_text(HEAD + run("L", "logic", "[[0, 0], [1, 0]]", 22, 'continues = "X"'))
        with self.assertRaises(tr.RoutingError):
            load_text(HEAD + run("L", "logic", "[[0, 0], [1, 0]]", 22).replace("placeholder", "maybe"))


if __name__ == "__main__":
    unittest.main()
