from __future__ import annotations

import io
import os
import sys
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import test_release_flow_cut_refresh as base
from ci_kit.cli import main
from ci_kit.release.errors import ReleaseError
from ci_kit.release.files import check_version_files
from ci_kit.release.flow import Run, guard, tag
from ci_kit.release.gh import Gh
from ci_kit.release.prepare import section_at
from module_test_support import git
from release_flow_support import pull_request

R = base.R
CONFIG = base.CONFIG
GUARD_006 = "CIK-REL-006 only `release/X.Y.Z` merges into `main`; retarget this PR to `dev`"


class GuardTagFixture(base.FlowFixture):
    def setUp(self):
        self.stdout = ""
        super().setUp()

    def call(self, command, run: Run, **kwargs) -> int:
        self.run = run
        with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out:
            code = command(run, **kwargs)
        self.stderr += err.getvalue()
        self.stdout += out.getvalue()
        return code


class GuardTests(GuardTagFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.cut(), 0)
        self.gh.calls.clear()
        self.stderr = ""

    def guard(self, head_ref: str = "release/1.3.0", head_repository: str = "acme/widget") -> int:
        run = self.run_at("release/1.3.0")
        self.repo = run.repo
        return self.call(guard, run, head_ref=head_ref, head_repository=head_repository)

    def test_guard_passes_at_a_fixed_point(self):
        self.assertEqual(self.guard(), 0)
        self.assertEqual(self.gh.calls, [])

    def test_guard_cli_runs_without_a_token(self):
        """Regression guard: release-guard.yml gives the command no token, so the CLI must pass without one."""
        repo = self.run_at("release/1.3.0").repo
        environ = {key: value for key, value in os.environ.items() if key not in ("GH_TOKEN", "GITHUB_TOKEN")}
        with mock.patch.dict(os.environ, environ, clear=True), \
                mock.patch("ci_kit.release.config.load_config", return_value=CONFIG), \
                mock.patch.object(Gh, "api", side_effect=AssertionError("the guard called the GitHub API")), \
                redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()):
            code = main(["release", "guard", "--repo", str(repo), "--repository", "acme/widget",
                         "--head-ref", "release/1.3.0", "--head-repository", "acme/widget"])
        self.assertEqual(code, 0, err.getvalue())

    def test_guard_rejects_non_release_heads(self):
        for head in ("feature/x", "dev", "release/1.3", "back-merge/v1.2.0"):
            with self.subTest(head=head):
                self.stderr = ""
                self.assertEqual(self.guard(head_ref=head), 1)
                self.assertIn(GUARD_006, self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_rejects_fork_release_head(self):
        self.assertEqual(self.guard(head_repository="fork/widget"), 1)
        self.assertIn(GUARD_006, self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_rejects_existing_tag(self):
        self.origin.tag("v1.3.0", "refs/heads/release/1.3.0")
        self.assertEqual(self.guard(), 1)
        self.assertIn("CIK-REL-004 tag v1.3.0 already exists; release/1.3.0 names a released version: close this "
                      "pull request, delete the branch and release from an unreleased version", self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_rejects_version_not_above_last(self):
        self.origin.commit("fix: on main", files={"main.txt": "m\n"}, branch="main")
        self.origin.tag("v1.3.0", "refs/heads/main")
        self.origin.merge("main", "release/1.3.0", "Merge main into release/1.3.0")
        self.assertEqual(self.guard(), 1)
        self.assertIn("CIK-REL-005 1.3.0 is not greater than the last release 1.3.0", self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_requires_main_in_the_head(self):
        self.origin.branch("release/1.2.1", "refs/heads/main")
        self.origin.commit("fix(api): crash", files={"hot.txt": "h\n"}, branch="release/1.2.1")
        self.origin.merge("release/1.2.1", "main", "Release 1.2.1 (#2)")
        self.origin.tag("v1.2.1", "refs/heads/main")
        self.assertEqual(self.guard(), 1)
        self.assertIn("CIK-REL-007 release/1.3.0 does not contain main: merge origin/main into it and push",
                      self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_rejects_stale_notes(self):
        old = self.origin.rev("refs/heads/dev")
        new = self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        self.assertEqual(self.guard(), 1)
        self.assertIn(f"CIK-REL-008 release/1.3.0 is not prepared: CHANGELOG.md top section was rendered from {old}, "
                      f"the branch head is {new}; run the `Release` workflow on release/1.3.0", self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_rejects_stale_version_file(self):
        self.origin.commit("chore: reset version", files={"version.txt": "1.2.0\n"}, branch="release/1.3.0")
        self.assertEqual(self.guard(), 1)
        problems = check_version_files(self.repo, CONFIG, "1.3.0")
        self.assertEqual(problems, ["version.txt: expected 1.3.0, found 1.2.0"])
        self.assertIn("CIK-REL-008 release/1.3.0 is not prepared: ", self.stderr)
        self.assertIn(problems[-1], self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_guard_refuses_an_unreadable_plain_version_file(self):
        self.origin.commit("chore: break version", files={"version.txt": "one point three\n"}, branch="release/1.3.0")
        self.assertEqual(self.guard(), 1)
        self.assertIn("CIK-REL-008 release/1.3.0 is not prepared: version.txt: a plain version file must hold a "
                      "single X.Y.Z line; fix it on the branch and push", self.stderr)
        self.assertEqual(self.gh.calls, [])


    def test_guard_reports_a_failure_of_the_check_with_its_own_message(self):
        failure = ReleaseError("git log --first-parent --format=%H%x00%s HEAD -- failed: fatal: bad object HEAD")
        with mock.patch("ci_kit.release.flow.check", side_effect=failure):
            self.assertEqual(self.guard(), 1)
        self.assertIn(str(failure), self.stderr)
        self.assertNotIn("CIK-REL-008", self.stderr)
        self.assertEqual(self.gh.calls, [])


class TagTests(GuardTagFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.cut(), 0)
        self.merge_release()

    def merge_release(self, *, head_repository: str = "acme/widget", merge_commit_sha: str | None = None) -> None:
        head = self.origin.rev("refs/heads/release/1.3.0")
        self.merge = self.origin.merge("release/1.3.0", "main", "Release 1.3.0 (#1)")
        self.mark_merged(head, merge_commit_sha or self.merge, head_repository)

    def mark_merged(self, head: str, merge: str, head_repository: str = "acme/widget") -> None:
        pull = pull_request(1, "Release 1.3.0", head="release/1.3.0", head_sha=head, base="main",
                            merge_commit_sha=merge)
        pull["head"]["repo"]["full_name"] = head_repository
        self.gh.prs = {1: pull}
        self.gh.calls.clear()
        self.stderr = ""

    def tag(self, sha: str) -> int:
        return self.call(tag, self.run_at("main"), sha=sha)

    def test_tag_creates_lightweight_tag_and_release(self):
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual(git(self.origin.path, "cat-file", "-t", "refs/tags/v1.3.0"), "commit")
        self.assertEqual(self.origin.rev("refs/tags/v1.3.0"), self.merge)
        release = self.gh.releases["v1.3.0"]
        self.assertEqual((release["name"], release["make_latest"]), ("v1.3.0", "true"))
        self.assertEqual(release["body"], section_at(self.run.repo, self.merge, "1.3.0"))
        self.assertIn("add search", release["body"])
        self.assertEqual(self.outputs(), {"released": "true", "version": "1.3.0", "tag": "v1.3.0",
                                          "sha": self.merge})

    def test_tag_not_a_release_merge(self):
        self.origin.branch("feature/x", "refs/heads/main")
        self.origin.commit("docs: readme", files={"README.md": "x\n"}, branch="feature/x")
        other = self.origin.merge("feature/x", "main", "Merge feature/x")
        self.assertEqual(self.tag(other), 0)
        self.assertIn("not a release merge, nothing to do", self.stdout)
        self.assertEqual(self.outputs(), {"released": "false", "version": "", "tag": "", "sha": ""})
        self.assertEqual(self.gh.writes(), [])

    def assert_release_shaped_miss(self, rejected: str | None) -> None:
        """A merge of a release commit that no pull request explains fails and names each rejected candidate."""
        self.assertEqual(self.tag(self.merge), 1)
        release_commit = self.origin.rev(f"{self.merge}^2")
        named = f" (rejected: {rejected})" if rejected else ""
        self.assertIn(f"{self.merge} merges the release commit {release_commit} (chore(release): 1.3.0) but none of the "
                      "last 100 closed pull requests into main from acme/widget has it as its merge commit"
                      f"{named}: merge a release only through its release pull request. Re-run this job if the list "
                      "lagged behind the merge; otherwise release the merged state as the next patch through a hotfix",
                      self.stderr)
        self.assertEqual(self.gh.writes(), [])
        self.assertIsNone(self.origin.rev_or_none("refs/tags/v1.3.0"))

    def test_tag_finds_the_release_merge_without_the_commit_route(self):
        self.gh.fail[("GET", f"{R}/commits/{self.merge}/pulls")] = ReleaseError(
            f"gh api GET {R}/commits/{self.merge}/pulls failed: HTTP 502", status=502)
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual(self.outputs()["released"], "true")
        self.assertEqual(self.gh.calls[0][:2], ("GET", f"{R}/pulls?state=closed&base=main&sort=updated&direction=desc"
                                                       "&per_page=100"))
        self.assertNotIn("/commits/", " ".join(path for _, path, _ in self.gh.calls))

    def test_tag_fails_on_a_release_shaped_merge_without_a_pull_request(self):
        self.gh.prs = {}
        self.assert_release_shaped_miss(None)

    def test_tag_ignores_a_pull_request_from_another_repository_with_the_same_merge_commit(self):
        fork = pull_request(0, "Release 1.3.0", repository="acme/widget-fork", head="release/1.3.0",
                            head_sha=self.origin.rev(f"{self.merge}^2"), base="main", merge_commit_sha=self.merge)
        self.gh.prs[0] = fork
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual(self.outputs()["released"], "true")
        self.assertEqual(self.origin.rev("refs/tags/v1.3.0"), self.merge)

    def test_tag_prefers_the_release_head_among_pulls_with_the_same_merge_commit(self):
        self.gh.prs[0] = pull_request(0, "Unrelated", head="feature/other", base="main", merge_commit_sha=self.merge)
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual(self.outputs()["released"], "true")
        self.assertEqual(self.origin.rev("refs/tags/v1.3.0"), self.merge)

    def test_tag_rejects_fork_release_head(self):
        self.mark_merged(self.origin.rev("refs/heads/release/1.3.0"), self.merge, "acme/widget-fork")
        self.assert_release_shaped_miss("https://github.com/acme/widget/pull/1 has its head in acme/widget-fork")

    def test_tag_rejects_pr_whose_merge_commit_is_another_sha(self):
        self.mark_merged(self.merge, "f" * 40)
        self.assert_release_shaped_miss(None)

    def test_tag_rejects_unmerged_and_non_main_pulls(self):
        for change, rejected in (({"merged_at": None}, "https://github.com/acme/widget/pull/1 was closed without merging"),
                                 ({"base": {"ref": "dev", "repo": {"full_name": "acme/widget"}}}, None)):
            with self.subTest(change=change):
                self.stderr = ""
                self.mark_merged(self.origin.rev("refs/heads/release/1.3.0"), self.merge)
                self.gh.prs[1].update(change)
                self.assert_release_shaped_miss(rejected)

    def test_tag_accepts_existing_tag_at_the_same_sha(self):
        self.origin.tag("v1.3.0", self.merge)
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual([call[:2] for call in self.gh.writes()], [("POST", f"{R}/releases")])
        self.assertEqual(self.outputs()["released"], "true")

    def test_tag_accepts_a_tag_created_concurrently_at_the_same_sha(self):
        self.gh.fail[("GET", f"{R}/git/ref/tags/v1.3.0")] = ReleaseError(
            f"gh api GET {R}/git/ref/tags/v1.3.0 failed: HTTP 404", status=404)
        self.origin.tag("v1.3.0", self.merge)
        real = self.gh.api

        def first_get_misses(method, path, payload=None):
            if (method, path) == ("POST", f"{R}/git/refs"):
                del self.gh.fail[("GET", f"{R}/git/ref/tags/v1.3.0")]
            return real(method, path, payload)

        self.gh.api = first_get_misses
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual([call[:2] for call in self.gh.writes()],
                         [("POST", f"{R}/git/refs"), ("POST", f"{R}/releases")])

    def test_tag_refuses_tag_at_another_sha(self):
        first_parent = self.origin.rev(f"{self.merge}^1")
        self.origin.tag("v1.3.0", first_parent)
        self.assertEqual(self.tag(self.merge), 1)
        self.assertIn(f"CIK-REL-009 tag v1.3.0 points at {first_parent}, not {self.merge}; "
                      "a release tag is never moved", self.stderr)
        self.assertNotIn("releases", " ".join(path for _, path, _ in self.gh.writes()))
        self.assertEqual(self.origin.rev("refs/tags/v1.3.0"), first_parent)

    def test_tag_updates_release_body_only_when_it_differs(self):
        self.origin.tag("v1.3.0", self.merge)
        self.gh.releases["v1.3.0"] = {"id": 5, "tag_name": "v1.3.0", "name": "v1.3.0", "body": "x"}
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual([call[:2] for call in self.gh.writes()], [("PATCH", f"{R}/releases/5")])
        self.assertEqual(self.gh.releases["v1.3.0"]["body"], section_at(self.run.repo, self.merge, "1.3.0"))
        self.assertEqual(self.tag(self.merge), 0)
        self.assertEqual(len(self.gh.writes()), 1)

    def test_tag_requires_changelog_section(self):
        self.build()
        self.origin.branch("release/1.3.0", "refs/heads/dev")
        self.merge_release()
        self.assertEqual(self.tag(self.merge), 1)
        self.assertIn(f"CIK-REL-010 CHANGELOG.md at {self.merge} has no 1.3.0 section on top", self.stderr)
        self.assertEqual(self.gh.writes(), [])
        self.assertIsNone(self.origin.rev_or_none("refs/tags/v1.3.0"))

    def test_tag_requires_merge_tree_equal_to_release_head(self):
        self.build()
        self.assertEqual(self.cut(), 0)
        head = self.origin.rev("refs/heads/release/1.3.0")
        clone = self.origin.checkout("main")
        git(clone, "merge", "-q", "--no-ff", "--no-commit", "origin/release/1.3.0")
        (clone / "extra.txt").write_text("not reviewed\n", encoding="utf-8")
        git(clone, "add", "-A")
        git(clone, "commit", "-q", "-m", "Release 1.3.0 (#1)")
        git(clone, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.merge = git(clone, "rev-parse", "HEAD")
        self.mark_merged(head, self.merge)
        self.assertEqual(self.tag(self.merge), 1)
        self.assertIn(f"CIK-REL-011 merge commit {self.merge} does not have the tree of release/1.3.0", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_tag_refuses_a_sha_that_is_not_a_full_commit_id(self):
        for sha in (self.merge[:12], "--help", self.merge.upper()):
            with self.subTest(sha=sha):
                self.stderr = ""
                self.assertEqual(self.tag(sha), 1)
                self.assertIn("tag-release needs the full 40-character commit SHA", self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_tag_refuses_a_single_parent_commit(self):
        tip = self.origin.rev(f"{self.merge}^2")
        self.mark_merged(self.merge, tip)
        self.assertEqual(self.tag(tip), 1)
        self.assertIn(f"CIK-REL-011 merge commit {tip} does not have the tree of release/1.3.0: it is not a merge commit",
                      self.stderr)
        self.assertEqual(self.gh.writes(), [])
        self.assertIsNone(self.origin.rev_or_none("refs/tags/v1.3.0"))

    def test_tag_refuses_a_merge_of_a_commit_beyond_the_reviewed_head(self):
        self.build()
        self.assertEqual(self.cut(), 0)
        reviewed = self.origin.rev("refs/heads/release/1.3.0")
        clone = self.origin.checkout("release/1.3.0")
        (clone / "unreviewed.txt").write_text("never pushed\n", encoding="utf-8")
        git(clone, "add", "-A")
        git(clone, "commit", "-q", "-m", "fix: unreviewed")
        beyond = git(clone, "rev-parse", "HEAD")
        git(clone, "switch", "-q", "-C", "main", "origin/main")
        git(clone, "merge", "-q", "--no-ff", "-m", "Release 1.3.0 (#1)", beyond)
        git(clone, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.merge = git(clone, "rev-parse", "HEAD")
        self.mark_merged(reviewed, self.merge)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), reviewed)
        self.assertEqual(self.tag(self.merge), 1)
        self.assertIn(f"CIK-REL-011 merge commit {self.merge} does not have the tree of release/1.3.0: its second "
                      f"parent is {beyond}, the reviewed head is {reviewed}", self.stderr)
        self.assertEqual(self.gh.writes(), [])
        self.assertIsNone(self.origin.rev_or_none("refs/tags/v1.3.0"))

    def test_tag_names_a_shallow_checkout_instead_of_a_tree_mismatch(self):
        shallow = self.tmp / "shallow"
        git(self.tmp, "clone", "-q", "--depth", "1", "--branch", "main", self.origin.path.as_uri(), str(shallow))
        run = Run(repo=shallow, repository="acme/widget", gh=self.gh, config=CONFIG, today="2026-12-07",
                  github_output=self.tmp / "out-shallow", step_summary=self.tmp / "summary-shallow")
        self.assertEqual(self.call(tag, run, sha=self.merge), 1)
        self.assertIn(f"the parents of release merge {self.merge} are not in this checkout: check it out with its "
                      "full history (fetch-depth: 0)", self.stderr)
        self.assertNotIn("CIK-REL-011", self.stderr)
        self.assertEqual(self.gh.writes(), [])


if __name__ == "__main__":
    unittest.main()
