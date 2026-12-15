from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.cli import main
from ci_kit.release import branch_model
from ci_kit.release.doctor import collect, doctor
from ci_kit.release.errors import ReleaseError
from release_test_support import FakeGh

_spec = importlib.util.spec_from_file_location("reconcile_ruleset_for_doctor", ROOT / "scripts/reconcile_ruleset.py")
reconcile = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = reconcile
_spec.loader.exec_module(reconcile)

REPOSITORY = "acme/widgets"
R = f"repos/{REPOSITORY}"
RULESETS = f"{R}/rulesets?includes_parents=true&per_page=100"
DEV_SHA = "d" * 40
RELEASE_SHA = "e" * 40
CLIENT_ID = "Iv1.c1ient5ecret"
ANSWERS = f"{R}/contents/.copier-answers.release.yml?ref=dev"
DECLARATION = f"{R}/contents/.ci/modules/release.yml?ref=dev"
RELEASE_PLEASE = f"{R}/contents/.github/release-please?ref=dev"
INSTALLATIONS = "orgs/acme/installations?per_page=100"
COMPARE = f"{R}/compare/dev...main"
APP_REPOSITORIES = "user/installations/55/repositories?per_page=100"
APP_PULLS = f"{R}/pulls?state=all&sort=updated&direction=desc&per_page=100"
OPEN_DEV_PULLS = f"{R}/pulls?state=open&base=dev&per_page=100"
RULESET_IDS = {"dev": 11, "main": 12, "release": 13, "tags": 14}
CHECKS = {"dev": ["Validate"], "main": ["Validate", branch_model.GUARD_CONTEXT], "release": [], "tags": []}


def not_found():
    return ReleaseError("HTTP 404", status=404)


def forbidden():
    return ReleaseError("HTTP 403", status=403)


