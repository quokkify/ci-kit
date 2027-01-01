"""Compare fresh JUnit fixtures against the shipped Action without runner credentials."""

import argparse
import os
import shutil
import statistics
import subprocess
import time
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator


ROOT = Path(__file__).resolve().parents[2]
REFERENCE = [sys.executable, "-I", str(ROOT / "actions/junit-step-summary/junit_step_summary.py")]
CLI = [shutil.which("node") or "node", str(ROOT / "packages/cli/dist/main.js"), "junit", "summary", "--format", "github"]
DEFAULTS = {
    "FAIL_ON_MISSING": "false",
    "JUNIT_PATHS": "test-results/**/*.xml",
    "LEGACY_CWD": "",
    "LEGACY_VARIANT": "",
    "MAX_FILE_BYTES": "10485760",
    "MAX_FILES": "200",
    "MAX_DEPTH": "64",
    "MAX_SCAN_ENTRIES": "100000",
    "MAX_TOTAL_BYTES": "52428800",
    "TITLE": "Test results",
    "WORKING_DIRECTORY": ".",
}
KEYS = ("files", "tests", "passed", "failures", "errors", "skipped", "duration", "has-failures")
ONE = ("1", "1", "1", "0", "0", "0", "0", "false")
TWO = ("2", "2", "2", "0", "0", "0", "0", "false")
ZERO = ("0", "0", "0", "0", "0", "0", "0", "false")
REPORT = b'<testsuite tests="1"/>'
FILE = "test-results/junit.xml"
PAIR = {FILE: REPORT, "test-results/other.xml": REPORT}
WARNING = b"::warning::No regular JUnit XML files matched junit-paths\n"


@dataclass(frozen=True)
class Case:
    name: str
    files: dict[str, bytes]
    expected: tuple[str, ...] | None = None  # None means input rejection.
    inputs: dict[str, str] = field(default_factory=dict)
    error: bytes = b""
    links: bool = False
    codec_error: bytes = b""


MIXED = Case(
    "mixed",
    {
        "results/cases.xml": b"""<testsuite>
            <testcase time="1"/>
            <testcase time="2"><failure/></testcase>
            <testcase time="3"><error/></testcase>
            <testcase time="4"><skipped/></testcase>
        </testsuite>""",
        "results/summary.xml": b'<testsuites tests="2" failures="0" errors="0" skipped="1" time="0.5"/>',
    },
    ("2", "6", "2", "1", "1", "2", "10.5", "true"),
    {"TITLE": "Portable test summary", "JUNIT_PATHS": "./results/**/*.xml"},
)
INVALID = Case("invalid-count", {FILE: b'<testsuite tests="-1"/>'}, error=b"non-negative integer")


def cases() -> Iterator[Case]:
    yield MIXED
    nested = b"""<testsuites xmlns="urn:junit"><testsuite>
        <testsuite tests="2" failures="1" time="1.25"><testcase time="999"/></testsuite>
        <testsuite tests="3" errors="1" disabled="1" time="2.75"/>
    </testsuite></testsuites>"""
    yield Case("nested", {FILE: nested}, ("1", "5", "2", "1", "1", "1", "4", "true"))
    yield Case("optional", {}, ZERO)
    yield Case("required", {}, inputs={"FAIL_ON_MISSING": "true"}, error=b"no regular JUnit")
    yield INVALID
    yield Case("excess", {FILE: b'<testsuite tests="1" failures="2"/>'}, error=b"exceeds tests")
    yield Case("exponent", {FILE: b'<testsuite tests="1" time="1e100000000"/>'}, error=b"at most")
    yield Case("malformed", {**PAIR, "test-results/z.xml": b"<testsuite"}, error=b"invalid XML")
    dtd = '<!DOCTYPE testsuite [<!ENTITY x "expanded">]><testsuite tests="0"/>'
    for encoding in ("utf-8", "utf-16"):
        yield Case(f"dtd-{encoding}", {FILE: dtd.encode(encoding)}, error=b"DTD and entity")
    yield Case(
        "hostile",
        {"test-results/evil\n::error::pwned 100%/junit.xml": b"<testsuite"},
        error=b"evil%0A::error::pwned 100%25",
    )
    # Each input attribute is capped at 12 digits. Aggregate across sibling suites.
    huge = b'<testsuite tests="999999999999"/>' * 9009
    total = str(999999999999 * 9009)
    fractions = b'<testsuite tests="0" time="0.1"/><testsuite tests="0" time="0.200000000000000001"/>'
    yield Case(
        "precision",
        {FILE: b"<testsuites>" + huge + fractions + b"</testsuites>"},
        ("1", total, total, "0", "0", "0", "0.300000000000000001", "false"),
    )
    yield from declaration_cases()
    yield from encoding_cases()
    yield from collector_cases()
    yield from scan_cases()
    yield from legacy_cases()


