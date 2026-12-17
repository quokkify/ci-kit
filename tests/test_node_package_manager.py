import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parent))

from node_package_manager_shadow import CASES, ROOT, materialize


def run_cli(case_dir, *extra):
    return subprocess.run(
        [sys.executable, "-m", "ci_kit.cli", "node-package-manager", "--repo", case_dir, *extra],
        cwd=ROOT / "tools", capture_output=True, text=True, timeout=20,
    )


class NodePackageManagerTests(TestCase):
    def test_preview_matches_expected_answers(self):
        expected = [
            {"name": "pnpm", "classic": False, "version": "9.1.2", "strategy": "pnpm install --frozen-lockfile"},
            {"name": "yarn", "classic": False, "version": "4.5.0", "strategy": "yarn install --immutable"},
            {"name": "yarn", "classic": True, "version": "1.22.22", "strategy": "yarn install --frozen-lockfile"},
            {"name": "npm", "classic": False, "version": None, "strategy": "npm ci"},
            {"name": "npm", "classic": False, "version": None, "strategy": "npm ci"},
            {"name": "npm", "classic": False, "version": None, "strategy": "npm install"},
            {"name": "npm", "classic": False, "version": None, "strategy": "npm install"},
            {"name": "pnpm", "classic": False, "version": "9.1.2", "strategy": "pnpm install --frozen-lockfile"},
            {"name": "yarn", "classic": False, "version": "4.5.0", "strategy": "yarn install --immutable"},
            {"name": "pnpm", "classic": False, "version": "10.0.0", "strategy": "pnpm install --frozen-lockfile"},
            {"name": "yarn", "classic": True, "version": "1.22.22", "strategy": "yarn install --frozen-lockfile"},
        ]
        ok_cases = [c for c in CASES[:11]]
        for case, want in zip(ok_cases, expected, strict=True):
            with self.subTest(case=case.name), tempfile.TemporaryDirectory() as directory:
                materialize(Path(directory), case)
                extra = []
                for flag in ("package-manager", "install-command", "corepack-version"):
                    key = flag.replace("-", "_")
                    if key in case.inputs:
                        extra += [f"--{flag}", case.inputs[key]]
                result = run_cli(directory, *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                answer = json.loads(result.stdout)
                for key, value in want.items():
                    self.assertEqual(answer[key], value, (case.name, key))
                self.assertIn("cache-path", answer)

    def test_failures_match_workflow_messages(self):
        cases = {
            "pnpm missing pin": (1, "pnpm projects must pin packageManager in package.json"),
            "yarn berry missing pin": (1, "yarn projects must pin packageManager in package.json"),
        }
        by_name = {case.name: case for case in CASES}
        for name, (code, message) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as directory:
                materialize(Path(directory), by_name[name])
                result = run_cli(directory)
                self.assertEqual(result.returncode, code, result.stdout)
                self.assertEqual(result.stderr.strip(), message)

    def test_input_validation_escapes_and_exits_two(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "package.json").touch()
            result = run_cli(directory, "--package-manager", "pnp\nrm -rf /")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stderr.strip(), "Unsupported package-manager: pnp%0Arm -rf /")
            result = run_cli(directory, "--cache-dependencies", "maybe")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(
                result.stderr.strip(), "cache-dependencies must be 'true' or 'false': maybe"
            )

    def test_sabotaged_candidate_prints_exactly_one_warning(self):
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory) / "ci-kit"
            stub.write_text("#!/bin/sh\necho '{\"name\":\"npm\",\"classic\":false,\"version\":null,\"strategy\":\"sabotaged\"}'\n")
            stub.chmod(0o755)
            result = subprocess.run(
                [sys.executable, str(ROOT / "tests/node_package_manager_shadow.py")],
                env={"PATH": str(directory) + os.pathsep + os.environ["PATH"]},
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                result.stdout,
                "::warning title=Node package manager shadow::Comparison failed on pnpm lock.\n",
            )