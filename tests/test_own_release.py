from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.config import load_config
from module_test_support import render_tree, shared_template_repo

TEMPLATE_CONFIG = ROOT / "modules/release/template/.github/release-please/config.json.jinja"
OWN_RELEASE_PLEASE_READERS = ('ROOT / ".github/release-please', "ROOT / '.github/release-please")

spec = importlib.util.spec_from_file_location("migrate_release_flow", ROOT / "scripts/migrate_release_flow.py")
assert spec and spec.loader
migrate_release_flow = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = migrate_release_flow
spec.loader.exec_module(migrate_release_flow)

OWN_RELEASE = ROOT / ".github/workflows/release.yml"
FIXTURES = ROOT / "tests/fixtures/release-workflows"
FIXTURE_NAMES = {
    "invalid-extra-trigger.yml",
    "invalid-trigger.yml",
    "invalid-permissions.yml",
    "invalid-concurrency.yml",
    "invalid-job-set.yml",
    "invalid-gate-bypass.yml",
    "invalid-gate-shape.yml",
    "invalid-call-shape.yml",
    "invalid-secret-target.yml",
    "invalid-fleet-follow-up.yml",
    "invalid-secret-inherit.yml",
}
LOCAL_ENGINE_JOBS = ("create-release-branch", "refresh-release-branch", "release-guard", "back-merge")
RANKS = {"none": 0, "read": 1, "write": 2}
GATE_RUN = (
    'python scripts/verify_ci_gate.py --repository "$RELEASE_REPOSITORY" --sha "$RELEASE_SHA" '
    "--release-merge --timeout 1800"
)

PHASE_RELEASE_TYPES = ("feat", "fix", "deps", "perf", "refactor", "revert", "chore")


class OwnDeclarationTests(unittest.TestCase):
    def test_declaration_is_the_default_branch_render(self) -> None:
        rendered = render_tree(
            shared_template_repo(),
            None,
            {"module": "release", "toolkit_version": "v99.0.0", "release_flow": "branch"},
        )
        self.assertEqual(rendered[".ci/modules/release.yml"], (ROOT / ".ci/modules/release.yml").read_bytes())

    def test_declaration_holds_the_phase_values(self) -> None:
        config = load_config(ROOT)
        self.assertEqual(config.flow, "branch")
        self.assertIs(config.bump_minor_pre_major, True)
        self.assertEqual(config.release_types, PHASE_RELEASE_TYPES)
        self.assertEqual(config.version_files, ())
        self.assertIsNone(config.publish_workflow)

    def test_declaration_keeps_todays_release_please_behaviour(self) -> None:
        answers = migrate_release_flow.derive_release_answers(json.loads(TEMPLATE_CONFIG.read_text()), False)
        self.assertEqual(tuple(answers["release_types"]), load_config(ROOT).release_types)
        self.assertIs(answers["release_bump_minor_pre_major"], True)

    def test_nothing_reads_ci_kit_own_release_please_files(self) -> None:
        readers = [
            path.relative_to(ROOT).as_posix()
            for directory in ("scripts", "tests")
            for pattern in ("*.py", "*.cjs")
            for path in sorted((ROOT / directory).rglob(pattern))
            if path != Path(__file__).resolve()
            and any(spelling in path.read_text(encoding="utf-8") for spelling in OWN_RELEASE_PLEASE_READERS)
        ]
        self.assertEqual(readers, [])


def load_workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    return workflow.get("on", workflow.get(True))


def localised(value: object) -> object:
    return json.loads(
        json.dumps(value).replace("quokkify/ci-kit/.github/workflows/", "./.github/workflows/").replace("@v99.0.0", "")
    )


class OwnReleaseWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tree = render_tree(
            shared_template_repo(),
            None,
            {"module": "release", "toolkit_version": "v99.0.0", "release_flow": "branch"},
        )
        cls.template = yaml.safe_load(tree[".github/workflows/release.yml"])
        cls.own = load_workflow(OWN_RELEASE)

    def test_own_release_mirrors_the_branch_template(self) -> None:
        for key in ("name", "concurrency"):
            self.assertEqual(self.own[key], self.template[key])
        self.assertEqual(triggers(self.own), triggers(self.template))
        self.assertEqual(self.template["permissions"], {"contents": "read"})
        self.assertEqual(self.own["permissions"], {"actions": "read", "contents": "read"})
        for name in LOCAL_ENGINE_JOBS:
            with self.subTest(job=name):
                self.assertEqual(self.own["jobs"][name], localised(self.template["jobs"][name]))
        expected_tag = dict(localised(self.template["jobs"]["tag-release"]))
        del expected_tag["if"]
        expected_tag["needs"] = "verify-release"
        self.assertEqual(self.own["jobs"]["tag-release"], expected_tag)

    def test_consumer_example_is_the_branch_template_render(self) -> None:
        def pinned(value: object) -> object:
            return json.loads(re.sub(r"@(?:[0-9a-f]{40}|v99\.0\.0)\b", "@PIN", json.dumps(value)))

        raw = (ROOT / "examples/release-branch.yml").read_text(encoding="utf-8")
        example = yaml.safe_load(raw)
        self.assertEqual(pinned(example), pinned(self.template))
        pins = re.findall(r"uses: quokkify/ci-kit/\.github/workflows/\S+@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)$", raw, re.M)
        self.assertEqual(len(pins), raw.count("uses: quokkify/ci-kit/"))
        self.assertEqual(len(set(pins)), 1)

    def test_own_release_grants_what_each_local_job_requests(self) -> None:
        called = 0
        for name, job in self.own["jobs"].items():
            uses = str(job.get("uses", ""))
            if not uses.startswith("./.github/workflows/"):
                continue
            called += 1
            workflow = load_workflow(ROOT / uses.removeprefix("./"))
            granted = job.get("permissions", {})
            for inner_name, inner in workflow["jobs"].items():
                for scope, level in (inner.get("permissions") or workflow.get("permissions") or {}).items():
                    with self.subTest(job=name, called_job=inner_name, scope=scope):
                        self.assertLessEqual(RANKS[level], RANKS[granted.get(scope, "none")])
        self.assertEqual(called, 6)

    def test_followers_run_only_after_a_release(self) -> None:
        jobs = self.own["jobs"]
        released = "needs.tag-release.outputs.released == 'true'"
        self.assertEqual(jobs["fleet-update"]["if"], released)
        self.assertEqual(jobs["back-merge"]["if"], released)
        self.assertEqual(jobs["back-merge"]["needs"], "tag-release")
        self.assertEqual(jobs["fleet-update"]["needs"], ["tag-release"])

    def test_gate_waits_on_the_release_merge(self) -> None:
        gate = self.own["jobs"]["verify-release"]
        self.assertEqual(
            gate,
            {
                "name": "Verify CI for the release merge",
                "if": "github.event_name == 'push' && github.ref == 'refs/heads/main'",
                "runs-on": "ubuntu-latest",
                "timeout-minutes": 35,
                "permissions": {"actions": "read", "contents": "read", "pull-requests": "read"},
                "steps": [
                    {
                        "uses": gate["steps"][0]["uses"],
                        "with": {"ref": "${{ github.sha }}", "persist-credentials": False},
                    },
                    {
                        "name": "Wait for validation and CodeQL on the release merge",
                        "env": {
                            "GH_TOKEN": "${{ github.token }}",
                            "RELEASE_REPOSITORY": "${{ github.repository }}",
                            "RELEASE_SHA": "${{ github.sha }}",
                        },
                        "run": GATE_RUN,
                    },
                ],
            },
        )
        self.assertRegex(gate["steps"][0]["uses"], r"^actions/checkout@[0-9a-f]{40}$")

    def test_ci_runs_on_dev_and_main(self) -> None:
        for name in ("validate-toolkit.yml", "codeql.yml"):
            with self.subTest(workflow=name):
                push = triggers(load_workflow(ROOT / ".github/workflows" / name))["push"]
                self.assertEqual(push, {"branches": ["dev", "main"]})

    def test_every_contract_rule_has_its_fixture(self) -> None:
        self.assertEqual({path.name for path in FIXTURES.glob("invalid-*.yml")}, FIXTURE_NAMES)


if __name__ == "__main__":
    unittest.main()
