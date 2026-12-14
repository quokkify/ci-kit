"""Conventional-commit parsing for the release engine (Release Please 17.6.0 semantics)."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ci_kit.release.errors import ReleaseError

if TYPE_CHECKING:
    from ci_kit.release.gh import Gh

TAG_PATTERN = r"^v\d+\.\d+\.\d+$"
GENERATED_SUBJECT_PREFIX = "chore(release):"
MAIN_REF = "origin/main"

_SUBJECT = re.compile(
    r"^(?P<type>[A-Za-z][\w-]*)(?:\((?P<scope>[^()\r\n]*)\))?(?P<bang>!)?: (?P<summary>\S.*)$"
)
_PR_SUFFIX = re.compile(r"\(#(\d+)\)$")
_BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:\s*(.*)$")
_FOOTER_LINE = re.compile(r"^(?:BREAKING[ -]CHANGE|[A-Za-z][A-Za-z0-9-]*)(?::\s| #)")
_CHERRY_PICK_TRAILER = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
_TAG_RE = re.compile(TAG_PATTERN, re.ASCII)
_LOG_FIELDS = 4
_RELEASE_AS = re.compile(r"^release-as:\s*(\S+)\s*$", re.IGNORECASE)
OVERRIDE_BEGIN = "BEGIN_COMMIT_OVERRIDE"
OVERRIDE_END = "END_COMMIT_OVERRIDE"
NESTED_COMMIT = "BEGIN_NESTED_COMMIT"
# A marker counts only alone on its line; whitespace around it (a CR included) is allowed.
_OVERRIDE_BEGIN_LINE = re.compile(rf"^[^\S\n]*{OVERRIDE_BEGIN}[^\S\n]*$", re.MULTILINE)
_OVERRIDE_END_LINE = re.compile(rf"^[^\S\n]*{OVERRIDE_END}[^\S\n]*$", re.MULTILINE)
# The characters JavaScript's String.prototype.trim removes (release-please trims the override with it).
_JS_WHITESPACE = " \t\n\v\f\r\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a" \
                 "\u2028\u2029\u202f\u205f\u3000\ufeff"
# release-please 17.6.0 splitMessages: a blank line followed by one of these conventional headers starts a new message.
_MESSAGE_BOUNDARY = re.compile(
    r"\r?\n\r?\n(?=(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(?:\(.*?\))?: )"
)
_RELEASE_PLEASE_COMMIT = re.compile(
    r"^chore(?:\([^)]*\))?: release(?: \S+)? v?\d+\.\d+\.\d+(?: \(#\d+\))?$"
)
VERSION_PATTERN = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
# The subjects the release commands write, and the titles a merged release or back-merge pull request is named by.
_FLOW_COMMIT = re.compile(
    rf"^(?:chore\(release\): (?:refresh |back-merge )?{VERSION_PATTERN}|(?:Release|Back-merge release) {VERSION_PATTERN} \(#\d+\))$",
    re.ASCII,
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
    override_pr: int | None = None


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


def commit_override(pr_body: str | None) -> str | None:
    """The BEGIN_COMMIT_OVERRIDE block of a pull request body: the text between the first line that holds only the
    begin marker and the next line that holds only the end marker, trimmed as release-please trims it. Unlike
    release-please, a marker mentioned inside a line is not a marker, and a begin line needs its end line."""
    if not pr_body:
        return None
    begin = _OVERRIDE_BEGIN_LINE.search(pr_body)
    if begin is None:
        return None
    end = _OVERRIDE_END_LINE.search(pr_body, begin.end())
    if end is None:
        raise ReleaseError(f"{OVERRIDE_BEGIN} has no {OVERRIDE_END} line after it")
    text = pr_body[begin.end():end.start()].strip(_JS_WHITESPACE)
    return text or None


def apply_override(commit: Commit, override: str) -> list[Commit]:
    """Replace a commit's message by an override; a block may hold several conventional messages."""
    commits = []
    for message in _MESSAGE_BOUNDARY.split(override):
        if not message:
            continue
        subject, _, body = message.replace("\r\n", "\n").partition("\n")
        parsed = parse_commit(commit.sha, subject, body.strip("\n"))
        commits.append(parsed if parsed.pr is not None else replace(parsed, pr=commit.pr))
    return commits


