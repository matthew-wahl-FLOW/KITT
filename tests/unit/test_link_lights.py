"""Tests for the lights on KITT LINK's Sensors tab (services/pi_services/link_lights.py): the track-power
lamp from the Mega's own answers (live, last known, unknown), the inventory's lights by stage, and the
planned placeholders. Made-up lines and items; no window, no device."""

import types
import unittest

from services.pi_services import link_layout as lay
from services.pi_services import link_lights as ll
from services.pi_services import link_monitor as lm
from services.pi_services import link_sensors as lsn
from services.pi_services import link_xref as lx


def state(*lines):
    """A MonitorState fed (dir, line, ts) on the Mega link."""
    st = lm.MonitorState()
    st.layout = lay.LayoutState(lay.load_layout(lay.DEFAULT_LAYOUT))
    for direction, line, ts in lines:
        st.ingest(lm.Event(ts=ts, link="rfid", dir=direction, line=line))
    return st


def lamp(st, now):
    return next(r for r in lsn.sensor_rows(st, now, lm.fmt_age) if r.key == ll.LAMP_KEY)


def item(ident, title, stage="planned", board="mega", kind="light", notes=()):
    return types.SimpleNamespace(id=ident, title=title, stage=stage, board=board, kind=kind, pins=(), notes=notes)


class LampTests(unittest.TestCase):
    def test_lines(self) -> None:
        self.assertEqual(ll.lamp_reading("OK blink"), "blink")
        self.assertTrue(ll.is_watchdog("WATCHDOG flash"))
        self.assertIsNone(ll.lamp_reading("OK sometimes"))
        self.assertEqual(ll.lamp_letter("R"), "R")
        self.assertIsNone(ll.lamp_letter("?"))

    def test_live_from_the_megas_answer_not_from_the_letter(self) -> None:
        row = lamp(state(("tx", "G", 10.0), ("rx", "OK green", 10.1)), 12.0)
        self.assertEqual((row.health, row.now), (lsn.OK, "green steady: track power on"))
        self.assertTrue(any("Last letter shown by mega_feed: G" in d for d in row.details))
        asked_only = lamp(state(("tx", "G", 10.0)), 12.0)
        self.assertEqual(asked_only.health, lsn.WAITING)              # asked is not shown as lit
        self.assertIn("no answer seen", asked_only.now)

    def test_an_unchanged_answer_stays_live_while_the_mega_is_heard(self) -> None:
        # mega_feed shows "OK green" once; the Mega keeps answering, and other lines keep coming.
        st = state(("rx", "OK green", 10.0))
        for t in range(11, 60):
            st.ingest(lm.Event(ts=float(t), link="rfid", dir="rx", line="OCC B1 CLEAR"))
        self.assertEqual(lamp(st, 60.0).health, lsn.OK)
        silent = lamp(st, 60.0 + ll.LAMP_LIVE_S + 30)                 # then the Mega's link goes quiet
        self.assertEqual(silent.health, lsn.STALE)
        self.assertTrue(silent.now.startswith("last known (the Mega silent for"))

    def test_a_ready_a_link_drop_or_the_watchdog_makes_it_unknown(self) -> None:
        for line, direction, words in (("READY kitt_mega 1 occ B1:24", "rx", "said READY"),
                                       ("", "linkdown", "went down"), ("/dev/ttyACM0", "close", "closed"),
                                       ("WATCHDOG flash", "rx", "watchdog")):
            st = state(("rx", "OK green", 10.0), (direction, line, 50.0), ("rx", "OCC B1 CLEAR", 51.0))
            row = lamp(st, 52.0)
            self.assertEqual(row.health, lsn.WAITING, line)
            self.assertIn(words, row.now)
        self.assertNotIn("restarted", lamp(state(("rx", "READY kitt_mega 1", 5.0)), 6.0).now)   # may be a "?" answer
        back = state(("rx", "OK green", 10.0), ("rx", "WATCHDOG flash", 20.0), ("rx", "OK red", 21.0))
        self.assertEqual(lamp(back, 22.0).now, "red steady: track power off")     # a new answer: current again

    def test_through_mega_feeds_real_relay(self) -> None:
        """Lines go through mega_feed.LampRelay.mega_line, as mega_feed shows them, into KITT LINK."""
        from services.pi_services import mega_feed as mf

        clock = [100.0]
        relay = mf.LampRelay(None, clock=lambda: clock[0])
        st = state()

        def mega(line: str, t: float) -> None:
            clock[0] = t
            if relay.mega_line(line):
                st.ingest(lm.Event(ts=t, link="rfid", dir="rx", line=line))

        mega("READY kitt_mega 1 occ B1:24 rfid serial2:17 lamp 33,32,31", 100.0)
        for t in range(101, 131):                                      # the Mega answers every second
            mega("OK green", float(t))
            mega("OCC B1 CLEAR", float(t) + 0.5)
        self.assertEqual(lamp(st, 130.6).health, lsn.OK)               # shown once, still current at 30 s
        mega("WATCHDOG flash", 131.0)
        for t in range(132, 140):                                      # letters resume: "OK green" again
            mega("OK green", float(t))                                 # ... which mega_feed does not show
            mega("OCC B1 CLEAR", float(t) + 0.5)
        row = lamp(st, 139.6)
        self.assertEqual(row.health, lsn.WAITING)                      # unknown, never "watchdog" as if current
        self.assertIn("watchdog", row.now)
        mega("OK red", 140.0)                                          # a change is shown
        self.assertEqual(lamp(st, 140.5).now, "red steady: track power off")

    def test_nothing_seen_is_unknown(self) -> None:
        row = lamp(state(), 5.0)
        self.assertEqual(row.health, lsn.WAITING)
        self.assertIn("unknown", row.now)


