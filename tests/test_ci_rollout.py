from __future__ import annotations

import base64
from contextlib import ExitStack, redirect_stdout
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rollout_copier_fleet as rollout
import verify_ci_gate as gate

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
GITHUB_RUN_VARIABLES = ("GITHUB_EVENT_NAME", "GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")
OTHER = "b" * 40
REPO = "quokkify/skills"
KIT = "quokkify/ci-kit"
CUSTOM_GITLEAKS = "Scan current tree (legacy history pending baseline)"


def workflow(sha=SHA, outcome="success", status="completed", identifier=1):
    return {"id": identifier, "head_sha": sha, "head_branch": "main", "event": "push",
            "status": status, "conclusion": outcome}


def check(name, sha=SHA, outcome="success", status="completed", app="github-actions"):
    return {"id": 1, "head_sha": sha, "name": name, "status": status,
            "conclusion": outcome, "app": {"slug": app}}


def module_only_api(security=b"codeql: true\ngitleaks: true\n"):
    def read(endpoint, *, missing_ok=False):
        if "/.copier-answers.security.yml?" in endpoint:
            content = security
        elif "/.copier-answers.core.yml?" in endpoint:
            content = b"_commit: v1.2.3\n_src_path: gh:quokkify/ci-kit\n"
        else:
            raise AssertionError(endpoint)
        return {"content": base64.b64encode(content).decode()}
    return read


def pilot_api(answers=b""):
    """Serve the same answers for the core and security answers files."""
    def read(endpoint, *, missing_ok=False):
        if not any(f"/{name}?" in endpoint for name in (".copier-answers.core.yml", ".copier-answers.security.yml")):
            raise AssertionError(endpoint)
        content = b"_commit: v1.2.3\n_src_path: gh:quokkify/ci-kit\n" + answers
        return {"content": base64.b64encode(content).decode()}
    return read