def merged_shas(sha: str, body: str) -> set[str]:
    """The commit's own SHA and the SHAs its cherry-pick trailers name: the commits a pull request may have merged."""
    return {sha, *_CHERRY_PICK_TRAILER.findall(body)}


def pull_request_override(pull: Any, number: int, shas: set[str]) -> str | None:
    """The override of pull request `number`, taken only when that pull request merged one of `shas`."""
    if not isinstance(pull, dict):
        raise ReleaseError(f"pull request #{number}: expected a JSON object from the API")
    if not pull.get("merged_at") or pull.get("merge_commit_sha") not in shas:
        return None
    try:
        override = commit_override(pull.get("body"))
    except ReleaseError as error:
        raise ReleaseError(f"pull request #{number}: {error}") from error
    if override is not None and NESTED_COMMIT in override:
        raise ReleaseError(f"pull request #{number}: {NESTED_COMMIT} inside {OVERRIDE_BEGIN} is not supported")
    return override


def is_generated(subject: str) -> bool:
    return bool(_FLOW_COMMIT.match(subject) or _RELEASE_PLEASE_COMMIT.match(subject))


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


def _run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(["git", *args], cwd=repo, encoding="utf-8", errors="replace", capture_output=True,
                              check=False)
    except OSError as error:
        raise ReleaseError(f"cannot run git in {repo}: {error}") from error


def _git(repo: Path, *args: str) -> str:
    result = _run_git(repo, *args)
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise ReleaseError(f"git {' '.join(args)} failed: {lines[-1] if lines else 'no output'}")
    return result.stdout


def _version_key(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in tag[1:].split("."))


def last_tag(repo: Path, ref: str = MAIN_REF) -> str | None:
    log = _git(repo, "log", "--first-parent", "--decorate-refs=refs/tags/", "--format=%H%x00%D", ref)
    for line in log.splitlines():
        _, _, decoration = line.partition("\x00")
        tags = [item[len("tag: "):] for item in decoration.split(", ") if item.startswith("tag: ")]
        strict = [tag for tag in tags if _TAG_RE.match(tag)]
        if strict:
            return max(strict, key=_version_key)
    return None


def previous_tag(repo: Path, tag: str) -> str | None:
    parents = _git(repo, "rev-list", "--parents", "-n", "1", tag).split()[1:]
    if not parents:
        return None
    return last_tag(repo, f"{tag}^1")


def _log_records(repo: Path, *args: str) -> list[tuple[str, list[str], str, str]]:
    """(sha, parents, subject, raw body) per commit. With `-z` every field and every record ends in NUL, a byte that
    a commit message cannot contain, so any other byte in a subject or body is read as text."""
    out = _git(repo, "log", "-z", *args, "--format=%H%x00%P%x00%s%x00%b")
    if not out:
        return []
    fields = out.removesuffix("\x00").split("\x00")
    if not out.endswith("\x00") or len(fields) % _LOG_FIELDS:
        raise ReleaseError(f"git log {' '.join(args)}: unexpected output framing")
    return [(fields[index], fields[index + 1].split(), fields[index + 2], fields[index + 3])
            for index in range(0, len(fields), _LOG_FIELDS)]


def _is_back_merge(repo: Path, parents: Sequence[str], last: str | None) -> bool:
    """A merge is a back-merge when every non-merge commit its second parent adds is a generated one (the marker)."""
    excluded = [parents[0], *([last] if last else [])]
    fresh = _git(repo, "log", "--no-merges", "--format=%s", parents[1], "--not", *excluded)
    return all(is_generated(subject) for subject in fresh.splitlines())


