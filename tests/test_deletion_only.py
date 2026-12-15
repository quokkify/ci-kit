from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from module_test_support import git, git_diff, mkdtemp

import deletion_only
from deletion_only import deletion_only_violations

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_copier_fleet as fleet  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "deletion_only.py"
OLD_SHA = "7c066d65" + "0" * 32
NEW_SHA = "dcd8cfa3" + "1" * 32
BUILD = ".github/workflows/build.yml"
DIGEST = "      uses: quokkify/ci-kit/{}@{} # {}\n"
ANSWERS = ".copier-answers.release.yml"


def diff_of(before: dict[str, str], after: dict[str, str]) -> str:
    repo = mkdtemp("deletion-only-")
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    for path, text in before.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", "before")
    for path in before:
        if path not in after:
            (repo / path).unlink()
    for path, text in after.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", "after")
    return git_diff(repo, "HEAD~1..HEAD")


def violations(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return deletion_only_violations(diff_of(before, after), from_ref="v4.6.1", to_ref="v5.0.0")


class DeletionOnlyTests(unittest.TestCase):
    def test_pin_changes_cancel(self) -> None:
        path = ".github/workflows/release.yml"
        line = "      uses: quokkify/ci-kit/.github/workflows/release-tag.yml@{}\n"
        self.assertEqual(
            violations({path: "jobs:\n" + line.format("v4.6.1")}, {path: "jobs:\n" + line.format("v5.0.0")}),
            [],
        )

    def test_answers_bookkeeping_is_allowed(self) -> None:
        before = "_commit: v4.6.1\nmodule: release\nrelease_flow: branch\ntoolkit_version: v4.6.1\n"
        after = "_commit: v4.6.1-3-gabc1234\nmodule: release\ntoolkit_version: v5.0.0\n"
        self.assertEqual(violations({ANSWERS: before}, {ANSWERS: after}), [])

    def test_other_removed_answer_is_a_violation(self) -> None:
        before = "_commit: v4.6.1\nmodule: release\nrelease_bump_minor_pre_major: true\ntoolkit_version: v4.6.1\n"
        after = "_commit: v4.6.1\nmodule: release\ntoolkit_version: v4.6.1\n"
        self.assertEqual(
            violations({ANSWERS: before}, {ANSWERS: after}),
            [".copier-answers.release.yml: removed release_bump_minor_pre_major: true"],
        )

    def test_helper_deletion_is_allowed_and_another_deletion_is_not(self) -> None:
        helper = ".github/scripts/enrich_release_notes.py"
        self.assertEqual(violations({helper: "print('x')\n", "keep.txt": "k\n"}, {"keep.txt": "k\n"}), [])
        declaration = ".ci/modules/release.yml"
        found = violations({declaration: "schema_version: 1\n", "keep.txt": "k\n"}, {"keep.txt": "k\n"})
        self.assertEqual(len(found), 1)
        self.assertIn(declaration, found[0])

    def test_added_file_is_a_violation(self) -> None:
        reject = ".github/scripts/enrich_release_notes.py.rej"
        found = violations({"keep.txt": "k\n"}, {"keep.txt": "k\n", reject: "@@ local\n"})
        self.assertEqual(len(found), 1)
        self.assertIn(reject, found[0])

    def test_removal_only_files(self) -> None:
        docs = "docs/ci-kit.md"
        self.assertEqual(violations({docs: "# ci-kit\n\nold paragraph\n"}, {docs: "# ci-kit\n"}), [])
        self.assertEqual(
            violations({docs: "# ci-kit\n"}, {docs: "# ci-kit\nnew line\n"}),
            ["docs/ci-kit.md: added new line"],
        )
        workflow = ".github/workflows/release.yml"
        found = violations({workflow: "name: Release\non: push\n"}, {workflow: "name: Release\n"})
        self.assertEqual(found, [".github/workflows/release.yml: removed on: push"])

    def test_line_ending_change_is_a_violation(self) -> None:
        path = ".github/workflows/ci.yml"
        found = violations({path: "a\nb\n"}, {path: "a\r\nb\r\n"})
        self.assertIn(".github/workflows/ci.yml: added a\\x0d", found)
        self.assertIn(".github/workflows/ci.yml: removed a", found)

    def test_form_feed_cannot_hide_an_added_line(self) -> None:
        path = ".github/workflows/ci.yml"
        found = violations({path: "keep\n"}, {path: "keep\x0cinjected: true\n"})
        self.assertEqual(
            found,
            [".github/workflows/ci.yml: removed keep", ".github/workflows/ci.yml: added keep\\x0cinjected: true"],
        )

    def test_final_newline_change_is_a_violation(self) -> None:
        path = ".github/workflows/ci.yml"
        lost = violations({path: "a\nb\n"}, {path: "a\nb"})
        self.assertIn(".github/workflows/ci.yml: added b [no newline at end of file]", lost)
        gained = violations({path: "a\nb"}, {path: "a\nb\n"})
        self.assertIn(".github/workflows/ci.yml: removed b [no newline at end of file]", gained)
        docs = "docs/ci-kit.md"
        self.assertEqual(
            violations({docs: "a\nb\nc\n"}, {docs: "a\nb"}),
            ["docs/ci-kit.md: added b [no newline at end of file]"],
        )

    def test_reordered_lines_are_a_violation(self) -> None:
        path = ".github/workflows/ci.yml"
        before = "steps:\n  - run: a\n  - run: b\n"
        after = "steps:\n  - run: b\n  - run: a\n"
        self.assertNotEqual(violations({path: before}, {path: after}), [])
        docs = "docs/ci-kit.md"
        found = violations({docs: "one\ntwo\nthree\n"}, {docs: "two\none\n"})
        self.assertEqual(found, ["docs/ci-kit.md: added one"])

    def test_pins_swapped_between_lines_are_a_violation(self) -> None:
        path = ".github/workflows/release.yml"
        before = "      uses: o/x.yml@v4.6.1\n      uses: o/y.yml@v4.6.1\n"
        after = "      uses: o/y.yml@v5.0.0\n      uses: o/x.yml@v5.0.0\n"
        self.assertNotEqual(violations({path: before}, {path: after}), [])

    def test_a_longer_tag_is_not_a_pin(self) -> None:
        path = ".github/workflows/release.yml"
        self.assertEqual(
            violations({path: "x@v4.6.10\n"}, {path: "x@v5.0.00\n"}),
            [".github/workflows/release.yml: removed x@v4.6.10", ".github/workflows/release.yml: added x@v5.0.00"],
        )
        self.assertEqual(violations({path: "Pinned to v4.6.1.\n"}, {path: "Pinned to v5.0.0.\n"}), [])

    def test_empty_or_headerless_input_is_a_violation(self) -> None:
        self.assertEqual(
            deletion_only_violations("", from_ref="v4.6.1", to_ref="v5.0.0"),
            ["empty diff: the update changed nothing"],
        )
        self.assertEqual(
            deletion_only_violations("not a diff\n+added\n", from_ref="v4.6.1", to_ref="v5.0.0"),
            ["no diff: line 1 is not part of a git diff, nothing was compared"],
        )

    def test_only_the_branch_flow_answer_may_be_removed(self) -> None:
        before = "_commit: v4.6.1\nmodule: release\nrelease_flow: release-please\ntoolkit_version: v4.6.1\n"
        after = "_commit: v5.0.0\nmodule: release\ntoolkit_version: v5.0.0\n"
        self.assertEqual(
            violations({ANSWERS: before}, {ANSWERS: after}),
            [".copier-answers.release.yml: removed release_flow: release-please"],
        )

    def test_quoted_paths_are_read(self) -> None:
        name = "docs/\u00fc ber.md"
        diff = diff_of({name: "a\n", "keep.txt": "k\n"}, {"keep.txt": "k\n"})
        self.assertIn('"a/docs/\\303\\274 ber.md"', diff)
        self.assertEqual(
            deletion_only_violations(diff, from_ref="v4.6.1", to_ref="v5.0.0"),
            ["docs/\u00fc ber.md: deleted file"],
        )

    def test_unreadable_header_is_one_error_line(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--from", "v4.6.1", "--to", "v5.0.0"],
            input='diff --git "a/unterminated b/x\n', capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
        self.assertIn("cannot read the path", result.stdout)

    def test_fleet_like_update_with_several_hunks_passes(self) -> None:
        filler = "".join(f"      # line {index}\n" for index in range(12))
        workflow = ".github/workflows/release.yml"
        pin = "      uses: quokkify/ci-kit/.github/workflows/{}.yml@{}\n"
        before_workflow = "jobs:\n" + pin.format("release-tag", "v4.6.1") + filler + pin.format("release-pr", "v4.6.1")
        after_workflow = "jobs:\n" + pin.format("release-tag", "v5.0.0") + filler + pin.format("release-pr", "v5.0.0")
        update = ".github/workflows/copier-update.yml"
        before_update = "steps:\n" + filler + "  # refresh\n  - run: helper\n  - run: more\n" + filler + "  - run: end\n"
        after_update = "steps:\n" + filler + filler + "  - run: end\n"
        docs = "docs/ci-kit.md"
        before_docs = "# ci-kit\n\nThis chapter applies when\nthe flow is branch.\n\n" + filler + "tail\n"
        after_docs = "# ci-kit\n\n" + filler + "tail\n"
        before_answers = (
            "_commit: v4.6.1\n_src_path: gh:quokkify/ci-kit\nmodule: release\n"
            "release_flow: branch\nrelease_types: []\ntoolkit_version: v4.6.1\n"
        )
        after_answers = (
            "_commit: v5.0.0\n_src_path: gh:quokkify/ci-kit\nmodule: release\n"
            "release_types: []\ntoolkit_version: v5.0.0\n"
        )
        before = {
            workflow: before_workflow, update: before_update, docs: before_docs, ANSWERS: before_answers,
            ".github/scripts/enrich_release_notes.py": "print('x')\n",
        }
        after = {workflow: after_workflow, update: after_update, docs: after_docs, ANSWERS: after_answers}
        diff = diff_of(before, after)
        self.assertGreaterEqual(diff.count("\n@@ "), 4)
        self.assertEqual(deletion_only_violations(diff, from_ref="v4.6.1", to_ref="v5.0.0"), [])

    def digest_violations(self, before: str, after: str, **options: str) -> list[str]:
        diff = diff_of({BUILD: "jobs:\n" + before}, {BUILD: "jobs:\n" + after})
        return deletion_only_violations(diff, from_ref="v4.6.1", to_ref="v5.0.0", **options)

    def test_fleet_digest_pin_bump_passes(self) -> None:
        before = DIGEST.format("actions/setup-java-gradle", OLD_SHA, "v4.6.1") + DIGEST.format(
            ".github/workflows/python-ci.yml", OLD_SHA, "v4.6.1")
        fleet_bumped = fleet.TOOLKIT_DIGEST_REFERENCE.sub(rf"\g<1>{NEW_SHA}\g<2>v5.0.0", before)
        self.assertNotEqual(fleet_bumped, before)
        self.assertEqual(self.digest_violations(before, fleet_bumped), [])
        self.assertEqual(self.digest_violations(before, fleet_bumped, to_sha=NEW_SHA), [])

    def test_digest_pin_to_another_commit_is_a_violation_with_to_sha(self) -> None:
        before = DIGEST.format("actions/setup-java-gradle", OLD_SHA, "v4.6.1")
        after = DIGEST.format("actions/setup-java-gradle", "2" * 40, "v5.0.0")
        self.assertEqual(self.digest_violations(before, after), [])
        found = self.digest_violations(before, after, to_sha=NEW_SHA)
        self.assertEqual(found, [f"{BUILD}: digest pin {'2' * 40} is not {NEW_SHA} (v5.0.0)"])
        unmoved = DIGEST.format("actions/setup-java-gradle", OLD_SHA, "v5.0.0")
        self.assertEqual(self.digest_violations(before, unmoved, to_sha=NEW_SHA),
                         [f"{BUILD}: digest pin {OLD_SHA} is not {NEW_SHA} (v5.0.0)"])

    def test_digest_pins_that_are_not_the_release_bump_are_violations(self) -> None:
        before = DIGEST.format("actions/setup-java-gradle", OLD_SHA, "v4.6.1")
        cases = {
            "another version": DIGEST.format("actions/setup-java-gradle", NEW_SHA, "v5.0.1"),
            "sha without its tag": DIGEST.format("actions/setup-java-gradle", NEW_SHA, "v4.6.1"),
            "another repository": DIGEST.format("actions/setup-java-gradle", NEW_SHA, "v5.0.0").replace(
                "quokkify/ci-kit/", "quokkify/evil/"),
            "another path": DIGEST.format("actions/setup-node", NEW_SHA, "v5.0.0"),
            "outside workflows and actions": DIGEST.format("scripts/x.yml", NEW_SHA, "v5.0.0"),
        }
        for name, after in cases.items():
            with self.subTest(name):
                self.assertNotEqual(self.digest_violations(before, after), [], after)
        other = DIGEST.format("actions/setup-java-gradle", OLD_SHA, "v4.6.0")
        self.assertNotEqual(
            self.digest_violations(other, DIGEST.format("actions/setup-java-gradle", NEW_SHA, "v5.0.0")), [])

    def test_digest_grammar_matches_the_fleet(self) -> None:
        # Regression guard: the checker mirrors the fleet's pin grammar; the two must not drift apart.
        self.assertEqual(deletion_only.TOOLKIT_REFERENCE_PREFIX, fleet.TOOLKIT_REFERENCE_PREFIX)

    def test_cli_checks_to_sha(self) -> None:
        before = DIGEST.format("actions/setup-java-gradle", OLD_SHA, "v4.6.1")
        diff = diff_of({BUILD: before}, {BUILD: DIGEST.format("actions/setup-java-gradle", NEW_SHA, "v5.0.0")})
        command = [sys.executable, str(SCRIPT), "--from", "v4.6.1", "--to", "v5.0.0"]
        result = subprocess.run([*command, "--to-sha", NEW_SHA], input=diff, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        result = subprocess.run([*command, "--to-sha", "3" * 40], input=diff, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("is not " + "3" * 40, result.stdout)
        result = subprocess.run([*command, "--to-sha", "v5.0.0"], input=diff, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)

    def test_cli_exit_codes(self) -> None:
        clean = diff_of({"docs/ci-kit.md": "a\nb\n"}, {"docs/ci-kit.md": "a\n"})
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--from", "v4.6.1", "--to", "v5.0.0"],
            input=clean, capture_output=True, text=True,
        )
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        violating = diff_of({"docs/ci-kit.md": "a\n"}, {"docs/ci-kit.md": "a\nb\n"})
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--from", "v4.6.1", "--to", "v5.0.0"],
            input=violating, capture_output=True, text=True,
        )
        self.assertEqual((result.returncode, result.stdout), (1, "docs/ci-kit.md: added b\n"))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--from", "v4.6.1", "--to", "v5.0.0"],
            input="", capture_output=True, text=True,
        )
        self.assertEqual((result.returncode, result.stdout), (1, "empty diff: the update changed nothing\n"))
        crlf = diff_of({".github/workflows/ci.yml": "a\n"}, {".github/workflows/ci.yml": "a\r\n"})
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--from", "v4.6.1", "--to", "v5.0.0"],
            input=crlf.encode(), capture_output=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout)


if __name__ == "__main__":
    unittest.main()