def declaration_cases() -> Iterator[Case]:
    for encoding in ("utf-8", "utf-16"):
        for space in ("\f", "\v", "\xa0", "\u2028", "\u3000", "\ufeff"):
            for position in ("version", "encoding"):
                before, after = (space, " ") if position == "version" else (" ", space)
                declared = "x-unknown" if encoding == "utf-8" else "shift_jis"
                xml = f'<?xml{before}version="1.0"{after}encoding="{declared}"?><testsuite tests="1"/>'
                yield Case(f"space-{encoding}-{position}-{ord(space)}", {FILE: xml.encode(encoding)},
                           error=b"invalid XML")
        valid = ("1.0", "1.1", "2.0", "1", "1.", ".1", "1_0", "1-0", "", "aZ9-._", "1" * 10000)
        invalid = (" ", "1 0", "1.0 ", "é", "1:0")
        for i, version in enumerate(valid + invalid):
            xml = f'<?xml version="{version}"?><testsuite tests="1"/>'
            yield Case(f"version-{encoding}-{i}", {FILE: xml.encode(encoding)},
                       ONE if version in valid else None, error=b"invalid XML")

    for declared, encoding, accepted in (("ISO-8859-1", "latin1", True), ("UTF-16LE", "utf-16le", True),
                                         ("UTF-16BE", "utf-16be", True), ("UTF-16", "utf-16", True),
                                         ("UTF-8", "utf-8", False), ("latin1", "latin1", False),
                                         ("cp1252", "cp1252", False)):
        for char in ("\u00aa", "\u00b5", "\u00ba"):
            xml = (f'<?xml version="2.0" encoding="{declared}"?>'
                   f'<testsuite tests="1" {char}="x" a{char}="y">'
                   f'<?{char} data?><{char}><a{char}/></{char}></testsuite>')
            yield Case(f"name-{declared}-{ord(char)}", {FILE: xml.encode(encoding)},
                       ONE if accepted else None, error=b"invalid XML")


