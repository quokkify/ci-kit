#!/usr/bin/env python3
"""Move one repository from trunk to the dev -> release/X.Y.Z -> main release flow.

Runbook: check the workflow branch filters and settle the open Release Please PR;
protect main, create dev, apply the merge settings and make dev the default branch;
create the dev, release and tags rulesets and disable the hand-made one; retarget
open PRs to dev; derive the Copier answers of the flow PR from the Release Please config.
Dry-run by default; --apply mutates; every step reads its result back.
Exit status: 0 every step done (or a dry-run plan without refusal), 2 refusal or
API error, 3 a manual step is pending.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any, Collection, Mapping

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release import branch_model  # noqa: E402


class Refusal(RuntimeError):
    """Raised by a step that changed nothing and cannot continue; the run exits 2."""


GENERATED_WORKFLOWS = (".github/workflows/validate.yml", ".github/workflows/codeql.yml",
                       ".github/workflows/gitleaks.yml", ".github/workflows/labels.yml")
RELEASE_WORKFLOW = ".github/workflows/release.yml"

_BLOCKING_EVENTS = ("pull_request", "pull_request_target")
_NOTICE_EVENTS = ("push", "workflow_run")
# Release Please's changelog sections that are not hidden when changelog-sections is absent.
_DEFAULT_RELEASE_TYPES = ("feat", "fix", "perf", "revert")
# The release_types and release_version_files questions of copier.yml accept only these.
_RELEASE_TYPE = re.compile(r"[a-z][a-z0-9-]*")
_REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
_VERSION_TAG = re.compile(r"v\d+\.\d+\.\d+")


def _triggers(text: str) -> Mapping[Any, Any] | None:
    """Return the trigger mapping, ``{}`` for an unfiltered list or string form, or ``None``."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(document, Mapping):
        return None
    on = document["on"] if "on" in document else document.get(True)
    if isinstance(on, str) or (isinstance(on, list) and all(isinstance(event, str) for event in on)):
        return {}
    return on if isinstance(on, Mapping) else None


def _branches(trigger: Any) -> list[str] | None:
    """Return the ``branches`` filter as a list ([] when absent); ``None`` when unreadable."""
    if trigger is None:
        return []
    if not isinstance(trigger, Mapping):
        return None
    branches = trigger.get("branches")
    if branches is None:
        return []
    if isinstance(branches, str):
        return [branches]
    if isinstance(branches, list) and all(isinstance(branch, str) for branch in branches):
        return branches
    return None


def scan_filters(workflows: Mapping[str, str], keep_main: Collection[str] = ()) -> tuple[list[str], list[str]]:
    """Find branch filters that would stop running once dev becomes the integration branch.

    ``workflows`` maps a path such as ``.github/workflows/test.yml`` to its text.
    Returns ``(blocking, notices)``, one line per finding.
    """
    blocking: list[str] = []
    notices: list[str] = []
    dev, main = branch_model.DEV, branch_model.MAIN
    for path in sorted(workflows):
        if path == RELEASE_WORKFLOW or path in keep_main:
            continue
        triggers = _triggers(workflows[path])
        filters = {} if triggers is None else {
            event: _branches(triggers[event]) for event in (*_BLOCKING_EVENTS, *_NOTICE_EVENTS) if event in triggers
        }
        if triggers is None or None in filters.values():
            blocking.append(f"{path}: cannot read triggers (invalid YAML or no mapping 'on')")
            continue
        for event, branches in filters.items():
            main_only = main in branches and dev not in branches
            if event in _BLOCKING_EVENTS and main_only:
                blocking.append(f"{path}: {event} filters on {main} only")
            elif event == "push" and path in GENERATED_WORKFLOWS and branches and dev not in branches:
                blocking.append(f"{path}: push filters lack {dev}; merge the ci-kit template update first")
            elif event in _NOTICE_EVENTS and main_only:
                notices.append(f"{path}: {event} filters on {main} only")
    return blocking, notices


def _version_file_path(entry: Any) -> str:
    if isinstance(entry, str):
        path = entry
    elif isinstance(entry, Mapping) and entry.get("type") == "generic" and isinstance(entry.get("path"), str):
        path = entry["path"]
    else:
        raise Refusal(f"extra-files entry {entry!r} is not a path or a generic updater; derive the answers by hand")
    if not path or path.startswith("/") or "\\" in path or "\n" in path or ".." in path.split("/"):
        raise Refusal(f"extra-files path {path!r} is not a relative path release_version_files accepts")
    return path


