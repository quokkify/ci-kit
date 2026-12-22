"""Run the step "Evaluate gate" of validate.yml with the Python command and with the installed CLI."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REF = "0123456789abcdef0123456789abcdef01234567"


def needs(**results):
    names = ("plan", "core-checks", "java", "python", "node", "docker")
    return {name: {"result": results.get(name.replace("-", "_"), "skipped"), "outputs": {}} for name in names}


JOBS = [{"name": "ci / java (App) / test (core)", "conclusion": "failure", "steps": [
    {"name": "Set up Java", "conclusion": "success", "number": 3},
    {"name": "Gradle module test with bounded recovery", "conclusion": "failure", "number": 7},
]}]
OUTPUTS = {"ENABLED": '["core","java"]', "PLAN_CODES": "[]", "TEMPLATE_COMMITS": '{"core":"c0ffee","java":"f00d"}'}
CASES = {
    "all jobs green": (OUTPUTS, needs(plan="success", core_checks="success", java="success"), []),
    "a failed Java test": (OUTPUTS, needs(plan="success", core_checks="success", java="failure"), JOBS),
    "a failed plan": ({name: "" for name in OUTPUTS}, needs(plan="failure"), []),
    "a cancelled job": (OUTPUTS, needs(plan="success", core_checks="success", java="cancelled"),
                        [{**JOBS[0], "conclusion": "cancelled", "steps": []}]),
    "no jobs.json": (OUTPUTS, needs(plan="success", core_checks="success", java="failure"), None),
}


def step_script():
    workflow = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text(encoding="utf-8"))
    return next(step["run"] for step in workflow["jobs"]["gate"]["steps"] if step.get("name") == "Evaluate gate")


def evaluate(script, path, outputs, results, jobs):
    with tempfile.TemporaryDirectory() as directory:
        summary = Path(directory) / "summary.md"
        summary.touch()
        if jobs is not None:
            (Path(directory) / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
        env = {**outputs, "PATH": path, "PYTHONPATH": str(ROOT / "tools"), "NEEDS": json.dumps(results, indent=2),
               "TOOLKIT_REF": REF, "GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)}
        result = subprocess.run(["bash", "-e", "-c", script], cwd=directory, env=env, capture_output=True, timeout=30)
        return {"exit code": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
                "summary": summary.read_bytes()}


def main():
    script = step_script()
    with tempfile.TemporaryDirectory() as directory:
        if not shutil.which("ci-kit"):
            print("::warning title=Gate shadow::No ci-kit command on PATH.")
            return
        shim = Path(directory) / "ci-kit"
        shim.write_text(f'#!/bin/sh\nexec {shlex.join([sys.executable, "-m", "ci_kit.cli"])} "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        differences = 0
        for name, case in CASES.items():
            reference = evaluate(script, directory + os.pathsep + os.environ["PATH"], *case)
            candidate = evaluate(script, os.environ["PATH"], *case)
            # The output is not echoed: its ::error lines would become annotations of this job.
            differ = [part for part in reference if reference[part] != candidate[part]]
            if differ or not reference["summary"]:
                differences += 1
                print(f"::warning title=Gate shadow::{name}: {', '.join(differ) or 'the reference wrote no table'}")
    if not differences:
        print(f"Gate shadow matched {len(CASES)} cases of the workflow step.")


if __name__ == "__main__":
    main()
