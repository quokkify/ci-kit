from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.cli import main
from ci_kit.plan import build_plan, discover
from ci_kit.inputs import module_fields
from module_test_support import modules_repo, rendered_repo, shared_template_repo

SCHEMAS = Path(__file__).resolve().parents[1] / "tools" / "ci_kit" / "schemas"


JAVA_BASE = {"id": "gw", "name": "GW", "path": ".", "java_version": "21"}


def codes(plan) -> list[str]:
    return [finding.code for finding in plan.findings]


def repo_with_java_decl(text: str) -> Path:
    repo = rendered_repo("core", "java")
    (repo / ".ci/modules/java.yml").write_text(text)
    return repo


class PlanTests(unittest.TestCase):
    def test_schema_properties_match_workflow_inputs(self):
        for module in ("java", "python", "node", "docker"):
            schema = json.loads((SCHEMAS / f"{module}.v1.json").read_text())
            props = set(schema["properties"]["components"]["items"]["properties"])
            base = {"id", "name"} | (set() if module == "docker" else {"path"})
            self.assertEqual(props, base | set(module_fields(module)), module)

    def test_plan_fills_defaults_and_keeps_explicit_false_and_empty(self):
        repo = modules_repo({"python": [{"id": "app", "name": "App", "path": ".", "run_build": False, "build_command": ""}]})
        entry = build_plan(repo, drift=False).matrices["python"][0]
        self.assertIs(entry["run_build"], False)
        self.assertEqual(entry["build_command"], "")
        self.assertEqual(entry["python_version"], "3.14")
        self.assertEqual(set(entry), {"id", "name", "path", *module_fields("python")})

    def test_docker_entry_defaults_name_to_id_and_has_no_path(self):
        repo = modules_repo({"docker": [{"id": "img"}]})
        entry = build_plan(repo, drift=False).matrices["docker"][0]
        self.assertEqual(entry, {"id": "img", "name": "img", "context": ".", "dockerfile": "Dockerfile", "target": ""})

    def test_core_has_no_matrix(self):
        plan = build_plan(modules_repo({"node": [{"id": "web", "name": "Web", "path": "."}]}), drift=False)
        self.assertNotIn("core", plan.matrices)

    def test_duplicate_component_id_across_modules_is_core_005(self):
        repo = modules_repo({"python": [{"id": "app", "name": "A", "path": "."}], "node": [{"id": "app", "name": "B", "path": "."}]})
        found = [f for f in build_plan(repo, drift=False).findings if f.code == "CIK-CORE-005"]
        self.assertEqual([(f.module, f.path) for f in found], [("python", ".ci/modules/python.yml")])

    def test_duplicate_component_id_within_a_module_is_core_005(self):
        repo = modules_repo({"python": [{"id": "a", "name": "A", "path": "."}, {"id": "a", "name": "B", "path": "."}]})
        found = [f for f in build_plan(repo, drift=False).findings if f.code == "CIK-CORE-005"]
        self.assertEqual([(f.module, f.path) for f in found], [("python", ".ci/modules/python.yml")])
        self.assertIn("declared more than once", found[0].message)

    def test_duplicate_component_name_within_a_module_is_core_005(self):
        repo = modules_repo({"node": [{"id": "a", "name": "Same", "path": "."}, {"id": "b", "name": "Same", "path": "."}]})
        found = [f for f in build_plan(repo, drift=False).findings if f.code == "CIK-CORE-005"]
        self.assertEqual([(f.module, f.path) for f in found], [("node", ".ci/modules/node.yml")])
        self.assertIn("name Same is used by more than one component", found[0].message)

    def test_schema_rejects_unsafe_paths_and_empty_versions(self):
        cases = (
            ("python", {"path": "../x"}), ("python", {"path": "a/../b"}), ("python", {"path": "a/*"}), ("python", {"python_version": ""}),
            ("node", {"path": ".."}), ("node", {"node_version": ""}),
            ("java", {"path": "../x"}),
            ("docker", {"context": "../x"}), ("docker", {"context": "a?"}),
        )
        for module, bad in cases:
            with self.subTest(module=module, bad=bad):
                base = {"id": "a"} if module == "docker" else {"id": "a", "name": "A", "path": "."}
                if module == "java":
                    base["java_version"] = "21"
                repo = modules_repo({module: [{**base, **bad}]})
                self.assertEqual(codes(build_plan(repo, drift=False)), ["CIK-CORE-004"])

    def test_java_test_modules_are_encoded_with_artifact_names(self):
        modules = [{"id": "core", "module": ":core", "results": "core/build/allure-results"}, {"id": "it", "module": ":it", "test_command": "./gradlew :it:check"}]
        plan = build_plan(modules_repo({"java": [{**JAVA_BASE, "test_modules": modules}]}), drift=False)
        self.assertEqual(plan.findings, [])
        self.assertEqual(json.loads(plan.matrices["java"][0]["test_modules"]), [
            {"id": "core", "module": ":core", "test_command": "", "results": "core/build/allure-results", "artifact": "allure-results-gw-core"},
            {"id": "it", "module": ":it", "test_command": "./gradlew :it:check", "results": "", "artifact": ""},
        ])

    def test_java_without_test_modules_encodes_empty_string(self):
        plan = build_plan(modules_repo({"java": [JAVA_BASE]}), drift=False)
        self.assertEqual(plan.matrices["java"][0]["test_modules"], "")

    def test_test_modules_forbid_component_test_fields(self):
        for key, value in (("test_command", "x"), ("upload_test_artifacts", True), ("test_artifact_name", "x"), ("test_artifact_path", "x")):
            with self.subTest(key=key):
                component = {**JAVA_BASE, "test_modules": [{"id": "core", "module": ":core"}], key: value}
                self.assertEqual(codes(build_plan(modules_repo({"java": [component]}), drift=False)), ["CIK-CORE-004"])

    def test_test_modules_schema_rejects_bad_items(self):
        cases = ([], [{"id": "1x", "module": ":a"}], [{"id": "a"}], [{"id": "a", "module": "a b"}],
                 [{"id": "a", "module": ":a", "results": "../x"}], [{"id": "a", "module": ":a", "extra": 1}],
                 [{"id": "a", "module": ":m\n"}], [{"id": "a", "module": ":a", "results": "r\n/etc"}],
                 [{"id": "a", "module": ":a", "test_command": "./gradlew x\necho y"}],
                 [{"id": "a", "module": ":a", "test_command": "./gradlew x\r"}])
        for bad in cases:
            with self.subTest(bad=bad):
                repo = modules_repo({"java": [{**JAVA_BASE, "test_modules": bad}]})
                self.assertEqual(codes(build_plan(repo, drift=False)), ["CIK-CORE-004"])

    def test_test_modules_schema_accepts_single_line_fields(self):
        good = [{"id": "a", "module": ":core", "results": "engine/core/build/allure-results",
                 "test_command": "./gradlew :core:test --console=plain"}]
        repo = modules_repo({"java": [{**JAVA_BASE, "test_modules": good}]})
        self.assertEqual(codes(build_plan(repo, drift=False)), [])

    def test_duplicate_test_module_id_is_core_005(self):
        modules = [{"id": "core", "module": ":a"}, {"id": "core", "module": ":b"}]
        plan = build_plan(modules_repo({"java": [{**JAVA_BASE, "test_modules": modules}]}), drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-005"])
        self.assertIn("test module id core", plan.findings[0].message)

    def test_module_artifact_colliding_with_other_component_is_core_005(self):
        java = {**JAVA_BASE, "test_modules": [{"id": "core", "module": ":core", "results": "r"}]}
        py = {"id": "py", "name": "Py", "path": ".", "upload_test_artifacts": True, "test_artifact_name": "allure-results-gw-core"}
        plan = build_plan(modules_repo({"java": [java], "python": [py]}), drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-005"])

    def test_default_artifact_names_differ_per_language(self):
        # regression guard: java and python defaults must not be treated as the same name
        java = {**JAVA_BASE, "upload_test_artifacts": True}
        py = {"id": "py", "name": "Py", "path": ".", "upload_test_artifacts": True}
        self.assertEqual(build_plan(modules_repo({"java": [java], "python": [py]}), drift=False).findings, [])

    def test_two_python_components_with_default_artifact_name_is_core_005(self):
        py = [{"id": f"p{i}", "name": f"P{i}", "path": ".", "upload_test_artifacts": True} for i in (1, 2)]
        self.assertEqual(codes(build_plan(modules_repo({"python": py}), drift=False)), ["CIK-CORE-005"])

    def test_overlong_module_artifact_is_core_013(self):
        java = {**JAVA_BASE, "id": "c" * 64, "test_modules": [{"id": "m" * 64, "module": ":m", "results": "r"}]}
        self.assertEqual(codes(build_plan(modules_repo({"java": [java]}), drift=False)), ["CIK-CORE-013"])

    def test_more_than_50_allure_artifacts_is_core_013_only_with_allure(self):
        java = {**JAVA_BASE, "test_modules": [{"id": f"m{i}", "module": f":m{i}", "results": "r"} for i in range(51)]}
        self.assertEqual(build_plan(modules_repo({"java": [java]}), drift=False).findings, [])
        repo = modules_repo({"java": [java]})
        (repo / ".copier-answers.allure.yml").write_text("module: allure\n")
        (repo / ".ci/modules/allure.yml").write_text("schema_version: 1\n")
        self.assertEqual(codes(build_plan(repo, drift=False)), ["CIK-CORE-013"])

    def test_numeric_version_is_core_004(self):
        repo = modules_repo({"node": [{"id": "web", "name": "Web", "path": ".", "node_version": 24}]})
        self.assertEqual(codes(build_plan(repo, drift=False)), ["CIK-CORE-004"])

    def test_valid_core_java_repo_has_no_findings(self):
        plan = build_plan(rendered_repo("core", "java"), drift=False)
        self.assertEqual(plan.findings, [])
        self.assertEqual(plan.modules, ["core", "java"])
        self.assertEqual(plan.matrices["java"][0]["id"], "app-java")
        self.assertNotIn("core", plan.matrices)

    def test_discover_ignores_legacy_answers(self):
        repo = rendered_repo("core")
        (repo / ".copier-answers.yml").write_text("module: legacy\n")
        answers, declarations = discover(repo)
        self.assertEqual(list(answers), ["core"])
        self.assertEqual(list(declarations), ["core"])

    def test_missing_declaration_is_cik_core_002(self):
        repo = rendered_repo("core", "java")
        (repo / ".ci/modules/java.yml").unlink()
        self.assertEqual(codes(build_plan(repo, drift=False)), ["CIK-CORE-002"])

    def test_missing_answers_is_cik_core_002(self):
        repo = rendered_repo("core", "java")
        (repo / ".copier-answers.java.yml").unlink()
        self.assertEqual(codes(build_plan(repo, drift=False)), ["CIK-CORE-002"])

    def test_unparseable_or_non_mapping_declaration_is_cik_core_004(self):
        for text in ("a: [", "- 1\n- 2\n"):
            with self.subTest(text=text):
                self.assertEqual(codes(build_plan(repo_with_java_decl(text), drift=False)), ["CIK-CORE-004"])

    def test_directory_or_broken_symlink_declaration_is_cik_core_004(self):
        for kind in ("dir", "symlink"):
            with self.subTest(kind=kind):
                repo = rendered_repo("core", "java")
                target = repo / ".ci/modules/java.yml"
                target.unlink()
                if kind == "dir":
                    target.mkdir()
                else:
                    target.symlink_to(repo / "missing.yml")
                plan = build_plan(repo, drift=False)
                self.assertEqual(codes(plan), ["CIK-CORE-004"])
                self.assertIn("cannot read declaration", plan.findings[0].message)

    def test_schema_violation_is_cik_core_004(self):
        self.assertEqual(codes(build_plan(repo_with_java_decl("schema_version: 1\ncomponents: []\n"), drift=False)), ["CIK-CORE-004"])

    def test_unknown_schema_version_is_cik_core_001(self):
        self.assertEqual(codes(build_plan(repo_with_java_decl("schema_version: 99\ncomponents: []\n"), drift=False)), ["CIK-CORE-001"])

    def test_unknown_module_is_cik_core_001(self):
        repo = rendered_repo("core")
        (repo / ".copier-answers.foo.yml").write_text("module: foo\n")
        plan = build_plan(repo, drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-001"])
        self.assertIn("module foo is not supported by this ci-kit", plan.findings[0].message)

    def test_java_without_core_is_cik_core_003(self):
        self.assertEqual(codes(build_plan(rendered_repo("java"), drift=False)), ["CIK-CORE-003"])

    def test_broken_core_declaration_also_fails_java_requires(self):
        repo = rendered_repo("core", "java")
        (repo / ".ci/modules/core.yml").write_text("a: [")
        plan = build_plan(repo, drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-004", "CIK-CORE-003"])

    def test_labels_requires_core(self):
        plan = build_plan(rendered_repo("labels"), drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-003"])

    def test_core_with_labels_has_no_findings_and_no_matrix(self):
        plan = build_plan(rendered_repo("core", "labels"), drift=False)
        self.assertEqual(plan.findings, [])
        self.assertEqual(plan.modules, ["core", "labels"])
        self.assertNotIn("labels", plan.matrices)


    def test_core_012_toolkit_mismatch(self):
        repo = rendered_repo("core", "allure")
        self.assertEqual(codes(build_plan(repo, drift=False)), [])
        answers = repo / ".copier-answers.allure.yml"
        answers.write_text(answers.read_text().replace("toolkit_version: v99.0.0", "toolkit_version: v98.0.0"))
        plan = build_plan(repo, drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-012"])
        self.assertEqual(plan.findings[0].module, "allure")
        self.assertEqual(plan.findings[0].path, ".copier-answers.allure.yml")
        self.assertIn("v98.0.0", plan.findings[0].message)
        self.assertIn("v99.0.0", plan.findings[0].message)

    def test_core_012_commit_mismatch(self):
        repo = rendered_repo("core", "java")
        answers = repo / ".copier-answers.java.yml"
        answers.write_text(answers.read_text().replace("_commit: v99.0.0", "_commit: v98.0.0"))
        plan = build_plan(repo, drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-012"])
        self.assertEqual(plan.findings[0].module, "java")
        self.assertIn("_commit", plan.findings[0].message)

    def test_core_030_when_area_not_handed_off(self):
        repo = rendered_repo("core")
        for handed_off, expected in (
            ("[validate, base, security, release, allure]", ["renovate"]),
            ("[]", ["validate", "base", "security", "release", "allure", "renovate"]),
            ("validate", ["validate", "base", "security", "release", "allure", "renovate"]),
        ):
            with self.subTest(handed_off=handed_off):
                (repo / ".copier-answers.yml").write_text(f"_src_path: gh:quokkify/ci-kit\nhanded_off: {handed_off}\n")
                found = [f for f in build_plan(repo, drift=False).findings if f.code == "CIK-CORE-030"]
                self.assertEqual([(f.module, f.path) for f in found], [("legacy", ".copier-answers.yml")])
                self.assertIn("legacy answers still render files", found[0].message)
                self.assertIn(", ".join(expected), found[0].message)

    def test_no_core_030_when_every_area_is_handed_off_or_no_legacy_answers(self):
        repo = rendered_repo("core")
        self.assertNotIn("CIK-CORE-030", codes(build_plan(repo, drift=False)))
        (repo / ".copier-answers.yml").write_text(
            "_src_path: gh:quokkify/ci-kit\nhanded_off: [validate, base, security, release, allure, renovate]\n"
        )
        self.assertNotIn("CIK-CORE-030", codes(build_plan(repo, drift=False)))


def allure_repo(declarations: dict[str, list[dict]], source: str | None) -> Path:
    repo = modules_repo(declarations)
    answers = "module: allure\n" + (f"allure_source: {source}\n" if source else "")
    (repo / ".copier-answers.allure.yml").write_text(answers)
    (repo / ".ci/modules/allure.yml").write_text("schema_version: 1\n")
    return repo


def upload_fields(entry: dict) -> tuple:
    return entry["upload_test_artifacts"], entry["test_artifact_name"], entry["test_artifact_path"]


class AllureComponentDefaultTests(unittest.TestCase):
    def test_component_mode_uploads_allure_results_by_default_per_language(self):
        repo = allure_repo({
            "java": [JAVA_BASE],
            "python": [{"id": "py", "name": "Py", "path": "."}],
            "node": [{"id": "web", "name": "Web", "path": "."}],
        }, "component")
        plan = build_plan(repo, drift=False)
        self.assertEqual(plan.findings, [])
        self.assertEqual(upload_fields(plan.matrices["java"][0]), (True, "allure-results-gw", "build/allure-results"))
        self.assertEqual(upload_fields(plan.matrices["python"][0]), (True, "allure-results-py", "allure-results"))
        self.assertEqual(upload_fields(plan.matrices["node"][0]), (True, "allure-results-web", "allure-results"))

    def test_java_default_path_follows_build_tool(self):
        cases = (
            ({"build_tool": "auto"}, None, "build/allure-results"),
            ({"build_tool": "maven"}, None, "target/allure-results"),
            ({"build_tool": "gradle"}, "pom.xml", "build/allure-results"),
            ({}, "pom.xml", "target/allure-results"),
            ({}, "build.gradle.kts", "build/allure-results"),
        )
        for extra, marker, expected in cases:
            with self.subTest(extra=extra, marker=marker):
                repo = allure_repo({"java": [{**JAVA_BASE, "path": "svc", **extra}]}, "component")
                (repo / "svc").mkdir()
                if marker:
                    (repo / "svc" / marker).write_text("")
                self.assertEqual(build_plan(repo, drift=False).matrices["java"][0]["test_artifact_path"], expected)

    def test_explicit_upload_settings_are_kept(self):
        explicit = {"upload_test_artifacts": True, "test_artifact_name": "allure-results-custom", "test_artifact_path": "out/allure"}
        cases = (
            ({"upload_test_artifacts": False}, (False, "python-test-artifacts", "test-results")),
            ({"upload_test_artifacts": True}, (True, "python-test-artifacts", "test-results")),
            (explicit, (True, "allure-results-custom", "out/allure")),
        )
        for extra, expected in cases:
            with self.subTest(extra=extra):
                repo = allure_repo({"python": [{"id": "py", "name": "Py", "path": ".", **extra}]}, "component")
                self.assertEqual(upload_fields(build_plan(repo, drift=False).matrices["python"][0]), expected)

    def test_non_allure_artifact_name_is_left_untouched(self):
        cases = (
            ({"test_artifact_name": "junit-py"}, (False, "junit-py", "test-results")),
            ({"test_artifact_name": "allure-results-py-unit"}, (True, "allure-results-py-unit", "allure-results")),
        )
        for extra, expected in cases:
            with self.subTest(extra=extra):
                repo = allure_repo({"python": [{"id": "py", "name": "Py", "path": ".", **extra}]}, "component")
                self.assertEqual(upload_fields(build_plan(repo, drift=False).matrices["python"][0]), expected)

    def test_no_default_upload_when_tests_disabled_or_test_modules(self):
        repo = allure_repo({
            "python": [{"id": "py", "name": "Py", "path": ".", "run_tests": False}],
            "java": [{**JAVA_BASE, "test_modules": [{"id": "core", "module": ":core", "results": "r"}]}],
        }, "component")
        plan = build_plan(repo, drift=False)
        self.assertEqual(plan.findings, [])
        self.assertEqual(upload_fields(plan.matrices["python"][0]), (False, "python-test-artifacts", "test-results"))
        self.assertEqual(upload_fields(plan.matrices["java"][0]), (False, "java-test-artifacts", "test-results"))

    def test_external_mode_and_repos_without_allure_keep_workflow_defaults(self):
        declarations = {"python": [{"id": "py", "name": "Py", "path": "."}]}
        for repo in (modules_repo(declarations), allure_repo(declarations, "external"), allure_repo(declarations, None)):
            with self.subTest(repo=repo):
                self.assertEqual(upload_fields(build_plan(repo, drift=False).matrices["python"][0]), (False, "python-test-artifacts", "test-results"))

    def test_default_artifacts_count_toward_collisions(self):
        java = {**JAVA_BASE, "test_modules": [{"id": "core", "module": ":core", "results": "r"}]}
        py = {"id": "gw-core", "name": "Py", "path": "."}
        plan = build_plan(allure_repo({"java": [java], "python": [py]}, "component"), drift=False)
        self.assertEqual(codes(plan), ["CIK-CORE-005"])


class CliTests(unittest.TestCase):
    def run_cli(self, *argv: str, env: dict | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_doctor_exit_code_and_annotation_format(self):
        repo = rendered_repo("core", "java")
        self.assertEqual(self.run_cli("doctor", "--repo", str(repo), "--template-src", str(shared_template_repo()))[0], 0)
        (repo / ".ci/modules/java.yml").unlink()
        code, out, _ = self.run_cli("doctor", "--repo", str(repo), "--template-src", str(shared_template_repo()), env={"GITHUB_ACTIONS": ""})
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^CIK-CORE-002 java \.ci/modules/java\.yml: .+ \(docs/errors/CIK-CORE-002\.md\)$")
        code, out, _ = self.run_cli("doctor", "--repo", str(repo), "--template-src", str(shared_template_repo()), env={"GITHUB_ACTIONS": "true"})
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("::error title=CIK-CORE-002::java: "))

    def test_annotation_escapes_percent_and_newlines(self):
        from ci_kit.plan import Finding
        from ci_kit.cli import format_finding

        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            line = format_finding(Finding("CIK-CORE-004", "ja,va", "100%\nbad\r::error::x"))
        self.assertEqual(line, "::error title=CIK-CORE-004::ja,va: 100%25%0Abad%0D::error::x")
        self.assertNotIn("\n", line)

    def test_plan_annotations_go_to_stdout(self):
        repo = rendered_repo("java")
        _, out, err = self.run_cli("plan", "--repo", str(repo), env={"GITHUB_ACTIONS": "true"})
        self.assertIn("::error title=CIK-CORE-003::", out)
        self.assertEqual(err, "")

    def test_plan_writes_compact_github_output(self):
        repo = rendered_repo("core", "java")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out"
            code, _, _ = self.run_cli("plan", "--repo", str(repo), "--template-src", str(shared_template_repo()), "--github-output", str(target))
            lines = target.read_text().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], 'modules=["core","java"]')
        entry = json.loads(lines[1].removeprefix("java="))[0]
        self.assertEqual({key: entry[key] for key in ("id", "name", "path", "java_version")}, {"id": "app-java", "name": "Application Java", "path": ".", "java_version": "21"})
        self.assertEqual(set(entry), {"id", "name", "path", *module_fields("java")})

    def test_plan_outputs_every_matrix(self):
        repo = rendered_repo("core", "python")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out"
            code, _, _ = self.run_cli("plan", "--repo", str(repo), "--template-src", str(shared_template_repo()), "--github-output", str(target))
            pairs = [line.split("=", 1) for line in target.read_text().splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([key for key, _ in pairs], ["modules", "java", "python", "node", "docker", "codeql", "codes", "commits"])
        lines = dict(pairs)
        self.assertEqual(lines["codeql"], '["actions","python"]')
        self.assertEqual([entry["id"] for entry in json.loads(lines["python"])], ["app-python"])
        self.assertEqual(json.loads(lines["node"]), [])
        self.assertEqual(json.loads(lines["docker"]), [])
        self.assertEqual(json.loads(lines["java"]), [])
        self.assertEqual(lines["codes"], "[]")

    def test_plan_outputs_codeql_languages(self):
        repo = rendered_repo("core", "java", "node")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out"
            code, _, _ = self.run_cli("plan", "--repo", str(repo), "--template-src", str(shared_template_repo()), "--github-output", str(target))
            lines = dict(line.split("=", 1) for line in target.read_text().splitlines())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(lines["codeql"]), ["actions", "javascript-typescript", "java-kotlin"])

    def test_plan_outputs_codeql_actions_only_without_language_modules(self):
        repo = rendered_repo("core")
        code, out, _ = self.run_cli("plan", "--repo", str(repo), "--template-src", str(shared_template_repo()))
        self.assertEqual(code, 0)
        self.assertIn('codeql=["actions"]', out.splitlines())

    def test_plan_codeql_includes_discovered_but_unloaded_modules(self):
        repo = rendered_repo("core", "node")
        (repo / ".ci/modules/node.yml").write_text("schema_version: 99\n")
        (repo / ".copier-answers.java.yml").write_text("module: java\n")
        code, out, _ = self.run_cli("plan", "--repo", str(repo), "--no-drift")
        lines = dict(line.split("=", 1) for line in out.splitlines() if "=" in line and not line.startswith("::"))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(lines["modules"]), ["core"])
        self.assertEqual(json.loads(lines["node"]), [])
        self.assertEqual(json.loads(lines["codeql"]), ["actions", "javascript-typescript", "java-kotlin"])

    def test_plan_no_drift_skips_drift_render(self):
        repo = rendered_repo("core", "python")
        with mock.patch("ci_kit.drift.drift_findings", side_effect=AssertionError("drift rendered")):
            code, out, _ = self.run_cli("plan", "--repo", str(repo), "--no-drift")
        self.assertEqual(code, 0)
        self.assertIn('codeql=["actions","python"]', out.splitlines())

    def test_plan_writes_codes_and_commits_outputs(self):
        repo = rendered_repo("core", "java")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out"
            self.run_cli("plan", "--repo", str(repo), "--template-src", str(shared_template_repo()), "--github-output", str(target))
            lines = dict(line.split("=", 1) for line in target.read_text().splitlines())
        self.assertEqual(lines["codes"], "[]")
        commits = json.loads(lines["commits"])
        self.assertEqual(sorted(commits), ["core", "java"])
        self.assertTrue(all(isinstance(value, str) and value for value in commits.values()))
        self.assertEqual(lines["commits"], json.dumps(commits, separators=(",", ":")))

    def test_plan_codes_unique_in_first_seen_order_and_unreadable_answers_skipped(self):
        repo = rendered_repo("java")
        (repo / ".copier-answers.core.yml").write_text(":\n  - [")
        (repo / ".copier-answers.extra.yml").write_text("_commit: abc\n")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out"
            code, _, _ = self.run_cli("plan", "--repo", str(repo), "--github-output", str(target))
            lines = dict(line.split("=", 1) for line in target.read_text().splitlines())
        self.assertEqual(code, 1)
        found = json.loads(lines["codes"])
        self.assertEqual(found, list(dict.fromkeys(found)))
        self.assertIn("CIK-CORE-003", found)
        commits = json.loads(lines["commits"])
        self.assertNotIn("core", commits)
        self.assertEqual(commits.get("extra"), "abc")
        self.assertIn("java", commits)

    def test_plan_fails_on_findings(self):
        repo = rendered_repo("java")
        code, _, _ = self.run_cli("plan", "--repo", str(repo))
        self.assertEqual(code, 1)

    def test_update_and_doctor_refuse_core_030_before_touching_the_tree(self):
        repo = rendered_repo("core")
        (repo / ".copier-answers.yml").write_text("_src_path: gh:quokkify/ci-kit\nhanded_off: [validate]\n")
        before = {path: path.read_bytes() for path in repo.rglob("*") if path.is_file()}
        with mock.patch("ci_kit.update.subprocess.run", side_effect=AssertionError("must not run copier or git")):
            code, out, _ = self.run_cli("update", "--repo", str(repo), "--to", "v99.0.0", env={"GITHUB_ACTIONS": ""})
        self.assertEqual(code, 1)
        self.assertEqual([line.split()[0] for line in out.splitlines()], ["CIK-CORE-030"])
        self.assertEqual({path: path.read_bytes() for path in repo.rglob("*") if path.is_file()}, before)
        code, out, _ = self.run_cli("doctor", "--repo", str(repo), "--template-src", str(shared_template_repo()))
        self.assertEqual(code, 1)
        self.assertIn("CIK-CORE-030", out)

    def test_cli_has_no_migrate(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            main(["migrate", "--help"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("invalid choice: 'migrate'", err.getvalue())


if __name__ == "__main__":
    unittest.main()
