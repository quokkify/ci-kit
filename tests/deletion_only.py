"""Check that a template update diff only deletes what the 5.0.0 cleanup removes.

Usage: git diff <before>..<after> | python tests/deletion_only.py --from v4.6.1 --to v5.0.0
Prints one violation per line and exits 1 when there is any, including for empty input.
"""

from __future__ import annotations

import argparse
import difflib
import fnmatch
import re
import sys
from dataclasses import dataclass, field

ALLOWED_DELETED_FILES = frozenset({".github/scripts/enrich_release_notes.py"})
REMOVAL_ONLY_FILES = frozenset({".github/workflows/copier-update.yml", "docs/ci-kit.md"})
ANSWERS_PATTERN = ".copier-answers.*.yml"
ANSWERS_IGNORED = ("_commit:", "toolkit_version:")
ANSWERS_REMOVABLE = "release_flow: branch"
_PLACEHOLDER = "\x00REF\x00"
_NO_NEWLINE = "\x00EOF\x00"
_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_EXTENDED_HEADERS = (
    "index ", "similarity index ", "dissimilarity index ", "new mode ", "--- ", "+++ ",
)
_ESCAPES = {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}


class DiffError(ValueError):
    pass


@dataclass
class _Line:
    sign: str
    text: str


@dataclass
class _FileDiff:
    path: str
    status: str = "modified"
    detail: str = ""
    hunks: list[list[_Line]] = field(default_factory=list)


def _unquote(text: str) -> tuple[str, str]:
    """Read one C-style quoted git path from the start of `text`; return it and the rest."""
    raw = bytearray()
    index = 1
    while index < len(text):
        char = text[index]
        if char == '"':
            return raw.decode("utf-8", "surrogateescape"), text[index + 1:]
        if char == "\\":
            following = text[index + 1:index + 2]
            if following in _ESCAPES:
                raw += _ESCAPES[following].encode()
                index += 2
                continue
            octal = text[index + 1:index + 4]
            if len(octal) == 3 and all(digit in "01234567" for digit in octal):
                raw.append(int(octal, 8))
                index += 4
                continue
            raise DiffError(f"cannot read the path of: {text}")
        raw += char.encode("utf-8", "surrogateescape")
        index += 1
    raise DiffError(f"cannot read the path of: {text}")


def _path(text: str, prefix: str = "") -> str:
    if text.startswith('"'):
        path, rest = _unquote(text)
        if rest:
            raise DiffError(f"cannot read the path of: {text}")
    else:
        path = text
    if not path.startswith(prefix):
        raise DiffError(f"cannot read the path of: {text}")
    return path[len(prefix):]


def _header_path(header: str) -> str:
    rest = header[len("diff --git "):]
    if rest.startswith('"'):
        _, second = _unquote(rest)
        if not second.startswith(" "):
            raise DiffError(f"cannot read the path of: {header}")
        return _path(second[1:], "b/")
    if rest.endswith('"') and ' "' in rest:
        return _path(rest[rest.rindex(' "') + 1:], "b/")
    half = (len(rest) - 1) // 2
    if rest[:half].startswith("a/") and rest[half + 1:].startswith("b/") and rest[2:half] == rest[half + 3:]:
        return rest[half + 3:]
    if " b/" in rest:
        return rest.rsplit(" b/", 1)[1]
    raise DiffError(f"cannot read the path of: {header}")


def _parse(diff: str) -> list[_FileDiff]:
    lines = diff.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    files: list[_FileDiff] = []
    current: _FileDiff | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        number = index + 1
        index += 1
        if line.startswith("diff --git "):
            current = _FileDiff(_header_path(line))
            files.append(current)
            continue
        if current is None:
            raise DiffError(f"no diff: line {number} is not part of a git diff, nothing was compared")
        match = _HUNK.match(line)
        if match:
            old_left = int(match.group(2) or "1")
            new_left = int(match.group(4) or "1")
            hunk: list[_Line] = []
            while old_left or new_left or (index < len(lines) and lines[index].startswith("\\")):
                if index >= len(lines):
                    raise DiffError(f"{current.path}: hunk at line {number} ends early")
                body = lines[index]
                index += 1
                sign, text = body[:1], body[1:]
                if sign == "\\":
                    if not hunk:
                        raise DiffError(f"{current.path}: marker without a line at line {index}")
                    hunk[-1].text += _NO_NEWLINE
                    continue
                if sign == " " and old_left and new_left:
                    old_left -= 1
                    new_left -= 1
                elif sign == "-" and old_left:
                    old_left -= 1
                elif sign == "+" and new_left:
                    new_left -= 1
                else:
                    raise DiffError(f"{current.path}: unexpected line {index} in the hunk at line {number}")
                hunk.append(_Line(sign, text))
            current.hunks.append(hunk)
            continue
        if line.startswith("new file mode"):
            current.status = "added"
        elif line.startswith("deleted file mode"):
            current.status = "deleted"
        elif line.startswith("rename from ") or line.startswith("copy from "):
            current.status = line.split(" ", 1)[0] + "d"
            current.detail = _path(line.split(" from ", 1)[1])
        elif line.startswith("rename to ") or line.startswith("copy to "):
            current.path = _path(line.split(" to ", 1)[1])
        elif line.startswith("old mode "):
            if current.status == "modified":
                current.status = "mode"
        elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            if current.status == "modified":
                current.status = "binary"
        elif not line.startswith(_EXTENDED_HEADERS):
            raise DiffError(f"{current.path}: unexpected line {number}: {_show(line)}")
    return files


