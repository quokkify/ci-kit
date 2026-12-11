from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from module_test_support import ROOT, make_template_repo, mkdtemp, render, render_tree, shared_template_repo
from ci_kit.plan import build_plan
from ci_kit.inputs import load_inputs, module_fields
from ci_kit.release.config import VersionFile, load_config

MODULE_FILES = {
    "release": (
        ".github/workflows/release.yml", ".github/release-please/config.json",
        ".github/release-please/manifest.json", ".github/scripts/enrich_release_notes.py",
    ),
    "allure": (".github/workflows/allure-report.yml", ".github/allure/allurerc.mjs", ".github/allure/safe_extract.py"),
    "renovate": (".github/renovate.json",),
}
DEFAULT_COMPONENT = {"id": "app-java", "name": "Application Java", "path": ".", "java_version": "21"}
RELEASE_GOLDEN = ROOT / "tests/fixtures/release-module/release-please-release.yml"
STUB_PUBLISH = """name: Publish
on:
  workflow_call:
    inputs:
      version: {type: string, required: true}
      tag: {type: string, required: true}
      sha: {type: string, required: true}
permissions:
  contents: read
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - env:
          VERSION: ${{ inputs.version }}
        run: echo "$VERSION"
"""


def files_of(dest: Path) -> set[str]:
    return {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}


class ModuleRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="modules-render-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.repo = make_template_repo(cls.tmp)
        cls.counter = 0

    def copy(self, module: str, *data: str) -> tuple[subprocess.CompletedProcess[str], Path]:
        type(self).counter += 1
        dest = self.tmp / f"dest-{self.counter}"
        dest.mkdir()
        args = ["copier", "copy", "--trust", "--defaults", "--vcs-ref", "HEAD", "-a", f".copier-answers.{module}.yml", "-d", f"module={module}"]
        for item in data:
            args += ["-d", item]
        result = subprocess.run([*args, str(self.repo), str(dest)], capture_output=True, text=True)
        return result, dest

    def render(self, module: str, *data: str) -> Path:
        result, dest = self.copy(module, *data)
        self.assertEqual(result.returncode, 0, result.stderr)
        return dest

    def rendered_files(self, module: str) -> set[str]:
        dest = self.render(module)
        return {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}

    def decl(self, module: str, *data: str) -> str:
        return (self.render(module, *data) / f".ci/modules/{module}.yml").read_text()

    def caller(self, **answers: str) -> str:
        data = [f"{key}={value}" for key, value in answers.items()]
        return (self.render("core", *data) / ".github/workflows/validate.yml").read_text()

    def load_schema(self, module: str, version: int) -> dict:
        return json.loads((ROOT / f"tools/ci_kit/schemas/{module}.v{version}.json").read_text())

    def copy_java(self, component_override: dict) -> subprocess.CompletedProcess[str]:
        component = {**DEFAULT_COMPONENT, **component_override}
        result, _ = self.copy("java", f"java_components={json.dumps([component])}")
        return result

    def render_with_core(self, module: str, data: str) -> Path:
        dest = self.render(module, data)
        args = ["copier", "copy", "--trust", "--defaults", "--vcs-ref", "HEAD", "-a", ".copier-answers.core.yml", "-d", "module=core", str(self.repo), str(dest)]
        subprocess.run(args, check=True, capture_output=True, text=True)
        return dest

    def test_declarations_with_unsorted_keys_do_not_drift(self) -> None:
        cases = {
            "node": ("node_components", [{"id": "web", "name": "Web", "path": ".", "node_version": "22", "package_manager": "npm"}]),
            "docker": ("docker_images", [{"id": "img", "context": ".", "dockerfile": "Dockerfile"}]),
            "java": ("java_components", [{**DEFAULT_COMPONENT, "run_lint": False, "timeout_minutes": 30, "test_command": "gradle test"}]),
            "python": ("python_components", [{"id": "svc", "name": "Svc", "path": ".", "test_command": "pytest", "python_version": "3.12"}]),
        }
        for module, (key, components) in cases.items():
            with self.subTest(module=module):
                dest = self.render_with_core(module, f"{key}={json.dumps(components)}")
                self.assertEqual(build_plan(dest, drift=True, src_override=str(self.repo)).findings, [])

    def test_default_answers_pin_workflow_default_versions(self) -> None:
        table = load_inputs()
        python = yaml.safe_load(self.decl("python"))["components"][0]
        node = yaml.safe_load(self.decl("node"))["components"][0]
        self.assertEqual(python["python_version"], table["python-ci"]["python-version"]["default"])
        self.assertEqual(node["node_version"], table["node-ci"]["node-version"]["default"])

    def test_core_renders_exact_file_set(self) -> None:
        self.assertEqual(
            self.rendered_files("core"),
            {
                ".copier-answers.core.yml", ".ci/modules/core.yml", ".github/workflows/validate.yml",
                ".github/workflows/copier-update.yml", ".github/workflows/pr-contract.yml", "docs/ci-kit.md", "README.md",
                ".github/pull_request_template.md",
            },
        )

    def test_java_renders_exact_file_set(self) -> None:
        self.assertEqual(self.rendered_files("java"), {".copier-answers.java.yml", ".ci/modules/java.yml"})

    def test_release_module_renders_area_files(self) -> None:
        self.assertEqual(self.rendered_files("release"), {
            ".copier-answers.release.yml", ".ci/modules/release.yml",
            *MODULE_FILES["release"],
        })
        dest = self.render("release", "release_mode=manifest", "toolkit_version=v99.0.0")
        answers = yaml.safe_load((dest / ".copier-answers.release.yml").read_text())
        self.assertEqual(
            {key: answers[key] for key in ("module", "release_mode", "toolkit_version")},
            {"module": "release", "release_mode": "manifest", "toolkit_version": "v99.0.0"},
        )
        self.assertNotIn("project_name", answers)
        workflow = (dest / ".github/workflows/release.yml").read_text()
        self.assertIn("mode: manifest", workflow)
        self.assertIn("release-please.yml@v99.0.0", workflow)

    def render_branch(self, **answers: object) -> Path:
        data_file = mkdtemp("release-branch-") / "data.yml"
        data_file.write_text(yaml.safe_dump({"module": "release", "toolkit_version": "v99.0.0", "release_flow": "branch", **answers}))
        return render(self.repo, data_file)

    def branch_jobs(self, **answers: object) -> dict:
        return yaml.safe_load((self.render_branch(**answers) / ".github/workflows/release.yml").read_text())["jobs"]

    def test_release_please_flow_renders_todays_workflow(self) -> None:
        tree = render_tree(shared_template_repo(), None, {"module": "release", "toolkit_version": "v99.0.0"})
        self.assertEqual(tree[".github/workflows/release.yml"], RELEASE_GOLDEN.read_bytes())
        self.assertEqual(tree[".ci/modules/release.yml"], b"schema_version: 1\n")

    def test_existing_answers_without_release_flow_do_not_drift(self) -> None:
        dest = self.render_modules({"core": {"toolkit_version": "v99.0.0"}, "release": {"toolkit_version": "v99.0.0"}})
        answers_path = dest / ".copier-answers.release.yml"
        answers = yaml.safe_load(answers_path.read_text())
        self.assertEqual(answers.pop("release_flow"), "release-please")
        answers_path.write_text(yaml.safe_dump(answers, sort_keys=False))
        self.assertEqual(build_plan(dest, drift=True, src_override=str(self.repo)).findings, [])

    def test_branch_flow_renders_exact_file_set(self) -> None:
        self.assertEqual(files_of(self.render("release", "release_flow=branch")), {
            ".copier-answers.release.yml", ".ci/modules/release.yml",
            ".github/workflows/release.yml", ".github/scripts/enrich_release_notes.py",
        })

    def test_branch_flow_workflow_shape(self) -> None:
        workflow = yaml.safe_load((self.render_branch() / ".github/workflows/release.yml").read_text())
        self.assertEqual(workflow["name"], "Release")
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(set(workflow[True]), {"workflow_dispatch", "push", "pull_request"})
        self.assertEqual(workflow[True]["push"], {"branches": ["main", "release/**"]})
        self.assertEqual(workflow[True]["pull_request"], {"branches": ["main"]})
        jobs = workflow["jobs"]
        self.assertEqual(set(jobs), {"create-release-branch", "refresh-release-branch", "release-guard", "tag-release", "back-merge"})
        self.assertEqual(jobs["release-guard"]["name"], "Release guard")
        self.assertEqual(jobs["release-guard"]["permissions"], {"contents": "read"})
        cut_if = jobs["create-release-branch"]["if"]
        refresh_if = jobs["refresh-release-branch"]["if"]
        self.assertEqual(cut_if, "github.event_name == 'workflow_dispatch' && !startsWith(github.ref, 'refs/heads/release/')")
        self.assertEqual(refresh_if, "startsWith(github.ref, 'refs/heads/release/') && (github.event_name == 'workflow_dispatch' || "
                                     "(github.event_name == 'push' && !startsWith(github.event.head_commit.message, 'chore(release):'))) "
                                     "&& !inputs.dry-run")
        self.assertTrue(refresh_if.endswith(" && !inputs.dry-run"), "a dry run on a release branch writes nothing")
        self.assertIn("!startsWith(github.ref, 'refs/heads/release/')", cut_if, "a run on a release branch must not cut")
        self.assertTrue(refresh_if.startswith("startsWith(github.ref, 'refs/heads/release/') && "),
                        "refresh runs only on release branches")
        self.assertIn("github.event_name == 'workflow_dispatch' ||", refresh_if, "a manual run on a release branch refreshes")
        self.assertIn("github.event_name == 'push' && !startsWith(github.event.head_commit.message, 'chore(release):')",
                      refresh_if, "a generated chore(release) push must not refresh again")
        self.assertEqual(jobs["create-release-branch"]["with"]["mode"], "cut")
        self.assertEqual(jobs["refresh-release-branch"]["with"]["mode"], "refresh")
        self.assertEqual(jobs["back-merge"]["needs"], "tag-release")
        self.assertEqual(jobs["back-merge"]["if"], "needs.tag-release.outputs.released == 'true'")
        self.assertEqual(jobs["back-merge"]["with"], {
            "tag": "${{ needs.tag-release.outputs.tag }}", "sha": "${{ needs.tag-release.outputs.sha }}",
            "client-id": "${{ vars.RELEASE_APP_CLIENT_ID }}",
        })
        self.assertEqual(jobs["create-release-branch"]["uses"], "quokkify/ci-kit/.github/workflows/release-branch.yml@v99.0.0")
        for name in ("create-release-branch", "refresh-release-branch", "tag-release", "back-merge"):
            with self.subTest(job=name):
                self.assertEqual(jobs[name]["secrets"], {"RELEASE_APP_PRIVATE_KEY": "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"})
                self.assertEqual(jobs[name]["permissions"], {"contents": "read"})
        self.assertNotIn("secrets", jobs["release-guard"])

    def test_guard_context_is_the_check_github_publishes(self) -> None:
        from ci_kit.release import branch_model

        callers = [job for job in self.branch_jobs().values() if "release-guard.yml@" in str(job.get("uses", ""))]
        self.assertEqual(len(callers), 1)
        guard = yaml.safe_load((ROOT / ".github/workflows/release-guard.yml").read_text())
        (job_id, job), = guard["jobs"].items()
        self.assertEqual(f"{callers[0]['name']} / {job.get('name', job_id)}", branch_model.GUARD_CONTEXT)

    def test_branch_flow_with_publish_workflow(self) -> None:
        dest = self.render_branch(
            release_publish_workflow=".github/workflows/publish.yml",
            release_publish_permissions={"contents": "read", "packages": "write"},
        )
        jobs = yaml.safe_load((dest / ".github/workflows/release.yml").read_text())["jobs"]
        self.assertEqual(jobs["publish"]["uses"], "./.github/workflows/publish.yml")
        self.assertEqual(jobs["publish"]["needs"], "tag-release")
        self.assertEqual(jobs["publish"]["permissions"], {"contents": "read", "packages": "write"})
        self.assertEqual(jobs["publish"]["secrets"], "inherit")
        self.assertEqual(jobs["publish"]["with"], {
            "version": "${{ needs.tag-release.outputs.version }}", "tag": "${{ needs.tag-release.outputs.tag }}",
            "sha": "${{ needs.tag-release.outputs.sha }}",
        })
        self.assertEqual(jobs["back-merge"]["needs"], ["tag-release", "publish"])
        self.assertEqual(
            jobs["back-merge"]["if"],
            "always() && needs.tag-release.outputs.released == 'true' && (needs.publish.result == 'success' || needs.publish.result == 'skipped')",
        )
        self.assertEqual([name for name, job in jobs.items() if job.get("secrets") == "inherit"], ["publish"])
        (dest / ".github/workflows/publish.yml").write_text(STUB_PUBLISH)
        result = subprocess.run(
            ["actionlint", ".github/workflows/release.yml", ".github/workflows/publish.yml"],
            cwd=dest, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_branch_flow_declaration_loads_as_release_config(self) -> None:
        dest = self.render_branch(
            release_version_files=[{"path": "version.txt", "kind": "plain"}],
            release_types=["feat", "fix", "docs"],
            release_bump_minor_pre_major=False,
        )
        config = load_config(dest)
        self.assertEqual((config.flow, config.bump_minor_pre_major, config.release_types), ("branch", False, ("feat", "fix", "docs")))
        self.assertEqual(config.version_files, (VersionFile("version.txt", "plain"),))
        self.assertIsNone(config.publish_workflow)
        self.assertEqual(dict(config.publish_permissions), {"contents": "read"})
        jsonschema.validate(yaml.safe_load((dest / ".ci/modules/release.yml").read_text()), self.load_schema("release", 1))

    def test_branch_flow_declaration_defaults(self) -> None:
        self.assertEqual((self.render_branch() / ".ci/modules/release.yml").read_text(), (
            "schema_version: 1\n"
            "flow: branch\n"
            "bump_minor_pre_major: true\n"
            "release_types:\n"
            '  - "feat"\n  - "fix"\n  - "deps"\n  - "perf"\n  - "refactor"\n  - "revert"\n  - "chore"\n'
            "version_files: []\n"
            "publish_workflow: null\n"
            "publish_permissions:\n"
            '  contents: "read"\n'
        ))

    def test_branch_flow_declaration_uses_block_style(self) -> None:
        # Regression guard: flow-style lists and mappings failed `prettier --check` in consumers.
        dest = self.render_branch(
            release_version_files=[{"path": "version.txt", "kind": "plain"}, {"path": "build.gradle.kts", "kind": "annotated"}],
            release_publish_workflow=".github/workflows/publish.yml",
            release_publish_permissions={"packages": "write", "contents": "read"},
        )
        text = (dest / ".ci/modules/release.yml").read_text()
        self.assertIn(
            "version_files:\n"
            '  - path: "version.txt"\n    kind: "plain"\n'
            '  - path: "build.gradle.kts"\n    kind: "annotated"\n'
            'publish_workflow: ".github/workflows/publish.yml"\n'
            "publish_permissions:\n"
            '  contents: "read"\n  packages: "write"\n',
            text,
        )
        self.assertNotRegex(text, r"[\[{]\S")
        config = load_config(dest)
        self.assertEqual(config.version_files, (VersionFile("version.txt", "plain"), VersionFile("build.gradle.kts", "annotated")))
        self.assertEqual(dict(config.publish_permissions), {"contents": "read", "packages": "write"})
        jsonschema.validate(yaml.safe_load(text), self.load_schema("release", 1))

    def test_branch_flow_declaration_does_not_drift(self) -> None:
        dest = self.render_modules({"core": {"toolkit_version": "v99.0.0"}, "release": {"toolkit_version": "v99.0.0", "release_flow": "branch"}})
        self.assertEqual(build_plan(dest, drift=True, src_override=str(self.repo)).findings, [])

    def test_branch_flow_declaration_with_version_files_does_not_drift(self) -> None:
        # Regression guard: a JSON-rendered version file had its keys in answer order in the
        # project and in sorted order in the drift render, so `ci / plan` failed on a fresh render.
        release = {
            "toolkit_version": "v99.0.0", "release_flow": "branch",
            "release_version_files": [{"path": "version.txt", "kind": "plain"}],
            "release_publish_workflow": ".github/workflows/publish.yml",
            "release_publish_permissions": {"packages": "write", "contents": "read"},
        }
        dest = self.render_modules({"core": {"toolkit_version": "v99.0.0"}, "release": release})
        self.assertEqual(build_plan(dest, drift=True, src_override=str(self.repo)).findings, [])

    def test_branch_flow_answers_drop_release_mode(self) -> None:
        answers = yaml.safe_load((self.render("release", "release_flow=branch") / ".copier-answers.release.yml").read_text())
        self.assertEqual(answers["release_flow"], "branch")
        self.assertNotIn("release_mode", answers)

    def test_branch_caller_passes_only_declared_inputs(self) -> None:
        table = load_inputs()
        jobs = self.branch_jobs(release_publish_workflow=".github/workflows/publish.yml")
        called = []
        for job in jobs.values():
            if str(job.get("uses", "")).startswith("quokkify/ci-kit/.github/workflows/"):
                name = job["uses"].rsplit("/", 1)[1].split(".yml@")[0]
                called.append(name)
                with self.subTest(workflow=name):
                    self.assertLessEqual(set(job.get("with", {})), set(table[name]))
        self.assertEqual(sorted(called), sorted(["release-branch", "release-branch", "release-guard", "release-tag", "release-back-merge"]))

    def test_branch_caller_passes_every_required_input_and_secret(self) -> None:
        jobs = self.branch_jobs(release_publish_workflow=".github/workflows/publish.yml")
        checked: list[tuple[str, str]] = []
        for job_id, job in jobs.items():
            if not str(job.get("uses", "")).startswith("quokkify/ci-kit/.github/workflows/"):
                continue
            name = job["uses"].rsplit("/", 1)[1].split(".yml@")[0]
            called = yaml.safe_load((ROOT / ".github/workflows" / f"{name}.yml").read_text(encoding="utf-8"))
            call = called[True]["workflow_call"] or {}
            for kind, passed in (("inputs", job.get("with") or {}), ("secrets", job.get("secrets") or {})):
                required = {key for key, spec in (call.get(kind) or {}).items() if (spec or {}).get("required") is True}
                checked.extend((job_id, key) for key in required)
                with self.subTest(job=job_id, kind=kind):
                    self.assertLessEqual(required, set(passed))
        self.assertIn(("create-release-branch", "mode"), checked)
        self.assertIn(("tag-release", "client-id"), checked)
        self.assertIn(("back-merge", "RELEASE_APP_PRIVATE_KEY"), checked)

    def test_allure_and_renovate_modules_render_area_files(self) -> None:
        for module in ("allure", "renovate"):
            with self.subTest(module=module):
                self.assertEqual(self.rendered_files(module), {
                    f".copier-answers.{module}.yml", f".ci/modules/{module}.yml",
                    *MODULE_FILES[module],
                })

    def test_allure_module_rejects_auto_source(self) -> None:
        result, _ = self.copy("allure", "allure_source=auto", "toolkit_version=v99.0.0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("'auto' is not in ['component', 'external']", result.stderr)

    def test_declarations_match_schemas(self) -> None:
        for module in ("core", "java", "security", "release", "allure", "renovate"):
            with self.subTest(module=module):
                jsonschema.validate(yaml.safe_load(self.decl(module)), self.load_schema(module, 1))

    def test_java_declaration_content(self) -> None:
        self.assertEqual(
            yaml.safe_load(self.decl("java")),
            {"schema_version": 1, "components": [DEFAULT_COMPONENT]},
        )

    def test_schemas_reject_unknown_fields(self) -> None:
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate({"schema_version": 1, "extra": 1}, self.load_schema("core", 1))
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate({"schema_version": 2}, self.load_schema("core", 1))

    def test_caller_pins_toolkit_version(self) -> None:
        self.assertIn(
            "uses: quokkify/ci-kit/.github/workflows/validate.yml@v99.0.0",
            self.caller(toolkit_version="v99.0.0"),
        )

    def test_caller_keeps_workflow_name_validate(self) -> None:
        self.assertEqual(yaml.safe_load(self.caller(toolkit_version="v99.0.0"))["name"], "Validate")

    def test_caller_passes_actionlint(self) -> None:
        dest = self.render("core", "toolkit_version=v99.0.0")
        result = subprocess.run(
            ["actionlint", ".github/workflows/validate.yml", ".github/workflows/pr-contract.yml"],
            cwd=dest, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_java_component_rejects_bad_input(self) -> None:
        for bad in ({"path": "../x"}, {"path": "a/*"}, {"id": "gate"}, {"java_version": "8"}, {"bogus": 1}):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.copy_java(bad).returncode, 0)

    def test_java_components_reject_duplicate_ids(self) -> None:
        result, _ = self.copy("java", f"java_components={json.dumps([DEFAULT_COMPONENT, DEFAULT_COMPONENT])}")
        self.assertNotEqual(result.returncode, 0)

    def test_python_renders_exact_file_set(self) -> None:
        self.assertEqual(self.rendered_files("python"), {".copier-answers.python.yml", ".ci/modules/python.yml"})

    def test_node_docker_renders_exact_file_set(self) -> None:
        self.assertEqual(self.rendered_files("node"), {".copier-answers.node.yml", ".ci/modules/node.yml"})
        self.assertEqual(self.rendered_files("docker"), {".copier-answers.docker.yml", ".ci/modules/docker.yml"})

    def render_scenario(self, name: str) -> Path:
        type(self).counter += 1
        dest = self.tmp / f"scenario-{self.counter}"
        dest.mkdir()
        for module, answers in yaml.safe_load((ROOT / f"tests/scenarios/modules/{name}.yml").read_text()).items():
            args = ["copier", "copy", "--trust", "--defaults", "--vcs-ref", "HEAD", "-a", f".copier-answers.{module}.yml", "-d", f"module={module}"]
            for key, value in answers.items():
                args += ["-d", f"{key}={json.dumps(value) if isinstance(value, (list, dict)) else value}"]
            subprocess.run([*args, str(self.repo), str(dest)], check=True, capture_output=True, text=True)
        return dest

    def test_polyglot_declarations_match_schemas(self) -> None:
        expected = {
            "core-python": {"core", "python"},
            "core-node-docker": {"core", "node", "docker"},
            "core-polyglot": {"core", "java", "python", "node"},
        }
        for name, modules in expected.items():
            with self.subTest(scenario=name):
                dest = self.render_scenario(name)
                declared = {p.stem for p in (dest / ".ci/modules").glob("*.yml")}
                self.assertEqual(declared, modules)
                for module in modules:
                    jsonschema.validate(yaml.safe_load((dest / f".ci/modules/{module}.yml").read_text()), self.load_schema(module, 1))
                self.assertEqual(build_plan(dest, drift=False).findings, [])

    def render_modules(self, modules: dict[str, dict]) -> Path:
        type(self).counter += 1
        dest = self.tmp / f"modules-{self.counter}"
        dest.mkdir()
        for module, answers in modules.items():
            args = ["copier", "copy", "--trust", "--defaults", "--vcs-ref", "HEAD", "-a", f".copier-answers.{module}.yml", "-d", f"module={module}"]
            for key, value in answers.items():
                args += ["-d", f"{key}={json.dumps(value) if isinstance(value, (list, dict)) else value}"]
            result = subprocess.run([*args, str(self.repo), str(dest)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        return dest

    def test_allure_component_mode_defaults_uploads_and_keeps_explicit_settings(self) -> None:
        explicit = {"id": "explicit", "name": "Explicit", "path": ".", "upload_test_artifacts": True,
                    "test_artifact_name": "allure-results-custom", "test_artifact_path": "out/allure"}
        components = [{"id": "app-python", "name": "Application Python", "path": "."}, explicit]
        for source, expected in (
            ("component", (True, "allure-results-app-python", "allure-results")),
            ("external", (False, "python-test-artifacts", "test-results")),
        ):
            with self.subTest(source=source):
                dest = self.render_modules({
                    "core": {"toolkit_version": "v99.0.0"},
                    "python": {"python_components": components},
                    "allure": {"allure_source": source, "toolkit_version": "v99.0.0"},
                })
                self.assertEqual(yaml.safe_load((dest / ".ci/modules/python.yml").read_text())["components"], components)
                plan = build_plan(dest, drift=False)
                self.assertEqual(plan.findings, [])
                fields = [(e["upload_test_artifacts"], e["test_artifact_name"], e["test_artifact_path"]) for e in plan.matrices["python"]]
                self.assertEqual(fields, [expected, (True, "allure-results-custom", "out/allure")])

    def test_java_test_modules_render_and_plan_cleanly(self) -> None:
        plan = build_plan(self.render_scenario("core-java-modules"), drift=False)
        self.assertEqual(plan.findings, [])
        self.assertEqual([item["id"] for item in json.loads(plan.matrices["java"][0]["test_modules"])], ["core", "it"])

    def test_core_java_unchanged(self) -> None:
        text = self.decl("java")
        self.assertEqual(
            text,
            'schema_version: 1\ncomponents:\n  - id: "app-java"\n    name: "Application Java"\n    path: "."\n    java_version: "21"\n',
        )

    def test_java_extra_keys_render(self) -> None:
        component = {**DEFAULT_COMPONENT, "distribution": "temurin", "run_lint": False, "timeout_minutes": 30}
        result, dest = self.copy("java", f"java_components={json.dumps([component])}")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (dest / ".ci/modules/java.yml").read_text()
        self.assertIn('    "distribution": "temurin"\n', text)
        self.assertIn('    "run_lint": false\n', text)
        self.assertEqual(yaml.safe_load(text)["components"], [component])

    def test_python_component_renders_extra_keys(self) -> None:
        component = {"id": "svc", "name": "Svc", "path": "svc", "python_version": "3.12", "timeout_minutes": 20}
        result, dest = self.copy("python", f"python_components={json.dumps([component])}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(yaml.safe_load((dest / ".ci/modules/python.yml").read_text())["components"], [component])

    def test_python_component_rejects_numeric_version(self) -> None:
        component = {"id": "svc", "name": "Svc", "path": ".", "python_version": 3.12}
        result, _ = self.copy("python", f"python_components={json.dumps([component])}")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('python_version must be a non-empty string such as "24"', result.stdout + result.stderr)

    def test_component_versions_must_not_be_empty(self) -> None:
        # The module schema requires minLength 1; Copier must reject an empty version at copy time, not only ci-kit plan.
        cases = {"python": ("python_version", "pip_version", "poetry_version", "uv_version"), "node": ("node_version", "corepack_version")}
        for module, keys in cases.items():
            for key in keys:
                for value in ("", "  "):
                    with self.subTest(module=module, key=key, value=value):
                        component = {"id": "svc", "name": "Svc", "path": ".", key: value}
                        result, _ = self.copy(module, f"{module}_components={json.dumps([component])}")
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(f'{key} must be a non-empty string such as "24"', result.stdout + result.stderr)

    def test_new_modules_reject_bad_input(self) -> None:
        base = {"python": {"id": "a", "name": "A", "path": "."}, "node": {"id": "a", "name": "A", "path": "."}, "docker": {"id": "a"}}
        bad_cases = {
            "python": ({"path": "../x"}, {"path": "a/*"}, {"id": "1x"}, {"name": ""}, {"bogus": 1}),
            "node": ({"path": ""}, {"node_version": 24}, {"bogus": 1}),
            "docker": ({"context": "../x"}, {"context": "a/*"}, {"bogus": 1}, {"id": "-x"}),
        }
        for module, cases in bad_cases.items():
            for bad in cases:
                with self.subTest(module=module, bad=bad):
                    key = "docker_images" if module == "docker" else f"{module}_components"
                    result, _ = self.copy(module, f"{key}={json.dumps([{**base[module], **bad}])}")
                    self.assertNotEqual(result.returncode, 0)
            with self.subTest(module=module, case="duplicate"):
                key = "docker_images" if module == "docker" else f"{module}_components"
                result, _ = self.copy(module, f"{key}={json.dumps([base[module], base[module]])}")
                self.assertNotEqual(result.returncode, 0)

    def test_components_reject_duplicate_names_within_a_module(self) -> None:
        cases = {
            "java": ("java_components", [{**DEFAULT_COMPONENT, "id": "a"}, {**DEFAULT_COMPONENT, "id": "b"}]),
            "python": ("python_components", [{"id": "a", "name": "Same", "path": "."}, {"id": "b", "name": "Same", "path": "."}]),
            "node": ("node_components", [{"id": "a", "name": "Same", "path": "."}, {"id": "b", "name": "Same", "path": "."}]),
            "docker": ("docker_images", [{"id": "a", "name": "Same"}, {"id": "b", "name": "Same"}]),
        }
        for module, (key, components) in cases.items():
            with self.subTest(module=module):
                result, _ = self.copy(module, f"{key}={json.dumps(components)}")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Component names must be unique", result.stdout + result.stderr)

    def test_validator_allowed_keys_match_schemas(self) -> None:
        config = yaml.safe_load((ROOT / "copier.yml").read_text())
        for module, question in (("java", "java_components"), ("python", "python_components"), ("node", "node_components"), ("docker", "docker_images")):
            with self.subTest(module=module):
                properties = set(self.load_schema(module, 1)["properties"]["components"]["items"]["properties"])
                self.assertEqual(properties, {"id", "name", "path", *module_fields(module)} - ({"path"} if module == "docker" else set()))
                match = re.search(r"\{% set allowed_keys = (\[.*?\]) %\}", config[question]["validator"])
                self.assertIsNotNone(match)
                self.assertEqual(set(ast.literal_eval(match.group(1))), properties)


PIN = "v99.0.0"
OPTIONS = {
    "gitleaks_job_name": "Scan current tree (legacy history pending baseline)",
    "gitleaks_scan": "tree",
    "gitleaks_aggregate": True,
    "codeql_aggregate": True,
}


def render_failure(data: dict) -> str:
    data_file = mkdtemp("options-") / "data.yml"
    data_file.write_text(yaml.safe_dump({"toolkit_version": PIN, **data}))
    try:
        render_tree(shared_template_repo(), data_file)
    except subprocess.CalledProcessError as error:
        return error.stdout + error.stderr
    raise AssertionError(f"copier accepted {data}")


class ModuleOptionsTests(unittest.TestCase):
    def test_core_guide_has_releasing_chapter(self) -> None:
        guide = render_tree(shared_template_repo(), None, {"module": "core", "toolkit_version": PIN})["docs/ci-kit.md"].decode()
        for heading in ("## Releasing", "### Normal release", "### Fix before release", "### Cancel", "### Hotfix",
                        "### Roll forward", "### When a job fails"):
            self.assertIn(f"\n{heading}\n", guide)
        for text in ("release_flow: branch", "git cherry-pick -x", "RELEASE_APP_CLIENT_ID", "RELEASE_APP_PRIVATE_KEY",
                     f"blob/{PIN}/docs/errors/CIK-REL-013.md"):
            self.assertIn(text, guide)
        self.assertLess(guide.index("## Releasing"), guide.index("## Check the installation"))
        # Regression guard: the recovery table failed `prettier --check` in consumers; its cells
        # hold version-dependent links, so no fixed column alignment survives a template update.
        lines = guide.splitlines()
        tables = [index for index, line in enumerate(lines) if line.startswith("|") and not lines[index - 1].startswith("|")]
        self.assertIn(lines.index("| Job | Failure leaves | Recovery | Code |"), tables)
        for start in tables:
            self.assertEqual(lines[start - 2:start], ["", "<!-- prettier-ignore -->"], lines[start])
        setup = guide[guide.index("\n### One-time setup\n"):guide.index("\n### Normal release\n")]
        for text in ("`release_flow: branch`", "`ci-kit/flow/dev`", "`ci-kit/flow/main`", "`ci-kit/flow/release`",
                     "`ci-kit/flow/tags`", "`Release guard / verify`", "`.github/release-please/`",
                     "`scripts/migrate_release_flow.py`", "ci-kit release doctor --repository"):
            self.assertIn(text, setup)
        self.assertLess(setup.index("ci-kit release doctor --repository"), setup.index("RELEASE_APP_PRIVATE_KEY"))
        for text in ("retargets open pull requests", "reports them as pending", "`gh` login",
                     "edit the repository's rulesets", "read `unknown`"):
            self.assertIn(text, setup)
        self.assertNotIn("prepare them with", setup)
        failures = guide[guide.index("\n### When a job fails\n"):guide.index("\n## Check the installation\n")]
        for text in ("the run exits with code 3", "`Mint release token` failed because the organization variable "
                     "`RELEASE_APP_CLIENT_ID` is empty"):
            self.assertIn(text, failures)
        hotfix = guide[guide.index("\n### Hotfix\n"):guide.index("\n### Roll forward\n")]
        self.assertIn("out of date", hotfix)
        self.assertNotIn("demands it", hotfix)

    def test_gitleaks_options_render(self) -> None:
        template = shared_template_repo()
        default = yaml.safe_load(render_tree(template, None, {"module": "security", "toolkit_version": PIN})[".github/workflows/gitleaks.yml"])
        self.assertEqual(list(default["jobs"]), ["scan"])
        self.assertEqual(default["jobs"]["scan"]["name"], "gitleaks")
        data_file = mkdtemp("options-") / "data.yml"
        data_file.write_text(yaml.safe_dump({**OPTIONS, "module": "security", "toolkit_version": PIN}))
        jobs = yaml.safe_load(render_tree(template, data_file)[".github/workflows/gitleaks.yml"])["jobs"]
        self.assertEqual(jobs["scan"]["name"], OPTIONS["gitleaks_job_name"])
        scan = jobs["scan"]["steps"][-1]["run"]
        self.assertNotIn('gitleaks" git ', scan)
        self.assertEqual(
            scan.strip(),
            '"$RUNNER_TEMP/bin/gitleaks" dir --redact --no-banner --config "$RUNNER_TEMP/gitleaks.toml" '
            '--gitleaks-ignore-path "$RUNNER_TEMP/gitleaksignore" .',
        )
        self.assertEqual(jobs["complete"], {
            "name": "Gitleaks", "if": "always()", "needs": "scan", "runs-on": "ubuntu-latest", "timeout-minutes": 5,
            "steps": [{
                "name": "Require the secret scan to pass", "env": {"SCAN_RESULT": "${{ needs.scan.result }}"},
                "run": 'test "$SCAN_RESULT" = success',
            }],
        })

    def test_codeql_aggregate_renders(self) -> None:
        template = shared_template_repo()
        jobs = yaml.safe_load(render_tree(template, None, {
            "module": "security", "toolkit_version": PIN, "codeql_aggregate": True,
        })[".github/workflows/codeql.yml"])["jobs"]
        self.assertEqual(jobs["complete"], {
            "name": "CodeQL", "if": "always()", "needs": "codeql", "runs-on": "ubuntu-latest", "timeout-minutes": 5,
            "steps": [{
                "name": "Require every CodeQL analysis to pass",
                "env": {"ANALYZE_RESULT": "${{ needs.codeql.result }}"},
                "run": 'test "$ANALYZE_RESULT" = success',
            }],
        })
        default = render_tree(template, None, {"module": "security", "toolkit_version": PIN})
        self.assertEqual(list(yaml.safe_load(default[".github/workflows/codeql.yml"])["jobs"]), ["codeql"])

    def test_allure_group_by_renders(self) -> None:
        rendered = render_tree(shared_template_repo(), None, {
            "module": "allure", "toolkit_version": PIN, "allure_group_by": '["feature", "story"]',
        })[".github/allure/allurerc.mjs"].decode()
        self.assertIn('groupBy: ["feature", "story"],', rendered)

    def test_option_validators(self) -> None:
        security = {"module": "security"}
        allure = {"module": "allure"}
        cases = (
            ({**security, "gitleaks_job_name": ""}, "gitleaks_job_name"),
            ({**security, "gitleaks_job_name": "a: b"}, "gitleaks_job_name"),
            ({**security, "gitleaks_scan": "full"}, "full"),
            ({**allure, "allure_group_by": "feature"}, "allure_group_by"),
            ({**allure, "allure_group_by": ["feature", ""]}, "allure_group_by"),
            ({**allure, "allure_group_by": ["feature", 3]}, "allure_group_by"),
            ({**allure, "allure_group_by": []}, "allure_group_by"),
            *(({**security, "gitleaks_job_name": name}, "gitleaks_job_name")
              for name in ("true", "No", "OFF", "null", "y", "123", "1.5", "1e3", "0x1F", "0o17", "2024-01-01")),
        )
        for data, message in cases:
            with self.subTest(data=data):
                self.assertIn(message, render_failure(data))

    def test_release_option_validators(self) -> None:
        branch = {"module": "release", "release_flow": "branch"}
        workflow = {**branch, "release_publish_workflow": ".github/workflows/p.yml"}
        cases = (
            ({"module": "release", "release_flow": "trunk"}, "trunk"),
            ({**branch, "release_types": []}, "release_types"),
            ({**branch, "release_types": ["feat", "feat"]}, "release_types"),
            ({**branch, "release_types": ["Feat"]}, "release_types"),
            ({**branch, "release_types": "feat"}, "release_types"),
            ({**branch, "release_version_files": [{"path": "../v.txt", "kind": "plain"}]}, "release_version_files"),
            ({**branch, "release_version_files": [{"path": "/v.txt", "kind": "plain"}]}, "release_version_files"),
            ({**branch, "release_version_files": [{"path": "", "kind": "plain"}]}, "release_version_files"),
            ({**branch, "release_version_files": [{"path": "v.txt", "kind": "json"}]}, "release_version_files"),
            ({**branch, "release_version_files": [{"path": "v.txt"}]}, "release_version_files"),
            ({**branch, "release_version_files": [{"path": "v.txt", "kind": "plain", "extra": 1}]}, "release_version_files"),
            ({**branch, "release_version_files": {"path": "v.txt", "kind": "plain"}}, "release_version_files"),
            ({**branch, "release_publish_workflow": "publish.yml"}, "release_publish_workflow"),
            ({**branch, "release_publish_workflow": ".github/workflows/../p.yml"}, "release_publish_workflow"),
            ({**branch, "release_publish_workflow": ".github/workflows/release.yml"}, "release_publish_workflow"),
            ({**workflow, "release_publish_permissions": {"packages": "write"}}, "release_publish_permissions"),
            ({**workflow, "release_publish_permissions": {"contents": "admin"}}, "release_publish_permissions"),
            ({**workflow, "release_publish_permissions": {"contents": "read", "secrets": "read"}}, "release_publish_permissions"),
            ({**workflow, "release_publish_permissions": ["contents"]}, "release_publish_permissions"),
        )
        for data, message in cases:
            with self.subTest(data=data):
                self.assertIn(message, render_failure(data))

    def test_copier_update_drops_or_refuses_legacy_answers_instead_of_updating_them(self) -> None:
        core = render_tree(shared_template_repo(), None, {"module": "core", "toolkit_version": PIN})
        workflow = core[".github/workflows/copier-update.yml"].decode()
        guard = workflow.index("if [[ -f .copier-answers.yml ]]; then")
        self.assertLess(guard, workflow.index("git rm -q .copier-answers.yml"))
        self.assertLess(workflow.index("git rm -q .copier-answers.yml"), workflow.index('ci-kit update --repo . --to "$ref"\n'))
        self.assertNotIn("copier update", workflow)
        self.assertNotIn("update_args", workflow)
        self.assertIn("FETCH_HEAD:modules/release/template/.github/scripts/enrich_release_notes.py.jinja", workflow)


if __name__ == "__main__":
    unittest.main()
