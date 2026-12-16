"""Deterministic differential fuzzing for the JUnit collectors.

Reuses compare_junit (Case, invoke, check_case) and generates N cases per run
from a fixed seed. Classes: encodings, DTD/entities, malformed XML, numbers,
structure/limits, names.
"""

import argparse
import random
import sys
from dataclasses import dataclass, replace

from compare_junit import KEYS, ZERO, Case, CLI, REFERENCE, check_case, invoke, parse_output

SEED = 20261216
FILE = "test-results/junit.xml"
REPORT = b'<testsuite tests="1"/>'
COUNT_ATTRS = ("tests", "failures", "errors", "skipped", "disabled")
TIME_ATTRS = ("time",)
COUNTER_LIMIT = 9_007_199_254_740_991  # 2^53 - 1, 16 digits


@dataclass(frozen=True)
class Outcome:
    status: int
    output: dict[str, bytes]
    summary: bytes
    stdout: bytes
    stderr: bytes


def outcome(case: Case, command: list[str]) -> Outcome:
    result = invoke(case, command)
    output = parse_output(case, result.output) if result.output else {}
    return Outcome(result.status, output, result.summary, result.stdout, result.stderr)


# ---------------------------------------------------------------------------
# Value pools


def counter_values(rng: random.Random) -> list[str]:
    return [
        "0", "1", "-1", "3",
        str(COUNTER_LIMIT), str(COUNTER_LIMIT + 1), str(2**53), str(2**63),
        str(10**15), str(10**16),
        rng.choice(["007", " 1", "1 ", "+1", "١", "1.0", "1e3", "nan", "NaN", "Inf", "0x10", ""]),
    ]


def time_values(rng: random.Random) -> list[str]:
    return [
        rng.choice(["0", "0.0", "1", "1.5", "0.1", "10", "123.456"]),
        rng.choice(["-0", "-0.0", "-1", "-0.1"]),
        rng.choice(["NaN", "nan", "Infinity", "-Infinity", "inf", "+Infinity"]),
        rng.choice(["1e2", "1E2", "1e-2", "0e10", "5e-324", "1e308", "1.5e17", "9" * 30 + ".5"]),
        rng.choice([" 1.5", "\u00a01.5", "1.5\u2028", "\ufeff0.5", "\u00850", "\u202f2"]),
        rng.choice(["", ".", "1.2.3", "1,5", "١.٥", "0x1", "1_", "--1", "1e", "1e+", ".e9"]),
        rng.choice(["1e-19", "0.0000000000000000001", "315576000.00000000000000000001", "4.5e16"]),
    ]


def encodings() -> list[str]:
    return ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "latin-1", "ascii"]


# ---------------------------------------------------------------------------
# Case builders. Each returns a Case; names must be unique per run.


def attribute_soup(rng: random.Random, index: int) -> Case:
    parts = []
    for attr in COUNT_ATTRS:
        if rng.random() < 0.7:
            parts.append(f'{attr}="{rng.choice(counter_values(rng))}"')
    if rng.random() < 0.8:
        parts.append(f'time="{rng.choice(time_values(rng))}"')
    if rng.random() < 0.3:
        names = ("a", "", "s\nt", "é", "\U0001f986")
        parts.append(f'name="{rng.choice(names)}"')
    xml = f"<testsuite {' '.join(parts)}/>"
    return Case(f"attrs-{index}", {FILE: xml.encode("utf-8")})


def testcase_soup(rng: random.Random, index: int) -> Case:
    body = []
    for _ in range(rng.randrange(0, 6)):
        time = rng.choice(time_values(rng))
        status = rng.choice(["", ' status="passed"', ' status="disabled"', ' status="skipped"', ' status="NotRun"'])
        tail = rng.choice(["", "<failure/>", "<error/>", "<skipped/>", "<failure/><error/>",
                           "<failure message='x'/>", "<system-out><![CDATA[<failure/>]]></system-out>"])
        body.append(f'<testcase time="{time}"{status}>{tail}</testcase>')
    xml = "<testsuite>" + "".join(body) + "</testsuite>"
    return Case(f"cases-{index}", {FILE: xml.encode("utf-8")})


def encoding_case(rng: random.Random, index: int) -> Case:
    encoding = rng.choice(encodings())
    declared = rng.choice(["", 'UTF-8', 'UTF-16', 'utf-16le', 'ISO-8859-1', 'us-ascii', 'utf8', 'cp1252'])
    content = rng.choice(["x", "é", "🦆", "a—b"])
    body = f'<testsuite tests="1">{content}</testsuite>'
    if declared:
        body = f'<?xml version="1.0" encoding="{declared}"?>' + body
    try:
        data = body.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        data = body.encode("utf-8", errors="replace")
    return Case(f"encoding-{index}", {FILE: data})


