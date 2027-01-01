# XML parity regression

Both collectors must reject U+FFFD in an attribute name with status 2, an invalid XML diagnostic and no reports.

Replayed by `tests/cli/compare_junit.py` from fuzz seed 20261216.
