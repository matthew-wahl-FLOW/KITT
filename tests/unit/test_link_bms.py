"""Tests for the BMS-style System view's model (services/pi_services/link_bms.py): the join of
kitt-system devices with inventory items and equipment tags, the filters, focus, one step out, stubs,
the detail lines, the wire schedule and the drawing. Real kitt-system.toml and inventory.toml; made-up
tag rows (Equipment Tags' registry is not on main yet). No window, no device."""

import ast
import pathlib
import re
import sys
import types
import unittest
from unittest import mock

from services.pi_services import kitt_inventory as ki
from services.pi_services import link_bms as bms
from services.pi_services import link_system as ls

REPO = pathlib.Path(__file__).resolve().parents[2]
SYSTEM = ls.load_system()
ITEMS = ki.load().items

# Made-up tag rows in Equipment Tags' documented shape (kitt_tags.tag_rows()).
ROWS = (
    {"tag": "COLD-DOOR-01", "item": "fridge_door", "system": "delivery", "area": "COLD-01", "device": "fridge"},
    {"tag": "COLD-TEMP-01", "item": "fridge_temp", "system": "delivery", "area": "COLD-01", "device": "fridge"},
    {"tag": "LIFT-LIM-01", "item": "lift_limit_up", "system": "delivery", "area": "LIFT-01", "device": "lift"},
    {"tag": "DET-B3", "item": "det_b3", "system": "sensors", "area": "B3", "device": "detectors"},
    {"tag": "DET-B5", "item": "det_b5", "system": "sensors", "area": "B5", "device": "detectors"},
    {"tag": "MEGA-01", "item": "mega", "system": "controllers", "area": "ENC-01", "device": "mega"},
    {"tag": "OLD-01", "item": "loadcell", "system": "delivery", "area": "COLD-01", "retired": True},
    {"tag": "AC-01", "item": "mains_item", "title": "Mains", "kind": "power", "system": "power",
     "area": "ENC-01", "device": "mains"},
)
AREAS = {"COLD-01": "Fridge", "LIFT-01": "Track lift", "ENC-01": "Control enclosure", "B3": "Block B3"}


def groups(rows=ROWS):
    return bms.join(SYSTEM, ITEMS, rows, AREAS)