def _release_types(sections: Any) -> list[str]:
    if sections is None:
        return list(_DEFAULT_RELEASE_TYPES)
    if not isinstance(sections, list):
        raise Refusal(f"changelog-sections {sections!r} is not a list")
    types: list[str] = []
    for section in sections:
        if not isinstance(section, Mapping) or not isinstance(section.get("type"), str):
            raise Refusal(f"changelog-sections entry {section!r} has no type")
        if section.get("hidden") is True or section["type"] in types:
            continue
        if not _RELEASE_TYPE.fullmatch(section["type"]):
            raise Refusal(f"changelog-sections type {section['type']!r} is not a lowercase type release_types accepts")
        types.append(section["type"])
    if not types:
        raise Refusal("changelog-sections has no visible type; release_types needs at least one")
    return types


def derive_release_answers(config: Mapping[str, Any], has_version_txt: bool) -> dict[str, Any]:
    """Derive the branch-flow Copier answers from a Release Please manifest config."""
    packages = config.get("packages", {})
    if not isinstance(packages, Mapping):
        raise Refusal(f"packages {packages!r} is not a mapping")
    components = sorted(str(key) for key in packages if key != ".")
    if components:
        raise Refusal(f"packages {', '.join(components)} are component releases; derive the answers by hand")
    package = packages.get(".") or {}
    if not isinstance(package, Mapping):
        raise Refusal(f"packages['.'] {package!r} is not a mapping")

    def option(key: str, default: Any = None) -> Any:
        return package[key] if key in package else config.get(key, default)

    release_type = option("release-type")
    if release_type != "simple":
        raise Refusal(f"release-type {release_type!r} is not simple; derive the answers by hand")
    bump = option("bump-minor-pre-major", False)
    if not isinstance(bump, bool):
        raise Refusal(f"bump-minor-pre-major {bump!r} is not a boolean")
    extra_files = option("extra-files", [])
    if not isinstance(extra_files, list):
        raise Refusal(f"extra-files {extra_files!r} is not a list")
    version_files = [{"path": "version.txt", "kind": "plain"}] if has_version_txt else []
    version_files += [{"path": _version_file_path(entry), "kind": "annotated"} for entry in extra_files]
    return {
        "release_flow": "branch",
        "release_bump_minor_pre_major": bump,
        "release_types": _release_types(option("changelog-sections")),
        "release_version_files": version_files,
    }


def parser() -> argparse.ArgumentParser:
    """Create the command-line interface of the migration."""
    command = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    command.add_argument("--repo", required=True, help="GitHub repository OWNER/REPOSITORY")
    command.add_argument("--apply", action="store_true", help="Perform the mutations (default: dry-run plan)")
    command.add_argument("--rollback", action="store_true", help="Return the repository to the trunk flow")
    command.add_argument("--check", action="append", default=[], dest="checks",
                         help="Required check context of the dev and main rulesets; repeatable")
    command.add_argument("--checks-revision", help="Commit SHA used to preflight the published check contexts")
    command.add_argument("--legacy-ruleset", type=int, help="ID of the hand-made ruleset to disable")
    command.add_argument("--keep-main", action="append", default=[],
                         help="Workflow path that legitimately filters on main only; repeatable")
    command.add_argument("--close-release-please", action="store_true",
                         help="Close the open Release Please PR and delete its branch")
    command.add_argument("--baseline-tag", help="Baseline tag vX.Y.Z to create (with --baseline-from)")
    command.add_argument("--baseline-from", help="Existing tag whose commit the baseline tag points at")
    command.add_argument("--settings-from", help="Repository settings file to restore on rollback")
    command.add_argument("--report", help="Write the run's report to this path")
    return command


def main(argv: list[str] | None = None) -> int:
    """Validate the arguments and the token; exit status 2 on refusal."""
    command = parser()
    args = command.parse_args(argv)
    if not _REPO.fullmatch(args.repo):
        command.error("--repo must be OWNER/REPOSITORY")
    if (args.baseline_tag is None) != (args.baseline_from is None):
        command.error("--baseline-tag and --baseline-from go together")
    if args.baseline_tag is not None and not _VERSION_TAG.fullmatch(args.baseline_tag):
        command.error("--baseline-tag must be vX.Y.Z")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("ERROR: set GH_TOKEN or GITHUB_TOKEN; credentials are never accepted as CLI arguments", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
