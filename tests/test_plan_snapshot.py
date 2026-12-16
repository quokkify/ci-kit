"""Contract checks and side-by-side replay of the unmodified CodeQL workflow."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import jsonschema

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.cli import main
from ci_kit.codeql import select_languages
from module_test_support import ROOT, git, mkdtemp, modules_repo
from test_codeql_module import DECLARED, pull_request_repo, run_step

SCHEMA = json.loads((ROOT / "tools/ci_kit/schemas/plan.v1.json").read_text())
SHADOW = ROOT / "scripts/codeql-shadow.mts"


def invoke(repo, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(["plan", "--repo", str(repo), "--no-drift", *map(str, args)])
    return code, out.getvalue(), err.getvalue()


def snapshot(repo):
    path = mkdtemp("snapshot-") / "plan.json"
    code, _, _ = invoke(repo, "--snapshot", path)
    data = json.loads(path.read_text())
    jsonschema.Draft202012Validator(SCHEMA).validate(data)
    if code != int(bool(data["codes"])):
        raise AssertionError("snapshot codes disagree with plan status")
    return data


def node(request):
    return subprocess.run(
        ["node", str(SHADOW)], input=json.dumps(request), capture_output=True,
        text=True, timeout=15, cwd=mkdtemp("shadow-"), env={"PATH": os.environ["PATH"]},
    )


class SnapshotTests(unittest.TestCase):
    def test_existing_outputs_are_byte_identical_even_with_findings(self):
        for broken in (False, True):
            repo = modules_repo({"node": [DECLARED["node"]], "java": [DECLARED["java"]]})
            if broken:
                (repo / ".ci/modules/java.yml").write_text("[")
            folder = mkdtemp("outputs-")
            old, new, target = folder / "old", folder / "new", folder / "plan"
            before = invoke(repo, "--github-output", old)
            after = invoke(repo, "--github-output", new, "--snapshot", target)
            self.assertEqual(before, after)
            self.assertEqual(before[0], int(broken))
            self.assertEqual(old.read_bytes(), new.read_bytes())
            self.assertEqual(target.stat().st_mode & 0o077, 0)
            fields = dict(line.split("=", 1) for line in new.read_text().splitlines())
            self.assertEqual(list(fields), ["modules", "java", "python", "node", "docker", "codeql", "codes", "commits"])
            data = json.loads(target.read_text())
            for key in ("codeql", "codes", "modules"):
                self.assertEqual(data[key], json.loads(fields[key]))
            self.assertEqual(data["matrices"], {
                name: json.loads(fields[name]) for name in ("java", "python", "node", "docker")
            })
            self.assertEqual(invoke(repo), invoke(repo, "--snapshot", folder / "second"))
            self.assertEqual(target.read_bytes(), (folder / "second").read_bytes())
            plan = snapshot(repo)
            self.assertEqual(plan["codeql"], ["actions", "javascript-typescript", "java-kotlin"])
            self.assertEqual("java" in plan["modules"], not broken)
            self.assertIn("java", plan["discovered_modules"])
            self.assertEqual(plan["matrices"]["node"][0]["id"], "web-node")
            self.assertEqual(plan["codes"], ["CIK-CORE-004"] if broken else [])
            self.assertNotIn(str(repo), target.read_text())

    def test_snapshot_failure_is_explicit_and_never_replaces_an_existing_file(self):
        repo = modules_repo({})
        target = mkdtemp("existing-") / "plan"
        target.write_text("previous")
        self.assertEqual(invoke(repo, "--snapshot", target)[0], 2)
        self.assertEqual(target.read_text(), "previous")
        other = target.parent / "collision"
        self.assertEqual(invoke(repo, "--snapshot", other, "--github-output", other)[0], 2)
        self.assertFalse(other.exists())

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