class JoinTests(unittest.TestCase):
    def test_inventory_items_join_their_devices(self) -> None:
        g = groups(())
        self.assertEqual(len(g.units_of("fridge")), 6)
        self.assertEqual(len(g.units_of("power_leds")), 3)
        self.assertEqual(g.units_of("mains"), [])
        self.assertEqual(g.systems_of("fridge"), {bms.UNASSIGNED})       # no tags yet: Unassigned
        self.assertEqual(g.areas_of("fridge"), set())

    def test_tag_rows_give_tag_system_and_area_per_unit(self) -> None:
        g = groups()
        self.assertEqual(sorted(g.tags_of("fridge")), ["COLD-DOOR-01", "COLD-TEMP-01"])
        self.assertEqual(len(g.units_of("fridge")), 6)                    # untagged units still listed
        self.assertEqual(g.systems_of("fridge"), {"delivery"})
        self.assertEqual(g.areas_of("detectors"), {"B3", "B5"})          # one device, units in two blocks
        self.assertEqual(g.tags_of("mains"), ["AC-01"])                   # a tag row with no inventory item yet
        self.assertEqual(g.area_title("COLD-01"), "Fridge (COLD-01)")
        self.assertEqual(g.area_title("B5"), "B5")

    def test_a_retired_tag_is_left_out(self) -> None:
        g = groups()
        self.assertNotIn("OLD-01", g.tags_of("loadcell"))
        self.assertEqual(g.systems_of("loadcell"), {bms.UNASSIGNED})

    def test_kinds_come_from_the_inventory_or_the_device(self) -> None:
        g = groups(())
        self.assertEqual(g.kinds_of(SYSTEM, "fridge"), {"sensors", "actuators"})   # door ... servo
        self.assertIn("lights", g.kinds_of(SYSTEM, "power_leds"))
        self.assertEqual(g.kinds_of(SYSTEM, "track_main"), {"track"})
        self.assertEqual(g.kinds_of(SYSTEM, "mains"), {"power"})

    def test_without_the_tag_registry_every_device_is_unassigned_and_it_says_why(self) -> None:
        with mock.patch.dict(sys.modules, {"services.pi_services.kitt_tags": None}):
            g = bms.load_groups(SYSTEM)
        self.assertIn("Unassigned", g.note)
        self.assertTrue(all(g.systems_of(d) == {bms.UNASSIGNED} for d in SYSTEM.devices))
        self.assertEqual(len(g.units_of("fridge")), 6)                    # the inventory is still read

    def test_a_broken_tag_registry_is_reported_not_mistaken_for_a_missing_one(self) -> None:
        broken = types.ModuleType("services.pi_services.kitt_tags")

        def fail():
            raise ImportError("a dependency is missing")

        broken.tag_rows, broken.areas = fail, dict
        with mock.patch.dict(sys.modules, {"services.pi_services.kitt_tags": broken}):
            note = bms.load_groups(SYSTEM).note
        self.assertIn("not read (a dependency is missing)", note)
        self.assertNotIn("not on this version", note)

    def test_the_tag_registry_is_used_when_it_is_there(self) -> None:
        fake = types.ModuleType("services.pi_services.kitt_tags")
        fake.tag_rows = lambda: list(ROWS)
        fake.areas = lambda: dict(AREAS)
        with mock.patch.dict(sys.modules, {"services.pi_services.kitt_tags": fake}):
            g = bms.load_groups(SYSTEM)
        self.assertEqual(g.note, "")
        self.assertEqual(g.systems_of("fridge"), {"delivery"})


