from __future__ import annotations

import io
import os
import shutil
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

from ci_kit.release import prepare as prepare_module
from ci_kit.release.commits import release_range
from ci_kit.release.config import DEFAULT_RELEASE_TYPES, ReleaseConfig, VersionFile
from ci_kit.release.errors import ReleaseError
from ci_kit.release.files import check_version_files
from ci_kit.release.prepare import (
    CHANGELOG, RENDERER_ENV, check, load_renderer, prepare, section_at, source_commit,
)
from module_test_support import ROOT, git
from release_flow_support import Origin, StatefulGh, commit_all, fake_gh_bin, pull_request

RENDERER = ROOT / "scripts/enrich_release_notes.py"
OLD_CHANGELOG = (
    "# Changelog\n\n## [1.2.0](https://github.com/acme/widget/compare/v1.1.0...v1.2.0) (2026-11-01)\n\n- old entry\n"
)
CONFIG = ReleaseConfig(
    flow="branch", bump_minor_pre_major=True, release_types=DEFAULT_RELEASE_TYPES,
    version_files=(VersionFile("version.txt", "plain"),), publish_workflow=None,
    publish_permissions=MappingProxyType({"contents": "read"}),
)


class ReleaseFixture(unittest.TestCase):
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
        self.build()

    def build(self, *, changelog: bool = True, tagged: bool = True) -> None:
        self.origin = Origin.create(self.tmp / f"origin-{len(list(self.tmp.iterdir()))}")
        files = {"version.txt": "1.2.0\n", **({CHANGELOG: OLD_CHANGELOG} if changelog else {})}
        self.origin.commit("chore: initial", files=files, branch="main")
        if tagged:
            self.origin.tag("v1.2.0", "refs/heads/main")
        self.origin.branch("dev", "refs/heads/main")
        self.gh = StatefulGh(self.origin)
        for number, subject in ((11, "feat(api): add search"), (12, "fix(api): handle empty query")):
            sha = self.origin.commit(f"{subject} (#{number})", files={f"change-{number}.txt": f"{number}\n"})
            self.gh.prs[number] = pull_request(number, subject, head=f"feature/{number}", head_sha=sha,
                                               merge_commit_sha=sha)
        self.serve_pulls()
        self.repo = self.origin.checkout("dev")

    def serve_pulls(self, failures: dict[int, int] | None = None) -> None:
        failures = failures or {}
        served = {number: pull for number, pull in self.gh.prs.items() if number not in failures}
        self.assertEqual(fake_gh_bin(self.tmp, served, failures=failures), self.tmp / "fake-gh-bin")

    def prepare(self, version: str = "1.3.0", **kwargs):
        return prepare(self.repo, version=version, repository="acme/widget", date="2026-12-07", config=CONFIG,
                       gh=self.gh, **kwargs)

    def record_render(self) -> list[tuple[list[str], Path]]:
        recorded: list[tuple[list[str], Path]] = []
        real = prepare_module._render

        def recording(argv: list[str], cwd: Path) -> None:
            recorded.append((list(argv), cwd))
            real(argv, cwd)

        patcher = mock.patch.object(prepare_module, "_render", recording)
        patcher.start()
        self.addCleanup(patcher.stop)
        return recorded


