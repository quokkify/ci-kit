"""Mutation tests for the JUnit differential driver."""

from dataclasses import replace
import sys
import unittest

from compare_junit import CLI, INVALID, MIXED, REFERENCE, check_case, compare_case, encoding_cases, invoke, same_diagnostic


def mutate(statement: str) -> list[str]:
    script = """
import os
from pathlib import Path
import subprocess
import sys

subprocess.run(sys.argv[1:], check=True)
output = Path(os.environ["GITHUB_OUTPUT"])
summary = Path(os.environ["GITHUB_STEP_SUMMARY"])
"""
    return [sys.executable, "-I", "-c", script + statement, *REFERENCE]


class ComparisonTests(unittest.TestCase):
    def test_only_xml_detail_is_flexible(self):
        prefix = b"junit-step-summary: a.xml: invalid XML: "
        expected = prefix + b"mismatched tag: line 1, column 2\n"
        self.assertTrue(same_diagnostic(expected, prefix + b"malformed document at line 1, column 7\n"))
        for bad in (b"", prefix + b"\n", expected.replace(b"a.xml", b"b.xml"),
                    expected.replace(b"invalid XML", b"DTD"), expected + b"::error::extra\n"):
            self.assertFalse(same_diagnostic(expected, bad))
        self.assertFalse(same_diagnostic(b"bad count\n", b"bad duration\n"))

    def test_codec_error_requires_category_and_empty_reports(self):
        case = next(case for case in encoding_cases() if case.name == "codec-shift_jis")
        reference = invoke(case, REFERENCE)
        actual = replace(reference, stderr=b"ValueError: cannot decode XML encoding\n")
        check_case(case, reference, actual, CLI)
        for change in ({"stderr": b"LookupError: cannot decode XML encoding\n"}, {"status": 2},
                       {"stdout": b"unexpected"}, {"output": b"tests=1"}, {"summary": b"partial"}):
            with self.subTest(change=change), self.assertRaises(AssertionError):
                check_case(case, reference, replace(actual, **change), CLI)

    def test_reference_matches_itself(self):
        compare_case(MIXED, REFERENCE)
        compare_case(INVALID, REFERENCE)

    def test_changed_counter(self):
        candidate = mutate('output.write_bytes(output.read_bytes().replace(b"tests=6", b"tests=7"))')
        with self.assertRaisesRegex(AssertionError, "^mixed: tests$"):
            compare_case(MIXED, candidate)

    def test_extra_newline(self):
        candidate = mutate(r'summary.write_bytes(summary.read_bytes() + b"\n")')
        with self.assertRaisesRegex(AssertionError, "^mixed: summary$"):
            compare_case(MIXED, candidate)

    def test_silent_success(self):
        with self.assertRaisesRegex(AssertionError, "^invalid-count: status$"):
            compare_case(INVALID, [sys.executable, "-I", "-c", "pass"])

    def test_duplicate_key(self):
        candidate = mutate(r'output.write_bytes(output.read_bytes() + b"tests=6\n")')
        with self.assertRaisesRegex(AssertionError, "^mixed: keys$"):
            compare_case(MIXED, candidate)

    def test_injected_command_is_not_echoed(self):
        candidate = mutate('print("::error::untrusted")')
        with self.assertRaisesRegex(AssertionError, "^mixed: diagnostics$"):
            compare_case(MIXED, candidate)
