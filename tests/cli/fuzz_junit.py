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
COUNTER_LIMIT = 9_007_199_254_740_991  # 2^53 - 1, 16 digits

# Declared encodings outside the collector's allowlist are rejected by Node
# while Python honors them. known-differences.md, "XML" section, lines 19-21:
# "Other Python codec names such as cp437 are rejected explicitly, even when
# Python could decode them."
UNSUPPORTED_ENCODINGS = ("cp1252", "cp437", "windows-1252", "koi8-r", "mac-roman")
# U+FFFD in a name is accepted by Saxes (XML 1.0 fifth edition includes
# [#xFDF0-#xFFFD] in NameStartChar) and rejected by Expat.
# known-differences.md, "XML" section, lines 16-17: "Saxes uses the XML 1.0
# fifth-edition name ranges. Expat's older name tables can reject names
# accepted by Saxes, including some supplementary characters."
FFFD_NAME = b"\xef\xbf\xbd"


# ---------------------------------------------------------------------------
# Value pools


def counter_values(rng: random.Random) -> list[str]:
    return [
        "0", "1", "-1", "3",
        str(COUNTER_LIMIT), str(COUNTER_LIMIT + 1), str(2**53), str(2**63),
        str(10**15), str(10**16),
        rng.choice(["007", " 1", "1 ", "+1", "١", "1.0", "1e3", "nan", "NaN", "Inf", "0x10", ""]),
        rng.choice(["\u00a01", "1\u2028", "\ufeff1", "\u00851", "1\u202f"]),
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
    # Never silently re-encode with errors="replace": pick content the codec
    # can actually represent, otherwise the bytes would differ from the model.
    while True:
        try:
            data = body.encode(encoding)
            break
        except UnicodeEncodeError:
            content = "x"
            body = f'<testsuite tests="1">{content}</testsuite>'
            if declared:
                body = f'<?xml version="1.0" encoding="{declared}"?>' + body
        except LookupError:
            encoding = "utf-8"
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


BIG = b'<testsuite tests="1"><testcase time="0.5"/></testsuite>'


def limit_case(rng: random.Random, index: int) -> Case:
    key = rng.choice(["MAX_FILES", "MAX_FILE_BYTES", "MAX_TOTAL_BYTES", "MAX_DEPTH", "MAX_SCAN_ENTRIES"])
    if key == "MAX_FILES":  # boundary: exactly the default limit, one over
        count = rng.choice([200, 201])
        files = {f"test-results/{i}.xml": REPORT for i in range(count)}
        return Case(f"limit-{index}", files, inputs={"MAX_FILES": "200"})
    if key == "MAX_DEPTH":  # boundary: depth at the limit and one over
        depth = rng.choice([64, 65])
        path = "test-results/" + "d/" * (depth - 1) + "junit.xml"
        return Case(f"limit-{index}", {path: REPORT}, inputs={"MAX_DEPTH": str(depth)})
    if key == "MAX_FILE_BYTES":  # boundary: file size at the limit and one over
        size = len(BIG)
        data = BIG if rng.random() < 0.5 else BIG + b" "
        return Case(f"limit-{index}", {FILE: data},
                    inputs={"MAX_FILE_BYTES": str(size if data == BIG else size + 1)})
    if key == "MAX_TOTAL_BYTES":  # boundary: total size at the limit and one over
        files = {f"test-results/{i}.xml": BIG for i in range(3)}
        total = len(BIG) * 3
        limit = rng.choice([total, total + 1])
        return Case(f"limit-{index}", files, inputs={"MAX_TOTAL_BYTES": str(limit)})
    value = rng.choice(["1", "2", "3", len(REPORT) + rng.randrange(-2, 3), "0", "1e2", "-1", "100000"])
    files = {"test-results/a.xml": REPORT, "test-results/b.xml": REPORT,
             "test-results/unit/c.xml": REPORT}
    return Case(f"limit-{index}", files, inputs={key: str(value)})


def name_case(rng: random.Random, index: int) -> Case:
    kind = rng.randrange(5)
    if kind == 0:  # newline in file name (non-terminal, glob-reachable)
        return Case(f"name-{index}", {"test-results/a\nb/file.xml": REPORT},
                    inputs={"JUNIT_PATHS": "test-results/**/*.xml"})
    if kind == 1:  # deep directory nesting
        path = "test-results/" + "d/" * rng.choice([30, 60, 63, 64, 65]) + "junit.xml"
        return Case(f"name-{index}", {path: REPORT})
    if kind == 2:  # unicode names
        name = rng.choice(["🦆", "ünïcode", "a b", "a.b", "…"])
        return Case(f"name-{index}", {f"test-results/{name}.xml": REPORT})
    if kind == 3 and sys.platform == "linux":
        # Names that are not valid UTF-8: surrogateescape code units become
        # raw bytes through os.fsencode inside the harness. Linux only: macOS
        # and Windows reject these file names at the filesystem boundary.
        raw = rng.choice(["\udcff", "\udcfe\udc80", "\udc80"])
        raw_name = raw + chr(0xDC) + ".xml"
        return Case(f"name-{index}", {f"test-results/{raw_name}": REPORT},
                    inputs={"JUNIT_PATHS": "test-results/**"})
    if kind == 3:  # non-Linux stand-in: invalid-UTF-8-looking replacement char
        return Case(f"name-{index}", {"test-results/\ufffd.xml": REPORT},
                    inputs={"JUNIT_PATHS": "test-results/**"})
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


def fffd_in_name(data: bytes) -> bool:
    """A genuine U+FFFD inside an element or attribute name.

    Decodes UTF-8 strictly: a broken byte sequence that ``errors="replace"``
    would turn into U+FFFD does not count. Comments, CDATA, processing
    instructions and doctypes are skipped; only opening and closing tags are
    searched, and only in their element and attribute name tokens.
    """
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if FFFD_NAME.decode() not in decoded:
        return False
    body = decoded
    for kind, end in (
        ("<!--", "-->"), ("<![CDATA[", "]]>"), ("<?", "?>"), ("<!DOCTYPE", ">"),
    ):
        while True:
            begin = body.find(kind)
            if begin < 0:
                break
            stop = body.find(end, begin)
            stop = len(body) if stop < 0 else stop + len(end)
            body = body[:begin] + body[stop:]
    replacement = FFFD_NAME.decode()
    for tag in body.split("<")[1:]:
        tokens = tag.split(">")[0].split()
        if not tokens:
            continue
        # Opening tag: every token holds an element or attribute name.
        # Closing tag: the single token is the element name.
        if any(replacement in token.split("=")[0] for token in tokens):
            return True
    return False


def known_difference(case: Case, reference: "Result", actual: "Result") -> bool:
    """Whether a mismatch matches a difference documented in known-differences.md.

    Signatures (each cites the file):
    - declared encoding outside the collector's allowlist: the reference
      accepts (status 0) while the candidate rejects with
      `unsupported encoding` (status 2) — "XML" section, lines 19-21;
    - a genuine U+FFFD inside an element or attribute name: the reference
      rejects the document as invalid XML (status 2) while the candidate
      accepts (status 0) — "XML" section, lines 16-17 (Saxes fifth-edition
      name ranges vs Expat's older name tables).
    Only these directions are documented; anything else is a new mismatch.
    """
    if reference.status == 0 and actual.status == 2 and b"unsupported encoding" in actual.stderr:
        for data in case.files.values():
            head = data[:256].decode("latin-1", errors="replace")
            marker = 'encoding="'
            if marker in head:
                name = head.split(marker)[1].split('"')[0]
                if name.lower() in UNSUPPORTED_ENCODINGS:
                    return True
    if reference.status == 2 and actual.status == 0 and b"invalid XML" in reference.stderr:
        if any(fffd_in_name(data) for data in case.files.values()):
            return True
    return False


def run_case(case: Case) -> tuple[str, str] | tuple[None, None]:
    """Return (None, None) on parity, a label and a reason otherwise.

    Labels: "known" (documented difference), "new" (unexplained mismatch),
    "failure" (a collector process could not run at all).
    The reference decides acceptance. Accepted cases inherit the reference's
    numeric outputs as the expectation, so the candidate is checked against the
    full parity rule (status, output bytes, markdown, warnings, diagnostics).
    """
    try:
        reference = invoke(case, REFERENCE)
    except AssertionError as error:
        return "failure", f"reference invocation: {error}: {describe_invoke(case, REFERENCE)}"
    try:
        actual = invoke(case, CLI)
    except AssertionError as error:
        return "failure", f"candidate invocation: {error}: {describe_invoke(case, CLI)}"
    if reference.status == 0:
        try:
            values = parse_output(case, reference.output) if reference.output else {}
            if reference.output and not values:
                return "new", "reference produced no output"
            case = replace(case, expected=tuple(values[key].decode() for key in KEYS) if values else ZERO)
        except AssertionError:
            return "new", "reference output unreadable"
    elif reference.status != 2:
        return "new", f"reference status {reference.status}"
    try:
        check_case(case, reference, actual, CLI)
        return None, None
    except AssertionError as mismatch:
        reason = mismatch.args[0] if mismatch.args else str(mismatch)
        if known_difference(case, reference, actual):
            signature = "known-encoding" if reference.status == 0 else "known-name"
            return signature, reason
        return "new", reason


def describe_invoke(case: Case, command: list[str]) -> str:
    """Short stderr of a failed invocation, for failure reporting."""
    try:
        result = invoke(case, command)
        return result.stderr[:200].decode(errors="replace").strip()
    except AssertionError as error:
        return str(error)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--count", type=int, default=10_000)
    parser.add_argument("--start", type=int, default=0, help="skip cases before this index")
    parser.add_argument("--strict", action="store_true",
                        help="count known documented differences as failures too")
    parser.add_argument("--list", action="store_true", help="print case names only")
    args = parser.parse_args()

    cases = generate(args.seed, args.start + args.count)[args.start:]
    if args.list:
        for case in cases:
            print(case.name)
        return 0

    counts = {"known-encoding": 0, "known-name": 0, "new": 0, "failure": 0}
    checked = 0
    for case in cases:
        label, reason = run_case(case)
        checked += 1
        if label:
            counts[label] += 1
            stream = sys.stderr if label in ("new", "failure") else sys.stdout
            print(f"{label.upper()} {case.name}: {reason}", file=stream)
    known = counts["known-encoding"] + counts["known-name"]
    print(f"fuzz: {checked} cases, known: {known} "
          f"(encoding: {counts['known-encoding']}, name: {counts['known-name']}), "
          f"new: {counts['new']}, failures: {counts['failure']} (seed={args.seed})")
    return 1 if counts["new"] or counts["failure"] or (args.strict and known) else 0


if __name__ == "__main__":
    sys.exit(main())