def encoding_cases() -> Iterator[Case]:
    fixtures = Path(__file__).parent / "fuzz/cases"
    for name, expected in (("cp1252-accepted", ONE), ("fffd-name-rejected", None)):
        yield Case(name, {FILE: (fixtures / name / "junit.xml").read_bytes()}, expected, error=b"invalid XML")
    for declared, error in (("shift_jis", b"ValueError"), ("utf-7", b"ValueError"),
                            ("x-unknown", b"LookupError"), ("base64", b"LookupError"),
                            ("idna", b"UnicodeError"), ("punycode", b"ValueError"),
                            ("cseuckr", b"ValueError"), ("cp00858", b"LookupError")):
        xml = f'<?xml version="1.0" encoding="{declared}"?><testsuite tests="1"/>'
        yield Case("codec-" + declared, {FILE: xml.encode()}, codec_error=error)
    for declared, byte, ok in (("cp1252", 0x81, False), ("cp1253", 0x81, False),
                               ("WiNdOwS--1252", 0x92, True), ("cp437", 0x81, True),
                               ("windows-874", 0xA1, True), ("cp037", 65, False), ("cp864", 65, False), ("hz", 126, False),
                               ("iso.8859.1", 0x80, True), ("utf_8", 0x81, False)):
        prefix = f'<?xml version="1.0" encoding="{declared}"?><testsuite tests="1">'
        yield Case("byte-" + declared, {FILE: prefix.encode() + bytes([byte]) + b"</testsuite>"},
                   ONE if ok else None, error=b"invalid XML")
    for token in ('<a:1x/>', '<x a:1x="1"/>'):
        xml = f'<testsuite xmlns:a="urn:a" tests="1">{token}</testsuite>'
        yield Case("invalid-local-" + token, {FILE: xml.encode()}, error=b"invalid XML")
    yield Case("invalid-declaration", {FILE: b'<?xml encoding="unknown"?><testsuite tests="1"/>'},
               error=b"invalid XML")
    for i, (name, ok) in enumerate((("é", True), ("a\u0300", True), ("\u0300", False),
                                    ("\u037f", False), ("a\ufffd", False), ("\U00010000", False))):
        for kind, token in (("element", f"<{name}/>"), ("attr", f'<x {name}="1"/>'),
                            ("pi", f"<?{name} info?>"), ("prefix", f'<{name}:x xmlns:{name}="urn:a"/>')):
            xml = f'<testsuite tests="1">{token}</testsuite>'
            yield Case(f"xml-name-{kind}-{i}", {FILE: xml.encode()}, ONE if ok else None, error=b"invalid XML")

    for marker in ("<!DOCTYPE", "<!ENTITY"):
        for context, text in (("comment", f"<!-- {marker} -->"), ("cdata", f"<![CDATA[{marker}]]>")):
            xml = f'<testsuite tests="1">{text}</testsuite>'
            yield Case(f"wide-{context}-{marker}", {FILE: xml.encode("utf-16")}, ONE)
            yield Case(f"ascii-{context}-{marker}", {FILE: xml.encode()}, error=b"DTD and entity")
    for declared, encoding, content, ok in (
        ("UTF-8", "utf-8-sig", "é", True),
        ("UTF-16", "utf-16", "é", True),
        ("UTF-16LE", "utf-16le", "é", True),
        ("UTF-16BE", "utf-16be", "é", True),
        ("UTF-16LE", "utf-16be", "x", False),
        ("UTF-8", "utf-16", "x", False),
        ("UTF-8", "utf-16le", "x", False),
        ("UTF-16", "utf-8-sig", "x", False),
        ("utf8", "utf-8", "ascii", True),
        ("utf8", "utf-8", "é", False),
        ("us-ascii", "utf-8", "ascii", True),
        ("US-ASCII", "latin-1", "é", False),
        ("latin-1", "latin-1", "é", True),
        ("ISO-8859-1", "latin-1", "é", True),
    ):
        xml = f'<?xml version="1.0" encoding="{declared}"?><testsuite tests="1">{content}</testsuite>'
        yield Case(f"declaration-{declared}-{encoding}-{ok}", {FILE: xml.encode(encoding)},
                   ONE if ok else None, error=b"invalid XML")
    # 0x85 maps to whitespace in ISO-8859-1 and an ellipsis in Windows-1252.
    yield Case("latin1-nel", {FILE: b'<?xml version="1.0" encoding="ISO-8859-1"?><testsuite tests="1" time="\x850"/>'}, ONE)
    yield Case("invalid-byte", {FILE: b'<testsuite tests="1">\xff</testsuite>'}, error=b"invalid XML")
    yield Case("xml-1.0-chars", {FILE: b'<?xml version="1.1"?><testsuite tests="1">&#1;</testsuite>'},
               error=b"invalid XML")
    yield Case("duration-nel", {FILE: b'<testsuite tests="1" time="&#x85;0"/>'}, ONE)
    yield Case("duration-bom", {FILE: b'<testsuite tests="1" time="&#xfeff;0"/>'}, error=b"finite non-negative")
    yield Case("pattern-bom", {FILE: REPORT}, ZERO, {"JUNIT_PATHS": "\ufeff" + FILE})
    yield Case("pattern-separator", {FILE: REPORT}, ONE, {"JUNIT_PATHS": "\x1f" + FILE + "\x1f"})
    yield Case("terminal-lf", {"test-results/a\nb.xml": REPORT}, ZERO, {"JUNIT_PATHS": "test-results/**"})
    yield Case("terminal-lf-retry", {"a/x\ny/a/file.xml": REPORT}, ONE, {"JUNIT_PATHS": "**/a/**"})
    yield Case("nonterminal-lf", {"test-results/a\nb/file.xml": REPORT}, ONE)
    if sys.platform.startswith("linux"):
        yield Case("raw-file", {"test-results/\udcff.xml": REPORT, "test-results/\ufffd.xml": REPORT}, TWO)
        yield Case("raw-directory", {"test-results/\udcfe/a\udc80.xml": REPORT}, ONE,
                   {"JUNIT_PATHS": "test-results/?/a?.xml"})
        yield Case("raw-diagnostic", {"test-results/\udcfe/bad.xml": b"<testsuite/>"}, error=b"no testcase")
        yield Case("raw-sort", {"test-results/\udcff.xml": b"<testcase/>",
                                "test-results/\ufffd.xml": b"<testsuite/>"}, error=b"root element")


