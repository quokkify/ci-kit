from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import test_release_flow_cut_refresh as base
from ci_kit.release.errors import ReleaseError
from ci_kit.release.back_merge import CONFLICT_MARKER, MAX_TIMEOUT_MINUTES, back_merge
from ci_kit.release.flow import Run
from module_test_support import git

R = base.R
BRANCH = "back-merge/v1.3.0"
URL = "https://github.com/acme/widget/pull/{}"
MARKER = "chore(release): back-merge 1.3.0"
MERGED = {"merged": True, "state": "closed"}
TOO_LONG = 24 * 3600
REFUSAL = {"data": {"enablePullRequestAutoMerge": None}, "errors": [{"message": "Pull request is in clean status"}]}
MERGE_405 = f"gh api PUT {R}/pulls/1/merge failed: HTTP 405: Merge commits are not allowed on this repository"


class FakeClock:
    """`clock` and `sleep` for the polling loops: only `sleep` moves the clock, and nothing really sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []
        self.at: list[tuple[float, object]] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        if seconds <= 0:
            raise AssertionError(f"sleep({seconds}) does not advance the clock")
        self.now += seconds
        self.sleeps.append(seconds)
        if self.now > TOO_LONG:
            raise AssertionError("the polling loop does not end")
        for when, action in list(self.at):
            if self.now >= when:
                self.at.remove((when, action))
                action()


class BackMergeFixture(base.FlowFixture):
    def setUp(self):
        self.stdout = ""
        super().setUp()
        self.origin.branch("release/1.3.0", "refs/heads/dev")
        self.origin.commit("chore(release): 1.3.0", files={"version.txt": "1.3.0\n"}, branch="release/1.3.0")
        self.m = self.origin.merge("release/1.3.0", "main", "Release 1.3.0 (#1)")
        self.origin.tag("v1.3.0", self.m)
        self.clock = FakeClock()

    def call(self, command, run: Run, **kwargs) -> int:
        self.run = run
        with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out:
            code = command(run, **kwargs)
        self.stderr += err.getvalue()
        self.stdout += out.getvalue()
        return code

    def back_merge(self, **kwargs) -> int:
        arguments = {"tag": "v1.3.0", "sha": self.m, "clock": self.clock, "sleep": self.clock.sleep, **kwargs}
        return self.call(back_merge, self.run_at("main"), **arguments)

    def paths(self) -> list[tuple[str, str]]:
        return [(method, path) for method, path, _ in self.gh.writes()]

    def marked_branch(self) -> str:
        """`BRANCH` as this toolkit leaves it: the marker commit on top of the release commit."""
        self.origin.branch(BRANCH, self.m)
        return self.origin.commit(MARKER, branch=BRANCH)

    def marker_commits(self) -> list[str]:
        return git(self.origin.path, "rev-list", "--grep", f"^{MARKER}$", "--all").split()

    def head(self) -> str:
        return self.origin.rev(f"refs/heads/{BRANCH}")

    def tree(self, rev: str) -> str:
        return git(self.origin.path, "rev-parse", f"{rev}^{{tree}}")

    def open_back_merge_pr(self, number: int) -> None:
        pull = base.pull_request(number, "Back-merge release 1.3.0", head=BRANCH, head_sha=self.m, merged=False)
        self.gh.prs[number] = pull


class BackMergeTests(BackMergeFixture):
    def test_back_merge_done_when_release_is_in_dev(self):
        self.origin.merge("main", "dev", "Merge main into dev")
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual(self.gh.writes(), [])
        self.assertEqual(self.outputs(), {"pull-request": ""})
        self.assertIsNone(self.origin.rev_or_none(f"refs/heads/{BRANCH}"))

    def test_back_merge_from_nothing(self):
        self.gh.pr_script[1] = [{"mergeable": None}, {"mergeable": True, "mergeable_state": "blocked"}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual(self.gh.created_prs[0]["title"], "Back-merge release 1.3.0")
        self.assertEqual(self.gh.created_prs[0]["base"], "dev")
        self.assertEqual(self.gh.created_prs[0]["head"], BRANCH)
        self.assertEqual(self.gh.created_prs[0]["body"],
                         f"Merges release 1.3.0 (`v1.3.0`, {self.m}) back into `dev` so that `main` is an ancestor of "
                         "`dev` again. The release automation merges it with a merge commit; do not squash or rebase it.")
        self.assertTrue(self.gh.auto_merge_armed(1, "MERGE"))
        self.assertEqual(self.outputs(), {"pull-request": URL.format(1)})
        self.assertEqual(self.gh.comments, {})
        self.assertNotIn("PUT", [method for method, _ in self.paths()])

    def test_back_merge_branch_starts_with_a_marker_commit(self):
        """Regression guard: a head at the release commit carries the green checks of the push to `main`, so its
        pull request merged before its own checks ran."""
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        head = self.origin.rev(f"refs/heads/{BRANCH}")
        self.assertNotEqual(head, self.m)
        self.assertEqual(self.marker_commits(), [head])
        self.assertEqual(git(self.origin.path, "rev-list", "--parents", "-n", "1", head).split(), [head, self.m])
        self.assertEqual(self.tree(head), self.tree(self.m))
        commits = [payload for _, path, payload in self.gh.writes() if path == f"{R}/git/commits"]
        self.assertEqual(commits, [{"message": MARKER, "tree": self.tree(self.m), "parents": [self.m]}])
        creates = [payload for method, path, payload in self.gh.writes() if (method, path) == ("POST", f"{R}/git/refs")]
        self.assertEqual(creates, [{"ref": f"refs/heads/{BRANCH}", "sha": head}])
        self.assertEqual(self.gh.created_prs[0]["head"], BRANCH)

    def test_back_merge_moves_a_branch_left_at_the_release_commit(self):
        self.origin.branch(BRANCH, self.m)
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        head = self.origin.rev(f"refs/heads/{BRANCH}")
        self.assertEqual(self.marker_commits(), [head])
        self.assertEqual(git(self.origin.path, "rev-parse", f"{head}^"), self.m)
        updates = [(path, payload) for method, path, payload in self.gh.writes() if method == "PATCH"]
        self.assertEqual(updates, [(f"{R}/git/refs/heads/{BRANCH}", {"sha": head, "force": False})])
        self.assertNotIn(("POST", f"{R}/git/refs"), self.paths())

    def test_back_merge_unexpected_commit_answer_fails(self):
        answers = ({"sha": "abc", "tree": {"sha": "f" * 40}}, {"tree": {"sha": "f" * 40}}, {"sha": None}, ["x"])
        for answer in answers:
            with self.subTest(answer=answer):
                self.stderr = ""
                self.gh.answers[("POST", f"{R}/git/commits")] = answer
                self.assertEqual(self.back_merge(), 1)
                self.assertIn("git/commits: expected", self.stderr)
                self.assertIsNone(self.origin.rev_or_none(f"refs/heads/{BRANCH}"))
                self.assertNotIn(("POST", f"{R}/git/refs"), self.paths())

    def test_back_merge_unexpected_release_commit_answer_fails(self):
        for answer in ({"sha": self.m}, {"sha": self.m, "tree": {"sha": "xyz"}}, "text"):
            with self.subTest(answer=answer):
                self.stderr = ""
                self.gh.answers[("GET", f"{R}/git/commits/{self.m}")] = answer
                self.assertEqual(self.back_merge(), 1)
                self.assertIn(f"git/commits/{self.m}: expected", self.stderr)
                self.assertNotIn(("POST", f"{R}/git/commits"), self.paths())

    def test_back_merge_reuses_existing_branch_and_pr(self):
        head = self.marked_branch()
        self.gh.prs = {1: base.pull_request(1, "Release 1.3.0", head="release/1.3.0", base="main")}
        self.open_back_merge_pr(3)
        self.gh.pr_script[3] = [{"mergeable": True, **MERGED}]
        self.assertEqual(self.back_merge(), 0)
        paths = self.paths()
        self.assertNotIn(("POST", f"{R}/git/refs"), paths)
        self.assertNotIn(("POST", f"{R}/git/commits"), paths)
        self.assertNotIn(("POST", f"{R}/pulls"), paths)
        self.assertEqual(self.origin.rev(f"refs/heads/{BRANCH}"), head)
        self.assertEqual(self.outputs(), {"pull-request": URL.format(3)})

    def test_back_merge_ignores_a_same_named_head_from_another_repository(self):
        fork = base.pull_request(9, "Back-merge release 1.3.0", repository="acme/widget-fork", head=BRANCH,
                                 head_sha=self.m, merged=False)
        self.gh.prs[9] = fork
        self.gh.pr_script[10] = [{"mergeable": True, "mergeable_state": "blocked"}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual([(pull["head"], pull["base"]) for pull in self.gh.created_prs], [(BRANCH, "dev")])
        self.assertTrue(self.gh.auto_merge_armed(10, "MERGE"))
        self.assertFalse(self.gh.auto_merge_armed(9, "MERGE"))
        self.assertEqual(self.gh.prs[9], fork)
        self.assertNotIn("/pulls/9", " ".join(path for _, path, _ in self.gh.calls))
        self.assertEqual(self.outputs(), {"pull-request": URL.format(10)})

    def test_back_merge_does_not_rearm_armed_auto_merge(self):
        self.marked_branch()
        self.open_back_merge_pr(1)
        self.gh.api("POST", "graphql", {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: "
                                                 "{pullRequestId: $id, mergeMethod: MERGE}) { clientMutationId } }",
                                        "variables": {"id": "PR_1"}})
        self.gh.calls.clear()
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        graphql = [payload for _, path, payload in self.gh.calls if path == "graphql"]
        self.assertEqual(len(graphql), 1)
        self.assertIn("autoMergeRequest", graphql[0]["query"])
        self.assertFalse(any("enablePullRequestAutoMerge" in str(payload) for _, _, payload in self.gh.calls))

    def test_back_merge_keeps_a_branch_the_owner_advanced(self):
        self.marked_branch()
        resolution = self.origin.merge("dev", BRANCH, "Merge origin/dev")
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual(self.origin.rev(f"refs/heads/{BRANCH}"), resolution)
        self.assertEqual([path for _, path in self.paths() if "/git/" in path], [])
        self.assertEqual(self.gh.created_prs[0]["head"], BRANCH)

    def test_back_merge_refuses_a_ref_that_moved_after_it_was_read(self):
        """The update is not forced: a branch advanced between the read and the update is never moved back."""
        self.origin.branch(BRANCH, self.m)
        resolution = self.origin.commit("fix: resolve by hand", branch=BRANCH)
        self.gh.answers[("GET", f"{R}/git/ref/heads/{BRANCH}")] = {"ref": f"refs/heads/{BRANCH}",
                                                                   "object": {"sha": self.m, "type": "commit"}}
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(f"git/refs/heads/{BRANCH} failed: HTTP 422", self.stderr)
        self.assertEqual(self.origin.rev(f"refs/heads/{BRANCH}"), resolution)
        (update,) = [payload for method, _, payload in self.gh.writes() if method == "PATCH"]
        self.assertFalse(update["force"])
        self.assertEqual(self.origin.subject(update["sha"]), MARKER)
        self.assertEqual(self.gh.created_prs, [])

    def test_back_merge_refuses_a_foreign_branch(self):
        self.origin.branch(BRANCH, "refs/heads/dev")
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(f"CIK-REL-012 {BRANCH} exists but does not contain {self.m}", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_back_merge_conflict_comments_once_and_fails(self):
        self.gh.pr_script[1] = [{"mergeable": False, "mergeable_state": "dirty"}]
        message = (f"CIK-REL-013 {BRANCH} conflicts with dev: resolution steps are on {URL.format(1)}; "
                   "auto-merge stays armed")
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(message, self.stderr)
        self.assertEqual(self.outputs(), {"pull-request": URL.format(1)})
        self.stderr = ""
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(message, self.stderr)
        comments = self.gh.comments[1]
        self.assertEqual(len(comments), 1)
        self.assertTrue(comments[0].startswith(CONFLICT_MARKER))
        self.assertIn(f"git switch {BRANCH}", comments[0])
        self.assertIn("git merge origin/dev", comments[0])
        self.assertIn("Auto-merge stays armed: once the push is green, this pull request merges itself", comments[0])
        self.assertEqual(len(self.gh.created_prs), 1)
        self.assertEqual(self.clock.sleeps, [])

    def test_back_merge_conflict_comment_matches_the_runbook(self):
        self.gh.pr_script[1] = [{"mergeable": False}]
        self.assertEqual(self.back_merge(), 1)
        runbook = (Path(__file__).resolve().parents[1] / "docs/errors/CIK-REL-013.md").read_text(encoding="utf-8")
        fix = runbook.split("## Fix", 1)[1].split("## Example", 1)[0]
        commands = [line for line in self.gh.comments[1][0].splitlines() if line.startswith("git ")]
        self.assertEqual(len(commands), 4)
        for command in commands:
            self.assertIn(command.replace("v1.3.0", "vX.Y.Z"), fix)

    def test_back_merge_unknown_mergeability_after_60s_waits_for_merge(self):
        self.clock.at.append((120, lambda: self.gh.merge(1)))
        self.assertEqual(self.back_merge(), 0)
        self.assertGreaterEqual(self.clock(), 120)
        self.assertNotIn(("POST", f"{R}/issues/1/comments"), self.paths())
        self.assertTrue(all(seconds <= 30 for seconds in self.clock.sleeps))

    def test_back_merge_times_out(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}]
        self.assertEqual(self.back_merge(timeout_minutes=2), 1)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was not merged within 2 minutes; auto-merge stays armed",
                      self.stderr)
        self.assertLessEqual(self.clock(), 2 * 60 + 30)
        self.assertEqual(self.outputs(), {"pull-request": URL.format(1)})

    def test_back_merge_closed_pr_fails(self):
        self.gh.pr_script[1] = [{"mergeable": True}, {"state": "closed", "merged": False}]
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was closed without merging", self.stderr)

    def test_back_merge_falls_back_to_direct_merge_when_auto_merge_is_refused(self):
        self.gh.auto_merge_answer = REFUSAL
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        self.assertEqual(self.back_merge(), 0)
        self.assertIn(("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": self.head()}), self.gh.writes())
        self.assertIn("::warning::auto-merge unavailable (Pull request is in clean status); merging in this run when "
                      "the checks pass", self.stdout)
        self.assertFalse(self.gh.auto_merge_armed(1, "MERGE"))
        self.assertEqual(self.origin.rev("refs/heads/dev^2^"), self.m)

    def test_back_merge_direct_mode_on_a_graphql_failure_merges_only_when_clean(self):
        self.gh.auto_merge_error = "Resource not accessible by integration"
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}, {"mergeable_state": "blocked"},
                                {"mergeable_state": "clean"}]
        self.assertEqual(self.back_merge(), 0)
        self.assertIn("::warning::auto-merge unavailable (gh api POST graphql failed: Resource not accessible by "
                      "integration); merging in this run when the checks pass", self.stdout)
        merges = [payload for method, _, payload in self.gh.writes() if method == "PUT"]
        self.assertEqual(merges, [{"merge_method": "merge", "sha": self.head()}])

    def test_back_merge_direct_mode_times_out_when_never_clean(self):
        self.gh.auto_merge_answer = {"errors": [{"message": "Pull request is in unstable status"}]}
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "unstable"}]
        self.assertEqual(self.back_merge(timeout_minutes=1), 1)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was not merged within 1 minutes; auto-merge is not armed "
                      "(Pull request is in unstable status), re-run the back-merge job", self.stderr)
        self.assertNotIn("auto-merge stays armed", self.stderr)
        self.assertNotIn("PUT", [method for method, _ in self.paths()])

    def test_back_merge_direct_mode_keeps_polling_after_a_stale_head(self):
        self.gh.auto_merge_answer = REFUSAL
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        stale = ReleaseError(f"gh api PUT {R}/pulls/1/merge failed: HTTP 409", status=409)
        self.gh.fail[("PUT", f"{R}/pulls/1/merge")] = stale
        self.clock.at.append((30, lambda: self.gh.fail.clear()))
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual(len([method for method, _ in self.paths() if method == "PUT"]), 2)

    def test_back_merge_wait_ends_inside_the_app_token_life(self):
        """Regression guard: an installation token lives 60 minutes, so the wait is capped at 50."""
        self.assertEqual(MAX_TIMEOUT_MINUTES, 50)
        self.marked_branch()
        self.open_back_merge_pr(3)
        self.gh.pr_script[3] = [{"mergeable": True, **MERGED}]
        self.assertEqual(self.back_merge(timeout_minutes=50), 0)

    def test_back_merge_validates_inputs(self):
        cases = (({"tag": "1.3.0"}, "tag"), ({"tag": "v1.3"}, "tag"), ({"sha": "abc"}, "sha"),
                 ({"sha": self.m.upper()}, "sha"), ({"timeout_minutes": 0}, "timeout"),
                 ({"timeout_minutes": 51}, "timeout"), ({"timeout_minutes": True}, "timeout"),
                 ({"tag": "v01.3.0"}, "tag"), ({"tag": "v1.03.0"}, "tag"), ({"tag": "v1.3.00"}, "tag"))
        for kwargs, word in cases:
            with self.subTest(**kwargs):
                self.stderr = ""
                self.assertEqual(self.back_merge(**kwargs), 1)
                self.assertIn(word, self.stderr)
                self.assertNotIn("CIK-", self.stderr)
        self.assertEqual(self.gh.calls, [])


class MergeCommitTests(BackMergeFixture):
    def arm(self, method: str) -> None:
        self.gh.api("POST", "graphql", {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: "
                                                 f"{{pullRequestId: $id, mergeMethod: {method}}}) "
                                                 "{ clientMutationId } }", "variables": {"id": "PR_1"}})
        self.gh.calls.clear()

    def test_back_merge_rearms_auto_merge_armed_with_another_method(self):
        self.marked_branch()
        self.open_back_merge_pr(1)
        self.arm("SQUASH")
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        mutations = [payload["query"] for _, path, payload in self.gh.calls
                     if path == "graphql" and "enablePullRequestAutoMerge" in payload["query"]]
        self.assertEqual(len(mutations), 1)
        self.assertIn("mergeMethod: MERGE", mutations[0])
        self.assertTrue(self.gh.auto_merge_armed(1, "MERGE"))

    def test_back_merge_rearm_refused_switches_to_direct_mode(self):
        self.marked_branch()
        self.open_back_merge_pr(1)
        self.arm("SQUASH")
        self.gh.auto_merge_answer = REFUSAL
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        self.assertEqual(self.back_merge(), 0)
        self.assertIn("::warning::auto-merge unavailable (Pull request is in clean status)", self.stdout)
        self.assertIn(("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": self.head()}), self.gh.writes())

    def test_back_merge_squashed_by_hand_fails_and_a_rerun_opens_a_new_pr(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}]
        self.clock.at.append((30, lambda: self.gh.merge(1, squash=True)))
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(f"CIK-REL-015 {URL.format(1)} was merged without a merge commit: {self.m} is not in dev; "
                      "re-run the back-merge job to open a new pull request and let it merge with a merge commit",
                      self.stderr)
        self.assertNotIn(f"{URL.format(1)} merged", self.stdout)
        self.stderr = ""
        self.gh.pr_script[2] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual([pull["head"] for pull in self.gh.created_prs], [BRANCH, BRANCH])
        self.assertEqual(self.outputs(), {"pull-request": URL.format(2)})
        self.assertTrue(self.gh.auto_merge_armed(2, "MERGE"))
        self.assertEqual(self.origin.rev("refs/heads/dev^2^"), self.m)
        self.assertEqual(self.stderr, "")

    def test_back_merge_enable_answer_without_data_is_a_refusal(self):
        self.gh.auto_merge_answer = {"data": None}
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        self.assertEqual(self.back_merge(), 0)
        self.assertIn("::warning::auto-merge unavailable (", self.stdout)
        self.assertFalse(self.gh.auto_merge_armed(1, "MERGE"))
        self.assertIn(("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": self.head()}), self.gh.writes())


class DirectModeTests(BackMergeFixture):
    def setUp(self):
        super().setUp()
        self.gh.auto_merge_answer = REFUSAL

    def refuse_merges(self, detail: str) -> None:
        message = f"gh api PUT {R}/pulls/1/merge failed: HTTP 405: {detail}"
        self.gh.fail[("PUT", f"{R}/pulls/1/merge")] = ReleaseError(message, status=405)

    def test_back_merge_permanent_405_warns_once_and_carries_the_refusal(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        self.refuse_merges("Merge commits are not allowed on this repository")
        self.assertEqual(self.back_merge(timeout_minutes=2), 1)
        puts = [method for method, _ in self.paths() if method == "PUT"]
        self.assertGreater(len(puts), 2)
        self.assertEqual(self.stdout.count("::warning::direct merge refused ("), 1)
        self.assertIn(f"::warning::direct merge refused ({MERGE_405})", self.stdout)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was not merged within 2 minutes; auto-merge is not armed "
                      f"({MERGE_405}), re-run the back-merge job", self.stderr)

    def test_back_merge_warns_again_when_the_refusal_changes(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        self.refuse_merges("Base branch was modified")
        self.clock.at.append((30, lambda: self.refuse_merges("Merge commits are not allowed on this repository")))
        self.assertEqual(self.back_merge(timeout_minutes=2), 1)
        self.assertEqual(self.stdout.count("::warning::direct merge refused ("), 2)
        self.assertIn(f"auto-merge is not armed ({MERGE_405}), re-run the back-merge job", self.stderr)

    def test_back_merge_direct_conflict_does_not_claim_auto_merge(self):
        self.gh.pr_script[1] = [{"mergeable": False, "mergeable_state": "dirty"}]
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(f"CIK-REL-013 {BRANCH} conflicts with dev: resolution steps are on {URL.format(1)}; "
                      "auto-merge is not armed, re-run the back-merge job after resolving the conflict", self.stderr)
        self.assertNotIn("auto-merge stays armed", self.stderr)
        self.assertEqual(len(self.gh.comments[1]), 1)
        comment = self.gh.comments[1][0]
        self.assertNotIn("merges itself", comment)
        self.assertNotIn("Auto-merge stays armed", comment)
        self.assertIn("Auto-merge is not armed: once the push is green, re-run the back-merge job of the Release run; "
                      "it merges this pull request with a merge commit.", comment)
        self.assertIn("Do not squash or rebase it, so that `main` stays an ancestor of `dev`.", comment)
        self.assertNotIn("armed", self.gh.created_prs[0]["body"])


class TransientFailureTests(BackMergeFixture):
    def fail_reads(self, error: ReleaseError) -> None:
        self.gh.fail[("GET", f"{R}/pulls/1")] = error

    def test_back_merge_polls_again_after_a_server_error(self):
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.fail_reads(ReleaseError(f"gh api GET {R}/pulls/1 failed: HTTP 502: Bad Gateway", status=502))
        self.clock.at.append((10, self.gh.fail.clear))
        self.assertEqual(self.back_merge(), 0)
        self.assertIn(f"::warning::reading {URL.format(1)} failed (gh api GET {R}/pulls/1 failed: HTTP 502: "
                      "Bad Gateway); polling again", self.stdout)
        self.assertEqual(self.origin.rev("refs/heads/dev^2^"), self.m)
        self.assertEqual(self.stderr, "")

    def test_back_merge_polls_again_in_the_merge_wait(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}, MERGED]
        self.clock.at.append((1, lambda: self.fail_reads(ReleaseError(f"gh api GET {R}/pulls/1 timed out after 60s"))))
        self.clock.at.append((40, self.gh.fail.clear))
        self.assertEqual(self.back_merge(), 0)
        self.assertIn("timed out after 60s); polling again", self.stdout)

    def test_back_merge_timeout_carries_the_last_poll_failure(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}]
        self.clock.at.append((1, lambda: self.fail_reads(ReleaseError(f"gh api GET {R}/pulls/1 timed out after 60s"))))
        self.assertEqual(self.back_merge(timeout_minutes=1), 1)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was not merged within 1 minutes; auto-merge stays armed; "
                      f"the last poll failed: gh api GET {R}/pulls/1 timed out after 60s", self.stderr)

    def test_back_merge_timeout_forgets_a_poll_failure_that_a_later_poll_recovered(self):
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}]
        self.clock.at.append((1, lambda: self.fail_reads(ReleaseError(f"gh api GET {R}/pulls/1 timed out after 60s"))))
        self.clock.at.append((40, self.gh.fail.clear))
        self.assertEqual(self.back_merge(timeout_minutes=2), 1)
        self.assertIn("timed out after 60s); polling again", self.stdout)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was not merged within 2 minutes; auto-merge stays armed\n",
                      self.stderr)
        self.assertNotIn("the last poll failed", self.stderr)

    def test_back_merge_client_error_fails_at_once(self):
        self.fail_reads(ReleaseError(f"gh api GET {R}/pulls/1 failed: HTTP 404", status=404))
        self.assertEqual(self.back_merge(), 1)
        self.assertIn(f"gh api GET {R}/pulls/1 failed: HTTP 404", self.stderr)
        self.assertEqual(self.clock.sleeps, [])


if __name__ == "__main__":
    unittest.main()
