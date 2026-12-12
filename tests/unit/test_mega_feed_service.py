"""The systemd user service that starts mega_feed (deploy/systemd/user/kitt-mega-feed.service) and its installer.

Nothing here opens a serial device, enables a service or talks to systemd: the installer runs with --dest in a
temporary directory and --no-reload, and mega_feed's main() is only run where it stops before the port.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import tempfile
import unittest

from services.pi_services import mega_feed as mf

REPO = pathlib.Path(__file__).resolve().parents[2]
USER_UNITS = REPO / "deploy" / "systemd" / "user"
UNIT = USER_UNITS / "kitt-mega-feed.service"
INSTALLER = USER_UNITS / "install-mega-feed.sh"


def unit_settings(text: str) -> dict:
    """{(section, key): [values]} from a systemd unit, comments left out."""
    settings: dict = {}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        key, _, value = line.partition("=")
        settings.setdefault((section, key.strip()), []).append(value.strip())
    return settings


class UnitTemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = unit_settings(UNIT.read_text())

    def one(self, section: str, key: str) -> str:
        values = self.settings.get((section, key))
        self.assertIsNotNone(values, f"[{section}] {key}= missing")
        self.assertEqual(len(values), 1, f"[{section}] {key}= set more than once")
        return values[0]

    def test_it_runs_mega_feed_from_the_checkout_with_the_lamp(self) -> None:
        self.assertEqual(self.one("Service", "WorkingDirectory"), "@REPO@")
        exec_start = self.one("Service", "ExecStart").split()
        self.assertEqual(exec_start[:3], ["/usr/bin/python3", "-m", "services.pi_services.mega_feed"])
        self.assertIn("/dev/ttyACM0", exec_start)
        self.assertNotIn("--no-lamp", exec_start)   # the lap's lamp needs the socket

    def test_it_restarts_only_on_failure_and_not_into_a_running_feed(self) -> None:
        self.assertEqual(self.one("Service", "Restart"), "on-failure")   # a stop by hand stays stopped
        self.assertGreaterEqual(float(self.one("Service", "RestartSec")), 2)
        self.assertEqual(self.one("Service", "RestartPreventExitStatus"), str(mf.EXIT_ALREADY_RUNNING))
        self.assertIn(("Unit", "StartLimitBurst"), self.settings)

    def test_it_is_a_user_service_started_at_login(self) -> None:
        self.assertEqual(self.one("Install", "WantedBy"), "default.target")
        for key in ("User", "Group"):
            self.assertNotIn(("Service", key), self.settings)   # runs as the owner, in their XDG_RUNTIME_DIR


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.dest = pathlib.Path(self.dir.name) / "systemd" / "user"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def install(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, HOME=self.dir.name, XDG_CONFIG_HOME=os.path.join(self.dir.name, "config"))
        return subprocess.run(["sh", str(INSTALLER), "--dest", str(self.dest), "--no-reload", *args],
                              capture_output=True, text=True, env=env, timeout=30)

    def test_it_writes_the_unit_for_this_checkout(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        written = (self.dest / "kitt-mega-feed.service").read_text()
        self.assertNotIn("@REPO@", written)
        settings = unit_settings(written)
        self.assertEqual(settings[("Service", "WorkingDirectory")], [str(REPO)])
        self.assertIn("systemctl --user enable --now kitt-mega-feed.service", result.stdout)

    def test_it_refuses_a_folder_without_mega_feed(self) -> None:
        empty = pathlib.Path(self.dir.name) / "not-kitt"
        empty.mkdir()
        result = self.install("--repo", str(empty))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.dest / "kitt-mega-feed.service").exists())

    def test_it_never_enables_or_starts_anything(self) -> None:
        for raw in INSTALLER.read_text().splitlines():
            line = raw.strip()
            if line.startswith(("#", "echo")):
                continue
            for word in ("enable", " start", "restart", "/dev/tty"):
                self.assertNotIn(word, line, f"installer runs: {line}")


class AlreadyRunningTests(unittest.TestCase):
    def test_a_second_feed_exits_with_the_status_systemd_does_not_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lamp = os.path.join(tmp, "lamp.sock")
            running = mf.LampServer(lamp, mf.LampRelay(None))
            running.start()
            try:
                # main() stops at the lamp socket, before it would open the port.
                status = mf.main(["--port", os.path.join(tmp, "no-such-port"), "--lamp-socket", lamp,
                                  "--socket", os.path.join(tmp, "tap.sock")])
            finally:
                running.close()
        self.assertEqual(status, mf.EXIT_ALREADY_RUNNING)

    def test_a_live_lamp_socket_raises_feed_already_running(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lamp = os.path.join(tmp, "lamp.sock")
            running = mf.LampServer(lamp, mf.LampRelay(None))
            running.start()
            try:
                with self.assertRaises(mf.FeedAlreadyRunning):
                    mf.bind_lamp_socket(lamp)
            finally:
                running.close()


if __name__ == "__main__":
    unittest.main()