class ReleaseGateTests(unittest.TestCase):
    def test_success_is_exact_sha_and_both_workflows(self):
        with patch.object(gate, "pages", return_value=[workflow()]) as reads:
            self.assertTrue(gate.release_ready(REPO, SHA))
            self.assertEqual(reads.call_count, 2)
            self.assertIn("head_sha=" + SHA, reads.call_args.args[0])

    def test_absent_wrong_sha_and_pending_do_not_pass(self):
        for runs in ([], [workflow(OTHER)], [workflow(status="in_progress")]):
            with self.subTest(runs=runs), patch.object(gate, "pages", return_value=runs):
                self.assertFalse(gate.release_ready(REPO, SHA))

    def test_latest_pending_run_supersedes_older_success(self):
        with patch.object(gate, "pages", return_value=[workflow(), workflow(status="queued", identifier=2)]):
            self.assertFalse(gate.release_ready(REPO, SHA))

    def test_failure_and_action_required_fail_closed(self):
        for outcome in ("failure", "cancelled", "skipped", "action_required"):
            with self.subTest(outcome=outcome), patch.object(gate, "pages", return_value=[workflow(outcome=outcome)]):
                with self.assertRaises(gate.GateError):
                    gate.release_ready(REPO, SHA)

    def test_api_error_and_empty_checks_timeout(self):
        with patch.object(gate.time, "sleep"), \
             patch.object(gate.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["gh"])):
            with self.assertRaises(gate.GateError):
                gate.api("repos/example")
        with self.assertRaises(gate.GateError):
            gate.wait_until(lambda: False, timeout=0)

    @staticmethod
    def pull(head="release/4.5.3", merge=SHA, merged_at="2026-12-14T00:00:00Z", repo="Quokkify/CI-Kit"):
        return {"merged_at": merged_at, "merge_commit_sha": merge, "base": {"ref": "main"},
                "head": {"ref": head, "repo": {"full_name": repo}}}

    @staticmethod
    def fake_api(pulls, commit=None, second=None, calls=None):
        def read(endpoint, *, missing_ok=False):
            if calls is not None:
                calls.append(endpoint)
            if "/pulls?" in endpoint:
                return pulls
            if endpoint.endswith("/commits/" + SHA):
                return commit
            return second
        return read

    def test_release_merge_found_by_its_pull_request(self):
        calls = []
        with patch.object(gate, "api", side_effect=self.fake_api([self.pull()], calls=calls)):
            self.assertTrue(gate.is_release_merge(KIT, SHA))
        self.assertEqual(len(calls), 1)
        self.assertIn("pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100", calls[0])

    def test_accepted_pull_request_without_a_release_head_is_not_a_release(self):
        generated = {"commit": {"message": "chore(release): 4.5.3"}}
        for head in ("feature/x", "release/4.5", "release/04.5.3"):
            calls = []
            fake = self.fake_api([self.pull(head=head)], {"parents": [{"sha": OTHER}, {"sha": "c" * 40}]},
                                 generated, calls)
            with self.subTest(head=head), patch.object(gate, "api", side_effect=fake):
                self.assertFalse(gate.is_release_merge(KIT, SHA))
                self.assertEqual(len(calls), 1)

    def test_unaccepted_pull_requests_fall_back_to_the_commit(self):
        for label, pull in (("fork", self.pull(repo="someone/ci-kit")),
                            ("unmerged", self.pull(merged_at=None)),
                            ("other merge", self.pull(merge=OTHER))):
            calls = []
            fake = self.fake_api([pull], {"parents": [{"sha": OTHER}]}, calls=calls)
            with self.subTest(label), patch.object(gate, "api", side_effect=fake):
                self.assertFalse(gate.is_release_merge(KIT, SHA))
                self.assertEqual(len(calls), 2)
                self.assertTrue(calls[1].endswith("/commits/" + SHA))

    def test_release_merge_found_by_its_second_parent_when_the_list_lags(self):
        commit = {"parents": [{"sha": OTHER}, {"sha": "c" * 40}]}
        for subject in ("chore(release): 4.5.3", "chore(release): refresh 4.5.3"):
            calls = []
            fake = self.fake_api([], commit, {"commit": {"message": subject + "\n\nbody"}}, calls)
            with self.subTest(subject=subject), patch.object(gate, "api", side_effect=fake):
                self.assertTrue(gate.is_release_merge(KIT, SHA))
                self.assertTrue(calls[-1].endswith("/commits/" + "c" * 40))

    def test_human_second_parent_is_not_a_release(self):
        fake = self.fake_api([], {"parents": [{"sha": OTHER}, {"sha": "c" * 40}]}, {"commit": {"message": "fix: x"}})
        with patch.object(gate, "api", side_effect=fake):
            self.assertFalse(gate.is_release_merge(KIT, SHA))

    def test_malformed_answers_fail_closed(self):
        with patch.object(gate, "api", side_effect=self.fake_api({})):
            with self.assertRaises(gate.GateError):
                gate.is_release_merge(KIT, SHA)
        with patch.object(gate, "api", side_effect=self.fake_api([], {"sha": SHA})):
            with self.assertRaises(gate.GateError):
                gate.is_release_merge(KIT, SHA)

    def run_main(self, *argv):
        output = io.StringIO()
        with patch.object(sys, "argv", ["gate", *argv]), redirect_stdout(output):
            return gate.main(), output.getvalue()

    def test_release_merge_gate_skips_an_ordinary_push(self):
        with patch.object(gate, "is_release_merge", return_value=False), \
             patch.object(gate, "release_ready") as ready:
            code, output = self.run_main("--repository", KIT, "--sha", SHA, "--release-merge")
        self.assertEqual(code, 0)
        ready.assert_not_called()
        self.assertIn("Not a release merge", output)

    def test_release_merge_gate_waits_for_both_push_runs(self):
        with patch.object(gate, "is_release_merge", return_value=True), \
             patch.object(gate, "release_ready", return_value=True) as ready:
            code, _ = self.run_main("--repository", KIT, "--sha", SHA, "--release-merge")
        self.assertEqual(code, 0)
        ready.assert_called_once_with(KIT, SHA)

    def test_release_merge_gate_never_reads_the_main_head(self):
        calls = []
        with patch.object(gate, "api", side_effect=self.fake_api([self.pull()], calls=calls)), \
             patch.object(gate, "pages", return_value=[workflow()]):
            code, _ = self.run_main("--repository", KIT, "--sha", SHA, "--release-merge")
        self.assertEqual(code, 0)
        self.assertTrue(calls)
        self.assertFalse([call for call in calls if call.endswith("commits/main")])

    def test_branch_is_a_parameter(self):
        with patch.object(gate, "pages", return_value=[workflow()]) as reads:
            self.assertFalse(gate.workflows_ready(KIT, SHA, ("validate-toolkit.yml",), release=True, branch="dev"))
        self.assertIn("&event=push&branch=dev", reads.call_args.args[0])

    def test_release_merge_refuses_ref_and_preflight(self):
        for extra in (("--preflight",), ("--ref", "v1.2.3")):
            with self.subTest(extra=extra), self.assertRaises(SystemExit) as raised:
                self.run_main("--repository", KIT, "--sha", SHA, "--release-merge", *extra)
            self.assertEqual(raised.exception.code, 2)

    def test_gate_runs_without_site_packages(self):
        result = subprocess.run([sys.executable, "-S", "scripts/verify_ci_gate.py", "--help"],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_preflight_verifies_merged_pending_candidate(self):
        candidate = {"merged": True, "base": {"ref": "main"}, "merge_commit_sha": OTHER}
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, [], candidate, {"sha": SHA}]), \
             patch.object(gate, "pages", return_value=[{"number": 9, "pull_request": {}}]) as pages, \
             patch.object(gate, "release_ready", return_value=True) as ready:
            self.assertTrue(gate.preflight_ready(REPO, SHA))
            self.assertEqual([call.args for call in ready.call_args_list], [(REPO, OTHER)])
            self.assertIn("labels=autorelease%3A%20pending", pages.call_args.args[0])

    def test_bad_candidate_and_advanced_main_stop(self):
        with patch.object(gate, "api", return_value={"sha": OTHER}):
            with self.assertRaises(gate.GateError):
                gate.preflight_ready(REPO, SHA)

    def test_candidate_ci_failure_and_late_main_advance_stop(self):
        candidate = {"merged": True, "base": {"ref": "main"}, "merge_commit_sha": OTHER}
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, [], candidate]), \
             patch.object(gate, "pages", return_value=[{"number": 9, "pull_request": {}}]), \
             patch.object(gate, "release_ready", return_value=False):
            self.assertFalse(gate.preflight_ready(REPO, SHA))
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, [], {"sha": OTHER}]), \
             patch.object(gate, "pages", return_value=[]), \
             patch.object(gate, "release_ready", return_value=True):
            with self.assertRaises(gate.GateError):
                gate.preflight_ready(REPO, SHA)

    def test_ordinary_push_without_candidates_does_not_wait(self):
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, [], {"sha": SHA}]), \
             patch.object(gate, "pages", return_value=[]), \
             patch.object(gate, "release_ready") as ready:
            self.assertTrue(gate.preflight_ready(REPO, SHA))
            ready.assert_not_called()
        ordinary = [{"merged_at": "2026-01-01T00:00:00Z", "head": {"ref": "feature/x"}}]
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, ordinary, {"sha": SHA}]), \
             patch.object(gate, "pages", return_value=[]), \
             patch.object(gate, "release_ready") as ready:
            self.assertTrue(gate.preflight_ready(REPO, SHA))
            ready.assert_not_called()

    def test_release_merge_trigger_without_candidates_is_waited(self):
        release = [{"merged_at": "2026-01-01T00:00:00Z", "head": {"ref": "release-please--branches--main"}}]
        for ready_result in (True, False):
            with self.subTest(ready=ready_result), \
                 patch.object(gate, "api", side_effect=[{"sha": SHA}, release, {"sha": SHA}]), \
                 patch.object(gate, "pages", return_value=[]), \
                 patch.object(gate, "release_ready", return_value=ready_result) as ready:
                self.assertEqual(gate.preflight_ready(REPO, SHA), ready_result)
                ready.assert_called_once_with(REPO, SHA)

    def test_unmerged_release_pull_on_trigger_does_not_wait(self):
        release = [{"merged_at": None, "head": {"ref": "release-please--branches--main"}}]
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, release, {"sha": SHA}]), \
             patch.object(gate, "pages", return_value=[]), \
             patch.object(gate, "release_ready") as ready:
            self.assertTrue(gate.preflight_ready(REPO, SHA))
            ready.assert_not_called()

    def test_trigger_that_is_the_candidate_is_waited_once(self):
        candidate = {"merged": True, "base": {"ref": "main"}, "merge_commit_sha": SHA}
        release = [{"merged_at": "2026-01-01T00:00:00Z", "head": {"ref": "release-please--branches--main"}}]
        for trigger_pulls in ([], release):
            with self.subTest(trigger_pulls=trigger_pulls), \
                 patch.object(gate, "api", side_effect=[{"sha": SHA}, trigger_pulls, candidate, {"sha": SHA}]), \
                 patch.object(gate, "pages", return_value=[{"number": 9, "pull_request": {}}]), \
                 patch.object(gate, "release_ready", return_value=True) as ready:
                self.assertTrue(gate.preflight_ready(REPO, SHA))
                ready.assert_called_once_with(REPO, SHA)

    def test_post_tag_checks_the_resolved_commit(self):
        with patch.object(sys, "argv", ["gate", "--repository", REPO, "--ref", "v1.2.3"]), \
             patch.object(gate, "api", return_value={"sha": OTHER}), \
             patch.object(gate, "release_ready", return_value=True) as ready:
            self.assertEqual(gate.main(), 0)
            self.assertEqual(ready.call_args.args, (REPO, OTHER))
        with patch.object(gate, "api", side_effect=[{"sha": SHA}, [], {"merged": True, "base": {"ref": "main"}, "merge_commit_sha": "bad"}]), \
             patch.object(gate, "pages", return_value=[{"number": 9, "pull_request": {}}]), \
             patch.object(gate, "release_ready", return_value=True):
            with self.assertRaises(gate.GateError):
                gate.preflight_ready(REPO, SHA)


