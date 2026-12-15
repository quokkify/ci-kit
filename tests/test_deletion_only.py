from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from module_test_support import git, mkdtemp

from deletion_only import deletion_only_violations

SCRIPT = Path(__file__).resolve().parent / "deletion_only.py"
ANSWERS = ".copier-answers.release.yml"


def diff_of(before: dict[str, str], after: dict[str, str]) -> str:
    repo = mkdtemp("deletion-only-")
    git(repo, "init", "-q")
    for path, text in before.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "before")
    for path in before:
        if path not in after:
            (repo / path).unlink()
    for path, text in after.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "after")
    return git(repo, "diff", "HEAD~1..HEAD") + "\n"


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


if __name__ == "__main__":
    unittest.main()
