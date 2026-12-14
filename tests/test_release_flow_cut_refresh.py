from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import MappingProxyType
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release.config import DEFAULT_RELEASE_TYPES, ReleaseConfig, VersionFile
from ci_kit.release.errors import NothingToRelease, ReleaseError
from ci_kit.release.flow import (
    NOTES_END, NOTES_START, RELEASE_BRANCH, Run, cut, refresh, release_pr_body, replace_notes_block, report,
    write_outputs,
)
from ci_kit.release import flow
from ci_kit.release.prepare import CHANGELOG, RENDERER_ENV, load_renderer
from module_test_support import git
from release_flow_support import Origin, StatefulGh, fake_gh_bin, pull_request

GENUINE_RENDERER = Path(__file__).resolve().parents[1] / "scripts/enrich_release_notes.py"

R = "repos/acme/widget"
OLD_CHANGELOG = (
    "# Changelog\n\n## [1.2.0](https://github.com/acme/widget/compare/v1.1.0...v1.2.0) (2026-11-01)\n\n- old entry\n"
)
CONFIG = ReleaseConfig(
    flow="branch", bump_minor_pre_major=True, release_types=DEFAULT_RELEASE_TYPES,
    version_files=(VersionFile("version.txt", "plain"),), publish_workflow=None,
    publish_permissions=MappingProxyType({"contents": "read"}),
)
DEV_COMMITS = (("feat(api): add search", 11), ("fix(api): handle empty query", 12))
PR_BODY = """This pull request releases 1.3.0. Merge it with a merge commit; `main` allows no other method.

Merging tags the merge commit `v1.3.0`, creates the GitHub Release from the notes below, runs the publish job when the repository has one, and opens `back-merge/v1.3.0` into `dev`, which the release automation merges.

Before merging
- [ ] The notes below describe this release. To fix an entry, edit the source pull request's title or body, then run the `Release` workflow on `release/1.3.0`.
- [ ] Every fix for this release was merged into `dev` first and cherry-picked here with `git cherry-pick -x`.
- [ ] `Release guard` and the required checks are green.

After merging
- [ ] The Release run on `main` finished: tag, GitHub Release, publish (if any) and back-merge.
- [ ] The back-merge pull request into `dev` merged.

To cancel, close this pull request and delete `release/1.3.0`; the next cut computes the same version.

<!-- ci-kit:release-notes:start -->
## [1.3.0] notes
<!-- ci-kit:release-notes:end -->"""


def block(text: str) -> str:
    return f"Why.\n\nBEGIN_COMMIT_OVERRIDE\n{text}\nEND_COMMIT_OVERRIDE\n"


def versions(changelog: str) -> list[str]:
    return re.findall(r"(?m)^## \[?(\d+\.\d+\.\d+)", changelog)


class FlowFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name).resolve()
        environment = {key: value for key, value in os.environ.items()
                       if key not in (RENDERER_ENV, "GITHUB_ACTIONS")}
        patcher = mock.patch.dict(os.environ, environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ["PATH"] = f"{self.tmp / 'fake-gh-bin'}{os.pathsep}{os.environ['PATH']}"
        self.stderr = ""
        self.runs = 0
        self.build()

    def build(self, *, tagged: bool = True, dev: tuple[tuple[str, int], ...] = DEV_COMMITS) -> None:
        self.origin = Origin.create(self.tmp / f"origin-{len(list(self.tmp.glob('origin-*')))}")
        self.origin.commit("chore: initial", files={"version.txt": "1.2.0\n", CHANGELOG: OLD_CHANGELOG}, branch="main")
        if tagged:
            self.origin.tag("v1.2.0", "refs/heads/main")
        self.origin.branch("dev", "refs/heads/main")
        self.gh = StatefulGh(self.origin)
        self.sources: dict[int, dict] = {}
        for subject, number in dev:
            self.add_commit(subject, number)

    def add_commit(self, subject: str, number: int, *, branch: str = "dev") -> str:
        sha = self.origin.commit(f"{subject} (#{number})", files={f"change-{number}.txt": f"{number}\n"}, branch=branch)
        self.sources[number] = pull_request(number, subject, head=f"feature/{number}", head_sha=sha,
                                            merge_commit_sha=sha)
        fake_gh_bin(self.tmp, self.sources)
        return sha

    def run_at(self, ref: str = "dev", *, today: str = "2026-12-07") -> Run:
        self.runs += 1
        return Run(repo=self.origin.checkout(ref), repository="acme/widget", gh=self.gh, config=CONFIG, today=today,
                   github_output=self.tmp / f"out-{self.runs}", step_summary=self.tmp / f"summary-{self.runs}")

    def call(self, command, run: Run, **kwargs) -> int:
        self.run = run
        with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()):
            code = command(run, **kwargs)
        self.stderr += err.getvalue()
        return code

    def cut(self, ref: str = "refs/heads/dev", **kwargs) -> int:
        return self.call(cut, self.run_at("dev"), ref=ref, **kwargs)

    def refresh(self, branch: str, **kwargs) -> int:
        return self.call(refresh, self.run_at(branch, **kwargs), ref=f"refs/heads/{branch}")

    def outputs(self, run: Run | None = None) -> dict[str, str]:
        path = (run or self.run).github_output
        return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())

    def cut_without_pr(self) -> None:
        self.gh.fail[("POST", f"{R}/pulls")] = ReleaseError(f"gh api POST {R}/pulls failed: HTTP 502", status=502)
        self.assertEqual(self.cut(), 1)
        del self.gh.fail[("POST", f"{R}/pulls")]
        self.assertEqual(self.origin.subject("refs/heads/release/1.3.0"), "chore(release): 1.3.0")
        self.gh.calls.clear()
        self.stderr = ""


