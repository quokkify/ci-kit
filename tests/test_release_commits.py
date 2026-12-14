from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.commits import (Commit, apply_override, commit_override, is_generated, last_tag, parse_commit,
                                    previous_tag, release_range, to_render_json)
from ci_kit.release.errors import ReleaseError
from release_test_support import FakeGh, GitRepo

S = "a" * 40


def pulls(*numbers: int) -> list[tuple[str, str, None]]:
    return [("GET", f"repos/acme/widget/pulls/{number}", None) for number in numbers]


def merged_pull(number: int, merge_commit_sha: str, body: str | None) -> dict:
    return {"number": number, "merged_at": "2026-11-11T11:02:24Z", "merge_commit_sha": merge_commit_sha, "body": body}


def block(text: str) -> str:
    return f"Why this PR.\n\nBEGIN_COMMIT_OVERRIDE\n{text}\nEND_COMMIT_OVERRIDE\n"


def notice(sha: str, number: int) -> str:
    return f"::notice::commit {sha[:12]} is released as the commit override in the body of pull request #{number}\n"


def range_and_stderr(repo: Path, last: str, head: str, gh: FakeGh) -> tuple[list[Commit], str]:
    with contextlib.redirect_stderr(io.StringIO()) as err:
        commits = release_range(repo, last, head, gh)
    return commits, err.getvalue()


class ParseCommitTest(unittest.TestCase):
    def test_conventional_subject_with_scope_bang_and_pr(self):
        self.assertEqual(parse_commit(S, "feat(api)!: drop v1 (#12)", ""),
                         Commit(S, "feat(api)!: drop v1 (#12)", "", "feat", "api", True, (), 12, None))

    def test_breaking_footers_and_release_as(self):
        c = parse_commit(S, "fix: x (#3)", "BREAKING CHANGE: the API\nmoved\n\nRelease-As: 2.0.0")
        self.assertEqual((c.breaking, c.breaking_notes, c.release_as), (True, ("the API moved",), "2.0.0"))
        self.assertTrue(parse_commit(S, "fix: x", "BREAKING-CHANGE: y").breaking)
        self.assertEqual(parse_commit(S, "fix: x", "release-as: 1.2.3").release_as, "1.2.3")

    def test_a_breaking_note_ends_at_the_next_footer_line(self):
        c = parse_commit(S, "fix: x", "BREAKING CHANGE: a\nBREAKING CHANGE: b\nRelease-As: 2.0.0")
        self.assertEqual((c.breaking_notes, c.release_as), (("a", "b"), "2.0.0"))

    def test_crlf_body_joins_the_continuation_and_stops_at_the_blank_line(self):
        c = parse_commit(S, "fix: x", "BREAKING CHANGE: a\r\nmore\r\n\r\nrelease-as: 1.0.0")
        self.assertEqual((c.breaking_notes, c.release_as), (("a more",), "1.0.0"))

    def test_types_and_scopes(self):
        for subject, expected in (("deps(github-actions): update x (#7)", ("deps", "github-actions", 7)),
                                  ("chore(deps): y", ("chore", "deps", None)), ("Feat: a", ("Feat", None, None))):
            c = parse_commit(S, subject, "")
            self.assertEqual((c.type, c.scope, c.pr), expected, subject)

    def test_non_conventional_subjects(self):
        merge = parse_commit(S, "Merge branch 'x'", "BREAKING CHANGE: ignored")
        self.assertEqual((merge.type, merge.scope, merge.pr, merge.breaking, merge.breaking_notes),
                         (None, None, None, False, ()))
        revert = parse_commit(S, 'Revert "feat: x" (#9)', "")
        self.assertEqual((revert.type, revert.pr), (None, 9))
        self.assertIsNone(parse_commit(S, "fix: see (#12) later", "").pr)

    def test_bang_without_footer_has_no_notes(self):
        c = parse_commit(S, "feat!: x", "")
        self.assertEqual((c.breaking, c.breaking_notes), (True, ()))

    def test_empty_scope_is_kept_as_matched(self):
        self.assertEqual(parse_commit(S, "feat(): x", "").scope, "")

    def test_last_release_as_wins(self):
        c = parse_commit(S, "fix: x", "Release-As: 1.0.0\nrelease-as: 3.0.0")
        self.assertEqual(c.release_as, "3.0.0")


