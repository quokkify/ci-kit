from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from deletion_only import deletion_only_violations
from module_test_support import ROOT, git, git_diff, mkdtemp, upgrade_template_repo

from ci_kit.modules import MODULES
from ci_kit.plan import Finding
from ci_kit.update import ModuleUpdate, run_update, update_order

import update_copier_fleet as fleet  # noqa: E402

FLEET_BASE = "v4.6.1"
TARGET = "v5.0.0"
HELPER = ".github/scripts/enrich_release_notes.py"
RELEASE_ANSWERS = ".copier-answers.release.yml"
FLEET_ANSWERS = ROOT / "tests/fixtures/fleet-release-answers.json"
SCENARIOS = ROOT / "tests/scenarios/modules"


class UpgradeFromLastV4Tests(unittest.TestCase):
    """Consumers rendered at the last v4 tag update to the tree under test by deleting, never by changing."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.template = upgrade_template_repo(FLEET_BASE)

    def consumer(self, modules: dict[str, dict]) -> Path:
        repo = mkdtemp("v5-consumer-")
        git(repo, "init", "-q", "-b", "dev")
        data_dir = mkdtemp("v5-data-")
        # Copier renders in $TMPDIR; on macOS that is a symlink, which Copier rejects as outside the destination.
        env = {**os.environ, "TMPDIR": str(Path(tempfile.gettempdir()).resolve())}
        for module in update_order(modules):
            data_file = data_dir / f"{module}.yml"
            data_file.write_text(yaml.safe_dump(modules[module]))
            result = subprocess.run(
                [shutil.which("copier") or "copier", "copy", "--trust", "--defaults", "--vcs-ref", FLEET_BASE,
                 "-a", f".copier-answers.{module}.yml", "--data-file", str(data_file),
                 "-d", f"module={module}", "-d", f"toolkit_version={FLEET_BASE}", str(self.template), str(repo)],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(result.returncode, 0, f"copier copy {module} at {FLEET_BASE}: {result.stderr}")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", f"render at {FLEET_BASE}")
        return repo

    def upgrade(self, repo: Path) -> tuple[list[ModuleUpdate], list[Finding], str]:
        first = git(repo, "rev-list", "--max-parents=0", "HEAD")
        updates, findings = run_update(repo, TARGET, src_override=str(self.template))
        return updates, findings, git_diff(repo, f"{first}..HEAD")

    def assert_deletion_only(self, repo: Path, findings: list[Finding], diff: str) -> None:
        self.assertEqual(findings, [])
        self.assertEqual(deletion_only_violations(diff, from_ref=FLEET_BASE, to_ref=TARGET), [], diff)
        answers = sorted(repo.glob(".copier-answers.*.yml"))
        self.assertTrue(answers)
        for path in answers:
            self.assertEqual(yaml.safe_load(path.read_text())["_commit"], TARGET, path.name)

    def test_fleet_shapes_upgrade_deletion_only(self) -> None:
        fleet = json.loads(FLEET_ANSWERS.read_text())
        self.assertEqual(len(fleet), 12)
        for repository, answers in fleet.items():
            with self.subTest(repository=repository):
                repo = self.consumer({"core": {"project_name": "fixture"}, "release": answers})
                updates, findings, diff = self.upgrade(repo)
                self.assert_deletion_only(repo, findings, diff)
                self.assertEqual([update.module for update in updates], ["core", "release"])
                self.assertFalse((repo / HELPER).exists())
                self.assertNotIn("release_flow", yaml.safe_load((repo / RELEASE_ANSWERS).read_text()))

    def test_project_owned_digest_pins_follow_the_fleet_bump(self) -> None:
        # Regression guard: the fleet also moves digest pins in project-owned workflows; the checker accepts that.
        answers = json.loads(FLEET_ANSWERS.read_text())["q4j"]
        repo = self.consumer({"core": {"project_name": "fixture"}, "release": answers})
        old_sha = git(self.template, "rev-parse", f"{FLEET_BASE}^{{commit}}")
        new_sha = git(self.template, "rev-parse", f"{TARGET}^{{commit}}")
        build = repo / ".github/workflows/build.yml"
        build.write_text(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
            f"      - uses: quokkify/ci-kit/actions/setup-java-gradle@{old_sha} # {FLEET_BASE}\n"
            "      - run: ./gradlew build\n"
            f"  python:\n    uses: quokkify/ci-kit/.github/workflows/python-ci.yml@{old_sha} # {FLEET_BASE}\n"
        )
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "project-owned workflow")
        base = git(repo, "rev-parse", "HEAD")
        _, findings = run_update(repo, TARGET, src_override=str(self.template))
        self.assertEqual(findings, [])
        changed = fleet.bump_project_owned_toolkit_refs(repo, TARGET, resolve_commit=lambda: new_sha)
        self.assertIn(".github/workflows/build.yml", changed)
        git(repo, "commit", "-q", "-am", "bump project-owned refs")
        self.assertEqual(build.read_text().count(f"@{new_sha} # {TARGET}"), 2)
        diff = git_diff(repo, f"{base}..HEAD")
        self.assertEqual(deletion_only_violations(diff, from_ref=FLEET_BASE, to_ref=TARGET, to_sha=new_sha), [], diff)
        self.assertNotEqual(deletion_only_violations(diff, from_ref=FLEET_BASE, to_ref=TARGET, to_sha=old_sha), [])

    def test_other_modules_upgrade_deletion_only(self) -> None:
        consumers = {}
        for scenario in sorted(SCENARIOS.glob("*.yml")):
            modules = yaml.safe_load(scenario.read_text())
            if "release" in modules:
                modules["release"] = {**modules["release"], "release_flow": "branch"}
            consumers[scenario.stem] = modules
        consumers["core-labels-defaults"] = {"core": {}, "labels": {}}
        covered: set[str] = set()
        for name, modules in consumers.items():
            with self.subTest(consumer=name):
                repo = self.consumer(modules)
                updates, findings, diff = self.upgrade(repo)
                self.assert_deletion_only(repo, findings, diff)
                self.assertEqual([update.module for update in updates], update_order(modules))
                covered.update(update.module for update in updates)
        self.assertEqual(covered, set(MODULES))

    def test_modified_helper_stops_the_update(self) -> None:
        answers = json.loads(FLEET_ANSWERS.read_text())["skills"]
        repo = self.consumer({"core": {"project_name": "fixture"}, "release": answers})
        with (repo / HELPER).open("a") as helper:
            helper.write("# local\n")
        git(repo, "commit", "-q", "-am", "edit the helper")
        _, findings, _ = self.upgrade(repo)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0].code, "CIK-UPDATE-001")
        self.assertIn(f"{HELPER}.rej", findings[0].message)

    def assert_refused(self, repo: Path) -> None:
        head = git(repo, "rev-parse", "HEAD")
        updates, findings, _ = self.upgrade(repo)
        self.assertEqual(updates, [])
        self.assertEqual(findings[0].code, "CIK-UPDATE-001")
        self.assertIn("CIK-REL-016", findings[0].message)
        self.assertEqual(git(repo, "status", "--porcelain"), "")
        self.assertEqual(git(repo, "rev-parse", "HEAD"), head)

    def test_release_please_answers_are_refused(self) -> None:
        self.assert_refused(self.consumer({"release": {"release_flow": "release-please"}}))

    def test_release_please_with_core_commits_core_then_refuses(self) -> None:
        # Documents the observed order: core updates and commits before release is refused.
        repo = self.consumer({"core": {"project_name": "fixture"}, "release": {"release_flow": "release-please"}})
        head = git(repo, "rev-parse", "HEAD")
        release_files = git(repo, "ls-files", ".github/release-please", ".github/workflows/release.yml", HELPER,
                            RELEASE_ANSWERS, ".ci/modules/release.yml")
        updates, findings, _ = self.upgrade(repo)
        self.assertEqual([update.module for update in updates], ["core"])
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0].code, "CIK-UPDATE-001")
        self.assertIn("CIK-REL-016", findings[0].message)
        self.assertEqual(git(repo, "status", "--porcelain"), "")
        self.assertEqual(git(repo, "log", "--format=%s", f"{head}..HEAD"), "chore(ci-kit): update core to v5.0.0")
        self.assertEqual(git(repo, "diff", "--name-only", f"{head}..HEAD", "--", *release_files.splitlines()), "")
        self.assertIn(".github/release-please/config.json", release_files)
        self.assertEqual(yaml.safe_load((repo / RELEASE_ANSWERS).read_text())["release_flow"], "release-please")

    def test_pre_flow_answers_are_refused(self) -> None:
        repo = self.consumer({"release": {"release_flow": "release-please"}})
        answers = repo / RELEASE_ANSWERS
        lines = answers.read_text().splitlines(keepends=True)
        self.assertIn("release_mode: single\n", lines)
        answers.write_text("".join(line for line in lines if not line.startswith("release_flow:")))
        git(repo, "commit", "-q", "-am", "answers of a repository last updated before 4.5")
        self.assert_refused(repo)


if __name__ == "__main__":
    unittest.main()
