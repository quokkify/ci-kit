"""The four reusable release-flow workflows and their static validator."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
FIXTURES = ROOT / "tests/fixtures/release-flow-workflows"
CONTRACTS = ("release-branch", "release-guard", "release-tag", "release-back-merge")
VALIDATOR = "release_flow_workflow_errors"
CONSTANTS = {
    "RELEASE_FLOW_JOB_PERMISSIONS", "RELEASE_FLOW_TOKEN_PERMISSIONS",
    "RELEASE_FLOW_LOCKED_INSTALL_RUN", "RELEASE_FLOW_STEP_SHAPES", "RELEASE_FLOW_TOKEN_STEP", "RELEASE_FLOW_TOKEN_ACTION",
    "RELEASE_FLOW_FORBIDDEN_JOB_KEYS", "RELEASE_FLOW_ROOT_KEYS", "RELEASE_FLOW_RUNNER",
}
EXPECTED_ERRORS = {
    "release-branch/invalid-persist-credentials.yml": "persist-credentials: false",
    "release-branch/invalid-toolkit-ref.yml": "workflow_sha",
    "release-branch/invalid-top-permissions.yml": "top-level permissions",
    "release-branch/invalid-token-before-install.yml": "steps must be exactly",
    "release-branch/invalid-checkout-order.yml": "steps must be exactly",
    "release-branch/invalid-install-source.yml": "Install ci-kit must",
    "release-tag/invalid-unlocked-install.yml": "hash-locked release requirements",
    "release-tag/invalid-fleet-lock-install.yml": "hash-locked release requirements",
    "release-back-merge/invalid-unlocked-toolkit.yml": "hash-locked release requirements",
    "release-guard/invalid-unlocked-install.yml": "hash-locked release requirements",
    "release-branch/invalid-secret-optional.yml": "required: true",
    "release-branch/invalid-key-outside-token.yml": "only as private-key",
    "release-branch/invalid-inline-input.yml": "must not interpolate",
    "release-branch/invalid-token-scope.yml": "token permissions",
    "release-guard/invalid-app-secret.yml": "RELEASE_APP_PRIVATE_KEY",
    "release-guard/invalid-pull-request-target.yml": "pull_request_target",
    "release-guard/invalid-github-token.yml": "must hold no token",
    "release-tag/invalid-secrets-inherit.yml": "secrets: inherit",
    "release-tag/invalid-job-permissions.yml": "jobs and their permissions",
    "release-tag/invalid-extra-step.yml": "Set up caller tooling",
    "release-branch/invalid-step-action.yml": "must use actions/setup-python@",
    "release-branch/invalid-local-action.yml": "local action",
    "release-branch/invalid-step-keys.yml": "keys must be exactly",
    "release-tag/invalid-token-step-action.yml": "actions/create-github-app-token",
    "release-branch/invalid-job-env.yml": "job-level env",
    "release-branch/invalid-job-defaults.yml": "job-level defaults",
    "release-branch/invalid-job-container.yml": "job-level container",
    "release-branch/invalid-job-services.yml": "job-level services",
    "release-branch/invalid-root-env.yml": "root key env",
    "release-branch/invalid-root-defaults.yml": "root key defaults",
    "release-branch/invalid-runs-on.yml": "must run on ubuntu-latest",
}
ACTIONLINT_IGNORE = 'property "workflow_(repository|sha)" is not defined'


def load_validator():
    # Extract the pure policy function without importing the executable
    # validator, which would launch all template probes and test suites.
    tree = ast.parse((ROOT / "scripts/validate.py").read_text())
    nodes = [
        node
        for node in tree.body
        if (isinstance(node, ast.FunctionDef) and node.name == VALIDATOR)
        or (isinstance(node, ast.Assign) and {getattr(t, "id", None) for t in node.targets} & CONSTANTS)
    ]
    namespace = {"ROOT": ROOT, "Path": Path, "re": re, "yaml": yaml}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "validate.py", "exec"), namespace)
    return namespace[VALIDATOR]


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    return workflow.get("on", workflow.get(True))


class ReleaseFlowWorkflowValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.errors = staticmethod(load_validator())

    def test_real_workflows_pass(self) -> None:
        for contract in CONTRACTS:
            with self.subTest(contract=contract):
                self.assertEqual(self.errors(WORKFLOWS / f"{contract}.yml", contract), [])

    def test_every_invalid_fixture_fails(self) -> None:
        fixtures = sorted(FIXTURES.glob("*/invalid-*.yml"))
        self.assertEqual({str(path.relative_to(FIXTURES)) for path in fixtures}, set(EXPECTED_ERRORS))
        for fixture in fixtures:
            with self.subTest(fixture=fixture.name):
                self.assertTrue(self.errors(fixture, fixture.parent.name))

    def test_each_breach_names_its_rule(self) -> None:
        for name, expected in EXPECTED_ERRORS.items():
            fixture = FIXTURES / name
            with self.subTest(fixture=name):
                errors = self.errors(fixture, fixture.parent.name)
                self.assertTrue(errors)
                self.assertTrue(all(expected in error for error in errors), errors)
                self.assertTrue(all(error.startswith(str(fixture.relative_to(ROOT))) for error in errors), errors)


class ReleaseFlowWorkflowShapeTests(unittest.TestCase):
    def test_workflows_pass_actionlint(self) -> None:
        actionlint = shutil.which("actionlint")
        self.assertIsNotNone(actionlint, "actionlint must be on PATH")
        paths = [str(WORKFLOWS / f"{contract}.yml") for contract in CONTRACTS]
        result = subprocess.run(
            [actionlint, "-ignore", ACTIONLINT_IGNORE, *paths], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_back_merge_job_ends_inside_the_app_token_life(self) -> None:
        workflow = load(WORKFLOWS / "release-back-merge.yml")
        self.assertEqual(workflow["jobs"]["back-merge"]["timeout-minutes"], 60)
        self.assertEqual(triggers(workflow)["workflow_call"]["inputs"]["timeout-minutes"]["default"], 45)

    def test_outputs_map_to_step_outputs(self) -> None:
        for contract in CONTRACTS:
            workflow = load(WORKFLOWS / f"{contract}.yml")
            outputs = (triggers(workflow)["workflow_call"] or {}).get("outputs") or {}
            (job_id, job), = workflow["jobs"].items()
            for key, spec in outputs.items():
                with self.subTest(contract=contract, output=key):
                    self.assertEqual(spec["value"], f"${{{{ jobs.{job_id}.outputs.{key} }}}}")
                    self.assertEqual(job["outputs"][key], f"${{{{ steps.release.outputs.{key} }}}}")
            with self.subTest(contract=contract):
                self.assertEqual(set(job.get("outputs") or {}), set(outputs))


if __name__ == "__main__":
    unittest.main()
