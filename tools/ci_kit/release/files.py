"""Rewrite and check the version in the files a repository declares for its releases."""
from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from ci_kit.release.config import ReleaseConfig, VersionFile
from ci_kit.release.errors import ReleaseError, VersionFileError

_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
# Port of release-please's generic updater (build/src/updaters/generic.js) for the `version` scope.
_SCOPES = r"(major|minor|patch|version-date|version|date)"
_INLINE = re.compile(rf"x-release-please-{_SCOPES}")
_START = re.compile(rf"x-release-please-start-{_SCOPES}")
_END = re.compile(r"x-release-please-end")
_SEMVER = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(-[A-Za-z0-9_.]+)?(\+[A-Za-z0-9_.-]+)?")
_LINES = re.compile(r"[^\n]*\n|[^\n]+")
# A plain file holds one X.Y.Z line; release-please's DefaultUpdater writes it as `f"{version}\n"`.
_PLAIN = re.compile(r"([0-9]+\.[0-9]+\.[0-9]+)(?:\r?\n)?")


def update_version_files(repo: Path, config: ReleaseConfig, version: str) -> list[Path]:
    """Rewrite the declared files to `version`; return the repository-relative paths that changed.

    Every entry is resolved and every new content computed before any file is written, so a
    problem in one entry leaves the working tree untouched.
    """
    _require_version(version)
    tracked = _tracked(repo)
    original: dict[str, bytes] = {}
    current: dict[str, bytes] = {}

    def read(path: str) -> bytes:
        if path not in current:
            original[path] = current[path] = _read(repo, path)
        return current[path]

    for entry in config.version_files:
        for relative in _matches(repo, entry, tracked, read):
            current[relative] = _rewritten(entry, relative, read(relative), version)
    changed = sorted(path for path in current if current[path] != original[path])
    for path in changed:
        try:
            (repo / path).write_bytes(current[path])
        except OSError as error:
            raise ReleaseError(f"{path}: cannot write: {error}") from error
    return [Path(path) for path in changed]


def check_version_files(repo: Path, config: ReleaseConfig, version: str) -> list[str]:
    """Report every declared place that does not hold `version`, sorted by path then line."""
    _require_version(version)
    tracked = _tracked(repo)
    cache: dict[str, bytes] = {}

    def read(path: str) -> bytes:
        if path not in cache:
            cache[path] = _read(repo, path)
        return cache[path]

    problems: list[tuple[str, int, str]] = []
    for entry in config.version_files:
        for relative in _matches(repo, entry, tracked, read):
            text = _decode(relative, read(relative))
            if entry.kind == "plain":
                found = _plain_version(relative, text)
                if found != version:
                    problems.append((relative, 0, f"{relative}: expected {version}, found {found}"))
                elif text != _plain_content(version):
                    problems.append((relative, 0, f"{relative}: expected {version} ending in a single LF"))
                continue
            for number, found in _annotated(relative, text, version)[1]:
                if found != version:
                    problems.append((relative, number, f"{relative}:{number}: expected {version}, found {found}"))
    return [message for _, _, message in sorted(set(problems))]


def _read(repo: Path, relative: str) -> bytes:
    target = repo / relative
    if target.is_symlink():
        raise VersionFileError(f"version file {relative} is a symbolic link")
    if not target.is_file():
        raise VersionFileError(f"version file {relative} is tracked but is not a regular file in the working tree")
    try:
        return target.read_bytes()
    except OSError as error:
        raise ReleaseError(f"{relative}: cannot read: {error}") from error


def _require_version(version: str) -> None:
    if not _VERSION.fullmatch(version):
        raise ReleaseError(f"version {version!r} must be X.Y.Z")


def _decode(relative: str, data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise VersionFileError(f"{relative}: not valid UTF-8: {error}") from error


def _plain_version(relative: str, text: str) -> str:
    match = _PLAIN.fullmatch(text)
    if match is None:
        raise VersionFileError(f"{relative}: a plain version file must hold a single X.Y.Z line")
    return match.group(1)


def _plain_content(version: str) -> str:
    return f"{version}\n"


def _rewritten(entry: VersionFile, relative: str, data: bytes, version: str) -> bytes:
    if entry.kind == "plain":
        _plain_version(relative, _decode(relative, data))
        return _plain_content(version).encode()
    return _annotated(relative, _decode(relative, data), version)[0].encode()


def _annotated(relative: str, text: str, version: str) -> tuple[str, list[tuple[int, str]], bool]:
    """Return the rewritten text, the (line, first semver found) pairs that are replaced, and whether a marker exists."""
    out: list[str] = []
    seen: list[tuple[int, str]] = []
    in_block = False
    marked = False
    for number, line in enumerate(_LINES.findall(text), start=1):
        start = _START.search(line)
        inline = None if start else _INLINE.search(line)
        for match in (start, inline):
            if match is not None:
                marked = True
                if match.group(1) != "version":
                    raise VersionFileError(f"{relative}:{number}: unsupported marker x-release-please-{match.group(1)}")
        if start:
            in_block = True
            out.append(line)
            continue
        if in_block or inline:
            semver = _SEMVER.search(line)
            if semver:
                seen.append((number, semver.group(0)))
                line = line[: semver.start()] + version + line[semver.end():]
            if in_block and _END.search(line):
                in_block = False
        out.append(line)
    return "".join(out), seen, marked


def _matches(repo: Path, entry: VersionFile, tracked: list[str], read: Callable[[str], bytes]) -> list[str]:
    pattern = _glob(entry.path)
    matched = sorted(path for path in tracked if pattern.fullmatch(path))
    if not matched:
        raise VersionFileError(f"version file pattern {entry.path} matched no tracked file")
    contents = {path: read(path) for path in matched}
    if entry.kind == "annotated":
        if not any(_annotated(path, _decode(path, data), "0.0.0")[2] for path, data in contents.items()):
            raise VersionFileError(f"version file pattern {entry.path} has no x-release-please marker")
    return matched


def _tracked(repo: Path) -> list[str]:
    try:
        result = subprocess.run(["git", "ls-files", "-z"], cwd=repo, capture_output=True, check=False)
    except OSError as error:
        raise ReleaseError(f"cannot run git in {repo}: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise ReleaseError(f"git ls-files failed in {repo}: {detail}")
    return [name for name in result.stdout.decode("utf-8", "replace").split("\0") if name]


def _glob(pattern: str) -> re.Pattern[str]:
    """`**/` matches zero or more directories and a final `**` segment every file below; `*` and `?` never cross `/`;
    everything else is literal. A `**` inside a segment is two `*`, as in minimatch."""
    parts: list[str] = []
    index = 0
    while index < len(pattern):
        at_segment_start = index == 0 or pattern[index - 1] == "/"
        if at_segment_start and pattern.startswith("**/", index):
            parts.append("(?:[^/]+/)*")
            index += 3
        elif at_segment_start and pattern[index:] == "**":
            parts.append("(?:[^/]+/)*[^/]+")
            index += 2
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            parts.append("[^/]")
            index += 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(parts))
