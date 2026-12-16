"""The plan snapshot is additive, including when planning reports findings."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import jsonschema

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.cli import main
from module_test_support import ROOT, git, mkdtemp, modules_repo

SCHEMA = json.loads((ROOT / "tools/ci_kit/schemas/plan.v1.json").read_text())
DECLARED = {
    "node": {"id": "web-node", "name": "Web Node", "path": "web"},
    "java": {"id": "api-java", "name": "Api Java", "path": "api", "java_version": "21"},
}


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

    def test_hard_link_created_after_exclusive_open_is_rejected_before_writing(self):
        repo = modules_repo({})
        folder = mkdtemp("linked-")
        target, output = folder / "snapshot", folder / "output"
        real_open = os.open

        def link_after_open(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            if path == target and flags & os.O_EXCL:
                os.link(target, output)
            return fd

        with patch("ci_kit.cli.os.open", side_effect=link_after_open):
            code, _, error = invoke(repo, "--snapshot", target, "--github-output", output)
        self.assertEqual(code, 2)
        self.assertIn("must be separate files", error)
        self.assertTrue(target.samefile(output))
        self.assertEqual(output.read_bytes(), b"")

    def test_case_variants_follow_the_destination_filesystem(self):
        repo = modules_repo({})
        folder = mkdtemp("case-")
        (folder / "Probe").touch()
        target, output = folder / "Plan.out", folder / "plan.out"
        code, _, error = invoke(repo, "--snapshot", target, "--github-output", output)
        if (folder / "probe").exists():
            self.assertEqual(code, 2)
            self.assertIn("must be separate files", error)
            if output.exists():
                self.assertEqual(output.read_bytes(), b"")
        else:
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(target.read_text())["schema_version"], 1)
            self.assertTrue(output.read_text().startswith("modules="))