def collector_cases() -> Iterator[Case]:
    for name, xml, error in (
        ("wrong-root", '<testcase/>', b"root element"),
        ("empty-suite", '<testsuites/>', b"no testcase"),
        ("duplicate", '<testsuite tests="1" tests="2"/>', b"duplicate attribute"),
        ("trailing-text", '<testsuite tests="1"/>junk', b"junk after document"),
        ("two-roots", '<testsuite tests="1"/><testsuite/>', b"junk after document"),
        ("namespace", '<x:testsuite/>', b"unbound prefix"),
        ("empty-document", '', b"no element"),
        ("mismatched", '<testsuite></suite>', b"mismatched tag"),
        ("unbound-entity", '<testsuite>&external;</testsuite>', b"undefined entity"),
        ("entity-declaration", '<!ENTITY x "x"><testsuite/>', b"DTD and entity"),
        ("disabled-excess", '<testsuite tests="1" disabled="1" skipped="1"/>', b"exceeds tests"),
        ("large-count", '<testsuite tests="1000000000000"/>', b"non-negative integer"),
        ("non-ascii-count", '<testsuite tests="١"/>', b"non-negative integer"),
        ("case-time", '<testsuite><testcase time="bad"/></testsuite>', b"testcase time"),
    ):
        yield Case(name, {FILE: xml.encode()}, error=error)
    yield Case("decimal-digits", {FILE: '<testsuite tests="1" time="١.٥"/>'.encode()},
               ("1", "1", "1", "0", "0", "0", "1.5", "false"))
    for i, value in enumerate(("-1", "NaN", "Infinity", "315576001", "0e10", "1e-19", "0" * 65, "1.2.3",
                               "1e9999999999999999999", "-1e-9999999999999999999")):
        yield Case(f"time-{i}", {FILE: f'<testsuite tests="1" time="{value}"/>'.encode()}, error=b"time")
    xml = """<j:testsuite xmlns:j="urn:junit">
        <testcase status="disabled" time="1e-2"><failure/><error/></testcase>
        <group><testcase status="NotRun" time=".2"/></group>
        <testcase status="skipped"><failure/></testcase>
        <testcase><system-out><![CDATA[<failure/>]]></system-out></testcase>
    </j:testsuite>"""
    yield Case("case-priority", {FILE: xml.encode("utf-16")}, ("1", "4", "1", "1", "1", "1", "0.21", "true"))
    yield Case("canonical-priority", {FILE: b'<testsuite tests="1"><testcase time="bad"/></testsuite>'}, ONE)
    yield Case("child-priority", {FILE: b'<testsuites><testcase time="bad"/>' + REPORT + b'</testsuites>'}, ONE)
    yield Case("rounding", {FILE: b'<testsuites>' + b'<testsuite tests="1" time="315576000.000000000000000000"/>' * 32
               + b'<testsuite tests="0" time="1.5e-17"/></testsuites>'},
               ("1", "32", "32", "0", "0", "0", "10098432000.00000000000000002", "false"))
    for name, value in (("MAX_DEPTH", "257"), ("MAX_FILES", "0"), ("MAX_TOTAL_BYTES", "1e2"),
                        ("MAX_FILE_BYTES", "-1"), ("MAX_SCAN_ENTRIES", "1000001"),
                        ("TITLE", "bad\nline"), ("FAIL_ON_MISSING", "yes")):
        yield Case("invalid-" + name, {FILE: REPORT}, inputs={name: value},
                   error=name.lower().replace("_", "-").encode())
    yield Case("unicode-question", {"test-results/🦆.xml": REPORT}, ONE, {"JUNIT_PATHS": "test-results/?.xml"})
    yield Case("terminal-globstar", {FILE: REPORT}, ONE, {"JUNIT_PATHS": "test-results/**"})
    yield Case("multiple-plans", {**PAIR, "test-results/a/b.xml": REPORT},
               ("3", "3", "3", "0", "0", "0", "0", "false"),
               {"JUNIT_PATHS": "test-results/*.xml\ntest-results/a/**/*.xml"})
    yield Case("missing-prefix", {FILE: REPORT}, ONE, {"JUNIT_PATHS": "missing/*.xml\n" + FILE})


