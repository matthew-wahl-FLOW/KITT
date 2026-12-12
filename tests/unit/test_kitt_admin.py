"""Tests for KITT LINK's admin mode (services/pi_services/kitt_admin.py) and the PAM service and group
helpers in throttle_auth.py. Fake password checks only: no real password is ever used here."""

from __future__ import annotations

import ast
import grp
import json
import re
import pathlib
import pwd
import tempfile
import unittest
from unittest import mock

from services.pi_services import kitt_admin as ka
from services.pi_services import throttle_auth as ta

PI = pathlib.Path(__file__).resolve().parents[2] / "services" / "pi_services"
GOOD = "fake-good-pw-7Qx"
WRONG = "fake-wrong-pw-3Zk"


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakePam:
    """Accepts GOOD for service "sudo" only; records the services asked, never the password."""

    def __init__(self) -> None:
        self.services = []
        self.calls = 0

    def __call__(self, user: str, password: str, service: str) -> bool:
        self.calls += 1
        self.services.append(service)
        return service == "sudo" and password == GOOD


def in_sudo(user: str, group: str) -> bool:
    return group == "sudo"


def not_in_sudo(user: str, group: str) -> bool:
    return False


class AdminBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.audit = pathlib.Path(self.tmp.name) / "admin_audit.jsonl"
        self.clock = Clock()
        self.pam = FakePam()

    def session(self, group=in_sudo) -> ka.AdminSession:
        return ka.AdminSession(user="tester", audit=self.audit, pam=self.pam, group=group,
                               clock=self.clock, wall=lambda: 1_800_000_000.0)

    def records(self):
        if not self.audit.exists():
            return []
        return [json.loads(line) for line in self.audit.read_text().splitlines()]


class ThrottleAuthTests(unittest.TestCase):
    def test_throttle_default_service_is_still_login(self) -> None:
        self.assertEqual(ta.SERVICE, "login")
        default = ta.pam_check.__defaults__
        self.assertEqual(default, ("login",))

    def test_pam_check_passes_the_service_name(self) -> None:
        started = []

        class FakeLib:
            def pam_start(self, service, user, conv, handle):
                started.append(service)
                return 1  # not PAM_SUCCESS: stop here

        with mock.patch.object(ta, "_load", return_value=(FakeLib(), object())):
            self.assertFalse(ta.pam_check("tester", "x", service="sudo"))
            self.assertFalse(ta.pam_check("tester", "x"))
        self.assertEqual(started, [b"sudo", b"login"])

    def test_in_group_listed_member_primary_group_and_unknown(self) -> None:
        group = grp.struct_group(("sudo", "x", 27, ["alice"]))
        with mock.patch.object(grp, "getgrnam", return_value=group), \
                mock.patch.object(pwd, "getpwnam") as getpwnam:
            getpwnam.return_value = mock.Mock(pw_gid=27)
            self.assertTrue(ta.in_group("alice", "sudo"))
            self.assertTrue(ta.in_group("bob", "sudo"))          # primary group
            getpwnam.return_value = mock.Mock(pw_gid=1000)
            self.assertFalse(ta.in_group("bob", "sudo"))
            getpwnam.side_effect = KeyError("bob")
            self.assertFalse(ta.in_group("bob", "sudo"))
        with mock.patch.object(grp, "getgrnam", side_effect=KeyError("nogroup")):
            self.assertFalse(ta.in_group("alice", "nogroup"))


class AdminCheckTests(AdminBase):
    def test_needs_pam_sudo_and_the_sudo_group(self) -> None:
        self.assertEqual(ka.pi_admin_check("tester", GOOD, self.pam, in_sudo)[0], True)
        self.assertEqual(self.pam.services, ["sudo"])
        ok, message = ka.pi_admin_check("tester", WRONG, self.pam, in_sudo)
        self.assertFalse(ok)
        self.assertNotIn(WRONG, message)

    def test_group_is_required_even_with_the_right_password(self) -> None:
        ok, message = ka.pi_admin_check("tester", GOOD, self.pam, not_in_sudo)
        self.assertFalse(ok)
        self.assertIn("sudo", message)
        self.assertEqual(self.pam.calls, 0)      # PAM is not asked for a user outside the group

        s = self.session(group=not_in_sudo)
        self.assertFalse(s.unlock(GOOD)[0])
        self.assertFalse(s.is_admin())
        self.assertEqual(s.gate.failures, 0)     # not counted as a wrong password

    def test_pam_unavailable_is_refused(self) -> None:
        def broken(user, password, service):
            raise OSError("libpam is not available")
        ok, message = ka.pi_admin_check("tester", GOOD, broken, in_sudo)
        self.assertFalse(ok)
        self.assertIn("not available", message)
        s = ka.AdminSession(user="tester", audit=self.audit, pam=broken, group=in_sudo, clock=self.clock)
        self.assertFalse(s.unlock(GOOD)[0])
        self.assertFalse(s.is_admin())