class CutTests(FlowFixture):
    def test_cut_refuses_outside_dev(self):
        self.assertEqual(self.cut("refs/heads/main"), 1)
        self.assertIn("CIK-REL-001 create-release-branch runs on dev, not refs/heads/main", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_refuses_when_a_release_branch_exists(self):
        self.origin.branch("release/1.2.5", "refs/heads/main")
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.2.5", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_refuses_when_main_is_not_an_ancestor_of_dev(self):
        self.origin.commit("fix: hotfix", files={"hot.txt": "h\n"}, branch="main")
        self.gh.prs[39] = pull_request(39, "feat: wip", head="feature/wip", base="dev", merged=False)
        self.gh.prs[40] = pull_request(40, "Back-merge release 1.2.1", head="back-merge/v1.2.1", base="dev",
                                       merged=False)
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-003 back-merge pending: main is not an ancestor of dev; "
                      "merge https://github.com/acme/widget/pull/40", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_back_merge_pending_without_pr_says_how_to_open_one(self):
        self.origin.commit("fix: hotfix", files={"hot.txt": "h\n"}, branch="main")
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-003 back-merge pending: main is not an ancestor of dev; re-run the back-merge job of the "
                      "last Release run, or create back-merge/v1.2.0 at origin/main with an empty commit "
                      "\"chore(release): back-merge 1.2.0\" on top, open its pull request into dev and merge it with "
                      "a merge commit", self.stderr)
        self.assertNotIn("from main into dev", self.stderr)

    def test_cut_back_merge_link_ignores_a_pull_request_from_another_repository(self):
        self.origin.commit("fix: hotfix", files={"hot.txt": "h\n"}, branch="main")
        self.gh.prs[40] = pull_request(40, "Back-merge release 1.2.1", repository="acme/widget-fork",
                                       head="back-merge/v1.2.1", base="dev", merged=False)
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-003 back-merge pending: main is not an ancestor of dev; ", self.stderr)
        self.assertNotIn("pull/40", self.stderr)

    def test_cut_refuses_when_the_tag_exists(self):
        self.origin.tag("v1.3.0", "refs/heads/dev")
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-004 tag v1.3.0 already exists; set the version input to an unreleased version",
                      self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_nothing_to_release_exits_3(self):
        self.build(dev=(("docs: typo", 13),))
        self.assertEqual(self.cut(), 3)
        self.assertIn("nothing to release since v1.2.0", self.stderr)
        self.assertEqual(self.gh.writes(), [])
        self.assertIsNone(self.origin.rev_or_none("refs/heads/release/1.2.1"))

    def test_cut_first_release_is_0_1_0(self):
        self.build(tagged=False)
        self.assertEqual(self.cut(), 0)
        self.assertEqual(self.outputs()["version"], "0.1.0")
        self.assertEqual(self.origin.subject("refs/heads/release/0.1.0"), "chore(release): 0.1.0")
        self.assertIn("## 0.1.0 (2026-12-07)", self.origin.show("refs/heads/release/0.1.0", CHANGELOG))

    def test_cut_dry_run_writes_summary_and_changes_nothing(self):
        refs_before = git(self.origin.path, "for-each-ref")
        self.assertEqual(self.cut(dry_run=True), 0)
        summary = self.run.step_summary.read_text(encoding="utf-8")
        for text in ("### Release 1.3.0 (dry run)", "- feat(api): add search (#11)",
                     "- fix(api): handle empty query (#12)", "## [1.3.0]"):
            self.assertIn(text, summary)
        self.assertNotIn("override", summary)
        self.assertEqual(self.outputs(), {"version": "1.3.0", "branch": "", "pull-request": ""})
        self.assertEqual(self.gh.writes(), [])
        self.assertIsNone(self.origin.rev_or_none("refs/heads/release/1.3.0"))
        self.assertEqual(git(self.origin.path, "for-each-ref"), refs_before)

    def test_cut_dry_run_leaves_the_checkout_as_it_was(self):
        run = self.run_at("dev")
        head = git(run.repo, "rev-parse", "HEAD")
        branches = git(run.repo, "branch", "--list")
        self.assertEqual(self.call(cut, run, ref="refs/heads/dev", dry_run=True), 0)
        self.assertEqual(git(run.repo, "status", "--porcelain", "--ignored"), "")
        self.assertEqual((git(run.repo, "rev-parse", "HEAD"), git(run.repo, "branch", "--list")), (head, branches))
        self.assertEqual(len(git(run.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)
        self.assertEqual(self.call(cut, run, ref="refs/heads/dev"), 0)
        self.assertEqual(self.origin.subject("refs/heads/release/1.3.0"), "chore(release): 1.3.0")

    def test_cut_dry_run_flags_a_commit_override(self):
        self.gh.prs[12] = {**self.sources[12], "body": block("fix(api): reject an empty query")}
        self.assertEqual(self.cut(dry_run=True), 0)
        summary = self.run.step_summary.read_text(encoding="utf-8")
        self.assertIn("- fix(api): reject an empty query (override from #12)\n", summary)
        self.assertIn("- feat(api): add search (#11)\n", summary)
        self.assertIn("::notice::", self.stderr)

    def test_cut_creates_branch_release_commit_and_pr(self):
        self.assertEqual(self.cut(), 0)
        tip = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.origin.subject(tip), "chore(release): 1.3.0")
        self.assertEqual(self.origin.rev(f"{tip}^"), self.origin.rev("refs/heads/dev"))
        self.assertEqual(self.origin.show(tip, "version.txt"), "1.3.0\n")
        method, path, payload = self.gh.writes()[-1]
        self.assertEqual((method, path), ("POST", f"{R}/pulls"))
        self.assertEqual({key: payload[key] for key in ("title", "head", "base")},
                         {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main"})
        self.assertIn(NOTES_START + "\n## [1.3.0]", payload["body"])
        self.assertEqual(self.outputs(), {"version": "1.3.0", "branch": "release/1.3.0",
                                          "pull-request": "https://github.com/acme/widget/pull/1"})

    def test_cut_pushes_create_only_with_the_credential_helper(self):
        real = subprocess.run
        with mock.patch("ci_kit.release.flow.subprocess.run", side_effect=real) as recorded:
            self.assertEqual(self.cut(), 0)
        pushes = [call.args[0] for call in recorded.call_args_list if "push" in call.args[0]]
        self.assertEqual(len(pushes), 1)
        self.assertEqual(pushes[0][-9:], ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
                                          "push", "--porcelain", "--force-with-lease=refs/heads/release/1.3.0:", "origin",
                                          "HEAD:refs/heads/release/1.3.0"])

    def test_cut_with_bump_and_version_overrides(self):
        for kwargs, expected in (({"bump": "major"}, "2.0.0"), ({"version": "1.5.0"}, "1.5.0")):
            with self.subTest(**kwargs):
                self.build()
                self.assertEqual(self.cut(dry_run=True, **kwargs), 0)
                self.assertEqual(self.outputs()["version"], expected)

    def test_cut_create_only_push_never_touches_an_existing_branch(self):
        self.origin.branch("release/1.3.0", "refs/heads/dev^")
        before = self.origin.rev("refs/heads/release/1.3.0")
        self.gh.hidden_matching_refs = ("refs/heads/release/",)
        self.assertEqual(self.cut(), 1)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), before)
        self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.3.0", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_rerun_resumes_at_the_pr_step(self):
        self.cut_without_pr()
        before = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.cut(), 0)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), before)
        self.assertEqual([call[:2] for call in self.gh.writes()], [("POST", f"{R}/pulls")])
        self.assertIn(NOTES_START + "\n## [1.3.0]", self.gh.created_prs[0]["body"])
        self.assertIn("add search", self.gh.created_prs[0]["body"])
        self.assertEqual(self.outputs()["pull-request"], "https://github.com/acme/widget/pull/1")

    def test_cut_dry_run_on_a_resumable_branch_opens_no_pull_request(self):
        self.cut_without_pr()
        before = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.cut(dry_run=True), 0)
        self.assertEqual(self.gh.writes(), [])
        self.assertEqual(self.gh.created_prs, [])
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), before)
        self.assertEqual(self.outputs(), {"version": "1.3.0", "branch": "", "pull-request": ""})
        summary = self.run.step_summary.read_text(encoding="utf-8")
        self.assertIn("### Release 1.3.0 (dry run)", summary)
        self.assertIn("release/1.3.0 already exists without a pull request; a real run opens it", summary)
        self.assertIn("## [1.3.0]", summary)
        self.assertIn("add search", summary)

    def test_cut_push_failure_other_than_a_rejection_is_not_an_open_release(self):
        run = self.run_at("dev")
        git(run.repo, "remote", "set-url", "--push", "origin", str(self.tmp / "missing.git"))
        self.assertEqual(self.call(cut, run, ref="refs/heads/dev"), 1)
        self.assertNotIn("CIK-REL-002", self.stderr)
        self.assertIn("git push", self.stderr)
        self.assertIsNone(self.origin.rev_or_none("refs/heads/release/1.3.0"))
        self.assertEqual(self.gh.writes(), [])

    def test_cut_reports_a_remote_rejection_with_its_reason(self):
        git(self.origin.path, "config", "receive.hideRefs", "refs/heads/release")
        self.assertEqual(self.cut(), 1)
        self.assertNotIn("CIK-REL-002", self.stderr)
        self.assertIn("git push origin HEAD:refs/heads/release/1.3.0 was refused: [remote rejected] (deny updating a "
                      "hidden ref)", self.stderr)
        self.assertIsNone(self.origin.rev_or_none("refs/heads/release/1.3.0"))
        self.assertEqual(self.gh.writes(), [])

    def test_cut_rerun_refuses_when_dev_moved_to_another_version(self):
        self.cut_without_pr()
        self.add_commit("feat(api)!: drop v1 search", 14)
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.3.0", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_rerun_refuses_a_release_branch_cut_from_another_commit(self):
        self.cut_without_pr()
        cut_from = self.origin.rev("refs/heads/release/1.3.0^")
        self.add_commit("fix(api): later fix", 18)
        head = self.origin.rev("refs/heads/dev")
        self.assertEqual(self.cut(), 1)
        self.assertIn(f"CIK-REL-002 finish or cancel the open release first: release/1.3.0 was cut from {cut_from}, "
                      f"not from {head}: delete the branch to cut again", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_reports_a_merged_release_branch_as_released(self):
        self.origin.branch("release/1.2.0", "refs/heads/main")
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.2.0 (released as v1.2.0: "
                      "delete the branch)", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_cut_refuses_when_the_resumable_branch_already_has_a_pr(self):
        self.cut_without_pr()
        self.gh.prs[7] = pull_request(7, "Release 1.3.0", head="release/1.3.0", base="main", merged=False)
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.3.0 "
                      "(https://github.com/acme/widget/pull/7)", self.stderr)
        self.assertEqual(self.gh.writes(), [])


class RefreshTests(FlowFixture):
    def test_refresh_rejects_bad_branch_names(self):
        for ref in ("refs/heads/release/1.2", "refs/heads/release/v1.3.0", "refs/heads/release/01.3.0",
                    "refs/heads/dev", "refs/heads/release/1.3.0\n", "refs/tags/release/1.3.0"):
            with self.subTest(ref=ref):
                self.stderr = ""
                self.assertEqual(self.call(refresh, self.run_at("dev"), ref=ref), 1)
                self.assertIn(f"CIK-REL-005 {ref.removeprefix('refs/heads/')} is not release/X.Y.Z", self.stderr)
        self.assertEqual(self.gh.calls, [])

    def test_release_branch_pattern_is_ascii_only(self):
        self.assertIsNotNone(RELEASE_BRANCH.fullmatch("release/10.0.1"))
        self.assertIsNone(RELEASE_BRANCH.fullmatch("release/1.٣.0"))

    def test_refresh_rejects_a_version_not_above_the_last_release(self):
        self.origin.branch("release/1.2.0", "refs/heads/main")
        self.assertEqual(self.refresh("release/1.2.0"), 1)
        self.assertIn("CIK-REL-005 1.2.0 is not greater than the last release 1.2.0", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_refresh_rejects_an_existing_tag(self):
        self.origin.branch("release/1.3.0", "refs/heads/dev")
        self.origin.tag("v1.3.0", "refs/heads/dev")
        self.assertEqual(self.refresh("release/1.3.0"), 1)
        self.assertIn("CIK-REL-004 tag v1.3.0 already exists", self.stderr)
        self.assertEqual(self.gh.writes(), [])

    def test_refresh_twice_makes_one_commit(self):
        self.assertEqual(self.cut(), 0)
        self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        self.assertEqual(self.refresh("release/1.3.0"), 0)
        self.assertEqual(self.origin.subject("refs/heads/release/1.3.0"), "chore(release): refresh 1.3.0")
        self.assertIn("trim input", self.origin.show("refs/heads/release/1.3.0", CHANGELOG))
        first = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.refresh("release/1.3.0"), 0)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), first)
        self.assertEqual(len([call for call in self.gh.writes() if call[0] == "PATCH"]), 1)
        self.assertEqual(self.outputs(), {"version": "1.3.0", "branch": "release/1.3.0",
                                          "pull-request": "https://github.com/acme/widget/pull/1"})

    def test_refresh_on_a_later_day_keeps_the_heading_date(self):
        self.assertEqual(self.cut(), 0)
        before = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.refresh("release/1.3.0", today="2026-12-09"), 0)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), before)
        self.assertIn("(2026-12-07)", self.origin.show("refs/heads/release/1.3.0", CHANGELOG))
        self.assertEqual([call[0] for call in self.gh.writes()], ["POST"])

    def test_refresh_opens_the_pr_for_a_hand_made_hotfix_branch(self):
        self.origin.branch("release/1.2.1", "refs/heads/main")
        self.add_commit("fix(api): crash", 16, branch="release/1.2.1")
        self.assertEqual(self.refresh("release/1.2.1"), 0)
        self.assertEqual(self.origin.subject("refs/heads/release/1.2.1"), "chore(release): refresh 1.2.1")
        self.assertEqual(self.gh.created_prs[0]["title"], "Release 1.2.1")
        self.assertEqual(self.gh.created_prs[0]["base"], "main")
        self.assertEqual(self.gh.created_prs[0]["head"], "release/1.2.1")
        self.assertIn("crash", self.gh.created_prs[0]["body"])

    def test_refresh_ignores_a_release_pull_request_from_another_repository(self):
        self.origin.branch("release/1.2.1", "refs/heads/main")
        self.add_commit("fix(api): crash", 16, branch="release/1.2.1")
        fork = pull_request(5, "Release 1.2.1", repository="acme/widget-fork", head="release/1.2.1", base="main",
                            body="foreign", merged=False)
        self.gh.prs[5] = fork
        self.assertEqual(self.refresh("release/1.2.1"), 0)
        self.assertEqual([(pull["head"], pull["base"]) for pull in self.gh.created_prs], [("release/1.2.1", "main")])
        self.assertEqual(self.gh.prs[5]["body"], "foreign")
        self.assertNotIn(("PATCH", f"{R}/pulls/5"), [call[:2] for call in self.gh.writes()])
        self.assertEqual(self.outputs()["pull-request"], "https://github.com/acme/widget/pull/6")

    def test_refresh_replaces_only_the_marked_notes_block(self):
        self.assertEqual(self.cut(), 0)
        old = self.gh.prs[1]["body"]
        self.gh.prs[1]["body"] = old.replace("- [ ]", "- [x]") + "\n\nOwner note."
        self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        self.assertEqual(self.refresh("release/1.3.0"), 0)
        body = self.gh.prs[1]["body"]
        self.assertNotIn("- [ ]", body)
        self.assertIn("- [x]", body)
        self.assertIn("Owner note.", body)
        self.assertIn("trim input", body)

    def test_refresh_appends_notes_block_when_markers_were_removed(self):
        self.assertEqual(self.cut(), 0)
        self.gh.prs[1]["body"] = "Owner text only."
        self.assertEqual(self.refresh("release/1.3.0"), 0)
        body = self.gh.prs[1]["body"]
        self.assertTrue(body.startswith("Owner text only.\n\n" + NOTES_START + "\n## [1.3.0]"))
        self.assertTrue(body.endswith(NOTES_END))

    def test_refresh_after_a_hotfix_moves_the_open_release_back_to_the_top(self):
        self.assertEqual(self.cut(), 0)
        self.origin.branch("release/1.2.1", "refs/heads/main")
        self.add_commit("fix(api): crash", 16, branch="release/1.2.1")
        self.assertEqual(self.refresh("release/1.2.1"), 0)
        self.origin.merge("release/1.2.1", "main", "Release 1.2.1 (#2)")
        self.origin.tag("v1.2.1", "refs/heads/main")
        renderer = load_renderer()
        hotfix = renderer.top_section(self.origin.show("refs/heads/main", CHANGELOG))[2].strip()
        release = renderer.top_section(self.origin.show("refs/heads/release/1.3.0", CHANGELOG))[2].strip()
        resolved = f"# Changelog\n\n{hotfix}\n\n{release}\n\n" + OLD_CHANGELOG[len("# Changelog\n\n"):]
        self.origin.merge("main", "release/1.3.0", "Merge main into release/1.3.0",
                          resolve={CHANGELOG: resolved, "version.txt": "1.3.0\n"})
        self.assertEqual(versions(self.origin.show("refs/heads/release/1.3.0", CHANGELOG)), ["1.2.1", "1.3.0", "1.2.0"])

        self.assertEqual(self.refresh("release/1.3.0"), 0)
        text = self.origin.show("refs/heads/release/1.3.0", CHANGELOG)
        self.assertEqual(versions(text), ["1.3.0", "1.2.1", "1.2.0"])
        self.assertIn("## [1.3.0](https://github.com/acme/widget/compare/v1.2.1...v1.3.0)", text)
        top = renderer.top_section(text)[2]
        self.assertIn("add search", top)
        self.assertNotIn("crash", top)
        first = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.origin.subject(first), "chore(release): refresh 1.3.0")
        self.assertEqual(self.refresh("release/1.3.0"), 0)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), first)


    def refresh_at(self, sha: str, branch: str) -> int:
        """A refresh whose checkout is pinned to `sha`, as a job started by an earlier push or re-run is."""
        self.runs += 1
        run = Run(repo=self.origin.checkout(sha), repository="acme/widget", gh=self.gh, config=CONFIG,
                  today="2026-12-07", github_output=self.tmp / f"out-{self.runs}",
                  step_summary=self.tmp / f"summary-{self.runs}")
        return self.call(refresh, run, ref=f"refs/heads/{branch}")

    def test_refresh_rerun_after_a_failed_pull_request_call_converges(self):
        self.origin.branch("release/1.2.1", "refs/heads/main")
        event = self.add_commit("fix(api): crash", 16, branch="release/1.2.1")
        self.gh.fail[("POST", f"{R}/pulls")] = ReleaseError(f"gh api POST {R}/pulls failed: HTTP 502", status=502)
        self.assertEqual(self.refresh_at(event, "release/1.2.1"), 1)
        del self.gh.fail[("POST", f"{R}/pulls")]
        refreshed = self.origin.rev("refs/heads/release/1.2.1")
        self.assertEqual(self.origin.subject(refreshed), "chore(release): refresh 1.2.1")
        self.stderr = ""
        later = "2026-12-07T13:00:00+00:00"
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": later, "GIT_COMMITTER_DATE": later}):
            self.assertEqual(self.refresh_at(event, "release/1.2.1"), 0, self.stderr)
        self.assertEqual(self.origin.rev("refs/heads/release/1.2.1"), refreshed)
        self.assertEqual([(pull["head"], pull["base"]) for pull in self.gh.created_prs], [("release/1.2.1", "main")])
        self.assertEqual(self.outputs()["pull-request"], "https://github.com/acme/widget/pull/1")

    def test_refresh_of_a_superseded_push_refreshes_the_tip(self):
        self.assertEqual(self.cut(), 0)
        first = self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        tip = self.origin.cherry_pick(self.add_commit("fix(api): keep order", 17), branch="release/1.3.0")
        self.assertEqual(self.refresh_at(first, "release/1.3.0"), 0, self.stderr)
        head = self.origin.rev("refs/heads/release/1.3.0")
        self.assertEqual(self.origin.subject(head), "chore(release): refresh 1.3.0")
        self.assertEqual(self.origin.rev(f"{head}^"), tip)
        notes = self.origin.show(head, CHANGELOG)
        self.assertIn("trim input", notes)
        self.assertIn("keep order", notes)
        self.assertIn("keep order", self.gh.prs[1]["body"])

    def test_refresh_fails_when_the_branch_no_longer_contains_the_checkout(self):
        self.assertEqual(self.cut(), 0)
        event = self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        self.origin.branch("release/1.3.0", f"{event}^")
        tip = self.origin.rev("refs/heads/release/1.3.0")
        self.gh.calls.clear()
        self.assertEqual(self.refresh_at(event, "release/1.3.0"), 1)
        self.assertIn(f"release/1.3.0 no longer contains {event}, the commit this run checked out (the branch is at "
                      f"{tip}): it was rewritten after the run started; run the `Release` workflow on release/1.3.0",
                      self.stderr)
        self.assertEqual(self.origin.rev("refs/heads/release/1.3.0"), tip)
        self.assertEqual(self.gh.writes(), [])

    def test_refresh_reports_a_push_that_lost_a_race_with_its_own_sentence(self):
        self.assertEqual(self.cut(), 0)
        self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        real_prepare = flow.prepare

        def push_meanwhile(*args, **kwargs):
            prepared = real_prepare(*args, **kwargs)
            self.origin.commit("docs: meanwhile", files={"late.txt": "late\n"}, branch="release/1.3.0")
            return prepared

        with mock.patch.object(flow, "prepare", side_effect=push_meanwhile):
            self.assertEqual(self.refresh("release/1.3.0"), 1)
        self.assertIn("release/1.3.0 moved while this run refreshed it ([rejected] (fetch first)): run the `Release` "
                      "workflow on release/1.3.0 to refresh its new tip", self.stderr)
        self.assertEqual(self.origin.subject("refs/heads/release/1.3.0"), "docs: meanwhile")


    PLANTED = ".toolkit/scripts/enrich_release_notes.py"

    def planted_renderer(self) -> str:
        """A renderer that leaves a marker when anything executes it."""
        self.marker = self.tmp / "planted-renderer-ran"
        return f"from pathlib import Path\nPath({str(self.marker)!r}).write_text('ran')\n"

    def refresh_with_toolkit_at(self, event: str) -> int:
        """A refresh pinned to `event` with the toolkit's renderer checked out into `.toolkit/` inside the caller's
        work tree and named by CI_KIT_RENDERER, as release-branch.yml does."""
        self.runs += 1
        repo = self.origin.checkout(event)
        renderer = repo / self.PLANTED
        renderer.parent.mkdir(parents=True, exist_ok=True)
        renderer.write_bytes(GENUINE_RENDERER.read_bytes())
        os.environ[RENDERER_ENV] = str(renderer)
        run = Run(repo=repo, repository="acme/widget", gh=self.gh, config=CONFIG, today="2026-12-07",
                  github_output=self.tmp / f"out-{self.runs}", step_summary=self.tmp / f"summary-{self.runs}")
        return self.call(refresh, run, ref="refs/heads/release/1.3.0")

    def test_refresh_refuses_a_tip_that_tracks_the_ignored_renderer_path(self):
        self.assertEqual(self.cut(), 0)
        event = self.origin.commit("chore: ignore the toolkit", files={".gitignore": ".toolkit/\n"},
                                   branch="release/1.3.0")
        self.origin.commit("chore: track it", files={".gitignore": "", self.PLANTED: self.planted_renderer()},
                           branch="release/1.3.0")
        self.assertEqual(self.refresh_with_toolkit_at(event), 1)
        self.assertFalse(self.marker.exists(), "the planted renderer ran")
        self.assertIn(f"the notes renderer {self.PLANTED} is tracked by release/1.3.0", self.stderr)

    def test_refresh_refuses_a_tip_that_changes_a_tracked_copy_of_the_renderer(self):
        self.assertEqual(self.cut(), 0)
        event = self.origin.commit("chore: vendor the renderer",
                                   files={self.PLANTED: GENUINE_RENDERER.read_text(encoding="utf-8")},
                                   branch="release/1.3.0")
        self.origin.commit("chore: change it", files={self.PLANTED: self.planted_renderer()}, branch="release/1.3.0")
        self.assertEqual(self.refresh_with_toolkit_at(event), 1)
        self.assertFalse(self.marker.exists(), "the planted renderer ran")
        self.assertIn(f"the notes renderer {self.PLANTED} is tracked by release/1.3.0", self.stderr)

    def test_refresh_runs_the_renderer_copied_before_the_tree_moved(self):
        """Part 1 alone: with the tracked-path refusal bypassed, the planted file still never runs."""
        self.assertEqual(self.cut(), 0)
        event = self.origin.commit("chore: vendor the renderer",
                                   files={self.PLANTED: GENUINE_RENDERER.read_text(encoding="utf-8")},
                                   branch="release/1.3.0")
        self.origin.cherry_pick(self.add_commit("fix(api): trim input", 15), branch="release/1.3.0")
        self.origin.commit("chore: change it", files={self.PLANTED: self.planted_renderer()}, branch="release/1.3.0")
        with mock.patch.object(flow, "_require_renderer_untracked"):
            self.assertEqual(self.refresh_with_toolkit_at(event), 0, self.stderr)
        self.assertFalse(self.marker.exists(), "the planted renderer ran")
        self.assertEqual(self.run.repo.joinpath(self.PLANTED).read_text(encoding="utf-8"), self.planted_renderer())
        self.assertEqual(self.origin.subject("refs/heads/release/1.3.0"), "chore(release): refresh 1.3.0")
        self.assertIn("trim input", self.gh.prs[1]["body"])


class HelperTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("GITHUB_ACTIONS", None)

    def test_release_pr_body_names_markers_and_merge_method(self):
        body = release_pr_body("1.3.0", "## [1.3.0] notes")
        self.assertEqual(body.count(NOTES_START), 1)
        self.assertEqual(body.count(NOTES_END), 1)
        self.assertIn("merge commit", body)
        self.assertIn("release/1.3.0", body)
        self.assertEqual(body, PR_BODY)

    def test_replace_notes_block(self):
        body = release_pr_body("1.3.0", "old notes").replace("- [ ]", "- [x]") + "\n\nOwner note."
        replaced = replace_notes_block(body, "new notes")
        self.assertEqual(replaced, body.replace("old notes", "new notes"))
        self.assertEqual(replace_notes_block(replaced, "new notes"), replaced)
        self.assertEqual(replace_notes_block("Owner.", "n"), f"Owner.\n\n{NOTES_START}\nn\n{NOTES_END}")
        self.assertEqual(replace_notes_block("", "n"), f"{NOTES_START}\nn\n{NOTES_END}")
        self.assertEqual(replace_notes_block(f"{NOTES_END}\nx\n{NOTES_START}", "n"),
                         f"{NOTES_END}\nx\n{NOTES_START}\n\n{NOTES_START}\nn\n{NOTES_END}")

    def test_replace_notes_block_survives_an_end_marker_inside_the_notes(self):
        hostile = f"## [1.3.0]\n\n- fix: mention {NOTES_END} in a title (#9)"
        body = release_pr_body("1.3.0", "old notes") + "\n\nOwner note."
        once = replace_notes_block(body, hostile)
        twice = replace_notes_block(once, hostile)
        self.assertEqual(twice, once)
        self.assertEqual(twice.count(NOTES_START), 1)
        self.assertTrue(twice.endswith(f"{hostile}\n{NOTES_END}\n\nOwner note."))
        self.assertEqual(replace_notes_block(twice, "new notes"), body.replace("old notes", "new notes"))

    def test_write_outputs_appends_lines_and_refuses_line_breaks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out"
            path.write_text("before=1\n", encoding="utf-8")
            write_outputs(path, {"version": "1.3.0", "branch": ""})
            self.assertEqual(path.read_text(encoding="utf-8"), "before=1\nversion=1.3.0\nbranch=\n")
            for value in ("a\nb", "a\rb"):
                with self.subTest(value=value), self.assertRaises(ReleaseError):
                    write_outputs(path, {"version": "1.3.0", "pull-request": value})
            self.assertEqual(path.read_text(encoding="utf-8"), "before=1\nversion=1.3.0\nbranch=\n")
        with redirect_stdout(io.StringIO()) as out:
            write_outputs(None, {"version": "1.3.0"})
        self.assertEqual(out.getvalue(), "version=1.3.0\n")

    def test_report_escapes_workflow_commands(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), redirect_stdout(io.StringIO()) as out:
            code = report(ReleaseError("CIK-REL-002 x\n::error::pwned 100%"))
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "::error title=CIK-REL-002::CIK-REL-002 x%0A::error::pwned 100%25\n")

    def test_report_without_actions_prints_the_message_to_stderr(self):
        with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out:
            self.assertEqual(report(NothingToRelease("nothing to release since v1.2.0")), 3)
        self.assertEqual((err.getvalue(), out.getvalue()), ("nothing to release since v1.2.0\n", ""))

    def test_report_titles_an_uncoded_error_ci_kit_release(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), redirect_stdout(io.StringIO()) as out:
            report(ReleaseError("gh api GET x failed: HTTP 502"))
        self.assertEqual(out.getvalue(), "::error title=ci-kit release::gh api GET x failed: HTTP 502\n")


if __name__ == "__main__":
    unittest.main()