class PrepareTests(ReleaseFixture):
    def test_prepare_writes_section_and_version_files(self):
        p = self.prepare()
        text = (self.repo / CHANGELOG).read_text()
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertTrue(p.changed)
        self.assertEqual(p.source_sha, head)
        self.assertEqual(sorted(p.paths), ["CHANGELOG.md", "version.txt"])
        self.assertIn("## [1.3.0](https://github.com/acme/widget/compare/v1.2.0...v1.3.0) (2026-12-07)", text)
        self.assertIn(f"<!-- project-toolkit:release-notes v2 source={head} -->", text)
        self.assertEqual((self.repo / "version.txt").read_text(), "1.3.0\n")
        self.assertEqual(p.notes, load_renderer().top_section(text)[2].strip())
        self.assertIn("add search", p.notes)
        self.assertIn("handle empty query", p.notes)
        self.assertIn("## [1.2.0]", text)

    def test_prepare_twice_is_a_fixed_point(self):
        self.prepare()
        commit_all(self.repo, "chore(release): 1.3.0")
        self.assertFalse(self.prepare().changed)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_prepare_creates_a_missing_changelog(self):
        self.build(changelog=False)
        self.assertFalse((self.repo / CHANGELOG).exists())
        self.prepare()
        self.assertEqual(load_renderer().top_section_info((self.repo / CHANGELOG).read_text())[0], "1.3.0")

    def test_prepare_first_release_omits_previous_tag(self):
        self.build(tagged=False)
        recorded = self.record_render()
        self.prepare("0.1.0")
        argv, _ = recorded[0]
        self.assertNotIn("--previous-tag", argv)
        self.assertEqual(argv[argv.index("--version") + 1], "0.1.0")
        self.assertIn("## 0.1.0 (2026-12-07)", (self.repo / CHANGELOG).read_text())

    def test_prepare_runs_the_renderer_isolated_outside_the_checkout(self):
        shutil.copy(RENDERER, self.tmp / "r.py")
        os.environ[RENDERER_ENV] = str(self.tmp / "r.py")
        recorded = self.record_render()
        self.prepare()
        argv, cwd = recorded[0]
        self.assertEqual(argv[:3], [sys.executable, "-I", os.environ[RENDERER_ENV]])
        self.assertFalse(Path(cwd).resolve().is_relative_to(self.repo.resolve()))

    def test_prepare_reads_the_range_through_gh_when_not_given(self):
        self.prepare()
        self.assertEqual([call[:2] for call in self.gh.calls],
                         [("GET", "repos/acme/widget/pulls/12"), ("GET", "repos/acme/widget/pulls/11")])

    def test_prepare_uses_the_given_commits_without_a_range_lookup(self):
        commits = release_range(self.repo, "v1.2.0", "HEAD", self.gh)
        expected = self.prepare(commits=commits)
        self.gh.calls.clear()
        git(self.repo, "checkout", "-q", "--", ".")
        self.assertEqual(self.prepare(commits=commits[:1]).notes.count("\n- "), 1)
        self.assertEqual(self.gh.calls, [])
        self.assertEqual(expected.notes.count("\n- "), 2)

    def test_prepare_fails_on_a_transient_pull_request_lookup_and_a_rerun_recovers(self):
        self.serve_pulls(failures={12: 502})
        with self.assertRaises(ReleaseError) as caught, redirect_stderr(io.StringIO()):
            self.prepare()
        self.assertIn("the renderer failed", str(caught.exception))
        self.assertIn("HTTP 502", str(caught.exception))
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.serve_pulls()
        self.assertTrue(self.prepare().changed)
        self.assertIn("handle empty query", (self.repo / CHANGELOG).read_text())

    def test_prepare_refuses_a_symlinked_changelog(self):
        outside = self.tmp / "outside.md"
        outside.write_text("not the changelog\n", encoding="utf-8")
        (self.repo / CHANGELOG).unlink()
        (self.repo / CHANGELOG).symlink_to(outside)
        with self.assertRaises(ReleaseError) as refused:
            self.prepare()
        self.assertEqual(str(refused.exception), f"{CHANGELOG} is a symbolic link; a release writes only a regular file")
        self.assertEqual(outside.read_text(encoding="utf-8"), "not the changelog\n")

    def test_prepare_refuses_a_changelog_that_is_not_a_regular_file(self):
        (self.repo / CHANGELOG).unlink()
        (self.repo / CHANGELOG).mkdir()
        with self.assertRaises(ReleaseError) as refused:
            self.prepare()
        self.assertEqual(str(refused.exception), f"{CHANGELOG} is not a regular file")

    def test_prepare_removes_the_changelog_it_created_when_rendering_fails(self):
        self.build(changelog=False)
        self.serve_pulls(failures={11: 503})
        with self.assertRaises(ReleaseError), redirect_stderr(io.StringIO()):
            self.prepare()
        self.assertFalse((self.repo / CHANGELOG).exists())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_prepare_falls_back_to_the_subject_when_a_number_is_not_a_pull_request(self):
        del self.gh.prs[12]
        self.serve_pulls()
        with redirect_stdout(io.StringIO()) as out:
            p = self.prepare()
        self.assertIn("handle empty query", p.notes)
        self.assertIn("::warning::#12 is not a readable pull request", out.getvalue())


class SourceCommitTests(ReleaseFixture):
    def test_source_commit_skips_generated_commits(self):
        fix = git(self.repo, "rev-parse", "HEAD")
        commit_all(self.repo, "chore(release): 1.3.0", allow_empty=True)
        commit_all(self.repo, "chore(release): refresh 1.3.0", allow_empty=True)
        self.assertEqual(source_commit(self.repo), fix)

    def test_source_commit_skips_release_please_commits(self):
        fix = git(self.repo, "rev-parse", "HEAD")
        commit_all(self.repo, "chore(main): release 1.2.0 (#9)", allow_empty=True)
        self.assertEqual(source_commit(self.repo), fix)

    def test_source_commit_fails_when_every_commit_is_generated(self):
        repo = self.tmp / "generated"
        repo.mkdir()
        git(repo, "init", "-q")
        commit_all(repo, "chore(release): 0.1.0", allow_empty=True)
        with self.assertRaises(ReleaseError):
            source_commit(repo)


