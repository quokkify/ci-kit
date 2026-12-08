from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Mapping

import jsonschema
import yaml

from .errors import ReleaseError

DECLARATION = ".ci/modules/release.yml"
DEFAULT_RELEASE_TYPES = ("feat", "fix", "deps", "perf", "refactor", "revert", "chore")


@dataclass(frozen=True)
class VersionFile:
    path: str
    kind: Literal["plain", "annotated"]


@dataclass(frozen=True)
class ReleaseConfig:
    flow: str
    bump_minor_pre_major: bool
    release_types: tuple[str, ...]
    version_files: tuple[VersionFile, ...]
    publish_workflow: str | None
    publish_permissions: Mapping[str, str]


def _schema() -> dict:
    resource = resources.files("ci_kit").joinpath("schemas", "release.v1.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def load_config(repo_root: Path) -> ReleaseConfig:
    path = Path(repo_root) / DECLARATION
    if not path.is_file():
        raise ReleaseError(f"{DECLARATION} not found: install the release module")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ReleaseError(f"{DECLARATION}: cannot read: {error}") from error
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        raise ReleaseError(f"{DECLARATION}: cannot parse: {error}") from error
    if not isinstance(data, dict):
        raise ReleaseError(f"{DECLARATION}: expected a mapping at the top level")
    errors = sorted(
        jsonschema.Draft202012Validator(_schema()).iter_errors(data),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    if errors:
        first = errors[0]
        where = "/".join(str(part) for part in first.absolute_path) or "<root>"
        raise ReleaseError(f"{DECLARATION}: schema violation at {where}: {first.message}")
    return ReleaseConfig(
        flow=data.get("flow", "release-please"),
        bump_minor_pre_major=data.get("bump_minor_pre_major", True),
        release_types=tuple(data.get("release_types", DEFAULT_RELEASE_TYPES)),
        version_files=tuple(VersionFile(item["path"], item["kind"]) for item in data.get("version_files", ())),
        publish_workflow=data.get("publish_workflow"),
        publish_permissions=MappingProxyType(dict(data.get("publish_permissions", {"contents": "read"}))),
    )