def content(text):
    return {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def ruleset_detail(key, **changes):
    desired = reconcile.build_profile_desired(key, CHECKS[key], "active", approvals=0)
    return {"id": RULESET_IDS[key], "source_type": "Repository", "bypass_actors": [], **desired, **changes}


def effective_rules(key):
    """What rules/branches/<branch> answers when only the flow ruleset of ``key`` applies."""
    return [{**rule, "ruleset_source_type": "Repository", "ruleset_source": REPOSITORY,
             "ruleset_id": RULESET_IDS[key]} for rule in ruleset_detail(key)["rules"]]


def rules_on(branch):
    return f"{R}/rules/branches/{branch}?per_page=100"


def protection_of(branch):
    return f"{R}/branches/{branch}/protection"


def summary(key):
    profile = branch_model.PROFILES[key]
    return {"id": RULESET_IDS[key], "name": profile.name, "target": profile.target,
            "enforcement": "active", "source_type": "Repository"}


def healthy():
    return {
        ("GET", R): {"full_name": REPOSITORY, "default_branch": "dev", **branch_model.REPOSITORY_SETTINGS,
                     "squash_merge_commit_message": "BLANK"},
        ("GET", RULESETS): [summary(key) for key in branch_model.PROFILES],
        **{("GET", f"{R}/rulesets/{RULESET_IDS[key]}"): ruleset_detail(key) for key in branch_model.PROFILES},
        ("GET", ANSWERS): content("_commit: v1.0.0\nrelease_flow: branch\n"),
        ("GET", RELEASE_PLEASE): not_found(),
        ("GET", f"{R}/branches/dev"): {"name": "dev"},
        ("GET", f"{R}/pulls?state=closed&base=dev&sort=updated&direction=desc&per_page=30"): [
            {"number": 6, "merged_at": None, "head": {"ref": "feat/abandoned", "sha": "f" * 40}},
            {"number": 7, "merged_at": "2026-12-01T10:00:00Z", "head": {"ref": "feat/thing", "sha": DEV_SHA}},
        ],
        ("GET", f"{R}/commits/{DEV_SHA}/check-runs?per_page=100"): {"total_count": 1, "check_runs": [{"name": "Validate"}]},
        ("GET", f"{R}/commits/{DEV_SHA}/statuses?per_page=100"): [],
        ("GET", f"{R}/pulls?state=all&base=main&sort=updated&direction=desc&per_page=30"): [
            {"number": 8, "merged_at": "2026-12-02T10:00:00Z", "head": {"ref": "release/1.0.0", "sha": RELEASE_SHA}},
        ],
        ("GET", f"{R}/commits/{RELEASE_SHA}/check-runs?per_page=100"): {"total_count": 0, "check_runs": []},
        ("GET", f"{R}/commits/{RELEASE_SHA}/statuses?per_page=100"): [{"context": branch_model.GUARD_CONTEXT}],
        ("GET", f"{R}/actions/organization-variables?per_page=100"): {
            "variables": [{"name": "OTHER", "value": "x"}, {"name": "RELEASE_APP_CLIENT_ID", "value": CLIENT_ID}]},
        ("GET", f"{R}/actions/organization-secrets?per_page=100"): {"secrets": [{"name": "RELEASE_APP_PRIVATE_KEY"}]},
        ("GET", INSTALLATIONS): {"installations": [
            {"id": 54, "client_id": "Iv1.other", "app_slug": "renovate", "repository_selection": "all", "suspended_at": None},
            {"id": 55, "client_id": CLIENT_ID, "app_slug": "acme-release", "repository_selection": "all", "suspended_at": None},
        ]},
        ("GET", COMPARE): {"status": "behind", "ahead_by": 0, "behind_by": 3},
        ("GET", rules_on("main")): effective_rules("main"),
        ("GET", rules_on("dev")): effective_rules("dev"),
        ("GET", protection_of("main")): not_found(),
        ("GET", protection_of("dev")): not_found(),
    }


def run(responses, repo=None):
    gh = FakeGh(REPOSITORY, responses)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = doctor(REPOSITORY, gh, repo)
    return code, out.getvalue(), gh


def checks_of(responses, repo=None):
    return collect(REPOSITORY, FakeGh(REPOSITORY, responses), repo)


def check(responses, name):
    found = [item for item in checks_of(responses) if item.name == name]
    if len(found) != 1:
        raise AssertionError(f"expected one {name!r} check, got {found}")
    return found[0]


def set_rule(detail, rule_type, **parameters):
    for rule in detail["rules"]:
        if rule["type"] == rule_type:
            rule["parameters"].update(parameters)


class ReleaseDoctorTest(unittest.TestCase):
    def test_healthy_repository_is_green(self):
        code, output, gh = run(healthy())
        self.assertEqual(code, 0, output)
        results = checks_of(healthy())
        self.assertEqual([item.status for item in results], ["ok"] * len(results), output)
        self.assertEqual([item.name for item in results], [
            "default branch", "settings", "squash message",
            "ruleset ci-kit/flow/dev", "ruleset ci-kit/flow/main", "ruleset ci-kit/flow/release", "ruleset ci-kit/flow/tags",
            "required checks", "release answers", "release-please directory", "published contexts",
            "release app", "main ancestor of dev", "other rulesets",
        ])
        self.assertEqual({method for method, _, _ in gh.calls}, {"GET"})
        self.assertTrue(all(payload is None for _, _, payload in gh.calls))
        self.assertEqual(len(output.splitlines()), len(results))
        self.assertTrue(output.startswith("ok      default branch: dev\n"), output)
        self.assertNotIn(CLIENT_ID, output)
        self.assertIn("RELEASE_APP_CLIENT_ID set", output)

    def test_squash_message_names_breaking_changes_when_blank(self):
        self.assertIn("breaking changes need `!` in the PR title", check(healthy(), "squash message").detail)
        responses = healthy()
        responses[("GET", R)]["squash_merge_commit_message"] = "PR_BODY"
        item = check(responses, "squash message")
        self.assertEqual((item.status, item.detail), ("ok", "PR_BODY"))

    def test_default_branch_and_settings_failures(self):
        responses = healthy()
        responses[("GET", R)].update(default_branch="main", allow_rebase_merge=True)
        code, output, _ = run(responses)
        self.assertEqual(code, 1)
        default = check(responses, "default branch")
        settings = check(responses, "settings")
        self.assertEqual((default.status, settings.status), ("fail", "fail"))
        self.assertIn("allow_rebase_merge", settings.detail)
        self.assertNotIn("allow_squash_merge", settings.detail)

    def test_ruleset_shape_failures(self):
        responses = healthy()
        set_rule(responses[("GET", f"{R}/rulesets/12")], "pull_request", allowed_merge_methods=["merge", "squash"])
        responses[("GET", RULESETS)] = [summary(key) for key in ("dev", "main", "release")]
        responses[("GET", f"{R}/rulesets/11")]["bypass_actors"] = [
            {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
        code, output, _ = run(responses)
        self.assertEqual(code, 1)
        main_check = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual(main_check.status, "fail")
        self.assertIn("merge methods", main_check.detail)
        tags_check = check(responses, "ruleset ci-kit/flow/tags")
        self.assertEqual((tags_check.status, tags_check.detail), ("fail", "missing"))
        dev_check = check(responses, "ruleset ci-kit/flow/dev")
        self.assertEqual(dev_check.status, "fail")
        self.assertIn("bypass actors", dev_check.detail)
        self.assertEqual(check(responses, "ruleset ci-kit/flow/release").status, "ok")

    def test_ruleset_enforcement_target_and_include_failures(self):
        responses = healthy()
        responses[("GET", f"{R}/rulesets/13")].update(
            enforcement="evaluate", conditions={"ref_name": {"include": ["refs/heads/rel/**"], "exclude": []}})
        responses[("GET", f"{R}/rulesets/14")]["target"] = "branch"
        release = check(responses, "ruleset ci-kit/flow/release")
        self.assertEqual(release.status, "fail")
        self.assertIn("enforcement is evaluate", release.detail)
        self.assertIn("refs/heads/rel/**", release.detail)
        tags = check(responses, "ruleset ci-kit/flow/tags")
        self.assertEqual(tags.status, "fail")
        self.assertIn("target is branch", tags.detail)

    def test_ruleset_detail_names_the_approvals_count(self):
        responses = healthy()
        for identifier in (11, 12):
            set_rule(responses[("GET", f"{R}/rulesets/{identifier}")], "pull_request",
                     required_approving_review_count=2, require_last_push_approval=True)
        item = check(responses, "ruleset ci-kit/flow/dev")
        self.assertEqual(item.status, "warn")
        self.assertIn("2 approvals", item.detail)
        self.assertIn("the automatic back-merge would wait for a person", item.detail)
        main_check = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual(main_check.status, "ok")
        self.assertIn("2 approvals", main_check.detail)
        self.assertIn("0 approvals", check(healthy(), "ruleset ci-kit/flow/main").detail)

    def test_review_flags_must_match_the_branch_model(self):
        for key, identifier in (("dev", 11), ("main", 12)):
            for flag, value in branch_model.pull_request_flags(branch_model.FLEET_APPROVALS).items():
                with self.subTest(profile=key, flag=flag):
                    responses = healthy()
                    set_rule(responses[("GET", f"{R}/rulesets/{identifier}")], "pull_request", **{flag: not value})
                    item = check(responses, f"ruleset ci-kit/flow/{key}")
                    self.assertEqual(item.status, "fail")
                    self.assertIn(f"{flag} is {'on' if not value else 'off'}, expected {'on' if value else 'off'}",
                                  item.detail)

    def test_rulesets_written_with_one_approval_pass_their_review_flags(self):
        responses = healthy()
        for key in ("dev", "main"):
            responses[("GET", f"{R}/rulesets/{RULESET_IDS[key]}")] = {
                "id": RULESET_IDS[key], "source_type": "Repository",
                **reconcile.build_profile_desired(key, CHECKS[key], "active", approvals=1)}
        dev = check(responses, "ruleset ci-kit/flow/dev")
        self.assertEqual(dev.status, "warn")
        self.assertIn("1 approvals", dev.detail)
        main_check = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual(main_check.status, "ok", main_check.detail)
        self.assertIn("1 approvals", main_check.detail)

    def test_last_push_approval_must_follow_the_approvals_count(self):
        for approvals, last_push, expected in ((0, True, "require_last_push_approval is on, expected off"),
                                               (1, False, "require_last_push_approval is off, expected on")):
            with self.subTest(approvals=approvals):
                responses = healthy()
                set_rule(responses[("GET", f"{R}/rulesets/12")], "pull_request",
                         required_approving_review_count=approvals, require_last_push_approval=last_push)
                item = check(responses, "ruleset ci-kit/flow/main")
                self.assertEqual(item.status, "fail")
                self.assertIn(expected, item.detail)

    def test_approvals_count_that_is_not_a_count_fails(self):
        for value in (-1, "1", None, True):
            with self.subTest(value=value):
                responses = healthy()
                set_rule(responses[("GET", f"{R}/rulesets/11")], "pull_request", required_approving_review_count=value)
                item = check(responses, "ruleset ci-kit/flow/dev")
                self.assertEqual(item.status, "fail")
                self.assertIn("required_approving_review_count is", item.detail)
                self.assertIn("expected a non-negative integer", item.detail)

    def test_tags_update_rule_allowing_fetch_and_merge_fails(self):
        responses = healthy()
        set_rule(responses[("GET", f"{R}/rulesets/14")], "update", update_allows_fetch_and_merge=True)
        item = check(responses, "ruleset ci-kit/flow/tags")
        self.assertEqual(item.status, "fail")
        self.assertIn("update_allows_fetch_and_merge is on, expected off", item.detail)

    def test_strict_status_check_policy_must_match_the_profile(self):
        responses = healthy()
        set_rule(responses[("GET", f"{R}/rulesets/11")], "required_status_checks", strict_required_status_checks_policy=True)
        set_rule(responses[("GET", f"{R}/rulesets/12")], "required_status_checks", strict_required_status_checks_policy=False)
        dev = check(responses, "ruleset ci-kit/flow/dev")
        main_check = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual((dev.status, main_check.status), ("fail", "fail"))
        self.assertIn("strict status checks are on, expected off", dev.detail)
        self.assertIn("strict status checks are off, expected on", main_check.detail)

    def test_code_scanning_is_the_only_extra_rule_accepted_on_dev_and_main(self):
        responses = healthy()
        responses[("GET", f"{R}/rulesets/11")]["rules"].append(reconcile._code_scanning_rule("errors"))
        dev = check(responses, "ruleset ci-kit/flow/dev")
        self.assertEqual(dev.status, "ok")
        self.assertIn("code_scanning", dev.detail)
        responses[("GET", f"{R}/rulesets/12")]["rules"].append({"type": "creation"})
        responses[("GET", f"{R}/rulesets/14")]["rules"].append(reconcile._code_scanning_rule("errors"))
        main_check = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual(main_check.status, "fail")
        self.assertIn("creation", main_check.detail)
        tags = check(responses, "ruleset ci-kit/flow/tags")
        self.assertEqual(tags.status, "fail")
        self.assertIn("code_scanning", tags.detail)

    def test_missing_rule_fails(self):
        responses = healthy()
        detail = responses[("GET", f"{R}/rulesets/14")]
        detail["rules"] = [rule for rule in detail["rules"] if rule["type"] != "deletion"]
        item = check(responses, "ruleset ci-kit/flow/tags")
        self.assertEqual(item.status, "fail")
        self.assertIn("deletion", item.detail)

    def test_excluded_ref_fails(self):
        responses = healthy()
        responses[("GET", f"{R}/rulesets/11")]["conditions"]["ref_name"]["exclude"] = ["refs/heads/dev"]
        item = check(responses, "ruleset ci-kit/flow/dev")
        self.assertEqual(item.status, "fail")
        self.assertIn("exclude is refs/heads/dev, expected none", item.detail)

    def test_hidden_bypass_list_is_unknown(self):
        responses = healthy()
        del responses[("GET", f"{R}/rulesets/12")]["bypass_actors"]
        code, output, _ = run(responses)
        item = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual(item.status, "unknown")
        self.assertIn("token cannot see the bypass list", item.detail)
        self.assertEqual(code, 1, output)

    def test_hidden_bypass_list_does_not_hide_a_failure(self):
        responses = healthy()
        detail = responses[("GET", f"{R}/rulesets/12")]
        del detail["bypass_actors"]
        set_rule(detail, "pull_request", allowed_merge_methods=["merge", "squash"])
        item = check(responses, "ruleset ci-kit/flow/main")
        self.assertEqual(item.status, "fail")
        self.assertIn("merge methods", item.detail)
        self.assertIn("token cannot see the bypass list", item.detail)

    def test_required_checks_must_differ_only_by_the_guard(self):
        responses = healthy()
        set_rule(responses[("GET", f"{R}/rulesets/12")], "required_status_checks",
                 required_status_checks=[{"context": "Validate"}])
        item = check(responses, "required checks")
        self.assertEqual(item.status, "fail")
        self.assertIn(branch_model.GUARD_CONTEXT, item.detail)

    def test_unreadable_rulesets_are_unknown(self):
        responses = healthy()
        responses[("GET", RULESETS)] = forbidden()
        results = {item.name: item for item in checks_of(responses)}
        for name in ("ruleset ci-kit/flow/dev", "required checks", "other rulesets"):
            self.assertEqual(results[name].status, "unknown", name)
            self.assertIn("token cannot read", results[name].detail)

    def test_release_answers_outcomes(self):
        responses = healthy()
        responses[("GET", ANSWERS)] = content("_commit: v1.0.0\nrelease_flow: release-please\n")
        item = check(responses, "release answers")
        self.assertEqual((item.status, item.detail), (
            "fail", "release_flow: release-please is not supported since ci-kit 5.0.0 (CIK-REL-016): "
                    "move to the branch flow with ci-kit v4.6.x first"))
        responses[("GET", ANSWERS)] = content("_commit: v1.0.0\n")
        responses[("GET", DECLARATION)] = not_found()
        self.assertEqual(check(responses, "release answers").status, "fail")
        responses[("GET", ANSWERS)] = content("- not\n- a mapping\n")
        item = check(responses, "release answers")
        self.assertEqual((item.status, item.detail), ("fail", ".copier-answers.release.yml on dev is not a mapping"))
        responses[("GET", ANSWERS)] = not_found()
        responses[("GET", DECLARATION)] = not_found()
        item = check(responses, "release answers")
        self.assertEqual((item.status, item.detail), (
            "fail", "neither .copier-answers.release.yml nor .ci/modules/release.yml on dev: "
                    "the release module is not installed"))
        responses[("GET", ANSWERS)] = forbidden()
        item = check(responses, "release answers")
        self.assertEqual(item.status, "unknown")
        self.assertIn("token cannot read", item.detail)

    def test_release_answers_branch_still_ok(self):
        item = check(healthy(), "release answers")
        self.assertEqual((item.status, item.detail), ("ok", "release_flow: branch"))

    def test_release_answers_without_release_flow_read_the_declaration(self):
        responses = healthy()
        responses[("GET", ANSWERS)] = content("_commit: v5.0.0\nmodule: release\n")
        responses[("GET", DECLARATION)] = content("schema_version: 1\nflow: branch\n")
        item = check(responses, "release answers")
        self.assertEqual((item.status, item.detail),
                         ("ok", "no release_flow answer; .ci/modules/release.yml says flow: branch"))

    def test_release_answers_without_release_flow_and_no_branch_declaration_fail(self):
        expected = ("fail", ".copier-answers.release.yml has no release_flow answer and "
                            ".ci/modules/release.yml on dev does not say flow: branch")
        for label, declaration in (("absent", not_found()), ("no flow", content("schema_version: 1\n")),
                                   ("another flow", content("schema_version: 1\nflow: release-please\n")),
                                   ("not yaml", content("flow: [branch\n")),
                                   ("not base64", {"type": "file", "encoding": "base64", "content": "!!"}),
                                   ("a directory", [{"name": "release.yml", "type": "file"}])):
            with self.subTest(label):
                responses = healthy()
                responses[("GET", ANSWERS)] = content("_commit: v5.0.0\nmodule: release\n")
                responses[("GET", DECLARATION)] = declaration
                item = check(responses, "release answers")
                self.assertEqual((item.status, item.detail), expected)

    def test_release_please_answers_are_unsupported(self):
        for answers, flow in (("release_flow: release-please\n", "release-please"),
                              ("release_mode: single\n", "release-please"),
                              ("release_mode: single\nrelease_flow: manifest\n", "manifest")):
            with self.subTest(answers=answers):
                responses = healthy()
                responses[("GET", ANSWERS)] = content("_commit: v4.6.1\n" + answers)
                item = check(responses, "release answers")
                self.assertEqual(item.status, "fail")
                self.assertIn("CIK-REL-016", item.detail)
                self.assertTrue(item.detail.startswith(f"release_flow: {flow} is not supported since ci-kit 5.0.0"),
                                item.detail)

    def test_v5_consumer_is_healthy(self):
        responses = healthy()
        responses[("GET", ANSWERS)] = content("_commit: v5.0.0\nmodule: release\n")
        responses[("GET", DECLARATION)] = content("schema_version: 1\nflow: branch\n")
        code, output, _ = run(responses)
        self.assertEqual(code, 0, output)

    def test_declaration_without_copier_answers_is_installed(self):
        responses = healthy()
        responses[("GET", ANSWERS)] = not_found()
        responses[("GET", DECLARATION)] = content("release_flow: branch\n")
        item = check(responses, "release answers")
        self.assertEqual((item.status, item.detail), ("ok", "no Copier answers; .ci/modules/release.yml is on dev"))
        responses[("GET", DECLARATION)] = forbidden()
        self.assertEqual(check(responses, "release answers").status, "unknown")

    def test_release_please_directory_outcomes(self):
        responses = healthy()
        responses[("GET", RELEASE_PLEASE)] = [{"name": "config.json", "type": "file"}]
        item = check(responses, "release-please directory")
        self.assertEqual((item.status, item.detail), (
            "fail", ".github/release-please/ is still on dev: remove it (Copier does not delete it)"))
        responses[("GET", RELEASE_PLEASE)] = forbidden()
        self.assertEqual(check(responses, "release-please directory").status, "unknown")

    def test_missing_dev_branch_fails_both_answer_checks(self):
        responses = healthy()
        responses[("GET", ANSWERS)] = not_found()
        responses[("GET", DECLARATION)] = not_found()
        responses[("GET", f"{R}/branches/dev")] = not_found()
        answers = check(responses, "release answers")
        directory = check(responses, "release-please directory")
        self.assertEqual((answers.status, directory.status), ("fail", "fail"))
        self.assertIn("no dev branch", directory.detail)

    def test_unpublished_guard_is_a_warning_before_the_first_release(self):
        responses = healthy()
        responses[("GET", f"{R}/pulls?state=all&base=main&sort=updated&direction=desc&per_page=30")] = [
            {"number": 3, "merged_at": "2026-11-01T10:00:00Z", "head": {"ref": "dev", "sha": "a" * 40}}]
        code, output, _ = run(responses)
        item = check(responses, "published contexts")
        self.assertEqual(item.status, "warn")
        self.assertIn("expected until the first release PR", item.detail)
        self.assertEqual(code, 0, output)

    def test_unpublished_dev_context_fails(self):
        responses = healthy()
        set_rule(responses[("GET", f"{R}/rulesets/11")], "required_status_checks",
                 required_status_checks=[{"context": "Validate"}, {"context": "Lint"}])
        item = check(responses, "published contexts")
        self.assertEqual(item.status, "fail")
        self.assertIn("Lint", item.detail)
        self.assertIn("#7", item.detail)

    def test_main_not_ancestor_of_dev_names_the_back_merge(self):
        responses = healthy()
        responses[("GET", COMPARE)] = {"status": "diverged", "ahead_by": 1, "behind_by": 4}
        responses[("GET", OPEN_DEV_PULLS)] = [
            {"number": 11, "head": {"ref": "feat/other"}},
            {"number": 12, "head": {"ref": "back-merge/v1.2.0"}},
        ]
        code, _, _ = run(responses)
        item = check(responses, "main ancestor of dev")
        self.assertEqual(code, 1)
        self.assertEqual(item.status, "fail")
        self.assertIn("#12", item.detail)
        self.assertNotIn("#11", item.detail)
        self.assertIn("main is not an ancestor of dev (compare status: diverged", item.detail)

    def test_forbidden_endpoint_is_unknown_not_a_crash(self):
        responses = healthy()
        responses[("GET", INSTALLATIONS)] = forbidden()
        code, output, _ = run(responses)
        self.assertEqual(code, 1)
        results = {item.name: item for item in checks_of(responses)}
        self.assertEqual(results["release app"].status, "unknown")
        self.assertIn("token cannot read", results["release app"].detail)
        self.assertEqual(results["main ancestor of dev"].status, "ok")
        self.assertEqual(results["other rulesets"].status, "ok")

    def test_release_app_failures(self):
        responses = healthy()
        responses[("GET", f"{R}/actions/organization-secrets?per_page=100")] = {"secrets": []}
        item = check(responses, "release app")
        self.assertEqual(item.status, "fail")
        self.assertIn("RELEASE_APP_PRIVATE_KEY missing", item.detail)
        responses = healthy()
        responses[("GET", f"{R}/actions/organization-variables?per_page=100")] = {"variables": []}
        item = check(responses, "release app")
        self.assertEqual(item.status, "fail")
        self.assertIn("RELEASE_APP_CLIENT_ID missing", item.detail)
        responses = healthy()
        responses[("GET", INSTALLATIONS)]["installations"][1]["suspended_at"] = "2026-12-01T00:00:00Z"
        item = check(responses, "release app")
        self.assertEqual(item.status, "fail")
        self.assertIn("suspended", item.detail)
        self.assertNotIn(CLIENT_ID, item.detail)
        responses[("GET", INSTALLATIONS)] = {"installations": []}
        self.assertEqual(check(responses, "release app").status, "fail")

    def test_release_app_with_selected_repositories_must_list_the_repository(self):
        responses = healthy()
        responses[("GET", INSTALLATIONS)]["installations"][1]["repository_selection"] = "selected"
        responses[("GET", "user/installations/55/repositories?per_page=100")] = {
            "total_count": 1, "repositories": [{"full_name": REPOSITORY}]}
        self.assertEqual(check(responses, "release app").status, "ok")
        responses[("GET", "user/installations/55/repositories?per_page=100")] = {
            "total_count": 1, "repositories": [{"full_name": "acme/other"}]}
        item = check(responses, "release app")
        self.assertEqual(item.status, "fail")
        self.assertIn("not installed on acme/widgets", item.detail)

    def refused_listing(self, pulls):
        responses = healthy()
        responses[("GET", INSTALLATIONS)]["installations"][1]["repository_selection"] = "selected"
        responses[("GET", APP_REPOSITORIES)] = forbidden()
        responses[("GET", APP_PULLS)] = pulls
        return responses

    def test_refused_listing_is_proved_by_a_pull_request_of_the_app(self):
        responses = self.refused_listing([
            {"number": 9, "user": {"login": "someone"}},
            {"number": 7, "user": {"login": "acme-release[bot]"}},
        ])
        item = check(responses, "release app")
        self.assertEqual(item.status, "ok")
        self.assertIn("not verified", item.detail)
        self.assertIn("this token cannot list them; acme-release opened pull request #7 here", item.detail)
        self.assertEqual(run(responses)[0], 0)

    def test_refused_listing_without_a_pull_request_of_the_app_warns(self):
        responses = self.refused_listing([{"number": 9, "user": {"login": "other-app[bot]"}}, {"number": 3}])
        item = check(responses, "release app")
        self.assertEqual(item.status, "warn")
        self.assertIn("none of the last 100 updated pull requests here was opened by acme-release", item.detail)
        self.assertIn("(expected until the first release pull request)", item.detail)
        self.assertEqual(run(responses)[0], 0)

    def test_refused_listing_and_unreadable_pull_requests_is_unknown(self):
        item = check(self.refused_listing(forbidden()), "release app")
        self.assertEqual(item.status, "unknown")
        self.assertIn("token cannot read", item.detail)
        self.assertEqual(run(self.refused_listing(forbidden()))[0], 1)

    def test_refused_listing_of_an_installation_without_a_slug_is_unknown(self):
        for slug in (None, "", 7):
            responses = self.refused_listing([{"number": 7, "user": {"login": "None[bot]"}}])
            responses[("GET", INSTALLATIONS)]["installations"][1]["app_slug"] = slug
            item = check(responses, "release app")
            self.assertEqual(item.status, "unknown", slug)
            self.assertIn("token cannot read", item.detail)

    def test_refused_listing_does_not_hide_a_missing_secret(self):
        responses = self.refused_listing([])
        responses[("GET", f"{R}/actions/organization-secrets?per_page=100")] = {"secrets": []}
        item = check(responses, "release app")
        self.assertEqual(item.status, "fail")
        self.assertIn("RELEASE_APP_PRIVATE_KEY missing", item.detail)

    def test_other_active_ruleset_on_default_branch_warns(self):
        responses = healthy()
        responses[("GET", RULESETS)] = [*responses[("GET", RULESETS)],
                                        {"id": 20, "name": "main", "target": "branch", "enforcement": "active"},
                                        {"id": 21, "name": "old", "target": "branch", "enforcement": "disabled"},
                                        {"id": 22, "name": "feature", "target": "branch", "enforcement": "active"}]
        responses[("GET", f"{R}/rulesets/20")] = {
            "id": 20, "name": "main", "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}, "rules": []}
        responses[("GET", f"{R}/rulesets/22")] = {
            "id": 22, "name": "feature", "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/feature/**"], "exclude": []}}, "rules": []}
        code, output, _ = run(responses)
        warnings = [item for item in checks_of(responses) if item.name == "other rulesets"]
        self.assertEqual([item.status for item in warnings], ["warn"])
        self.assertIn("main", warnings[0].detail)
        self.assertEqual(code, 0, output)

    def test_foreign_rule_from_an_all_branches_ruleset_warns(self):
        # Regression guard: an active ~ALL ruleset was reported as "none on dev or main".
        responses = healthy()
        responses[("GET", RULESETS)] = [*responses[("GET", RULESETS)],
                                        {"id": 30, "name": "everything", "target": "branch", "enforcement": "active"}]
        responses[("GET", f"{R}/rulesets/30")] = {
            "id": 30, "name": "everything", "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
            "rules": [{"type": "required_linear_history"}]}
        foreign = {"type": "required_linear_history", "ruleset_source_type": "Repository",
                   "ruleset_source": REPOSITORY, "ruleset_id": 30}
        for branch in ("main", "dev"):
            responses[("GET", rules_on(branch))] = [*responses[("GET", rules_on(branch))], foreign]
        code, output, _ = run(responses)
        warnings = [item for item in checks_of(responses) if item.name == "other rulesets"]
        self.assertEqual([item.status for item in warnings], ["warn", "warn"])
        self.assertIn("everything on main: required_linear_history", warnings[0].detail)
        self.assertIn("everything on dev: required_linear_history", warnings[1].detail)
        self.assertEqual(code, 0, output)

    def test_foreign_rules_from_a_pattern_or_organization_ruleset_warn(self):
        responses = healthy()
        responses[("GET", rules_on("main"))] = [
            *responses[("GET", rules_on("main"))],
            {"type": "pull_request", "ruleset_source_type": "Organization", "ruleset_source": "acme",
             "ruleset_id": 40, "parameters": {"required_approving_review_count": 2}},
            {"type": "commit_message_pattern", "ruleset_source_type": "Organization", "ruleset_source": "acme",
             "ruleset_id": 40}]
        responses[("GET", rules_on("dev"))] = [
            *responses[("GET", rules_on("dev"))],
            {"type": "deletion", "ruleset_source_type": "Repository", "ruleset_source": REPOSITORY, "ruleset_id": 41}]
        warnings = [item for item in checks_of(responses) if item.name == "other rulesets"]
        self.assertEqual([item.status for item in warnings], ["warn", "warn"])
        self.assertIn("ruleset 40 (Organization acme) on main: commit_message_pattern, pull_request", warnings[0].detail)
        self.assertIn("ruleset 41 (Repository acme/widgets) on dev: deletion", warnings[1].detail)

    def test_classic_branch_protection_warns(self):
        responses = healthy()
        responses[("GET", protection_of("main"))] = {"url": "https://example.test"}
        responses[("GET", protection_of("dev"))] = forbidden()
        results = [item for item in checks_of(responses) if item.name == "other rulesets"]
        self.assertEqual([(item.status, item.detail) for item in results], [
            ("warn", "classic branch protection is also on main"),
            ("unknown", "token cannot read the classic branch protection of dev"),
        ])

    def test_nothing_foreign_is_ok_and_a_missing_dev_is_not_a_crash(self):
        item = check(healthy(), "other rulesets")
        self.assertEqual((item.status, item.detail), ("ok", "none on dev or main"))
        responses = healthy()
        responses[("GET", rules_on("dev"))] = not_found()
        responses[("GET", protection_of("dev"))] = not_found()
        self.assertEqual(check(responses, "other rulesets").status, "ok")

    def test_one_bad_answer_does_not_hide_the_other_checks(self):
        # Regression guard: a ref_name list raised a traceback and printed nothing.
        responses = healthy()
        responses[("GET", f"{R}/rulesets/11")]["conditions"]["ref_name"] = ["refs/heads/dev"]
        code, output, _ = run(responses)
        results = checks_of(responses)
        self.assertEqual(code, 1)
        self.assertEqual(len(output.splitlines()), len(results))
        item = next(item for item in results if item.name == "ruleset ci-kit/flow/dev")
        self.assertEqual((item.status, item.detail), ("unknown", "unexpected answer: AttributeError"))
        self.assertEqual(results[0], collect(REPOSITORY, FakeGh(REPOSITORY, healthy()))[0])
        self.assertEqual(sum(item.status == "ok" for item in results), len(results) - 1)

    def test_keyboard_interrupt_is_not_caught(self):
        responses = healthy()
        with mock.patch("ci_kit.release.doctor._main_ancestor_of_dev", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            checks_of(responses)

    def test_app_repository_list_is_matched_without_case(self):
        responses = healthy()
        responses[("GET", INSTALLATIONS)]["installations"][1]["repository_selection"] = "selected"
        responses[("GET", "user/installations/55/repositories?per_page=100")] = {
            "total_count": 1, "repositories": [{"full_name": "Acme/Widgets"}]}
        self.assertEqual(check(responses, "release app").status, "ok")

    def test_text_from_github_is_printed_on_one_line(self):
        responses = healthy()
        responses[("GET", RULESETS)] = [*responses[("GET", RULESETS)],
                                        {"id": 20, "name": "evil\n::error::x\u2028::warning::y\u2029z", "target": "branch", "enforcement": "active"}]
        responses[("GET", f"{R}/rulesets/20")] = {
            "id": 20, "name": "evil\n::error::x\u2028::warning::y\u2029z", "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/dev"], "exclude": []}}, "rules": []}
        _, output, _ = run(responses)
        lines = output.splitlines()
        self.assertEqual(len(lines), len(checks_of(responses)))
        self.assertFalse(any(line.startswith("::") for line in lines), output)
        self.assertIn("evil ::error::x ::warning::y z", output)

    def test_lists_are_read_to_their_end(self):
        responses = healthy()
        filler = [{"id": 1000 + index, "name": f"old-{index}", "target": "branch", "enforcement": "disabled"}
                  for index in range(100)]
        responses[("GET", RULESETS)] = filler
        responses[("GET", f"{RULESETS}&page=2")] = [summary(key) for key in branch_model.PROFILES]
        variables = f"{R}/actions/organization-variables?per_page=100"
        responses[("GET", variables)] = {"variables": [{"name": f"V{index}", "value": "x"} for index in range(100)]}
        responses[("GET", f"{variables}&page=2")] = {"variables": [{"name": "RELEASE_APP_CLIENT_ID", "value": CLIENT_ID}]}
        code, output, gh = run(responses)
        self.assertEqual(code, 0, output)
        self.assertIn(("GET", f"{RULESETS}&page=2", None), gh.calls)

    def test_other_errors_are_unknown_with_the_message(self):
        responses = healthy()
        responses[("GET", COMPARE)] = ReleaseError("gh api GET compare timed out after 60s")
        item = check(responses, "main ancestor of dev")
        self.assertEqual((item.status, item.detail), ("unknown", "gh api GET compare timed out after 60s"))

    def test_last_release_uses_the_checkout(self):
        with mock.patch("ci_kit.release.doctor.last_tag", return_value="v1.4.0") as last_tag:
            results = checks_of(healthy(), Path("."))
            self.assertEqual(results[-1].name, "last release")
            self.assertEqual((results[-1].status, results[-1].detail), ("ok", "v1.4.0"))
            last_tag.assert_called_once_with(Path("."))
            last_tag.return_value = None
            self.assertEqual(checks_of(healthy(), Path("."))[-1].detail, "none: the first release will be 0.1.0")
        self.assertNotIn("last release", [item.name for item in checks_of(healthy())])