class PilotGateTests(unittest.TestCase):
    def test_absent_wrong_sha_spoofed_and_pending_checks_block(self):
        for checks in ([], [check("Tests", OTHER)], [check("Tests", app="third-party")], [check("Tests", status="in_progress")]):
            with self.subTest(checks=checks), patch.object(gate, "pages", side_effect=[checks, []]), \
                 patch.object(gate, "workflows_ready", return_value=True):
                self.assertFalse(gate.pilot_ready(REPO, SHA, ("Tests",)))

    def test_failure_or_required_skipped_stops(self):
        for outcome in ("failure", "skipped", "action_required"):
            with self.subTest(outcome=outcome), patch.object(gate, "pages", side_effect=[[check("Tests", outcome=outcome)], []]):
                with self.assertRaises(gate.GateError):
                    gate.pilot_ready(REPO, SHA, ("Tests",))

    def test_status_cannot_spoof_actions_context(self):
        with patch.object(gate, "pages", side_effect=[[], [{"id": 1, "context": "Tests", "state": "success"}]]), \
             patch.object(gate, "workflows_ready", return_value=True):
            self.assertFalse(gate.pilot_ready(REPO, SHA, ("Tests",)))

    def test_codeql_aggregate_failure_blocks(self):
        with patch.object(gate, "pages", side_effect=[[check("Tests"), check("CodeQL", app="github-advanced-security", outcome="failure")], []]):
            with self.assertRaises(gate.GateError):
                gate.pilot_ready(REPO, SHA, ("Tests",))

    def test_interim_neutral_codeql_check_does_not_stop_a_pilot(self):
        # Regression guard: code scanning publishes a neutral CodeQL check run before every analysis uploads.
        answers = b"codeql: true\ngitleaks: true\n"
        for pr in (7, None):
            with self.subTest(pr=pr):
                self.assertNotIn("CodeQL", self.run_pilot("quokkify/gh-pages-subdir-action", answers, pr=pr))
        contexts = ("Tests",)
        runs = [check("Tests"), check("CodeQL", app="github-advanced-security", outcome="neutral")]
        workflow_runs = [{"id": 1, "head_sha": SHA, "status": "completed", "conclusion": "success"}]
        with patch.object(gate, "pages", side_effect=[runs, [], workflow_runs]):
            self.assertTrue(gate.pilot_ready(REPO, SHA, contexts))

    def test_failing_codeql_workflow_stops_pilot(self):
        workflow_runs = [{"id": 1, "head_sha": SHA, "status": "completed", "conclusion": "failure"}]
        with patch.object(gate, "pages", side_effect=[[check("Tests")], [], workflow_runs]):
            with self.assertRaisesRegex(gate.GateError, "codeql.yml failed"):
                gate.pilot_ready(REPO, SHA, ("Tests",))

    def test_no_change_verifies_version_and_freshness(self):
        with patch.object(gate, "current_snapshot", side_effect=[(SHA, "", ""), (OTHER, "", "")]), \
             patch.object(gate, "api", side_effect=pilot_api()), patch.object(gate, "wait_until"):
            with self.assertRaisesRegex(gate.GateError, "changed while checking"):
                gate.verify_pilot(REPO, None, "v1.2.3", 0)
        with patch.object(gate, "current_snapshot", return_value=(SHA, "", "")), patch.object(gate, "api", side_effect=pilot_api()):
            with self.assertRaisesRegex(gate.GateError, "is not on v2.0.0"):
                gate.verify_pilot(REPO, None, "v2.0.0", 0)

    def test_default_branch_pilot_skips_pull_request_only_checks(self):
        for pr, expected in ((None, False), (7, True)):
            with self.subTest(pr=pr), patch.object(gate, "current_snapshot", return_value=(SHA, OTHER, SHA)), \
                 patch.object(gate, "api", side_effect=pilot_api()), \
                 patch.object(gate, "wait_until", side_effect=lambda check, timeout: check()), \
                 patch.object(gate, "pilot_ready", return_value=True) as ready:
                gate.verify_pilot("quokkify/q4j", pr, "v1.2.3", 0)
                contexts = ready.call_args.args[2]
                self.assertEqual("Tests pipeline complete" in contexts, expected)
                self.assertIn("ci / gate", contexts)

    def test_pilot_contexts_join_own_and_template_checks(self):
        self.assertEqual(gate.pilot_contexts("quokkify/skills", 7, ("ci / gate",)), ("gitleaks", "ci / gate"))
        self.assertEqual(gate.pilot_contexts("quokkify/q4j", 7, ("ci / gate",)),
                         ("Scan current tree (legacy history pending baseline)", "Tests pipeline complete", "ci / gate"))
        self.assertEqual(gate.pilot_contexts("quokkify/q4j", None, ("ci / gate",)),
                         ("Scan current tree (legacy history pending baseline)", "ci / gate"))

    def test_template_contexts_for_module_repo(self):
        for security, expected in ((b"codeql: true\ngitleaks: true\n", {"ci / gate", "CodeQL", "gitleaks"}),
                                   (b"codeql: false\ngitleaks: true\n", {"ci / gate", "gitleaks"}),
                                   (b"codeql: true\ngitleaks: false\n", {"ci / gate", "CodeQL"})):
            with self.subTest(security=security), patch.object(gate, "api", side_effect=module_only_api(security)):
                self.assertEqual(set(gate.template_contexts(REPO, SHA)), expected)

    def test_template_contexts_follow_gitleaks_options(self):
        options = (b"codeql: true\ngitleaks: true\ngitleaks_job_name: " + CUSTOM_GITLEAKS.encode()
                   + b"\ngitleaks_aggregate: true\ncodeql_aggregate: true\n")
        expected = ("ci / gate", "CodeQL", CUSTOM_GITLEAKS, "Gitleaks")
        with patch.object(gate, "api", side_effect=module_only_api(options)):
            self.assertEqual(gate.template_contexts(REPO, SHA), expected)
        with patch.object(gate, "api", side_effect=module_only_api()):
            self.assertEqual(gate.template_contexts(REPO, SHA), ("ci / gate", "CodeQL", "gitleaks"))

    def run_pilot(self, repository, answers, pr=7):
        with patch.object(gate, "current_snapshot", return_value=(SHA, OTHER, SHA)), \
             patch.object(gate, "api", side_effect=pilot_api(answers)), \
             patch.object(gate, "wait_until", side_effect=lambda check, timeout: check()), \
             patch.object(gate, "pilot_ready", return_value=True) as ready:
            gate.verify_pilot(repository, pr, "v1.2.3", 0)
            return ready.call_args.args[2]

    def test_pilot_expects_security_module_contexts(self):
        # pilot_api serves the same answers for .copier-answers.security.yml.
        answers = (b"codeql: true\ngitleaks: true\ngitleaks_job_name: "
                   + CUSTOM_GITLEAKS.encode() + b"\ngitleaks_aggregate: true\n")
        self.assertEqual(self.run_pilot("quokkify/q4j", answers),
                         (CUSTOM_GITLEAKS, "Tests pipeline complete", "ci / gate", "Gitleaks"))
        # CodeQL is verified by the codeql.yml workflow run, never as a required check context.
        self.assertEqual(self.run_pilot("quokkify/q4j", answers, pr=None), (CUSTOM_GITLEAKS, "ci / gate", "Gitleaks"))

    def test_pilot_reads_core_answers(self):
        with patch.object(gate, "current_snapshot", return_value=(SHA, OTHER, SHA)), \
             patch.object(gate, "api", side_effect=module_only_api()), \
             patch.object(gate, "wait_until", side_effect=lambda check, timeout: check()), \
             patch.object(gate, "pilot_ready", return_value=True) as ready:
            gate.verify_pilot("quokkify/skills", 7, "v1.2.3", 0)
            self.assertEqual(ready.call_args.args[2], ("gitleaks", "ci / gate"))
        with patch.object(gate, "current_snapshot", return_value=(SHA, "", "")), \
             patch.object(gate, "api", side_effect=module_only_api()), \
             patch.object(gate, "wait_until", side_effect=lambda check, timeout: check()), \
             patch.object(gate, "pilot_ready", return_value=True) as ready:
            gate.verify_pilot("quokkify/skills", None, "v1.2.3", 0)
            self.assertEqual(ready.call_args.args[2], ("gitleaks", "ci / gate"))
        with patch.object(gate, "current_snapshot", return_value=(SHA, OTHER, SHA)), \
             patch.object(gate, "api", side_effect=module_only_api()):
            with self.assertRaisesRegex(gate.GateError, "is not on v2.0.0"):
                gate.verify_pilot("quokkify/skills", 7, "v2.0.0", 0)

    def test_regression_pilot_on_an_add_branch_checks_that_branch_throughout(self):
        """Regression guard: verify_pilot must pass the add branch to every PR identity check."""
        snapshot = (SHA, OTHER, SHA)
        with patch.object(gate, "current_snapshot", autospec=True, return_value=snapshot) as current, \
             patch.object(gate, "api", side_effect=module_only_api()), \
             patch.object(gate, "wait_until", side_effect=lambda check, timeout: check()), \
             patch.object(gate, "pilot_ready", autospec=True, return_value=True) as ready:
            gate.verify_pilot("quokkify/skills", 7, "v1.2.3", 0, branch="ci-kit/add-labels")
        self.assertTrue(current.call_args_list)
        for call in current.call_args_list:
            self.assertEqual(call.kwargs.get("branch"), "ci-kit/add-labels")
        self.assertEqual(ready.call_args.kwargs.get("branch"), "ci-kit/add-labels")

    def test_pilot_after_dropping_empty_legacy_answers_passes_on_the_target(self):
        # The v4 fleet run drops a fully handed-off .copier-answers.yml and updates the modules on the
        # same branch, so the PR head has no legacy answers and core answers on the target.
        def head(endpoint, *, missing_ok=False):
            content = {
                ".copier-answers.core.yml?": b"_commit: v4.0.0\n_src_path: gh:quokkify/ci-kit\n",
                ".copier-answers.security.yml?": b"_commit: v4.0.0\ncodeql: true\ngitleaks: true\n",
            }[next(name for name in (".copier-answers.core.yml?", ".copier-answers.security.yml?") if name in endpoint)]
            return {"content": base64.b64encode(content).decode()}

        with patch.object(gate, "current_snapshot", return_value=(SHA, OTHER, SHA)), \
             patch.object(gate, "api", side_effect=head), \
             patch.object(gate, "wait_until", side_effect=lambda check, timeout: check()), \
             patch.object(gate, "pilot_ready", return_value=True) as ready:
            self.assertEqual(gate.verify_pilot("quokkify/skills", 7, "v4.0.0", 0), SHA)
            self.assertIn("ci / gate", ready.call_args.args[2])

    def test_api_returns_none_only_for_a_confirmed_404(self):
        def failing(stderr):
            return subprocess.CalledProcessError(1, ["gh"], stderr=stderr)
        with patch.object(gate.time, "sleep"), \
             patch.object(gate.subprocess, "run", side_effect=failing("gh: Not Found (HTTP 404)")):
            self.assertIsNone(gate.api("repos/a/b/contents/x", missing_ok=True))
            with self.assertRaises(gate.GateError):
                gate.api("repos/a/b/contents/x")
        for error in (failing("gh: Bad Gateway (HTTP 502)"), subprocess.TimeoutExpired(["gh"], 45)):
            with self.subTest(error=error), patch.object(gate.time, "sleep"), \
                 patch.object(gate.subprocess, "run", side_effect=error):
                with self.assertRaises(gate.GateError):
                    gate.api("repos/a/b/contents/x", missing_ok=True)

    def test_transient_read_failure_is_retried_and_reported(self):
        # Regression guard: one failed read (skills/pulls/151 seven seconds after the PR was
        # created; q4j codeql runs mid-wait) aborted whole fleet rollouts, and the gh error was dropped.
        ok = subprocess.CompletedProcess(["gh"], 0, stdout='{"number": 151}', stderr="")
        for error in (subprocess.CalledProcessError(1, ["gh"], stderr="gh: Bad Gateway (HTTP 502)\n"),
                      subprocess.CalledProcessError(1, ["gh"], stderr="gh: Not Found (HTTP 404)\n"),
                      subprocess.TimeoutExpired(["gh"], 45)):
            with self.subTest(error=error), patch.object(gate.time, "sleep") as sleep, \
                 patch.object(gate.subprocess, "run", side_effect=[error, ok]) as run:
                self.assertEqual(gate.api("repos/quokkify/skills/pulls/151"), {"number": 151})
                self.assertEqual(run.call_count, 2)
                sleep.assert_called_once()
        persistent = subprocess.CalledProcessError(1, ["gh"], stderr="gh: Bad Gateway (HTTP 502)\n")
        with patch.object(gate.time, "sleep"), patch.object(gate.subprocess, "run", side_effect=persistent) as run:
            with self.assertRaisesRegex(gate.GateError, r"repos/a/b.*HTTP 502"):
                gate.api("repos/a/b")
            self.assertEqual(run.call_count, len(gate.API_RETRY_DELAYS) + 1)

    def test_non_transient_client_errors_fail_fast_without_retry(self):
        for stderr in ("gh: Validation Failed (HTTP 422)", "gh: Bad credentials (HTTP 401)",
                       "gh: Resource not accessible by integration (HTTP 403)"):
            error = subprocess.CalledProcessError(1, ["gh"], stderr=stderr)
            with self.subTest(stderr=stderr), patch.object(gate.time, "sleep") as sleep, \
                 patch.object(gate.subprocess, "run", side_effect=error) as run:
                with self.assertRaisesRegex(gate.GateError, re.escape(stderr)):
                    gate.api("repos/a/b")
                self.assertEqual(run.call_count, 1)
                sleep.assert_not_called()
        ok = subprocess.CompletedProcess(["gh"], 0, stdout="{}", stderr="")
        for stderr in ("gh: API rate limit exceeded for installation (HTTP 403)",
                       "gh: Too Many Requests (HTTP 429)", "gh: Request Timeout (HTTP 408)",
                       "gh: Service Unavailable (HTTP 503)"):
            error = subprocess.CalledProcessError(1, ["gh"], stderr=stderr)
            with self.subTest(stderr=stderr), patch.object(gate.time, "sleep"), \
                 patch.object(gate.subprocess, "run", side_effect=[error, ok]) as run:
                self.assertEqual(gate.api("repos/a/b"), {})
                self.assertEqual(run.call_count, 2)

    def test_retry_requires_headroom_before_the_read_deadline(self):
        error = subprocess.CalledProcessError(1, ["gh"], stderr="gh: Bad Gateway (HTTP 502)")
        first_delay = gate.API_RETRY_DELAYS[0]
        # Just enough time for the sleep but not the headroom: fail now rather than run a near-zero read.
        tight = gate.time.monotonic() + first_delay + gate.API_RETRY_HEADROOM - 1
        with patch.object(gate, "API_DEADLINE", tight), patch.object(gate.time, "sleep") as sleep, \
             patch.object(gate.subprocess, "run", side_effect=error) as run:
            with self.assertRaisesRegex(gate.GateError, "HTTP 502"):
                gate.api("repos/a/b")
            self.assertEqual(run.call_count, 1)
            sleep.assert_not_called()
        ok = subprocess.CompletedProcess(["gh"], 0, stdout="{}", stderr="")
        roomy = gate.time.monotonic() + first_delay + gate.API_RETRY_HEADROOM + 30
        with patch.object(gate, "API_DEADLINE", roomy), patch.object(gate.time, "sleep"), \
             patch.object(gate.subprocess, "run", side_effect=[error, ok]) as run:
            self.assertEqual(gate.api("repos/a/b"), {})
            self.assertEqual(run.call_count, 2)

    def test_confirmed_404_with_missing_ok_and_expired_deadline_are_not_retried(self):
        missing = subprocess.CalledProcessError(1, ["gh"], stderr="gh: Not Found (HTTP 404)")
        with patch.object(gate.time, "sleep") as sleep, \
             patch.object(gate.subprocess, "run", side_effect=missing) as run:
            self.assertIsNone(gate.api("repos/a/b/contents/x", missing_ok=True))
            self.assertEqual(run.call_count, 1)
            sleep.assert_not_called()
        with patch.object(gate, "API_DEADLINE", gate.time.monotonic() - 1), \
             patch.object(gate.subprocess, "run") as run:
            with self.assertRaisesRegex(gate.GateError, "deadline expired"):
                gate.api("repos/a/b")
            run.assert_not_called()

    def test_transient_error_on_core_or_security_read_fails_closed(self):
        def broken(path):
            def read(endpoint, *, missing_ok=False):
                if path in endpoint:
                    raise gate.GateError("HTTP 502")
                return module_only_api()(endpoint, missing_ok=missing_ok)
            return read
        with patch.object(gate, "current_snapshot", return_value=(SHA, OTHER, SHA)), \
             patch.object(gate, "api", side_effect=broken(".copier-answers.core.yml?")):
            with self.assertRaises(gate.GateError):
                gate.verify_pilot("quokkify/skills", 7, "v1.2.3", 0)
        with patch.object(gate, "api", side_effect=broken(".copier-answers.security.yml?")):
            with self.assertRaises(gate.GateError):
                gate.template_contexts(REPO, SHA)
        with patch.object(gate, "api", side_effect=module_only_api(b"- not\n- a mapping\n")):
            with self.assertRaisesRegex(gate.GateError, "security answers"):
                gate.template_contexts(REPO, SHA)

    def test_private_repository_stops(self):
        with patch.object(gate, "api", return_value={"private": True, "visibility": "private"}):
            with self.assertRaises(gate.GateError):
                gate.current_revision(REPO, None)

    def test_unchanged_head_with_advanced_base_blocks(self):
        snapshot = (SHA, OTHER, "c" * 40)
        with patch.object(gate, "current_snapshot", return_value=(SHA, "d" * 40, "e" * 40)):
            with self.assertRaises(gate.GateError):
                gate.pilot_ready(REPO, SHA, ("Tests",), pr=9, snapshot=snapshot)

    def test_old_base_check_and_codeql_association_block(self):
        snapshot = (SHA, OTHER, "c" * 40)
        association = {"number": 9, "head": {"sha": SHA}, "base": {"sha": "d" * 40}}
        stale_check = {**check("Tests"), "pull_requests": [association]}
        with patch.object(gate, "current_snapshot", return_value=snapshot), \
             patch.object(gate, "pages", side_effect=[[stale_check], []]):
            with self.assertRaises(gate.GateError):
                gate.pilot_ready(REPO, SHA, ("Tests",), pr=9, snapshot=snapshot)
        stale_workflow = {**workflow(), "pull_requests": [association]}
        with patch.object(gate, "pages", return_value=[stale_workflow]):
            with self.assertRaises(gate.GateError):
                gate.workflows_ready(REPO, SHA, ("codeql.yml",), pr=9, snapshot=snapshot)

    def test_null_merge_revision_cannot_pass(self):
        metadata = {"private": False, "visibility": "public", "default_branch": "main"}
        pull = {"state": "open", "base": {"ref": "main", "sha": OTHER},
                "head": {"ref": "automation/copier-template-update", "sha": SHA,
                         "repo": {"full_name": REPO}}, "merge_commit_sha": None}
        with patch.object(gate, "api", side_effect=[metadata, pull]):
            with self.assertRaises(gate.GateError):
                gate.current_snapshot(REPO, 9)

    def test_initially_stale_base_cannot_pass_historical_ci(self):
        metadata = {"private": False, "visibility": "public", "default_branch": "main"}
        pull = {"state": "open", "base": {"ref": "main", "sha": OTHER},
                "head": {"ref": "automation/copier-template-update", "sha": SHA,
                         "repo": {"full_name": REPO}}, "merge_commit_sha": "c" * 40}
        with patch.object(gate, "api", side_effect=[metadata, pull, {"sha": "d" * 40}]):
            with self.assertRaisesRegex(gate.GateError, "behind the current target branch"):
                gate.current_snapshot(REPO, 9)
        with patch.object(gate, "api", side_effect=[metadata, pull, {"sha": OTHER}]):
            self.assertEqual(gate.current_snapshot(REPO, 9), (SHA, OTHER, "c" * 40))

    def test_regression_snapshot_accepts_a_pilot_pr_from_the_given_branch(self):
        """Regression guard: v4.1.0 add-module rollout crashed because current_snapshot lost its branch argument."""
        metadata = {"private": False, "visibility": "public", "default_branch": "main"}
        pull = {"state": "open", "base": {"ref": "main", "sha": OTHER},
                "head": {"ref": "ci-kit/add-labels", "sha": SHA, "repo": {"full_name": REPO}},
                "merge_commit_sha": "c" * 40}
        with patch.object(gate, "api", side_effect=[metadata, pull, {"sha": OTHER}]):
            self.assertEqual(gate.current_snapshot(REPO, 9, branch="ci-kit/add-labels"), (SHA, OTHER, "c" * 40))
        with patch.object(gate, "api", side_effect=[metadata, pull]):
            with self.assertRaisesRegex(gate.GateError, "Unexpected pilot PR identity"):
                gate.current_snapshot(REPO, 9)

    def test_current_head_base_check_and_codeql_association_pass(self):
        snapshot = (SHA, OTHER, "c" * 40)
        association = {"number": 9, "head": {"sha": SHA}, "base": {"sha": OTHER}}
        checks = [{**check("Tests"), "pull_requests": [association]}]
        with patch.object(gate, "current_snapshot", return_value=snapshot), \
             patch.object(gate, "pages", side_effect=[checks, [], [{**workflow(), "pull_requests": [association]}]]):
            self.assertTrue(gate.pilot_ready(REPO, SHA, ("Tests",), pr=9, snapshot=snapshot))

    def test_latest_current_base_rerun_supersedes_old_base_check(self):
        snapshot = (SHA, OTHER, "c" * 40)
        old = {"number": 9, "head": {"sha": SHA}, "base": {"sha": "d" * 40}}
        current = {"number": 9, "head": {"sha": SHA}, "base": {"sha": OTHER}}
        checks = [{**check("Tests"), "pull_requests": [old]},
                  {**check("Tests"), "id": 2, "pull_requests": [current]}]
        with patch.object(gate, "current_snapshot", return_value=snapshot), \
             patch.object(gate, "pages", side_effect=[checks, [], [{**workflow(), "pull_requests": [current]}]]):
            self.assertTrue(gate.pilot_ready(REPO, SHA, ("Tests",), pr=9, snapshot=snapshot))