def bom_case(rng: random.Random, index: int) -> Case:
    body = b'<testsuite tests="1"/>'
    payload = rng.choice([
        b"\xef\xbb\xbf" + body,          # UTF-8 BOM
        body + b"\xef\xbb\xbf",          # trailing BOM
        b"\xff\xfe" + body.decode().encode("utf-16-le"),  # UTF-16LE BOM
        b"\xfe\xff" + body.decode().encode("utf-16-be"),  # UTF-16BE BOM
        body.decode().encode("utf-16-le"),  # UTF-16LE without BOM
        body.decode().encode("utf-16-be"),  # UTF-16BE without BOM
        b"\xef\xbb" + body,              # broken BOM
        b"\xff\xfe\x00\x00" + body,      # UTF-16 BOM then NULs
    ])
    return Case(f"bom-{index}", {FILE: payload})


def broken_bytes_case(rng: random.Random, index: int) -> Case:
    body = rng.choice([
        b'<testsuite tests="1">\xff\xfe</testsuite>',
        b'<testsuite tests="1">\x80</testsuite>',
        b'<testsuite tests="1">\xc3</testsuite>',   # truncated 2-byte sequence
        b'<testsuite tests="1">\xe0\x80</testsuite>',
        b'\xff<testsuite tests="1"/>',
        b'<testsuite tests="1"/>>\x00',
    ])
    return Case(f"broken-{index}", {FILE: body})


def dtd_case(rng: random.Random, index: int) -> Case:
    marker = rng.choice(["<!DOCTYPE tests [<!ENTITY e 'v'>]>",
                          "<!ENTITY x 'y'>", "<!ENTITY % p SYSTEM 'u'>",
                          "<!DOCTYPE testsuite SYSTEM 'x.dtd'>"])
    context = rng.randrange(4)
    declared = rng.choice(["", ' encoding="UTF-8"', ' encoding="UTF-16"', ' encoding="ISO-8859-1"'])
    if context == 0:  # real DTD before root
        xml = f'<?xml version="1.0"{declared}?>{marker}<testsuite tests="1"/>'
    elif context == 1:  # inside comment
        xml = f'<?xml version="1.0"{declared}?><testsuite tests="1"><!-- {marker} --></testsuite>'
    elif context == 2:  # inside CDATA
        xml = f'<?xml version="1.0"{declared}?><testsuite tests="1"><![CDATA[{marker}]]></testsuite>'
    else:  # inside attribute
        escaped = marker.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
        xml = f'<?xml version="1.0"{declared}?><testsuite tests="1" name="{escaped}"/>'
    encoding = "utf-16" if declared == ' encoding="UTF-16"' else "utf-8"
    return Case(f"dtd-{index}", {FILE: xml.encode(encoding)})


def malformed_case(rng: random.Random, index: int) -> Case:
    good = '<testsuite tests="1"><testcase time="2"/></testsuite>'
    kind = rng.randrange(9)
    if kind == 0:  # truncate at a random position
        cut = rng.randrange(0, len(good) + 1)
        xml = good[:cut]
    elif kind == 1:  # unclosed tag
        xml = good[:-1] + "<testcase>"
    elif kind == 2:  # bad character reference
        xml = '<testsuite tests="1">&#x110000;</testsuite>'
    elif kind == 3:  # junk after root
        xml = good + rng.choice(["junk", " ", "\x00", "<!-- -->", "<suite/>"])
    elif kind == 4:  # XML 1.1
        xml = '<?xml version="1.1"?><testsuite tests="1"/>'
    elif kind == 5:  # mismatched close
        xml = '<testsuite tests="1"></suite>'
    elif kind == 6:  # duplicate attribute
        xml = '<testsuite tests="1" tests="2"/>'
    elif kind == 7:  # unbound prefix
        xml = '<x:testsuite tests="1"/>'
    else:  # random byte flip in a valid document
        data = bytearray(good.encode())
        if data:
            data[rng.randrange(len(data))] = rng.choice(b"\x00\x01\xff&<>\"'")
        xml = data.decode("utf-8", errors="replace")
    return Case(f"malformed-{index}", {FILE: xml.encode("utf-8", errors="replace")})