class FilterTests(unittest.TestCase):
    def test_no_filter_shows_everything(self) -> None:
        v = bms.view(SYSTEM, groups(), bms.Filters())
        self.assertEqual((len(v.shown), len(v.links), v.stubs), (23, 27, []))

    def test_layers(self) -> None:
        g = groups()
        power = bms.view(SYSTEM, g, bms.Filters(layer="power"))
        self.assertTrue(power.links and all(l.kind == "power" for l in power.links))
        logic = bms.view(SYSTEM, g, bms.Filters(layer="logic"))
        self.assertTrue(logic.links and all(l.kind == "logic" for l in logic.links))
        self.assertEqual(len(power.links) + len(logic.links), 27)
        with self.assertRaises(ValueError):
            bms.view(SYSTEM, g, bms.Filters(layer="wires"))

    def test_systems_show_one_step_out_and_count_its_other_links(self) -> None:
        v = bms.view(SYSTEM, groups(), bms.Filters(systems=frozenset({"delivery"})))
        self.assertEqual(set(v.core), {"fridge", "lift"})
        self.assertEqual(v.neighbours, ["mega"])
        self.assertEqual(v.stubs, [])                       # their only link goes to the Mega, shown
        self.assertGreater(v.more["mega"], 3)              # the Mega's other links: counted, not drawn
        self.assertIn("elevator", v.kept)                   # a placeholder not in the system: still shown

    def test_focus_on_an_area(self) -> None:
        g = groups()
        v = bms.view(SYSTEM, g, bms.Filters(focus="B3"))
        self.assertEqual(v.core, ["detectors"])
        self.assertNotIn("pi", v.shown)                     # known devices elsewhere are left out
        self.assertEqual(bms.units_here(g, "detectors", "B3"), "1 of 5 units here (det_b3)")
        self.assertEqual(bms.units_here(g, "fridge", ""), "")
        self.assertIn("Block B3 (B3)", bms.view(SYSTEM, g, bms.Filters(focus="B3")).summary(bms.Filters(focus="B3"), g))

    def test_kinds_show_stubs_to_hidden_devices(self) -> None:
        v = bms.view(SYSTEM, groups(), bms.Filters(kinds=frozenset({"sensors"})))
        self.assertIn("fridge", v.core)
        self.assertEqual(v.neighbours, [])                  # kinds do not pull in neighbours
        self.assertIn(("fridge", "mega"), {(here, hidden) for _l, here, hidden in v.stubs})

    def test_status_and_find(self) -> None:
        g = groups()
        placeholders = bms.view(SYSTEM, g, bms.Filters(statuses=frozenset({ls.PLACEHOLDER})))
        self.assertIn("fridge", placeholders.core)
        self.assertNotIn("pi", placeholders.core)
        health = {"pi": ls.Health(ls.FAULT, "x")}
        self.assertEqual(bms.view(SYSTEM, g, bms.Filters(statuses=frozenset({ls.FAULT})), health).core, ["pi"])
        self.assertEqual(bms.view(SYSTEM, g, bms.Filters(find="cold-temp")).core, ["fridge"])     # by tag
        self.assertEqual(bms.view(SYSTEM, g, bms.Filters(find="Arduino")).core, ["mega"])
        nothing = bms.Filters(find="nothing like this")
        v = bms.view(SYSTEM, g, nothing)
        self.assertEqual(v.core, [])
        self.assertEqual(set(v.shown), set(v.kept))         # only the placeholders, never hidden
        self.assertIn("Nothing matches", v.summary(nothing, g))

    def test_placeholders_are_never_hidden_except_by_status(self) -> None:
        g = groups()
        lights = bms.Filters(kinds=frozenset({"lights"}))
        v = bms.view(SYSTEM, g, lights)
        self.assertIn("power_leds", v.core)
        for placeholder in ("fridge", "lift", "elevator", "loadcell"):
            self.assertIn(placeholder, v.kept)
        self.assertNotIn("pi", v.shown)
        self.assertIn("placeholders kept", v.summary(lights, g))
        self.assertTrue(all(here in v.core for _l, here, _h in v.stubs))      # kept ones add no stubs
        known = bms.view(SYSTEM, g, bms.Filters(statuses=frozenset({ls.OK})), {"pi": ls.Health(ls.OK, "")})
        self.assertEqual(known.shown, ["pi"])                # Status may leave them out

    def test_without_tags_systems_and_areas_say_why_they_cannot_narrow(self) -> None:
        g = bms.join(SYSTEM, ITEMS, (), {}, "equipment tags not on this version yet: every device is Unassigned")
        f = bms.Filters(systems=frozenset({"delivery"}))
        text = bms.view(SYSTEM, g, f).summary(f, g)
        self.assertIn("Nothing matches", text)
        self.assertIn("equipment tags not on this version yet", text)
        self.assertNotIn("equipment tags", bms.view(SYSTEM, g, bms.Filters()).summary(bms.Filters(), g))

    def test_every_link_at_a_shown_device_is_drawn_stubbed_or_counted(self) -> None:
        g = groups()
        for f in (bms.Filters(), bms.Filters(focus="B3"), bms.Filters(kinds=frozenset({"lights"})),
                  bms.Filters(systems=frozenset({"delivery"})), bms.Filters(find="fridge", layer="logic"),
                  bms.Filters(statuses=frozenset({ls.PLACEHOLDER}))):
            v = bms.view(SYSTEM, g, f)
            shown = set(v.shown)
            drawn = {id(l) for l in v.links} | {id(s[0]) for s in v.stubs}
            counted = dict(v.more)
            for link in SYSTEM.links:
                if link.kind not in bms.LAYER_LINKS[f.layer] or not ({link.src, link.dst} & shown):
                    continue
                if id(link) in drawn:
                    continue
                here = link.src if link.src in shown else link.dst
                self.assertGreater(counted.get(here, 0), 0, (f, link.src, link.dst))
                counted[here] -= 1
        focus = bms.Filters(focus="B3")
        svg = bms.render_svg(SYSTEM, g, focus, bms.view(SYSTEM, g, focus))
        fridge = svg.split('data-device="fridge"')[1].split("</g>")[0]
        self.assertIn("more hidden", fridge)                 # the kept fridge's link to the Mega is counted

    def test_link_totals_follow_the_layer_and_count_stubs(self) -> None:
        g = groups()
        power = bms.Filters(layer="power")
        self.assertIn("14 of 14 links", bms.view(SYSTEM, g, power).summary(power, g))
        sensors = bms.Filters(kinds=frozenset({"sensors"}))
        v = bms.view(SYSTEM, g, sensors)
        self.assertIn(f"(+{len(v.stubs)} to hidden devices)", v.summary(sensors, g))


