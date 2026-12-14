from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.config import load_config
from module_test_support import render_tree, shared_template_repo

TEMPLATE_CONFIG = ROOT / "modules/release/template/.github/release-please/config.json.jinja"
OWN_RELEASE_PLEASE_READERS = ('ROOT / ".github/release-please', "ROOT / '.github/release-please")

spec = importlib.util.spec_from_file_location("migrate_release_flow", ROOT / "scripts/migrate_release_flow.py")
assert spec and spec.loader
migrate_release_flow = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = migrate_release_flow
spec.loader.exec_module(migrate_release_flow)

PHASE_RELEASE_TYPES = ("feat", "fix", "deps", "perf", "refactor", "revert", "chore")


class OwnDeclarationTests(unittest.TestCase):
    def test_declaration_is_the_default_branch_render(self) -> None:
        rendered = render_tree(
            shared_template_repo(),
            None,
            {"module": "release", "toolkit_version": "v99.0.0", "release_flow": "branch"},
        )
        self.assertEqual(rendered[".ci/modules/release.yml"], (ROOT / ".ci/modules/release.yml").read_bytes())

    def test_declaration_holds_the_phase_values(self) -> None:
        config = load_config(ROOT)
        self.assertEqual(config.flow, "branch")
        self.assertIs(config.bump_minor_pre_major, True)
        self.assertEqual(config.release_types, PHASE_RELEASE_TYPES)
        self.assertEqual(config.version_files, ())
        self.assertIsNone(config.publish_workflow)

    def test_declaration_keeps_todays_release_please_behaviour(self) -> None:
        answers = migrate_release_flow.derive_release_answers(json.loads(TEMPLATE_CONFIG.read_text()), False)
        self.assertEqual(tuple(answers["release_types"]), load_config(ROOT).release_types)
        self.assertIs(answers["release_bump_minor_pre_major"], True)

    def test_nothing_reads_ci_kit_own_release_please_files(self) -> None:
        readers = [
            path.relative_to(ROOT).as_posix()
            for directory in ("scripts", "tests")
            for pattern in ("*.py", "*.cjs")
            for path in sorted((ROOT / directory).rglob(pattern))
            if path != Path(__file__).resolve()
            and any(spelling in path.read_text(encoding="utf-8") for spelling in OWN_RELEASE_PLEASE_READERS)
        ]
        self.assertEqual(readers, [])


if __name__ == "__main__":
    unittest.main()
