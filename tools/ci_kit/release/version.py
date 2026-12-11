"""Next-version calculation matching Release Please 17.6.0 (default versioning strategy)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from ci_kit.release.commits import Commit
from ci_kit.release.config import ReleaseConfig
from ci_kit.release.errors import NothingToRelease, ReleaseError

Bump = Literal["auto", "patch", "minor", "major"]

BUMPS = ("auto", "patch", "minor", "major")
FIRST_VERSION = "0.1.0"
FEATURE_TYPES = ("feat", "feature")
_SEMVER = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_TAG = re.compile(r"v?([0-9]+\.[0-9]+\.[0-9]+)")


def _parts(version: str) -> tuple[int, int, int]:
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def is_after(version: str, last: str | None) -> bool:
    """Whether `version` (X.Y.Z) is greater than `last` (a vX.Y.Z tag or X.Y.Z); every version is after no release."""
    if not _SEMVER.fullmatch(version):
        raise ReleaseError(f"{version} is not X.Y.Z")
    if last is None:
        return True
    match = _TAG.fullmatch(last)
    if not match:
        raise ReleaseError(f"{last} is not a release tag (expected vX.Y.Z)")
    return _parts(version) > _parts(match.group(1))


def _checked_override(value: str, label: str, last: tuple[int, int, int] | None) -> str:
    if not _SEMVER.fullmatch(value):
        raise ReleaseError(f"{label} must be X.Y.Z")
    if last is not None and _parts(value) <= last:
        raise ReleaseError(f"{label} must be greater than the last release {'.'.join(map(str, last))}")
    return value


def _increment(last: tuple[int, int, int], level: str) -> str:
    major, minor, patch = last
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _auto_level(last: tuple[int, int, int], commits: Sequence[Commit], config: ReleaseConfig) -> str:
    if any(commit.breaking for commit in commits):
        return "minor" if last[0] == 0 and config.bump_minor_pre_major else "major"
    if any(commit.type in FEATURE_TYPES for commit in commits):
        return "minor"
    return "patch"


def next_version(
    last: str | None,
    commits: Sequence[Commit],
    config: ReleaseConfig,
    *,
    bump: Bump = "auto",
    version: str | None = None,
) -> str:
    if bump not in BUMPS:
        raise ReleaseError(f"bump must be one of {', '.join(BUMPS)}")
    last_parts: tuple[int, int, int] | None = None
    if last is not None:
        match = _TAG.fullmatch(last)
        if not match:
            raise ReleaseError(f"{last} is not a release tag (expected vX.Y.Z)")
        last_parts = _parts(match.group(1))

    if version:
        return _checked_override(version, "version", last_parts)
    if bump != "auto":
        return FIRST_VERSION if last_parts is None else _increment(last_parts, bump)

    release_types = {item.casefold() for item in config.release_types}
    # A Release-As footer keeps a parsed commit in the changelog whatever its type
    # (conventional-changelog-conventionalcommits writer-opts.js, transform).
    releasable = any(
        commit.breaking
        or (commit.type is not None and (commit.type.casefold() in release_types or commit.release_as))
        for commit in commits
    )
    if not releasable:
        since = last if last is not None else "the beginning"
        raise NothingToRelease(
            f"nothing to release since {since}: no breaking commit and no commit of type "
            f"{', '.join(config.release_types)}"
        )

    release_as = next((commit.release_as for commit in commits if commit.release_as and commit.type is not None), None)
    if release_as is not None:
        if not _SEMVER.fullmatch(release_as):
            raise ReleaseError(f"Release-As: {release_as} is not X.Y.Z")
        return _checked_override(release_as, f"Release-As: {release_as}", last_parts)
    if last_parts is None:
        return FIRST_VERSION
    return _increment(last_parts, _auto_level(last_parts, commits, config))