class ReleaseDoctorCliTest(unittest.TestCase):
    def setUp(self):
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop("GITHUB_ACTIONS", None)

    def test_cli_wires_release_doctor(self):
        with mock.patch("ci_kit.release.gh.Gh", return_value=FakeGh(REPOSITORY, healthy())) as gh:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["release", "doctor", "--repository", REPOSITORY])
        self.assertEqual(code, 0)
        self.assertIn("ok", out.getvalue())
        gh.assert_called_once_with(REPOSITORY)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            main(["release", "doctor"])
        self.assertEqual(raised.exception.code, 2)

    def test_cli_passes_the_checkout(self):
        with mock.patch("ci_kit.release.gh.Gh", return_value=FakeGh(REPOSITORY, healthy())), \
                mock.patch("ci_kit.release.doctor.last_tag", return_value="v2.0.0"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["release", "doctor", "--repository", REPOSITORY, "--checkout", "."])
        self.assertEqual(code, 0)
        self.assertIn("last release: v2.0.0", out.getvalue())

    def test_cli_reports_a_release_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["release", "doctor", "--repository", "not a repository"])
        self.assertEqual(code, 1)
        self.assertTrue(err.getvalue().startswith("ci-kit release doctor: invalid repository"), err.getvalue())


if __name__ == "__main__":
    unittest.main()
