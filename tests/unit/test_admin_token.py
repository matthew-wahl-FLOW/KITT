"""Tests for the proof of admin mode handed to the Throttle window (services/pi_services/admin_token.py)
and its lifecycle in kitt_admin.AdminSession. Fake password checks only; the proof file is always in a
temporary folder, never in the real $XDG_RUNTIME_DIR."""

from __future__ import annotations

import json
import os
import pathlib
import stat
import tempfile
import unittest
from unittest import mock

from services.pi_services import admin_token as at
from services.pi_services import kitt_admin as ka

GOOD = "fake-good-pw-7Qx"


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        os.chmod(self.dir, 0o700)
        self.path = self.dir / at.FILE_NAME
        self.clock = Clock(1000.0)              # monotonic, for the session
        self.wall = Clock(1_700_000_000.0)      # wall clock, for the expiry

    def session(self, token_path=None) -> ka.AdminSession:
        return ka.AdminSession(user="tester", audit=self.dir / "admin_audit.jsonl",
                               pam=lambda u, p, s: p == GOOD, group=lambda u, g: g == "sudo",
                               clock=self.clock, wall=self.wall,
                               token_path=self.path if token_path is None else token_path)

    def check(self, token: str, **kw):
        kw.setdefault("user", "tester")
        kw.setdefault("now", self.wall.t)
        return at.check(token, self.path, **kw)

    def advance(self, seconds: float) -> None:
        self.clock.t += seconds
        self.wall.t += seconds


class LifecycleTests(Base):
    def test_unlock_creates_a_private_proof_without_the_token(self) -> None:
        s = self.session()
        self.assertFalse(self.path.exists())
        self.assertEqual(s.token(), "")                       # admin mode off: nothing to hand over
        self.assertTrue(s.unlock(GOOD)[0])
        self.assertTrue(self.path.exists())
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        token = s.token()
        self.assertTrue(token)
        text = self.path.read_text()
        self.assertNotIn(token, text)                         # only the hash is stored
        record = json.loads(text)
        self.assertEqual(record["hash"], at.token_hash(token))
        self.assertEqual(record["user"], "tester")
        self.assertEqual(record["pid"], os.getpid())
        self.assertAlmostEqual(record["expires"], self.wall.t + ka.IDLE_S)
        self.assertEqual(self.check(token), (True, ""))
        self.assertNotIn(token, (self.dir / "admin_audit.jsonl").read_text())
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".kitt-admin-")], [])

    def test_activity_refreshes_the_expiry_at_most_every_refresh_s(self) -> None:
        s = self.session()
        s.unlock(GOOD)
        token = s.token()
        first = json.loads(self.path.read_text())["expires"]
        self.advance(at.REFRESH_S / 2)
        s.touch()
        self.assertEqual(json.loads(self.path.read_text())["expires"], first)   # not rewritten yet
        self.advance(at.REFRESH_S)
        s.touch()
        later = json.loads(self.path.read_text())["expires"]
        self.assertAlmostEqual(later, self.wall.t + ka.IDLE_S)
        self.assertGreater(later, first)
        self.assertTrue(self.check(token)[0])

    def test_expiry_refuses(self) -> None:
        s = self.session()
        s.unlock(GOOD)
        token = s.token()
        ok, why = self.check(token, now=self.wall.t + ka.IDLE_S + 1)
        self.assertFalse(ok)
        self.assertIn("timed out", why)

    def test_leave_deletes_the_proof(self) -> None:
        s = self.session()
        s.unlock(GOOD)
        token = s.token()
        self.assertTrue(s.leave())
        self.assertFalse(self.path.exists())
        ok, why = self.check(token)
        self.assertFalse(ok)
        self.assertIn("not on", why)
        self.assertEqual(s.token(), "")

    def test_exit_in_the_console_deletes_the_proof(self) -> None:
        s = self.session()
        console = ka.Console(s)
        console.feed("admin")
        console.feed(GOOD)
        self.assertTrue(self.path.exists())
        console.feed("exit")
        self.assertFalse(self.path.exists())

    def test_idle_relock_deletes_the_proof(self) -> None:
        s = self.session()
        s.unlock(GOOD)
        token = s.token()
        self.advance(ka.IDLE_S + 1)
        self.assertTrue(s.check_idle())
        self.assertFalse(self.path.exists())
        self.assertFalse(self.check(token)[0])

    def test_entering_again_makes_a_new_token(self) -> None:
        s = self.session()
        s.unlock(GOOD)
        old = s.token()
        s.leave()
        s.unlock(GOOD)
        new = s.token()
        self.assertNotEqual(old, new)
        self.assertFalse(self.check(old)[0])
        self.assertTrue(self.check(new)[0])

    def test_no_token_path_keeps_no_proof(self) -> None:
        s = ka.AdminSession(user="tester", audit=None, pam=lambda u, p, sv: True, group=lambda u, g: True,
                            clock=self.clock, wall=self.wall)
        self.assertTrue(s.unlock(GOOD)[0])
        self.assertEqual(s.token(), "")
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_an_unwritable_folder_gives_no_token_and_says_why(self) -> None:
        s = self.session(token_path=self.dir / "missing-folder" / at.FILE_NAME)
        self.assertTrue(s.unlock(GOOD)[0])                    # admin mode itself still works
        self.assertEqual(s.token(), "")
        self.assertIn("could not be written", s.token_problem)


