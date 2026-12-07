from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.config import DEFAULT_RELEASE_TYPES, ReleaseConfig, VersionFile
from ci_kit.release.errors import ReleaseError
from ci_kit.release.files import check_version_files, update_version_files
from release_test_support import GitRepo

FIXTURES = ROOT / "tests" / "fixtures"


def cfg(*entries):
    return ReleaseConfig(
        "branch", True, DEFAULT_RELEASE_TYPES,
        tuple(VersionFile(path, kind) for path, kind in entries),
        None, MappingProxyType({"contents": "read"}),
    )


class ReleaseFilesTest(unittest.TestCase):
    def fresh_repo(self) -> GitRepo:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        return GitRepo(Path(tmp))

    def write(self, files: dict[str, str]) -> Path:
        repo = self.fresh_repo()
        repo.commit("init", files=files)
        return repo.root

    def test_plain_file_is_rewritten(self):
        for before in ("0.3.0\n", "0.3.0"):
            with self.subTest(before=before):
                root = self.write({"version.txt": before})
                self.assertEqual(update_version_files(root, cfg(("version.txt", "plain")), "0.4.0"), [Path("version.txt")])
                self.assertEqual((root / "version.txt").read_text(), "0.4.0\n")

    def test_regression_guard_plain_refuses_a_file_that_is_not_one_version_line(self):
        for content in ("# Title\n\nlong text\n", "1.3.0\nextra\n", "", "v1.3.0\n", "1.3.0 1.4.0\n"):
            root = self.write({"version.txt": content})
            for function in (update_version_files, check_version_files):
                with self.subTest(content=content, function=function.__name__), \
                        self.assertRaisesRegex(ReleaseError, r"^version\.txt: .*single X\.Y\.Z line"):
                    function(root, cfg(("version.txt", "plain")), "1.4.0")
            self.assertEqual((root / "version.txt").read_text(), content)

    def test_regression_guard_plain_check_reports_exactly_what_the_update_would_change(self):
        for content in ("1.4.0\n", "1.4.0", "1.4.0\r\n", "1.3.0\n", "1.3.0"):
            with self.subTest(content=content):
                root = self.write({"version.txt": content})
                problems = check_version_files(root, cfg(("version.txt", "plain")), "1.4.0")
                changed = update_version_files(root, cfg(("version.txt", "plain")), "1.4.0")
                self.assertEqual(bool(problems), bool(changed))
                self.assertEqual(check_version_files(root, cfg(("version.txt", "plain")), "1.4.0"), [])

    def test_inline_marker_replaces_the_first_semver(self):
        root = self.write({"a.md": "a 1.2.3 b 2.3.4 # x-release-please-version\n", "b.md": "v1.2.3-rc.1+b7 x-release-please-version"})
        update_version_files(root, cfg(("a.md", "annotated"), ("b.md", "annotated")), "1.4.0")
        self.assertEqual((root / "a.md").read_text(), "a 1.4.0 b 2.3.4 # x-release-please-version\n")
        self.assertEqual((root / "b.md").read_text(), "v1.4.0 x-release-please-version")

    def test_block_markers(self):
        before = "<!-- x-release-please-start-version -->\nlib:1.2.3\nnone\nend 1.2.3 <!-- x-release-please-end -->\nafter 1.2.3\n"
        after = "<!-- x-release-please-start-version -->\nlib:1.4.0\nnone\nend 1.4.0 <!-- x-release-please-end -->\nafter 1.2.3\n"
        root = self.write({"README.md": before})
        update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")
        self.assertEqual((root / "README.md").read_text(), after)

    def test_unterminated_block_runs_to_the_end(self):
        root = self.write({"README.md": "x-release-please-start-version\na 1.2.3\nb 1.2.3\n"})
        update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")
        self.assertEqual((root / "README.md").read_text(), "x-release-please-start-version\na 1.4.0\nb 1.4.0\n")

    def test_crlf_is_preserved(self):
        repo = self.fresh_repo()
        (repo.root / "README.md").write_bytes(b"v 1.2.3 x-release-please-version\r\n")
        repo.commit("init")
        update_version_files(repo.root, cfg(("README.md", "annotated")), "1.4.0")
        self.assertEqual((repo.root / "README.md").read_bytes(), b"v 1.4.0 x-release-please-version\r\n")

    def test_globs(self):
        marked = "v 1.2.3 x-release-please-version\n"
        files = {p: marked for p in ("README.md", "common-utils/core/README.md", "common-utils/jackson/json/README.md", "docs/README.md", "docs/a/b.md")}
        for pattern, expected in (
            ("common-utils/**/README.md", [Path("common-utils/core/README.md"), Path("common-utils/jackson/json/README.md")]),
            ("**/README.md", [Path("README.md"), Path("common-utils/core/README.md"), Path("common-utils/jackson/json/README.md"), Path("docs/README.md")]),
            ("docs/*.md", [Path("docs/README.md")]),
            ("docs/**", [Path("docs/README.md"), Path("docs/a/b.md")]),
            ("**", [Path(p) for p in sorted(files)]),
        ):
            with self.subTest(pattern=pattern):
                root = self.write(files)
                self.assertEqual(update_version_files(root, cfg((pattern, "annotated")), "1.4.0"), expected)

    def test_untracked_files_are_ignored_and_symlinks_refused(self):
        repo = self.fresh_repo()
        repo.commit("init", files={"docs/README.md": "v 1.2.3 x-release-please-version\n"})
        root = repo.root
        (root / "docs/extra.md").write_text("v 1.2.3 x-release-please-version\n")
        self.assertEqual(update_version_files(root, cfg(("docs/*.md", "annotated")), "1.4.0"), [Path("docs/README.md")])
        self.assertEqual((root / "docs/extra.md").read_text(), "v 1.2.3 x-release-please-version\n")
        (root / "link.md").symlink_to(root / "docs/README.md")
        repo.commit("link")
        with self.assertRaisesRegex(ReleaseError, "link.md"):
            update_version_files(root, cfg(("link.md", "annotated")), "1.5.0")

    def test_unsupported_markers_are_refused(self):
        for line in ("v 1 x-release-please-major", "x-release-please-start-minor"):
            with self.subTest(line=line):
                root = self.write({"README.md": f"title\n{line}\n"})
                with self.assertRaisesRegex(ReleaseError, r"^README\.md:2: unsupported marker x-release-please-"):
                    update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")

    def test_patterns_that_match_nothing_or_no_marker_fail(self):
        root = self.write({"README.md": "no marker 1.2.3\n"})
        with self.assertRaisesRegex(ReleaseError, r"version file pattern docs/\*\*/\*\.md matched no tracked file"):
            update_version_files(root, cfg(("docs/**/*.md", "annotated")), "1.4.0")
        with self.assertRaisesRegex(ReleaseError, r"version file pattern README\.md has no x-release-please marker"):
            update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")

    def test_one_unmarked_match_does_not_fail_a_glob(self):
        root = self.write({"a/README.md": "v 1.2.3 x-release-please-version\n", "b/README.md": "plain 1.2.3\n"})
        self.assertEqual(update_version_files(root, cfg(("**/README.md", "annotated")), "1.4.0"), [Path("a/README.md")])
        self.assertEqual((root / "b/README.md").read_text(), "plain 1.2.3\n")

    def test_missing_plain_file_fails(self):
        root = self.write({"README.md": "x\n"})
        with self.assertRaisesRegex(ReleaseError, r"version file pattern version\.txt matched no tracked file"):
            update_version_files(root, cfg(("version.txt", "plain")), "1.4.0")

    def test_second_run_is_a_fixed_point(self):
        root = self.write({"version.txt": "0.3.0\n", "README.md": "v 0.3.0 x-release-please-version\n"})
        config = cfg(("version.txt", "plain"), ("README.md", "annotated"))
        update_version_files(root, config, "0.4.0")
        snapshot = {p: (root / p).read_bytes() for p in ("version.txt", "README.md")}
        self.assertEqual(update_version_files(root, config, "0.4.0"), [])
        self.assertEqual({p: (root / p).read_bytes() for p in snapshot}, snapshot)

    def test_check_reports_each_stale_place(self):
        root = self.write({"version.txt": "0.3.0\n", "README.md": "a\nb\nlib 0.3.0 x-release-please-version\n"})
        config = cfg(("version.txt", "plain"), ("README.md", "annotated"))
        self.assertEqual(check_version_files(root, config, "0.4.0"),
                         ["README.md:3: expected 0.4.0, found 0.3.0", "version.txt: expected 0.4.0, found 0.3.0"])
        update_version_files(root, config, "0.4.0")
        self.assertEqual(check_version_files(root, config, "0.4.0"), [])

    def test_invalid_version_is_refused(self):
        root = self.write({"version.txt": "0.3.0\n"})
        for function in (update_version_files, check_version_files):
            with self.subTest(function=function.__name__), self.assertRaisesRegex(ReleaseError, "must be X.Y.Z"):
                function(root, cfg(("version.txt", "plain")), "v0.4.0")

    def test_nothing_is_written_when_a_later_entry_fails(self):
        # Regression guard: a failing second entry used to leave the first file already rewritten.
        root = self.write({"a.txt": "0.1.0\n", "README.md": "no marker 1.2.3\n"})
        with self.assertRaisesRegex(ReleaseError, "has no x-release-please marker"):
            update_version_files(root, cfg(("a.txt", "plain"), ("README.md", "annotated")), "0.2.0")
        self.assertEqual((root / "a.txt").read_text(), "0.1.0\n")

    def test_tracked_file_missing_from_the_working_tree_is_refused(self):
        root = self.write({"version.txt": "0.3.0\n"})
        (root / "version.txt").unlink()
        for function in (update_version_files, check_version_files):
            with self.subTest(function=function.__name__), self.assertRaisesRegex(ReleaseError, "version.txt"):
                function(root, cfg(("version.txt", "plain")), "0.4.0")

    def test_release_please_goldens(self):
        for name in ("archgate-0.4.0", "q4j-0.17.0"):
            with self.subTest(name):
                golden = FIXTURES / "release-version-files" / name
                spec = json.loads((golden / "config.json").read_text())
                before = {p.relative_to(golden / "before").as_posix().removesuffix(".golden"): p.read_text() for p in (golden / "before").rglob("*.golden")}
                root = self.write(before)
                config = cfg(*((entry["path"], entry["kind"]) for entry in spec["version_files"]))
                changed = update_version_files(root, config, spec["version"])
                after = {p.relative_to(golden / "after").as_posix().removesuffix(".golden"): p.read_text() for p in (golden / "after").rglob("*.golden")}
                self.assertEqual({path: (root / path).read_text() for path in after}, after)
                self.assertEqual(changed, sorted(Path(p) for p in after if after[p] != before[p]))
                self.assertEqual(check_version_files(root, config, spec["version"]), [])


if __name__ == "__main__":
    unittest.main()
