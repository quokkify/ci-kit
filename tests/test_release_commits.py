from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.commits import Commit, is_generated, last_tag, parse_commit, previous_tag, release_range, to_render_json
from release_test_support import FakeGh, GitRepo

S = "a" * 40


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
        for subject in ("chore(release): 1.4.0", "chore(release): refresh 1.4.0", "chore(main): release 4.4.0 (#619)",
                        "chore: release 0.2.0", "chore(main): release ci-kit 4.4.0"):
            self.assertTrue(is_generated(subject), subject)
        for subject in ("chore(deps): release-please action", "feat: release notes v2 (#1)",
                        "chore(main): release notes"):
            self.assertFalse(is_generated(subject), subject)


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
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v0.1.0", "HEAD", FakeGh())],
                         ["feat: b (#3)", "fix: a (#2)"])

    def test_back_merge_is_dropped(self):
        self.repo.commit("feat: init"); self.repo.tag("v1.0.0")
        self.repo.switch("dev", start="main"); self.repo.commit("feat: d (#5)")
        self.repo.switch("main"); self.repo.commit("fix: hotfix (#6)"); self.repo.tag("v1.0.1"); self.repo.set_origin_main()
        self.repo.switch("dev"); self.repo.merge("main", "Back-merge release 1.0.1 (#7)"); self.repo.commit("feat: e (#8)")
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", FakeGh())],
                         ["feat: e (#8)", "feat: d (#5)"])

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
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", FakeGh())],
                         ["feat: e (#8)", "feat: d (#5)"])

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
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.5.0", "dev", FakeGh())],
                         ["feat: b (#43)"])

    def test_cherry_pick_without_pr_number_is_caught_by_its_trailer(self):
        self.build_cherry_pick_history("fix: x")
        self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.5.0", "dev", FakeGh())],
                         ["feat: b (#43)"])

    def test_first_release_range_is_the_whole_history(self):
        self.repo.commit("feat: a (#1)"); self.repo.commit("fix: b (#2)"); self.repo.set_origin_main()
        self.assertEqual([c.subject for c in release_range(self.repo.root, None, "HEAD", FakeGh())],
                         ["fix: b (#2)", "feat: a (#1)"])


if __name__ == "__main__":
    unittest.main()