class IsGeneratedTest(unittest.TestCase):
    def test_generated_subjects(self):
        for subject in ("chore(release): 1.4.0", "chore(release): refresh 1.4.0",
                        "chore(release): back-merge 1.2.3", "chore(main): release 4.4.0 (#619)",
                        "chore: release 0.2.0", "chore(main): release ci-kit 4.4.0"):
            self.assertTrue(is_generated(subject), subject)
        for subject in ("chore(release): back-merge 1.2", "chore(release): back-merge", "chore(deps): release-please action", "feat: release notes v2 (#1)",
                        "chore(main): release notes"):
            self.assertFalse(is_generated(subject), subject)

    def test_merged_release_and_back_merge_pull_requests_are_generated(self):
        for subject in ("Release 1.3.0 (#41)", "Back-merge release 1.3.0 (#42)"):
            self.assertTrue(is_generated(subject), subject)
        for subject in ("Release 1.3.0", "Release notes for 1.3.0 (#41)", "Back-merge release 1.3 (#42)"):
            self.assertFalse(is_generated(subject), subject)

    def test_regression_guard_a_human_chore_release_subject_is_not_generated(self):
        for subject in ("chore(release): bump the release tooling (#7)", "chore(release): 1.3.0 tidy",
                        "chore(release): refresh notes", "chore(release): refresh 1.3"):
            self.assertFalse(is_generated(subject), subject)

    def test_regression_guard_a_human_chore_release_commit_stays_in_the_range(self):
        repo = GitRepo(Path(self.enterContext(tempfile.TemporaryDirectory())))
        repo.commit("feat: init"); repo.tag("v1.0.0")
        repo.commit("chore(release): bump the release tooling (#7)"); repo.commit("chore(release): 1.1.0")
        repo.set_origin_main()
        self.assertEqual([c.subject for c in release_range(repo.root, "v1.0.0", "HEAD", FakeGh(missing_pulls=True))],
                         ["chore(release): bump the release tooling (#7)"])


class RenderJsonTest(unittest.TestCase):
    def test_render_json_shape(self):
        self.assertEqual(to_render_json([parse_commit(S, "feat(api)!: drop v1 (#12)", "BREAKING CHANGE: gone")]),
            [{"sha": S, "subject": "feat(api)!: drop v1 (#12)", "type": "feat", "scope": "api",
              "breaking": True, "breaking_notes": ["gone"], "pr": 12}])


class ReleaseRangeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = GitRepo(Path(tmp.name))

    def test_last_tag_follows_the_first_parent_and_the_strict_pattern(self):
        self.repo.commit("feat: a"); self.repo.tag("v0.1.0")
        self.repo.commit("fix: b"); self.repo.tag("v0.2.0")
        self.repo.switch("side", start="main"); self.repo.commit("fix: side"); self.repo.tag("v1.1.1")
        self.repo.switch("main"); self.repo.merge("side", "Merge side")
        self.repo.tag("assets-v0.3.0"); self.repo.tag("v0.3.0-rc.1"); self.repo.set_origin_main()
        self.assertEqual(last_tag(self.repo.root), "v0.2.0")

    def test_last_tag_none_without_tags(self):
        self.repo.commit("feat: a"); self.repo.set_origin_main()
        self.assertIsNone(last_tag(self.repo.root))

    def test_regression_guard_a_tag_with_non_ascii_digits_is_not_a_release_tag(self):
        self.repo.commit("feat: a"); self.repo.tag("v1.0.0")
        self.repo.commit("fix: b"); self.repo.tag("v1.\u0661.0"); self.repo.set_origin_main()
        self.assertEqual(last_tag(self.repo.root), "v1.0.0")

    def test_two_strict_tags_on_one_commit_pick_the_highest(self):
        self.repo.commit("feat: a"); self.repo.tag("v0.2.0"); self.repo.tag("v0.10.0"); self.repo.set_origin_main()
        self.assertEqual(last_tag(self.repo.root), "v0.10.0")

    def test_previous_tag_of_a_release_merge_walks_the_first_parent(self):
        self.repo.commit("feat: a (#1)"); self.repo.tag("v1.4.0")
        self.repo.switch("release/1.5.0", start="main"); self.repo.commit("feat: b (#2)"); self.repo.commit("chore(release): 1.5.0")
        self.repo.switch("main"); self.repo.merge("release/1.5.0", "Release 1.5.0 (#3)"); self.repo.tag("v1.5.0")
        self.assertEqual(previous_tag(self.repo.root, "v1.5.0"), "v1.4.0")
        self.assertIsNone(previous_tag(self.repo.root, "v1.4.0"))

    def test_range_drops_generated_commits_and_is_newest_first(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        self.repo.commit("fix: a (#2)"); self.repo.commit("chore(release): 0.2.0"); self.repo.commit("feat: b (#3)")
        self.repo.set_origin_main()
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v0.1.0", "HEAD", gh)],
                         ["feat: b (#3)", "fix: a (#2)"])
        self.assertEqual(gh.calls, pulls(3, 2))

    def test_back_merge_is_dropped(self):
        self.repo.commit("feat: init"); self.repo.tag("v1.0.0")
        self.repo.switch("dev", start="main"); self.repo.commit("feat: d (#5)")
        self.repo.switch("main"); self.repo.commit("fix: hotfix (#6)"); self.repo.tag("v1.0.1"); self.repo.set_origin_main()
        self.repo.switch("dev"); self.repo.merge("main", "Back-merge release 1.0.1 (#7)"); self.repo.commit("feat: e (#8)")
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", gh)],
                         ["feat: e (#8)", "feat: d (#5)"])
        self.assertEqual(gh.calls, pulls(8, 5))

    def test_merge_committed_pr_is_one_entry_under_its_title(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0"); self.repo.set_origin_main()
        self.repo.switch("feature", start="main"); self.repo.commit("wip one"); self.repo.commit("wip two")
        self.repo.switch("main"); merge = self.repo.merge("feature", "Merge pull request #21 from acme/feature")
        gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"):
            [{"number": 20, "title": "docs: other", "merge_commit_sha": "f" * 40},
             {"number": 21, "title": "feat(ui): add dark mode", "merge_commit_sha": merge}]})
        commits = release_range(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([(c.subject, c.type, c.pr, c.body) for c in commits],
                         [("feat(ui): add dark mode (#21)", "feat", 21, "")])

    def test_merge_committed_pr_already_on_origin_main_is_kept(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        self.repo.switch("feature", start="main"); self.repo.commit("wip one"); self.repo.commit("wip two")
        self.repo.switch("main"); merge = self.repo.merge("feature", "Merge pull request #21 from acme/feature")
        self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"):
            [{"number": 21, "title": "feat(ui): add dark mode", "merge_commit_sha": merge}]})
        commits = release_range(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([(c.subject, c.type, c.pr, c.body) for c in commits],
                         [("feat(ui): add dark mode (#21)", "feat", 21, "")])

    def test_back_merge_whose_branch_carries_a_conflict_resolution_merge_is_dropped(self):
        self.repo.commit("feat: init"); self.repo.tag("v1.0.0")
        self.repo.switch("dev", start="main"); self.repo.commit("feat: d (#5)")
        self.repo.switch("main"); self.repo.commit("fix: hotfix (#6)"); self.repo.tag("v1.0.1"); self.repo.set_origin_main()
        self.repo.switch("back-merge/v1.0.1", start="main"); self.repo.merge("dev", "Merge dev into back-merge")
        self.repo.switch("dev"); self.repo.merge("back-merge/v1.0.1", "Back-merge release 1.0.1 (#7)")
        self.repo.commit("feat: e (#8)")
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", gh)],
                         ["feat: e (#8)", "feat: d (#5)"])
        self.assertEqual(gh.calls, pulls(8, 5))

    def back_merge_history(self, *, resolve: bool = False, extra: str | None = None, subject: str) -> str:
        """`dev` after a back-merge whose branch starts with the marker commit the engine makes."""
        self.repo.commit("feat: init"); self.repo.tag("v1.0.0")
        self.repo.switch("dev", start="main"); self.repo.commit("feat: d (#5)")
        self.repo.switch("main"); self.repo.commit("fix: hotfix (#6)"); self.repo.tag("v1.0.1"); self.repo.set_origin_main()
        self.repo.switch("back-merge/v1.0.1", start="main"); self.repo.commit("chore(release): back-merge 1.0.1")
        if resolve:
            self.repo.merge("dev", "Merge dev into back-merge")
        if extra:
            self.repo.commit(extra)
        self.repo.switch("dev")
        merge = self.repo.merge("back-merge/v1.0.1", subject)
        self.repo.commit("feat: e (#8)")
        return merge

    def assert_marker_back_merge_dropped(self, subject: str) -> None:
        self.back_merge_history(subject=subject)
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", gh)],
                         ["feat: e (#8)", "feat: d (#5)"])
        self.assertEqual(gh.calls, pulls(8, 5))

    def test_back_merge_that_carries_only_the_marker_is_dropped_without_a_lookup(self):
        """Regression guard: the marker is a new non-merge commit, so the structure rule stopped seeing a back-merge."""
        self.assert_marker_back_merge_dropped("Back-merge release 1.0.1 (#7)")

    def test_marker_back_merge_merged_by_a_merge_pull_request_subject_is_dropped(self):
        self.assert_marker_back_merge_dropped("Merge pull request #7 from acme/back-merge/v1.0.1")

    def test_marker_back_merge_merged_by_hand_is_dropped(self):
        self.assert_marker_back_merge_dropped("Merge branch 'back-merge/v1.0.1' into dev")

    def test_back_merge_with_the_marker_and_a_resolution_merge_is_dropped(self):
        self.back_merge_history(resolve=True, subject="Back-merge release 1.0.1 (#7)")
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", gh)],
                         ["feat: e (#8)", "feat: d (#5)"])
        self.assertEqual(gh.calls, pulls(8, 5))

    def test_back_merge_branch_with_a_human_commit_is_not_a_back_merge(self):
        merge = self.back_merge_history(extra="fix: resolve by hand", subject="Merge pull request #7 from acme/x")
        gh = FakeGh(missing_pulls=True, responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"): []})
        commits = release_range(self.repo.root, "v1.0.1", "dev", gh)
        self.assertIn("Merge pull request #7 from acme/x", [c.subject for c in commits])
        self.assertIn(("GET", f"repos/acme/widget/commits/{merge}/pulls", None), gh.calls)

    def test_merge_without_a_pull_request_falls_back_to_its_subject(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0"); self.repo.set_origin_main()
        self.repo.switch("x", start="main"); self.repo.commit("wip")
        self.repo.switch("main"); merge = self.repo.merge("x", "Merge branch 'x'")
        gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"): []})
        with contextlib.redirect_stderr(io.StringIO()) as err:
            commits = release_range(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([(c.subject, c.type) for c in commits], [("Merge branch 'x'", None)])
        self.assertIn("::warning::", err.getvalue())

    def build_cherry_pick_history(self, fix_subject: str) -> None:
        self.repo.commit("feat: init"); self.repo.tag("v1.4.0")
        self.repo.switch("dev", start="main"); self.repo.commit("feat: a (#10)")
        self.repo.switch("release/1.5.0", start="dev")
        self.repo.switch("dev"); fix = self.repo.commit(fix_subject)
        self.repo.switch("release/1.5.0"); self.repo.cherry_pick(fix); self.repo.commit("chore(release): 1.5.0")
        self.repo.switch("main"); self.repo.merge("release/1.5.0", "Release 1.5.0 (#44)")
        self.repo.tag("v1.5.0"); self.repo.set_origin_main()
        self.repo.switch("dev"); self.repo.merge("main", "Back-merge release 1.5.0 (#45)"); self.repo.commit("feat: b (#43)")

    def test_cherry_pick_is_not_released_twice(self):
        self.build_cherry_pick_history("fix: x (#42)")
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.5.0", "dev", gh)],
                         ["feat: b (#43)"])
        self.assertEqual(gh.calls, pulls(43, 42))

    def test_cherry_pick_without_pr_number_is_caught_by_its_trailer(self):
        self.build_cherry_pick_history("fix: x")
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.5.0", "dev", gh)],
                         ["feat: b (#43)"])
        self.assertEqual(gh.calls, pulls(43))

    def release_hotfix(self, version: str, subject: str) -> str:
        self.repo.switch(f"release/{version}", start="main"); fix = self.repo.commit(subject)
        self.repo.commit(f"chore(release): refresh {version}")
        self.repo.switch("main"); self.repo.merge(f"release/{version}", f"Release {version}")
        self.repo.tag(f"v{version}"); self.repo.set_origin_main()
        return fix

    def test_regression_guard_a_cherry_pick_stays_released_after_a_hotfix_release(self):
        self.build_cherry_pick_history("feat: late feature (#42)")
        self.release_hotfix("1.5.1", "fix: hot (#46)")
        self.repo.switch("dev"); self.repo.merge("main", "Back-merge release 1.5.1 (#48)"); self.repo.commit("docs: d (#49)")
        commits = release_range(self.repo.root, "v1.5.1", "dev", FakeGh(missing_pulls=True))
        self.assertEqual([c.subject for c in commits], ["docs: d (#49)", "feat: b (#43)"])

    def test_regression_guard_a_hotfix_picked_back_to_dev_is_not_released_again(self):
        self.build_cherry_pick_history("fix: x (#42)")
        hot = self.release_hotfix("1.5.1", "fix: hot")
        self.repo.switch("dev"); self.repo.cherry_pick(hot)
        self.release_hotfix("1.5.2", "fix: other hot (#51)")
        self.repo.switch("dev"); self.repo.commit("feat: c (#60)")
        commits = release_range(self.repo.root, "v1.5.2", "dev", FakeGh(missing_pulls=True))
        self.assertEqual([c.subject for c in commits], ["feat: c (#60)", "feat: b (#43)"])

    def test_regression_guard_a_record_separator_in_a_body_is_read_as_text(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        self.repo.commit("fix: x (#2)", body="line one\x1e\nline two"); self.repo.commit("feat: y (#3)")
        commits = release_range(self.repo.root, "v0.1.0", "HEAD", FakeGh(missing_pulls=True))
        self.assertEqual([(c.subject, c.body) for c in commits],
                         [("feat: y (#3)", ""), ("fix: x (#2)", "line one\x1e\nline two")])

    def test_regression_guard_a_body_that_is_not_utf8_is_decoded_with_replacement(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        tree = self.repo.git("rev-parse", "HEAD^{tree}").strip(); parent = self.repo.git("rev-parse", "HEAD").strip()
        raw = (f"tree {tree}\nparent {parent}\nauthor t <test@example.invalid> 1700000000 +0000\n"
               f"committer t <test@example.invalid> 1700000000 +0000\n\nfix: y (#3)\n\n").encode() + b"caf\xe9 \xff\n"
        sha = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], input=raw, cwd=self.repo.root,
                             capture_output=True, check=True).stdout.decode().strip()
        self.repo.git("update-ref", "refs/heads/main", sha)
        commits = release_range(self.repo.root, "v0.1.0", "main", FakeGh(missing_pulls=True))
        self.assertEqual([(c.subject, c.body) for c in commits], [("fix: y (#3)", "caf\ufffd \ufffd")])

    def test_regression_guard_a_missing_git_is_a_release_error(self):
        with mock.patch("ci_kit.release.commits.subprocess.run", side_effect=FileNotFoundError("git")), \
                self.assertRaisesRegex(ReleaseError, "cannot run git"):
            last_tag(self.repo.root)

    def test_regression_guard_a_malformed_merge_pull_request_answer_stops(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0"); self.repo.set_origin_main()
        self.repo.switch("x", start="main"); self.repo.commit("wip")
        self.repo.switch("main"); merge = self.repo.merge("x", "Merge x")
        for answer in (None, {"message": "x"}, ["not an object"], [{"merge_commit_sha": merge, "number": 5}],
                       [{"merge_commit_sha": merge, "title": "feat: a"}], [{"merge_commit_sha": merge, "number": "5", "title": "feat: a"}]):
            gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"): answer})
            with self.subTest(answer=answer), self.assertRaisesRegex(ReleaseError, f"merge commit {merge[:12]}"):
                release_range(self.repo.root, "v0.1.0", "HEAD", gh)

    def test_first_release_range_is_the_whole_history(self):
        self.repo.commit("feat: a (#1)"); self.repo.commit("fix: b (#2)"); self.repo.commit("docs: c (#1)")
        self.repo.set_origin_main()
        gh = FakeGh(missing_pulls=True)
        self.assertEqual([c.subject for c in release_range(self.repo.root, None, "HEAD", gh)],
                         ["docs: c (#1)", "fix: b (#2)", "feat: a (#1)"])
        self.assertEqual(gh.calls, pulls(1, 2))

    def test_override_in_the_pull_request_body_replaces_a_squash_commit(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.14.1")
        squash = self.repo.commit("test(selenide): tidy (#869)"); self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/869"):
            merged_pull(869, squash, block("feat(selenide)!: remove dropdown component layer (#869)"))})
        commits, err = range_and_stderr(self.repo.root, "v0.14.1", "HEAD", gh)
        self.assertEqual([(c.sha, c.subject, c.type, c.breaking, c.pr) for c in commits],
                         [(squash, "feat(selenide)!: remove dropdown component layer (#869)", "feat", True, 869)])
        self.assertEqual(gh.calls, pulls(869))
        self.assertEqual(err, notice(squash, 869))
        self.assertEqual(commits[0].override_pr, 869)

    def test_override_pr_names_the_pull_request_of_every_message_and_only_those(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        first = self.repo.commit("test: a (#7)"); self.repo.commit("docs: b (#8)")
        self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/7"): merged_pull(7, first, block("fix: a\n\nfeat: a2 (#70)"))},
                    missing_pulls=True)
        commits, _ = range_and_stderr(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([(c.subject, c.override_pr) for c in commits],
                         [("docs: b (#8)", None), ("fix: a", 7), ("feat: a2 (#70)", 7)])

    def test_regression_guard_every_applied_override_prints_one_notice(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        first = self.repo.commit("test: a (#7)"); self.repo.commit("docs: b (#8)"); third = self.repo.commit("test: c (#9)")
        self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/7"): merged_pull(7, first, block("fix: a\n\nfeat: a2")),
                               ("GET", "repos/acme/widget/pulls/9"): merged_pull(9, third, block("fix: c"))},
                    missing_pulls=True)
        commits, err = range_and_stderr(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([c.subject for c in commits], ["fix: c", "docs: b (#8)", "fix: a", "feat: a2"])
        self.assertEqual(err, notice(third, 9) + notice(first, 7))

    def test_regression_guard_a_prose_mention_of_the_override_token_changes_nothing(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        squash = self.repo.commit("test: tidy (#869)"); self.repo.set_origin_main()
        body = "Adds a notice when BEGIN_COMMIT_OVERRIDE is used.\nfeat!: not an override\nEND_COMMIT_OVERRIDE is the end marker."
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/869"): merged_pull(869, squash, body)})
        commits, err = range_and_stderr(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([(c.subject, c.type, c.breaking) for c in commits], [("test: tidy (#869)", "test", False)])
        self.assertEqual(err, "")

    def test_regression_guard_an_override_without_its_end_line_stops(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        squash = self.repo.commit("test: tidy (#869)"); self.repo.set_origin_main()
        for body in ("BEGIN_COMMIT_OVERRIDE\nfeat: a\n", "BEGIN_COMMIT_OVERRIDE\nfeat: a END_COMMIT_OVERRIDE\n"):
            gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/869"): merged_pull(869, squash, body)})
            with self.subTest(body=body), self.assertRaisesRegex(ReleaseError, "^pull request #869: .*END_COMMIT_OVERRIDE"):
                release_range(self.repo.root, "v0.1.0", "HEAD", gh)

    def test_regression_guard_an_abbreviated_cherry_pick_trailer_does_not_bind_an_override(self):
        self.repo.commit("feat: init"); self.repo.tag("v1.4.0")
        self.repo.switch("dev", start="main"); original = self.repo.commit("test: tidy (#42)")
        self.repo.switch("main")
        self.repo.commit("test: tidy (#42)", body=f"(cherry picked from commit {original[:12]})"); self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/42"): merged_pull(42, original, block("fix: real fix"))})
        commits, err = range_and_stderr(self.repo.root, "v1.4.0", "HEAD", gh)
        self.assertEqual([(c.subject, c.type) for c in commits], [("test: tidy (#42)", "test")])
        self.assertEqual(err, "")

    def test_a_404_pull_request_lookup_leaves_the_commit_as_it_is(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        self.repo.commit("test(selenide): tidy (#869)"); self.repo.set_origin_main()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            commits = release_range(self.repo.root, "v0.1.0", "HEAD", FakeGh(missing_pulls=True))
        self.assertEqual([(c.subject, c.type) for c in commits], [("test(selenide): tidy (#869)", "test")])
        self.assertEqual(err.getvalue(), "")

    def test_any_other_pull_request_lookup_failure_propagates(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        self.repo.commit("test(selenide): tidy (#869)"); self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/869"): ReleaseError("boom", status=500)})
        with self.assertRaises(ReleaseError) as raised:
            release_range(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual(raised.exception.status, 500)

    def range_with_pull(self, pull: object) -> list[Commit]:
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        self.squash = self.repo.commit("test(selenide): tidy (#869)"); self.repo.set_origin_main()
        return release_range(self.repo.root, "v0.1.0", "HEAD", FakeGh(responses={("GET", "repos/acme/widget/pulls/869"): pull}))

    def test_regression_guard_an_open_pull_request_does_not_override(self):
        pull = {"number": 869, "merged_at": None, "merge_commit_sha": "b" * 40, "body": block("feat!: rewrite history")}
        self.assertEqual([(c.subject, c.type) for c in self.range_with_pull(pull)], [("test(selenide): tidy (#869)", "test")])

    def test_regression_guard_a_pull_request_merged_as_another_commit_does_not_override(self):
        pull = merged_pull(869, "b" * 40, block("feat!: rewrite history"))
        self.assertEqual([(c.subject, c.type) for c in self.range_with_pull(pull)], [("test(selenide): tidy (#869)", "test")])

    def test_regression_guard_a_pull_request_without_a_body_does_not_override(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        squash = self.repo.commit("test(selenide): tidy (#869)"); self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/869"): merged_pull(869, squash, None)})
        self.assertEqual([(c.subject, c.type) for c in release_range(self.repo.root, "v0.1.0", "HEAD", gh)],
                         [("test(selenide): tidy (#869)", "test")])

    def test_regression_guard_a_nested_commit_inside_an_override_stops(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
        squash = self.repo.commit("test(selenide): tidy (#869)"); self.repo.set_origin_main()
        body = block("fix: a\nBEGIN_NESTED_COMMIT\nfeat: b\nEND_NESTED_COMMIT")
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/869"): merged_pull(869, squash, body)})
        with self.assertRaisesRegex(ReleaseError, "#869"):
            release_range(self.repo.root, "v0.1.0", "HEAD", gh)

    def test_regression_guard_a_pull_request_answer_that_is_not_an_object_stops(self):
        with self.assertRaisesRegex(ReleaseError, "#869"):
            self.range_with_pull(["not", "an", "object"])

    def test_regression_guard_a_cherry_pick_keeps_the_override_of_the_original_pull_request(self):
        self.repo.commit("feat: init"); self.repo.tag("v1.4.0")
        self.repo.switch("dev", start="main"); original = self.repo.commit("test: tidy (#42)")
        self.repo.switch("main"); picked = self.repo.cherry_pick(original); self.repo.set_origin_main()
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls/42"): merged_pull(42, original, block("fix: real fix"))})
        commits, err = range_and_stderr(self.repo.root, "v1.4.0", "HEAD", gh)
        self.assertEqual([(c.sha, c.subject, c.type, c.pr) for c in commits], [(picked, "fix: real fix", "fix", 42)])
        self.assertEqual(err, notice(picked, 42))

    def test_merge_committed_pr_reuses_its_body_for_the_override(self):
        self.repo.commit("feat: init"); self.repo.tag("v0.1.0"); self.repo.set_origin_main()
        self.repo.switch("feature", start="main"); self.repo.commit("wip one")
        self.repo.switch("main"); merge = self.repo.merge("feature", "Merge pull request #21 from acme/feature")
        gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"):
            [{**merged_pull(21, merge, block("fix(ui): contrast")), "title": "chore: tidy"}]})
        commits, err = range_and_stderr(self.repo.root, "v0.1.0", "HEAD", gh)
        self.assertEqual([(c.sha, c.subject, c.type, c.pr) for c in commits], [(merge, "fix(ui): contrast", "fix", 21)])
        self.assertEqual(err, notice(merge, 21))
        self.assertEqual(gh.calls, [("GET", f"repos/acme/widget/commits/{merge}/pulls", None)])


class CommitOverrideTest(unittest.TestCase):
    def test_no_block_or_no_body(self):
        self.assertIsNone(commit_override(None))
        self.assertIsNone(commit_override(""))
        self.assertIsNone(commit_override("feat: not in a block"))

    def test_empty_block(self):
        self.assertIsNone(commit_override("BEGIN_COMMIT_OVERRIDE\n  \nEND_COMMIT_OVERRIDE"))

    def test_text_around_the_block_is_ignored(self):
        self.assertEqual(commit_override("intro\nBEGIN_COMMIT_OVERRIDE\n feat: a \nEND_COMMIT_OVERRIDE\noutro"), "feat: a")

    def test_first_of_two_blocks_wins(self):
        body = "BEGIN_COMMIT_OVERRIDE\nfix: a\nEND_COMMIT_OVERRIDE\nBEGIN_COMMIT_OVERRIDE\nfeat: b\nEND_COMMIT_OVERRIDE"
        self.assertEqual(commit_override(body), "fix: a")

    def test_markers_count_only_alone_on_their_line(self):
        self.assertIsNone(commit_override("See BEGIN_COMMIT_OVERRIDE in the docs.\nfeat: a\nEND_COMMIT_OVERRIDE"))
        self.assertIsNone(commit_override("BEGIN_COMMIT_OVERRIDE feat: a END_COMMIT_OVERRIDE"))
        self.assertEqual(commit_override("  BEGIN_COMMIT_OVERRIDE \t\nfeat: a\n\tEND_COMMIT_OVERRIDE  \nrest"), "feat: a")

    def test_a_begin_line_without_an_end_line_is_refused(self):
        with self.assertRaisesRegex(ReleaseError, "END_COMMIT_OVERRIDE"):
            commit_override("BEGIN_COMMIT_OVERRIDE\nfeat: a\nsee END_COMMIT_OVERRIDE")

    def test_crlf(self):
        body = "x\r\nBEGIN_COMMIT_OVERRIDE\r\nfeat: a\r\n\r\nBREAKING CHANGE: b\r\nEND_COMMIT_OVERRIDE\r\n"
        self.assertEqual(commit_override(body), "feat: a\r\n\r\nBREAKING CHANGE: b")


class ApplyOverrideTest(unittest.TestCase):
    original = parse_commit(S, "test(selenide): tidy (#869)", "")

    def test_subject_replaced_sha_and_pr_kept(self):
        [commit] = apply_override(self.original, "feat(selenide)!: remove dropdown layer")
        self.assertEqual((commit.sha, commit.subject, commit.type, commit.scope, commit.breaking, commit.pr),
                         (S, "feat(selenide)!: remove dropdown layer", "feat", "selenide", True, 869))

    def test_pr_number_from_the_override_wins(self):
        [commit] = apply_override(self.original, "fix: a (#12)")
        self.assertEqual((commit.type, commit.pr), ("fix", 12))

    def test_breaking_via_footer(self):
        [commit] = apply_override(self.original, "fix: a\n\nBREAKING CHANGE: gone")
        self.assertEqual((commit.subject, commit.body, commit.breaking, commit.breaking_notes),
                         ("fix: a", "BREAKING CHANGE: gone", True, ("gone",)))

    def test_a_block_with_two_conventional_messages_gives_two_commits(self):
        commits = apply_override(self.original, "fix: a\n\nfeat(x): b\n\nBREAKING CHANGE: c")
        self.assertEqual([(c.sha, c.subject, c.type, c.breaking, c.pr) for c in commits],
                         [(S, "fix: a", "fix", False, 869), (S, "feat(x): b", "feat", True, 869)])

    def test_a_blank_line_before_a_non_conventional_line_stays_in_the_body(self):
        [commit] = apply_override(self.original, "fix: a\n\nmore words\n\ndeps: b")
        self.assertEqual((commit.subject, commit.body), ("fix: a", "more words\n\ndeps: b"))

    def test_crlf_override(self):
        [commit] = apply_override(self.original, "feat: a\r\n\r\nBREAKING CHANGE: b")
        self.assertEqual((commit.subject, commit.breaking_notes), ("feat: a", ("b",)))


if __name__ == "__main__":
    unittest.main()
