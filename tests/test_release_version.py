from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from ci_kit.release.commits import parse_commit
from ci_kit.release.config import DEFAULT_RELEASE_TYPES, ReleaseConfig
from ci_kit.release.errors import NothingToRelease, ReleaseError
from ci_kit.release.version import is_after, next_version

Q4J = ("feat", "fix", "deps", "docs", "perf", "refactor")


def cfg(types=DEFAULT_RELEASE_TYPES, pre_major=True):
    return ReleaseConfig("branch", pre_major, types, (), None, MappingProxyType({"contents": "read"}))


def c(subject, body=""):
    return parse_commit("a" * 40, subject, body)


CASES = [  # (name, last, subjects (newest first), config, expected)
    ("fix bumps patch", "v1.2.3", ["fix: a"], cfg(), "1.2.4"),
    ("feat beats fix", "v1.2.3", ["fix: a", "feat: b"], cfg(), "1.3.0"),
    ("breaking bumps major", "v1.2.3", ["feat!: a"], cfg(), "2.0.0"),
    ("pre-major breaking bumps minor", "v0.4.2", ["feat!: a"], cfg(), "0.5.0"),
    ("pre-major breaking without the flag", "v0.4.2", ["feat!: a"], cfg(pre_major=False), "1.0.0"),
    ("pre-major feat stays minor", "v0.4.2", ["feat: a"], cfg(), "0.5.0"),
    ("deps bumps patch", "v1.2.3", ["deps(gradle): a"], cfg(), "1.2.4"),
    ("hidden breaking releases", "v1.2.3", ["docs!: a"], cfg(), "2.0.0"),
    ("footer breaking", "v1.2.3", [("fix: a", "BREAKING CHANGE: b")], cfg(), "2.0.0"),
    ("docs visible in q4j", "v1.2.3", ["docs: a"], cfg(Q4J), "1.2.4"),
    ("feature releases when configured as a type", "v1.2.3", ["feature: a"], cfg((*DEFAULT_RELEASE_TYPES, "feature")), "1.3.0"),
    ("capitalised Feat releases but bumps patch", "v1.2.3", ["Feat: a"], cfg(), "1.2.4"),
    ("release-as", "v1.2.3", [("fix: a", "Release-As: 3.0.0")], cfg(), "3.0.0"),
    ("newest release-as wins", "v1.2.3", [("fix: a", "Release-As: 3.0.0"), ("fix: b", "Release-As: 2.5.0")], cfg(), "3.0.0"),
    # regression guard: Release-As keeps a hidden-type commit in the changelog (conventional-changelog-conventionalcommits writer-opts.js)
    ("release-as on a hidden type releases", "v1.2.3", [("docs: a", "Release-As: 3.0.0")], cfg(), "3.0.0"),
    ("first release", None, ["fix: a"], cfg(), "0.1.0"),
    ("first release with breaking", None, ["feat!: a"], cfg(), "0.1.0"),
]
NOTHING = [("v1.2.3", ["docs: a"], cfg()), ("v1.2.3", ["chore: a"], cfg(Q4J)), ("v1.2.3", ["Merge branch 'x'"], cfg()),
           ("v1.2.3", [], cfg()), (None, [], cfg()),
           # regression guard: "feature" is not an alias of "feat" for release-please 17.6.0 (parity differential)
           ("v1.2.3", ["feature: a"], cfg()),
           # an unparsed commit cannot carry Release-As
           ("v1.2.3", [("Merge branch 'x'", "Release-As: 3.0.0")], cfg())]


def build(subjects):
    return [c(*s) if isinstance(s, tuple) else c(s) for s in subjects]


class ReleaseVersionTest(unittest.TestCase):
    def test_table(self):
        for name, last, subjects, config, expected in CASES:
            with self.subTest(name):
                self.assertEqual(next_version(last, build(subjects), config), expected)

    def test_nothing_to_release(self):
        for last, subjects, config in NOTHING:
            with self.subTest(last=last, subjects=subjects):
                with self.assertRaises(NothingToRelease) as caught:
                    next_version(last, build(subjects), config)
                self.assertEqual(caught.exception.exit_code, 3)
                self.assertIn(f"nothing to release since {last or 'the beginning'}", str(caught.exception))

    def test_forced_bumps(self):
        self.assertEqual(next_version("v1.2.3", [c("feat: a")], cfg(), bump="patch"), "1.2.4")
        self.assertEqual(next_version("v1.2.3", [], cfg(), bump="minor"), "1.3.0")
        self.assertEqual(next_version("v0.4.2", [c("fix: a")], cfg(), bump="major"), "1.0.0")
        self.assertEqual(next_version(None, [], cfg(), bump="major"), "0.1.0")
        self.assertEqual(next_version("v1.2.3", [c("fix: a", "Release-As: 3.0.0")], cfg(), bump="patch"), "1.2.4")

    def test_exact_version_override(self):
        self.assertEqual(next_version("v1.2.3", [], cfg(), version="2.0.0", bump="minor"), "2.0.0")
        self.assertEqual(next_version("v1.2.3", [c("fix: a")], cfg(), version=""), "1.2.4")

    def test_invalid_overrides(self):
        for last, commits, kwargs, fragment in (
            ("v1.2.3", [], {"version": "1.2.3"}, "must be greater than the last release 1.2.3"),
            ("v1.2.3", [], {"version": "v2.0.0"}, "must be X.Y.Z"),
            ("v1.2.3", [], {"version": "2.0"}, "must be X.Y.Z"),
            ("v1.2.3", [c("fix: a")], {"bump": "huge"}, "bump must be one of auto, patch, minor, major"),
            ("v1.2", [c("fix: a")], {}, "is not a release tag"),
            ("v1.2.3", [c("fix: a", "Release-As: 3.0")], {}, "Release-As: 3.0 is not X.Y.Z"),
            ("v1.2.3", [c("fix: a", "Release-As: 1.0.0")], {}, "must be greater than the last release 1.2.3"),
            # regression guards: strict ASCII full matches, no leading zeros
            ("v1.2.3", [], {"version": "2.0.0\n"}, "must be X.Y.Z"),
            ("v1.2.3", [], {"version": "\u0662.0.0"}, "must be X.Y.Z"),
            ("v1.2.3", [], {"version": "02.0.0"}, "must be X.Y.Z"),
            ("v1.2.3\n", [c("fix: a")], {}, "is not a release tag"),
            ("v1.2.3", [c("fix: a", "Release-As: 03.0.0")], {}, "Release-As: 03.0.0 is not X.Y.Z"),
        ):
            with self.subTest(kwargs=kwargs, last=last), self.assertRaisesRegex(ReleaseError, re.escape(fragment)) as caught:
                next_version(last, commits, cfg(), **kwargs)
            self.assertNotIsInstance(caught.exception, NothingToRelease)



class IsAfterTest(unittest.TestCase):
    def test_compares_numerically_against_a_tag_or_a_version(self):
        self.assertTrue(is_after("1.3.0", "v1.2.0"))
        self.assertTrue(is_after("1.10.0", "1.9.9"))
        self.assertTrue(is_after("0.1.0", None))
        self.assertFalse(is_after("1.2.0", "v1.2.0"))
        self.assertFalse(is_after("1.1.9", "v1.2.0"))

    def test_refuses_what_is_not_a_version(self):
        for version, last in (("1.3", "v1.2.0"), ("1.3.0", "release-1.2.0")):
            with self.subTest(version=version, last=last), self.assertRaises(ReleaseError):
                is_after(version, last)


if __name__ == "__main__":
    unittest.main()
