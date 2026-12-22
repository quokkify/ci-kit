"""Compare the CLI with the scripts in the reusable workflow on real Git indexes."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.codeql import select_languages
from module_test_support import git, mkdtemp
from test_codeql_module import (
    DECLARED, REUSABLE, ci_kit_shim, plan_steps, planned_languages, pull_request_repo, run_step,
    select_languages as workflow_override,
)

NO_RESULT = "::warning title=CodeQL shadow::TypeScript gave no result. Using the workflow selection.\n"
DIFFERENT = "::warning title=CodeQL shadow::TypeScript languages differ. Using the workflow selection.\n"
EXPRESSION = re.compile(r"\$\{\{ ([\w.-]+) \}\}")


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
        for step_id in ("generated", "shadow"):
            self.assertEqual(plan_steps()[step_id]["if"], "steps.override.outputs.plan == 'true'")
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

    def test_shadow_warns_unless_the_generated_step_gave_the_same_languages(self):
        expected = '["actions","python"]'
        for outcome, actual, warning in (
            ("success", expected, ""),
            ("success", '["actions"]', DIFFERENT),
            ("success", "", NO_RESULT),
            ("failure", "", NO_RESULT),
            ("failure", expected, NO_RESULT),
            ("skipped", "", NO_RESULT),
            ("", "", NO_RESULT),
        ):
            with self.subTest(outcome=outcome, actual=actual):
                result, outputs = run_step("shadow", {"EXPECTED": expected, "ACTUAL": actual, "OUTCOME": outcome})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((result.stdout, result.stderr, outputs), (warning, "", {}))


def run_generated(repo, event="push", base_sha="", override="[]", **env):
    return run_step(
        "generated", {"OVERRIDE": override, "EVENT_NAME": event, "BASE_SHA": base_sha, **env}, workspace=repo,
    )


class GeneratedSelectionTests(unittest.TestCase):
    """The script of the step `Select languages with TypeScript`, which later decides."""

    @classmethod
    def setUpClass(cls):
        cls.repo, cls.sha = pull_request_repo(["python"], {"app.py": "1\n"}, [], {"app.py": "1\n"})

    def assert_refused(self, result, outputs):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(outputs, {})
        self.assertRegex(result.stdout, r"\A::error title=CodeQL languages::Cannot select the languages\.[^\n]*\n\Z")
        self.assertEqual(result.stderr, "")

    def test_a_pull_request_needs_a_readable_base(self):
        for event in ("pull_request", "pull_request_target"):
            for base_sha in ("", "not-a-sha", "a" * 40, "HEAD", self.sha + "\n::warning::injected"):
                with self.subTest(event=event, base_sha=base_sha):
                    self.assert_refused(*run_generated(self.repo, event, base_sha))
            result, outputs = run_generated(self.repo, event, self.sha)
            self.assertEqual(outputs, {"languages": '["actions","python"]'}, result.stdout + result.stderr)

    def test_other_events_do_not_read_the_base(self):
        for event in ("push", "schedule", "workflow_dispatch", "merge_group"):
            for base_sha in ("", "not-a-sha", "a" * 40, self.sha):
                with self.subTest(event=event, base_sha=base_sha):
                    result, outputs = run_generated(self.repo, event, base_sha)
                    self.assertEqual(outputs, {"languages": '["actions"]'}, result.stdout + result.stderr)

    def test_a_missing_checkout_is_refused(self):
        for workspace in (mkdtemp("no-checkout-") / "missing", self.repo / "app.py"):
            with self.subTest(workspace=workspace.name):
                self.assert_refused(*run_generated(workspace))

    def script_repo(self):
        """A pull request that removes the Python module and leaves only a script."""
        return pull_request_repo(["python"], {}, [], {"job": "#!/usr/bin/env python3\n"})

    def test_an_index_entry_without_its_object_is_refused(self):
        repo, sha = pull_request_repo(["python"], {}, [], {})
        git(repo, "update-index", "--add", "--cacheinfo", f"100644,{'1' * 40},job")
        self.assert_refused(*run_generated(repo, "pull_request", sha))

    def test_an_index_that_cannot_be_read_is_refused(self):
        repo, sha = self.script_repo()
        (repo / ".git/index").write_bytes(b"not an index")
        self.assert_refused(*run_generated(repo, "pull_request", sha))

    def test_a_partial_clone_downloads_no_object(self):
        repo, sha = self.script_repo()
        promisor = mkdtemp("codeql-promisor-") / "promisor.git"
        git(repo, "clone", "-q", "--bare", "--no-hardlinks", ".", str(promisor))
        for key in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):
            git(promisor, "config", key, "true")
        git(repo, "remote", "add", "origin", promisor.as_uri())
        git(repo, "config", "remote.origin.promisor", "true")
        git(repo, "config", "extensions.partialClone", "origin")
        oid = git(repo, "rev-parse", "HEAD:job")
        script = repo / ".git/objects" / oid[:2] / oid[2:]
        script.unlink()
        self.assert_refused(*run_generated(repo, "pull_request", sha))
        self.assertFalse(script.exists())

    def test_an_unknown_event_is_refused(self):
        self.assert_refused(*run_generated(self.repo, "", self.sha))

    def test_an_override_needs_no_checkout_and_is_written_like_the_inline_selection(self):
        override = '["ruby", "\u00e9 \\n::warning::x \U0001f680"]'
        inline = run_step("languages", {"OVERRIDE": override, "PLAN_NEEDED": "false"})[1]
        result, outputs = run_generated(mkdtemp("not-a-checkout-") / "missing", override=override)
        self.assertEqual(outputs, inline, result.stdout + result.stderr)

    def test_an_invalid_override_is_refused(self):
        for override in ("", "{}", "[1]", "null", "not json", "[] []"):
            with self.subTest(override=override):
                self.assert_refused(*run_generated(self.repo, override=override))


def run_job(repo, base_sha, broken_env=None, timeout=None):
    """Run the plan job's scripts as the runner wires them, with `broken_env` added to the generated step only."""
    job = yaml.safe_load(REUSABLE.read_text())["jobs"]["plan"]
    context = {
        "inputs.languages-override": "[]", "github.event_name": "pull_request",
        "github.event.pull_request.base.sha": base_sha,
    }

    def evaluate(value):
        return EXPRESSION.sub(lambda match: context.get(match[1], ""), value)

    failed, log = False, ""
    for step_id, step in plan_steps().items():
        if "run" not in step or step_id == "Install ci-kit":
            continue
        env = {name: evaluate(value) for name, value in step.get("env", {}).items()}
        env.update(broken_env if broken_env and step_id == "generated" else {})
        try:
            result, outputs = run_step(step_id, env, workspace=repo, timeout=timeout if step_id == "generated" else None)
            succeeded = result.returncode == 0
            log += result.stdout
        except subprocess.TimeoutExpired:
            succeeded, outputs = False, {}
        context[f"steps.{step_id}.outcome"] = "success" if succeeded else "failure"
        context.update({f"steps.{step_id}.outputs.{name}": value for name, value in outputs.items()})
        failed = failed or not (succeeded or step.get("continue-on-error"))
    return failed, evaluate(job["outputs"]["languages"]), log


