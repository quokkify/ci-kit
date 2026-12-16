"""Compare the CLI with the scripts in the reusable workflow on real Git indexes."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.codeql import select_languages
from module_test_support import git, mkdtemp
from test_codeql_module import (
    DECLARED, ci_kit_shim, plan_steps, planned_languages, pull_request_repo, run_step,
    select_languages as workflow_override,
)


def cli(repo, *args):
    return subprocess.run(
        [str(ci_kit_shim() / "ci-kit"), "codeql-languages", "--repo", str(repo), *args],
        cwd=mkdtemp("language-cli-"), text=True, capture_output=True, timeout=30,
    )


class LanguageComparisonTests(unittest.TestCase):
    def compare(self, repo, sha, expected):
        decision, languages = planned_languages(repo, "pull_request" if sha else "push", sha)
        self.assertEqual(decision.returncode, 0, decision.stdout + decision.stderr)
        self.assertEqual(languages, expected)
        candidate = cli(repo, *(["--base", sha] if sha else []))
        self.assertEqual(candidate.returncode, 0, candidate.stderr)
        self.assertEqual(json.loads(candidate.stdout), languages)
        result, outputs = run_step("shadow", {
            "EXPECTED": json.dumps(languages, separators=(",", ":")),
            "BASE_NEEDED": "true" if sha else "false", "BASE_SHA": sha,
        }, workspace=repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("::warning", result.stdout)
        self.assertEqual(outputs, {})

    def test_removed_modules_and_index_evidence(self):
        for files, expected in (
            ({"web.ts": "", "Main.java": ""}, ["actions", "javascript-typescript", "java-kotlin"]),
            ({"bin/job": "#!/usr/bin/env python3\n"}, ["actions", "python"]),
            ({"bin/job": "#!/usr/bin/env node\n"}, ["actions", "javascript-typescript"]),
            ({"docs.md": ""}, ["actions"]),
        ):
            with self.subTest(files=files):
                repo, sha = pull_request_repo(list(DECLARED), {}, [], files)
                (repo / "untracked.py").write_text("ignored")
                self.compare(repo, sha, expected)

    def test_broken_and_unsupported_declarations_still_count(self):
        for declaration in ("[", "schema_version: 999\n"):
            with self.subTest(declaration=declaration):
                repo, sha = pull_request_repo(list(DECLARED), {}, ["java"], {"keep.py": ""})
                (repo / ".ci/modules/java.yml").write_text(declaration)
                git(repo, "add", ".ci/modules/java.yml")
                self.compare(repo, "", ["actions", "java-kotlin"])
                self.compare(repo, sha, ["actions", "java-kotlin", "python"])

    def test_override_bypasses_planning(self):
        override = '["ruby","actions"]'
        expected = workflow_override(override, "")
        self.assertEqual(expected, ["ruby", "actions"])
        self.assertEqual(run_step("override", {"OVERRIDE": override})[1]["plan"], "false")
        self.assertEqual(plan_steps()["shadow"]["if"], "steps.override.outputs.plan == 'true'")
        candidate = cli(mkdtemp("override-") / "missing", "--override", override)
        self.assertEqual(candidate.returncode, 0, candidate.stderr)
        self.assertEqual(json.loads(candidate.stdout), expected)

    def test_missing_base_yields_no_decision(self):
        repo, _ = pull_request_repo(["node"], {}, [], {})
        for unavailable in ("", "a" * 40):
            decision, languages = planned_languages(repo, "pull_request", unavailable)
            self.assertNotEqual(decision.returncode, 0)
            self.assertIsNone(languages)
            result = cli(repo, "--base", unavailable)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")

    def test_invalid_selector_inputs_are_rejected(self):
        plan = {"schema_version": 1, "discovered_modules": ["python"], "codeql": ["actions", "python"]}
        valid = dict(override=[], head=plan, base_required=True, base=plan, absent=[])
        for change in (
            {"head": None}, {"base": None}, {"base_required": None}, {"override": "python"},
            {"head": {**plan, "schema_version": 2}}, {"base": {**plan, "codeql": []}},
            {"head": {**plan, "codeql": ["actions"]}}, {"absent": ["actions"]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                select_languages(**{**valid, **change})

    def test_shadow_only_warns_on_mismatch_or_command_failure(self):
        repo, _ = pull_request_repo([], {}, [], {"README.md": "Documentation only\n"})
        for required, warning in (
            ("false", "CLI languages differ"),
            ("true", "CLI comparison unavailable (exit code 2)"),
        ):
            result, outputs = run_step("shadow", {
                "EXPECTED": '["actions","python"]', "BASE_NEEDED": required, "BASE_SHA": "",
            }, workspace=repo)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, f"::warning title=CodeQL shadow::{warning}. Using the workflow selection.\n")
            self.assertEqual(result.stderr, "")
            self.assertEqual(outputs, {})
