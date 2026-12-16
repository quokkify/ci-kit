"""Differential test: next_version agrees with the frozen release-please 17.6.0 answers on generated cases."""

from __future__ import annotations

import itertools
import json
import sys
import unittest
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from ci_kit.release.commits import apply_override, commit_override, parse_commit
from ci_kit.release.config import DEFAULT_RELEASE_TYPES, ReleaseConfig
from ci_kit.release.errors import NothingToRelease
from ci_kit.release.version import next_version

Q4J = ("feat", "fix", "deps", "docs", "perf", "refactor")
# The versions release-please 17.6.0 computed for parity_cases(), frozen in ci-kit 5.0.0.
ORACLE = ROOT / "tests/fixtures/release-parity/release-please-17.6.0.json"
TYPES = ["feat", "feature", "Feat", "fix", "deps(gradle)", "chore", "chore(deps)", "docs", "perf", "refactor",
         "revert", "ci", "test", "build", "style"]
FORMS = ("{t}: a", "{t}!: a", "{t}: a\n\nBREAKING CHANGE: b", "{t}: a\n\nBREAKING-CHANGE: b")
EXTRA = ("Merge branch 'x'", "fix: a\n\nRelease-As: 3.0.0", "docs: a\n\nRelease-As: 3.0.0",
         "Merge branch 'x'\n\nRelease-As: 3.0.0", "wip: a\n\nRelease-As: 3.0.0")
PAIR_MESSAGES = ["feat: a", "fix: a", "docs: a", "docs!: a", "chore: a", "deps(gradle): a", "Merge branch 'x'",
                 "fix: a\n\nRelease-As: 3.0.0"]
OVERRIDE_SETS = (
    ("chore: a", "BEGIN_COMMIT_OVERRIDE\nfeat: b\nEND_COMMIT_OVERRIDE"),
    ("chore: a", "Why.\n\nBEGIN_COMMIT_OVERRIDE\nfeat(x)!: b\nEND_COMMIT_OVERRIDE\n"),
    ("chore: a", "BEGIN_COMMIT_OVERRIDE\nchore: b\n\nBREAKING CHANGE: c\nEND_COMMIT_OVERRIDE"),
    ("test(x): a (#9)", "BEGIN_COMMIT_OVERRIDE\nfix: b\nEND_COMMIT_OVERRIDE"),
    ("feat: a", "BEGIN_COMMIT_OVERRIDE\ndocs: b\nEND_COMMIT_OVERRIDE"),
    ("feat: a", "BEGIN_COMMIT_OVERRIDE\n\nEND_COMMIT_OVERRIDE"),
    ("chore: a", "BEGIN_COMMIT_OVERRIDE\nfix: b\n\nfeat(x): c\nEND_COMMIT_OVERRIDE"),
    ("chore: a", "BEGIN_COMMIT_OVERRIDE\ndocs: b\n\nfeat: c\n\nBREAKING CHANGE: d\nEND_COMMIT_OVERRIDE"),
    ("feat: a", "No override here, only feat: b in prose."),
)
HIDEABLE = ("chore", "docs", "style", "refactor", "test", "build", "ci", "deps", "perf", "revert", "feat", "fix")


def message_sets() -> list[tuple[list[str], list[str] | None]]:
    singles = [[form.format(t=t)] for t in TYPES for form in FORMS] + [[m] for m in EXTRA]
    pairs = [list(pair) for pair in itertools.product(PAIR_MESSAGES, repeat=2)]
    plain = [(messages, None) for messages in singles + pairs + [[]]]
    return plain + [([message], [body]) for message, body in OVERRIDE_SETS]


def sections_for(types: tuple[str, ...]) -> list[dict]:
    shown = [{"type": t, "section": t} for t in types]
    hidden = [{"type": t, "section": t, "hidden": True} for t in HIDEABLE if t not in types]
    return shown + hidden


def parity_cases() -> list[dict]:
    cases = []
    for (messages, bodies), last, pre_major, types in itertools.product(
        message_sets(), ("0.4.2", "1.2.3"), (True, False), (DEFAULT_RELEASE_TYPES, Q4J)
    ):
        case = {
            "id": f"{len(cases):04d}",
            "last": last,
            "bumpMinorPreMajor": pre_major,
            "types": list(types),
            "sections": sections_for(types),
            "messages": messages,
        }
        if bodies is not None:
            case["prBodies"] = bodies
        cases.append(case)
    return cases


def ours(case: dict) -> str | None:
    config = ReleaseConfig("branch", case["bumpMinorPreMajor"], tuple(case["types"]), (), None,
                           MappingProxyType({"contents": "read"}))
    commits = []
    for index, message in enumerate(case["messages"]):
        subject, _, body = message.partition("\n")
        commit = parse_commit(f"{index:040x}", subject, body.strip("\n"))
        override = commit_override(case.get("prBodies", [None] * len(case["messages"]))[index])
        commits.extend(apply_override(commit, override) if override else [commit])
    try:
        return next_version("v" + case["last"], commits, config)
    except NothingToRelease:
        return None


class ReleasePleaseParityTests(unittest.TestCase):
    def test_generator_size(self) -> None:
        self.assertEqual(len(parity_cases()), 1112)

    def test_version_py_matches_frozen_release_please_17_6_0(self) -> None:
        cases = parity_cases()
        expected = {row["id"]: row["version"] for row in json.loads(ORACLE.read_text(encoding="utf-8"))}
        self.assertEqual(sorted(expected), [case["id"] for case in cases])
        mismatches = [(case["id"], expected[case["id"]], ours(case)) for case in cases
                      if expected[case["id"]] != ours(case)]
        self.assertEqual(mismatches[:20], [])


if __name__ == "__main__":
    unittest.main()
