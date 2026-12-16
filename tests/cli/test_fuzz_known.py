"""Regression tests for the known-difference matcher.

The known-difference matcher must not hide new mismatches: it only accepts the
two directions documented in known-differences.md and nothing else.
"""

import unittest
from dataclasses import make_dataclass
from pathlib import Path

from fuzz_junit import known_difference
from compare_junit import Case

Result = make_dataclass("Result", [("status", int), ("stderr", bytes)], frozen=True)
FIXTURES = Path(__file__).parent / "fuzz" / "cases"
ACCEPTED = Result(0, b"")
REJECTED_XML = Result(2, b"junit-step-summary: test-results/junit.xml: invalid XML: not well-formed: line 1, column 1\n")
REJECTED_ENCODING = Result(2, b"junit-step-summary: test-results/junit.xml: invalid XML: unsupported encoding\n")
FILE = "test-results/junit.xml"


def fixture(name: str) -> Case:
    return Case(name, {FILE: (FIXTURES / name / "junit.xml").read_bytes()})


class KnownDifferenceTests(unittest.TestCase):
    def test_matches_cp1252_fixture(self):
        case = fixture("cp1252-unsupported")
        self.assertTrue(known_difference(case, ACCEPTED, REJECTED_ENCODING))

    def test_matches_fffd_fixture(self):
        case = fixture("fffd-name-accepted")
        self.assertTrue(known_difference(case, REJECTED_XML, ACCEPTED))

    def test_rejects_reversed_encoding_direction(self):
        # Python rejects with `unsupported encoding`, Node accepts: only the
        # opposite direction is documented.
        case = Case("reversed", {FILE: b'<?xml version="1.0" encoding="cp1252"?><testsuite tests="1"/>'})
        self.assertFalse(known_difference(case, REJECTED_ENCODING, ACCEPTED))

    def test_rejects_broken_byte_not_genuine_fffd(self):
        # A broken UTF-8 byte that decode(errors="replace") would render as
        # U+FFFD is not a genuine replacement character in a name.
        case = Case("broken", {FILE: b'<testsuite tests="1"><testcase t\xffme="2"/></testsuite>'})
        self.assertFalse(known_difference(case, REJECTED_XML, ACCEPTED))

    def test_rejects_fffd_in_comment(self):
        # A real U+FFFD inside a comment is not inside a name.
        xml = '<testsuite tests="1"><!-- \ufffd --></testsuite>'.encode()
        case = Case("comment", {FILE: xml})
        self.assertFalse(known_difference(case, REJECTED_XML, ACCEPTED))

    def test_rejects_numeric_mismatch(self):
        # Same accepted status, differing numbers: never a known difference.
        case = Case("numbers", {FILE: b'<testsuite tests="1"/>'})
        self.assertFalse(known_difference(case, ACCEPTED, ACCEPTED))


if __name__ == "__main__":
    unittest.main()