class GeneratedStepSafetyTests(unittest.TestCase):
    """Consumers run this workflow: the compared step may change nothing but a warning."""

    @classmethod
    def setUpClass(cls):
        cls.repo, cls.sha = pull_request_repo(["python"], {"app.py": "1\n"}, [], {"app.py": "1\n"})

    def preload(self, code):
        """Break the real script from inside its own Node.js process."""
        path = mkdtemp("codeql-preload-") / "preload.js"
        path.write_text(code)
        return {"NODE_OPTIONS": f"--require={path}"}

    def test_a_working_step_compares_equal(self):
        failed, languages, log = run_job(self.repo, self.sha)
        self.assertEqual((failed, languages), (False, '["actions","python"]'), log)
        self.assertNotIn("::warning", log)

    def test_a_broken_step_changes_only_the_warning(self):
        write = "require('node:fs').appendFileSync(process.env.GITHUB_OUTPUT, 'languages=%s\\n');"
        right, wrong = write % '["actions","python"]', write % '["actions"]'
        hang = "Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0);"
        for label, code, warning, timeout in (
            ("exit code", "process.exit(3);", NO_RESULT, None),
            ("abort", "process.abort();", NO_RESULT, None),
            ("syntax error", "(", NO_RESULT, None),
            ("no output", "process.exit(0);", NO_RESULT, None),
            ("output, then a failure", right + "process.exit(1);", NO_RESULT, None),
            ("another selection", wrong + "process.exit(0);", DIFFERENT, None),
            ("timeout", hang, NO_RESULT, 3),
        ):
            with self.subTest(label):
                failed, languages, log = run_job(self.repo, self.sha, self.preload(code), timeout)
                self.assertEqual((failed, languages), (False, '["actions","python"]'), log)
                self.assertIn(warning, log)

    def test_a_step_that_reads_the_checkout_differently_changes_only_the_warning(self):
        repo, sha = pull_request_repo(["python"], {"app.py": "1\n"}, [], {"app.py": "1\n"})
        shutil.rmtree(repo / ".ci/modules", ignore_errors=True)
        (repo / ".ci").mkdir(exist_ok=True)
        (repo / ".ci/modules").symlink_to("modules")
        failed, languages, log = run_job(repo, sha)
        self.assertEqual((failed, languages), (False, '["actions","python"]'), log)
        self.assertIn(NO_RESULT, log)

    def test_the_runner_wiring_keeps_the_step_harmless(self):
        text = REUSABLE.read_text()
        step = plan_steps()["generated"]
        self.assertIs(step["continue-on-error"], True)
        self.assertEqual(step["timeout-minutes"], 1)
        ids = list(plan_steps())
        self.assertLess(ids.index("languages"), ids.index("generated"))
        # Only the comparison reads the step.
        readers = [name for name, other in plan_steps().items() if "steps.generated." in json.dumps(other)]
        self.assertEqual(readers, ["shadow"])
        self.assertEqual(text.count("steps.generated."), 2)


if __name__ == "__main__":
    unittest.main()
