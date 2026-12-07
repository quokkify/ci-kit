from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from ci_kit.release.commits import Commit, is_generated, parse_commit, to_render_json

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


if __name__ == "__main__":
    unittest.main()
