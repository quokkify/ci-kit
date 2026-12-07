"""Conventional-commit parsing for the release engine (Release Please 17.6.0 semantics)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

TAG_PATTERN = r"^v\d+\.\d+\.\d+$"
GENERATED_SUBJECT_PREFIX = "chore(release):"
MAIN_REF = "origin/main"

_SUBJECT = re.compile(
    r"^(?P<type>[A-Za-z][\w-]*)(?:\((?P<scope>[^()\r\n]*)\))?(?P<bang>!)?: (?P<summary>\S.*)$"
)
_PR_SUFFIX = re.compile(r"\(#(\d+)\)$")
_BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:\s*(.*)$")
_FOOTER_LINE = re.compile(r"^(?:BREAKING[ -]CHANGE|[A-Za-z][A-Za-z0-9-]*)(?::\s| #)")
_RELEASE_AS = re.compile(r"^release-as:\s*(\S+)\s*$", re.IGNORECASE)
_RELEASE_PLEASE_COMMIT = re.compile(
    r"^chore(?:\([^)]*\))?: release(?: \S+)? v?\d+\.\d+\.\d+(?: \(#\d+\))?$"
)


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    body: str
    type: str | None
    scope: str | None
    breaking: bool
    breaking_notes: tuple[str, ...]
    pr: int | None
    release_as: str | None


def _breaking_notes(body: str) -> tuple[str, ...]:
    notes: list[str] = []
    lines = body.splitlines()
    for index, line in enumerate(lines):
        match = _BREAKING_FOOTER.match(line)
        if not match:
            continue
        parts = [match.group(1).strip()]
        for following in lines[index + 1:]:
            if not following.strip() or _FOOTER_LINE.match(following):
                break
            parts.append(following.strip())
        notes.append(" ".join(part for part in parts if part))
    return tuple(notes)


def _release_as(body: str) -> str | None:
    value = None
    for line in body.splitlines():
        match = _RELEASE_AS.match(line)
        if match:
            value = match.group(1)
    return value


def parse_commit(sha: str, subject: str, body: str) -> Commit:
    pr_match = _PR_SUFFIX.search(subject)
    pr = int(pr_match.group(1)) if pr_match else None
    release_as = _release_as(body)
    match = _SUBJECT.match(subject)
    if not match:
        return Commit(sha, subject, body, None, None, False, (), pr, release_as)
    notes = _breaking_notes(body)
    breaking = bool(match.group("bang")) or bool(notes)
    return Commit(sha, subject, body, match.group("type"), match.group("scope"), breaking, notes, pr, release_as)


def is_generated(subject: str) -> bool:
    return subject.startswith(GENERATED_SUBJECT_PREFIX) or bool(_RELEASE_PLEASE_COMMIT.match(subject))


def to_render_json(commits: Sequence[Commit]) -> list[dict[str, Any]]:
    return [
        {
            "sha": commit.sha,
            "subject": commit.subject,
            "type": commit.type,
            "scope": commit.scope,
            "breaking": commit.breaking,
            "breaking_notes": list(commit.breaking_notes),
            "pr": commit.pr,
        }
        for commit in commits
    ]
