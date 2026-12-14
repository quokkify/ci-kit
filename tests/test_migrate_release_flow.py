from __future__ import annotations

import base64
import copy
import importlib.util
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest import TestCase, main
from unittest.mock import patch
from urllib.parse import parse_qsl, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("migrate_release_flow", ROOT / "scripts/migrate_release_flow.py")
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

TEST = ".github/workflows/test.yml"
DOCS = ".github/workflows/docs.yml"
VALIDATE = ".github/workflows/validate.yml"


def simple(**options: object) -> dict[str, object]:
    return {"release-type": "simple", "packages": {".": dict(options)}}


class ScanFiltersTest(TestCase):
    def test_pull_request_filter_on_main_blocks(self) -> None:
        self.assertEqual(
            module.scan_filters({TEST: "on:\n  pull_request:\n    branches: [main]\n"}),
            ([f"{TEST}: pull_request filters on main only"], []),
        )

    def test_pull_request_target_filter_on_main_blocks(self) -> None:
        blocking, notices = module.scan_filters({TEST: "on:\n  pull_request_target:\n    branches: [main]\n"})
        self.assertEqual((blocking, notices), ([f"{TEST}: pull_request_target filters on main only"], []))

    def test_dev_and_main_filters_pass(self) -> None:
        workflow = "on:\n  pull_request:\n    branches: [dev, main]\n  push:\n    branches: [dev, main]\n"
        self.assertEqual(module.scan_filters({TEST: workflow, VALIDATE: workflow}), ([], []))

    def test_single_string_branches_is_a_one_item_list(self) -> None:
        self.assertEqual(
            module.scan_filters({TEST: "on:\n  pull_request:\n    branches: main\n",
                                 DOCS: "on:\n  push:\n    branches: main\n"}),
            ([f"{TEST}: pull_request filters on main only"], [f"{DOCS}: push filters on main only"]),
        )

    def test_list_and_string_triggers_have_no_branch_filter(self) -> None:
        self.assertEqual(
            module.scan_filters({TEST: "on: [push, pull_request]\n", DOCS: "on: push\n"}),
            ([], []),
        )

    def test_generated_workflow_without_dev_blocks(self) -> None:
        blocking, notices = module.scan_filters({VALIDATE: "on:\n  push:\n    branches: [main]\n"})
        self.assertEqual(len(blocking), 1)
        self.assertIn(VALIDATE, blocking[0])
        self.assertIn("ci-kit template update", blocking[0])
        self.assertEqual(notices, [])

    def test_push_on_main_is_a_notice(self) -> None:
        self.assertEqual(
            module.scan_filters({DOCS: "on:\n  push:\n    branches: [main]\n"}),
            ([], [f"{DOCS}: push filters on main only"]),
        )

    def test_workflow_run_on_main_is_a_notice(self) -> None:
        workflow = "on:\n  workflow_run:\n    workflows: [CI]\n    branches: [main]\n"
        self.assertEqual(module.scan_filters({DOCS: workflow}), ([], [f"{DOCS}: workflow_run filters on main only"]))

    def test_branches_ignore_and_unfiltered_events_pass(self) -> None:
        workflow = "on:\n  pull_request:\n    branches-ignore: [main]\n  push:\n  workflow_dispatch:\n"
        self.assertEqual(module.scan_filters({TEST: workflow}), ([], []))

    def test_on_parsed_as_true_is_handled(self) -> None:
        # Unquoted ``on`` is YAML 1.1's boolean true under yaml.safe_load.
        workflow = "true:\n  pull_request:\n    branches: [main]\n"
        self.assertEqual(module.scan_filters({TEST: workflow}), ([f"{TEST}: pull_request filters on main only"], []))
        quoted = "'on':\n  pull_request:\n    branches: [main]\n"
        self.assertEqual(module.scan_filters({TEST: quoted}), ([f"{TEST}: pull_request filters on main only"], []))

    def test_release_workflow_and_keep_main_are_exempt(self) -> None:
        workflow = "on:\n  pull_request:\n    branches: [main]\n"
        self.assertEqual(
            module.scan_filters({module.RELEASE_WORKFLOW: workflow, ".github/workflows/pr-title.yml": workflow},
                                keep_main=[".github/workflows/pr-title.yml"]),
            ([], []),
        )

    def test_unreadable_workflow_blocks(self) -> None:
        for text in ("on: [", "name: no triggers\n", "on: 3\n", "- a list\n",
                     "on:\n  pull_request:\n    branches: {main: true}\n"):
            with self.subTest(text=text):
                blocking, notices = module.scan_filters({TEST: text})
                self.assertEqual(len(blocking), 1)
                self.assertTrue(blocking[0].startswith(f"{TEST}: "))
                self.assertIn("cannot read triggers", blocking[0])
                self.assertEqual(notices, [])


class DeriveReleaseAnswersTest(TestCase):
    def test_derives_the_ci_kit_config(self) -> None:
        config = json.loads((ROOT / "modules/release/template/.github/release-please/config.json.jinja").read_text())
        self.assertEqual(module.derive_release_answers(config, has_version_txt=False), {
            "release_flow": "branch",
            "release_bump_minor_pre_major": True,
            "release_types": ["feat", "fix", "deps", "perf", "refactor", "revert", "chore"],
            "release_version_files": [],
        })

    def test_version_txt_and_extra_files(self) -> None:
        config = simple(**{"extra-files": ["README.md", {"type": "generic", "path": "docs/configuration.md"}]})
        self.assertEqual(module.derive_release_answers(config, has_version_txt=True)["release_version_files"], [
            {"path": "version.txt", "kind": "plain"},
            {"path": "README.md", "kind": "annotated"},
            {"path": "docs/configuration.md", "kind": "annotated"},
        ])

    def test_absent_options_take_release_please_defaults(self) -> None:
        answers = module.derive_release_answers({"release-type": "simple", "packages": {".": {}}}, has_version_txt=False)
        self.assertIs(answers["release_bump_minor_pre_major"], False)
        self.assertEqual(answers["release_types"], ["feat", "fix", "perf", "revert"])

    def test_package_options_override_top_level(self) -> None:
        config = {
            "release-type": "maven",
            "bump-minor-pre-major": False,
            "changelog-sections": [{"type": "docs", "section": "Docs"}],
            "packages": {".": {"release-type": "simple", "bump-minor-pre-major": True,
                               "changelog-sections": [{"type": "feat", "section": "Features"}]}},
        }
        answers = module.derive_release_answers(config, has_version_txt=False)
        self.assertIs(answers["release_bump_minor_pre_major"], True)
        self.assertEqual(answers["release_types"], ["feat"])

    def test_duplicate_section_type_keeps_the_first(self) -> None:
        config = simple(**{"changelog-sections": [
            {"type": "feat", "section": "Features"},
            {"type": "fix", "section": "Fixes"},
            {"type": "feat", "section": "More features"},
        ]})
        self.assertEqual(module.derive_release_answers(config, has_version_txt=False)["release_types"], ["feat", "fix"])

    def test_derivation_refuses_what_it_cannot_express(self) -> None:
        cases = {
            "backend": {"release-type": "simple", "packages": {".": {}, "backend": {}}},
            "maven": {"release-type": "maven", "packages": {".": {}}},
            "package.json": simple(**{"extra-files": [{"type": "json", "path": "package.json", "jsonpath": "$.version"}]}),
        }
        for name, config in cases.items():
            with self.subTest(name=name), self.assertRaises(module.Refusal) as raised:
                module.derive_release_answers(config, has_version_txt=False)
            self.assertIn(name, str(raised.exception))

    def test_version_txt_in_extra_files_is_not_listed_twice(self) -> None:
        config = simple(**{"extra-files": ["version.txt", "README.md", "README.md"]})
        self.assertEqual(module.derive_release_answers(config, has_version_txt=True)["release_version_files"], [
            {"path": "version.txt", "kind": "plain"},
            {"path": "README.md", "kind": "annotated"},
        ])

    def test_derivation_refuses_a_glob_extra_file(self) -> None:
        config = simple(**{"extra-files": [{"type": "generic", "path": "docs/**/*.md", "glob": True}]})
        with self.assertRaises(module.Refusal) as raised:
            module.derive_release_answers(config, has_version_txt=False)
        self.assertIn("docs/**/*.md", str(raised.exception))

    def test_derivation_refuses_another_version_file(self) -> None:
        configs = {
            "top level": {"release-type": "simple", "version-file": "VERSION", "packages": {".": {}}},
            "package": simple(**{"version-file": "VERSION"}),
        }
        for form, config in configs.items():
            with self.subTest(form=form), self.assertRaises(module.Refusal) as raised:
                module.derive_release_answers(config, has_version_txt=False)
            self.assertIn("'VERSION'", str(raised.exception))

    def test_version_file_naming_version_txt_is_accepted(self) -> None:
        answers = module.derive_release_answers(simple(**{"version-file": "version.txt"}), has_version_txt=True)
        self.assertEqual(answers["release_version_files"], [{"path": "version.txt", "kind": "plain"}])

    def test_derivation_refuses_a_structured_string_extra_file(self) -> None:
        for path in ("package.json", "chart/Chart.yaml", "Cargo.toml", "pom.xml", "x.YML"):
            with self.subTest(path=path), self.assertRaises(module.Refusal) as raised:
                module.derive_release_answers(simple(**{"extra-files": [path]}), has_version_txt=False)
            self.assertIn(repr(path), str(raised.exception))
            self.assertIn("version field", str(raised.exception))
        with self.subTest(path="generic package.json"):
            config = simple(**{"extra-files": [{"type": "generic", "path": "package.json"}]})
            self.assertEqual(module.derive_release_answers(config, has_version_txt=False)["release_version_files"],
                             [{"path": "package.json", "kind": "annotated"}])

    def test_refuses_an_extra_file_path_copier_rejects(self) -> None:
        for path in ("../outside.md", "/README.md", "docs\\guide.md", "a\nb.md", ""):
            with self.subTest(path=path), self.assertRaises(module.Refusal) as raised:
                module.derive_release_answers(simple(**{"extra-files": [path]}), has_version_txt=False)
            self.assertIn(repr(path), str(raised.exception))

    def test_refuses_section_types_copier_rejects(self) -> None:
        hidden_only = simple(**{"changelog-sections": [{"type": "docs", "section": "Docs", "hidden": True}]})
        with self.assertRaises(module.Refusal) as raised:
            module.derive_release_answers(hidden_only, has_version_txt=False)
        self.assertIn("no visible", str(raised.exception))
        bad_type = simple(**{"changelog-sections": [{"type": "Feat", "section": "Features"}]})
        with self.assertRaises(module.Refusal) as raised:
            module.derive_release_answers(bad_type, has_version_txt=False)
        self.assertIn("'Feat'", str(raised.exception))