def structure_case(rng: random.Random, index: int) -> Case:
    kind = rng.randrange(7)
    if kind == 0:  # nested testsuites
        depth = rng.randrange(1, 6)
        inner = '<testsuite tests="2" failures="1" time="1.25"><testcase time="1"/></testsuite>'
        xml = "<testsuites>" + ("<testsuite>" * depth) + inner + ("</testsuite>" * depth) + "</testsuites>"
        return Case(f"structure-{index}", {FILE: xml.encode()})
    if kind == 1:  # empty results
        return Case(f"structure-{index}", {},)
    if kind == 2:  # many files
        count = rng.randrange(2, 12)
        return Case(f"structure-{index}", {f"test-results/{i}.xml": REPORT for i in range(count)})
    if kind == 3:  # deep element nesting
        depth = rng.choice([16, 64, 127, 128, 129, 200])
        xml = b"<testsuite>" * depth + REPORT + b"</testsuite>" * depth
        return Case(f"structure-{index}", {FILE: xml})
    if kind == 4:  # empty suite variants
        xml = rng.choice(["<testsuites/>", "<testsuite/>", "<testsuites></testsuites>",
                          "<testsuite tests='0'/>"])
        return Case(f"structure-{index}", {FILE: xml.encode()})
    if kind == 5:  # several roots
        xml = rng.choice([REPORT, b"<testsuites tests='0'/>"]) * rng.randrange(2, 4)
        return Case(f"structure-{index}", {FILE: xml})
    xml = '<testsuites tests="2" failures="0" errors="0" skipped="0" time="0.5"/>' + REPORT.decode()
    return Case(f"structure-{index}", {FILE: xml.encode()})


def limit_case(rng: random.Random, index: int) -> Case:
    key = rng.choice(["MAX_FILES", "MAX_FILE_BYTES", "MAX_TOTAL_BYTES", "MAX_DEPTH", "MAX_SCAN_ENTRIES"])
    value = rng.choice(["1", "2", "3", len(REPORT) + rng.randrange(-2, 3), "0", "1e2", "-1", "100000"])
    files = {"test-results/a.xml": REPORT, "test-results/b.xml": REPORT,
             "test-results/unit/c.xml": REPORT}
    return Case(f"limit-{index}", files, inputs={key: str(value)})


def name_case(rng: random.Random, index: int) -> Case:
    kind = rng.randrange(4)
    if kind == 0:  # newline in file name (non-terminal, glob-reachable)
        return Case(f"name-{index}", {"test-results/a\nb/file.xml": REPORT},
                    inputs={"JUNIT_PATHS": "test-results/**/*.xml"})
    if kind == 1:  # deep directory nesting
        path = "test-results/" + "d/" * rng.choice([30, 60, 63, 64, 65]) + "junit.xml"
        return Case(f"name-{index}", {path: REPORT})
    if kind == 2:  # unicode names
        name = rng.choice(["🦆", "ünïcode", "a b", "a.b", "…"])
        return Case(f"name-{index}", {f"test-results/{name}.xml": REPORT})
    xml = '<testsuite tests="1" name="s\nt"/><testsuite tests="1" name="🦆"/>'
    return Case(f"name-{index}", {FILE: xml.encode()})


# ---------------------------------------------------------------------------
# Generation


BUILDERS = (
    attribute_soup, testcase_soup, encoding_case, bom_case, broken_bytes_case,
    dtd_case, malformed_case, structure_case, limit_case, name_case,
)


def generate(seed: int, count: int) -> list[Case]:
    """Deterministic: same seed and count produce the same list of cases."""
    rng = random.Random(seed)
    cases = []
    for index in range(count):
        builder = BUILDERS[index % len(BUILDERS)]
        case = builder(rng, index)
        cases.append(case)
    return cases


# ---------------------------------------------------------------------------
# Run


def run_case(case: Case) -> str | None:
    """Return None on parity, otherwise a short difference description.

    The reference decides acceptance. Accepted cases inherit the reference's
    numeric outputs as the expectation, so the candidate is checked against the
    full parity rule (status, output bytes, markdown, warnings, diagnostics).
    """
    try:
        reference = invoke(case, REFERENCE)
    except AssertionError:
        return "invocation failure (reference)"
    try:
        actual = invoke(case, CLI)
    except AssertionError:
        return "invocation failure (candidate)"
    if reference.status == 0:
        try:
            values = parse_output(case, reference.output) if reference.output else {}
            if reference.output and not values:
                return "reference produced no output"
            case = replace(case, expected=tuple(values[key].decode() for key in KEYS) if values else ZERO)
        except AssertionError:
            return "reference output unreadable"
    elif reference.status != 2:
        return f"reference status {reference.status}"
    try:
        check_case(case, reference, actual, CLI)
        return None
    except AssertionError as mismatch:
        return mismatch.args[0] if mismatch.args else str(mismatch)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--count", type=int, default=10_000)
    parser.add_argument("--start", type=int, default=0, help="skip cases before this index")
    parser.add_argument("--list", action="store_true", help="print case names only")
    args = parser.parse_args()

    cases = generate(args.seed, args.start + args.count)[args.start:]
    if args.list:
        for case in cases:
            print(case.name)
        return 0

    mismatches = 0
    checked = 0
    for case in cases:
        issue = run_case(case)
        checked += 1
        if issue:
            mismatches += 1
            print(f"MISMATCH {case.name}: {issue}", file=sys.stderr)
    print(f"fuzz: {checked} cases, {mismatches} mismatches (seed={args.seed})")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
