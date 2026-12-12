"""Tests for Cirkitt's LIVE panel data (cirkitt_live.py): readings KITT LINK already holds, mapped onto
the wiring, and the reported-vs-predicted track current. Fed through KITT LINK's own MonitorState, as
the tap and usbmon would; no device, no hardware."""

import ast
import pathlib
import unittest
from types import SimpleNamespace

from services.pi_services import cirkitt_live as cl
from services.pi_services import cirkitt_model as cm
from services.pi_services import link_layout as lay
from services.pi_services import link_monitor as lm
from services.pi_services import link_system as ls

PI = pathlib.Path(cl.__file__).parent


def state_with(*lines):
    state = lm.MonitorState()
    state.layout = lay.LayoutState(lay.load_layout(lay.DEFAULT_LAYOUT))
    for ts, link, line in lines:
        state.ingest(lm.Event(ts=ts, link=link, dir="rx", line=line))
    return state


class LiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.wiring = cm.load_wiring()

    def test_nothing_heard_is_not_known(self) -> None:
        view = cl.snapshot(self.wiring, state_with(), 10.0, lm.fmt_age)
        self.assertEqual(view.places["bd20"].health, ls.WAITING)
        self.assertEqual(view.measured_amps, {})
        self.assertTrue(all(v == "NOT KNOWN" for v, _s, _t in view.compare))
        self.assertEqual(view.places["track_b1"].health, ls.UNWATCHED)       # a wiring-only item

    def test_occupancy_and_its_age(self) -> None:
        state = state_with((1.0, "rfid", "OCC B1 OCCUPIED"))
        fresh = cl.snapshot(self.wiring, state, 2.0, lm.fmt_age)
        self.assertEqual(fresh.places["bd20"].health, ls.OK)
        self.assertIn("OCCUPIED", fresh.places["bd20"].text)
        old = cl.snapshot(self.wiring, state, 60.0, lm.fmt_age)
        self.assertEqual(old.places["bd20"].health, ls.STALE)                # never shown as current

    def test_track_current_reported(self) -> None:
        state = state_with((1.0, "csb1", "<p1>"), (2.0, "csb1", "<* TRACK A NORMAL (after 20msec/20msec) 410mA *>"))
        view = cl.snapshot(self.wiring, state, 3.0, lm.fmt_age)
        self.assertEqual(view.measured_amps, {"A": 0.41})
        self.assertIn("410 mA", view.wires["W001"].text)
        a = next(c for c in view.compare if "track A" in c[1])
        self.assertEqual(a[0], "NOT KNOWN")                                  # nothing predicted: no draw recorded
        self.assertIn("410 mA", a[2])

    def test_reported_vs_predicted(self) -> None:
        state = state_with((2.0, "csb1", "<* TRACK A NORMAL (after 20msec/20msec) 410mA *>"))
        for predicted, verdict in ((0.40, "OK"), (1.50, "WARN")):
            flows = SimpleNamespace(error="", drive_amps={"csb1 TRACK_A_1/TRACK_A_2": predicted})
            view = cl.snapshot(self.wiring, state, 3.0, lm.fmt_age, flows)
            a = next(c for c in view.compare if "track A" in c[1])
            self.assertEqual(a[0], verdict, predicted)

    def test_wires_follow_their_links(self) -> None:
        view = cl.snapshot(self.wiring, state_with(), 1.0, lm.fmt_age)
        self.assertEqual(view.wires["W003"].health, ls.UNWATCHED)            # its link has no live key
        self.assertIn(view.wires["W001"].health, (ls.WAITING, ls.STALE, ls.OK))

    def test_rows_worst_first(self) -> None:
        view = cl.snapshot(self.wiring, state_with((1.0, "csb1", "<* TRACK A ALERT FAULT *>")), 2.0, lm.fmt_age)
        rows = cl.rows(self.wiring, view)
        self.assertEqual(rows[0][0], ls.FAULT)
        self.assertTrue(all(r[3].startswith("#") for r in rows))


class ViewOnlyTests(unittest.TestCase):
    def test_live_reads_memory_only(self) -> None:
        """No file, socket, serial or subprocess use at all in cirkitt_live: it only reads the state it is given."""
        tree = ast.parse((PI / "cirkitt_live.py").read_text())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(imported & {"socket", "serial", "subprocess", "os", "fcntl", "termios", "select"})
        calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertNotIn("open", calls)


if __name__ == "__main__":
    unittest.main()