class CliTest(TestCase):
    def setUp(self) -> None:
        environment = {key: value for key, value in os.environ.items() if key != "GITHUB_ACTIONS"}
        patcher = patch.dict(os.environ, environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cli_guards(self) -> None:
        for argv in (["--repo", "acme"],
                     ["--repo", "acme/widget", "--baseline-tag", "v1.0.0"],
                     ["--repo", "acme/widget", "--baseline-from", "assets-v1.0.0"],
                     ["--repo", "acme/widget", "--baseline-tag", "1.0", "--baseline-from", "x"],
                     ["--repo", "acme/widget", "--legacy-ruleset", "abc"]):
            with self.subTest(argv=argv), patch("sys.stderr", new_callable=io.StringIO), \
                    self.assertRaises(SystemExit) as raised:
                module.main(argv)
            self.assertEqual(raised.exception.code, 2)

        os.environ.pop("GH_TOKEN", None)
        os.environ.pop("GITHUB_TOKEN", None)
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(module.main(["--repo", "acme/widget", "--apply", "--rollback"]), 2)
        self.assertIn("ERROR: set GH_TOKEN or GITHUB_TOKEN", stderr.getvalue())

    def test_valid_arguments_with_a_token_pass_validation(self) -> None:
        os.environ["GH_TOKEN"] = "test-token"
        argv = ["--repo", "acme/widget", "--check", "Validate / test", "--check", "CodeQL / analyze",
                "--checks-revision", "0123456789abcdef0123456789abcdef01234567", "--legacy-ruleset", "42",
                "--keep-main", ".github/workflows/pr-title.yml", "--close-release-please",
                "--baseline-tag", "v0.21.1", "--baseline-from", "assets-v0.21.1"]
        calls: list[tuple[str, Any, bool]] = []

        def fake_migrate(client: Any, repo: str, options: Any, *, apply: bool) -> Any:
            calls.append((repo, options, apply))
            return module.Report()

        with patch.object(module, "migrate", fake_migrate), patch.object(module, "GitHubClient", lambda token: None), \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(module.main(argv), 0)
        self.assertEqual(calls, [("acme/widget", module.Options(
            checks=("Validate / test", "CodeQL / analyze"),
            checks_revision="0123456789abcdef0123456789abcdef01234567", legacy_ruleset=42,
            keep_main=(".github/workflows/pr-title.yml",), close_release_please=True,
            baseline_tag="v0.21.1", baseline_from="assets-v0.21.1"), False)])


REPO = "acme/widgets"
PREFIX = f"/repos/{REPO}"
# Measured: GitHub rejects a COMMIT_OR_PR_TITLE squash title sent without a message, and a pair outside this list.
SQUASH_PAIRS = {("PR_TITLE", "PR_BODY"), ("PR_TITLE", "BLANK"), ("PR_TITLE", "COMMIT_MESSAGES"),
                ("COMMIT_OR_PR_TITLE", "COMMIT_MESSAGES")}
MAIN_SHA = "a" * 40
GUARD = "Release guard / verify"
GENERATED = "on:\n  pull_request:\n    branches: [dev, main]\n  push:\n    branches: [dev, main]\n"
TEMPLATE_CONFIG = (ROOT / "modules/release/template/.github/release-please/config.json.jinja").read_text()
CI_KIT_ANSWERS = {
    "release_flow": "branch",
    "release_bump_minor_pre_major": True,
    "release_types": ["feat", "fix", "deps", "perf", "refactor", "revert", "chore"],
    "release_version_files": [],
}


def legacy_ruleset(identifier: int, name: str = "main", *, approvals: int = 0,
                   extra_rules: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "id": identifier, "name": name, "target": "branch", "enforcement": "active",
        "source_type": "Repository", "source": REPO,
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "pull_request", "parameters": {"required_approving_review_count": approvals}},
            {"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": "Validate"}],
                "strict_required_status_checks_policy": True}},
            *({"type": rule} for rule in extra_rules),
        ],
        "bypass_actors": [],
    }


class FakeGitHub:
    """In-memory GitHub serving exactly the endpoints the migration and reconcile() use."""

    def __init__(self, *, flow: str = "release-please") -> None:
        self.repo: dict[str, Any] = {
            "full_name": REPO, "default_branch": "main",
            "allow_merge_commit": True, "allow_squash_merge": True, "allow_rebase_merge": True,
            "allow_auto_merge": False, "delete_branch_on_merge": True,
            "merge_commit_title": "PR_TITLE", "merge_commit_message": "PR_BODY",
            "squash_merge_commit_title": "PR_TITLE", "squash_merge_commit_message": "BLANK",
        }
        self.refs: dict[str, dict[str, str]] = {"heads/main": {"sha": MAIN_SHA, "type": "commit"}}
        self.tag_objects: dict[str, dict[str, str]] = {}
        self.rulesets: dict[int, dict[str, Any]] = {7: legacy_ruleset(7)}
        self.next_ruleset_id = 100
        self.pulls: dict[int, dict[str, Any]] = {}
        self.add_pull(1, "feat/x")
        answers = f"_src_path: gh:quokkify/ci-kit\nrelease_flow: {flow}\n"
        self.contents: dict[str, dict[str, str]] = {"main": {
            ".github/workflows/validate.yml": GENERATED,
            ".github/workflows/codeql.yml": GENERATED,
            module.RELEASE_WORKFLOW: "on:\n  push:\n    branches: [main]\n",
            ".copier-answers.release.yml": answers,
        }}
        if flow != "branch":
            self.contents["main"][".github/release-please/config.json"] = TEMPLATE_CONFIG
        self.check_runs: dict[str, list[str]] = {MAIN_SHA: ["Validate"]}
        self.runs: list[dict[str, str]] = []
        self.compare_status: str | None = None
        self.readback_enforcement: dict[str, str] = {}
        self.fail_once: set[tuple[str, str]] = set()
        self.compare: dict[str, str] = {}
        self.on_mutation: Any = None
        self.calls: list[tuple[str, str, Any]] = []
        # GitHub serves the old values for a while after a PATCH: path -> GET answers that stay stale.
        self.read_lag: dict[str, int] = {}
        self.stale: dict[str, list[Any]] = {}
        self.patch_ignores: set[str] = set()

    def add_pull(self, number: int, head: str, base: str = "main", *, head_repo: str = REPO) -> None:
        self.pulls[number] = {"number": number, "state": "open", "head": {"ref": head, "repo": {"full_name": head_repo}},
                              "base": {"ref": base}}

    def ruleset_named(self, name: str) -> list[dict[str, Any]]:
        return [item for item in self.rulesets.values() if item["name"] == name]

    def mutations(self) -> list[tuple[str, str, Any]]:
        return [call for call in self.calls if call[0] != "GET"]

    @staticmethod
    def _missing(path: str) -> Exception:
        return module.ReconcileError(f"GitHub API GET {path} failed with HTTP 404", status=404)

    @staticmethod
    def _page(items: list[Any], query: dict[str, str]) -> list[Any]:
        size, page = int(query.get("per_page", "30")), int(query.get("page", "1"))
        return items[(page - 1) * size:page * size]

    def _snapshot(self, path: str) -> Any:
        if path == PREFIX:
            return dict(self.repo)
        return copy.deepcopy(self.pulls[int(path.rsplit("/", 1)[1])])

    def request(self, method: str, path: str, payload: Any = None) -> Any:
        stale = self.stale.get(path)
        if method == "GET" and stale is not None and stale[0] > 0:
            self.calls.append((method, path, None))
            stale[0] -= 1
            return copy.deepcopy(stale[1])
        before = self._snapshot(path) if method == "PATCH" and self.read_lag.get(path) else None
        result = self._request(method, path, payload)
        if before is not None:
            self.stale[path] = [self.read_lag[path], before]
        if method != "GET" and self.on_mutation is not None:
            self.on_mutation(method, path)
        return result

    def _request(self, method: str, path: str, payload: Any = None) -> Any:
        self.calls.append((method, path, copy.deepcopy(payload)))
        if (method, path) in self.fail_once:
            self.fail_once.discard((method, path))
            raise module.ReconcileError(f"GitHub API {method} {path} failed with HTTP 500", status=500)
        split = urlsplit(path)
        query = dict(parse_qsl(split.query))
        if not split.path.startswith(PREFIX):
            raise AssertionError(f"unexpected request {method} {path}")
        rest = [unquote(part) for part in split.path[len(PREFIX):].split("/")[1:]]
        route = (method, *rest[:2])
        if rest == []:
            if method == "PATCH":
                pair = (payload.get("squash_merge_commit_title"), payload.get("squash_merge_commit_message"))
                unpaired = pair == ("COMMIT_OR_PR_TITLE", None) and "squash_merge_commit_message" not in payload
                if unpaired or (None not in pair and pair not in SQUASH_PAIRS):
                    raise module.ReconcileError("invalid_squash_commit_setting_combo", status=422)
                self.repo.update({key: value for key, value in payload.items() if key not in self.patch_ignores})
            if method in ("GET", "PATCH"):
                return dict(self.repo)
        elif route[:2] == ("GET", "contents"):
            return self._contents("/".join(rest[1:]), query["ref"], path)
        elif rest == ["pulls"] and method == "GET" and query.get("state") == "open":
            items = [copy.deepcopy(pr) for _, pr in sorted(self.pulls.items()) if pr["state"] == "open"]
            return self._page(items, query)
        elif rest == ["pulls"] and method == "POST":
            number = max(self.pulls, default=0) + 1
            self.add_pull(number, payload["head"], payload["base"])
            self.pulls[number]["title"] = payload["title"]
            return copy.deepcopy(self.pulls[number])
        elif rest[:1] == ["pulls"] and len(rest) == 2:
            pull = self.pulls[int(rest[1])]
            if method == "PATCH":
                if "state" in payload:
                    pull["state"] = payload["state"]
                if "base" in payload:
                    pull["base"] = {"ref": payload["base"]}
            if method in ("GET", "PATCH"):
                return copy.deepcopy(pull)
        elif route == ("GET", "git", "matching-refs"):
            prefix = "/".join(rest[2:]).removeprefix("refs/")
            items = [{"ref": f"refs/{name}", "object": dict(value)} for name, value in sorted(self.refs.items())
                     if name.startswith(prefix)]
            return self._page(items, query)
        elif route == ("GET", "git", "ref"):
            name = "/".join(rest[2:])
            if name not in self.refs:
                raise self._missing(path)
            return {"ref": f"refs/{name}", "object": dict(self.refs[name])}
        elif rest == ["git", "refs"] and method == "POST":
            name = payload["ref"].removeprefix("refs/")
            if name in self.refs:
                raise module.ReconcileError("Reference already exists", status=422)
            kind = "tag" if payload["sha"] in self.tag_objects else "commit"
            self.refs[name] = {"sha": payload["sha"], "type": kind}
            if name.startswith("heads/"):
                self.contents[name.removeprefix("heads/")] = dict(self.contents["main"])
            return {"ref": payload["ref"], "object": dict(self.refs[name])}
        elif route == ("DELETE", "git", "refs"):
            del self.refs["/".join(rest[2:])]
            return None
        elif route == ("GET", "git", "tags"):
            return {"sha": rest[2], "object": dict(self.tag_objects[rest[2]])}
        elif route == ("GET", "actions", "runs"):
            runs = [run for run in self.runs if run["status"] == query["status"] and query["branch"] == "main"]
            return {"total_count": len(runs), "workflow_runs": runs}
        elif route[:2] == ("GET", "commits") and len(rest) == 2:
            return {"sha": self.refs[f"heads/{rest[1]}"]["sha"]}
        elif route[:2] == ("GET", "commits") and rest[2:] == ["check-runs"]:
            names = self.check_runs.get(rest[1], []) if query.get("page") == "1" else []
            return {"total_count": len(self.check_runs.get(rest[1], [])), "check_runs": [{"name": n} for n in names]}
        elif route[:2] == ("GET", "commits") and rest[2:] == ["statuses"]:
            return []
        elif route[:2] == ("GET", "compare") and len(rest) == 2:
            base, _, head = rest[1].partition("...")
            if rest[1] in self.compare:
                return {"status": self.compare[rest[1]]}
            if rest[1] == "dev...main" and self.compare_status is not None:
                return {"status": self.compare_status}
            if self.refs[f"heads/{base}"]["sha"] == self.refs[f"heads/{head}"]["sha"]:
                return {"status": "identical"}
            return {"status": "behind" if base == "dev" else "ahead"}
        elif rest == ["rulesets"] and method == "GET":
            items = [{key: item[key] for key in ("id", "name", "target", "enforcement", "source_type", "source")}
                     for _, item in sorted(self.rulesets.items())]
            return self._page(items, query)
        elif rest == ["rulesets"] and method == "POST":
            identifier, self.next_ruleset_id = self.next_ruleset_id, self.next_ruleset_id + 1
            stored = {**copy.deepcopy(payload), "id": identifier, "source_type": "Repository", "source": REPO,
                      "bypass_actors": payload.get("bypass_actors", [])}
            stored["enforcement"] = self.readback_enforcement.get(payload["name"], payload["enforcement"])
            self.rulesets[identifier] = stored
            return copy.deepcopy(stored)
        elif rest[:1] == ["rulesets"] and len(rest) == 2:
            identifier = int(rest[1])
            if identifier not in self.rulesets:
                raise self._missing(path)
            if method == "PUT":
                self.rulesets[identifier].update(copy.deepcopy(payload))
            if method in ("GET", "PUT"):
                return copy.deepcopy(self.rulesets[identifier])
        raise AssertionError(f"unexpected request {method} {path}")

    def _contents(self, name: str, ref: str, path: str) -> Any:
        files = self.contents.get(ref)
        if files is None:
            raise self._missing(path)
        if name in files:
            return {"type": "file", "path": name, "encoding": "base64",
                    "content": base64.encodebytes(files[name].encode()).decode()}
        children = sorted({key[len(name) + 1:].split("/")[0] for key in files if key.startswith(name + "/")})
        if not children:
            raise self._missing(path)
        return [{"type": "file" if f"{name}/{child}" in files else "dir", "name": child, "path": f"{name}/{child}"}
                for child in children]


