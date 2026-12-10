"""Unit tests for the dispatch map, dispatcher, and serial command layer.

No hardware, no network, no real serial port. SerialTransport is tested unarmed (it must not open
or write anything) and on a pseudo-terminal pair from os.openpty(), which is not a device. Dispatcher
tests run on DryRunTransport with a fake clock, or on ArmedDouble, an armed SerialTransport that
never opens a port.
"""

import contextlib
import dataclasses
import io
import logging
import os
import pathlib
import select
import tempfile
import unittest

from services.pi_services import dccex_serial as dcc
from services.pi_services import dispatch_map as dm
from services.pi_services import dispatcher as dp

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLE_MAP = REPO / "services" / "dispatch" / "map.example.toml"
SKETCH = REPO / "kitt" / "ex-csb1" / "myAutomation.ino"
SIGNOFF = "2026-12-07 Alice + Bob"

QUIET = logging.getLogger("kitt.test.dispatch")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False


class FakeClock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def map_data(verified: bool = False, signoff: str = "") -> dict:
    """A small map in the same shape as the example. Automation targets are enabled only when verified."""
    return {
        "schema_version": 1,
        "site": {
            "csb1_port": "/dev/kitt/csb1-serial",
            "csb1_baud": 115200,
            "command_timeout_s": 5,
            "heartbeat_interval_s": 10,
            "heartbeat_stale_s": 30,
            "confirm_timeout_s": 120,
            "request_ttl_s": 300,
            "live_signoff": signoff,
            "automation_start_verified": verified,
        },
        "blocks": {
            "main_loop": {"ex_id": 1},
            "staging_siding": {"ex_id": 2},
            "delivery_spur": {"ex_id": 3},
        },
        "sensors": {
            "loop_exit": {"vpin": 40},
            "staging_exit": {"vpin": 41},
            "delivery_exit": {"vpin": 42},
        },
        "targets": {
            "noon_test": {
                "description": "Noon test", "ex_kind": "route", "ex_id": 101, "blocks": [],
                "confirm": "operator", "enabled": True, "loco": 6313,
            },
            "loop_run": {
                "description": "Main loop", "ex_kind": "automation", "ex_id": 10,
                "blocks": ["main_loop"], "confirm": "sensor", "confirm_sensor": "loop_exit",
                "enabled": verified,
            },
            "disabled_run": {
                "description": "Disabled", "ex_kind": "route", "ex_id": 101, "blocks": [],
                "confirm": "operator", "enabled": False,
            },
        },
    }


def build_map(verified: bool = False, signoff: str = "") -> dm.DispatchMap:
    return dm.parse_map(map_data(verified, signoff))


def snapshot(**overrides) -> dp.DispatchSnapshot:
    base = dict(
        now=10.0, live=False, halt=None, link="UP", handshake_done=True, power="ON",
        sensors={40: dp.INACTIVE}, declared=frozenset({40, 41, 42}), active_holder=None,
        claimed_blocks=frozenset(), ttl_s=300.0,
    )
    base.update(overrides)
    return dp.DispatchSnapshot(**base)


def request(target: str = "noon_test", requested_by: str = "operator-a", order_id=None, created: float = 0.0):
    return dp.DispatchRequest(1, target, requested_by, order_id, created)


class ArmedDouble(dcc.SerialTransport):
    """Passes the live transport check without opening anything. Every call goes to a DryRunTransport,
    so live-mode state-machine tests run with no port."""

    def __init__(self, inner: dp.DryRunTransport) -> None:
        super().__init__("/nonexistent/csb1-serial", 115200, arm_live=True, logger=QUIET)
        self.inner = inner

    def send_command(self, command: str) -> None:
        self.inner.send_command(command)

    def read_line(self, timeout: float):
        return self.inner.read_line(timeout)

    def close(self) -> None:
        self.inner.close()


class EdgeAfterValidation(dp.DryRunTransport):
    """Queues a sensor edge on the first read after the dispatcher has validated a row. That read is the
    send-time re-check, so the edge arrives between validation and the START write."""

    def __init__(self, edge: str) -> None:
        super().__init__(logger=QUIET)
        self.edge = edge
        self.dispatcher = None
        self.delivered = False

    def read_line(self, timeout: float):
        if (not self.delivered and self.dispatcher is not None
                and any(e.to_state == "validated" for e in self.dispatcher.events)):
            self.delivered = True
            self.inject(self.edge)
        return super().read_line(timeout)


def live_dispatcher(clock: FakeClock, inner=None):
    """A live dispatcher on ArmedDouble with a placeholder store. Returns (dispatcher, DryRunTransport)."""
    if inner is None:
        inner = dp.DryRunTransport(logger=QUIET)
    d = dp.Dispatcher(build_map(verified=True, signoff=SIGNOFF), ArmedDouble(inner), live=True,
                      store=object(), clock=clock, wall=lambda: 0.0, logger=QUIET)
    return d, inner


