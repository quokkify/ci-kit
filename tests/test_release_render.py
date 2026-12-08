from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
spec = importlib.util.spec_from_file_location("enrich_release_notes", ROOT / "scripts/enrich_release_notes.py")
assert spec and spec.loader
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

REPO, SHA = "acme/widget", "a" * 40
H = notes.release_heading(REPO, "1.5.0", "v1.4.0", "2026-12-07")
N = notes.release_marker(SHA) + "\n**At a glance:** 1 fixed\n\n### 🐛 Fixed\n\n- x"
OLD = "# Changelog\n\n## [1.4.0](https://github.com/acme/widget/compare/v1.3.0...v1.4.0) (2026-11-01)\n\nold\n"
OLDER = OLD[len("# Changelog\n\n"):]


def commit(sha, subject, type_, scope, pr, breaking=False, notes_=()):
    return {
        "sha": sha, "subject": subject, "type": type_, "scope": scope,
        "breaking": breaking, "breaking_notes": list(notes_), "pr": pr,
    }


def render(commits, sources=None):
    return notes.render_release(
        repository=REPO, version="1.5.0", previous_tag="v1.4.0", date="2026-12-07",
        commits=commits, sources=sources or {}, source_sha=SHA,
    )


def pull(number: int, *, body: str = "", title: str | None = None) -> dict[str, Any]:
    return {
        "number": number,
        "state": "closed",
        "merged_at": "2026-01-01T00:00:00Z",
        "title": title or f"feat: PR {number}",
        "body": body,
        "labels": [],
        "head": {"repo": {"full_name": REPO}, "ref": f"feature/{number}"},
        "base": {"repo": {"full_name": REPO}, "sha": "c" * 40, "ref": "main"},
    }


def meta_args(meta: dict[str, Any]) -> dict[str, Any]:
    return {key: meta[key] for key in ("repository", "version", "previous_tag", "date", "source_sha")}


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_sources(path: Path) -> dict[int, dict[str, Any]]:
    return {int(number): {"number": int(number), **value} for number, value in load(path).items()}


def replay_directories(*, divergent: bool) -> list[Path]:
    return [
        directory for directory in sorted((FIXTURES / "release-notes-replay").iterdir())
        if (directory / "divergence.json").exists() == divergent
    ]


def rendered_section(directory: Path) -> str:
    heading, rendered = notes.render_release(
        **meta_args(load(directory / "meta.json")), commits=load(directory / "commits.json"),
        sources=load_sources(directory / "sources.json"),
    )
    return f"{heading}\n\n{rendered}"


def section_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").rstrip("\n")


def mask(section: str) -> str:
    heading, separator, rest = section.partition("\n")
    heading = re.sub(r"\(\d{4}-\d{2}-\d{2}\)$", "(DATE)", heading)
    return notes.RELEASE_MARKER_PATTERN.sub("NOTES_MARKER", heading + separator + rest)