def ready_repo() -> FakeGitHub:
    return FakeGitHub(flow="branch")


def statuses(report: Any) -> dict[str, str]:
    return {step.name: step.status for step in report.steps}


def checks_of(fake: FakeGitHub, name: str) -> tuple[list[str], bool]:
    (ruleset,) = fake.ruleset_named(name)
    (rule,) = [rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks"]
    parameters = rule["parameters"]
    return ([item["context"] for item in parameters["required_status_checks"]],
            parameters["strict_required_status_checks_policy"])


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _timing(clock: FakeClock | None) -> dict[str, Any]:
    return {} if clock is None else {"clock": clock.clock, "sleep": clock.sleep}


def migrate(fake: FakeGitHub, *, apply: bool, clock: FakeClock | None = None, **options: Any) -> Any:
    return module.migrate(fake, REPO, module.Options(**options), apply=apply, **_timing(clock))


class MigrateTest(TestCase):
    def test_dry_run_sends_only_get(self) -> None:
        fake = FakeGitHub()
        report = migrate(fake, apply=False)
        self.assertEqual(fake.mutations(), [])
        result = statuses(report)
        for name in ("ruleset-main", "dev-branch", "settings", "default-branch", "ruleset-dev", "ruleset-release",
                     "ruleset-tags", "legacy-ruleset", "retarget"):
            self.assertEqual(result[name], "would-change", name)
        self.assertEqual(result["flow-pr"], "pending")
        self.assertEqual(report.derived_answers, CI_KIT_ANSWERS)
        self.assertIsNone(report.settings_before)

    def test_apply_converges_and_reads_back(self) -> None:
        fake = ready_repo()
        report = migrate(fake, apply=True)
        self.assertNotIn("refused", statuses(report).values())
        self.assertNotIn("pending", statuses(report).values())
        self.assertEqual(fake.repo["default_branch"], "dev")
        for key, value in module.branch_model.REPOSITORY_SETTINGS.items():
            self.assertEqual(fake.repo[key], value, key)
        self.assertEqual(fake.repo["squash_merge_commit_message"], "BLANK")
        for profile in module.branch_model.PROFILES.values():
            (ruleset,) = fake.ruleset_named(profile.name)
            self.assertEqual(ruleset["enforcement"], "active")
        self.assertEqual(fake.rulesets[7]["enforcement"], "disabled")
        self.assertEqual(checks_of(fake, "ci-kit/flow/main"), ([GUARD, "Validate"], True))
        self.assertEqual(checks_of(fake, "ci-kit/flow/dev"), (["Validate"], False))
        self.assertIs(report.settings_before["allow_rebase_merge"], True)
        self.assertEqual(report.settings_before["merge_commit_message"], "PR_BODY")
        self.assertEqual(report.settings_before["squash_merge_commit_message"], "BLANK")
        self.assertEqual(len(report.settings_before), 9)
        self.assertEqual(fake.pulls[1]["base"]["ref"], "dev")
        self.assertEqual(report.steps[-1].name, "next")
        self.assertIn(f"ci-kit release doctor --repository {REPO}", report.steps[-1].detail)

    def test_main_is_protected_before_the_default_switch(self) -> None:
        fake = ready_repo()
        migrate(fake, apply=True)

        def index(predicate: Any) -> int:
            return next(i for i, call in enumerate(fake.calls) if predicate(call))

        main_post = index(lambda c: c[:2] == ("POST", f"{PREFIX}/rulesets") and c[2]["name"] == "ci-kit/flow/main")
        dev_post = index(lambda c: c[:2] == ("POST", f"{PREFIX}/rulesets") and c[2]["name"] == "ci-kit/flow/dev")
        switch = index(lambda c: c[0] == "PATCH" and "default_branch" in (c[2] or {}))
        legacy_put = index(lambda c: c[:2] == ("PUT", f"{PREFIX}/rulesets/7"))
        self.assertLess(main_post, switch)
        self.assertLess(dev_post, legacy_put)

    def test_default_switch_refuses_without_active_main_ruleset(self) -> None:
        fake = ready_repo()
        fake.readback_enforcement["ci-kit/flow/main"] = "evaluate"
        report = migrate(fake, apply=True)
        self.assertEqual(report.steps[-1].name, "ruleset-main")
        self.assertEqual(report.steps[-1].status, "refused")
        self.assertIn("readback mismatch", report.steps[-1].detail)
        self.assertFalse([c for c in fake.calls if c[0] == "PATCH" and "default_branch" in (c[2] or {})])

    def test_default_switch_rereads_main_ruleset(self) -> None:
        fake = ready_repo()
        with patch.object(module, "reconcile", lambda *args, **kwargs: {"action": "noop", "matches": True}):
            report = migrate(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("default-branch", "refused"))
        self.assertIn("protect main first", report.steps[-1].detail)
        self.assertFalse([c for c in fake.calls if c[0] == "PATCH" and "default_branch" in (c[2] or {})])

    def test_dev_checks_never_carry_the_guard(self) -> None:
        fake = ready_repo()
        migrate(fake, apply=True, checks=("Validate", GUARD))
        self.assertEqual(checks_of(fake, "ci-kit/flow/dev")[0], ["Validate"])
        self.assertEqual(checks_of(fake, "ci-kit/flow/main")[0], [GUARD, "Validate"])

    def test_rerun_after_partial_apply_resumes_without_duplicates(self) -> None:
        fake = ready_repo()
        fake.fail_once.add(("POST", f"{PREFIX}/git/refs"))
        with patch.object(module, "GitHubClient", lambda token: fake), \
                patch.dict(os.environ, {"GH_TOKEN": "secret-token"}, clear=True), \
                patch("sys.stdout", new_callable=io.StringIO), patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(module.main(["--repo", REPO, "--apply"]), 2)
            self.assertIn("dev-branch", err.getvalue())
            self.assertEqual(module.main(["--repo", REPO, "--apply"]), 0)
        self.assertEqual(len(fake.ruleset_named("ci-kit/flow/main")), 1)
        posts = [c for c in fake.calls if c[:2] == ("POST", f"{PREFIX}/rulesets") and c[2]["name"] == "ci-kit/flow/main"]
        self.assertEqual(len(posts), 1)

    def test_second_apply_is_all_done(self) -> None:
        fake = ready_repo()
        migrate(fake, apply=True)
        before = len(fake.mutations())
        report = migrate(fake, apply=True)
        self.assertEqual(set(statuses(report).values()), {"done"})
        self.assertEqual(len(fake.mutations()), before)
        self.assertIsNone(report.settings_before)

    def test_main_only_pull_request_filter_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.contents["main"][".github/workflows/test.yml"] = "on:\n  pull_request:\n    branches: [main]\n"
        report = migrate(fake, apply=True)
        self.assertEqual([(s.name, s.status) for s in report.steps], [("branch-filters", "refused")])
        self.assertIn("test.yml: pull_request filters on main only", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])

    def test_open_release_please_pr_refuses_or_is_closed(self) -> None:
        head = "release-please--branches--main--components--x"
        fake = ready_repo()
        fake.add_pull(5, head)
        fake.refs[f"heads/{head}"] = {"sha": "b" * 40, "type": "commit"}
        report = migrate(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("release-please", "refused"))
        self.assertIn("--close-release-please", report.steps[-1].detail)
        self.assertEqual(fake.mutations(), [])
        report = migrate(fake, apply=True, close_release_please=True)
        self.assertEqual(statuses(report)["release-please"], "changed")
        self.assertEqual(fake.pulls[5]["state"], "closed")
        self.assertNotIn(f"heads/{head}", fake.refs)
        self.assertNotIn("refused", statuses(report).values())

    def test_queued_run_on_main_refuses(self) -> None:
        fake = ready_repo()
        fake.runs.append({"status": "queued"})
        report = migrate(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("release-please", "refused"))
        self.assertIn("queued", report.steps[-1].detail)
        self.assertEqual(fake.mutations(), [])

    def test_ambiguous_legacy_ruleset_refuses(self) -> None:
        fake = ready_repo()
        fake.rulesets[8] = legacy_ruleset(8, "protect main")
        report = migrate(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("ruleset-main", "refused"))
        self.assertIn("7 (main)", report.steps[-1].detail)
        self.assertIn("8 (protect main)", report.steps[-1].detail)
        self.assertEqual(fake.mutations(), [])
        report = migrate(fake, apply=True, legacy_ruleset=8)
        self.assertNotIn("refused", statuses(report).values())
        self.assertEqual(fake.rulesets[8]["enforcement"], "disabled")
        self.assertEqual(fake.rulesets[7]["enforcement"], "active")

    def test_organization_ruleset_is_never_a_legacy_candidate(self) -> None:
        fake = ready_repo()
        fake.rulesets[9] = {**legacy_ruleset(9, "org baseline"), "source_type": "Organization", "source": "acme"}
        report = migrate(fake, apply=True)
        self.assertNotIn("refused", statuses(report).values())
        self.assertIn("org baseline", next(s for s in report.steps if s.name == "ruleset-main").detail)
        self.assertEqual(fake.rulesets[9]["enforcement"], "active")
        self.assertEqual(fake.rulesets[7]["enforcement"], "disabled")

    def test_legacy_ruleset_with_approvals_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7] = legacy_ruleset(7, approvals=1)
        report = migrate(fake, apply=True, checks=("Validate",))
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("ruleset-main", "refused"))
        self.assertEqual(report.steps[-1].detail, "ruleset 7 (main) requires 1 approval; the flow rulesets require 0. "
                                                  "Change it by hand first, then re-run.")
        self.assertEqual(fake.mutations(), [])

    def test_legacy_ruleset_with_extra_rules_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7] = legacy_ruleset(7, extra_rules=("code_scanning",))
        report = migrate(fake, apply=True)
        self.assertEqual(report.steps[-1].detail, "ruleset 7 (main) has rules the flow rulesets do not have: "
                                                  "code_scanning. Move or remove them by hand first, then re-run.")
        self.assertEqual(fake.mutations(), [])

    def assert_refused_without_mutation(self, fake: FakeGitHub, report: Any, step: str, text: str) -> None:
        self.assertEqual(module.exit_code(report), 2)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), (step, "refused"))
        self.assertIn(text, report.steps[-1].detail)
        self.assertEqual(fake.mutations(), [])

    def test_legacy_ruleset_with_code_owner_review_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["rules"][1]["parameters"]["require_code_owner_review"] = True
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main", "ruleset 7 (main) requires code-owner review")

    def test_legacy_ruleset_with_thread_resolution_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["rules"][1]["parameters"]["required_review_thread_resolution"] = True
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main",
                                             "ruleset 7 (main) requires review thread resolution")

    def test_legacy_ruleset_with_app_bound_check_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["rules"][2]["parameters"]["required_status_checks"][0]["integration_id"] = 15368
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main", "binds check 'Validate' to app 15368")

    def test_legacy_ruleset_with_permissive_review_flags_passes(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["rules"][1]["parameters"].update(
            dismiss_stale_reviews_on_push=True, require_last_push_approval=False)
        fake.rulesets[7]["bypass_actors"] = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
        report = migrate(fake, apply=True)
        self.assertEqual(module.exit_code(report), 0)
        self.assertEqual(fake.rulesets[7]["enforcement"], "disabled")

    def test_legacy_ruleset_with_last_push_approval_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["rules"][1]["parameters"]["require_last_push_approval"] = True
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main",
                                             "ruleset 7 (main) requires last-push approval")

    def test_legacy_ruleset_on_other_branches_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["conditions"]["ref_name"]["include"] = ["~DEFAULT_BRANCH", "refs/heads/stable",
                                                                 "refs/heads/main"]
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(
            fake, report, "ruleset-main", "ruleset 7 (main) also protects refs/heads/stable; "
            "disabling it would remove their protection")

    def test_security_ruleset_of_the_reconciler_is_a_legacy_candidate(self) -> None:
        fake = ready_repo()
        fake.rulesets = {7: {**legacy_ruleset(7, "ci-kit/security/acme/widgets", approvals=1),
                             "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}}}}
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main",
                                             "ruleset 7 (ci-kit/security/acme/widgets) requires 1 approval")

    def test_only_release_please_branches_of_main_are_closed(self) -> None:
        fake = ready_repo()
        own, other = "release-please--branches--main--components--x", "release-please--branches--maintenance"
        for number, head in ((5, own), (6, other)):
            fake.add_pull(number, head)
            fake.refs[f"heads/{head}"] = {"sha": "b" * 40, "type": "commit"}
        report = migrate(fake, apply=True, close_release_please=True)
        self.assertEqual(statuses(report)["release-please"], "changed")
        self.assertEqual((fake.pulls[5]["state"], fake.pulls[6]["state"]), ("closed", "open"))
        self.assertNotIn(f"heads/{own}", fake.refs)
        self.assertIn(f"heads/{other}", fake.refs)

    def test_release_please_branch_of_another_base_does_not_refuse(self) -> None:
        fake = ready_repo()
        fake.add_pull(6, "release-please--branches--main-v1")
        fake.add_pull(7, "release-please--branches--maintenance")
        report = migrate(fake, apply=True)
        self.assertEqual(statuses(report)["release-please"], "done")
        self.assertEqual(module.exit_code(report), 0)

    def test_nothing_is_closed_before_the_protection_refusals(self) -> None:
        head = "release-please--branches--main"
        fake = ready_repo()
        fake.add_pull(5, head)
        fake.refs[f"heads/{head}"] = {"sha": "b" * 40, "type": "commit"}
        fake.rulesets[8] = legacy_ruleset(8, "protect main")
        report = migrate(fake, apply=True, close_release_please=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main", "pass --legacy-ruleset")
        self.assertNotIn("release-please", statuses(report))
        self.assertEqual(fake.pulls[5]["state"], "open")
        self.assertIn(f"heads/{head}", fake.refs)

    def test_dry_run_with_close_release_please_sends_only_get(self) -> None:
        head = "release-please--branches--main"
        fake = ready_repo()
        fake.add_pull(5, head)
        fake.refs[f"heads/{head}"] = {"sha": "b" * 40, "type": "commit"}
        report = migrate(fake, apply=False, close_release_please=True)
        self.assertEqual(fake.mutations(), [])
        self.assertEqual(statuses(report)["release-please"], "would-change")
        self.assertEqual(fake.pulls[5]["state"], "open")

    def test_flow_pr_without_a_readable_config_asks_for_answers_by_hand(self) -> None:
        fake = ready_repo()
        fake.contents["main"][".github/release-please/manifest.json"] = '{".": "1.0.0"}'
        report = migrate(fake, apply=False)
        step = next(s for s in report.steps if s.name == "flow-pr")
        self.assertEqual(step.status, "pending")
        self.assertIsNone(report.derived_answers)
        self.assertNotIn("these answers", step.detail)
        self.assertIn("write the answers by hand", step.detail)

    def test_forward_refuses_a_legacy_ruleset_that_does_not_cover_main(self) -> None:
        fake = ready_repo()
        fake.rulesets[9] = {**legacy_ruleset(9, "docs"),
                            "conditions": {"ref_name": {"include": ["refs/heads/docs"], "exclude": []}}}
        report = migrate(fake, apply=True, legacy_ruleset=9)
        self.assert_refused_without_mutation(fake, report, "ruleset-main", "ruleset 9 (docs) does not cover main")

    def test_non_integer_pull_request_number_refuses(self) -> None:
        fake = ready_repo()
        fake.pulls[60] = {"number": "60/merge", "state": "open", "head": {"ref": "feat/y"}, "base": {"ref": "main"}}
        report = migrate(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("retarget", "refused"))
        self.assertIn("'60/merge'", report.steps[-1].detail)
        self.assertFalse([call for call in fake.calls if "60" in call[1] and call[0] != "GET"])

    def test_retarget_skips_release_heads(self) -> None:
        fake = ready_repo()
        fake.pulls.clear()
        for number, head in enumerate(("feat/x", "renovate/y", "automation/copier-template-update", "release/1.2.0"), 1):
            fake.add_pull(number, head)
        report = migrate(fake, apply=True)
        self.assertEqual([fake.pulls[n]["base"]["ref"] for n in (1, 2, 3, 4)], ["dev", "dev", "dev", "main"])
        self.assertIn("#1, #2, #3", next(s for s in report.steps if s.name == "retarget").detail)

    def test_every_page_of_open_pull_requests_is_retargeted(self) -> None:
        fake = ready_repo()
        fake.pulls.clear()
        for number in range(1, 102):
            fake.add_pull(number, f"feat/{number}")
        migrate(fake, apply=True)
        self.assertEqual({pull["base"]["ref"] for pull in fake.pulls.values()}, {"dev"})

    def test_existing_dev_must_contain_main(self) -> None:
        # dev-branch keeps its own check: dev can move between the read-only phase and this step.
        fake = ready_repo()
        fake.refs["heads/dev"] = {"sha": "c" * 40, "type": "commit"}
        fake.contents["dev"] = dict(fake.contents["main"])
        fake.compare_status = "behind"

        def diverge(method: str, path: str) -> None:
            fake.compare_status = "diverged"

        fake.on_mutation = diverge
        report = migrate(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("dev-branch", "refused"))
        self.assertIn("diverged", report.steps[-1].detail)

    def test_flow_pr_pending_reports_derived_answers(self) -> None:
        fake = FakeGitHub()
        report = migrate(fake, apply=True)
        self.assertEqual(statuses(report)["flow-pr"], "pending")
        self.assertEqual(report.derived_answers, CI_KIT_ANSWERS)
        self.assertIn("git rm -r .github/release-please/", next(s for s in report.steps if s.name == "flow-pr").detail)
        self.assertEqual(report.steps[-1], module.Step("next", "pending", report.steps[-1].detail))

    def test_missing_release_module_refuses_before_any_mutation(self) -> None:
        fake = ready_repo()
        del fake.contents["main"][".copier-answers.release.yml"]
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(
            fake, report, "ruleset-main", "the release module is not installed: neither "
            ".copier-answers.release.yml nor .ci/modules/release.yml at main")

    def test_missing_release_module_is_read_on_an_existing_dev(self) -> None:
        fake = ready_repo()
        fake.refs["heads/dev"] = dict(fake.refs["heads/main"])
        fake.contents["dev"] = {key: value for key, value in fake.contents["main"].items()
                                if key != ".copier-answers.release.yml"}
        report = migrate(fake, apply=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main", "nor .ci/modules/release.yml at dev")

    def test_declaration_without_copier_answers_is_the_installed_flow(self) -> None:
        cases = {"declaration only": (False, "done", "main carries .ci/modules/release.yml (no Copier answers)"),
                 "release-please still present": (True, "pending", "git rm -r .github/release-please/")}
        for case, (release_please, status, detail) in cases.items():
            with self.subTest(case=case):
                fake = ready_repo()
                del fake.contents["main"][".copier-answers.release.yml"]
                fake.contents["main"][".ci/modules/release.yml"] = "release_flow: branch\n"
                if release_please:
                    fake.contents["main"][".github/release-please/config.json"] = TEMPLATE_CONFIG
                report = migrate(fake, apply=False)
                step = next(s for s in report.steps if s.name == "flow-pr")
                self.assertEqual(step.status, status)
                self.assertIn(detail, step.detail)
                self.assertIsNone(report.derived_answers)

    def test_existing_dev_without_main_refuses_before_any_mutation(self) -> None:
        head = "release-please--branches--main"
        fake = ready_repo()
        fake.add_pull(5, head)
        fake.refs[f"heads/{head}"] = {"sha": "b" * 40, "type": "commit"}
        fake.refs["heads/dev"] = {"sha": "c" * 40, "type": "commit"}
        fake.contents["dev"] = dict(fake.contents["main"])
        fake.compare_status = "diverged"
        report = migrate(fake, apply=True, close_release_please=True)
        self.assert_refused_without_mutation(fake, report, "ruleset-main",
                                             "dev exists but lacks commits of main (compare status diverged)")
        self.assertEqual(fake.ruleset_named("ci-kit/flow/main"), [])
        self.assertEqual(fake.pulls[5]["state"], "open")

    def test_underivable_config_leaves_flow_pr_pending_and_runs_later_steps(self) -> None:
        fake = FakeGitHub()
        config = json.loads(TEMPLATE_CONFIG)
        config["packages"]["."]["version-file"] = "VERSION"
        fake.contents["main"][".github/release-please/config.json"] = json.dumps(config)
        fake.refs["tags/assets-v0.21.1"] = {"sha": MAIN_SHA, "type": "commit"}
        report = migrate(fake, apply=True, baseline_tag="v0.21.1", baseline_from="assets-v0.21.1")
        step = next(s for s in report.steps if s.name == "flow-pr")
        self.assertEqual(step.status, "pending")
        self.assertIn("version-file 'VERSION' is not version.txt", step.detail)
        self.assertIn("write the answers by hand", step.detail)
        self.assertIsNone(report.derived_answers)
        self.assertEqual(statuses(report)["baseline-tag"], "changed")
        self.assertEqual(module.exit_code(report), 3)
        for broken in ("{not json", "[1, 2]"):
            with self.subTest(config=broken):
                fake = FakeGitHub()
                fake.contents["main"][".github/release-please/config.json"] = broken
                report = migrate(fake, apply=False)
                step = next(s for s in report.steps if s.name == "flow-pr")
                self.assertEqual(step.status, "pending")
                self.assertIn("write the answers by hand", step.detail)
                self.assertEqual(module.exit_code(report), 3)

    def test_ruleset_dev_runs_right_after_dev_branch(self) -> None:
        names = [step.name for step in migrate(ready_repo(), apply=True).steps]
        self.assertEqual(names, ["branch-filters", "release-please", "ruleset-main", "dev-branch", "ruleset-dev",
                                 "settings", "default-branch", "ruleset-release", "ruleset-tags", "legacy-ruleset",
                                 "retarget", "flow-pr", "next"])

    def test_dev_is_protected_before_the_default_switch(self) -> None:
        fake = ready_repo()
        fake.rulesets[7]["conditions"]["ref_name"]["include"] = ["refs/heads/main"]
        migrate(fake, apply=True)
        dev_post = next(i for i, c in enumerate(fake.calls)
                        if c[:2] == ("POST", f"{PREFIX}/rulesets") and c[2]["name"] == "ci-kit/flow/dev")
        switch = next(i for i, c in enumerate(fake.calls) if c[0] == "PATCH" and "default_branch" in (c[2] or {}))
        self.assertLess(dev_post, switch)

    def test_retarget_leaves_the_rollback_merge_pull_request_alone(self) -> None:
        fake = ready_repo()
        fake.add_pull(2, "dev")
        fake.add_pull(3, "dev", head_repo="someone/widgets")
        fake.add_pull(4, "feat/y")
        report = migrate(fake, apply=True)
        self.assertEqual([fake.pulls[n]["base"]["ref"] for n in (1, 2, 3, 4)], ["dev", "main", "dev", "dev"])
        self.assertFalse([c for c in fake.calls if c[:2] == ("PATCH", f"{PREFIX}/pulls/2")])
        step = next(s for s in report.steps if s.name == "retarget")
        self.assertIn("#1, #3, #4", step.detail)
        self.assertIn("left #2 (dev \u2192 main) as it is: close it", step.detail)

    def test_fork_pull_request_named_like_release_please_is_not_ours(self) -> None:
        head = "release-please--branches--main"
        fake = ready_repo()
        fake.add_pull(5, head, head_repo="someone/widgets")
        report = migrate(fake, apply=True)
        self.assertEqual(statuses(report)["release-please"], "done")
        self.assertEqual(module.exit_code(report), 0)
        fake = ready_repo()
        fake.add_pull(5, head, head_repo="someone/widgets")
        fake.add_pull(6, head, head_repo="ACME/Widgets")
        fake.refs[f"heads/{head}"] = {"sha": "b" * 40, "type": "commit"}
        report = migrate(fake, apply=True, close_release_please=True)
        self.assertEqual(statuses(report)["release-please"], "changed")
        self.assertEqual((fake.pulls[5]["state"], fake.pulls[6]["state"]), ("open", "closed"))
        self.assertIn("close #6;", next(s for s in report.steps if s.name == "release-please").detail)

    def test_baseline_tag_created_once_never_moved(self) -> None:
        options = {"baseline_tag": "v0.21.1", "baseline_from": "assets-v0.21.1"}
        fake = ready_repo()
        fake.tag_objects["f" * 40] = {"sha": "d" * 40, "type": "commit"}
        fake.refs["tags/assets-v0.21.1"] = {"sha": "f" * 40, "type": "tag"}
        report = migrate(fake, apply=True, **options)
        self.assertEqual(statuses(report)["baseline-tag"], "changed")
        self.assertEqual(fake.refs["tags/v0.21.1"], {"sha": "d" * 40, "type": "commit"})
        self.assertEqual(statuses(migrate(fake, apply=True, **options))["baseline-tag"], "done")
        fake.refs["tags/v0.21.1"] = {"sha": "e" * 40, "type": "commit"}
        report = migrate(fake, apply=True, **options)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("baseline-tag", "refused"))
        self.assertEqual(fake.refs["tags/v0.21.1"]["sha"], "e" * 40)


class MigrateCliTest(TestCase):
    def run_main(self, fake: FakeGitHub, argv: list[str]) -> tuple[int, str, str]:
        with patch.object(module, "GitHubClient", lambda token: fake), \
                patch.dict(os.environ, {"GH_TOKEN": "secret-token"}, clear=True), \
                patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch("sys.stderr", new_callable=io.StringIO) as err:
            code = module.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_main_prints_report_and_maps_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            code, out, _ = self.run_main(FakeGitHub(), ["--repo", REPO, "--report", str(report_path)])
            self.assertEqual(code, 3)
            self.assertEqual(json.loads(out), json.loads(report_path.read_text()))
            self.assertIn("steps", json.loads(out))
            self.assertNotIn("secret-token", out)
            code, out, _ = self.run_main(ready_repo(), ["--repo", REPO, "--apply", "--report", str(report_path)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(report_path.read_text())["steps"][-1]["status"], "done")

    def test_rerun_keeps_the_recorded_settings(self) -> None:
        fake = ready_repo()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            argv = ["--repo", REPO, "--apply", "--report", str(report_path)]
            self.assertEqual(self.run_main(fake, argv)[0], 0)
            first = json.loads(report_path.read_text())
            self.assertEqual(first["repository"], REPO)
            self.assertIs(first["settings_before"]["allow_rebase_merge"], True)
            code, out, _ = self.run_main(fake, argv)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(report_path.read_text())["settings_before"], first["settings_before"])
            self.assertEqual(json.loads(out)["settings_before"], first["settings_before"])

    def test_report_of_another_repository_is_not_carried_over(self) -> None:
        fake = ready_repo()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            argv = ["--repo", REPO, "--apply", "--report", str(report_path)]
            self.run_main(fake, argv)
            other = {**json.loads(report_path.read_text()), "repository": "acme/other"}
            report_path.write_text(json.dumps(other))
            self.assertEqual(self.run_main(fake, argv)[0], 0)
            written = json.loads(report_path.read_text())
        self.assertEqual(written["repository"], REPO)
        self.assertIsNone(written["settings_before"])

    def test_pre_fix_report_is_overwritten_with_a_note(self) -> None:
        # Known limit: a report written before squash_merge_commit_message was recorded is not carried over.
        fake = ready_repo()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            argv = ["--repo", REPO, "--apply", "--report", str(report_path)]
            self.run_main(fake, argv)
            old = json.loads(report_path.read_text())
            del old["settings_before"]["squash_merge_commit_message"]
            self.assertEqual(len(old["settings_before"]), 8)
            report_path.write_text(json.dumps(old))
            code, _, err = self.run_main(fake, argv)
            written = json.loads(report_path.read_text())
        self.assertEqual(code, 0)
        self.assertEqual(written["repository"], REPO)
        self.assertIsNone(written["settings_before"])
        self.assertIn(f"NOTE: overwriting --report {report_path}; its settings are not carried over", err)
        self.assertIn("missing: squash_merge_commit_message", err)

    def test_report_without_a_repository_is_not_carried_over(self) -> None:
        # Regression guard: a file holding only planted settings must not be relabelled as this repository's report.
        fake = ready_repo()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            argv = ["--repo", REPO, "--apply", "--report", str(report_path)]
            self.run_main(fake, argv)
            planted = {**json.loads(report_path.read_text())["settings_before"], "allow_rebase_merge": False}
            report_path.write_text(json.dumps({"settings_before": planted}))
            code, _, err = self.run_main(fake, argv)
            written = json.loads(report_path.read_text())
        self.assertEqual(code, 0)
        self.assertEqual(written["repository"], REPO)
        self.assertIsNone(written["settings_before"])
        self.assertIn(f"overwriting --report {report_path}", err)
        self.assertIn("names no repository", err)

    def test_refused_run_still_writes_the_report(self) -> None:
        fake = ready_repo()
        del fake.contents["main"][".copier-answers.release.yml"]
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            code, _, err = self.run_main(fake, ["--repo", REPO, "--apply", "--report", str(report_path)])
            written = json.loads(report_path.read_text())
        self.assertEqual(code, 2)
        self.assertIn("ERROR: ruleset-main: the release module is not installed", err)
        self.assertEqual(fake.mutations(), [])
        self.assertIsNone(written["settings_before"])
        self.assertEqual(written["steps"][-1]["status"], "refused")

    def test_late_refusal_keeps_the_recorded_settings(self) -> None:
        fake = ready_repo()
        fake.fail_once.add(("PATCH", f"{PREFIX}/pulls/1"))
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            code, _, err = self.run_main(fake, ["--repo", REPO, "--apply", "--report", str(report_path)])
            written = json.loads(report_path.read_text())
        self.assertEqual(code, 2)
        self.assertIn("ERROR: retarget", err)
        self.assertIs(written["settings_before"]["allow_rebase_merge"], True)
        self.assertEqual(written["steps"][-1]["status"], "refused")

    def test_rollback_report_keeps_the_recorded_settings(self) -> None:
        # Regression guard: a rollback that refused early overwrote the forward report's settings with null.
        fake = ready_repo()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            self.assertEqual(self.run_main(fake, ["--repo", REPO, "--apply", "--report", str(report_path)])[0], 0)
            original = json.loads(report_path.read_text())["settings_before"]
            self.assertIs(original["allow_rebase_merge"], True)
            fake.rulesets[8] = {**legacy_ruleset(8, "protect main"), "enforcement": "disabled"}
            code, _, _ = self.run_main(fake, ["--repo", REPO, "--rollback", "--apply", "--report", str(report_path)])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(report_path.read_text())["settings_before"], original)
            del fake.rulesets[8]
            code, _, _ = self.run_main(fake, ["--repo", REPO, "--rollback", "--apply",
                                              "--settings-from", str(report_path)])
        self.assertEqual(code, 3)
        self.assertIs(fake.repo["allow_rebase_merge"], True)

    def test_flag_combinations_are_refused_before_github_is_read(self) -> None:
        forward_only = [["--check", "Validate"], ["--checks-revision", "a" * 40], ["--keep-main", TEST],
                        ["--close-release-please"], ["--baseline-tag", "v1.0.0", "--baseline-from", "assets-v1.0.0"]]
        cases = [(["--settings-from", "report.json"], "--settings-from")]
        cases += [(["--rollback", *flags], flags[0]) for flags in forward_only]
        for argv, flag in cases:
            with self.subTest(argv=argv):
                fake = ready_repo()
                with patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit) as raised:
                    self.run_main(fake, ["--repo", REPO, "--apply", *argv])
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(fake.calls, [])
        for argv in (["--rollback", "--legacy-ruleset", "7", "--report", "r.json", "--settings-from", "r.json"],
                     ["--legacy-ruleset", "7", "--report", "r.json"]):
            with self.subTest(accepted=argv):
                self.assertIsNone(module._flag_error(module.parser().parse_args(["--repo", REPO, *argv])))

    def test_unexpected_error_keeps_the_report(self) -> None:
        def boom(*args: Any, **kwargs: Any) -> Any:
            raise ValueError("boom")

        with patch.object(module, "reconcile", boom):
            code, out, err = self.run_main(ready_repo(), ["--repo", REPO, "--apply"])
        self.assertEqual(code, 2)
        last = json.loads(out)["steps"][-1]
        self.assertEqual((last["name"], last["status"]), ("ruleset-main", "refused"))
        self.assertIn("boom", last["detail"])
        self.assertIn("ERROR: ruleset-main", err)


