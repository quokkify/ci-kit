"""Replay of real release history: the version engine against the versions that were actually released."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from functools import cache
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.commits import is_generated, parse_commit
from ci_kit.release.config import ReleaseConfig
from ci_kit.release.errors import NothingToRelease
from ci_kit.release.version import next_version
from release_test_support import GitRepo

spec = importlib.util.spec_from_file_location("capture_release_fixtures", ROOT / "scripts/capture_release_fixtures.py")
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)

HISTORY = ROOT / "tests/fixtures/release-history"
NOTES_REPLAY = ROOT / "tests/fixtures/release-notes-replay"
VERSION_FILES = ROOT / "tests/fixtures/release-version-files"
REPOSITORIES = {"ci-kit", "q4j", "archgate", "marketdesk", "path-of-exile-starter", "allure-report-action",
                "gh-pages-subdir-action", "compose-health-check-action", "skills", "renovate-presets",
                "java-test-automation-template", "car-service-platform"}
CATEGORIES = {"manual-version", "missing-tag", "deliberate-deviation", "unported-feature"}
FEATURES = {"multi-message-body", "bump-patch-for-minor-pre-major"}
EMAIL = re.compile(r"\S+@\S+\.\S+")


@cache
def fixture(repository: str) -> dict:
    return json.loads((HISTORY / f"{repository}.json").read_text(encoding="utf-8"))


def replay(transition: dict) -> str | None:
    config = ReleaseConfig("release-please", transition["bump_minor_pre_major"], tuple(transition["release_types"]),
                           (), None, MappingProxyType({"contents": "read"}))
    commits = [parse_commit(c["sha"], c["subject"], c["body"]) for c in transition["commits"]
               if not is_generated(c["subject"])]
    try:
        return next_version("v" + transition["from"], commits, config)
    except NothingToRelease:
        return None


def mismatches() -> set[tuple[str, str, str]]:
    return {
        (repository, transition["from"], transition["to"])
        for repository in sorted(REPOSITORIES)
        for transition in fixture(repository)["transitions"]
        if replay(transition) != transition["to"]
    }


def excluded() -> set[tuple[str, str, str]]:
    items = json.loads((HISTORY / "exclusions.json").read_text(encoding="utf-8"))
    return {(item["repository"], item["from"], item["to"]) for item in items}


class ReleaseReplayTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = temporary.name

    def test_every_repository_has_a_fixture(self):
        self.assertEqual({p.stem for p in HISTORY.glob("*.json") if p.name != "exclusions.json"}, REPOSITORIES)

    def test_replay_matches_except_recorded_exclusions(self):
        self.assertEqual(mismatches(), excluded())

    def test_exclusions_are_classified(self):
        for item in json.loads((HISTORY / "exclusions.json").read_text(encoding="utf-8")):
            with self.subTest(item=item):
                self.assertIn(item["category"], CATEGORIES)
                self.assertTrue(item["reason"].strip())
                if item["category"] == "unported-feature":
                    self.assertIn(item["feature"], FEATURES)
                    transitions = fixture(item["repository"])["transitions"]
                    index = [(t["from"], t["to"]) for t in transitions].index((item["from"], item["to"]))
                    self.assertLess(index, len(transitions) - 10)

    def test_fixtures_carry_no_email_addresses(self):
        paths = [*HISTORY.glob("*.json"), *(path for path in NOTES_REPLAY.rglob("*") if path.is_file()),
                 *(path for path in VERSION_FILES.rglob("*") if path.is_file())]
        self.assertTrue(any(path.name == "expected-section.md" for path in paths))
        self.assertTrue(any(path.name.endswith(".golden") for path in paths))
        for path in paths:
            with self.subTest(str(path.relative_to(ROOT))):
                self.assertIsNone(EMAIL.search(path.read_text(encoding="utf-8")))

    def test_fixture_source_strips_addresses_and_trailers(self):
        body = ("## Release note\n\nUseful.\nWrite to a@b.example for access.\nCo-authored-by: Some One\n\n"
                "## Summary\n\nReviewer notes.\n")
        source = {"number": 7, "title": "feat: x", "body": body, "labels": ["a"], "merged_at": "2026-12-01T00:00:00Z"}
        self.assertEqual(capture.fixture_source(source), {
            "title": "feat: x", "body": "## Release note\n\nUseful.", "labels": ["a"],
            "merged_at": "2026-12-01T00:00:00Z",
        })

    def test_fixture_source_refuses_an_address_in_the_title_or_a_label(self):
        base = {"number": 7, "title": "feat: x", "body": "", "labels": [], "merged_at": ""}
        for change in ({"title": "feat: mail a@b.example"}, {"labels": ["a@b.example"]}):
            with self.subTest(change), self.assertRaisesRegex(capture.ReleaseError, "#7 .*address"):
                capture.fixture_source(base | change)

    def test_committed_notes_sources_are_fixed_points_of_the_capture(self):
        for path in sorted(NOTES_REPLAY.glob("*/sources.json")):
            for number, value in json.loads(path.read_text(encoding="utf-8")).items():
                with self.subTest(f"{path.parent.name}#{number}"):
                    self.assertEqual(capture.fixture_source({"number": int(number), **value}), value)

    def test_sanitize_body(self):
        self.assertEqual(capture.sanitize_body("x\n\nCo-authored-by: A <a@b.c>\nRelease-As: 1.0.0\n"),
                         "x\n\nRelease-As: 1.0.0\n")
        self.assertEqual(capture.sanitize_body("Signed-off-by: B\nmail me at b@c.d\nkeep\n"), "keep\n")

    def test_release_config_at_reads_package_then_top_level(self):
        repo = GitRepo(Path(self.tmp))
        repo.commit("c", files={".github/release-please/config.json": json.dumps({
            "bump-minor-pre-major": False, "packages": {".": {
                "bump-minor-pre-major": True,
                "changelog-sections": [{"type": "feat", "section": "F"},
                                       {"type": "docs", "section": "D", "hidden": True}]}}})})
        self.assertEqual(capture.release_config_at(repo.root, "HEAD"),
                         {"bump_minor_pre_major": True, "release_types": ["feat"]})
        repo.commit("d", files={".github/release-please/config.json": "{}"})
        self.assertEqual(capture.release_config_at(repo.root, "HEAD"),
                         {"bump_minor_pre_major": False, "release_types": ["feat", "fix", "perf", "revert"]})

    def test_regression_guard_the_capture_ignores_a_tag_with_non_ascii_digits(self):
        repo = GitRepo(Path(self.tmp))
        repo.commit("feat: a"); repo.tag("v1.0.0"); repo.commit("fix: b"); repo.tag("v1.\u0661.0"); repo.set_origin_main()
        self.assertEqual(capture.release_tags(repo.root, "main", capture.TAG_PATTERN), [("v1.0.0", "1.0.0")])

    def test_regression_guard_the_capture_reads_a_record_separator_in_a_body_as_text(self):
        repo = GitRepo(Path(self.tmp))
        first = repo.commit("feat: init")
        second = repo.commit("fix: x (#2)", body="line one\x1e\nline two")
        self.assertEqual(capture._records(repo.root, f"{first}..HEAD"),
                         [(second, [first], "fix: x (#2)", "line one\x1e\nline two\n")])


if __name__ == "__main__":
    unittest.main()
