import io
import json
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import node_package_manager_shadow as shadow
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
            {"name": "yarn", "classic": True, "version": "4.5.0", "strategy": "yarn install --frozen-lockfile"},
        ]
        ok_cases = [c for c in CASES[:11]]
        for case, want in zip(ok_cases, expected, strict=True):
            with self.subTest(case=case.name), tempfile.TemporaryDirectory() as directory:
                materialize(Path(directory), case)
                extra = [f"--{key}={value}" for key, value in case.inputs.items()]
                result = run_cli(directory, *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                answer = json.loads(result.stdout)
                for key, value in want.items():
                    self.assertEqual(answer[key], value, (case.name, key))
                self.assertIn("cache-path", answer)

    def test_failures_match_workflow_messages(self):
        cases = {
            **{name: (2, "corepack-version must be an exact version") for name in
               ("invalid ASCII version", "invalid fullwidth version", "hash order", "pin order")},
            "yarn.lock:classic manifest 0": (1, "Invalid package.json in package.json"),
            "yarn.lock:classic manifest 3": (1, "Invalid package manager specification in package.json; expected a string"),
            "pnpm-lock.yaml pin latest": (1, "Invalid package manager specification in package.json (pnpm@latest); expected a semver version"),
            "pnpm missing pin": (1, "pnpm projects must pin packageManager in package.json"),
            "yarn berry missing pin": (1, "yarn projects must pin packageManager in package.json"),
        }
        by_name = {case.name: case for case in CASES}
        for name, (code, message) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as directory:
                materialize(Path(directory), by_name[name])
                result = run_cli(directory, *(f"--{k}={v}" for k, v in by_name[name].inputs.items()))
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

    def test_overrides_and_skipped_steps(self):
        cases = {
            "override npm on pnpm repo": ("npm", None, "npm install"),
            "classic old pin": ("yarn", "1.22.19", "yarn install --frozen-lockfile"),
            "classic Latin-1": ("yarn", "1.22.22", "yarn install --frozen-lockfile"),
            "custom install command": ("npm", None, "custom"),
            "skip both": (None, None, None),
            "yarn classic install disabled": ("yarn", "1.22.22", None),
            "trailing 10": ("pnpm", "9.1.2", "pnpm install --frozen-lockfile"),
        }
        by_name = {case.name: case for case in CASES}
        for name, want in cases.items():
            case = by_name[name]
            with self.subTest(case=name), tempfile.TemporaryDirectory() as directory:
                materialize(Path(directory), case)
                result = run_cli(directory, *(f"--{k}={v}" for k, v in case.inputs.items()))
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
                self.assertEqual((data["name"], data["version"], data["strategy"]), want)

    def test_nested_projects_and_engines(self):
        cases = {
            "ancestor Yarn": (0, "1.22.19"),
            "no local manifest": (0, "1.22.19"),
            "ancestor pnpm": (1, 'has a "packageManager" field'),
            "invalid ancestor": (1, "Invalid package.json in package.json"),
            "local Berry": (0, "4.5.0"),
            "local pnpm": (0, "9.1.2"),
            "classic foreign engine": (1, 'has a "devEngines.packageManager" field'),
            "classic exact engine": (0, "1.22.19"),
            "conflicting manager": (1, 'field set to "yarn"'),
            "conflicting range": (1, 'for "pnpm" of "^8.0.0"'),
            "matching range": (0, "9.1.2"),
            "warning only": (0, "1.22.22"),
            "leading v": (0, "9.1.2"),
        }
        by_name = {case.name: case for case in CASES}
        for name, (code, expected) in cases.items():
            case = by_name[name]
            with self.subTest(case=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                materialize(root, case)
                result = run_cli(root / case.inputs.get("working-directory", "."))
                self.assertEqual(result.returncode, code, result.stderr)
                if code:
                    self.assertTrue(result.stderr.rstrip().endswith(expected), result.stderr)
                else:
                    self.assertEqual(json.loads(result.stdout)["version"], expected)

    def test_classic_yarn_range_needs_registry(self):
        for constraint in ("^4", ">=1.22.0 <1.22.20", "^1.22.0"):
            with self.subTest(constraint=constraint), tempfile.TemporaryDirectory() as directory:
                rule = {"name": "yarn", "version": constraint}
                Path(directory, "package.json").write_text(json.dumps({"devEngines": {"packageManager": rule}}))
                Path(directory, "yarn.lock").write_bytes(shadow.YARN_V1)
                result = run_cli(directory)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {
                    "name": "yarn", "classic": True, "version": None,
                    "strategy": "yarn install --frozen-lockfile", "cache-path": None,
                })

    def test_dev_engine_ranges(self):
        for constraint, code in (
            ("~=9.1", 0), ("^v=9", 0), ("~=8", 1), ("=9", 0), (">=v9.0.0", 0),
            (">==9.0.0", 1), ("^ =9", 0), ("<=9.1.2 >=v9", 0),
            ("~  v = 9", 1), ("< = 9.1.2", 1), ("> =9", 0), ("~> v9", 0), ("<v=9.2", 0),
            ("^vv9", 0), ("^==9", 0), (">= v9.0.0", 0), ("^9 <v=9.2", 0), ("> =9.1.1", 0),
            ("^v=8 || ~= 9", 0), ("=v=9.1.2", 1), ("v=v9.1.2", 1),
            (">=  9", 0), ("<= 9.1.2", 0), ("~ 9", 0), ("^ v9", 0),
            ("9 - 10", 0), ("9.x || >= 10", 0), (">=\t9", 0), ("^\tv9", 0),
            ("~>\t9.1", 0), ("^= 9", 0), ("~= 9.1", 0), ("~> 9.1", 0),
            (">= =9", 0), ("< =9.2", 0), ("=  9.1.2", 0), ("9.1.2 -  9.2.0", 0),
            ("^ 8 || ~ 9", 0), ("> = 9.1.1", 1), ("<\t=\t9.2", 1), ("~ v=9", 0),
            ("^  =  9", 0), ("9.x.1", 1), ("X.1", 1), ("9.*.x", 0), ("^9.x.1", 0), ("~9.x.1", 0),
            ("^=9", 0), ("^=8", 1), ("^9", 0), ("^8", 1), ("~9.1", 0), ("~9.0", 1), ("9.x", 0),
            ("8 - 9", 0), (">=9.0 <9.1", 1), ("^8 || >=9.1.2", 0), ("latest", 1),
        ):
            with self.subTest(constraint=constraint), tempfile.TemporaryDirectory() as directory:
                rule = {"name": "pnpm", "version": constraint}
                manifest = {"packageManager": "pnpm@9.1.2", "devEngines": {"packageManager": rule}}
                Path(directory, "package.json").write_text(json.dumps(manifest))
                result = run_cli(directory, "--package-manager=pnpm")
                self.assertEqual(result.returncode, code, result.stderr)
                if code:
                    if constraint in (
                        "latest", ">==9.0.0", "~  v = 9", "< = 9.1.2", "=v=9.1.2", "v=v9.1.2",
                        "> = 9.1.1", "<\t=\t9.2", "9.x.1", "X.1",
                    ):
                        self.assertIn("is not a valid semver range", result.stderr)
                    else:
                        self.assertIn("does not match", result.stderr)

    def test_download_classification_rejects_unrelated_errors(self):
        case = next(case for case in CASES if case.name == "missing release")
        row = dict(code=1, error="Error: Invalid package manager specification")
        result = subprocess.CompletedProcess([], 0, "{}", "")
        self.assertFalse(shadow.download_matches(case, row, result, {"registry": "http://localhost"}))

    def test_sabotaged_candidate_prints_exactly_one_warning(self):
        row = dict(code=0, outputs=dict(name="npm", classic="false"), commands=["npm install"])
        batch = dict(rows=[row, row], catalog={"releases": {"pnpm/9.1.2": {"sha512": "aa"}}})
        output = dict(name="npm", classic=False, version=None, strategy="npm install --extra")
        bad = subprocess.CompletedProcess([], 0, json.dumps(output), "")
        with patch.object(shadow, "reference", return_value=batch), patch.object(shadow, "candidate", return_value=bad):
            with redirect_stdout(io.StringIO()) as stream:
                shadow.main([CASES[6]])
        self.assertEqual(stream.getvalue(), shadow.WARNING.format(case="npm empty directory (workflow)") + "\n")
