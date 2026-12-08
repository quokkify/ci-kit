from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release.errors import ReleaseError
from module_test_support import git
from release_flow_support import Origin, StatefulGh, commit_all, fake_gh_bin, pull_request

R = "repos/acme/widget"


class HarnessTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name).resolve()
        self.origin = Origin.create(self.tmp / "o")
        self.base = self.origin.commit("chore: initial", files={"a.txt": "a\n"}, branch="main")
        self.origin.branch("dev", "refs/heads/main")
        self.gh = StatefulGh(self.origin)


class OriginTests(HarnessTestCase):
    def test_commit_branch_tag_and_reads(self):
        sha = self.origin.commit("feat: b", "Body line.", {"dir/b.txt": "b\n"})
        self.assertEqual(self.origin.rev("refs/heads/dev"), sha)
        self.assertEqual(self.origin.rev(f"{sha}^"), self.base)
        self.assertEqual(self.origin.subject(sha), "feat: b")
        self.assertEqual(self.origin.show("refs/heads/dev", "dir/b.txt"), "b\n")
        self.origin.tag("v1.0.0", "refs/heads/main")
        self.assertEqual(self.origin.rev("refs/tags/v1.0.0"), self.base)
        self.assertEqual(git(self.origin.path, "cat-file", "-t", "refs/tags/v1.0.0"), "commit")
        self.assertIsNone(self.origin.rev_or_none("refs/heads/missing"))

    def test_commit_on_a_branch_that_origin_lacks_fails(self):
        with self.assertRaises(AssertionError):
            self.origin.commit("feat: x", branch="nowhere")

    def test_commit_follows_refs_moved_outside_the_seed(self):
        other = self.origin.commit("feat: other", branch="dev")
        self.origin.branch("dev", "refs/heads/main")
        sha = self.origin.commit("feat: again")
        self.assertEqual(self.origin.rev(f"{sha}^"), self.base)
        self.assertNotEqual(sha, other)

    def test_merge_makes_a_merge_commit(self):
        feature = self.origin.commit("feat: c", files={"c.txt": "c\n"})
        merge = self.origin.merge("dev", "main", "Release 1.0.0 (#1)")
        self.assertEqual(self.origin.rev(f"{merge}^1"), self.base)
        self.assertEqual(self.origin.rev(f"{merge}^2"), feature)
        self.assertEqual(self.origin.subject("refs/heads/main"), "Release 1.0.0 (#1)")

    def test_cherry_pick_records_the_trailer_on_the_branch(self):
        fix = self.origin.commit("fix: e (#5)", files={"e.txt": "e\n"})
        self.origin.branch("release/1.0.0", self.base)
        picked = self.origin.cherry_pick(fix, branch="release/1.0.0")
        self.assertEqual(self.origin.rev("refs/heads/release/1.0.0"), picked)
        self.assertEqual(self.origin.rev(f"{picked}^"), self.base)
        self.assertIn(f"(cherry picked from commit {fix})", git(self.origin.path, "log", "-1", "--format=%B", picked))
        self.assertEqual(self.origin.show(picked, "e.txt"), "e\n")

    def test_merge_resolves_conflicts_with_the_given_contents(self):
        self.origin.commit("feat: dev side", files={"a.txt": "dev\n"})
        self.origin.commit("fix: main side", files={"a.txt": "main\n", "m.txt": "m\n"}, branch="main")
        with self.assertRaises(AssertionError):
            self.origin.merge("main", "dev", "Merge main")
        merge = self.origin.merge("main", "dev", "Merge main", resolve={"a.txt": "both\n"})
        self.assertEqual(self.origin.rev(f"{merge}^2"), self.origin.rev("refs/heads/main"))
        self.assertEqual(self.origin.show(merge, "a.txt"), "both\n")
        self.assertEqual(self.origin.show(merge, "m.txt"), "m\n")
        self.assertEqual(self.origin.subject("refs/heads/dev"), "Merge main")

    def test_checkout_is_a_fresh_clone_at_the_ref_with_tags(self):
        self.origin.tag("v1.0.0", self.base)
        dev = self.origin.checkout()
        self.assertEqual(git(dev, "rev-parse", "--abbrev-ref", "HEAD"), "dev")
        self.assertEqual(git(dev, "tag", "--list"), "v1.0.0")
        detached = self.origin.checkout(self.base)
        self.assertNotEqual(dev, detached)
        self.assertEqual(git(detached, "rev-parse", "HEAD"), self.base)
        self.assertEqual(git(detached, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")

    def test_commit_all(self):
        repo = self.origin.checkout()
        (repo / "d.txt").write_text("d\n")
        sha = commit_all(repo, "feat: d")
        self.assertEqual(git(repo, "status", "--porcelain"), "")
        self.assertEqual(commit_all(repo, "chore: empty", allow_empty=True), git(repo, "rev-parse", "HEAD"))
        self.assertEqual(git(repo, "rev-parse", "HEAD^"), sha)
        with self.assertRaises(subprocess.CalledProcessError):
            commit_all(repo, "chore: nothing")


class StatefulGhRefTests(HarnessTestCase):
    def test_refs_write_through_to_the_bare_repository(self):
        with self.assertRaises(ReleaseError) as missing:
            self.gh.api("GET", f"{R}/git/ref/tags/v1.0.0")
        self.assertEqual(missing.exception.status, 404)
        created = self.gh.api("POST", f"{R}/git/refs", {"ref": "refs/tags/v1.0.0", "sha": self.base})
        self.assertEqual(created["object"]["sha"], self.base)
        self.assertEqual(self.origin.rev("refs/tags/v1.0.0"), self.base)
        self.assertEqual(self.gh.api("GET", f"{R}/git/ref/tags/v1.0.0")["object"]["sha"], self.base)
        with self.assertRaises(ReleaseError) as again:
            self.gh.api("POST", f"{R}/git/refs", {"ref": "refs/tags/v1.0.0", "sha": self.base})
        self.assertEqual(again.exception.status, 422)

    def test_matching_refs_reads_the_bare_repository(self):
        self.origin.branch("release/1.3.0", "refs/heads/main")
        refs = self.gh.api("GET", f"{R}/git/matching-refs/heads/release/")
        self.assertEqual(refs, [{"ref": "refs/heads/release/1.3.0", "object": {"sha": self.base, "type": "commit"}}])
        self.assertEqual(self.gh.api("GET", f"{R}/git/matching-refs/heads/back-merge/"), [])

    def test_matching_refs_can_hide_refs_that_the_bare_repository_holds(self):
        self.origin.branch("release/1.3.0", "refs/heads/main")
        self.origin.branch("back-merge/v1.2.0", "refs/heads/main")
        self.gh.hidden_matching_refs = ("refs/heads/release/",)
        self.assertEqual(self.gh.api("GET", f"{R}/git/matching-refs/heads/release/"), [])
        self.assertEqual([ref["ref"] for ref in self.gh.api("GET", f"{R}/git/matching-refs/heads/")],
                         ["refs/heads/back-merge/v1.2.0", "refs/heads/dev", "refs/heads/main"])
        self.assertEqual(self.gh.api("GET", f"{R}/git/ref/heads/release/1.3.0")["object"]["sha"], self.base)

    def test_calls_writes_and_injected_failures(self):
        self.gh.fail[("GET", f"{R}/git/ref/heads/dev")] = ReleaseError("boom", status=502)
        with self.assertRaises(ReleaseError) as failed:
            self.gh.api("GET", "repos/{repository}/git/ref/heads/dev")
        self.assertEqual(failed.exception.status, 502)
        self.gh.api("POST", f"{R}/git/refs", {"ref": "refs/heads/x", "sha": self.base})
        self.assertEqual(self.gh.calls[0], ("GET", f"{R}/git/ref/heads/dev", None))
        self.assertEqual(self.gh.writes(), [("POST", f"{R}/git/refs", {"ref": "refs/heads/x", "sha": self.base})])

    def test_unknown_routes_fail_the_test(self):
        with self.assertRaises(AssertionError):
            self.gh.api("DELETE", f"{R}/git/refs/heads/dev")
        with self.assertRaises(AssertionError):
            self.gh.api("GET", "repos/other/repo/pulls/1")


class StatefulGhPullTests(HarnessTestCase):
    def open_release_pr(self) -> dict:
        self.origin.branch("release/1.3.0", "refs/heads/main")
        return self.gh.api("POST", f"{R}/pulls",
                           {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main", "body": "notes"})

    def test_create_find_and_update_a_pull_request(self):
        pull = self.open_release_pr()
        self.assertEqual((pull["number"], pull["html_url"]), (1, "https://github.com/acme/widget/pull/1"))
        self.assertEqual(pull["head"]["sha"], self.base)
        self.assertEqual(self.gh.created_prs, [{"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main",
                                                "body": "notes"}])
        found = self.gh.api("GET", f"{R}/pulls?state=open&head=acme:release/1.3.0&base=main")
        self.assertEqual([item["number"] for item in found], [1])
        self.assertEqual(self.gh.api("GET", f"{R}/pulls?state=open&head=acme:release/1.3.0&base=dev"), [])
        self.gh.api("PATCH", f"{R}/pulls/1", {"body": "new notes"})
        self.assertEqual(self.gh.prs[1]["body"], "new notes")
        with self.assertRaises(ReleaseError) as duplicate:
            self.open_release_pr()
        self.assertEqual(duplicate.exception.status, 422)
        with self.assertRaises(ReleaseError) as missing:
            self.gh.api("GET", f"{R}/pulls/9")
        self.assertEqual(missing.exception.status, 404)

    def test_returned_objects_are_copies(self):
        self.open_release_pr()["body"] = "changed by the caller"
        self.assertEqual(self.gh.prs[1]["body"], "notes")

    def test_pr_script_plays_successive_states_then_keeps_the_last(self):
        self.open_release_pr()
        self.gh.pr_script[1] = [{"mergeable": None}, {"mergeable": True, "mergeable_state": "clean"}]
        states = [self.gh.api("GET", f"{R}/pulls/1")["mergeable"] for _ in range(3)]
        self.assertEqual(states, [None, True, True])

    def test_merge_checks_the_head_and_closes_the_pull_request(self):
        self.open_release_pr()
        with self.assertRaises(ReleaseError) as stale:
            self.gh.api("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": "f" * 40})
        self.assertEqual(stale.exception.status, 409)
        self.gh.api("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": self.base})
        self.assertTrue(self.gh.prs[1]["merged"])
        self.assertEqual(self.gh.prs[1]["state"], "closed")
        with self.assertRaises(ReleaseError) as closed:
            self.gh.api("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": self.base})
        self.assertEqual(closed.exception.status, 405)

    def test_head_sha_follows_the_branch_while_open(self):
        self.open_release_pr()
        moved = self.origin.commit("chore(release): refresh 1.3.0", branch="release/1.3.0")
        self.assertEqual(self.gh.api("GET", f"{R}/pulls/1")["head"]["sha"], moved)
        listed = self.gh.api("GET", f"{R}/pulls?state=open&head=acme:release/1.3.0&base=main")
        self.assertEqual(listed[0]["head"]["sha"], moved)
        self.gh.api("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": moved})
        self.assertTrue(self.gh.prs[1]["merged"])
        self.origin.commit("feat: after the merge", branch="release/1.3.0")
        self.assertEqual(self.gh.api("GET", f"{R}/pulls/1")["head"]["sha"], moved)

    def test_merge_through_the_api_makes_a_merge_commit_on_the_base(self):
        self.origin.branch("release/1.3.0", "refs/heads/main")
        head = self.origin.commit("chore(release): 1.3.0", branch="release/1.3.0")
        self.gh.api("POST", f"{R}/pulls", {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main",
                                           "body": "notes"})
        answer = self.gh.api("PUT", f"{R}/pulls/1/merge", {"merge_method": "merge", "sha": head})
        merge = self.origin.rev("refs/heads/main")
        self.assertEqual(answer, {"sha": merge, "merged": True})
        self.assertEqual(self.origin.rev(f"{merge}^1"), self.base)
        self.assertEqual(self.origin.rev(f"{merge}^2"), head)
        self.assertEqual(self.origin.subject(merge), "Merge pull request #1 from acme/release/1.3.0")
        self.assertEqual((self.gh.prs[1]["merge_commit_sha"], self.gh.prs[1]["merged_at"]),
                         (merge, "2026-12-01T00:00:00Z"))
        self.assertEqual(self.gh.api("GET", f"{R}/commits/{merge}/pulls"), [])
        self.gh.default_branch = "main"
        self.assertEqual([pull["number"] for pull in self.gh.api("GET", f"{R}/commits/{merge}/pulls")], [1])

    def test_commit_pulls_lists_only_open_pulls_outside_the_default_branch(self):
        self.origin.branch("release/1.3.0", "refs/heads/main")
        head = self.origin.commit("chore(release): 1.3.0", branch="release/1.3.0")
        self.gh.api("POST", f"{R}/pulls", {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main"})
        self.assertEqual(self.gh.default_branch, "dev")
        self.assertEqual([pull["number"] for pull in self.gh.api("GET", f"{R}/commits/{head}/pulls")], [1])
        self.gh.merge(1)
        self.assertEqual(self.gh.api("GET", f"{R}/commits/{head}/pulls"), [])
        self.origin.merge("main", "dev", "Back-merge release 1.3.0 (#2)")
        self.assertEqual([pull["number"] for pull in self.gh.api("GET", f"{R}/commits/{head}/pulls")], [1])

    def test_head_filter_matches_the_owner_of_the_head_repository(self):
        self.origin.branch("back-merge/v1.3.0", "refs/heads/main")
        self.gh.prs[9] = pull_request(9, "Back-merge release 1.3.0", repository="acme/widget-fork",
                                      head="back-merge/v1.3.0", merged=False)
        self.gh.prs[10] = pull_request(10, "Back-merge release 1.3.0", repository="other/widget",
                                       head="back-merge/v1.3.0", merged=False)
        listed = self.gh.api("GET", f"{R}/pulls?state=open&head=acme:back-merge/v1.3.0&base=dev")
        self.assertEqual([pull["number"] for pull in listed], [9])
        listed = self.gh.api("GET", f"{R}/pulls?state=open&head=other:back-merge/v1.3.0&base=dev")
        self.assertEqual([pull["number"] for pull in listed], [10])

    def test_scripted_merged_state_merges_the_head_with_a_merge_commit(self):
        self.origin.branch("release/1.3.0", "refs/heads/main")
        head = self.origin.commit("chore(release): 1.3.0", files={"r.txt": "r\n"}, branch="release/1.3.0")
        self.gh.api("POST", f"{R}/pulls", {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main"})
        self.gh.pr_script[1] = [{"mergeable": True}, {"merged": True, "state": "closed"}]
        self.assertFalse(self.gh.api("GET", f"{R}/pulls/1")["merged"])
        self.assertEqual(self.origin.rev("refs/heads/main"), self.base)
        pull = self.gh.api("GET", f"{R}/pulls/1")
        merge = self.origin.rev("refs/heads/main")
        self.assertTrue(pull["merged"])
        self.assertEqual(pull["merge_commit_sha"], merge)
        self.assertEqual(self.origin.rev(f"{merge}^2"), head)
        self.assertEqual([call[0] for call in self.gh.calls], ["POST", "GET", "GET"])

    def test_squash_merge_puts_the_head_tree_on_the_base_without_its_history(self):
        self.origin.branch("release/1.3.0", "refs/heads/main")
        head = self.origin.commit("chore(release): 1.3.0", files={"r.txt": "r\n"}, branch="release/1.3.0")
        self.gh.api("POST", f"{R}/pulls", {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main"})
        self.gh.calls.clear()
        squashed = self.gh.merge(1, squash=True)
        self.assertEqual(self.origin.rev("refs/heads/main"), squashed)
        self.assertEqual(self.origin.rev(f"{squashed}^1"), self.base)
        self.assertIsNone(self.origin.rev_or_none(f"{squashed}^2"))
        self.assertEqual(self.origin.show(squashed, "r.txt"), "r\n")
        self.assertNotEqual(git(self.origin.path, "merge-base", head, squashed), head)
        self.assertTrue(self.gh.prs[1]["merged"])
        self.assertEqual(self.gh.prs[1]["merge_commit_sha"], squashed)
        self.assertEqual(self.gh.calls, [])

    def test_commit_pulls_and_comments(self):
        self.gh.prs[4] = pull_request(4, "Release 1.3.0", head="release/1.3.0", base="main",
                                      merge_commit_sha=self.base)
        self.assertEqual([pull["number"] for pull in self.gh.api("GET", f"{R}/commits/{self.base}/pulls")], [4])
        self.assertEqual(self.gh.api("GET", f"{R}/commits/{'e' * 40}/pulls"), [])
        self.gh.api("POST", f"{R}/issues/4/comments", {"body": "first"})
        self.assertEqual(self.gh.comments, {4: ["first"]})
        self.assertEqual(self.gh.api("GET", f"{R}/issues/4/comments"), [{"body": "first"}])

    def test_auto_merge_through_graphql(self):
        self.open_release_pr()
        query = {"query": "query($id: ID!) { node(id: $id) { ... on PullRequest { autoMergeRequest { mergeMethod } } } }",
                 "variables": {"id": "PR_1"}}
        mutation = {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, "
                             "mergeMethod: MERGE}) { clientMutationId } }", "variables": {"id": "PR_1"}}
        self.assertIsNone(self.gh.api("POST", "graphql", query)["data"]["node"]["autoMergeRequest"])
        self.assertFalse(self.gh.auto_merge_armed(1, "MERGE"))
        self.gh.api("POST", "graphql", mutation)
        self.assertTrue(self.gh.auto_merge_armed(1, "MERGE"))
        self.assertFalse(self.gh.auto_merge_armed(1, "SQUASH"))
        self.assertEqual(self.gh.api("POST", "graphql", query)["data"]["node"]["autoMergeRequest"],
                         {"mergeMethod": "MERGE"})
        self.gh.auto_merge_error = "Pull request is in clean status"
        with self.assertRaisesRegex(ReleaseError, "Pull request is in clean status"):
            self.gh.api("POST", "graphql", mutation)
        with self.assertRaises(ReleaseError):
            self.gh.api("POST", "graphql", {"query": query["query"], "variables": {"id": "PR_9"}})

    def test_auto_merge_answer_is_returned_verbatim_without_arming(self):
        self.open_release_pr()
        mutation = {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, "
                             "mergeMethod: MERGE}) { clientMutationId } }", "variables": {"id": "PR_1"}}
        refusal = {"data": {"enablePullRequestAutoMerge": None},
                   "errors": [{"message": "Pull request is in clean status"}]}
        self.gh.auto_merge_answer = refusal
        self.assertEqual(self.gh.api("POST", "graphql", mutation), refusal)
        self.gh.auto_merge_answer = {"data": None}
        self.assertEqual(self.gh.api("POST", "graphql", mutation), {"data": None})
        self.assertFalse(self.gh.auto_merge_armed(1, "MERGE"))

    def test_auto_merge_with_another_method_is_replaced(self):
        self.open_release_pr()
        squash = {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, "
                           "mergeMethod: SQUASH}) { clientMutationId } }", "variables": {"id": "PR_1"}}
        self.gh.api("POST", "graphql", squash)
        self.assertTrue(self.gh.auto_merge_armed(1, "SQUASH"))
        self.gh.api("POST", "graphql", {**squash, "query": squash["query"].replace("SQUASH", "MERGE")})
        self.assertTrue(self.gh.auto_merge_armed(1, "MERGE"))


class StatefulGhReleaseTests(HarnessTestCase):
    def test_create_read_and_update_a_release(self):
        with self.assertRaises(ReleaseError) as missing:
            self.gh.api("GET", f"{R}/releases/tags/v1.3.0")
        self.assertEqual(missing.exception.status, 404)
        created = self.gh.api("POST", f"{R}/releases", {"tag_name": "v1.3.0", "name": "v1.3.0", "body": "notes",
                                                         "make_latest": "true"})
        self.assertEqual(self.gh.api("GET", f"{R}/releases/tags/v1.3.0"), created)
        self.gh.api("PATCH", f"{R}/releases/{created['id']}", {"body": "new"})
        self.assertEqual(self.gh.releases["v1.3.0"]["body"], "new")
        with self.assertRaises(ReleaseError) as unknown:
            self.gh.api("PATCH", f"{R}/releases/99", {"body": "x"})
        self.assertEqual(unknown.exception.status, 404)


class FakeGhBinTests(unittest.TestCase):
    def test_fake_gh_serves_pulls_and_fails_otherwise(self):
        with tempfile.TemporaryDirectory() as directory:
            pull = pull_request(11, "feat: a")
            gh = fake_gh_bin(Path(directory), {11: pull}, failures={12: 502}) / "gh"

            def run(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run([str(gh), *args], capture_output=True, text=True, check=False)

            served = run("api", "repos/acme/widget/pulls/11")
            self.assertEqual((served.returncode, json.loads(served.stdout)), (0, pull))
            self.assertIn("(HTTP 502)", run("api", "repos/acme/widget/pulls/12").stderr)
            self.assertIn("(HTTP 404)", run("api", "repos/acme/widget/pulls/13").stderr)
            other = run("pr", "list")
            self.assertEqual(other.returncode, 1)
            self.assertIn("unexpected arguments", other.stderr)


if __name__ == "__main__":
    unittest.main()
