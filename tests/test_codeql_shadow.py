"""Replay the CodeQL experiment using the original planner outputs."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.cli import main
from ci_kit.plan import discover
from codeql_reference import select_languages
from module_test_support import ROOT, git, mkdtemp, modules_repo
from test_codeql_module import DECLARED, pull_request_repo, run_step

SHADOW = ROOT / "scripts/codeql-shadow.mts"


def snapshot(repo):
    """Project legacy outputs into the v1 shape without depending on the export PR."""
    output = mkdtemp("shadow-plan-") / "out"
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        status = main(["plan", "--repo", str(repo), "--no-drift", "--github-output", str(output)])
    fields = {key: json.loads(value) for key, value in
              (line.split("=", 1) for line in output.read_text().splitlines())}
    if status != int(bool(fields["codes"])):
        raise AssertionError("plan status disagrees with findings")
    return {
        "schema_version": 1,
        "modules": fields["modules"],
        "discovered_modules": sorted(set().union(*discover(repo))),
        "matrices": {name: fields[name] for name in ("java", "python", "node", "docker")},
        "codes": fields["codes"],
        "codeql": fields["codeql"],
    }


def node(request):
    return subprocess.run(
        ["node", str(SHADOW)], input=json.dumps(request), capture_output=True,
        text=True, timeout=15, cwd=mkdtemp("shadow-"), env={"PATH": os.environ["PATH"]},
    )


class CodeQLShadowTests(unittest.TestCase):
    def test_workflow_python_and_typescript_agree(self):
        base = snapshot(modules_repo({name: [component] for name, component in DECLARED.items()}))
        for files, absent, expected in (
            ({"web.ts": "", "Main.java": ""}, ["python"], ["actions", "javascript-typescript", "java-kotlin"]),
            ({"bin/job": "#!/usr/bin/env python3\n"}, ["javascript-typescript", "java-kotlin"], ["actions", "python"]),
            ({"docs.md": ""}, base["codeql"][1:], ["actions"]),
        ):
            repo, _ = pull_request_repo(list(DECLARED), {}, [], files)
            self.compare(repo, [], snapshot(repo), True, base, absent, expected)
        # The base-only language check inspects the Git index even when
        # the remaining Java declaration has validation findings.
        repo, _ = pull_request_repo(list(DECLARED), {}, ["java"], {})
        (repo / ".ci/modules/java.yml").write_text("schema_version: 1\ncomponents: [{id: bad}]\n")
        git(repo, "add", ".ci/modules/java.yml")
        head = snapshot(repo)
        self.assertIn("CIK-CORE-004", head["codes"])
        self.compare(repo, [], head, False, None, [], ["actions", "java-kotlin"])
        self.compare(repo, [], head, True, base, ["python", "javascript-typescript"], ["actions", "java-kotlin"])
        self.compare(repo, ["ruby", "actions"], None, True, None, [], ["ruby", "actions"])

    def compare(self, repo, override, head, required, base, absent, expected):
        decision, outputs = run_step("languages", {
            "OVERRIDE": json.dumps(override), "PLAN_NEEDED": "false" if override else "true",
            "PLANNED": json.dumps(head["codeql"]) if head else "",
            "BASE_NEEDED": "true" if required else "false",
            "BASE_PLANNED": json.dumps(base["codeql"]) if base else "",
        }, workspace=repo)
        self.assertEqual(decision.returncode, 0, decision.stderr)
        self.assertEqual(json.loads(outputs["languages"]), expected)
        request = dict(override=override, head=head, base_required=required, base=base, absent=absent)
        self.assertEqual(select_languages(**request), expected)
        candidate = node(request)
        self.assertEqual(candidate.returncode, 0, candidate.stderr)
        self.assertEqual(json.loads(candidate.stdout), expected)

    def test_missing_base_matches_workflow_rejection(self):
        plan = snapshot(modules_repo({}))
        decision, outputs = run_step("languages", {
            "OVERRIDE": "[]", "PLAN_NEEDED": "true", "PLANNED": json.dumps(plan["codeql"]),
            "BASE_NEEDED": "true", "BASE_PLANNED": "",
        })
        self.assertNotEqual(decision.returncode, 0)
        self.assertNotIn("languages", outputs)
        request = dict(override=[], head=plan, base_required=True, base=None, absent=[])
        with self.assertRaises(ValueError):
            select_languages(**request)
        self.assertEqual(node(request).returncode, 2)

    def test_invalid_inputs_cannot_silently_drop_a_language(self):
        plan = snapshot(modules_repo({"python": [DECLARED["python"]]}))
        valid = dict(override=[], head=plan, base_required=True, base=plan, absent=[])
        for change in (
            {"head": None}, {"base": None}, {"base_required": None}, {"override": "python"},
            {"head": {**plan, "schema_version": 2}}, {"base": {**plan, "codeql": []}},
            {"head": {**plan, "codeql": ["actions"]}}, {"absent": ["actions"]},
        ):
            with self.subTest(change=change):
                request = {**valid, **change}
                with self.assertRaises(ValueError):
                    select_languages(**request)
                candidate = node(request)
                self.assertEqual(candidate.returncode, 2)
                self.assertEqual(candidate.stdout, "")