def scan_cases() -> Iterator[Case]:
    single = {FILE: REPORT}
    yield Case("traversal", {}, inputs={"JUNIT_PATHS": "../outside.xml"}, error=b"traversal")
    yield Case("cwd-traversal", {}, inputs={"WORKING_DIRECTORY": ".."}, error=b"traversal")
    yield Case("symlinks", single, ONE, links=True)
    yield Case("linked-prefix", single, inputs={"JUNIT_PATHS": "test-results/linked-dir/*.xml"},
               error=b"Not a directory", links=True)
    yield Case("linked-workdir", single, inputs={"WORKING_DIRECTORY": "test-results/linked-dir"},
               error=b"Not a directory", links=True)
    yield Case("missing-workdir", {}, inputs={"WORKING_DIRECTORY": "absent"}, error=b"No such file")
    yield Case("file-prefix", single, inputs={"JUNIT_PATHS": FILE + "/*.xml"}, error=b"Not a directory")
    yield Case("working-directory", {"app/" + FILE: REPORT}, ONE, {"WORKING_DIRECTORY": "app"})
    limits = {
        "MAX_FILES": 2,
        "MAX_FILE_BYTES": len(REPORT),
        "MAX_TOTAL_BYTES": len(REPORT) * 2,
        "MAX_SCAN_ENTRIES": 2,
        "MAX_DEPTH": 1,
    }
    yield Case("at-limits", PAIR, TWO, {key: str(value) for key, value in limits.items()})
    for key, limit in limits.items():
        name = key.lower().replace("_", "-")
        files = {"test-results/unit/junit.xml": REPORT} if key == "MAX_DEPTH" else PAIR
        yield Case(name, files, inputs={key: str(max(1, limit - 1))}, error=name.encode())
    yield Case(
        "overlap", {"test-results/unit/junit.xml": REPORT}, ONE,
        {"JUNIT_PATHS": "test-results/**/*.xml\ntest-results/unit/*.xml", "MAX_SCAN_ENTRIES": "2"},
    )
    yield Case("static-depth", {"test-results/unit/junit.xml": REPORT},
               inputs={"MAX_DEPTH": "1", "JUNIT_PATHS": "test-results/unit/*.xml"},
               error=b"static prefix exceeds max-depth")
    yield Case("prefix-pruning", {**single, "other/" + "a/" * 80 + FILE: REPORT}, ONE,
               {"MAX_SCAN_ENTRIES": "1"})
    yield Case("mixed-depth", {**single, "recursive/nested/result.xml": REPORT}, TWO,
               {"JUNIT_PATHS": "test-results/*.xml\nrecursive/**/*.xml", "MAX_SCAN_ENTRIES": "3"})
    yield Case("finite-pruning", {**single, "test-results/unit/deep/report.xml": REPORT}, ONE,
               {"JUNIT_PATHS": "test-results/*.xml", "MAX_DEPTH": "1"})
    deep = {"test-results/" + "a/" * 40 + "junit.xml": REPORT}
    yield Case("collapsed", deep, ONE, {"JUNIT_PATHS": "test-results/" + "**/" * 30 + "*.xml"})
    yield Case("four-stars", deep, ONE, {"JUNIT_PATHS": "test-results/" + "**/a/" * 4 + "*.xml"})
    yield Case("64-patterns", single, ONE, {"JUNIT_PATHS": (FILE + "\n") * 64})
    padded = "./" * 501 + FILE
    yield Case("1024-characters", single, ONE, {"JUNIT_PATHS": padded})
    for name, pattern, message in (
        ("too-many", (FILE + "\n") * 65, b"64 entries"),
        ("too-long", "a" * 1025, b"1024 characters"),
        ("partial", "foo**bar/report.xml", b"complete path segment"),
        ("leading", "foo/**bar/report.xml", b"complete path segment"),
        ("five-stars", "test-results/" + "**/a/" * 5 + "*.xml", b"4 ** segments"),
        ("unsupported", "[abc].xml", b"wildcards"),
        ("empty", "\n", b"non-empty"),
    ):
        yield Case(name, single, inputs={"JUNIT_PATHS": pattern}, error=message)
    for depth in (128, 129):
        xml = b"<testsuite>" * depth + REPORT + b"</testsuite>" * depth
        yield Case(f"nesting-{depth}", {FILE: xml}, ONE if depth == 128 else None, error=b"nesting")


