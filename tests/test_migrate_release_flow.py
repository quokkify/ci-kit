from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("migrate_release_flow", ROOT / "scripts/migrate_release_flow.py")
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

TEST = ".github/workflows/test.yml"
DOCS = ".github/workflows/docs.yml"
VALIDATE = ".github/workflows/validate.yml"


def simple(**options: object) -> dict[str, object]:
    return {"release-type": "simple", "packages": {".": dict(options)}}


class ScanFiltersTest(TestCase):
    def test_pull_request_filter_on_main_blocks(self) -> None:
        self.assertEqual(
            module.scan_filters({TEST: "on:\n  pull_request:\n    branches: [main]\n"}),
            ([f"{TEST}: pull_request filters on main only"], []),
        )

    def test_pull_request_target_filter_on_main_blocks(self) -> None:
        blocking, notices = module.scan_filters({TEST: "on:\n  pull_request_target:\n    branches: [main]\n"})
        self.assertEqual((blocking, notices), ([f"{TEST}: pull_request_target filters on main only"], []))

    def test_dev_and_main_filters_pass(self) -> None:
        workflow = "on:\n  pull_request:\n    branches: [dev, main]\n  push:\n    branches: [dev, main]\n"
        self.assertEqual(module.scan_filters({TEST: workflow, VALIDATE: workflow}), ([], []))

    def test_single_string_branches_is_a_one_item_list(self) -> None:
        self.assertEqual(
            module.scan_filters({TEST: "on:\n  pull_request:\n    branches: main\n",
                                 DOCS: "on:\n  push:\n    branches: main\n"}),
            ([f"{TEST}: pull_request filters on main only"], [f"{DOCS}: push filters on main only"]),
        )

    def test_list_and_string_triggers_have_no_branch_filter(self) -> None:
        self.assertEqual(
            module.scan_filters({TEST: "on: [push, pull_request]\n", DOCS: "on: push\n"}),
            ([], []),
        )

    def test_generated_workflow_without_dev_blocks(self) -> None:
        blocking, notices = module.scan_filters({VALIDATE: "on:\n  push:\n    branches: [main]\n"})
        self.assertEqual(len(blocking), 1)
        self.assertIn(VALIDATE, blocking[0])
        self.assertIn("ci-kit template update", blocking[0])
        self.assertEqual(notices, [])

    def test_push_on_main_is_a_notice(self) -> None:
        self.assertEqual(
            module.scan_filters({DOCS: "on:\n  push:\n    branches: [main]\n"}),
            ([], [f"{DOCS}: push filters on main only"]),
        )

    def test_workflow_run_on_main_is_a_notice(self) -> None:
        workflow = "on:\n  workflow_run:\n    workflows: [CI]\n    branches: [main]\n"
        self.assertEqual(module.scan_filters({DOCS: workflow}), ([], [f"{DOCS}: workflow_run filters on main only"]))

    def test_branches_ignore_and_unfiltered_events_pass(self) -> None:
        workflow = "on:\n  pull_request:\n    branches-ignore: [main]\n  push:\n  workflow_dispatch:\n"
        self.assertEqual(module.scan_filters({TEST: workflow}), ([], []))

    def test_on_parsed_as_true_is_handled(self) -> None:
        # Unquoted ``on`` is YAML 1.1's boolean true under yaml.safe_load.
        workflow = "true:\n  pull_request:\n    branches: [main]\n"
        self.assertEqual(module.scan_filters({TEST: workflow}), ([f"{TEST}: pull_request filters on main only"], []))
        quoted = "'on':\n  pull_request:\n    branches: [main]\n"
        self.assertEqual(module.scan_filters({TEST: quoted}), ([f"{TEST}: pull_request filters on main only"], []))

    def test_release_workflow_and_keep_main_are_exempt(self) -> None:
        workflow = "on:\n  pull_request:\n    branches: [main]\n"
        self.assertEqual(
            module.scan_filters({module.RELEASE_WORKFLOW: workflow, ".github/workflows/pr-title.yml": workflow},
                                keep_main=[".github/workflows/pr-title.yml"]),
            ([], []),
        )

    def test_unreadable_workflow_blocks(self) -> None:
        for text in ("on: [", "name: no triggers\n", "on: 3\n", "- a list\n",
                     "on:\n  pull_request:\n    branches: {main: true}\n"):
            with self.subTest(text=text):
                blocking, notices = module.scan_filters({TEST: text})
                self.assertEqual(len(blocking), 1)
                self.assertTrue(blocking[0].startswith(f"{TEST}: "))
                self.assertIn("cannot read triggers", blocking[0])
                self.assertEqual(notices, [])