def converged() -> tuple[FakeGitHub, Any]:
    """A repository after a forward --apply, with dev ahead of main."""
    fake = ready_repo()
    report = migrate(fake, apply=True)
    assert module.exit_code(report) == 0, report
    fake.refs["heads/dev"] = {"sha": "9" * 40, "type": "commit"}
    fake.add_pull(50, "feat/after", base="dev")
    fake.add_pull(51, "back-merge/v1.2.0", base="dev")
    fake.calls.clear()
    return fake, report


def rollback(fake: FakeGitHub, *, apply: bool, clock: FakeClock | None = None, **options: Any) -> Any:
    return module.rollback(fake, REPO, module.Options(rollback=True, **options), apply=apply, **_timing(clock))


def main_is_protected(fake: FakeGitHub) -> bool:
    for ruleset in fake.rulesets.values():
        include = ruleset["conditions"]["ref_name"]["include"]
        if ruleset["enforcement"] == "active" and ruleset["target"] == "branch" and (
                "refs/heads/main" in include or ("~DEFAULT_BRANCH" in include and fake.repo["default_branch"] == "main")):
            return True
    return False


class RollbackTest(TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def settings_file(self, report: Any) -> str:
        path = self.directory / "forward.json"
        path.write_text(json.dumps(module.asdict(report)))
        return str(path)

    def flow_enforcement(self, fake: FakeGitHub) -> dict[str, str]:
        return {profile.key: fake.ruleset_named(profile.name)[0]["enforcement"]
                for profile in module.branch_model.PROFILES.values()}

    def test_rollback_dry_run_sends_only_get(self) -> None:
        fake, forward = converged()
        report = rollback(fake, apply=False, settings_from=self.settings_file(forward))
        self.assertEqual(fake.mutations(), [])
        result = statuses(report)
        for name in ("legacy-ruleset", "default-branch", "flow-rulesets", "retarget", "merge-dev", "settings"):
            self.assertEqual(result[name], "would-change", name)

    def test_rollback_restores_trunk(self) -> None:
        fake, forward = converged()
        report = rollback(fake, apply=True, settings_from=self.settings_file(forward))
        self.assertEqual(module.exit_code(report), 3)
        self.assertEqual(fake.repo["default_branch"], "main")
        self.assertEqual(fake.rulesets[7]["enforcement"], "active")
        self.assertEqual(self.flow_enforcement(fake),
                         {"dev": "disabled", "main": "disabled", "release": "disabled", "tags": "active"})
        for key, value in forward.settings_before.items():
            self.assertEqual(fake.repo[key], value, key)
        merges = [pull for pull in fake.pulls.values() if pull["head"]["ref"] == "dev" and pull["base"]["ref"] == "main"]
        self.assertEqual(len(merges), 1)
        self.assertEqual(merges[0]["title"], "chore(ci): merge dev back into main")
        self.assertEqual(fake.pulls[50]["base"]["ref"], "main")
        self.assertEqual(fake.pulls[51]["base"]["ref"], "dev")
        self.assertIn("back-merge/v1.2.0", next(s for s in report.steps if s.name == "retarget").detail)
        self.assertEqual(statuses(report)["manual"], "pending")
        self.assertIn("manifest.json", report.steps[-1].detail)

    def test_rollback_reenables_legacy_before_switching(self) -> None:
        fake, forward = converged()
        rollback(fake, apply=True, settings_from=self.settings_file(forward))
        flow_ids = {f"{PREFIX}/rulesets/{fake.ruleset_named(p.name)[0]['id']}"
                    for p in module.branch_model.PROFILES.values()}
        legacy_put = next(i for i, c in enumerate(fake.calls) if c[:2] == ("PUT", f"{PREFIX}/rulesets/7"))
        switch = next(i for i, c in enumerate(fake.calls) if c[0] == "PATCH" and "default_branch" in (c[2] or {}))
        flow_put = next(i for i, c in enumerate(fake.calls) if c[0] == "PUT" and c[1] in flow_ids)
        self.assertLess(legacy_put, switch)
        self.assertLess(switch, flow_put)

    def test_rollback_keeps_main_protected_at_every_step(self) -> None:
        for include in ("~DEFAULT_BRANCH", "refs/heads/main"):
            with self.subTest(include=include):
                fake, forward = converged()
                fake.rulesets[7]["conditions"]["ref_name"]["include"] = [include]
                checked: list[str] = []

                def check(method: str, path: str) -> None:
                    checked.append(f"{method} {path}")
                    self.assertTrue(main_is_protected(fake), f"main unprotected after {method} {path}")

                fake.on_mutation = check
                report = rollback(fake, apply=True, settings_from=self.settings_file(forward))
                self.assertEqual(module.exit_code(report), 3)
                self.assertGreaterEqual(len(checked), 6)
                self.assertEqual(fake.rulesets[7]["enforcement"], "active")

    def test_rollback_refuses_a_legacy_ruleset_that_does_not_cover_main(self) -> None:
        # Regression guard: the review's probe disabled ci-kit/flow/main behind a ruleset on refs/heads/docs.
        fake, _ = converged()
        fake.rulesets[9] = {**legacy_ruleset(9, "docs"), "enforcement": "disabled",
                            "conditions": {"ref_name": {"include": ["refs/heads/docs"], "exclude": []}}}
        report = rollback(fake, apply=True, legacy_ruleset=9)
        self.assertEqual([(s.name, s.status) for s in report.steps], [("legacy-ruleset", "refused")])
        self.assertIn("ruleset 9 (docs) does not cover main", report.steps[0].detail)
        self.assertIn("refs/heads/docs", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])
        self.assertEqual(fake.ruleset_named("ci-kit/flow/main")[0]["enforcement"], "active")

    def test_manual_is_done_only_when_main_no_longer_runs_the_flow(self) -> None:
        cases = {
            "flow answers on main": ("release_flow: branch\n", "pending"),
            "reverted answers": ("release_flow: release-please\n", "done"),
            "answers removed": (None, "done"),
        }
        for case, (answers, expected) in cases.items():
            with self.subTest(case=case):
                fake, _ = converged()
                fake.refs["heads/dev"] = dict(fake.refs["heads/main"])
                if answers is None:
                    del fake.contents["main"][".copier-answers.release.yml"]
                else:
                    fake.contents["main"][".copier-answers.release.yml"] = answers
                report = rollback(fake, apply=False)
                self.assertEqual(statuses(report)["merge-dev"], "done")
                self.assertEqual(statuses(report)["manual"], expected)
                self.assertIn("manifest.json", report.steps[-1].detail)

    def manual_with_declaration(self, declaration: str | None):
        fake, _ = converged()
        fake.refs["heads/dev"] = dict(fake.refs["heads/main"])
        del fake.contents["main"][".copier-answers.release.yml"]
        if declaration is not None:
            fake.contents["main"][".ci/modules/release.yml"] = declaration
        return rollback(fake, apply=False)

    def test_manual_stays_pending_while_main_declares_the_branch_flow(self) -> None:
        report = self.manual_with_declaration("flow: branch\n")
        self.assertEqual(statuses(report)["merge-dev"], "done")
        self.assertEqual(statuses(report)["manual"], "pending")
        self.assertIn(".ci/modules/release.yml", report.steps[-1].detail)

    def test_manual_is_done_once_the_declaration_is_reverted(self) -> None:
        for case, declaration in {"reverted": "flow: release-please\n", "removed": None}.items():
            with self.subTest(case=case):
                report = self.manual_with_declaration(declaration)
                self.assertEqual(statuses(report)["manual"], "done")

    def test_manual_with_an_unreadable_declaration_is_pending(self) -> None:
        for case, declaration in {"not yaml": ": [", "not a mapping": "- flow: branch\n"}.items():
            with self.subTest(case=case):
                report = self.manual_with_declaration(declaration)
                self.assertEqual(statuses(report)["manual"], "pending")
                self.assertIn(".ci/modules/release.yml", report.steps[-1].detail)

    def test_manual_without_a_dev_branch_still_checks_main(self) -> None:
        fake, _ = converged()
        del fake.refs["heads/dev"]
        report = rollback(fake, apply=False)
        self.assertEqual(statuses(report)["merge-dev"], "done")
        self.assertEqual(statuses(report)["manual"], "pending")

    def test_settings_file_of_another_repository_refuses(self) -> None:
        fake, forward = converged()
        path = self.directory / "forward.json"
        path.write_text(json.dumps({**module.asdict(forward), "repository": "acme/other"}))
        report = rollback(fake, apply=True, settings_from=str(path))
        self.assertEqual([(s.name, s.status) for s in report.steps], [("settings", "refused")])
        self.assertIn("acme/other", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])

    def test_rollback_is_idempotent(self) -> None:
        fake, forward = converged()
        settings = self.settings_file(forward)
        rollback(fake, apply=True, settings_from=settings)
        fake.calls.clear()
        report = rollback(fake, apply=True, settings_from=settings)
        self.assertEqual(fake.mutations(), [])
        self.assertLessEqual(set(statuses(report).values()), {"done", "pending"})

    def test_rollback_without_settings_file_is_pending(self) -> None:
        fake, _ = converged()
        report = rollback(fake, apply=True)
        step = next(s for s in report.steps if s.name == "settings")
        self.assertEqual(step.status, "pending")
        self.assertIn("allow_rebase_merge=False", step.detail)
        self.assertFalse([c for c in fake.calls if c[:2] == ("PATCH", PREFIX) and "allow_rebase_merge" in (c[2] or {})])

    def test_rollback_with_active_legacy_ruleset_is_done(self) -> None:
        fake, _ = converged()
        fake.rulesets[7]["enforcement"] = "active"
        report = rollback(fake, apply=False)
        self.assertEqual(statuses(report)["legacy-ruleset"], "done")

    def test_rollback_without_a_legacy_ruleset_refuses(self) -> None:
        fake, _ = converged()
        del fake.rulesets[7]
        report = rollback(fake, apply=True)
        self.assertEqual([(s.name, s.status) for s in report.steps], [("legacy-ruleset", "refused")])
        self.assertIn("no ruleset to re-enable", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])
        self.assertEqual(fake.repo["default_branch"], "dev")

    def test_rollback_ambiguous_disabled_rulesets_refuse(self) -> None:
        fake, _ = converged()
        fake.rulesets[8] = {**legacy_ruleset(8, "protect main"), "enforcement": "disabled"}
        report = rollback(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("legacy-ruleset", "refused"))
        self.assertIn("8 (protect main)", report.steps[-1].detail)
        self.assertEqual(fake.mutations(), [])
        report = rollback(fake, apply=True, legacy_ruleset=8)
        self.assertEqual(fake.rulesets[8]["enforcement"], "active")
        self.assertEqual(fake.rulesets[7]["enforcement"], "disabled")

    def test_settings_file_with_an_extra_key_refuses(self) -> None:
        fake, forward = converged()
        path = self.directory / "forward.json"
        path.write_text(json.dumps({**module.asdict(forward),
                                    "settings_before": {**forward.settings_before, "visibility": "public"}}))
        report = rollback(fake, apply=True, settings_from=str(path))
        self.assertEqual([(s.name, s.status) for s in report.steps], [("settings", "refused")])
        self.assertIn("visibility", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])

    def test_settings_file_with_a_wrong_type_refuses(self) -> None:
        fake, forward = converged()
        path = self.directory / "forward.json"
        path.write_text(json.dumps({"settings_before": {**forward.settings_before, "allow_rebase_merge": "yes"}}))
        report = rollback(fake, apply=True, settings_from=str(path))
        self.assertEqual((report.steps[-1].status, fake.mutations()), ("refused", []))
        self.assertIn("allow_rebase_merge", report.steps[-1].detail)

    def test_settings_file_that_is_not_json_refuses(self) -> None:
        fake, _ = converged()
        path = self.directory / "forward.json"
        path.write_text("settings_before: yes\n")
        report = rollback(fake, apply=True, settings_from=str(path))
        self.assertEqual([(s.name, s.status) for s in report.steps], [("settings", "refused")])
        self.assertIn("not JSON", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])

    def test_forward_report_without_a_settings_change_restores_nothing(self) -> None:
        fake, _ = converged()
        path = self.directory / "forward.json"
        path.write_text(json.dumps({"repository": REPO, "settings_before": None}))
        report = rollback(fake, apply=True, settings_from=str(path))
        step = next(s for s in report.steps if s.name == "settings")
        self.assertEqual(step.status, "done")
        self.assertIn("forward run recorded no change", step.detail)
        self.assertEqual(module.exit_code(report), 3)

    def test_settings_file_without_settings_before_refuses(self) -> None:
        for document in ({"repository": REPO}, {"repository": REPO, "settings_before": []},
                         {"settings_before": None}):
            with self.subTest(document=document):
                fake, _ = converged()
                path = self.directory / "forward.json"
                path.write_text(json.dumps(document))
                report = rollback(fake, apply=True, settings_from=str(path))
                self.assertEqual([(s.name, s.status) for s in report.steps], [("settings", "refused")])
                self.assertEqual(fake.mutations(), [])

    def test_merge_dev_says_how_to_merge_and_opens_one_pull_request(self) -> None:
        fake, forward = converged()
        settings = self.settings_file(forward)
        for _ in range(2):
            report = rollback(fake, apply=True, settings_from=settings)
            step = next(s for s in report.steps if s.name == "merge-dev")
            self.assertEqual(step.status, "pending")
            self.assertIn("with a merge commit, or delete dev after a squash merge", step.detail)
        merges = [pull for pull in fake.pulls.values() if pull["head"]["ref"] == "dev" and pull["base"]["ref"] == "main"]
        self.assertEqual(len(merges), 1)

    def test_no_ruleset_to_reenable_says_what_to_do(self) -> None:
        fake, _ = converged()
        fake.rulesets[7]["enforcement"] = "evaluate"
        report = rollback(fake, apply=True)
        self.assertEqual([(s.name, s.status) for s in report.steps], [("legacy-ruleset", "refused")])
        self.assertIn("7 (main) is in evaluate", report.steps[0].detail)
        del fake.rulesets[7]
        report = rollback(fake, apply=True)
        self.assertIn("main has only ci-kit/flow/main", report.steps[0].detail)
        self.assertIn("--legacy-ruleset ID", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])

    def test_enforcement_change_sends_only_the_enforcement(self) -> None:
        fake, forward = converged()
        rollback(fake, apply=True, settings_from=self.settings_file(forward))
        puts = [call[2] for call in fake.calls if call[0] == "PUT"]
        self.assertGreaterEqual(len(puts), 4)
        self.assertEqual(puts, [{"enforcement": "active"}] + [{"enforcement": "disabled"}] * (len(puts) - 1))

    def test_enforcement_readback_with_changed_rules_refuses(self) -> None:
        fake, _ = converged()
        original = fake.request

        def reset_rules(method: str, path: str, payload: Any = None) -> Any:
            result = original(method, path, payload)
            if method == "PUT":
                fake.rulesets[int(path.rsplit("/", 1)[1])]["rules"] = []
            return result

        fake.request = reset_rules  # type: ignore[method-assign]
        report = rollback(fake, apply=True)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("legacy-ruleset", "refused"))
        self.assertIn("rules changed", report.steps[-1].detail)

    def test_main_dispatches_rollback(self) -> None:
        fake, forward = converged()
        settings = self.settings_file(forward)
        with patch.object(module, "GitHubClient", lambda token: fake), \
                patch.dict(os.environ, {"GH_TOKEN": "secret-token"}, clear=True), \
                patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(module.main(["--repo", REPO, "--rollback", "--settings-from", settings]), 3)
            self.assertEqual(fake.mutations(), [])
            self.assertEqual(module.main(["--repo", REPO, "--rollback", "--apply", "--settings-from", settings]), 3)
        self.assertEqual(fake.repo["default_branch"], "main")
        self.assertIn("merge-dev", out.getvalue())