class RenderReleaseTests(unittest.TestCase):
    def test_heading_forms(self):
        self.assertEqual(H, "## [1.5.0](https://github.com/acme/widget/compare/v1.4.0...v1.5.0) (2026-12-07)")
        self.assertEqual(notes.release_heading(REPO, "0.1.0", None, "2026-12-07"), "## 0.1.0 (2026-12-07)")

    def test_marker_carries_the_source(self):
        self.assertEqual(notes.release_marker(SHA), f"<!-- project-toolkit:release-notes v2 source={SHA} -->")
        with self.assertRaises(notes.EnrichmentError):
            notes.release_marker("abc")

    def test_render_maps_commits_to_entries(self):
        commits = [
            commit("b" * 40, "feat(api): add search (#12)", "feat", "api", 12),
            commit("c" * 40, "docs: tidy (#13)", "docs", None, 13),
            commit("d" * 40, "fix: hand-made hotfix", "fix", None, None),
        ]
        sources = {12: {
            "number": 12, "title": "feat(api): add search", "body": "## Release note\nSearch is here.",
            "labels": [], "merged_at": "2026-12-01T00:00:00Z",
        }}
        heading, rendered = render(commits, sources)
        self.assertEqual(heading, H)
        self.assertTrue(rendered.startswith(
            notes.release_marker(SHA) + "\n**At a glance:** 1 new · 1 fixed · 1 internal"
        ))
        self.assertIn("- **api:** add search — Search is here. ([#12](https://github.com/acme/widget/pull/12))", rendered)
        self.assertIn("### 🐛 Fixed\n\n- hand-made hotfix", rendered)
        self.assertIn("[#13](https://github.com/acme/widget/pull/13)", rendered.split("<details>")[1])

    def test_type_falls_back_to_the_commit_when_the_title_is_not_conventional(self):
        _, rendered = render(
            [commit("b" * 40, "feat: add search (#12)", "feat", None, 12)],
            {12: {"number": 12, "title": "Add search", "body": "", "labels": [], "merged_at": ""}},
        )
        self.assertIn("### ✨ New\n\n- Add search ([#12]", rendered)

    def test_breaking_comes_from_the_commit(self):
        _, rendered = render(
            [commit("b" * 40, "feat: x (#12)", "feat", None, 12, True, ["the API moved"])],
            {12: {"number": 12, "title": "feat: x", "body": "", "labels": [], "merged_at": ""}},
        )
        self.assertIn("### ⚠️ Breaking changes", rendered)
        self.assertIn("the API moved", rendered)
        _, rendered = render(
            [commit("b" * 40, "feat: x (#12)", "feat", None, 12)],
            {12: {"number": 12, "title": "feat!: x", "body": "", "labels": [], "merged_at": ""}},
        )
        self.assertNotIn("Breaking changes", rendered)

    def test_one_entry_per_pull_request(self):
        _, rendered = render([
            commit("b" * 40, "fix: x (#12)", "fix", None, 12),
            commit("c" * 40, "fix: x (#12)", "fix", None, 12),
        ])
        self.assertEqual(rendered.count("/pull/12)"), 1)

    def test_unattributed_commit_text_is_neutralized(self):
        heading, rendered = render([
            commit("b" * 40, "fix: x <!-- y", "fix", None, None),
            commit("c" * 40, "fix: a ## 9.9.9", "fix", None, None),
            commit("e" * 40, "fix: b ## 9.9.9", "fix", None, None),
        ])
        self.assertIn("x &lt;!-- y", rendered)
        self.assertNotIn("<!-- y", rendered)
        written = notes.write_release_section("", heading, rendered)
        self.assertEqual(notes.top_section_info(written), ("1.5.0", SHA))
        self.assertFalse(any(line.startswith("## 9.9.9") for line in written.split("\n")))

    def test_write_into_an_empty_changelog(self):
        self.assertEqual(notes.write_release_section("", H, N), f"# Changelog\n\n{H}\n\n{N}\n")

    def test_write_without_a_version_heading(self):
        self.assertEqual(notes.write_release_section("# Changelog\n", H, N), f"# Changelog\n\n{H}\n\n{N}\n")

    def test_insert_above_the_previous_version(self):
        self.assertEqual(notes.write_release_section(OLD, H, N), f"# Changelog\n\n{H}\n\n{N}\n\n" + OLDER)

    def test_same_version_is_replaced_and_is_a_fixed_point(self):
        once = notes.write_release_section(OLD, H, N)
        self.assertEqual(notes.write_release_section(once, H, N), once)

    def test_same_version_on_a_later_date_replaces_the_section(self):
        later = H.replace("2026-12-07", "2026-12-08")
        result = notes.write_release_section(notes.write_release_section(OLD, H, N), later, N)
        self.assertEqual(result, f"# Changelog\n\n{later}\n\n{N}\n\n" + OLDER)

    def test_same_version_below_the_top_moves_to_the_top(self):
        hotfix = "## [1.4.1](https://github.com/acme/widget/compare/v1.4.0...v1.4.1) (2026-12-05)\n\nhotfix\n"
        resolved = "# Changelog\n\n" + hotfix + f"\n{H}\n\nstale\n\n" + OLDER
        moved = notes.write_release_section(resolved, H, N)
        self.assertEqual(moved, f"# Changelog\n\n{H}\n\n{N}\n\n" + hotfix + "\n" + OLDER)
        self.assertEqual(notes.write_release_section(moved, H, N), moved)

    def test_same_version_as_the_last_section_moves_to_the_top(self):
        resolved = OLD + f"\n{H}\n\nstale\n"
        self.assertEqual(notes.write_release_section(resolved, H, N), f"# Changelog\n\n{H}\n\n{N}\n\n" + OLDER)

    def test_every_section_of_the_version_is_replaced_by_one(self):
        resolved = f"# Changelog\n\n{H}\n\nfirst\n\n" + OLDER + f"\n{H}\n\nsecond\n"
        written = notes.write_release_section(resolved, H, N)
        self.assertEqual(written, f"# Changelog\n\n{H}\n\n{N}\n\n" + OLDER)

    def test_fenced_heading_in_the_preamble_is_not_a_version(self):
        preamble = "# Changelog\n\n```\n## 9.9.9\n```\n\n"
        self.assertEqual(notes.write_release_section(preamble + OLDER, H, N), preamble + f"{H}\n\n{N}\n\n" + OLDER)

    def test_top_section_info(self):
        self.assertEqual(notes.top_section_info(notes.write_release_section(OLD, H, N)), ("1.5.0", SHA))
        self.assertEqual(notes.top_section_info(OLD.replace("old\n", notes.NOTES_MARKER + "\n")), ("1.4.0", None))
        self.assertIsNone(notes.top_section_info("# Changelog\n"))
        self.assertIsNone(notes.top_section_info("## Changelog\n"))

    def test_rendered_notes_of_accepts_both_markers(self):
        self.assertEqual(notes.rendered_notes_of(f"{H}\n\n{N}\n"), N)
        legacy = N.replace(notes.release_marker(SHA), notes.NOTES_MARKER)
        self.assertEqual(notes.rendered_notes_of(f"{H}\n\n{legacy}\n"), legacy)

    def test_recent_ci_kit_releases_render_identically(self):
        for directory in replay_directories(divergent=False):
            with self.subTest(directory.name):
                self.assertEqual(mask(rendered_section(directory)), mask(section_text(directory / "expected-section.md")))

    def test_three_recent_releases_render_identically(self):
        self.assertEqual(len(replay_directories(divergent=False)), 3)

    def test_recorded_divergence_is_exact_and_not_stale(self):
        self.assertEqual([directory.name for directory in replay_directories(divergent=True)], ["ci-kit-4.4.0"])
        for directory in replay_directories(divergent=True):
            with self.subTest(directory.name):
                divergence = load(directory / "divergence.json")
                self.assertEqual(divergence["category"], "deliberate-deviation")
                self.assertTrue(divergence["reason"].strip())
                rendered = mask(rendered_section(directory))
                self.assertNotEqual(rendered, mask(section_text(directory / "expected-section.md")))
                self.assertEqual(rendered, mask(section_text(directory / "rendered-section.md")))

    def test_script_has_no_jinja_delimiters(self):
        source = (ROOT / "scripts/enrich_release_notes.py").read_text(encoding="utf-8")
        for delimiter in ("{{", "{%", "{#"):
            self.assertNotIn(delimiter, source)


class RenderReleaseCliTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.commits = self.tmp / "commits.json"
        self.changelog = self.tmp / "CHANGELOG.md"
        self.notes_out = self.tmp / "notes.md"
        self.commit_rows = [commit("b" * 40, "feat(api): add search (#12)", "feat", "api", 12)]
        self.commits.write_text(json.dumps(self.commit_rows), encoding="utf-8")
        self.changelog.write_text(OLD, encoding="utf-8")
        self.pull_12 = pull(12, title="feat(api): add search")
        self.source_12 = {
            "number": 12, "title": self.pull_12["title"], "body": self.pull_12["body"],
            "labels": [], "merged_at": self.pull_12["merged_at"],
        }

    def fake_pull(self, arguments: list[str]) -> dict[str, Any]:
        if arguments == ["api", "repos/acme/widget/pulls/12"]:
            return self.pull_12
        raise notes.EnrichmentError(f"unexpected gh call {arguments}")

    def _argv(self, extra: tuple[str, ...]) -> list[str]:
        return [
            "enrich_release_notes.py", "--render-release", "--repository", REPO, "--version", "1.5.0",
            "--date", "2026-12-07", "--commits", str(self.commits), "--changelog", str(self.changelog),
            "--notes-out", str(self.notes_out), *extra,
        ]

    def run_cli(self, *extra: str) -> None:
        with mock.patch.object(sys, "argv", self._argv(extra)), \
                mock.patch.object(notes, "_gh_json", side_effect=self.fake_pull):
            notes.main()

    def run_cli_main_wrapper(self, *extra: str) -> None:
        with mock.patch.object(sys, "argv", self._argv(extra)), \
                mock.patch.object(notes, "_gh_json", side_effect=self.fake_pull):
            notes.cli()

    def test_cli_end_to_end_is_a_fixed_point(self):
        self.run_cli("--previous-tag", "v1.4.0", "--source-sha", SHA)
        first = self.changelog.read_bytes()
        self.run_cli("--previous-tag", "v1.4.0", "--source-sha", SHA)
        self.assertEqual(self.changelog.read_bytes(), first)
        heading, rendered = render(self.commit_rows, {12: self.source_12})
        self.assertEqual(self.notes_out.read_text(encoding="utf-8"), f"{heading}\n\n{rendered}\n")
        self.assertEqual(first.decode(), f"# Changelog\n\n{heading}\n\n{rendered}\n\n" + OLDER)

    def run_cli_answering(self, answer: Any) -> None:
        def fake_gh(arguments: list[str]) -> Any:
            if isinstance(answer, Exception):
                raise answer
            return answer

        with mock.patch.object(sys, "argv", self._argv(("--previous-tag", "v1.4.0", "--source-sha", SHA))), \
                mock.patch.object(notes, "_gh_json", side_effect=fake_gh):
            notes.cli()

    def test_cli_fails_on_a_transient_pull_request_lookup(self):
        for detail in ("gh: Server Error (HTTP 502)", "gh: API rate limit exceeded (HTTP 403)",
                       "error connecting to api.github.com"):
            failure = notes.EnrichmentError(f"gh api repos/acme/widget/pulls/12 failed: {detail}")
            with self.subTest(detail=detail), redirect_stdout(io.StringIO()), \
                    self.assertRaisesRegex(SystemExit, "^enrich_release_notes: #12 is not a readable pull request"):
                self.run_cli_answering(failure)
            self.assertEqual(self.changelog.read_text(encoding="utf-8"), OLD)
            self.assertFalse(self.notes_out.exists())

    def test_cli_falls_back_to_the_subject_on_a_deterministic_answer(self):
        unmerged = {**self.pull_12, "merged_at": None, "state": "open"}
        foreign = {**self.pull_12, "base": {"repo": {"full_name": "other/repo"}}}
        missing = notes.EnrichmentError("gh api repos/acme/widget/pulls/12 failed: gh: Not Found (HTTP 404)")
        for answer, warning in ((missing, "is not a readable pull request"), (unmerged, "is not merged"),
                                (foreign, "repository validation failed")):
            with self.subTest(warning=warning), redirect_stdout(io.StringIO()) as out:
                self.run_cli_answering(answer)
            self.assertIn(f"{warning}", out.getvalue())
            self.assertIn("listing #12 from its commit subject", out.getvalue())
            self.assertIn("add search", self.notes_out.read_text(encoding="utf-8"))

    def test_lookups_outside_render_release_still_degrade_on_a_transient_failure(self):
        failure = notes.EnrichmentError("gh api repos/acme/widget/pulls/12 failed: gh: Server Error (HTTP 502)")
        for strict in (True, False):
            with self.subTest(strict=strict), redirect_stdout(io.StringIO()) as out, \
                    mock.patch.object(notes, "_gh_json", side_effect=failure):
                self.assertEqual(notes._source_prs(REPO, [12], strict=strict), {})
            self.assertIn("listing #12 from its commit subject", out.getvalue())

    def test_cli_first_release_omits_the_previous_tag(self):
        self.run_cli("--source-sha", SHA)
        self.assertTrue(self.notes_out.read_text(encoding="utf-8").startswith("## 1.5.0 (2026-12-07)\n\n"))

    def test_cli_rejects_bad_input(self):
        for extra in (("--version", "1.5"), ("--previous-tag", "1.4.0"), ("--date", "2026-13-01"), ("--source-sha", "abc"),
                      ("--version", "1.\u0665.0"), ("--previous-tag", "v1.\u0664.0"), ("--date", "\u0662\u0660\u0662\u0666-12-07")):
            with self.subTest(extra=extra), self.assertRaisesRegex(SystemExit, "^enrich_release_notes: "):
                self.run_cli_main_wrapper("--source-sha", SHA, *extra)
        for payload in ({}, [{key: value for key, value in self.commit_rows[0].items() if key != "pr"}]):
            self.commits.write_text(json.dumps(payload), encoding="utf-8")
            with self.subTest(payload=payload), self.assertRaisesRegex(SystemExit, "^enrich_release_notes: "):
                self.run_cli_main_wrapper("--source-sha", SHA)
        with self.assertRaises(SystemExit) as caught, mock.patch("sys.stderr"):
            self.run_cli()
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
