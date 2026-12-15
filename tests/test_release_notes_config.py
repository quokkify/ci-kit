from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENOVATE_PATH = ROOT / "renovate/default.json"


class ReleaseNotesConfigTests(unittest.TestCase):
    def load_config(self, path: Path) -> dict:
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsInstance(payload, dict)
        return payload

    def test_renovate_produces_deps_dependency_type(self) -> None:
        renovate = self.load_config(RENOVATE_PATH)
        self.assertEqual(renovate["semanticCommits"], "enabled")
        self.assertEqual(renovate["semanticCommitType"], "deps")
        # Scope is the manager name, as in quokkify/renovate-presets; Enrich only adds authored rich sections.
        self.assertEqual(renovate["semanticCommitScope"], "{{manager}}")


if __name__ == "__main__":
    unittest.main()
