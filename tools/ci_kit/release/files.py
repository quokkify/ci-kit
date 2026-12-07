"""Rewrite and check the version in the files a repository declares for its releases."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ci_kit.release.config import ReleaseConfig, VersionFile
from ci_kit.release.errors import ReleaseError

_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
# Port of release-please's generic updater (build/src/updaters/generic.js) for the `version` scope.
_SCOPES = r"(major|minor|patch|version-date|version|date)"
_INLINE = re.compile(rf"x-release-please-{_SCOPES}")
_START = re.compile(rf"x-release-please-start-{_SCOPES}")
_END = re.compile(r"x-release-please-end")
_SEMVER = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(-[A-Za-z0-9_.]+)?(\+[A-Za-z0-9_.-]+)?")
_LINES = re.compile(r"[^\n]*\n|[^\n]+")


def update_version_files(repo: Path, config: ReleaseConfig, version: str) -> list[Path]:
    """Rewrite the declared files to `version`; return the repository-relative paths that changed."""
    _require_version(version)
    changed: set[Path] = set()
    for entry in config.version_files:
        for relative in _matches(repo, entry):
            target = repo / relative
            old = target.read_bytes()
            new = _rewritten(entry, relative, old, version)
            if new != old:
                target.write_bytes(new)
                changed.add(Path(relative))
    return sorted(changed)


def check_version_files(repo: Path, config: ReleaseConfig, version: str) -> list[str]:
    """Report every declared place that does not hold `version`, sorted by path then line."""
    _require_version(version)
    problems: list[tuple[str, int, str]] = []
    for entry in config.version_files:
        for relative in _matches(repo, entry):
            text = _decode(relative, (repo / relative).read_bytes())
            if entry.kind == "plain":
                first = text.split("\n", 1)[0].rstrip("\r")
                if first != version:
                    problems.append((relative, 0, f"{relative}: expected {version}, found {first}"))
                continue
            for number, found in _annotated(relative, text, version)[1]:
                if found != version:
                    problems.append((relative, number, f"{relative}:{number}: expected {version}, found {found}"))
    return [message for _, _, message in sorted(set(problems))]


def _require_version(version: str) -> None:
    if not _VERSION.fullmatch(version):
        raise ReleaseError(f"version {version!r} must be X.Y.Z")


def _decode(relative: str, data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReleaseError(f"{relative}: not valid UTF-8: {error}") from error


def _rewritten(entry: VersionFile, relative: str, data: bytes, version: str) -> bytes:
    if entry.kind == "plain":
        return f"{version}\n".encode()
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
                    raise ReleaseError(f"{relative}:{number}: unsupported marker x-release-please-{match.group(1)}")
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


def _matches(repo: Path, entry: VersionFile) -> list[str]:
    pattern = _glob(entry.path)
    matched = sorted(path for path in _tracked(repo) if pattern.fullmatch(path))
    if not matched:
        raise ReleaseError(f"version file pattern {entry.path} matched no tracked file")
    for path in matched:
        if (repo / path).is_symlink():
            raise ReleaseError(f"version file {path} is a symbolic link")
    if entry.kind == "annotated":
        if not any(_annotated(path, _decode(path, (repo / path).read_bytes()), "0.0.0")[2] for path in matched):
            raise ReleaseError(f"version file pattern {entry.path} has no x-release-please marker")
    return matched


def _tracked(repo: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=repo, capture_output=True, check=False
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise ReleaseError(f"git ls-files failed in {repo}: {detail}")
    return [name for name in result.stdout.decode("utf-8").split("\0") if name]


def _glob(pattern: str) -> re.Pattern[str]:
    """`**/` matches zero or more directories; `*` and `?` never cross `/`; everything else is literal."""
    parts: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            parts.append("(?:[^/]+/)*")
            index += 3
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