def repo_patches(fake: FakeGitHub) -> list[dict[str, Any]]:
    return [call[2] for call in fake.calls if call[:2] == ("PATCH", PREFIX)]


class ReadbackLagTest(TestCase):
    """Regression guards: GitHub answers GET with the old values for seconds after an accepted PATCH."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.clock = FakeClock()

    def settings_file(self, report: Any) -> str:
        path = self.directory / "forward.json"
        path.write_text(json.dumps(module.asdict(report)))
        return str(path)

    def test_forward_readbacks_wait_out_the_lag(self) -> None:
        fake = ready_repo()
        fake.read_lag = {PREFIX: 3, f"{PREFIX}/pulls/1": 3}
        report = migrate(fake, apply=True, clock=self.clock)
        self.assertEqual(module.exit_code(report), 0, report)
        for name in ("settings", "default-branch", "retarget"):
            self.assertEqual(statuses(report)[name], "changed", name)
        self.assertEqual(self.clock.sleeps, [module.READBACK_POLL_SECONDS] * 9)

    def test_settings_readback_refuses_after_the_bound(self) -> None:
        fake = ready_repo()
        fake.read_lag = {PREFIX: 1000}
        report = migrate(fake, apply=True, clock=self.clock)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("settings", "refused"))
        self.assertIn("repository settings readback differs for allow_auto_merge, allow_rebase_merge",
                      report.steps[-1].detail)
        self.assertEqual(sum(self.clock.sleeps), module.READBACK_WAIT_SECONDS)
        patch_index = max(i for i, call in enumerate(fake.calls) if call[0] == "PATCH")
        reads = [call for call in fake.calls[patch_index + 1:] if call[:2] == ("GET", PREFIX)]
        self.assertEqual(len(reads), 1 + module.READBACK_WAIT_SECONDS // module.READBACK_POLL_SECONDS)

    def test_a_patch_response_that_differs_refuses_at_once(self) -> None:
        fake = ready_repo()
        fake.patch_ignores = {"allow_auto_merge"}
        report = migrate(fake, apply=True, clock=self.clock)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("settings", "refused"))
        self.assertIn("allow_auto_merge", report.steps[-1].detail)
        self.assertNotIn("readback", report.steps[-1].detail)
        self.assertEqual(self.clock.sleeps, [])
        self.assertEqual(fake.calls[-1][:2], ("PATCH", PREFIX))

    def test_no_extra_read_without_lag(self) -> None:
        fake = ready_repo()
        report = migrate(fake, apply=True, clock=self.clock)
        self.assertEqual(module.exit_code(report), 0, report)
        self.assertEqual(self.clock.sleeps, [])
        settings, switch = [i for i, call in enumerate(fake.calls) if call[:2] == ("PATCH", PREFIX)]
        reads = [call for call in fake.calls[settings + 1:switch] if call[:2] == ("GET", PREFIX)]
        self.assertEqual(len(reads), 2, "one settings readback, one read of the default-branch step")

    def test_retarget_readback_refuses_after_the_bound(self) -> None:
        fake = ready_repo()
        fake.read_lag = {f"{PREFIX}/pulls/1": 1000}
        report = migrate(fake, apply=True, clock=self.clock)
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("retarget", "refused"))
        self.assertIn("pull request #1 readback does not target dev", report.steps[-1].detail)
        self.assertEqual(sum(self.clock.sleeps), module.READBACK_WAIT_SECONDS)

    def test_closing_release_please_waits_out_the_lag(self) -> None:
        fake = FakeGitHub()
        fake.add_pull(9, "release-please--branches--main")
        fake.read_lag = {f"{PREFIX}/pulls/9": 2}
        report = migrate(fake, apply=True, clock=self.clock, close_release_please=True)
        self.assertEqual(statuses(report)["release-please"], "changed", report)
        self.assertEqual(fake.pulls[9]["state"], "closed")
        self.assertEqual(self.clock.sleeps[:2], [module.READBACK_POLL_SECONDS] * 2)

    def test_rollback_readbacks_wait_out_the_lag(self) -> None:
        fake, forward = converged()
        fake.read_lag = {PREFIX: 3, f"{PREFIX}/pulls/50": 3}
        report = rollback(fake, apply=True, clock=self.clock, settings_from=self.settings_file(forward))
        self.assertNotIn("refused", statuses(report).values(), report)
        for name in ("default-branch", "retarget", "settings"):
            self.assertEqual(statuses(report)[name], "changed", name)
        self.assertEqual(self.clock.sleeps, [module.READBACK_POLL_SECONDS] * 9)
        for key, value in forward.settings_before.items():
            self.assertEqual(fake.repo[key], value, key)

    def test_rollback_default_branch_readback_refuses_after_the_bound(self) -> None:
        fake, forward = converged()
        fake.read_lag = {PREFIX: 1000}
        report = rollback(fake, apply=True, clock=self.clock, settings_from=self.settings_file(forward))
        self.assertEqual((report.steps[-1].name, report.steps[-1].status), ("default-branch", "refused"))
        self.assertIn("default branch readback is not main", report.steps[-1].detail)
        self.assertEqual(sum(self.clock.sleeps), module.READBACK_WAIT_SECONDS)


class SquashSettingsTest(TestCase):
    """Regression guards: GitHub rejects a COMMIT_OR_PR_TITLE squash title sent without its message (HTTP 422)."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def github_defaults(self) -> FakeGitHub:
        fake = ready_repo()
        fake.repo.update({"squash_merge_commit_title": "COMMIT_OR_PR_TITLE",
                          "squash_merge_commit_message": "COMMIT_MESSAGES"})
        return fake

    def test_forward_sends_the_current_valid_message(self) -> None:
        fake = ready_repo()
        report = migrate(fake, apply=True)
        self.assertEqual(module.exit_code(report), 0, report)
        (payload,) = [p for p in repo_patches(fake) if "squash_merge_commit_title" in p]
        self.assertEqual((payload["squash_merge_commit_title"], payload["squash_merge_commit_message"]),
                         ("PR_TITLE", "BLANK"))

    def test_forward_from_github_defaults_records_and_pairs_the_message(self) -> None:
        fake = self.github_defaults()
        report = migrate(fake, apply=True)
        self.assertEqual(module.exit_code(report), 0, report)
        self.assertEqual(report.settings_before["squash_merge_commit_title"], "COMMIT_OR_PR_TITLE")
        self.assertEqual(report.settings_before["squash_merge_commit_message"], "COMMIT_MESSAGES")
        self.assertEqual((fake.repo["squash_merge_commit_title"], fake.repo["squash_merge_commit_message"]),
                         ("PR_TITLE", "COMMIT_MESSAGES"))

    def test_an_unpaired_message_becomes_commit_messages(self) -> None:
        fake = ready_repo()
        fake.repo["squash_merge_commit_message"] = "SOMETHING_NEW"
        report = migrate(fake, apply=True)
        self.assertEqual(module.exit_code(report), 0, report)
        self.assertEqual(fake.repo["squash_merge_commit_message"], "COMMIT_MESSAGES")
        self.assertIn("squash_merge_commit_message", next(s for s in report.steps if s.name == "settings").detail)

    def test_matching_settings_with_a_valid_message_send_no_patch(self) -> None:
        fake = ready_repo()
        fake.repo.update({**module.branch_model.REPOSITORY_SETTINGS, "squash_merge_commit_message": "PR_BODY"})
        report = migrate(fake, apply=True)
        self.assertEqual(statuses(report)["settings"], "done")
        self.assertFalse([p for p in repo_patches(fake) if "default_branch" not in p])
        self.assertIsNone(report.settings_before)

    def test_rollback_restores_title_and_message_together(self) -> None:
        fake = self.github_defaults()
        forward = migrate(fake, apply=True)
        self.assertEqual(module.exit_code(forward), 0, forward)
        path = self.directory / "forward.json"
        path.write_text(json.dumps(module.asdict(forward)))
        fake.refs["heads/dev"] = {"sha": "9" * 40, "type": "commit"}
        fake.calls.clear()
        report = rollback(fake, apply=True, settings_from=str(path))
        self.assertEqual(statuses(report)["settings"], "changed", report)
        (payload,) = [p for p in repo_patches(fake) if "default_branch" not in p]
        self.assertEqual((payload["squash_merge_commit_title"], payload["squash_merge_commit_message"]),
                         ("COMMIT_OR_PR_TITLE", "COMMIT_MESSAGES"))
        self.assertEqual(fake.repo["squash_merge_commit_title"], "COMMIT_OR_PR_TITLE")

    def test_settings_file_without_the_squash_message_refuses(self) -> None:
        fake, forward = converged()
        settings = {key: value for key, value in forward.settings_before.items()
                    if key != "squash_merge_commit_message"}
        path = self.directory / "forward.json"
        path.write_text(json.dumps({"repository": REPO, "settings_before": settings}))
        report = rollback(fake, apply=True, settings_from=str(path))
        self.assertEqual([(s.name, s.status) for s in report.steps], [("settings", "refused")])
        self.assertIn("missing: squash_merge_commit_message", report.steps[0].detail)
        self.assertEqual(fake.mutations(), [])