class CheckTests(Base):
    def setUp(self) -> None:
        super().setUp()
        self.token = at.new_token()
        at.write(self.path, self.token, "tester", self.wall.t + 60)

    def test_good_token(self) -> None:
        self.assertEqual(self.check(self.token), (True, ""))

    def test_tampered_or_missing_token_refused(self) -> None:
        self.assertFalse(self.check(self.token + "x")[0])
        self.assertFalse(self.check(self.token[:-1])[0])
        ok, why = self.check("")
        self.assertFalse(ok)
        self.assertIn("not opened from KITT LINK", why)

    def test_missing_file_refused(self) -> None:
        self.path.unlink()
        self.assertFalse(self.check(self.token)[0])

    def test_no_runtime_folder_refused(self) -> None:
        self.assertFalse(at.check(self.token, None, "tester", self.wall.t)[0])

    def test_a_file_others_can_read_is_not_trusted(self) -> None:
        os.chmod(self.path, 0o644)
        ok, why = self.check(self.token)
        self.assertFalse(ok)
        self.assertIn("other users", why)

    def test_a_symlink_is_not_trusted(self) -> None:
        real = self.dir / "real.json"
        self.path.rename(real)
        self.path.symlink_to(real)
        self.assertFalse(self.check(self.token)[0])

    def test_damaged_file_refused(self) -> None:
        self.path.write_text("{not json")
        os.chmod(self.path, 0o600)
        ok, why = self.check(self.token)
        self.assertFalse(ok)
        self.assertIn("damaged", why)

    def test_hand_edited_expiry_still_needs_the_hash(self) -> None:
        record = json.loads(self.path.read_text())
        record["hash"] = at.token_hash("someone-else")
        self.path.write_text(json.dumps(record))
        os.chmod(self.path, 0o600)
        self.assertFalse(self.check(self.token)[0])

    def test_other_user_refused(self) -> None:
        ok, why = self.check(self.token, user="someone")
        self.assertFalse(ok)
        self.assertIn("for tester", why)

    def test_kitt_link_gone_refused(self) -> None:
        ok, why = self.check(self.token, pid_running=lambda pid: False)
        self.assertFalse(ok)
        self.assertIn("no longer running", why)

    def test_remove_only_deletes_its_own_proof(self) -> None:
        self.assertFalse(at.remove(self.path, "another-token"))
        self.assertTrue(self.path.exists())
        self.assertTrue(at.remove(self.path, self.token))
        self.assertFalse(self.path.exists())


class EnvironmentTests(Base):
    def test_token_goes_in_the_environment_and_is_taken_out(self) -> None:
        env = at.child_environment("tok", {"HOME": "/home/x", at.ENV: "old"})
        self.assertEqual(env[at.ENV], "tok")
        self.assertEqual(env["HOME"], "/home/x")
        self.assertNotIn(at.ENV, at.child_environment("", {at.ENV: "old"}))
        self.assertEqual(at.take_from_environment(env), "tok")
        self.assertNotIn(at.ENV, env)
        self.assertEqual(at.take_from_environment(env), "")

    def test_default_path_needs_a_private_runtime_folder(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.dir)}):
            self.assertEqual(at.default_path(), self.path)
        os.chmod(self.dir, 0o755)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.dir)}):
            self.assertIsNone(at.default_path())
        os.chmod(self.dir, 0o700)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}):
            self.assertIsNone(at.default_path())


class HandOverIsNotOnTheCommandLineTests(unittest.TestCase):
    """Static: KITT LINK passes the token only in the Throttle window's environment."""

    def test_open_throttle_passes_the_token_in_env_only(self) -> None:
        import ast

        source = (pathlib.Path(at.__file__).parent / "link_monitor_gui.py").read_text()
        fn = next(n for n in ast.walk(ast.parse(source))
                  if isinstance(n, ast.FunctionDef) and n.name == "open_throttle")
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and ast.unparse(n.func) == "subprocess.Popen"]
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertNotIn("token", ast.unparse(call.args[0]))
        env = {k.arg: ast.unparse(k.value) for k in call.keywords}.get("env")
        self.assertEqual(env, "at.child_environment(token)")


class ThrottleHandOverTests(Base):
    """The whole hand-over without a window: KITT LINK's session, the proof file, the Throttle's check."""

    def test_throttle_debug_follows_admin_mode(self) -> None:
        from services.pi_services import link_layout as lay
        from services.pi_services import link_monitor as lm
        from services.pi_services import throttle_auth as ta
        from services.pi_services import throttle_gui as tg
        from services.pi_services import throttle_modes as tm

        s = self.session()
        s.unlock(GOOD)
        env = at.child_environment(s.token(), {})
        token = at.take_from_environment(env)
        state = lm.MonitorState()
        state.layout = lay.LayoutState(lay.load_layout(lay.DEFAULT_LAYOUT))
        throttle = tg.ThrottleSession(6313, state, {}, {}, ta.Gate(check=lambda u, p: False, user="tester"), None,
                                      self.wall, admin_check=lambda: at.check(token, self.path, "tester", self.wall.t))
        self.assertTrue(throttle.choose(tm.DEBUG, "", "CONFIRM")[0])
        self.advance(1)
        self.assertEqual(throttle.tick(), "")
        s.leave()                                             # admin mode ends in KITT LINK
        self.advance(at.CHECK_S)
        self.assertIn("Throttle debug ended", throttle.tick())
        self.assertNotEqual(throttle.mode, tm.DEBUG)
        self.assertIn("<t 6313 0 1>", [c for _, c, _ in throttle.sent])


if __name__ == "__main__":
    unittest.main()
