"""Guard scheduled workflows against partial Python installs.

2026-12-27: digest.yml installed only `pillow`, but make_digest.py imports
ctsignal.cards -> altair, so Sunday's draft crashed and Monday's send had
nothing to send. Every workflow that installs Python packages must install
the full requirements.txt lock.
"""
from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


class TestWorkflowDependencies(unittest.TestCase):
    def test_every_pip_install_uses_requirements(self):
        commands = []
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if re.search(r"\bpip\s+install\b", stripped):
                    commands.append((path.name, lineno, stripped))
        self.assertTrue(commands, "expected at least one pip install in workflows")
        for name, lineno, command in commands:
            with self.subTest(workflow=name, line=lineno):
                self.assertIn(
                    "-r requirements.txt", command,
                    f"{name}:{lineno} installs a partial dependency set: {command}")

    def test_requirements_cover_digest_imports(self):
        text = (ROOT / "requirements.txt").read_text().lower()
        for pkg in ("altair", "pillow", "pyyaml", "requests"):
            with self.subTest(package=pkg):
                self.assertIn(pkg, text)


if __name__ == "__main__":
    unittest.main()