def _merge_entry(sha: str, subject: str, body: str, gh: Gh, pulls_by_number: dict[int, Any]) -> Commit:
    pulls = gh.api("GET", f"repos/{gh.repository}/commits/{sha}/pulls")
    if not isinstance(pulls, list) or not all(isinstance(pull, dict) for pull in pulls):
        raise ReleaseError(f"merge commit {sha[:12]}: expected a JSON list of pull request objects from the API")
    for pull in pulls:
        if pull.get("merge_commit_sha") == sha:
            number, title = pull.get("number"), pull.get("title")
            if type(number) is not int or not isinstance(title, str):
                raise ReleaseError(f"merge commit {sha[:12]}: its pull request has no integer number and string title")
            pulls_by_number[number] = pull
            return parse_commit(sha, f"{title} (#{number})", "")
    sys.stderr.write(f"::warning::merge commit {sha[:12]} has no pull request; using its own subject\n")
    return parse_commit(sha, subject, body)


def _with_override(commit: Commit, shas: set[str], gh: Gh, pulls_by_number: dict[int, Any]) -> list[Commit]:
    """The commit as release-please sees it: replaced by the override of the pull request that merged it, if any."""
    if commit.pr is None:
        return [commit]
    if commit.pr not in pulls_by_number:
        try:
            pulls_by_number[commit.pr] = gh.api("GET", f"repos/{gh.repository}/pulls/{commit.pr}")
        except ReleaseError as error:
            if error.status != 404:
                raise
            pulls_by_number[commit.pr] = None
    pull = pulls_by_number[commit.pr]
    override = None if pull is None else pull_request_override(pull, commit.pr, shas)
    if not override:
        return [commit]
    sys.stderr.write(f"::notice::commit {commit.sha[:12]} is released as the commit override in the body of pull "
                     f"request #{commit.pr}\n")
    return [replace(entry, override_pr=commit.pr) for entry in apply_override(commit, override)]


def resolve_commit(sha: str, parents: Sequence[str], subject: str, body: str, gh: Gh,
                   pulls_by_number: dict[int, Any]) -> list[Commit]:
    """A first-parent commit as release-please sees it: a merge under its pull request's title, then the override of
    the pull request that merged it applied. `pulls_by_number` caches pull requests across the commits of one range."""
    if len(parents) >= 2:
        commit = _merge_entry(sha, subject, body, gh, pulls_by_number)
    else:
        commit = parse_commit(sha, subject, body)
    return _with_override(commit, merged_shas(sha, body), gh, pulls_by_number)


def _released_identity(repo: Path, last: str, fork_point: str | None) -> tuple[set[int], set[str]]:
    """What `last` released that the range did not start from: everything `last` contains beyond `fork_point`, the
    first parent of the range's oldest commit (the whole history of `last` when that commit is a root)."""
    span = [last, "--not", fork_point] if fork_point else [last]
    numbers: set[int] = set()
    shas: set[str] = set()
    for sha, _, subject, body in _log_records(repo, *span):
        shas.add(sha)
        pr = _PR_SUFFIX.search(subject)
        if pr:
            numbers.add(int(pr.group(1)))
        shas.update(_CHERRY_PICK_TRAILER.findall(body))
    return numbers, shas


def release_range(repo: Path, last: str | None, head: str, gh: Gh) -> list[Commit]:
    span = f"{last}..{head}" if last else head
    commits: list[Commit] = []
    trailers: dict[str, set[str]] = {}
    pulls_by_number: dict[int, Any] = {}
    records = _log_records(repo, "--first-parent", span)
    for sha, parents, subject, raw_body in records:
        body = raw_body.strip()
        if len(parents) >= 2 and _is_back_merge(repo, parents, last):
            continue
        trailers[sha] = set(_CHERRY_PICK_TRAILER.findall(body))
        entries = resolve_commit(sha, parents, subject, body, gh, pulls_by_number)
        commits.extend(entry for entry in entries if not is_generated(entry.subject))
    if last is None or not records:
        return commits
    oldest_parents = records[-1][1]
    numbers, shas = _released_identity(repo, last, oldest_parents[0] if oldest_parents else None)
    return [
        commit for commit in commits
        if not (
            (commit.pr is not None and commit.pr in numbers)
            or commit.sha in shas
            or trailers[commit.sha] & shas
        )
    ]