class PanelAndScheduleTests(unittest.TestCase):
    def test_details_add_tag_system_area_and_units(self) -> None:
        g = groups()
        lines = bms.details(SYSTEM, g, "fridge", None, bms.Filters(focus="COLD-01"))
        text = [t for _s, t in lines]
        self.assertEqual(text[0], "Fridge")
        self.assertIn("COLD-DOOR-01, COLD-TEMP-01", text)
        self.assertIn("Delivery & ordering", text)
        self.assertIn("Fridge (COLD-01)", text)
        self.assertIn("UNITS (6)", text)
        self.assertTrue(any("COLD-DOOR-01" in t and "here" in t for t in text))
        self.assertIn("none yet (Equipment Tags)", [t for _s, t in bms.details(SYSTEM, groups(()), "pi", None)])

    def test_wire_numbers_stay_those_of_the_old_wiring_drawings(self) -> None:
        nums = bms.numbers(SYSTEM)
        for mode in ("power", "logic"):
            for number, link in ls.wire_numbers(SYSTEM, mode):
                self.assertEqual(nums[id(link)], number)

    def test_schedule_lists_drawn_and_stubbed_links_and_marks_the_selection(self) -> None:
        g = groups()
        v = bms.view(SYSTEM, g, bms.Filters(kinds=frozenset({"sensors"})))
        rows = bms.schedule_rows(SYSTEM, v, "fridge")
        self.assertEqual(len(rows), len(v.links) + len(v.stubs))
        fridge = [r for r in rows if "Fridge" in (r[1], r[2])]
        self.assertTrue(fridge and all(r[6] for r in fridge))         # bold
        self.assertTrue(all("hidden" in r[3] for r in fridge))
        self.assertEqual([r[0][0] for r in rows], sorted([r[0][0] for r in rows], key=lambda c: c != "P"))