class SessionTests(AdminBase):
    def test_lockout_after_three_wrong_passwords(self) -> None:
        s = self.session()
        for _ in range(ta.MAX_FAILURES):
            self.assertFalse(s.unlock(WRONG)[0])
        ok, message = s.unlock(GOOD)
        self.assertFalse(ok)
        self.assertIn("Locked", message)
        self.assertGreater(s.locked_for(), 0)
        self.clock.t += ta.LOCKOUT_S + 1
        self.assertTrue(s.unlock(GOOD)[0])
        self.assertTrue(s.is_admin())

    def test_idle_relock_and_touch(self) -> None:
        s = self.session()
        self.assertTrue(s.unlock(GOOD)[0])
        self.clock.t += ka.IDLE_S - 10
        s.touch()                                 # activity restarts the 15 min
        self.clock.t += ka.IDLE_S - 10
        self.assertTrue(s.is_admin())
        self.assertGreater(s.remaining_s(), 0)
        self.clock.t += 20
        self.assertFalse(s.is_admin())
        self.assertEqual(s.remaining_s(), 0)
        s.touch()                                 # touching does not turn it back on
        self.assertFalse(s.is_admin())
        self.assertEqual(ka.IDLE_S, 15 * 60)
        off = [r for r in self.records() if r["event"] == "admin_off"]
        self.assertEqual(len(off), 1)
        self.assertIn("idle", off[0]["reason"])

    def test_leave(self) -> None:
        s = self.session()
        self.assertFalse(s.leave())
        s.unlock(GOOD)
        self.assertTrue(s.leave())
        self.assertFalse(s.is_admin())

    def test_a_strict_audit_reports_a_write_error_and_a_plain_one_ignores_it(self) -> None:
        s = self.session()
        self.audit.parent.mkdir(parents=True, exist_ok=True)
        self.audit.mkdir()                                 # the audit file cannot be written
        s.audit("admin_on")                                # ignored
        with self.assertRaises(OSError):
            s.audit("occupancy_halt_acknowledged", strict=True, blocks=["east_curve"])

    def test_audit_never_contains_the_password(self) -> None:
        s = self.session()
        for _ in range(ta.MAX_FAILURES):
            s.unlock(WRONG)
        self.clock.t += ta.LOCKOUT_S + 1
        s.unlock(GOOD)
        s.audit("user_renamed", before="Sam", after="Sam Lee", password=GOOD, secret_token=WRONG)
        s.leave()
        text = self.audit.read_text()
        self.assertNotIn(GOOD, text)
        self.assertNotIn(WRONG, text)
        records = self.records()
        self.assertEqual([r["event"] for r in records],
                         ["admin_wrong_password"] * 3 + ["admin_on", "user_renamed", "admin_off"])
        for record in records:
            self.assertEqual(record["user"], "tester")
            self.assertIn("ts", record)
            self.assertFalse(any("pass" in key or "secret" in key for key in record))
        self.assertEqual(records[4]["before"], "Sam")
        self.assertEqual(records[4]["after"], "Sam Lee")