class RolloutTests(unittest.TestCase):
    def test_audit_and_targeted_updates_never_touch_pilots(self):
        for arguments in (["--dry-run"], ["--write", "--repo", "quokkify/q4j"]):
            with self.subTest(arguments=arguments), patch.object(rollout.subprocess, "run") as run, \
                 patch.object(rollout, "verify_pilot") as verify:
                run.return_value.returncode = 0
                rollout.rollout(arguments)
                self.assertFalse(verify.called)
                self.assertEqual(run.call_args.args[0][-len(arguments):], arguments)

    def test_auto_merge_is_forwarded_to_every_stage(self):
        calls = []
        events = []

        def update(arguments, report):
            calls.append(arguments)
            events.append("update")
            repository = arguments[arguments.index("--repo") + 1] if "--repo" in arguments else "remaining"
            return {"schema_version": 4, "configuration_gaps": 1,
                    "repositories": [{"repository": repository, "status": "up-to-date", "detail": "", "health": {"adopted": True}}]}

        def verify(repository, pr, target, timeout, expected_snapshot=None):
            events.append("verify")
            return SHA

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(rollout.fleet, "resolve_template_ref", return_value="v1.2.3"), \
             patch.object(rollout.fleet, "resolve_template_commit", return_value=SHA), \
             patch.object(rollout, "wait_until"), \
             patch.object(rollout, "run_update", side_effect=update), \
             patch.object(rollout, "verify_pilot", side_effect=verify), \
             patch.object(rollout, "current_snapshot", return_value=(SHA, "", "")), \
             patch.dict(rollout.os.environ, dict.fromkeys(GITHUB_RUN_VARIABLES, "")):
            rollout.rollout(["--write", "--public-only", "--auto-merge",
                             "--json-report", str(Path(temporary) / "report.json"),
                             "--markdown-report", str(Path(temporary) / "report.md")])
        self.assertGreater(len(calls), 1)
        for arguments in calls:
            self.assertIn("--auto-merge", arguments)
        self.assertIn("verify", events)
        self.assertLess(events.index("verify"), len(events) - 1)
        self.assertEqual(events[-1], "update")

    def run_add_module_rollout(self, status, detail=""):
        calls = []
        gate_calls = []

        def update(arguments, report):
            calls.append(arguments)
            repository = arguments[arguments.index("--repo") + 1] if "--repo" in arguments else "remaining"
            return {"schema_version": 6, "repositories": [{"repository": repository, "status": status, "detail": detail or
                    f"https://github.com/{repository}/pull/7"}]}

        def snapshot(repository, pr, **kwargs):
            gate_calls.append(("snapshot", kwargs))
            return (SHA, OTHER, OTHER)

        def verify(repository, pr, target, timeout, expected_snapshot=None, **kwargs):
            gate_calls.append(("verify", kwargs))
            return SHA

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(rollout.fleet, "resolve_template_ref", return_value="v1.2.3"), \
             patch.object(rollout.fleet, "resolve_template_commit", return_value=SHA), \
             patch.object(rollout, "wait_until"), \
             patch.object(rollout, "run_update", side_effect=update), \
             patch.object(rollout, "verify_pilot", autospec=True, side_effect=verify), \
             patch.object(rollout, "current_snapshot", autospec=True, side_effect=snapshot), \
             patch.dict(rollout.os.environ, dict.fromkeys(GITHUB_RUN_VARIABLES, "")):
            rollout.rollout(["--write", "--public-only", "--add-module", "labels",
                             "--json-report", str(Path(temporary) / "report.json")])
        return calls, gate_calls

    def test_rollout_passes_add_module_to_every_stage(self):
        for status in ("up-to-date", "pull-request"):
            with self.subTest(status=status):
                calls, _ = self.run_add_module_rollout(status)
                self.assertGreater(len(calls), 1)
                for arguments in calls:
                    self.assertEqual(arguments[arguments.index("--add-module") + 1], "labels")

    def test_regression_add_module_pilot_pr_is_gated_on_the_add_branch(self):
        """Regression guard: a pilot PR from ci-kit/add-labels must not stop the ring on PR identity."""
        _, gate_calls = self.run_add_module_rollout("pull-request")
        self.assertTrue(gate_calls)
        for kind, kwargs in gate_calls:
            self.assertEqual(kwargs, {"branch": "ci-kit/add-labels"}, kind)

    def test_other_pilot_statuses_stop_the_add_module_rollout(self):
        with self.assertRaises(gate.GateError):
            self.run_add_module_rollout("add-rejected", "CIK-ADD-004")

    def test_merge_ready_bypasses_the_pilot_gate(self):
        arguments = ["--write", "--public-only", "--auto-merge", "--merge-ready"]
        with patch.object(rollout.subprocess, "run") as run, \
             patch.object(rollout, "verify_pilot") as verify, \
             patch.object(rollout.fleet, "resolve_template_ref") as resolve:
            run.return_value.returncode = 0
            rollout.rollout(arguments)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][-len(arguments):], arguments)
        self.assertFalse(verify.called)
        self.assertFalse(resolve.called)

    def test_pilots_precede_fanout_and_recheck_before_fanout(self):
        events = []

        def update(arguments, report):
            repository = arguments[arguments.index("--repo") + 1] if "--repo" in arguments else "remaining"
            events.append(("update", repository))
            return {"schema_version": 4, "configuration_gaps": 1,
                    "repositories": [{"repository": repository, "status": "up-to-date", "detail": "", "health": {"adopted": True}}]}

        timeouts = {}

        def verify(repository, pr, target, timeout, expected_snapshot=None):
            events.append(("verify", repository))
            timeouts.setdefault(repository, timeout)
            return SHA

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(rollout.fleet, "resolve_template_ref", return_value="v1.2.3"), \
             patch.object(rollout.fleet, "resolve_template_commit", return_value=SHA), \
             patch.object(rollout, "wait_until"), \
             patch.object(rollout, "run_update", side_effect=update), \
             patch.object(rollout, "verify_pilot", side_effect=verify), \
             patch.object(rollout, "current_snapshot", return_value=(SHA, "", "")), \
             patch.dict(rollout.os.environ, dict.fromkeys(GITHUB_RUN_VARIABLES, "")):
            destination = Path(temporary) / "report.json"
            markdown = Path(temporary) / "report.md"
            rollout.rollout(["--write", "--public-only", "--json-report", str(destination), "--markdown-report", str(markdown)])
            self.assertEqual(events[-1], ("update", "remaining"))
            summary = markdown.read_text()
            self.assertEqual(summary.count("## Copier fleet:"), 1)
            self.assertTrue(summary.startswith("## Copier fleet: ✅ nothing to do\n"))
            self.assertIn("Write mode · ", summary)
            self.assertIn("target v1.2.3 · pilots verified: ", summary)
            self.assertEqual(sum(event[0] == "verify" for event in events), 6)
            self.assertEqual(timeouts, {repository: 2700 if repository == "quokkify/q4j" else 900
                                        for repository in gate.PILOT_CHECKS})
            self.assertTrue(json.loads(destination.read_text())["rollout"]["fanout_started"])
            combined = json.loads(destination.read_text())
            self.assertEqual(combined["schema_version"], 6)
            self.assertEqual(combined["configuration_gaps"], 4)
            self.assertEqual(combined["repositories"][0]["health"], {"adopted": True})

    def rollout_patches(self, temporary, update):
        stack = ExitStack()
        stack.enter_context(patch.object(rollout.fleet, "resolve_template_ref", return_value="v1.2.3"))
        stack.enter_context(patch.object(rollout.fleet, "resolve_template_commit", return_value=SHA))
        stack.enter_context(patch.object(rollout, "wait_until"))
        stack.enter_context(patch.object(rollout, "run_update", side_effect=update))
        stack.enter_context(patch.object(rollout, "verify_pilot", return_value=SHA))
        stack.enter_context(patch.object(rollout, "current_snapshot", return_value=(SHA, "", "")))
        stack.enter_context(patch.dict(rollout.os.environ, dict.fromkeys(GITHUB_RUN_VARIABLES, "")))
        return stack

    def rollout_arguments(self, temporary):
        return ["--write", "--public-only", "--json-report", str(Path(temporary) / "report.json"),
                "--markdown-report", str(Path(temporary) / "report.md")]

    def test_fanout_failure_is_a_failure_row_not_a_stopped_rollout(self):
        def update(arguments, report):
            if "--repo" in arguments:
                return {"repositories": [{"repository": arguments[arguments.index("--repo") + 1], "status": "up-to-date", "detail": ""}]}
            return {"_exit_code": 1, "repositories": [{"repository": "quokkify/other", "status": "failed", "detail": "HTTP 502"}]}

        with tempfile.TemporaryDirectory() as temporary, self.rollout_patches(temporary, update):
            with self.assertRaises(gate.GateError):
                rollout.rollout(self.rollout_arguments(temporary))
            combined = json.loads((Path(temporary) / "report.json").read_text())
            self.assertIsNone(combined["rollout"]["stopped"])
            self.assertTrue(combined["rollout"]["fanout_started"])
            summary = (Path(temporary) / "report.md").read_text()
            self.assertTrue(summary.startswith("## Copier fleet: ❌ action required — 1 failed\n"))
            self.assertNotIn("Rollout stopped", summary)

    def test_fanout_exclusion_of_pilots_does_not_duplicate_them(self):
        def update(arguments, report):
            if "--repo" in arguments:
                repository = arguments[arguments.index("--repo") + 1]
                return {"summary": {"pull-request": 1}, "repositories": [
                    {"repository": repository, "status": "pull-request", "detail": f"https://github.com/{repository}/pull/5",
                     "health": {"pull_request": {"url": f"https://github.com/{repository}/pull/5", "number": 5, "state": "open",
                                                 "head_sha": SHA, "age_days": 0, "ci": {"status": "unknown"}}}}]}
            return {"summary": {"excluded": len(gate.PILOT_CHECKS) + 1, "up-to-date": 1}, "repositories": [
                *({"repository": pilot, "status": "excluded", "detail": ""} for pilot in gate.PILOT_CHECKS),
                {"repository": "quokkify/ci-kit", "status": "excluded", "detail": ""},
                {"repository": "quokkify/other", "status": "up-to-date", "detail": ""}]}

        with tempfile.TemporaryDirectory() as temporary, self.rollout_patches(temporary, update):
            rollout.rollout(self.rollout_arguments(temporary))
            combined = json.loads((Path(temporary) / "report.json").read_text())
            self.assertEqual([(item["repository"], item["status"]) for item in combined["repositories"]],
                             [*((pilot, "pull-request") for pilot in gate.PILOT_CHECKS),
                              ("quokkify/ci-kit", "excluded"), ("quokkify/other", "up-to-date")])
            self.assertEqual(combined["summary"], {"pull-request": len(gate.PILOT_CHECKS), "excluded": 1, "up-to-date": 1})
            summary = (Path(temporary) / "report.md").read_text()
            self.assertIn(" · 1 excluded · ", summary)
            self.assertIn(f"{len(gate.PILOT_CHECKS)} ready to merge (", summary)
            self.assertIn("· CI ✅ · pilot gate |", summary)
            excluded = summary.split("| Excluded | Why |", 1)[1]
            self.assertIn("quokkify/ci-kit", excluded)
            self.assertFalse(any(pilot in excluded for pilot in gate.PILOT_CHECKS))

    def test_render_failure_writes_fallback_and_keeps_the_original_error(self):
        with tempfile.TemporaryDirectory() as temporary, \
             self.rollout_patches(temporary, gate.GateError("pilot exploded")), \
             patch.object(rollout.fleet, "markdown_report", side_effect=RuntimeError("render")):
            with self.assertRaisesRegex(gate.GateError, "pilot exploded"):
                rollout.rollout(self.rollout_arguments(temporary))
            summary = (Path(temporary) / "report.md").read_text()
            self.assertTrue(summary.startswith("## Copier fleet: ❌ action required — rollout stopped\n"))
            self.assertIn("(RuntimeError)", summary)

    def test_keyboard_interrupt_is_recorded_and_reraised(self):
        with tempfile.TemporaryDirectory() as temporary, self.rollout_patches(temporary, KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                rollout.rollout(self.rollout_arguments(temporary))
            self.assertEqual(json.loads((Path(temporary) / "report.json").read_text())["rollout"]["stopped"], "KeyboardInterrupt")

    def test_stopped_rollout_without_stage_report_still_renders_one_verdict(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(rollout.fleet, "resolve_template_ref", return_value="v1.2.3"), \
             patch.object(rollout.fleet, "resolve_template_commit", return_value=SHA), \
             patch.object(rollout, "wait_until"), \
             patch.object(rollout, "run_update", side_effect=gate.GateError(f"Fleet updater stopped with exit code 2; see {temporary}/toolkit-canary-x/pilot-0.json")):
            destination = Path(temporary) / "report.json"
            markdown = Path(temporary) / "report.md"
            with self.assertRaises(gate.GateError):
                rollout.rollout(["--write", "--public-only", "--json-report", str(destination), "--markdown-report", str(markdown)])
            combined = json.loads(destination.read_text())
            self.assertEqual((combined["schema_version"], combined["repositories"]), (6, []))
            self.assertEqual(combined["rollout"]["stopped"], "Fleet updater stopped with exit code 2; see the stage report")
            summary = markdown.read_text()
            self.assertEqual(summary.count("## Copier fleet:"), 1)
            self.assertTrue(summary.startswith("## Copier fleet: ❌ action required — rollout stopped\n\nNo managed repositories were processed. **Rollout stopped:**"))

    def test_pilot_failure_stops_before_fanout_and_writes_partial_report(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(rollout.fleet, "resolve_template_ref", return_value="v1.2.3"), \
             patch.object(rollout.fleet, "resolve_template_commit", return_value=SHA), \
             patch.object(rollout, "wait_until"), \
             patch.object(rollout, "current_snapshot", return_value=(SHA, "", "")), \
             patch.object(rollout, "run_update", return_value={"repositories": [{"repository": next(iter(gate.PILOT_CHECKS)), "status": "up-to-date", "detail": ""}]}) as update, \
             patch.object(rollout, "verify_pilot", side_effect=gate.GateError("failed")):
            destination = Path(temporary) / "report.json"
            markdown = Path(temporary) / "report.md"
            with self.assertRaises(gate.GateError):
                rollout.rollout(["--write", "--public-only", "--json-report", str(destination), "--markdown-report", str(markdown)])
            self.assertEqual(update.call_count, 1)
            combined = json.loads(destination.read_text())
            self.assertFalse(combined["rollout"]["fanout_started"])
            self.assertEqual((combined["rollout"]["stopped"], combined["run"]["mode"]), ("failed", "write"))
            summary = markdown.read_text()
            self.assertTrue(summary.startswith("## Copier fleet: ❌ action required — rollout stopped\n"))
            self.assertIn("**Rollout stopped:** failed.", summary)
            self.assertIn("fanout not started", summary)


if __name__ == "__main__":
    unittest.main()