def legacy_cases() -> Iterator[Case]:
    files = {"app/" + FILE: REPORT, "app/test-results/e2e-junit.xml": b'<testsuite tests="2"/>'}
    legacy = {"LEGACY_CWD": "app", "LEGACY_VARIANT": "frontend-single"}
    yield Case("frontend", files, ONE, legacy)
    yield Case("backend", files, ("2", "3", "3", "0", "0", "0", "0", "false"),
               {**legacy, "LEGACY_VARIANT": "backend-pytest"})
    yield Case("playwright", files, ("1", "2", "2", "0", "0", "0", "0", "false"),
               {**legacy, "LEGACY_VARIANT": "e2e-playwright"})
    for key in legacy:
        yield Case(f"missing-{key}", files, inputs={**legacy, key: ""}, error=b"together")
    for key in ("WORKING_DIRECTORY", "JUNIT_PATHS"):
        yield Case(f"conflict-{key}", files, inputs={**legacy, key: "app"}, error=b"combined")
    yield Case("unsupported-variant", files, inputs={**legacy, "LEGACY_VARIANT": "other"}, error=b"variant")


@dataclass(frozen=True)
class Result:
    status: int
    output: bytes
    summary: bytes
    stdout: bytes
    stderr: bytes
    elapsed_ms: float