class ConsoleTests(AdminBase):
    def setUp(self) -> None:
        super().setUp()
        self.orders = []
        self.names = ["Sam Lee", "Alex Chen", "Jordan"]

        def order(qty, name, new):
            self.orders.append((qty, name, new))
            if new:
                self.names.append(name)
            return f"Ordered {qty} for {name}."

        data = ka.ConsoleData(status=lambda: "CSB1: power on", locos=lambda: ["6313", "CEFX 3176"],
                              users=lambda: list(self.names), order=order, stats=lambda: "3 orders")
        self.s = self.session()
        self.c = ka.Console(self.s, data)

    def text(self, result: ka.ConsoleResult) -> str:
        """The lines as the Console shows them (Markdown-style markers rendered, not shown)."""
        from services.pi_services import link_admin as lad

        return "\n".join(lad.console_plain(line) for line in result.lines)

    def test_output_uses_markdown_markers_and_kinds(self) -> None:
        help_lines = self.c.feed("help").lines
        self.assertEqual(help_lines[0], "# Commands")
        self.assertTrue(any(line.startswith("- `status`") for line in help_lines))
        self.assertIn("**not a shell**", help_lines[-1])
        self.assertEqual(self.c.feed("help").kind, "")
        self.assertEqual(self.c.feed("nonsense").kind, ka.KIND_ERROR)
        self.assertEqual(self.c.feed("order 0 Sam Lee").kind, ka.KIND_ERROR)
        self.c.feed("admin")
        self.assertEqual(self.c.feed("fake-wrong").kind, ka.KIND_ERROR)
        self.assertEqual(self.c.feed(GOOD).kind, ka.KIND_OK)
        self.assertEqual(self.c.feed("exit").kind, ka.KIND_OK)

    def test_an_order_reply_with_ok_is_coloured(self) -> None:
        """KITT LINK's order callback answers (ok, text): the Console colours it green or red."""
        replies = iter([(True, "Order 7 queued."), (False, "Not ordered: the queue file is damaged.")])
        self.c.data.order = lambda qty, name, new: next(replies)
        first = self.c.feed("order 2 Sam Lee")
        self.assertEqual((first.lines, first.kind), (["Order 7 queued."], ka.KIND_OK))
        second = self.c.feed("order 2 Sam Lee")
        self.assertEqual((second.lines, second.kind), (["Not ordered: the queue file is damaged."], ka.KIND_ERROR))

    def test_names_are_escaped_so_they_show_as_typed(self) -> None:
        from services.pi_services import link_admin as lad

        for name in ("**Sam**", "`Pat`", "# Example", "- Sam", "back\\slash", "> quote", "a*b*c"):
            self.assertEqual(lad.console_plain(ka.md_escape(name)), name)
        self.names.append("**Sam Sample**")
        self.assertIn("**Sam Sample**", self.text(self.c.feed("users")))

    def test_help_does_not_list_admin_or_dev(self) -> None:
        def words(text):
            return set(re.findall(r"[a-z]+", text.lower()))
        for line in self.c.feed("help").lines:
            self.assertFalse({"admin", "dev", "sudo"} & words(line.replace("admin mode", "")), line)
        self.assertNotIn("exit", self.text(self.c.feed("help")))
        self.assertNotIn("admin", self.text(self.c.feed("nonsense")).lower())
        self.c.feed("admin")
        self.c.feed(GOOD)
        self.assertTrue(self.s.is_admin())
        help_text = self.text(self.c.feed("help"))
        self.assertIn("exit", help_text)
        self.assertFalse({"dev", "sudo"} & words(help_text))

    def test_sudo_no_longer_enters_admin_mode_and_dev_is_not_built(self) -> None:
        """Owner, 2026-12-12: ``admin`` enters admin mode; ``dev`` enters developer mode (not built yet)."""
        result = self.c.feed("sudo")
        self.assertEqual(result.kind, ka.KIND_ERROR)
        self.assertIn("unknown command", self.text(result))
        self.assertFalse(self.c.awaiting_password)
        result = self.c.feed("dev")
        self.assertEqual(result.lines, ["Developer mode is not built yet."])
        self.assertFalse(self.c.awaiting_password)
        self.assertFalse(self.s.is_admin())
        self.assertEqual(self.pam.calls, 0)

    def test_admin_prompts_like_the_pi_and_enters_admin_mode(self) -> None:
        result = self.c.feed("admin")
        self.assertEqual(result.action, ka.ACTION_PASSWORD)
        self.assertEqual(result.prompt, "[admin] password for tester: ")
        self.assertTrue(result.hidden)
        result = self.c.feed(WRONG)
        self.assertEqual(result.lines, ["Sorry, try again."])
        self.assertEqual(result.action, ka.ACTION_PASSWORD)
        self.assertTrue(result.hidden)
        result = self.c.feed(GOOD)
        self.assertEqual(result.action, ka.ACTION_ADMIN_ON)
        self.assertFalse(result.hidden)
        self.assertEqual(result.prompt, ka.Console.ADMIN_PROMPT)
        self.assertNotIn(GOOD, self.text(result))
        self.assertIn("(admin mode)", self.text(self.c.feed("whoami")))
        self.assertEqual(self.c.feed("admin").lines, ["Admin mode is already on."])
        result = self.c.feed("exit")
        self.assertEqual(result.action, ka.ACTION_ADMIN_OFF)
        self.assertFalse(self.s.is_admin())
        self.assertEqual(self.c.feed("leave").lines, ["Admin mode is not on."])

    def test_three_wrong_passwords_end_the_prompt_and_lock(self) -> None:
        self.c.feed("admin")
        self.c.feed(WRONG)
        self.c.feed(WRONG)
        result = self.c.feed(WRONG)
        self.assertIsNone(result.action)
        self.assertFalse(self.c.awaiting_password)
        self.assertIn("Locked", self.text(result))
        self.assertIn("Locked", self.text(self.c.feed("admin")))
        self.assertFalse(self.c.awaiting_password)

    def test_admin_outside_the_group_does_not_prompt(self) -> None:
        c = ka.Console(self.session(group=not_in_sudo))
        result = c.feed("admin")
        self.assertIsNone(result.action)
        self.assertIn("not in the Pi's \"sudo\" group", self.text(result))
        self.assertFalse(c.awaiting_password)

    def test_cancel_and_empty_password(self) -> None:
        self.c.feed("admin")
        self.assertFalse(self.c.cancel_password().hidden)
        self.assertFalse(self.c.awaiting_password)
        self.c.feed("admin")
        result = self.c.feed("")
        self.assertIn("No password", self.text(result))
        self.assertEqual(self.pam.calls, 0)

    def test_idle_relock_through_poll_and_feed(self) -> None:
        self.c.feed("admin")
        self.c.feed(GOOD)
        self.clock.t += ka.IDLE_S - 1
        self.assertIsNone(self.c.poll())
        self.c.feed("status")                     # activity
        self.clock.t += ka.IDLE_S - 1
        self.assertIsNone(self.c.poll())
        self.clock.t += 2
        result = self.c.poll()
        self.assertEqual(result.action, ka.ACTION_ADMIN_OFF)
        self.assertFalse(self.s.is_admin())
        self.assertIsNone(self.c.poll())

        self.c.feed("admin")
        self.c.feed(GOOD)
        self.clock.t += ka.IDLE_S + 5
        result = self.c.feed("whoami")            # timed out before this command
        self.assertEqual(result.action, ka.ACTION_ADMIN_OFF)
        self.assertEqual(result.lines[-1], "tester")

    def test_data_commands_and_unknown(self) -> None:
        self.assertIn("CSB1: power on", self.text(self.c.feed("status")))
        self.assertIn("Admin mode: off.", self.text(self.c.feed("status")))
        self.assertEqual(self.c.feed("locos").lines, ["6313", "CEFX 3176"])
        self.assertIn("3 saved names", self.text(self.c.feed("users")))
        self.assertEqual(self.c.feed("stats").lines, ["3 orders"])
        self.assertEqual(self.c.feed("clear").action, ka.ACTION_CLEAR)
        result = self.c.feed("rm -rf /")
        self.assertIn("unknown command", self.text(result))
        self.assertIsNone(result.action)
        self.assertEqual(self.c.feed("   ").lines, [])
        bare = ka.Console(self.session())
        self.assertIn("not available", self.text(bare.feed("locos")))
        self.assertIn("not available", self.text(bare.feed("order 2 Sam")))

    def test_order_saved_name_suggestions_and_add(self) -> None:
        self.assertIn("Ordered 2 for Sam Lee", self.text(self.c.feed("order 2 sam lee")))
        self.assertEqual(self.orders[-1], (2, "Sam Lee", False))
        result = self.c.feed("order 1 Sam Le")
        self.assertIn("Did you mean: Sam Lee?", self.text(result))
        self.assertIn("Type yes to add \"Sam Le\"", self.text(result))
        self.assertEqual(len(self.orders), 1)
        self.c.feed("help")                       # anything else drops the pending add
        self.assertEqual(self.c.feed("yes").lines, ["Nothing to confirm."])
        self.c.feed("order 3 Pat Example")
        self.c.feed("yes")
        self.assertEqual(self.orders[-1], (3, "Pat Example", True))
        self.assertIn("Usage", self.text(self.c.feed("order 2")))
        self.assertIn("not a number", self.text(self.c.feed("order two Sam Lee")))
        self.assertIn("1 to", self.text(self.c.feed("order 0 Sam Lee")))
        self.assertIn("1 to", self.text(self.c.feed(f"order {ka.MAX_ORDER_QTY + 1} Sam Lee")))
        self.assertEqual(len(self.orders), 2)