class DeriveReleaseAnswersTest(TestCase):
    def test_derives_the_ci_kit_config(self) -> None:
        config = json.loads((ROOT / "modules/release/template/.github/release-please/config.json.jinja").read_text())
        self.assertEqual(module.derive_release_answers(config, has_version_txt=False), {
            "release_flow": "branch",
            "release_bump_minor_pre_major": True,
            "release_types": ["feat", "fix", "deps", "perf", "refactor", "revert", "chore"],
            "release_version_files": [],
        })

    def test_version_txt_and_extra_files(self) -> None:
        config = simple(**{"extra-files": ["README.md", {"type": "generic", "path": "docs/configuration.md"}]})
        self.assertEqual(module.derive_release_answers(config, has_version_txt=True)["release_version_files"], [
            {"path": "version.txt", "kind": "plain"},
            {"path": "README.md", "kind": "annotated"},
            {"path": "docs/configuration.md", "kind": "annotated"},
        ])

    def test_absent_options_take_release_please_defaults(self) -> None:
        answers = module.derive_release_answers({"release-type": "simple", "packages": {".": {}}}, has_version_txt=False)
        self.assertIs(answers["release_bump_minor_pre_major"], False)
        self.assertEqual(answers["release_types"], ["feat", "fix", "perf", "revert"])

    def test_package_options_override_top_level(self) -> None:
        config = {
            "release-type": "maven",
            "bump-minor-pre-major": False,
            "changelog-sections": [{"type": "docs", "section": "Docs"}],
            "packages": {".": {"release-type": "simple", "bump-minor-pre-major": True,
                               "changelog-sections": [{"type": "feat", "section": "Features"}]}},
        }
        answers = module.derive_release_answers(config, has_version_txt=False)
        self.assertIs(answers["release_bump_minor_pre_major"], True)
        self.assertEqual(answers["release_types"], ["feat"])

    def test_duplicate_section_type_keeps_the_first(self) -> None:
        config = simple(**{"changelog-sections": [
            {"type": "feat", "section": "Features"},
            {"type": "fix", "section": "Fixes"},
            {"type": "feat", "section": "More features"},
        ]})
        self.assertEqual(module.derive_release_answers(config, has_version_txt=False)["release_types"], ["feat", "fix"])

    def test_derivation_refuses_what_it_cannot_express(self) -> None:
        cases = {
            "backend": {"release-type": "simple", "packages": {".": {}, "backend": {}}},
            "maven": {"release-type": "maven", "packages": {".": {}}},
            "package.json": simple(**{"extra-files": [{"type": "json", "path": "package.json", "jsonpath": "$.version"}]}),
        }
        for name, config in cases.items():
            with self.subTest(name=name), self.assertRaises(module.Refusal) as raised:
                module.derive_release_answers(config, has_version_txt=False)
            self.assertIn(name, str(raised.exception))

    def test_refuses_an_extra_file_path_copier_rejects(self) -> None:
        for path in ("../outside.md", "/README.md", "docs\\guide.md", "a\nb.md", ""):
            with self.subTest(path=path), self.assertRaises(module.Refusal) as raised:
                module.derive_release_answers(simple(**{"extra-files": [path]}), has_version_txt=False)
            self.assertIn(repr(path), str(raised.exception))

    def test_refuses_section_types_copier_rejects(self) -> None:
        hidden_only = simple(**{"changelog-sections": [{"type": "docs", "section": "Docs", "hidden": True}]})
        with self.assertRaises(module.Refusal) as raised:
            module.derive_release_answers(hidden_only, has_version_txt=False)
        self.assertIn("no visible", str(raised.exception))
        bad_type = simple(**{"changelog-sections": [{"type": "Feat", "section": "Features"}]})
        with self.assertRaises(module.Refusal) as raised:
            module.derive_release_answers(bad_type, has_version_txt=False)
        self.assertIn("'Feat'", str(raised.exception))


class CliTest(TestCase):
    def setUp(self) -> None:
        environment = {key: value for key, value in os.environ.items() if key != "GITHUB_ACTIONS"}
        patcher = patch.dict(os.environ, environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cli_guards(self) -> None:
        for argv in (["--repo", "acme"],
                     ["--repo", "acme/widget", "--baseline-tag", "v1.0.0"],
                     ["--repo", "acme/widget", "--baseline-from", "assets-v1.0.0"],
                     ["--repo", "acme/widget", "--baseline-tag", "1.0", "--baseline-from", "x"],
                     ["--repo", "acme/widget", "--legacy-ruleset", "abc"]):
            with self.subTest(argv=argv), patch("sys.stderr", new_callable=io.StringIO), \
                    self.assertRaises(SystemExit) as raised:
                module.main(argv)
            self.assertEqual(raised.exception.code, 2)

        os.environ.pop("GH_TOKEN", None)
        os.environ.pop("GITHUB_TOKEN", None)
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(module.main(["--repo", "acme/widget", "--apply", "--rollback"]), 2)
        self.assertIn("ERROR: set GH_TOKEN or GITHUB_TOKEN", stderr.getvalue())

    def test_valid_arguments_with_a_token_pass_validation(self) -> None:
        os.environ["GH_TOKEN"] = "test-token"
        argv = ["--repo", "acme/widget", "--check", "Validate / test", "--check", "CodeQL / analyze",
                "--checks-revision", "0123456789abcdef0123456789abcdef01234567", "--legacy-ruleset", "42",
                "--keep-main", ".github/workflows/pr-title.yml", "--close-release-please",
                "--baseline-tag", "v0.21.1", "--baseline-from", "assets-v0.21.1"]
        self.assertEqual(module.main(argv), 0)
        args = module.parser().parse_args(argv)
        self.assertEqual(args.checks, ["Validate / test", "CodeQL / analyze"])
        self.assertEqual(args.legacy_ruleset, 42)
        self.assertEqual(args.keep_main, [".github/workflows/pr-title.yml"])


if __name__ == "__main__":
    main()