def invoke(case: Case, command: list[str]) -> Result:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        workspace = root / "workspace"
        workspace.mkdir()
        (root / "outside.xml").write_bytes(b"invalid outside report")
        for name, data in case.files.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if case.links:
            reports = workspace / "test-results"
            (reports / "linked.xml").symlink_to(root / "outside.xml")
            (reports / "linked-dir").symlink_to(root, target_is_directory=True)
        output = root / "output"
        summary = root / "summary"
        output.touch()
        summary.touch()
        env = {
            "PATH": os.environ["PATH"],
            **DEFAULTS,
            **case.inputs,
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        if command == CLI:
            env["PATH"] = ""  # Node is absolute. No interpreter lookup in the candidate.
        try:
            started = time.monotonic_ns()
            proc = subprocess.run(command, cwd=workspace, env=env, capture_output=True, timeout=30)
            elapsed_ms = (time.monotonic_ns() - started) / 1_000_000
            prefix = os.fsencode(root) + b"/"
            return Result(
                proc.returncode, output.read_bytes(), summary.read_bytes(),
                proc.stdout.replace(prefix, b"<root>/"), proc.stderr.replace(prefix, b"<root>/"), elapsed_ms,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise AssertionError(f"{case.name}: invocation") from None


def require(case: Case, condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(f"{case.name}: {label}")


def parse_output(case: Case, data: bytes) -> dict[str, bytes]:
    values = {}
    for line in data.removesuffix(b"\n").split(b"\n"):
        raw, separator, value = line.partition(b"=")
        key = raw.decode("ascii", errors="replace")
        require(case, bool(separator) and key in KEYS and key not in values, "keys")
        values[key] = value
    require(case, set(values) == set(KEYS), "keys")
    return values


def same_diagnostic(expected: bytes, actual: bytes) -> bool:
    # Preserve the source and category. Only the XML parser's detail may vary.
    prefix, marker, _ = expected.rpartition(b": invalid XML: ")
    if not marker:
        return expected == actual
    detail = actual.removeprefix(prefix + marker)
    return (detail != actual and detail.endswith(b"\n") and bool(detail.strip())
            and detail.count(b"\n") == 1 and b"\r" not in detail)


def compare_case(case: Case, candidate: list[str]) -> None:
    check_case(case, invoke(case, REFERENCE), invoke(case, candidate), candidate)


def codec_category(result: Result) -> bytes:
    if result.status == 1 and result.stderr.startswith(b"Traceback (most recent call last):"):
        for line in reversed(result.stderr.splitlines()):
            category, sep, _ = line.partition(b": ")
            if sep and category in (b"ValueError", b"LookupError", b"UnicodeError", b"UnicodeDecodeError"):
                return category
    return b""


def check_case(case: Case, reference: Result, actual: Result, candidate: list[str]) -> None:
    if case.codec_error:
        require(case, codec_category(reference) == case.codec_error, "reference codec error")
        require(case, actual.status == 1, "codec status")
        for result in (reference, actual):
            require(case, not result.output and not result.summary and not result.stdout, "codec writes")
        diagnostic = reference.stderr if candidate == REFERENCE else case.codec_error + b": cannot decode XML encoding\n"
        require(case, actual.stderr == diagnostic, "codec diagnostics")
        return
    require(case, reference.status == (2 if case.expected is None else 0), "reference status")
    require(case, actual.status == reference.status, "status")
    if case.expected is None:
        require(case, not reference.output and not reference.summary, "reference writes")
        require(case, not actual.output and not actual.summary, "writes")
        require(case, case.error in reference.stderr and reference.stderr.count(b"\n") == 1,
                "reference diagnostics")
        require(case, not reference.stdout and not actual.stdout and same_diagnostic(reference.stderr, actual.stderr),
                "diagnostics")
        return

    expected = parse_output(case, reference.output)
    values = parse_output(case, actual.output)
    for key, value in zip(KEYS, case.expected, strict=True):
        require(case, expected[key] == value.encode(), f"reference {key}")
        require(case, values[key] == expected[key], key)
    require(case, actual.output == reference.output, "output bytes")
    title = case.inputs.get("TITLE", DEFAULTS["TITLE"])
    suffix = " (failures)" if expected["has-failures"] == b"true" else ""
    row = "| " + " | ".join(case.expected[:-1]) + "s |\n"
    require(case, reference.summary.startswith(f"### {title}{suffix}\n".encode()), "reference title")
    require(case, reference.summary.endswith(row.encode()), "reference summary")
    require(case, actual.summary == reference.summary, "summary")
    require(case, not reference.stderr, "reference diagnostics")
    if case.expected == ZERO:
        require(case, reference.stdout == WARNING, "reference warning")
        # The CLI routes the Action warning to stderr; the Action prints to stdout.
        streams = (WARNING, b"") if candidate == REFERENCE else (b"", WARNING)
        require(case, (actual.stdout, actual.stderr) == streams, "warning")
    else:
        require(case, not actual.stderr and actual.stdout in (b"", reference.stdout), "diagnostics")


def measure() -> int:
    xml = b"<testsuite>" + b"<testcase/>" * 100 + b"</testsuite>"
    corpus = Case("timing", {f"test-results/{i}.xml": xml for i in range(100)})
    commands = [("reference", REFERENCE), ("node", CLI)]
    timings: dict[str, list[float]] = {name: [] for name, _ in commands}
    for _ in range(6):
        for name, command in commands:
            result = invoke(corpus, command)
            require(corpus, result.status == 0, "timed process failed")
            require(corpus, parse_output(corpus, result.output)["passed"] == b"10000", "timed count")
            timings[name].append(result.elapsed_ms)
        commands.reverse()
    for name, samples in timings.items():
        print(f"{name}: first={samples[0]:.1f}ms warm median={statistics.median(samples[1:]):.1f}ms")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true", help="compare process timings")
    mode.add_argument("--self-check", action="store_true", help="use Python as both commands")
    mode.add_argument("--bundle", type=Path, help="run a standalone ESM file instead of the workspace CLI")
    args = parser.parse_args()
    if args.bundle:
        # Deny child processes even by absolute path, including /usr/bin/python3.
        CLI[1:2] = ["--permission", "--allow-fs-read=*", "--allow-fs-write=*", str(args.bundle.resolve(strict=True))]
    if args.measure:
        return measure()
    candidate = REFERENCE if args.self_check else CLI
    failures = 0
    count = 0
    for case in cases():
        count += 1
        try:
            compare_case(case, candidate)
        except AssertionError as mismatch:
            print(mismatch, file=sys.stderr)
            failures += 1
    print(f"JUnit comparison: {count} cases, {failures} mismatches")
    return int(not count or failures > 0)


if __name__ == "__main__":
    sys.exit(main())
