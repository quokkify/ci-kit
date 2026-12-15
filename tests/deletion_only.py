"""Check that a template update diff only deletes what the 5.0.0 cleanup removes.

Usage: git diff <before>..<after> | python tests/deletion_only.py --from v4.6.1 --to v5.0.0
Prints one violation per line and exits 1 when there is any.
"""

from __future__ import annotations

import argparse
import fnmatch
import sys
from collections import Counter
from dataclasses import dataclass, field

ALLOWED_DELETED_FILES = frozenset({".github/scripts/enrich_release_notes.py"})
REMOVAL_ONLY_FILES = frozenset({".github/workflows/copier-update.yml", "docs/ci-kit.md"})
ANSWERS_PATTERN = ".copier-answers.*.yml"
ANSWERS_IGNORED = ("_commit:", "toolkit_version:")
ANSWERS_REMOVABLE = ("release_flow:",)
_PLACEHOLDER = "\x00REF\x00"


@dataclass
class _FileDiff:
    path: str
    status: str = "modified"
    detail: str = ""
    lines: list[tuple[str, str]] = field(default_factory=list)


def _header_path(header: str) -> str:
    rest = header[len("diff --git "):]
    half = (len(rest) - 1) // 2
    if rest[:half].startswith("a/") and rest[half + 1:].startswith("b/") and rest[2:half] == rest[half + 3:]:
        return rest[half + 3:]
    if " b/" in rest:
        return rest.rsplit(" b/", 1)[1]
    raise ValueError(f"cannot read the path of: {header}")


def _parse(diff: str) -> list[_FileDiff]:
    files: list[_FileDiff] = []
    current: _FileDiff | None = None
    in_hunk = False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            current = _FileDiff(_header_path(line))
            files.append(current)
            in_hunk = False
            continue
        if current is None:
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        if in_hunk:
            if line.startswith("+") or line.startswith("-"):
                current.lines.append((line[0], line[1:]))
            continue
        if line.startswith("new file mode"):
            current.status = "added"
        elif line.startswith("deleted file mode"):
            current.status = "deleted"
        elif line.startswith("rename from ") or line.startswith("copy from "):
            current.status = line.split(" ", 1)[0] + "d"
            current.detail = line.split(" from ", 1)[1]
        elif line.startswith("rename to ") or line.startswith("copy to "):
            current.path = line.split(" to ", 1)[1]
        elif line.startswith("old mode ") and current.status == "modified":
            current.status = "mode"
        elif line.startswith("Binary files ") and current.status == "modified":
            current.status = "binary"
    return files


def _leftovers(lines: list[tuple[str, str]], normalise) -> list[tuple[str, str]]:
    keys = [(sign, normalise(text)) for sign, text in lines]
    removed = Counter(key for sign, key in keys if sign == "-")
    added = Counter(key for sign, key in keys if sign == "+")
    budget = {"-": removed & added, "+": removed & added}
    result: list[tuple[str, str]] = []
    for (sign, key), (_, text) in zip(keys, lines):
        if budget[sign][key] > 0:
            budget[sign][key] -= 1
            continue
        result.append((sign, text))
    return result


def deletion_only_violations(diff: str, *, from_ref: str, to_ref: str) -> list[str]:
    def normalise(text: str) -> str:
        return text.replace(from_ref, _PLACEHOLDER).replace(to_ref, _PLACEHOLDER)

    violations: list[str] = []
    for file in _parse(diff):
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
        lines = file.lines
        if answers:
            lines = [(sign, text) for sign, text in lines if not text.startswith(ANSWERS_IGNORED)]
        for sign, text in _leftovers(lines, normalise):
            if sign == "-" and path in REMOVAL_ONLY_FILES:
                continue
            if sign == "-" and answers and text.startswith(ANSWERS_REMOVABLE):
                continue
            violations.append(f"{path}: {'removed' if sign == '-' else 'added'} {text}")
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="from_ref", required=True, help="the tag the consumer pins before the update")
    parser.add_argument("--to", dest="to_ref", required=True, help="the tag the consumer pins after the update")
    args = parser.parse_args(argv)
    violations = deletion_only_violations(sys.stdin.read(), from_ref=args.from_ref, to_ref=args.to_ref)
    for violation in violations:
        print(violation)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
