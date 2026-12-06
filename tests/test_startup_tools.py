"""Regression tests for quiet startup dependency checks and colored logs."""
import logging
import unittest
from pathlib import Path

from app import _ColorConsoleFormatter
from tools.dependencies_ready import missing_requirements


class StartupToolTests(unittest.TestCase):
    def test_requirement_versions_are_compared_with_normalized_pip_names(self):
        requirements = "Flask==3.1.3\nFlask-Login==0.6.3\n"
        installed = {"flask": "3.1.3", "Flask_Login": "0.6.3"}
        self.assertEqual(missing_requirements(requirements, installed), [])

    def test_missing_or_outdated_pins_are_reported(self):
        requirements = "Flask==3.1.3\nDulwich==1.2.22\n"
        installed = {"flask": "3.1.2"}
        self.assertEqual(
            missing_requirements(requirements, installed),
            ["Flask==3.1.3", "Dulwich==1.2.22"],
        )

    def test_windows_launcher_uses_any_supported_python_three_runtime(self):
        batch = (Path(__file__).resolve().parents[1] / "start.bat").read_text(encoding="utf-8")
        self.assertIn('py -3 -c "import sys;', batch)
        self.assertNotIn("py -3.12", batch)
        self.assertIn(r'".venv\Scripts\python.exe" serve.py', batch)

    def test_console_formatter_uses_color_only_when_enabled(self):
        record = logging.LogRecord("test", logging.INFO, __file__, 1, "Starting botyaraRP...", (), None)
        colored = _ColorConsoleFormatter(use_color=True).format(record)
        plain = _ColorConsoleFormatter(use_color=False).format(record)
        self.assertIn("Starting botyaraRP...", colored)
        self.assertIn("\033[36m", colored)
        self.assertNotIn("\033[", plain)


if __name__ == "__main__":
    unittest.main()