class DoctorOverMigrationTest(TestCase):
    """The doctor and the migration meet only on GitHub: run one over what the other left behind."""

    SHARED = ("default branch", "settings", "ruleset ci-kit/flow/dev", "ruleset ci-kit/flow/main",
              "ruleset ci-kit/flow/release", "ruleset ci-kit/flow/tags", "required checks", "release answers")
    # Endpoint groups the migration's fake serves; the doctor's other reads are answered 404.
    SERVED = ("rulesets", "contents", "compare", "git")

    class Adapter:
        """The doctor's ``Gh.api`` over the migration's fake GitHub."""

        def __init__(self, fake: FakeGitHub) -> None:
            self.fake = fake

        def api(self, method: str, path: str, payload: Any = None) -> Any:
            from ci_kit.release.errors import ReleaseError

            rest = path.removeprefix(f"repos/{REPO}")
            group = urlsplit(rest).path.strip("/").split("/")[0]
            if method != "GET" or not path.startswith(f"repos/{REPO}") or (rest and group not in DoctorOverMigrationTest.SERVED):
                raise ReleaseError(f"gh api {method} {path} failed: HTTP 404", status=404)
            try:
                return self.fake.request(method, f"/{path}", payload)
            except module.ReconcileError as error:
                raise ReleaseError(str(error), status=error.status) from error

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def doctor(self, fake: FakeGitHub) -> dict[str, Any]:
        from ci_kit.release.doctor import collect

        before = len(fake.mutations())
        results = {item.name: item for item in collect(REPO, self.Adapter(fake))}
        self.assertEqual(len(fake.mutations()), before)
        return results

    def ci_kit_shaped(self) -> FakeGitHub:
        fake = ready_repo()
        del fake.contents["main"][".copier-answers.release.yml"]
        fake.contents["main"][".ci/modules/release.yml"] = "schema_version: 1\nflow: branch\n"
        return fake

    def assert_shared_ok(self, fake: FakeGitHub) -> None:
        results = self.doctor(fake)
        for name in self.SHARED:
            self.assertEqual(results[name].status, "ok", f"{name}: {results[name].detail}")

    def rollback(self, fake: FakeGitHub, forward: Any) -> Any:
        path = self.directory / "forward.json"
        path.write_text(json.dumps(module.asdict(forward)))
        return rollback(fake, apply=True, settings_from=str(path))

    def test_doctor_is_green_after_forward_and_red_after_rollback(self) -> None:
        fake = self.ci_kit_shaped()
        forward = migrate(fake, apply=True)
        self.assertEqual(module.exit_code(forward), 0, forward)
        self.assert_shared_ok(fake)
        self.assertEqual(self.doctor(fake)["release answers"].detail,
                         "no Copier answers; .ci/modules/release.yml is on dev")
        self.assertNotEqual(module.exit_code(self.rollback(fake, forward)), 2)
        results = self.doctor(fake)
        for name in ("default branch", "settings", "ruleset ci-kit/flow/dev", "ruleset ci-kit/flow/main",
                     "ruleset ci-kit/flow/release"):
            self.assertEqual(results[name].status, "fail", name)
        self.assertEqual(results["ruleset ci-kit/flow/tags"].status, "ok")

    def test_forward_rollback_forward(self) -> None:
        fake = self.ci_kit_shaped()
        forward = migrate(fake, apply=True)
        fake.refs["heads/dev"] = {"sha": "9" * 40, "type": "commit"}
        back = self.rollback(fake, forward)
        self.assertEqual(statuses(back)["merge-dev"], "pending")
        (merge,) = [n for n, pull in fake.pulls.items() if pull["head"]["ref"] == "dev" and pull["base"]["ref"] == "main"]
        fake.calls.clear()
        again = migrate(fake, apply=True)
        self.assertNotEqual(module.exit_code(again), 2, again)
        self.assertFalse([c for c in fake.calls if c[:2] == ("PATCH", f"{PREFIX}/pulls/{merge}")])
        self.assertIn(f"left #{merge} (dev \u2192 main) as it is: close it",
                      next(s for s in again.steps if s.name == "retarget").detail)
        self.assertEqual(fake.pulls[merge]["base"]["ref"], "main")
        self.assert_shared_ok(fake)


if __name__ == "__main__":
    main()