class ConsoleIsNotAShellTests(unittest.TestCase):
    """Static check: the console module cannot run programs or reach the Pi's shell."""

    FORBIDDEN_MODULES = {"subprocess", "pty", "shlex", "pexpect", "multiprocessing", "serial", "socket"}
    FORBIDDEN_CALLS = {"system", "popen", "spawn", "spawnl", "spawnlp", "spawnv", "spawnvp", "execv", "execl",
                       "execvp", "execlp", "execve", "fork", "forkpty", "posix_spawn", "startfile", "eval",
                       "exec", "compile", "__import__"}

    def test_no_subprocess_no_os_system(self) -> None:
        for name in ("kitt_admin.py", "throttle_auth.py"):
            tree = ast.parse((PI / name).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], self.FORBIDDEN_MODULES, name)
                        self.assertNotEqual(alias.name, "os", f"{name} imports os")
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotIn((node.module or "").split(".")[0], self.FORBIDDEN_MODULES, name)
                    self.assertNotEqual(node.module, "os", f"{name} imports from os")
                elif isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, self.FORBIDDEN_CALLS, f"{name}: .{node.attr}")
                elif isinstance(node, ast.Name):
                    self.assertNotIn(node.id, self.FORBIDDEN_CALLS, f"{name}: {node.id}")
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self.assertFalse(node.value.startswith("/dev/"), name)


if __name__ == "__main__":
    unittest.main()