class OtherLightsTests(unittest.TestCase):
    def test_inventory_lights_by_stage(self) -> None:
        items = [item("lamp_green", "Track-power lamp, green LED"), item("signal_heads", "Block signal lamps", board="?"),
                 item("street_1", "Hut street lamp 1", stage="installed"), item("beacon", "Beacon", stage="confirmed")]
        rows = {r.key: r for r in ll.light_rows(0.0, lm.fmt_age, ll._NoReadings(), items, [])}
        self.assertNotIn("light:lamp_green", rows)                      # part of the lamp row
        self.assertEqual((rows["light:signal_heads"].health, rows["light:signal_heads"].where),
                         (ll.NOT_BUILT, "board not chosen"))
        self.assertIn("CROR", " ".join(rows["light:signal_heads"].details))
        self.assertEqual(rows["light:street_1"].now, "not commissioned (installed)")
        self.assertEqual(rows["light:beacon"].health, ll.UNREADABLE)
        self.assertNotIn("light:hut_lamps", rows)                       # the inventory covers the street lamps
        self.assertIn("light:pi_temp_bar", rows)

    def test_planned_placeholders_name_their_source_and_go_once_listed(self) -> None:
        blocks = [("west_curve", "B1 west curve"), ("east_curve", "B2 east curve")]
        rows = {r.key: r for r in ll.light_rows(0.0, lm.fmt_age, ll._NoReadings(), [], blocks)}
        self.assertIn("PR 109", rows["light:pi_temp_bar"].now)
        self.assertEqual(rows["light:occ:west_curve"].name, "B1 west curve occupancy lights (1-5)")
        self.assertTrue(all(r.health == ll.NOT_BUILT for k, r in rows.items() if k != ll.LAMP_KEY))
        listed = [item("block_light_b1", "Block occupancy lights B1"), item("pi_temp_led_1", "Pi temperature LED 1")]
        keys = {r.key for r in ll.light_rows(0.0, lm.fmt_age, ll._NoReadings(), listed, blocks)}
        self.assertFalse(any(k.startswith("light:occ:") for k in keys))
        self.assertNotIn("light:pi_temp_bar", keys)


class SensorsTabTests(unittest.TestCase):
    def test_lights_are_their_own_group_with_an_index_entry(self) -> None:
        rows = [r for r in lsn.sensor_rows(state(), 1.0, lm.fmt_age) if r.key.startswith("light:")]
        self.assertTrue(rows)
        self.assertEqual({lx.group_for(r.key) for r in rows}, {"lights"})
        self.assertIn(("lights", "Lights"), lx.GROUPS)
        index = lx.build()
        for r in rows:
            self.assertIn(r.key, index.specs)
            self.assertEqual(index.specs[r.key].group, "lights")


if __name__ == "__main__":
    unittest.main()
