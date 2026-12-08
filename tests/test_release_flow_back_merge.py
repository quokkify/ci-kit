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
from ci_kit.release.flow import CONFLICT_MARKER, MAX_TIMEOUT_MINUTES, Run, back_merge

R = base.R
BRANCH = "back-merge/v1.3.0"
URL = "https://github.com/acme/widget/pull/{}"
MERGED = {"merged": True, "state": "closed"}
TOO_LONG = 24 * 3600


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
        self.assertEqual(self.origin.rev(f"refs/heads/{BRANCH}"), self.m)
        self.assertEqual(self.gh.created_prs[0]["title"], "Back-merge release 1.3.0")
        self.assertEqual(self.gh.created_prs[0]["base"], "dev")
        self.assertEqual(self.gh.created_prs[0]["head"], BRANCH)
        self.assertEqual(self.gh.created_prs[0]["body"],
                         f"Merges release 1.3.0 (`v1.3.0`, {self.m}) back into `dev` so that `main` is an ancestor of "
                         "`dev` again. Auto-merge is armed with a merge commit; do not squash.")
        self.assertTrue(self.gh.auto_merge_armed(1, "MERGE"))
        self.assertEqual(self.outputs(), {"pull-request": URL.format(1)})
        self.assertEqual(self.gh.comments, {})
        self.assertNotIn("PUT", [method for method, _ in self.paths()])

    def test_back_merge_reuses_existing_branch_and_pr(self):
        self.origin.branch(BRANCH, self.m)
        self.gh.prs = {1: base.pull_request(1, "Release 1.3.0", head="release/1.3.0", base="main")}
        self.open_back_merge_pr(3)
        self.gh.pr_script[3] = [{"mergeable": True, **MERGED}]
        self.assertEqual(self.back_merge(), 0)
        paths = self.paths()
        self.assertNotIn(("POST", f"{R}/git/refs"), paths)
        self.assertNotIn(("POST", f"{R}/pulls"), paths)
        self.assertEqual(self.outputs(), {"pull-request": URL.format(3)})

    def test_back_merge_does_not_rearm_armed_auto_merge(self):
        self.origin.branch(BRANCH, self.m)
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
        self.origin.branch(BRANCH, self.m)
        resolution = self.origin.merge("dev", BRANCH, "Merge origin/dev")
        self.gh.pr_script[1] = [{"mergeable": True}, MERGED]
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual(self.origin.rev(f"refs/heads/{BRANCH}"), resolution)
        self.assertNotIn(("POST", f"{R}/git/refs"), self.paths())
        self.assertEqual(self.gh.created_prs[0]["head"], BRANCH)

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
        self.clock.at.append((120, lambda: self.gh.prs[1].update(MERGED)))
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
        self.gh.auto_merge_refusal = "Pull request is in clean status"
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        self.assertEqual(self.back_merge(), 0)
        self.assertIn(("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": self.m}), self.gh.writes())
        self.assertIn("::warning::auto-merge unavailable (Pull request is in clean status); merging in this run when "
                      "the checks pass", self.stdout)
        self.assertFalse(self.gh.auto_merge_armed(1, "MERGE"))
        self.assertEqual(self.origin.rev("refs/heads/dev^2"), self.m)

    def test_back_merge_direct_mode_on_a_graphql_failure_merges_only_when_clean(self):
        self.gh.auto_merge_error = "Resource not accessible by integration"
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "blocked"}, {"mergeable_state": "blocked"},
                                {"mergeable_state": "clean"}]
        self.assertEqual(self.back_merge(), 0)
        self.assertIn("::warning::auto-merge unavailable (gh api POST graphql failed: Resource not accessible by "
                      "integration); merging in this run when the checks pass", self.stdout)
        merges = [payload for method, _, payload in self.gh.writes() if method == "PUT"]
        self.assertEqual(merges, [{"merge_method": "merge", "sha": self.m}])

    def test_back_merge_direct_mode_times_out_when_never_clean(self):
        self.gh.auto_merge_refusal = "Pull request is in unstable status"
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "unstable"}]
        self.assertEqual(self.back_merge(timeout_minutes=1), 1)
        self.assertIn(f"CIK-REL-014 {URL.format(1)} was not merged within 1 minutes", self.stderr)
        self.assertNotIn("PUT", [method for method, _ in self.paths()])

    def test_back_merge_direct_mode_keeps_polling_after_a_stale_head(self):
        self.gh.auto_merge_refusal = "Pull request is in clean status"
        self.gh.pr_script[1] = [{"mergeable": True, "mergeable_state": "clean"}]
        stale = ReleaseError(f"gh api PUT {R}/pulls/1/merge failed: HTTP 409", status=409)
        self.gh.fail[("PUT", f"{R}/pulls/1/merge")] = stale
        self.clock.at.append((30, lambda: self.gh.fail.clear()))
        self.assertEqual(self.back_merge(), 0)
        self.assertEqual(len([method for method, _ in self.paths() if method == "PUT"]), 2)

    def test_back_merge_validates_inputs(self):
        cases = (({"tag": "1.3.0"}, "tag"), ({"tag": "v1.3"}, "tag"), ({"sha": "abc"}, "sha"),
                 ({"sha": self.m.upper()}, "sha"), ({"timeout_minutes": 0}, "timeout"),
                 ({"timeout_minutes": MAX_TIMEOUT_MINUTES + 1}, "timeout"), ({"timeout_minutes": True}, "timeout"))
        for kwargs, word in cases:
            with self.subTest(**kwargs):
                self.stderr = ""
                self.assertEqual(self.back_merge(**kwargs), 1)
                self.assertIn(word, self.stderr)
                self.assertNotIn("CIK-", self.stderr)
        self.assertEqual(self.gh.calls, [])


if __name__ == "__main__":
    unittest.main()