class DrawingTests(unittest.TestCase):
    def test_drawing_shows_stubs_once_per_hidden_device_and_fades_neighbours(self) -> None:
        g = groups()
        f = bms.Filters(kinds=frozenset({"sensors"}))
        svg = bms.render_svg(SYSTEM, g, f, bms.view(SYSTEM, g, f), selected="fridge")
        self.assertEqual(svg.count('data-hidden="mega"') , len({h for h in re.findall(r'data-stub="(\w+)-mega-', svg)}))
        self.assertIn("→ Arduino Mega 2560 (hidden)", svg)
        self.assertNotIn('data-device="mega"', svg)
        f2 = bms.Filters(systems=frozenset({"delivery"}))
        svg2 = bms.render_svg(SYSTEM, g, f2, bms.view(SYSTEM, g, f2))
        self.assertRegex(svg2, r'data-device="mega" opacity="0.55"')
        self.assertIn("one step out", svg2)

    def test_the_view_box_holds_every_stub_label(self) -> None:
        g = groups()
        f = bms.Filters(kinds=frozenset({"sensors"}))
        svg = bms.render_svg(SYSTEM, g, f, bms.view(SYSTEM, g, f))
        x0, _y0, w, _h = (float(n) for n in re.search(r'viewBox="([^"]+)"', svg).group(1).split())
        for x, anchor, label in re.findall(r'<text x="(-?\d+)" y="-?\d+" font-size="10" fill="[^"]+" '
                                           r'text-anchor="(\w+)" data-hidden="\w+">([^<]+)<', svg):
            width = len(label) * bms.LABEL_CHAR
            left = float(x) - width if anchor == "end" else float(x)
            self.assertGreaterEqual(left, x0, label)
            self.assertLessEqual(left + width, x0 + w, label)

    def test_unrecorded_power_is_drawn_as_power_question_never_guessed(self) -> None:
        g = groups()
        self.assertIn("fridge", bms.no_power(SYSTEM, SYSTEM.devices))
        self.assertNotIn("mega", bms.no_power(SYSTEM, SYSTEM.devices))
        f = bms.Filters(find="fridge")
        svg = bms.render_svg(SYSTEM, g, f, bms.view(SYSTEM, g, f))
        self.assertIn('data-nopower="fridge"', svg)
        self.assertIn("power ?", svg)
        logic = bms.Filters(find="fridge", layer="logic")
        self.assertNotIn("data-nopower", bms.render_svg(SYSTEM, g, logic, bms.view(SYSTEM, g, logic)))

    def test_focus_here_shows_one_device_and_its_neighbours(self) -> None:
        g = groups()
        f = bms.Filters(only="fridge")
        v = bms.view(SYSTEM, g, f)
        self.assertEqual((v.core, v.neighbours), (["fridge"], ["mega"]))
        self.assertTrue(f.active)
        self.assertFalse(bms.Filters(layer="power").active)
        self.assertIn("Focused on one device", v.summary(f, g))

    def test_a_jump_shows_both_layers(self) -> None:
        f = bms.jump("ir")
        self.assertEqual((f.layer, f.only), ("both", "ir"))
        v = bms.view(SYSTEM, groups(), f)
        self.assertTrue(any(l.kind == "logic" for l in v.links))       # the IR sensors' wiring is logic only

    def test_clicks_land_on_what_is_drawn_in_either_mode(self) -> None:
        g = groups()
        v = bms.view(SYSTEM, g, bms.Filters(kinds=frozenset({"sensors"})))
        pi = SYSTEM.devices["pi"]
        self.assertIsNone(bms.hit(SYSTEM, v, pi.x + 5, pi.y + 5))                       # hidden
        self.assertEqual(bms.hit(SYSTEM, v, pi.x + 5, pi.y + 5, bms.DIM), "pi")           # drawn faint
        label = next(l for l in bms.stub_labels(SYSTEM, v) if l[0] == "mega")
        middle = ((label[1] + label[3]) / 2, (label[2] + label[4]) / 2)
        self.assertEqual(bms.hit(SYSTEM, v, *middle), "mega")
        mega = SYSTEM.devices["mega"]
        if not (mega.x <= middle[0] <= mega.x + mega.w and mega.y <= middle[1] <= mega.y + mega.h):
            self.assertIsNone(bms.hit(SYSTEM, v, *middle, filtered_out=bms.DIM))       # no stub labels drawn

    def test_filtered_out_items_hidden_by_default_or_dimmed_by_the_one_setting(self) -> None:
        g = groups()
        f = bms.Filters(only="fridge")
        v = bms.view(SYSTEM, g, f)
        self.assertEqual(bms.FILTERED_OUT, bms.HIDE)
        hidden = bms.render_svg(SYSTEM, g, f, v)
        self.assertNotIn('data-device="pi"', hidden)
        dimmed = bms.render_svg(SYSTEM, g, f, v, filtered_out=bms.DIM)
        self.assertIn(f'data-device="pi" opacity="{bms.DIM_OPACITY}"', dimmed)
        self.assertIn('data-device="fridge">', dimmed)                  # the chosen device: full strength
        self.assertNotIn("data-stub", dimmed)
        with mock.patch.object(bms, "FILTERED_OUT", bms.DIM):            # switching the setting is enough
            self.assertIn(f'data-device="pi" opacity="{bms.DIM_OPACITY}"', bms.render_svg(SYSTEM, g, f, v))

    def test_live_link_health_wire_numbers_and_legend(self) -> None:
        g = groups()
        f = bms.Filters()
        v = bms.view(SYSTEM, g, f)
        mega_link = next(l for l in SYSTEM.links if l.live == "mega")
        key = f'data-link="{mega_link.src}-{mega_link.dst}-{mega_link.kind}"'

        def line(svg):
            return next(l for l in svg.split("\n") if key in l)

        stale = bms.render_svg(SYSTEM, g, f, v, None, {"mega": ls.Health(ls.STALE, "silent")})
        self.assertIn('stroke-dasharray="2 3"', line(stale))           # not seen now: dotted, as on main
        waiting = bms.render_svg(SYSTEM, g, f, v, None, {"mega": ls.Health(ls.WAITING, "no report yet")})
        self.assertIn('stroke-dasharray="2 3"', line(waiting))         # no report yet: dotted too
        ok = bms.render_svg(SYSTEM, g, f, v, None, {"mega": ls.Health(ls.OK, "heard")})
        self.assertNotIn("stroke-dasharray", line(ok))
        nums = bms.numbers(SYSTEM)
        for link in v.links:                                            # every drawn wire has its number
            self.assertIn(f'data-wire="{nums[id(link)]}"', ok)
        self.assertIn('data-legend="bms"', ok)
        self.assertIn("dotted: its board link is not seen now", ok)
        power = bms.Filters(layer="power")
        legend = bms.legend_rows("power")
        self.assertNotIn("logic / data", [text for _c, _s, text in legend])
        svg = bms.render_svg(SYSTEM, g, power, bms.view(SYSTEM, g, power))
        _x0, y0, _w, h = (float(n) for n in re.search(r'viewBox="([^"]+)"', svg).group(1).split())
        last = max(float(y) for y in re.findall(r'<text x="-?\d+" y="(-?\d+)" font-size="11" fill="#202020">', svg))
        self.assertLessEqual(last, y0 + h)                              # the key fits in the picture

    def test_nothing_matches_and_hit(self) -> None:
        g = groups()
        f = bms.Filters(statuses=frozenset({ls.FAULT}))                    # nothing is at fault
        self.assertIn("Nothing matches", bms.render_svg(SYSTEM, g, f, bms.view(SYSTEM, g, f)))
        v = bms.view(SYSTEM, g, bms.Filters())
        mega = SYSTEM.devices["mega"]
        self.assertEqual(bms.hit(SYSTEM, v, mega.x + 5, mega.y + 5), "mega")
        stubbed = bms.view(SYSTEM, g, bms.Filters(kinds=frozenset({"sensors"})))
        label = next(l for l in bms.stub_labels(SYSTEM, stubbed) if l[0] == "mega")
        self.assertEqual(bms.hit(SYSTEM, stubbed, (label[1] + label[3]) / 2, (label[2] + label[4]) / 2), "mega")
        hidden = bms.view(SYSTEM, g, bms.Filters(find="fridge"))
        pi = SYSTEM.devices["pi"]
        self.assertIsNone(bms.hit(SYSTEM, hidden, pi.x + 5, pi.y + 5))


class ViewOnlyTests(unittest.TestCase):
    NEVER = {"cirkitt_edit", "cirkitt_editor_gui", "cirkitt_test", "cirkitt_test_gui", "cirkitt_gui"}

    def test_never_imports_cirkitt_editing_or_test_modules(self) -> None:
        tree = ast.parse((REPO / "services" / "pi_services" / "link_bms.py").read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names |= {a.name for a in node.names} | {(node.module or "").rsplit(".", 1)[-1]}
            elif isinstance(node, ast.Import):
                names |= {a.name.rsplit(".", 1)[-1] for a in node.names}
        self.assertFalse(names & self.NEVER, names & self.NEVER)
        self.assertNotIn("importlib", names)


if __name__ == "__main__":
    unittest.main()
