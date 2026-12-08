from __future__ import annotations

import dataclasses
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import MappingProxyType
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.config import ReleaseConfig, VersionFile, load_config
from ci_kit.release.errors import ReleaseError

DECLARATION = """schema_version: 1
flow: branch
bump_minor_pre_major: true
release_types: [feat, fix, deps, perf, refactor, revert, chore]
version_files:
  - {path: version.txt, kind: plain}
  - {path: "common-utils/**/README.md", kind: annotated}
publish_workflow: .github/workflows/publish.yml
publish_permissions: {contents: read, packages: write}
"""


class LoadConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def declare(self, text: str) -> Path:
        path = Path(self.tmp) / ".ci/modules/release.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return Path(self.tmp)

    def test_absent_keys_take_the_defaults(self):
        self.assertEqual(load_config(self.declare("schema_version: 1\n")), ReleaseConfig(
            "release-please", True, ("feat", "fix", "deps", "perf", "refactor", "revert", "chore"), (), None,
            MappingProxyType({"contents": "read"})))

    def test_design_example_declaration(self):
        config = load_config(self.declare(DECLARATION))
        self.assertEqual(config.flow, "branch")
        self.assertEqual(config.version_files, (VersionFile("version.txt", "plain"), VersionFile("common-utils/**/README.md", "annotated")))
        self.assertEqual(config.publish_workflow, ".github/workflows/publish.yml")
        self.assertEqual(dict(config.publish_permissions), {"contents": "read", "packages": "write"})

    def test_missing_declaration(self):
        with self.assertRaisesRegex(ReleaseError, r"\.ci/modules/release\.yml not found: install the release module"):
            load_config(Path(self.tmp))

    def test_regression_guard_an_unreadable_declaration_is_a_release_error(self):
        root = self.declare("schema_version: 1\n")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")), \
                self.assertRaisesRegex(ReleaseError, r"^\.ci/modules/release\.yml: cannot read: denied"):
            load_config(root)

    def test_regression_guard_a_declaration_that_is_not_utf8_is_a_release_error(self):
        root = self.declare("schema_version: 1\n")
        (root / ".ci/modules/release.yml").write_bytes(b"schema_version: 1\nflow: caf\xe9\n")
        with self.assertRaisesRegex(ReleaseError, r"^\.ci/modules/release\.yml: "):
            load_config(root)

    def test_unparseable_or_non_mapping_declaration(self):
        for text in ("a: [", "- 1\n"):
            with self.subTest(text=text), self.assertRaisesRegex(ReleaseError, r"^\.ci/modules/release\.yml: "):
                load_config(self.declare(text))

    def test_schema_violations_name_the_key(self):
        for yaml_text, where in (
            ("schema_version: 1\nextra: 1\n", "<root>"), ("schema_version: 1\nflow: trunk\n", "flow"),
            ("schema_version: 1\nrelease_types: []\n", "release_types"),
            ("schema_version: 1\nversion_files: [{path: ../x, kind: plain}]\n", "version_files/0/path"),
            ("schema_version: 1\nversion_files: [{path: /x, kind: plain}]\n", "version_files/0/path"),
            ("schema_version: 1\nversion_files: [{path: x, kind: json}]\n", "version_files/0/kind"),
            ("schema_version: 1\npublish_workflow: publish.yml\n", "publish_workflow"),
            ("schema_version: 1\npublish_permissions: {packages: write}\n", "publish_permissions"),
            ("schema_version: 1\npublish_permissions: {contents: admin}\n", "publish_permissions/contents"),
            ("schema_version: 2\n", "schema_version"),
        ):
            with self.subTest(where=where), self.assertRaisesRegex(ReleaseError, f"schema violation at {re.escape(where)}:"):
                load_config(self.declare(yaml_text))

    def test_config_is_immutable(self):
        config = load_config(self.declare("schema_version: 1\n"))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            config.flow = "branch"
        with self.assertRaises(TypeError):
            config.publish_permissions["packages"] = "write"


if __name__ == "__main__":
    unittest.main()
