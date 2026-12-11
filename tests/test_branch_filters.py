from __future__ import annotations

import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from module_test_support import rendered_repo

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ".github/workflows"
UPDATE_SNIPPET = (
    'git switch "$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)" && git pull --ff-only'
)


def load(path: Path) -> dict:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    workflow["on"] = workflow.pop(True)
    return workflow


class BranchFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = rendered_repo("core", "security", "labels")

    def triggers(self, name: str) -> dict:
        return load(self.repo / WORKFLOWS / name)["on"]

    def test_rendered_module_workflows_push_on_dev_and_main(self) -> None:
        for name in ("validate.yml", "codeql.yml", "gitleaks.yml"):
            with self.subTest(workflow=name):
                self.assertEqual(self.triggers(name)["push"], {"branches": ["dev", "main"]})
        self.assertEqual(self.triggers("labels.yml")["push"]["branches"], ["dev", "main"])

    def test_pull_request_triggers_stay_unfiltered(self) -> None:
        for name in ("validate.yml", "codeql.yml", "gitleaks.yml"):
            with self.subTest(workflow=name):
                self.assertIsNone(self.triggers(name)["pull_request"])

    def test_toolkit_own_workflows_push_on_dev_and_main(self) -> None:
        for name in ("validate-toolkit.yml", "codeql.yml"):
            with self.subTest(workflow=name):
                self.assertEqual(load(ROOT / WORKFLOWS / name)["on"]["push"], {"branches": ["dev", "main"]})

    def test_ci_kit_doc_updates_from_the_default_branch(self) -> None:
        doc = (self.repo / "docs/ci-kit.md").read_text(encoding="utf-8")
        self.assertIn(UPDATE_SNIPPET, doc)
        self.assertNotIn("git switch main", doc)
        self.assertNotIn("git switch dev", doc)


if __name__ == "__main__":
    unittest.main()
