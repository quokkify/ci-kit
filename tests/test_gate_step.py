"""Run the script of the step `Evaluate gate` of validate.yml. `ci / gate` must never pass without a verdict."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Callable, NamedTuple

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "tools"))

from ci_kit.modules import MODULES
from module_test_support import mkdtemp
from test_codeql_module import step_command

REF = "0123456789abcdef0123456789abcdef01234567"
JOB_IDS = ("plan", "core-checks", "java", "python", "node", "docker")
ENABLED = ["core", "java"]
NO_FILE = object()
FAILED_JAVA = [{"name": "ci / java (App) / test (core)", "conclusion": "failure", "steps": [
    {"name": "Set up Java", "conclusion": "success", "number": 3},
    {"name": "Run tests", "conclusion": "failure", "number": 7},
]}]


def gate_job() -> dict:
    return yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text(encoding="utf-8"))["jobs"]["gate"]


def gate_step() -> dict:
    return next(step for step in gate_job()["steps"] if step.get("name") == "Evaluate gate")


def needs(**results: str) -> dict:
    """The `needs` context of the job: every job succeeded, except those named (`core_checks` for `core-checks`)."""
    return {job: {"result": results.get(job.replace("-", "_"), "success"), "outputs": {}} for job in JOB_IDS}


def passes(results: dict, enabled_jobs: list[str]) -> bool:
    """The rule of the gate, written independently of the script."""
    required = ["plan", *enabled_jobs]
    return (all(results.get(job, {}).get("result") == "success" for job in required)
            and all(entry.get("result") in ("success", "skipped") for entry in results.values()))


class Run(NamedTuple):
    code: int
    stdout: str
    stderr: str
    summary: str


def run_gate(results, enabled=ENABLED, *, jobs=NO_FILE, script=None, stdout=subprocess.PIPE, **env) -> Run:
    """Run the step like the runner. `results` and `enabled` are written as they are when they are text."""
    step = dict(gate_step(), run=script) if script is not None else gate_step()
    directory = mkdtemp("gate-step-")
    summary = directory / "summary.md"
    summary.touch()
    if jobs is not NO_FILE:
        (directory / "jobs.json").write_bytes(jobs if isinstance(jobs, bytes) else json.dumps(jobs).encode())
    values = {
        "ENABLED": enabled, "NEEDS": results, "PLAN_CODES": "[]", "TEMPLATE_COMMITS": "{}", "TOOLKIT_REF": REF,
        "GITHUB_STEP_SUMMARY": str(summary), **env,
    }
    values = {name: value if isinstance(value, str) else json.dumps(value) for name, value in values.items()}
    assert set(step["env"]) <= set(values), "the step has a variable that the tests do not set"
    result = subprocess.run(
        step_command(step, mkdtemp("gate-runner-temp-")), cwd=directory, env={**os.environ, **values},
        stdout=stdout, stderr=subprocess.PIPE, timeout=30,
    )
    return Run(result.returncode, (result.stdout or b"").decode(), result.stderr.decode(),
               summary.read_text(encoding="utf-8"))


def rows(table: str) -> list[list[str]]:
    return [[cell.strip() for cell in line.split("|")[1:-1]]
            for line in table.split("\n") if line.startswith("| ")][2:]


class Case(NamedTuple):
    name: str
    arguments: dict
    code: int
    check: Callable[[Run], bool] = lambda run: True


def result_cases():
    for job in ("plan", "core-checks", "java", "node"):
        for result in ("failure", "cancelled", "skipped", "timed_out"):
            results = needs(**{job.replace("-", "_"): result})
            code = 0 if passes(results, ["core-checks", "java"]) else 1
            yield Case(f"{job} {result}", {"results": results}, code)


def table_of(run: Run) -> bool:
    return rows(run.summary) != [] and run.stdout.startswith(run.summary)


def no_table(run: Run) -> bool:
    return run.summary == "" and "|" not in run.stdout and run.stderr.startswith("ci-kit gate: ")


CASES = [
    Case("all jobs passed", {"results": needs()}, 0,
         lambda run: [row[0] for row in rows(run.summary)] == ENABLED and table_of(run) and "::" not in run.stdout),
    *result_cases(),
    Case("an enabled job is absent", {"results": {k: v for k, v in needs().items() if k != "java"}}, 1,
         lambda run: "::error title=CIK-CORE-020::java: skipped (template)\n" in run.stdout),
    Case("plan is absent", {"results": {k: v for k, v in needs().items() if k != "plan"}}, 1),
    Case("plan failed and gave no outputs", {
        "results": needs(plan="failure", core_checks="skipped", java="skipped", python="skipped", node="skipped",
                         docker="skipped"),
        "enabled": "", "PLAN_CODES": "", "TEMPLATE_COMMITS": "",
    }, 1, lambda run: [row[0] for row in rows(run.summary)] == ["plan"] and table_of(run)),
    Case("a job without a result", {"results": {**needs(), "node": {}}}, 1,
         lambda run: run.stderr == "ci-kit gate: no result for: node\n"),
    Case("a result that is not text", {"results": {**needs(), "node": {"result": True}}}, 1,
         lambda run: run.stderr == "ci-kit gate: no result for: node\n"),
    Case("a job that is not an object", {"results": {**needs(), "node": "success"}}, 1,
         lambda run: run.stderr == "ci-kit gate: no result for: node\n"),
    Case("jobs without a result and names that hold workflow commands", {
        "results": {**needs(), "a\r\n::error::x": {}, "##[error]y": None},
    }, 1, lambda run: (run.stderr == "ci-kit gate: no result for: a  ::error::x, ## [error]y\n"
                       and "##[" not in run.stdout)),
    Case("a result in another case", {"results": needs(java="Success")}, 1),
    Case("a result in another case of a job that is not enabled", {"results": needs(node="Skipped")}, 1),
    Case("plan succeeded but named no modules", {
        "results": needs(core_checks="skipped", java="skipped", python="skipped", node="skipped", docker="skipped"),
        "enabled": "",
    }, 1, lambda run: (run.summary == "" and run.stdout == ""
                       and run.stderr == "ci-kit gate: plan succeeded but named no modules\n")),
    Case("plan named an empty list", {"results": needs(), "enabled": "[]"}, 0),
    Case("no modules and a failed job", {"results": needs(java="failure"), "enabled": ""}, 1,
         lambda run: [row[0] for row in rows(run.summary)] == ["java"]),
    Case("the codes of a failed plan", {
        "results": needs(plan="failure"), "PLAN_CODES": ["CIK-CORE-010"],
    }, 1, lambda run: (f"/blob/{REF}/docs/errors/CIK-CORE-010.md)" in rows(run.summary)[0][6]
                       and "::error title=CIK-CORE-010::plan: fail (template)\n" in run.stdout)),
    Case("a newline in a table cell", {"results": needs(), "TEMPLATE_COMMITS": {"core": "a\nb|c"}}, 0,
         lambda run: "| core | a b\\|c |" in run.summary),
    Case("a newline and a colon in an annotation", {
        "results": needs(plan="x\n::y"), "PLAN_CODES": ["A:B,C\nD"],
    }, 1, lambda run: "::error title=A%3AB%2CC%0AD::plan: x%0A::y (template)\n" in run.stdout),
    Case("plan codes that are not a list", {"results": needs(), "PLAN_CODES": "1"}, 1, no_table),
    Case("template commits that are not an object", {"results": needs(), "TEMPLATE_COMMITS": "[]"}, 1, no_table),
    Case("a template commit that is not text", {"results": needs(), "TEMPLATE_COMMITS": '{"other":1}'}, 1,
         no_table),
    Case("an unknown job failed", {"results": {**needs(), "other": {"result": "failure"}}}, 1),
    Case("an unknown enabled module", {"results": needs(), "enabled": ["other"]}, 1),
    Case("a module without a job", {"results": needs(), "enabled": [*ENABLED, "security"]}, 0),
    Case("no needs", {"results": ""}, 1, no_table),
    Case("needs that are not an object", {"results": "[]"}, 1, no_table),
    Case("enabled is not JSON", {"results": needs(), "enabled": "{"}, 1, no_table),
    Case("enabled is not a list", {"results": needs(), "enabled": "{}"}, 1, no_table),
    Case("the summary directory is missing", {"results": needs(), "GITHUB_STEP_SUMMARY": "/dev/null/summary.md"}, 1,
         lambda run: run.summary == "" and run.stderr.startswith("ci-kit gate: ") and "::" not in run.stdout),
    Case("there is no summary file", {"results": needs(), "GITHUB_STEP_SUMMARY": ""}, 1),
    Case("text that is not Unicode", {"results": needs(), "TEMPLATE_COMMITS": '{"core":"\\ud800"}'}, 1,
         lambda run: run.stdout == "" and run.summary == "" and "not valid Unicode" in run.stderr),
    Case("a commit that holds workflow commands", {
        "results": needs(), "TEMPLATE_COMMITS": {"core": "a\r::error::x", "java": "##[error]y"},
    }, 0, lambda run: ("::" not in [line.lstrip()[:2] for line in re.split(r"[\r\n]", run.stdout)]
                       and "##[" not in run.stdout and "##[error]y" in run.summary)),
    Case("an error that quotes its input", {"results": "##[error]x\r\n::error::y"}, 1,
         lambda run: "##[" not in run.stderr and len(run.stderr.splitlines()) == 1),
]


def holds(case: Case, script: str | None = None) -> bool:
    run = run_gate(script=script, **case.arguments)
    return run.code == case.code and case.check(run)


class GateStepTests(unittest.TestCase):
    def test_cases(self):
        for case in CASES:
            with self.subTest(case.name):
                run = run_gate(**case.arguments)
                self.assertEqual(run.code, case.code, run.stdout + run.stderr)
                self.assertTrue(case.check(run), run)

    def test_every_result_has_a_case(self):
        self.assertEqual(len(list(result_cases())), 16)
        self.assertEqual([case.name for case in result_cases() if case.code == 0], ["node skipped"])

    def test_a_failed_job_writes_this_table_and_annotation(self):
        run = run_gate(needs(java="failure"), jobs=FAILED_JAVA, TEMPLATE_COMMITS={"java": "f00d"})
        table = ("| module | template @ | ci-kit @ | result | category | failing step | code |\n"
                 "| --- | --- | --- | --- | --- | --- | --- |\n"
                 "| core | - | 0123456789ab | ok |  |  |  |\n"
                 "| java | f00d | 0123456789ab | fail | project | Run tests |  |\n")
        self.assertEqual(run, Run(1, table + "::error::java: fail (project, step 'Run tests')\n", "", table))

    def test_a_jobs_file_that_cannot_be_read_only_loses_the_step(self):
        without = run_gate(needs(java="failure"))
        self.assertEqual(without.code, 1)
        self.assertEqual(rows(without.summary)[1][4:6], ["unknown", ""])
        good = json.dumps(FAILED_JAVA).encode()
        for label, jobs in (
            ("an error page", b"<!DOCTYPE html><html>502</html>"), ("truncated", good[:-3]), ("empty", b""),
            ("a byte order mark", b"\xef\xbb\xbf" + good), ("not UTF-8", good.replace(b"Set", b"\xff")),
        ):
            with self.subTest(label):
                self.assertEqual(run_gate(needs(java="failure"), jobs=jobs), without)
        self.assertEqual(run_gate(needs(), jobs=b"<html>").code, 0)

    def test_output_that_cannot_be_written_fails(self):
        read, write = os.pipe()
        os.close(read)
        try:
            run = run_gate(needs(), stdout=write)
        finally:
            os.close(write)
        self.assertEqual(run.code, 1, run.stderr)


def table_modules_hold(names: list[str], jobs: list[str]) -> bool:
    """Whether a run with every name enabled and every job successful passes with the rows of the modules with a job."""
    run = run_gate({job: {"result": "success"} for job in jobs}, names)
    with_job = [name for name in names if name not in MODULES or MODULES[name].job]
    return run.code == 0 and [row[0] for row in rows(run.summary)] == with_job


class ModuleTableTests(unittest.TestCase):
    """The script has its own table of the jobs of the modules in tools/ci_kit/modules.py."""

    def test_the_script_knows_the_job_of_every_module(self):
        self.assertTrue(table_modules_hold(list(MODULES), gate_job()["needs"]))

    def test_the_check_notices_a_missing_job(self):
        names, jobs = list(MODULES), gate_job()["needs"]
        for job in {info.job for info in MODULES.values() if info.job}:
            with self.subTest(job=job):
                others = [other for other in jobs if other != job]
                self.assertFalse(table_modules_hold(names, others), "removed")
                self.assertFalse(table_modules_hold(names, [*others, f"{job}-renamed"]), "renamed")
        self.assertFalse(table_modules_hold([*names, "added"], jobs))


# One broken rule each: the text in the generated script and what replaces it.
BROKEN = {
    "the script starts as failed": ("process.exitCode = 1;", ""),
    "only a verdict of true passes": ("if (ok === true)", "if (ok !== 1)"),
    "an error is not a pass": ("var ok = false;", "var ok = true;"),
    "plan must succeed": ('if (planResult !== "success") {\n    ok2 = false;', 'if (planResult !== "success") {'),
    "an enabled job must succeed": ('if (result !== "success") ok2 = false;', ""),
    "a skipped enabled job fails": ('if (result !== "success") ok2 = false;',
                                    'if (result === "failure" || result === "cancelled") ok2 = false;'),
    "a job that is not enabled must not fail": ('result !== "success" && result !== "skipped"', 'result === "skipped"'),
    "a cancelled job that is not enabled fails": ('result !== "success" && result !== "skipped"',
                                                  'result === "failure"'),
    "a missing job is not a success": (': "skipped";\n}', ': "success";\n}'),
    "a job needs a result": ("if (missing.length) throw", "if (false) throw"),
    "an enabled module is named": ("if (!env.ENABLED && !rows.length) throw", "if (false) throw"),
    "an empty list of modules passes": ("!env.ENABLED &&", '(env.ENABLED || "[]") === "[]" &&'),
    "the codes of a failed plan are shown": ('planCodes.join(",")', '""'),
    "a cell has one line": ('.replaceAll("|", "\\\\|").replaceAll("\\n", " ")', '.replaceAll("|", "\\\\|")'),
    "an annotation has one line": ('.replaceAll("\\n", "%0A")', ""),
    "a property holds no colon": ('.replaceAll(":", "%3A")', ""),
    "a result is compared exactly": ('? entry.result : "skipped"', '? entry.result.toLowerCase() : "skipped"'),
    "plan codes are a list of text": ("if (!isStrings(planCodes)) throw", "if (false) throw"),
    "template commits are an object of text": ("if (!isFields(commits) || !isStrings(Object.values(commits)))",
                                               "if (false)"),
    "the job of core is core-checks": ('["core", "core-checks"]', '["core", "core"]'),
    "a module without a job is not gated": ("if (known === null) continue;", ""),
    "empty enabled counts as none": ('env.ENABLED || "[]"', 'env.ENABLED ?? "[]"'),
    "text must be Unicode": ('new RegExp("\\\\p{Surrogate}", "u")', "/(?!)/"),
    "the log holds no carriage return": ('.replaceAll("\\r", " ")', ""),
    "the log holds no old workflow command": ('.replaceAll("##[", "## [")', ""),
}


class BrokenRuleTests(unittest.TestCase):
    def test_a_case_fails_for_every_broken_rule(self):
        script = gate_step()["run"]
        for rule, (old, new) in BROKEN.items():
            with self.subTest(rule):
                self.assertEqual(script.count(old), 1, f"not in the script exactly once: {old}")
                broken = script.replace(old, new)
                self.assertFalse(all(holds(case, broken) for case in CASES), "no case noticed it")


if __name__ == "__main__":
    unittest.main()