class ManifestAndLoaderTests(unittest.TestCase):
    def test_example_map_loads_and_matches_sketch(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        dmap = dm.load_map(EXAMPLE_MAP, manifest)
        enabled = sorted(t.name for t in dmap.targets.values() if t.enabled)
        self.assertEqual(enabled, ["lap_test"])

    def test_manifest_finds_routes_sequences_and_automation_sets(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        self.assertIn(101, manifest.routes)
        self.assertIn(201, manifest.sequences)
        self.assertEqual(manifest.automations[10][1], "SENSOR_LOOP_EXIT")
        self.assertEqual(manifest.automations[20][0], frozenset({"BLOCK_MAIN_LOOP", "BLOCK_STAGING_SIDING"}))

    def test_interlock_route_is_rejected_at_load(self) -> None:
        data = map_data()
        data["targets"]["noon_test"]["ex_id"] = 2
        with self.assertRaises(dm.MapError):
            dm.parse_map(data)

    def test_enabled_automation_needs_verified_start(self) -> None:
        data = map_data(verified=False)
        data["targets"]["loop_run"]["enabled"] = True
        with self.assertRaises(dm.MapError):
            dm.parse_map(data)

    def test_heartbeat_stale_must_be_twice_interval(self) -> None:
        data = map_data()
        data["site"]["heartbeat_stale_s"] = 15
        with self.assertRaises(dm.MapError):
            dm.parse_map(data)

    def test_unknown_key_and_wrong_type_are_errors(self) -> None:
        data = map_data()
        data["site"]["surprise"] = 1
        with self.assertRaises(dm.MapError):
            dm.parse_map(data)
        data = map_data()
        data["sensors"]["loop_exit"]["vpin"] = "40"
        with self.assertRaises(dm.MapError):
            dm.parse_map(data)

    def test_bool_is_not_an_integer_id(self) -> None:
        data = map_data()
        data["blocks"]["main_loop"]["ex_id"] = True
        with self.assertRaises(dm.MapError):
            dm.parse_map(data)

    def test_live_signoff_format_is_checked(self) -> None:
        with self.assertRaises(dm.MapError):
            dm.parse_map(map_data(signoff="Alice and Bob"))
        self.assertEqual(dm.parse_map(map_data(signoff=SIGNOFF)).site.live_signoff, SIGNOFF)

    def test_id_missing_from_sketch_is_a_load_error(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        data = map_data()
        data["targets"]["noon_test"]["ex_id"] = 999
        with self.assertRaises(dm.MapError):
            dm.check_against_manifest(dm.parse_map(data), manifest)

    @staticmethod
    def sketch_consistent(data: dict) -> dict:
        """Route 101 takes BLOCK_MAIN_LOOP with IFRESERVE, so its targets must declare main_loop to pass
        the cross-check. Kept out of map_data() because a block without a sensor trips P6 in live tests."""
        for name in ("noon_test", "disabled_run"):
            data["targets"][name]["blocks"] = ["main_loop"]
        return data

    def test_consistent_map_passes_cross_check(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        dm.check_against_manifest(dm.parse_map(self.sketch_consistent(map_data(verified=True))), manifest)

    def test_reserve_set_must_match_route_blocks(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        data = map_data(verified=True)  # route 101 targets with blocks = [] while the route IFRESERVEs main_loop
        with self.assertRaisesRegex(dm.MapError, r"targets\.noon_test\]\.blocks"):
            dm.check_against_manifest(dm.parse_map(data), manifest)

    def test_reserve_set_must_match_automation_blocks(self) -> None:
        manifest = dm.load_sketch_manifest(SKETCH)
        data = self.sketch_consistent(map_data(verified=True))
        data["targets"]["loop_run"]["blocks"] = []
        with self.assertRaisesRegex(dm.MapError, r"targets\.loop_run\]\.blocks"):
            dm.check_against_manifest(dm.parse_map(data), manifest)

    def test_validator_cli_exits_2_on_bad_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.toml"
            bad.write_text("schema_version = 2\n", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(dm.main(["--map", str(bad), "--sketch", str(SKETCH)]), 2)


class CommandLayerTests(unittest.TestCase):
    def test_allowlist_accepts_only_start_query_sensor_list_and_prog_read(self) -> None:
        for command in ("</ START 101>", "</ START 201>", "<Q>", "<S>", "<R>"):
            dcc.check_allowed(command)
        self.assertEqual(dcc.format_read_loco(), "<R>")

    def test_allowlist_refuses_motion_power_and_turnout_commands(self) -> None:
        refused = [
            "<t 1 6313 25 1>", "<1>", "<0>", "<1 MAIN>", "<!>", "</PAUSE>", "</ KILL 201>",
            "<D 1>", "<T 1 1>", "<J>", "<R 1 2>", "<R 3>", "<R> ", "<W 1>", "LATCH 1", "</ START 101> <1>", "<Q> ",
        ]
        for command in refused:
            with self.subTest(command=command):
                with self.assertRaises(dcc.CommandRefused):
                    dcc.check_allowed(command)

    def test_format_start_rejects_bad_ids(self) -> None:
        self.assertEqual(dcc.format_start(101), "</ START 101>")
        for bad in (0, 100000, True, "101"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    dcc.format_start(bad)

    def test_framer_handles_split_and_garbage_input(self) -> None:
        framer = dcc.ReplyFramer(QUIET)
        self.assertEqual(framer.feed(b"noise<p"), [])
        self.assertEqual(framer.feed(b"1>\r\n<Q 4"), ["<p1>"])
        self.assertEqual(framer.feed(b"0>"), ["<Q 40>"])

    def test_framer_discards_oversize_unframed_input(self) -> None:
        framer = dcc.ReplyFramer(QUIET)
        self.assertEqual(framer.feed(b"<" + b"x" * 300), [])
        self.assertEqual(framer.framing_errors, 1)
        self.assertEqual(framer.feed(b"<p1>"), ["<p1>"])

    def test_parse_helpers(self) -> None:
        self.assertEqual(dcc.parse_power("<p1>"), "ON")
        self.assertEqual(dcc.parse_power("<p0>"), "OFF")
        self.assertEqual(dcc.parse_sensor_event("<Q 40>"), (40, dp.ACTIVE))
        self.assertEqual(dcc.parse_sensor_event("<q 40>"), (40, dp.INACTIVE))
        self.assertIsNone(dcc.parse_sensor_event("<Q 40 40 1>"))
        self.assertEqual(dcc.parse_sensor_list("<Q 40 40 1>"), (40, 40, 1))
        self.assertIsNone(dcc.parse_sensor_list("<Q 40>"))
        self.assertIsNone(dcc.parse_sensor_event("<Q N/A>"))

    def test_serial_transport_is_inert_unless_armed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "not-a-device")
            pathlib.Path(path).write_bytes(b"")
            transport = dcc.SerialTransport(path, 115200, arm_live=False, logger=QUIET)
            with self.assertRaises(dcc.TransportNotArmed):
                transport.open()
            with self.assertRaises(dcc.CommandRefused):
                transport.send_command("</ START 101>")
            with self.assertRaises(dcc.LinkDown):
                transport.read_line(0.0)
            transport.close()
            self.assertEqual(pathlib.Path(path).read_bytes(), b"")

    def test_serial_transport_rejects_unsupported_baud(self) -> None:
        with self.assertRaises(ValueError):
            dcc.SerialTransport("/dev/null", 57600)


@unittest.skipUnless(hasattr(os, "openpty"), "needs POSIX pseudo-terminals")
class SerialPtyTests(unittest.TestCase):
    """SerialTransport on a pty pair. The transport opens the slave end as its port. The master end stands
    in for the CSB1: bytes written to it arrive on the port. No real device is used."""

    def setUp(self) -> None:
        try:
            self.master, slave = os.openpty()
        except OSError as exc:
            self.skipTest(f"no pseudo-terminal available: {exc}")
        self.path = os.ttyname(slave)
        self.transport = dcc.SerialTransport(self.path, 115200, arm_live=True, logger=QUIET)
        self.transport.open()
        os.close(slave)  # the transport keeps its own descriptor on the port
        self.master_open = True

    def tearDown(self) -> None:
        self.transport.close()
        if self.master_open:
            os.close(self.master)

    def _wait_for_port_data(self) -> None:
        """On Linux, bytes written to the master reach the port asynchronously. Wait until the port reports them."""
        select.select([self.transport._fd], [], [], 2.0)

    def test_zero_timeout_reads_a_reply_already_on_the_port(self) -> None:
        os.write(self.master, b"<p1>\r\n")
        self._wait_for_port_data()
        self.assertEqual(self.transport.read_line(0.0), "<p1>")
        self.assertIsNone(self.transport.read_line(0.0))

    def test_half_second_timeout_reads_the_reply(self) -> None:
        os.write(self.master, b"<Q 40>")
        self.assertEqual(self.transport.read_line(0.5), "<Q 40>")

    def test_zero_timeout_with_nothing_waiting_returns_none(self) -> None:
        self.assertIsNone(self.transport.read_line(0.0))

    def test_eof_on_the_port_raises_link_down(self) -> None:
        os.close(self.master)
        self.master_open = False
        self._wait_for_port_data()
        with self.assertRaises(dcc.LinkDown):
            self.transport.read_line(0.0)


class StateMachineTests(unittest.TestCase):
    def test_allowed_edges(self) -> None:
        R, V, S = dp.RequestState.REQUESTED, dp.RequestState.VALIDATED, dp.RequestState.SENT
        for src, dst in [
            (R, R), (R, V), (R, dp.RequestState.FAILED), (R, dp.RequestState.CANCELLED),
            (V, R), (V, S), (V, dp.RequestState.FAILED),
            (S, dp.RequestState.CONFIRMED), (S, dp.RequestState.FAILED),
        ]:
            with self.subTest(src=src, dst=dst):
                dp.check_transition(src, dst)

    def test_illegal_edges_raise(self) -> None:
        R, V, S = dp.RequestState.REQUESTED, dp.RequestState.VALIDATED, dp.RequestState.SENT
        for src, dst in [
            (S, dp.RequestState.CANCELLED), (S, R), (V, dp.RequestState.CONFIRMED), (R, S),
        ]:
            with self.subTest(src=src, dst=dst):
                with self.assertRaises(dp.IllegalTransition):
                    dp.check_transition(src, dst)

    def test_terminal_states_have_no_exits(self) -> None:
        for terminal in (dp.RequestState.CONFIRMED, dp.RequestState.FAILED, dp.RequestState.CANCELLED):
            for dst in dp.RequestState:
                with self.subTest(src=terminal, dst=dst):
                    with self.assertRaises(dp.IllegalTransition):
                        dp.check_transition(terminal, dst)

    def test_restart_reconciliation_fails_unsent_and_sent_rows(self) -> None:
        rows = [
            dp.DispatchRequest(1, "noon_test", "a", None, 0.0, state=dp.RequestState.SENT),
            dp.DispatchRequest(2, "noon_test", "a", None, 0.0, state=dp.RequestState.VALIDATED),
            dp.DispatchRequest(3, "noon_test", "a", None, 0.0, state=dp.RequestState.REQUESTED),
        ]
        out, halt = dp.reconcile_after_restart(rows)
        self.assertEqual([r.state for r in out][2], dp.RequestState.REQUESTED)
        self.assertEqual(out[0].reason, "unknown_after_restart")
        self.assertEqual(out[1].state, dp.RequestState.FAILED)
        self.assertEqual(halt, dp.HALT_UNKNOWN_AFTER_RESTART)


class ValidationRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dmap = build_map(verified=True, signoff=SIGNOFF)

    def assertRefusal(self, result, code: str, permanent: bool) -> None:
        self.assertIsNotNone(result)
        self.assertEqual(result.code, code)
        self.assertEqual(result.permanent, permanent)

    def test_clean_request_passes(self) -> None:
        self.assertIsNone(dp.evaluate(request(), self.dmap, snapshot()))

    def test_p1_malformed_fields(self) -> None:
        self.assertRefusal(dp.evaluate(request(requested_by="unknown"), self.dmap, snapshot()), "refused:malformed", True)
        self.assertRefusal(dp.evaluate(request(requested_by=""), self.dmap, snapshot()), "refused:malformed", True)
        self.assertRefusal(dp.evaluate(request(order_id="7"), self.dmap, snapshot()), "refused:malformed", True)

    def test_p2_unknown_target_is_never_guessed(self) -> None:
        self.assertRefusal(dp.evaluate(request("siding-a"), self.dmap, snapshot()), "refused:unknown_target", True)

    def test_p3_disabled_target(self) -> None:
        self.assertRefusal(dp.evaluate(request("disabled_run"), self.dmap, snapshot()), "refused:target_disabled", True)

    def test_p4_automation_needs_verified_start(self) -> None:
        unverified = dataclasses.replace(self.dmap, site=dataclasses.replace(self.dmap.site, automation_start_verified=False))
        self.assertRefusal(dp.evaluate(request("loop_run"), unverified, snapshot()), "refused:automation_unverified", True)

    def test_p5_confirm_sensor_must_be_declared_when_live(self) -> None:
        result = dp.evaluate(request("loop_run"), self.dmap, snapshot(live=True, declared=frozenset({41, 42}), sensors={40: dp.INACTIVE}))
        self.assertRefusal(result, "refused:sensor_undeclared", True)

    def test_p6_live_automation_needs_occupancy_sensor(self) -> None:
        result = dp.evaluate(request("loop_run"), self.dmap, snapshot(live=True, sensors={40: dp.INACTIVE}))
        self.assertRefusal(result, "refused:no_occupancy_sensor", True)

    def test_p7_interlock_route_refused_even_if_built_directly(self) -> None:
        target = dm.Target("bad", "x", "route", 1, (), "operator", None, True)
        dmap = dm.DispatchMap(site=self.dmap.site, blocks=self.dmap.blocks, sensors=self.dmap.sensors, targets={"bad": target})
        self.assertRefusal(dp.evaluate(request("bad"), dmap, snapshot()), "refused:interlock_route_direct", True)

    def test_expiry_is_permanent(self) -> None:
        self.assertRefusal(dp.evaluate(request(created=0.0), self.dmap, snapshot(now=301.0)), "expired", True)

    def test_p_rules_run_before_t_rules_while_halted(self) -> None:
        self.assertRefusal(dp.evaluate(request("siding-a"), self.dmap, snapshot(halt="startup")), "refused:unknown_target", True)

    def test_t1_halted_is_transient(self) -> None:
        self.assertRefusal(dp.evaluate(request(), self.dmap, snapshot(halt="link_down")), "refused:halted", False)

    def test_t2_link_down_and_stale_are_transient(self) -> None:
        self.assertRefusal(dp.evaluate(request(), self.dmap, snapshot(link="DOWN")), "refused:link_down", False)
        self.assertRefusal(dp.evaluate(request(), self.dmap, snapshot(link="STALE")), "refused:heartbeat_stale", False)

    def test_t3_handshake_pending_when_live(self) -> None:
        self.assertRefusal(dp.evaluate(request(), self.dmap, snapshot(live=True, handshake_done=False)), "refused:handshake_pending", False)

    def test_t4_one_active_slot(self) -> None:
        self.assertRefusal(dp.evaluate(request(), self.dmap, snapshot(active_holder=5)), "refused:dispatch_active", False)

    def test_t5_unknown_sensor_is_refused_never_treated_as_clear(self) -> None:
        self.assertRefusal(dp.evaluate(request("loop_run"), self.dmap, snapshot(sensors={})), "refused:sensor_state_unknown", False)

    def test_t5_active_confirm_sensor_is_refused_as_occupied(self) -> None:
        self.assertRefusal(dp.evaluate(request("loop_run"), self.dmap, snapshot(sensors={40: dp.ACTIVE})), "refused:block_occupied", False)

    def test_t6_power_must_be_on_when_live(self) -> None:
        self.assertRefusal(dp.evaluate(request(), self.dmap, snapshot(live=True, power=None)), "refused:track_power_not_on", False)

    def test_t7_block_claimed_by_active_row(self) -> None:
        self.assertRefusal(dp.evaluate(request("loop_run"), self.dmap, snapshot(sensors={40: dp.INACTIVE}, claimed_blocks=frozenset({"main_loop"}), active_holder=None)), "refused:block_claimed", False)


class DispatcherDryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(0.0)
        self.transport = dp.DryRunTransport(logger=QUIET)
        self.dmap = build_map(verified=True, signoff=SIGNOFF)
        self.d = dp.Dispatcher(self.dmap, self.transport, clock=self.clock, wall=lambda: 0.0, logger=QUIET)

    def run_for(self, seconds: float, tick: float = 5.0) -> None:
        elapsed = 0.0
        while elapsed < seconds:
            self.clock.now += tick
            elapsed += tick
            self.d.step()

    def starts(self):
        return [c for c in self.transport.sent if c.startswith("</ START")]

    def test_noon_test_runs_to_confirmed_by_operator_ack(self) -> None:
        self.d.step()  # first probe
        rid = self.d.enqueue("noon_test", "operator-a")
        self.run_for(5)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.assertEqual(self.starts(), ["</ START 101>"])
        self.d.ack(rid, "operator-a")
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.CONFIRMED, "operator:operator-a"))
        self.assertIsNone(self.d.status()["active"])

    def test_nothing_is_sent_at_intake(self) -> None:
        self.d.enqueue("noon_test", "operator-a")
        self.assertEqual(self.transport.sent, [])

    def test_intake_refusals_write_no_row(self) -> None:
        for target, by in [("siding-a", "operator-a"), ("noon_test", "unknown"), ("noon_test", "  ")]:
            with self.subTest(target=target, by=by):
                with self.assertRaises(dp.DispatchError):
                    self.d.enqueue(target, by)
        self.assertEqual(self.d.events, [])

    def test_sensor_confirm_from_injected_edge(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)  # the edge is read first in this step, so the row validates and is sent here
        self.run_for(5)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.assertIn("</ START 10>", self.transport.sent)
        self.transport.inject("<Q 40>")
        self.run_for(5)
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.CONFIRMED, "sensor:loop_exit"))

    def test_sensor_confirm_times_out_into_halt(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(10)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.run_for(130)
        self.assertEqual(self.d.get(rid).reason, "unconfirmed")
        self.assertEqual(self.d.status()["halt"], dp.HALT_UNCONFIRMED)

    def test_duplicate_request_waits_for_the_active_slot(self) -> None:
        self.run_for(5)
        first = self.d.enqueue("noon_test", "operator-a")
        second = self.d.enqueue("noon_test", "operator-a")
        self.run_for(10)
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)
        refusals = [e.reason for e in self.d.events if e.request_id == second]
        self.assertIn("refused:dispatch_active", refusals)
        self.assertEqual(self.starts(), ["</ START 101>"])

    def test_cancel_only_from_requested(self) -> None:
        rid = self.d.enqueue("disabled_run", "operator-a")
        self.d.cancel(rid)
        self.assertEqual(self.d.get(rid).state, dp.RequestState.CANCELLED)
        with self.assertRaises(dp.DispatchError):
            self.d.cancel(rid)  # terminal: no exits

    def test_cancel_after_send_is_refused(self) -> None:
        self.run_for(5)
        rid = self.d.enqueue("noon_test", "operator-a")
        self.run_for(5)
        with self.assertRaises(dp.DispatchError):
            self.d.cancel(rid)

    def test_ack_only_for_operator_confirm_rows_in_sent(self) -> None:
        rid = self.d.enqueue("loop_run", "operator-a")
        with self.assertRaises(dp.DispatchError):
            self.d.ack(rid, "operator-a")

    def test_link_loss_before_send_fails_and_halts(self) -> None:
        self.d.step()
        rid = self.d.enqueue("noon_test", "operator-a")
        self.transport.fail_next_send = "link_down"
        self.d.step()
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.FAILED, "link_down_at_send"))
        self.assertEqual(self.d.status()["halt"], dp.HALT_LINK_DOWN)

    def test_unknown_outcome_fails_and_never_retries(self) -> None:
        self.d.step()
        rid = self.d.enqueue("noon_test", "operator-a")
        self.transport.fail_next_send = "partial"
        self.d.step()
        self.d.step()
        self.assertEqual(self.d.get(rid).reason, "unknown_outcome")
        self.assertEqual(self.d.status()["halt"], dp.HALT_UNKNOWN_OUTCOME)
        self.assertEqual(self.starts(), [])

    def test_link_down_refuses_dispatch_and_writes_nothing(self) -> None:
        rid = self.d.enqueue("noon_test", "operator-a")
        self.transport.link_up = False
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.REQUESTED)
        self.assertEqual(self.starts(), [])
        self.assertEqual(self.d.status()["halt"], dp.HALT_LINK_DOWN)

    def test_resume_needs_a_reply_on_the_current_link(self) -> None:
        self.d.step()
        self.transport.link_up = False
        self.d.step()
        with self.assertRaises(dp.DispatchError):
            self.d.resume()
        self.transport.link_up = True
        self.clock.now += 10
        self.d.step()
        self.clock.now += 1
        self.d.step()
        self.d.resume()
        self.assertIsNone(self.d.status()["halt"])

    def test_resume_refused_while_track_power_is_off(self) -> None:
        self.d.step()
        first = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)
        self.transport.inject("<p0>")
        self.d.step()
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)
        with self.assertRaisesRegex(dp.DispatchError, "track power is off"):
            self.d.resume()
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)  # still halted
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)
        self.transport.inject("<p1>")
        self.d.step()                                       # <p1> is read
        self.d.resume()
        self.assertIsNone(self.d.status()["halt"])

    def _unknown_power_dispatcher(self):
        """Dry-run dispatcher whose track power is unknown (None) after a link loss, with the link back UP on a
        sensor reply that is not a power reply. Replies are dropped, so no probe queues a <p1>. Returns (dispatcher, transport)."""
        transport = dp.DryRunTransport(logger=QUIET, drop_replies=True)
        d = dp.Dispatcher(self.dmap, transport, clock=self.clock, wall=lambda: 0.0, logger=QUIET)
        d.step()                                            # t=0: probe, no reply
        transport.link_up = False
        self.clock.now = 5.0
        d.step()                                            # t=5: link DOWN, so power becomes unknown
        self.assertIsNone(d.status()["power"])
        self.assertEqual(d.status()["halt"], dp.HALT_LINK_DOWN)
        transport.link_up = True
        transport.inject("<q 40>")                          # brings the link UP; not a <p1> reply
        self.clock.now = 6.0
        d.step()
        self.assertEqual(d.status()["link"], "UP")
        self.assertIsNone(d.status()["power"])
        return d, transport

    def test_resume_refused_while_track_power_is_unknown(self) -> None:
        d, _ = self._unknown_power_dispatcher()
        with self.assertRaisesRegex(dp.DispatchError, r"track power is not known to be ON.*<p1> reply must be read first"):
            d.resume()
        self.assertEqual(d.status()["halt"], dp.HALT_LINK_DOWN)  # still halted

    def test_resume_succeeds_once_a_p1_reply_is_read(self) -> None:
        d, transport = self._unknown_power_dispatcher()
        transport.inject("<p1>")
        self.clock.now = 7.0
        d.step()                                            # reads <p1>: power is known ON
        self.assertEqual(d.status()["power"], "ON")
        d.resume()
        self.assertIsNone(d.status()["halt"])

    def test_heartbeat_goes_stale_without_replies(self) -> None:
        silent = dp.DryRunTransport(logger=QUIET, drop_replies=True)
        d = dp.Dispatcher(self.dmap, silent, clock=self.clock, wall=lambda: 0.0, logger=QUIET)
        for _ in range(8):
            self.clock.now += 5
            d.step()
        self.assertEqual(d.status()["halt"], dp.HALT_HEARTBEAT_STALE)
        self.assertEqual(d.status()["link"], "STALE")

    def test_ex_rail_error_reply_while_sent_halts(self) -> None:
        self.d.step()
        rid = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.transport.inject("<X 1>")
        self.d.step()
        self.assertEqual(self.d.get(rid).reason, "ex_rail_error_reply")
        self.assertEqual(self.d.status()["halt"], dp.HALT_EX_RAIL_ERROR)

    def test_ex_rail_error_reply_while_power_is_off_keeps_the_slot_held(self) -> None:
        self.d.step()
        rid = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.inject("<p0>")
        self.d.step()                                       # power OFF: halt track_power_off
        self.transport.inject("<X 1>")
        self.d.step()
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not failed while power is off
        self.assertEqual(self.d.status()["active"], rid)                           # slot still held
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)         # halt left as it was
        self.transport.inject("<p1>")
        self.d.step()
        self.d.resume()
        self.d.ack(rid, "operator-a")                       # the existing resolution path still works
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.CONFIRMED, "operator:operator-a"))
        self.assertIsNone(self.d.status()["active"])
        self.assertEqual(self.starts(), ["</ START 101>"])

    def test_operator_ack_is_still_allowed_while_power_is_off(self) -> None:
        self.d.step()
        rid = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.transport.inject("<p0>")
        self.d.step()
        self.assertEqual(self.d.status()["power"], "OFF")
        self.d.ack(rid, "operator-a")                       # a deliberate human decision, allowed while OFF
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.CONFIRMED, "operator:operator-a"))
        self.assertIsNone(self.d.status()["active"])
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)  # ack does not clear the halt

    def test_power_off_while_sent_holds_the_slot_and_halts_until_resume(self) -> None:
        self.d.step()
        first = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)
        self.transport.inject("<p0>")
        self.d.step()
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)  # not failed: the route may still run
        self.assertEqual(self.d.status()["active"], first)                # slot still held
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)
        self.transport.inject("<p1>")
        second = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:halted", [e.reason for e in self.d.events if e.request_id == second])
        self.assertEqual(self.starts(), ["</ START 101>"])
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)  # <p1> does not clear the halt
        self.d.resume()
        self.assertIsNone(self.d.status()["halt"])
        self.d.step()
        self.assertIn("refused:dispatch_active", [e.reason for e in self.d.events if e.request_id == second])
        self.assertEqual(self.starts(), ["</ START 101>"])

    def test_track_power_off_pauses_the_confirm_clock_and_keeps_the_slot_held(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                    # sent at 5 s; confirm deadline is 5 s + confirm_timeout_s
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.assertEqual(self.starts(), ["</ START 10>"])
        self.transport.inject("<p0>")
        self.clock.now = 5.0 + self.dmap.site.confirm_timeout_s + 1.0   # past the deadline, while still halted
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)   # not expired as unconfirmed while power is off
        self.assertEqual(self.d.status()["active"], rid)                # slot still held
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)
        self.assertEqual(self.starts(), ["</ START 10>"])
        second = self.d.enqueue("noon_test", "operator-a")
        self.d.step()
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:halted", [e.reason for e in self.d.events if e.request_id == second])
        self.assertEqual(self.starts(), ["</ START 10>"])
        with self.assertRaisesRegex(dp.DispatchError, "track power is off"):
            self.d.resume()                                # refused while power is OFF
        self.transport.inject("<p1>")
        self.d.step()                                      # reads <p1>; the halt stays until resume
        self.d.resume()
        self.d.step()                                      # deadline has passed: expires as unconfirmed and HALTs
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.FAILED, "unconfirmed"))
        self.assertEqual(self.d.status()["halt"], dp.HALT_UNCONFIRMED)
        self.assertIsNone(self.d.status()["active"])
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)
        self.assertEqual(self.starts(), ["</ START 10>"])

    def test_power_off_pauses_the_confirm_clock_whatever_the_halt_reason(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # sent at 5 s
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        for _ in range(dp.MALFORMED_LIMIT):
            self.transport.inject("junk")
        self.d.step()
        self.assertEqual(self.d.status()["halt"], dp.HALT_FRAMING)  # a framing halt is set first
        self.transport.inject("<p0>")
        self.clock.now = 5.0 + self.dmap.site.confirm_timeout_s + 1.0  # past the deadline
        self.d.step()
        self.assertEqual(self.d.status()["power"], "OFF")
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)  # not expired while power is OFF
        self.assertEqual(self.d.status()["active"], rid)               # slot still held
        self.assertEqual(self.starts(), ["</ START 10>"])              # no second START
        self.assertEqual(self.d.status()["halt"], dp.HALT_FRAMING)     # first halt reason kept

    def test_link_lost_while_sent_keeps_the_slot_held_until_the_row_resolves(self) -> None:
        self.d.step()                                       # t=0: first probe
        first = self.d.enqueue("noon_test", "operator-a")
        self.run_for(5)                                     # t=5: validated and sent
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)
        sent_before = list(self.transport.sent)
        self.transport.link_up = False
        self.run_for(5)                                     # t=10: the poll reads the link loss
        row = self.d.get(first)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not failed
        self.assertEqual(self.d.status()["active"], first)  # slot still held
        self.assertEqual(self.d.status()["halt"], dp.HALT_LINK_LOST)
        self.assertEqual(self.transport.sent, sent_before)  # nothing written on link loss
        second = self.d.enqueue("noon_test", "operator-a")
        self.run_for(5)                                     # t=15: still down
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:halted", [e.reason for e in self.d.events if e.request_id == second])
        self.transport.link_up = True
        self.transport.inject("<p1>")
        self.clock.now = 20.0
        self.d.step()                                       # t=20: a valid reply brings the link UP
        self.assertEqual(self.d.status()["link"], "UP")
        self.d.resume()
        self.d.step()
        self.assertEqual(self.d.get(first).state, dp.RequestState.SENT)  # no new START after resume
        self.assertEqual(self.d.get(second).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:dispatch_active", [e.reason for e in self.d.events if e.request_id == second])
        self.assertEqual(self.starts(), ["</ START 101>"])
        self.d.ack(first, "operator-a")                     # the row resolves and the slot is released
        self.d.step()
        self.assertEqual(self.d.get(second).state, dp.RequestState.SENT)
        self.assertEqual(self.starts(), ["</ START 101>", "</ START 101>"])

    def test_power_off_then_link_loss_keeps_a_sent_row_held(self) -> None:
        # Framing halt first, so track_power_off is NOT the halt reason: the OFF state must still survive link loss.
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        for _ in range(dp.MALFORMED_LIMIT):
            self.transport.inject("junk")
        self.transport.inject("<p0>")
        self.run_for(5)                                     # t=10: framing halt, then power OFF is tracked
        self.assertEqual(self.d.status()["halt"], dp.HALT_FRAMING)
        self.assertEqual(self.d.status()["power"], "OFF")
        self.transport.link_up = False
        self.clock.now = 5.0 + self.dmap.site.confirm_timeout_s + 1.0  # past the deadline, link down
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)  # not failed by the link loss
        self.assertEqual(self.d.status()["active"], rid)               # slot still held
        self.assertEqual(self.d.status()["link"], "DOWN")
        self.assertEqual(self.d.status()["power"], "OFF")              # OFF survives the link loss
        self.assertEqual(self.starts(), ["</ START 10>"])
        self.clock.now += 300.0
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.assertEqual(self.d.status()["active"], rid)

    def test_stale_link_while_sent_keeps_the_slot_held(self) -> None:
        silent = dp.DryRunTransport(logger=QUIET, drop_replies=True)
        d = dp.Dispatcher(self.dmap, silent, clock=self.clock, wall=lambda: 0.0, logger=QUIET)
        self.clock.now = 0.0
        rid = d.enqueue("noon_test", "operator-a")
        d.step()                                            # t=0: validated and sent
        self.assertEqual(d.get(rid).state, dp.RequestState.SENT)
        for t in range(5, 40, 5):                           # no valid reply: STALE once more than 30 s have passed
            self.clock.now = float(t)
            d.step()
        self.assertEqual(d.status()["link"], "STALE")
        self.assertEqual(d.get(rid).state, dp.RequestState.SENT)
        self.assertEqual(d.status()["active"], rid)
        self.assertEqual(d.status()["halt"], dp.HALT_LINK_LOST)
        self.assertEqual([c for c in silent.sent if c.startswith("</ START")], ["</ START 101>"])
        second = d.enqueue("noon_test", "operator-a")
        d.step()
        self.assertEqual(d.get(second).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:halted", [e.reason for e in d.events if e.request_id == second])

    def test_link_lost_sensor_confirm_row_expires_at_its_deadline(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent, confirm deadline 5 + 120 = 125
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.link_up = False
        self.clock.now = 10.0
        self.d.step()                                       # t=10: link DOWN, and the confirm clock pauses
        self.assertEqual(self.d.status()["halt"], dp.HALT_LINK_LOST)
        self.clock.now = 130.0                              # past the original deadline, link still DOWN
        self.d.step()
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not expired while the link is down
        self.assertEqual(self.d.status()["active"], rid)                           # slot still held
        # The pause starts at t=5, the last check that saw the link UP, and ends at t=140. The deadline moves by
        # 135 s to t=260, so the 120 s left when the pause began are still 120 s when the link returns.
        self.transport.link_up = True
        self.transport.inject("<p1>")
        self.transport.inject("<q 40>")                     # the state list comes back with the link
        self.transport.inject("<q 41>")
        self.clock.now = 140.0
        self.d.step()
        self.assertEqual(self.d.status()["link"], "UP")
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)              # 120 s left: not expired
        self.clock.now = 259.0
        self.transport.inject("<p1>")                       # a valid reply, or the silence would make the link STALE
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)              # 1 s short of the moved deadline
        self.clock.now = 261.0
        self.transport.inject("<p1>")
        self.d.step()
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.FAILED, "unconfirmed"))
        self.assertEqual(self.d.status()["halt"], dp.HALT_LINK_LOST)               # first halt reason kept
        self.assertIsNone(self.d.status()["active"])                               # released at the moved deadline

    def test_stale_link_pauses_the_sensor_confirm_clock_and_moves_the_deadline(self) -> None:
        silent = dp.DryRunTransport(logger=QUIET, drop_replies=True)
        d = dp.Dispatcher(self.dmap, silent, clock=self.clock, wall=lambda: 0.0, logger=QUIET)
        silent.inject("<q 40>")
        rid = d.enqueue("loop_run", "operator-a")
        d.step()                                            # t=0: sent, confirm deadline 0 + 120 = 120
        self.assertEqual(d.get(rid).state, dp.RequestState.SENT)
        for t in range(5, 40, 5):                           # no valid reply: STALE once more than 30 s have passed
            self.clock.now = float(t)
            d.step()
        self.assertEqual(d.status()["link"], "STALE")
        self.clock.now = 130.0                              # past the original deadline, still STALE
        d.step()
        self.assertEqual((d.get(rid).state, d.status()["active"]), (dp.RequestState.SENT, rid))
        # The pause starts at t=30, the last check that saw the link UP, and ends at t=140. The deadline moves by 110 s.
        silent.inject("<p1>")                               # a valid reply brings the link UP
        self.clock.now = 140.0
        d.step()
        self.assertEqual(d.status()["link"], "UP")
        self.assertEqual(d.get(rid).state, dp.RequestState.SENT)
        silent.inject("<p1>")
        self.clock.now = 229.0                              # 119 s of confirm time used: 1 s short
        d.step()
        self.assertEqual(d.get(rid).state, dp.RequestState.SENT)
        silent.inject("<p1>")
        self.clock.now = 231.0                              # 121 s used: expires as unconfirmed
        d.step()
        row = d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.FAILED, "unconfirmed"))
        self.assertEqual(d.status()["halt"], dp.HALT_LINK_LOST)                    # first halt reason kept
        self.assertIsNone(d.status()["active"])

    def test_sensor_edge_while_power_is_off_does_not_confirm_even_with_no_halt(self) -> None:
        # The halt is cleared by hand so that the power clause of the edge gate is tested alone. resume() cannot
        # clear it while power is OFF, so this state is not reachable through the public path.
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.inject("<p0>")
        self.run_for(5)                                     # t=10: power OFF, halt track_power_off
        self.assertEqual(self.d.status()["power"], "OFF")
        self.d._halt = None                                 # test only: remove the halt, keep power OFF
        self.transport.inject("<Q 40>")                     # INACTIVE -> ACTIVE on the confirm sensor
        self.run_for(5)                                     # t=15
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not confirmed while power is OFF
        self.assertEqual(self.d.status()["active"], rid)                           # slot still held
        self.assertEqual(self.d._sensors.get(40), dp.ACTIVE)                       # the edge was read

    def test_sensor_edge_does_not_confirm_while_power_is_unknown_even_with_no_halt(self) -> None:
        # Link loss makes power unknown (None) and halts the dispatcher. resume() cannot clear that halt while power
        # is unknown, so the halt is cleared by hand to test the power clause of the edge gate alone.
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.link_up = False
        self.clock.now = 10.0
        self.d.step()                                       # t=10: link DOWN, power unknown
        self.assertIsNone(self.d.status()["power"])
        self.d._halt = None                                 # test only: remove the halt, keep power unknown
        self.transport.link_up = True
        self.transport.inject("<q 40>")                     # 40 INACTIVE
        self.transport.inject("<Q 40>")                     # INACTIVE -> ACTIVE on the confirm sensor
        self.clock.now = 11.0
        self.d.step()                                       # t=11: link UP again, still no <p1>
        self.assertEqual(self.d.status()["link"], "UP")
        self.assertIsNone(self.d.status()["power"])
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not confirmed while power is unknown
        self.assertEqual(self.d.status()["active"], rid)
        self.assertEqual(self.d._sensors.get(40), dp.ACTIVE)                       # the edge was read

    def test_sensor_edge_confirms_once_power_is_read_on_and_resume_clears_the_halt(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.link_up = False
        self.clock.now = 10.0
        self.d.step()                                       # t=10: link DOWN, power unknown, halt link_lost
        self.transport.link_up = True
        self.transport.inject("<p1>")                       # power is read ON
        self.transport.inject("<q 40>")                     # 40 INACTIVE
        self.clock.now = 11.0
        self.d.step()                                       # t=11: link UP; the halt stays until resume
        self.assertEqual(self.d.status()["power"], "ON")
        self.assertEqual(self.d.status()["halt"], dp.HALT_LINK_LOST)
        self.d.resume()                                     # link UP, handshake, a reply, power ON: clears the halt
        self.assertIsNone(self.d.status()["halt"])
        self.transport.inject("<Q 40>")                     # INACTIVE -> ACTIVE on the confirm sensor
        self.clock.now = 12.0
        self.d.step()
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.CONFIRMED, "sensor:loop_exit"))
        self.assertIsNone(self.d.status()["active"])

    def test_sensor_edge_does_not_confirm_a_sent_row_while_halted(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.inject("<p0>")
        self.transport.inject("<Q 40>")                     # INACTIVE -> ACTIVE on the confirm sensor
        self.run_for(5)                                     # t=10: the <p0> halts, then the edge is read
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not CONFIRMED while halted
        self.assertEqual(self.d.status()["active"], rid)
        self.assertEqual(self.d._sensors.get(40), dp.ACTIVE)           # the edge still updates the cache
        self.transport.inject("<p1>")
        self.run_for(5)                                     # t=15: <p1> is read; the halt stays until resume
        self.d.resume()
        self.clock.now = 5.0 + self.dmap.site.confirm_timeout_s + 1.0
        self.d.step()                                       # no edge after resume: expires at its deadline
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.FAILED, "unconfirmed"))
        self.assertEqual(self.d.status()["halt"], dp.HALT_UNCONFIRMED)

    def test_edge_read_by_the_poll_before_validation_blocks_start(self) -> None:
        self.transport.inject("<q 40>")
        self.d.step()                        # cache holds 40 INACTIVE
        rid = self.d.enqueue("loop_run", "operator-a")
        self.transport.inject("<Q 40>")      # block now occupied; this step's poll reads it before validation
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:block_occupied", [e.reason for e in self.d.events if e.request_id == rid])
        self.assertEqual(self.starts(), [])

    def test_edge_arriving_between_validation_and_send_blocks_start(self) -> None:
        transport = EdgeAfterValidation("<Q 40>")
        d = dp.Dispatcher(self.dmap, transport, clock=self.clock, wall=lambda: 0.0, logger=QUIET)
        transport.dispatcher = d
        transport.inject("<q 40>")
        d.step()
        rid = d.enqueue("loop_run", "operator-a")
        d.step()                             # validated; the send-time re-check then reads <Q 40> before START
        self.assertTrue(transport.delivered)
        self.assertEqual(d.get(rid).state, dp.RequestState.REQUESTED)
        self.assertIn("send-time re-check failed; nothing sent", [e.reason for e in d.events if e.request_id == rid])
        self.assertEqual([c for c in transport.sent if c.startswith("</ START")], [])

    def test_unparseable_sensor_line_makes_its_named_vpin_unknown(self) -> None:
        self.transport.inject("<q 40>")
        self.d.step()                        # 40 INACTIVE is cached; no request is waiting yet
        self.transport.inject("<Q 40 N/A>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.d.step()                        # 40 is UNKNOWN now: T5 refuses, with no row in SENT
        self.assertEqual(self.d.get(rid).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:sensor_state_unknown", [e.reason for e in self.d.events if e.request_id == rid])
        self.assertEqual(self.starts(), [])

    def test_unparseable_sensor_line_without_a_vpin_clears_every_cached_state(self) -> None:
        self.transport.inject("<q 40>")
        self.d.step()
        self.transport.inject("<Q N/A>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.d.step()
        self.assertEqual(self.d.get(rid).state, dp.RequestState.REQUESTED)
        self.assertIn("refused:sensor_state_unknown", [e.reason for e in self.d.events if e.request_id == rid])
        self.assertEqual(self.starts(), [])

    def test_unparseable_sensor_line_while_power_is_off_keeps_the_slot_held(self) -> None:
        self.transport.inject("<q 40>")
        rid = self.d.enqueue("loop_run", "operator-a")
        self.run_for(5)                                     # t=5: sent
        self.assertEqual(self.d.get(rid).state, dp.RequestState.SENT)
        self.transport.inject("<p0>")
        self.run_for(5)                                     # t=10: power OFF, halt track_power_off
        self.transport.inject("<Q 40 N/A>")                 # unparseable line for the tracked confirm VPIN
        self.run_for(5)                                     # t=15
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.SENT, "sent"))  # not failed while power is off
        self.assertEqual(self.d.status()["active"], rid)                           # slot still held
        self.assertEqual(self.d.status()["halt"], dp.HALT_TRACK_POWER_OFF)         # halt left as it was
        self.assertEqual(self.starts(), ["</ START 10>"])
        self.transport.inject("<p1>")
        self.run_for(5)                                     # t=20: <p1> is read; the halt stays until resume
        self.d.resume()
        self.transport.inject("<q 40>")                     # VPIN 40 known INACTIVE again
        self.transport.inject("<Q 40>")                     # INACTIVE -> ACTIVE: the sensor-confirm edge
        self.run_for(5)                                     # t=25: the existing sensor path resolves the row
        row = self.d.get(rid)
        self.assertEqual((row.state, row.reason), (dp.RequestState.CONFIRMED, "sensor:loop_exit"))
        self.assertIsNone(self.d.status()["active"])

    def test_stale_link_clears_the_sensor_cache_and_recovery_waits_for_a_state_list(self) -> None:
        silent = dp.DryRunTransport(logger=QUIET, drop_replies=True)
        d = dp.Dispatcher(self.dmap, silent, clock=self.clock, wall=lambda: 0.0, logger=QUIET)
        silent.inject("<q 40>")
        self.clock.now = 5.0
        d.step()                             # last valid reply at 5 s
        self.assertEqual(d._sensors, {40: dp.INACTIVE})
        for t in range(10, 45, 5):           # no replies: STALE once more than 30 s have passed
            self.clock.now = float(t)
            d.step()
        self.assertEqual(d.status()["link"], "STALE")
        self.assertEqual(d._sensors, {})
        silent.inject("<p1>")                # one valid reply: STALE -> UP, cache stays empty
        self.clock.now = 45.0
        d.step()
        self.assertEqual(d.status()["link"], "UP")
        d.resume()
        rid = d.enqueue("loop_run", "operator-a")
        self.clock.now = 46.0
        d.step()
        self.assertEqual(d.get(rid).state, dp.RequestState.REQUESTED)  # no state list yet
        self.assertIn("refused:sensor_state_unknown", [e.reason for e in d.events if e.request_id == rid])
        silent.inject("<q 40>")
        silent.inject("<q 41>")              # the state list
        self.clock.now = 47.0
        d.step()
        self.clock.now = 49.0                # quiet for HANDSHAKE_QUIET_S: the list is complete
        d.step()
        self.assertEqual(d.get(rid).state, dp.RequestState.SENT)
        self.assertEqual([c for c in silent.sent if c.startswith("</ START")], ["</ START 10>"])

    def test_framing_errors_halt_after_limit(self) -> None:
        for _ in range(dp.MALFORMED_LIMIT):
            self.transport.inject("junk")
        self.d.step()
        self.assertEqual(self.d.status()["halt"], dp.HALT_FRAMING)

    def test_only_allowlisted_commands_reach_the_transport(self) -> None:
        self.run_for(20)
        self.d.enqueue("noon_test", "operator-a")
        self.run_for(20)
        for command in self.transport.sent:
            with self.subTest(command=command):
                dcc.check_allowed(command)


class DispatcherLiveTests(unittest.TestCase):
    def test_live_refuses_to_construct_without_signoff(self) -> None:
        with self.assertRaises(dp.DispatchError):
            dp.Dispatcher(build_map(), ArmedDouble(dp.DryRunTransport(logger=QUIET)), live=True, store=object(), logger=QUIET)

    def test_live_starts_halted_and_refuses_dispatch(self) -> None:
        clock = FakeClock(0.0)
        d, transport = live_dispatcher(clock)
        self.assertEqual(d.status()["halt"], dp.HALT_STARTUP)
        rid = d.enqueue("noon_test", "operator-a")
        d.step()
        self.assertEqual(d.get(rid).state, dp.RequestState.REQUESTED)
        self.assertNotIn("</ START 101>", transport.sent)

    def test_live_handshake_then_resume_after_startup_halt(self) -> None:
        clock = FakeClock(0.0)
        d, transport = live_dispatcher(clock)
        transport.inject("<Q 40 40 1>")
        transport.inject("<p1>")
        d.step()
        clock.now = 3.0
        d.step()
        self.assertTrue(d.status()["handshake_done"])
        self.assertEqual(d.status()["link"], "UP")
        self.assertEqual(d.status()["halt"], dp.HALT_STARTUP)  # never clears on its own
        d.resume()
        self.assertEqual(d.status()["mode"], "IDLE")


class TransportAndStoreGuardTests(unittest.TestCase):
    """Live mode needs an armed SerialTransport and a store. Dry-run needs a DryRunTransport.
    Nothing here opens a port: the path below does not exist, and construction never touches it."""

    PORT = "/nonexistent/csb1-serial"

    def setUp(self) -> None:
        self.dmap = build_map(verified=True, signoff=SIGNOFF)

    def test_live_refuses_dry_run_transport(self) -> None:
        with self.assertRaises(dp.DispatchError):
            dp.Dispatcher(self.dmap, dp.DryRunTransport(logger=QUIET), live=True, store=object(), logger=QUIET)

    def test_live_refuses_unarmed_serial_transport(self) -> None:
        unarmed = dcc.SerialTransport(self.PORT, 115200, arm_live=False, logger=QUIET)
        with self.assertRaises(dp.DispatchError):
            dp.Dispatcher(self.dmap, unarmed, live=True, store=object(), logger=QUIET)

    def test_dry_run_refuses_armed_serial_transport(self) -> None:
        armed = dcc.SerialTransport(self.PORT, 115200, arm_live=True, logger=QUIET)
        with self.assertRaises(dp.DispatchError):
            dp.Dispatcher(self.dmap, armed, live=False, logger=QUIET)

    def test_dry_run_refuses_unarmed_serial_transport(self) -> None:
        unarmed = dcc.SerialTransport(self.PORT, 115200, arm_live=False, logger=QUIET)
        with self.assertRaises(dp.DispatchError):
            dp.Dispatcher(self.dmap, unarmed, live=False, logger=QUIET)

    def test_dry_run_with_dry_run_transport_still_works(self) -> None:
        d = dp.Dispatcher(self.dmap, dp.DryRunTransport(logger=QUIET), logger=QUIET)
        self.assertEqual(d.status()["mode"], "IDLE")
        self.assertIsNone(d.status()["halt"])

    def test_live_without_a_store_is_refused(self) -> None:
        armed = dcc.SerialTransport(self.PORT, 115200, arm_live=True, logger=QUIET)
        with self.assertRaises(dp.DispatchError) as ctx:
            dp.Dispatcher(self.dmap, armed, live=True, logger=QUIET)
        self.assertIn("persistence", str(ctx.exception))

    def test_live_with_armed_serial_and_a_store_starts_halted(self) -> None:
        armed = dcc.SerialTransport(self.PORT, 115200, arm_live=True, logger=QUIET)
        d = dp.Dispatcher(self.dmap, armed, live=True, store=object(), logger=QUIET)
        self.assertEqual(d.status()["halt"], dp.HALT_STARTUP)


if __name__ == "__main__":
    unittest.main()
