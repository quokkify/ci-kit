"""The known-difference list is empty until a documented exception is added."""

import unittest
from unittest.mock import patch

import fuzz_junit
from compare_junit import Case, FILE, Result


class KnownDifferenceTests(unittest.TestCase):
    def test_no_exemptions(self):
        self.assertEqual(fuzz_junit.KNOWN_DIFFERENCES, ())
        for case in fuzz_junit.generate(fuzz_junit.SEED, 10):
            self.assertFalse(fuzz_junit.known_difference(case, self.accepted, self.rejected))
            self.assertFalse(fuzz_junit.known_difference(case, self.rejected, self.accepted))

    accepted = Result(0, b"", b"", b"", b"", 0)
    rejected = Result(2, b"", b"", b"", b"invalid XML\n", 0)

    def test_only_registered_direction_is_known(self):
        case = Case("sample", {FILE: b"<testsuite/>"})

        def match(sample, reference, actual):
            return sample.name == case.name and reference.status == 0 and actual.status == 2

        with patch.object(fuzz_junit, "KNOWN_DIFFERENCES", (match,)):
            with patch.object(fuzz_junit, "invoke", side_effect=[self.accepted, self.rejected]):
                self.assertEqual(fuzz_junit.run_case(case)[0], "known")
            with patch.object(fuzz_junit, "invoke", side_effect=[self.rejected, self.accepted]):
                self.assertEqual(fuzz_junit.run_case(case)[0], "new")