def _show(text: str) -> str:
    suffix = ""
    if text.endswith(_NO_NEWLINE):
        text, suffix = text[: -len(_NO_NEWLINE)], " [no newline at end of file]"
    shown = "".join(char if char.isprintable() or char == "\t" else f"\\x{ord(char):02x}" for char in text)
    return shown + suffix


def _differences(old: list[str], new: list[str], removal_only: bool) -> list[tuple[str, int]]:
    """Positions of `old` (`-`) and `new` (`+`) items that break the rule for the file."""
    if removal_only:
        result: list[tuple[str, int]] = []
        cursor = 0
        for position, item in enumerate(new):
            try:
                cursor = old.index(item, cursor) + 1
            except ValueError:
                result.append(("+", position))
        return result
    if old == new:
        return []
    result = []
    for tag, old_start, old_end, new_start, new_end in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        result.extend(("-", position) for position in range(old_start, old_end))
        result.extend(("+", position) for position in range(new_start, new_end))
    return result


def _hunk_violations(path: str, hunk: list[_Line], normalise, answers: bool) -> list[str]:
    old = [line.text for line in hunk if line.sign in " -" and not (answers and _answers_allowed(line))]
    new = [line.text for line in hunk if line.sign in " +" and not (answers and _answers_allowed(line))]
    sides = {"-": old, "+": new}
    return [
        f"{path}: {'removed' if sign == '-' else 'added'} {_show(sides[sign][position])}"
        for sign, position in _differences(
            [normalise(text) for text in old], [normalise(text) for text in new], path in REMOVAL_ONLY_FILES
        )
    ]


def _answers_allowed(line: _Line) -> bool:
    if line.text.startswith(ANSWERS_IGNORED):
        return True
    return line.sign == "-" and line.text == ANSWERS_REMOVABLE


def deletion_only_violations(diff: str, *, from_ref: str, to_ref: str) -> list[str]:
    refs = re.compile(rf"(?:{re.escape(from_ref)}|{re.escape(to_ref)})(?![0-9A-Za-z_-]|\.[0-9A-Za-z])")

    def normalise(text: str) -> str:
        return refs.sub(_PLACEHOLDER, text)

    if not diff.strip():
        return ["empty diff: the update changed nothing"]
    try:
        files = _parse(diff)
    except DiffError as error:
        return [str(error)]
    violations: list[str] = []
    for file in files:
        path = file.path
        if file.status == "deleted":
            if path not in ALLOWED_DELETED_FILES:
                violations.append(f"{path}: deleted file")
            continue
        if file.status == "added":
            violations.append(f"{path}: added file")
            continue
        if file.status in ("renamed", "copied"):
            violations.append(f"{path}: {file.status} from {file.detail}")
            continue
        if file.status in ("mode", "binary"):
            violations.append(f"{path}: {file.status} change")
            continue
        answers = fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], ANSWERS_PATTERN)
        for hunk in file.hunks:
            violations.extend(_hunk_violations(path, hunk, normalise, answers))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="from_ref", required=True, help="the tag the consumer pins before the update")
    parser.add_argument("--to", dest="to_ref", required=True, help="the tag the consumer pins after the update")
    args = parser.parse_args(argv)
    diff = sys.stdin.buffer.read().decode("utf-8", "surrogateescape")
    violations = deletion_only_violations(diff, from_ref=args.from_ref, to_ref=args.to_ref)
    for violation in violations:
        print(violation.encode("utf-8", "backslashreplace").decode("utf-8"))
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