class SectionAtTests(ReleaseFixture):
    def test_section_at_returns_the_top_section_of_the_version(self):
        p = self.prepare()
        rev = commit_all(self.repo, "chore(release): 1.3.0")
        self.assertEqual(section_at(self.repo, rev, "1.3.0"), p.notes)

    def test_section_at_is_none_for_another_version_or_no_changelog(self):
        self.assertIsNone(section_at(self.repo, "HEAD", "1.3.0"))
        self.assertTrue(section_at(self.repo, "HEAD", "1.2.0").startswith("## [1.2.0]"))
        self.build(changelog=False)
        self.assertIsNone(section_at(self.repo, "HEAD", "1.3.0"))


class CheckTests(ReleaseFixture):
    def make_case(self, name: str) -> Path:
        self.build()
        self.prepare()
        commit_all(self.repo, "chore(release): 1.3.0")
        changelog = self.repo / CHANGELOG
        if name == "missing":
            changelog.unlink()
        elif name == "other version":
            changelog.write_text(OLD_CHANGELOG)
        elif name == "stale":
            self.old = git(self.repo, "rev-parse", "HEAD~1")
            (self.repo / "later.txt").write_text("later\n")
            self.new = commit_all(self.repo, "fix(api): later fix (#13)")
            return self.repo
        elif name == "no marker":
            changelog.write_text(
                "# Changelog\n\n## [1.3.0](https://github.com/acme/widget/compare/v1.2.0...v1.3.0) (2026-12-07)\n\n- x\n")
        elif name == "no section":
            changelog.write_text("# Changelog\n")
        commit_all(self.repo, f"test: {name}")
        return self.repo

    def test_check_passes_at_a_fixed_point(self):
        self.prepare()
        commit_all(self.repo, "chore(release): 1.3.0")
        self.assertEqual(check(self.repo, version="1.3.0", config=CONFIG), [])

    def test_check_makes_no_api_call(self):
        self.prepare()
        commit_all(self.repo, "chore(release): 1.3.0")
        with mock.patch("subprocess.run", wraps=subprocess.run) as run:
            check(self.repo, version="1.3.0", config=CONFIG)
        self.assertTrue(run.call_args_list)
        self.assertTrue(all(call.args[0][0] == "git" for call in run.call_args_list))

    def test_check_reports_each_problem(self):
        stale = self.make_case("stale")
        self.assertEqual(check(stale, version="1.3.0", config=CONFIG), [
            f"CHANGELOG.md top section was rendered from {self.old}, the branch head is {self.new}"])
        cases = {
            "missing": ["CHANGELOG.md is missing"],
            "other version": ["CHANGELOG.md top section is 1.2.0, expected 1.3.0"],
            "no marker": ["CHANGELOG.md top section has no source marker"],
            "no section": ["CHANGELOG.md has no version section, expected 1.3.0"],
        }
        for name, expected in cases.items():
            with self.subTest(case=name):
                repo = self.make_case(name)
                self.assertEqual(check(repo, version="1.3.0", config=CONFIG), expected)

    def test_check_appends_version_file_problems_after_changelog_problems(self):
        repo = self.make_case("stale")
        (repo / "version.txt").write_text("1.2.0\n")
        commit_all(repo, "revert version")
        problems = check(repo, version="1.3.0", config=CONFIG)
        self.assertEqual(problems[1:], check_version_files(repo, CONFIG, "1.3.0"))
        self.assertEqual(problems[1:], ["version.txt: expected 1.3.0, found 1.2.0"])
        self.assertTrue(problems[0].startswith("CHANGELOG.md top section was rendered from "))


class RendererLookupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name).resolve()

    def test_renderer_lookup_defaults_to_the_toolkit_script(self):
        environment = {key: value for key, value in os.environ.items() if key != RENDERER_ENV}
        with mock.patch.dict(os.environ, environment, clear=True):
            self.assertEqual(Path(load_renderer().__file__), RENDERER)

    def test_renderer_lookup_prefers_the_environment(self):
        shutil.copy(RENDERER, self.tmp / "r.py")
        with mock.patch.dict(os.environ, {RENDERER_ENV: str(self.tmp / "r.py")}):
            self.assertEqual(Path(load_renderer().__file__), self.tmp / "r.py")

    def test_renderer_lookup_fails_with_an_actionable_error(self):
        with mock.patch.dict(os.environ, {RENDERER_ENV: str(self.tmp / "missing.py")}), \
                self.assertRaises(ReleaseError) as caught:
            load_renderer()
        self.assertIn("CI_KIT_RENDERER", str(caught.exception))
        self.assertIn("missing.py", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
