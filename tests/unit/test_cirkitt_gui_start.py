"""KITT LINK must start even when a Cirkitt wiring or part file is broken (review of PR 66): the
Cirkitt tab is built only behind --cirkitt-preview, and then shows what is wrong instead of failing.
Runs KITT LINK off screen (--snapshot, --demo): no display, no hardware. Skipped without GTK 3."""

import importlib.util
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

from services.pi_services import cirkitt_gui as cgui
from services.pi_services import link_system as ls


def _gtk_available() -> bool:
    if importlib.util.find_spec("gi") is None:
        return False
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk  # noqa: F401
    except (ImportError, ValueError):
        return False
    return True


def broken_copy(folder: pathlib.Path) -> pathlib.Path:
    """kitt-system.toml as it is, with a wiring file written [wires] instead of [[wires]]."""
    system = folder / "kitt-system.toml"
    shutil.copy(ls.DEFAULT_SYSTEM, system)
    (folder / "test-track.toml").write_text('schema_version = 1\n[wires]\nid = "W1"\n')
    return system


class ModelTests(unittest.TestCase):
    def test_a_broken_wiring_file_is_an_error_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model = cgui.Model(broken_copy(pathlib.Path(tmp)))
        self.assertIsNone(model.wiring)
        self.assertIn("[[wires]]", model.error)
        self.assertIsNotNone(model.system)           # the system file itself is fine

    def test_unavailable_text(self) -> None:
        text = cgui.unavailable_text(AttributeError("'str' object has no attribute 'get'"))
        self.assertTrue(text.startswith("Cirkitt tab not available: AttributeError"))
        self.assertIn("rest of KITT LINK is not affected", text)


@unittest.skipUnless(_gtk_available(), "GTK 3 (python3-gi) is not installed")
class StartTests(unittest.TestCase):
    def run_link(self, system: pathlib.Path, folder: pathlib.Path, *extra: str) -> subprocess.CompletedProcess:
        picture = folder / "snapshot.png"
        result = subprocess.run(
            [sys.executable, "-m", "services.pi_services.link_monitor", "--gui", "--demo", "--no-log", "--no-usbmon",
             "--system", str(system), "--snapshot", str(picture), "--duration", "4", *extra],
            cwd=ls.REPO, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(picture.is_file())
        return result

    def test_starts_with_a_broken_wiring_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            system = broken_copy(folder)
            self.run_link(system, folder)                                          # without the preview
            self.run_link(system, folder, "--cirkitt-preview", "--tab", "cirkitt")  # with it: the tab says why


if __name__ == "__main__":
    unittest.main()
