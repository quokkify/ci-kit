#!/usr/bin/env python3
"""Move one repository from trunk to the dev -> release/X.Y.Z -> main release flow.

Runbook: check the workflow branch filters and settle the open Release Please PR;
protect main, create and protect dev, apply the merge settings and make dev the default
branch; create the release and tags rulesets and disable the hand-made one; retarget
open PRs to dev; derive the Copier answers of the flow PR from the Release Please config.
Dry-run by default; --apply mutates; every step reads its result back; --rollback
returns the repository to trunk, keeping main protected at every step.
Exit status: 0 every step done (or a dry-run plan without refusal), 2 refusal or
API error, 3 a manual step is pending.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Collection, Literal, Mapping, TypeVar
from urllib.parse import quote

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release import branch_model  # noqa: E402
from reconcile_ruleset import (GitHubClient, ReconcileError, _find_existing, check_contexts,  # noqa: E402
                               list_rulesets, reconcile)


class Refusal(RuntimeError):
    """Raised by a step that changed nothing and cannot continue; the run exits 2."""


GENERATED_WORKFLOWS = (".github/workflows/validate.yml", ".github/workflows/codeql.yml",
                       ".github/workflows/gitleaks.yml", ".github/workflows/labels.yml")
RELEASE_WORKFLOW = ".github/workflows/release.yml"

_BLOCKING_EVENTS = ("pull_request", "pull_request_target")
_NOTICE_EVENTS = ("push", "workflow_run")
# Release Please's changelog sections that are not hidden when changelog-sections is absent.
_DEFAULT_RELEASE_TYPES = ("feat", "fix", "perf", "revert")
# The simple strategy's version file; its version-file option renames it.
_VERSION_TXT = "version.txt"
# A string extra-files path with these suffixes also gets a structured updater on its version field.
_STRUCTURED_SUFFIXES = (".json", ".yaml", ".yml", ".toml", ".xml")
# The release_types and release_version_files questions of copier.yml accept only these.
_RELEASE_TYPE = re.compile(r"[a-z][a-z0-9-]*")
_REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
_VERSION_TAG = re.compile(r"v\d+\.\d+\.\d+")
_SHA = re.compile(r"[0-9a-f]{40}")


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
        if path.lower().endswith(_STRUCTURED_SUFFIXES):
            raise Refusal(f"extra-files path {path!r}: Release Please updates its version field; "
                          "write this entry by hand")
    elif isinstance(entry, Mapping) and entry.get("type") == "generic" and isinstance(entry.get("path"), str):
        path = entry["path"]
        if entry.get("glob"):
            raise Refusal(f"extra-files entry {entry!r} is a glob pattern; list the files by hand")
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
    version_file = option("version-file")
    if version_file is not None and version_file != _VERSION_TXT:
        raise Refusal(f"version-file {version_file!r} is not {_VERSION_TXT}; derive the answers by hand")
    extra_files = option("extra-files", [])
    if not isinstance(extra_files, list):
        raise Refusal(f"extra-files {extra_files!r} is not a list")
    version_files = [{"path": _VERSION_TXT, "kind": "plain"}] if has_version_txt else []
    for entry in extra_files:
        path = _version_file_path(entry)
        if all(item["path"] != path for item in version_files):
            version_files.append({"path": path, "kind": "annotated"})
    return {
        "release_flow": "branch",
        "release_bump_minor_pre_major": bump,
        "release_types": _release_types(option("changelog-sections")),
        "release_version_files": version_files,
    }


StepStatus = Literal["done", "changed", "would-change", "pending", "refused"]


@dataclass(frozen=True)
class Step:
    name: str
    status: StepStatus
    detail: str


@dataclass
class Report:
    steps: list[Step] = field(default_factory=list)
    repository: str | None = None
    settings_before: dict[str, Any] | None = None
    derived_answers: dict[str, Any] | None = None


@dataclass(frozen=True)
class Options:
    """The CLI flags of one run, without --repo and --apply."""

    checks: tuple[str, ...] = ()
    checks_revision: str | None = None
    legacy_ruleset: int | None = None
    keep_main: tuple[str, ...] = ()
    close_release_please: bool = False
    baseline_tag: str | None = None
    baseline_from: str | None = None
    rollback: bool = False
    settings_from: str | None = None
    report: str | None = None


_RELEASE_PLEASE_HEAD = f"release-please--branches--{branch_model.MAIN}"
_RELEASE_ANSWERS = branch_model.RELEASE_ANSWERS
_DECLARATION = branch_model.DECLARATION
_RELEASE_PLEASE_DIR = branch_model.RELEASE_PLEASE_DIR
_FLOW_PREFIX = branch_model.FLOW_RULESET_PREFIX
_LEGACY_RULES = frozenset({"deletion", "non_fast_forward", "pull_request", "required_status_checks"})
_SETTINGS_KEYS = (*branch_model.REPOSITORY_SETTINGS, "merge_commit_message", "squash_merge_commit_message")
# GitHub pairs a PR_TITLE merge-commit title only with these messages.
_PR_TITLE_MESSAGES = ("PR_BODY", "BLANK")
# GitHub pairs a PR_TITLE squash title only with these messages and rejects a COMMIT_OR_PR_TITLE title sent
# without its message, so the squash title and message are always sent together.
_PR_TITLE_SQUASH_MESSAGES = ("PR_BODY", "BLANK", "COMMIT_MESSAGES")
# GitHub answers GET with the old merge settings for a few seconds after an accepted PATCH.
READBACK_WAIT_SECONDS = 30
READBACK_POLL_SECONDS = 2
# The contents API lists at most this many directory entries and has no pagination.
_CONTENTS_LIMIT = 1000
_PAGE_SIZE = 100
_PAGE_LIMIT = 100


def _segments(path: str) -> str:
    """URL-quote every segment of a path that comes from GitHub data."""
    return "/".join(quote(segment, safe="") for segment in path.split("/"))


def _paged(client: GitHubClient, path: str) -> list[Any]:
    """Read every page of a list endpoint; a page that repeats the previous one ends the list."""
    items: list[Any] = []
    previous: list[Any] | None = None
    separator = "&" if "?" in path else "?"
    for page in range(1, _PAGE_LIMIT + 1):
        chunk = client.request("GET", f"{path}{separator}per_page={_PAGE_SIZE}&page={page}")
        if not isinstance(chunk, list):
            raise ReconcileError(f"GitHub API returned malformed {path}: expected a list")
        if chunk == previous:
            return items
        items.extend(chunk)
        if len(chunk) < _PAGE_SIZE:
            return items
        previous = chunk
    raise ReconcileError(f"GitHub API {path} has more than {_PAGE_LIMIT} pages; refusing to act on a partial list")


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReconcileError(f"GitHub API returned malformed {label}: expected an object")
    return value


def _sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ReconcileError(f"GitHub API returned malformed {label}: expected a commit SHA")
    return value


class _Run:
    """State shared by the steps of one migration run."""

    def __init__(self, client: GitHubClient, repo: str, options: Options, apply: bool, *,
                 clock: Callable[[], float], sleep: Callable[[float], None]) -> None:
        self.client = client
        self.clock = clock
        self.sleep = sleep
        self.repo = repo
        self.options = options
        self.apply = apply
        self.report = Report(repository=repo)
        self.checks: list[str] = []
        self.legacy: Mapping[str, Any] | None = None
        self.notices: list[str] = []
        self.restore_settings: dict[str, Any] | None = None
        self._main_sha: str | None = None

    def get(self, path: str) -> Any:
        return self.client.request("GET", f"/repos/{self.repo}{path}")

    def get_optional(self, path: str) -> Any:
        """GET that returns ``None`` on 404."""
        try:
            return self.get(path)
        except ReconcileError as exc:
            if exc.status == 404:
                return None
            raise

    def send(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        return self.client.request(method, f"/repos/{self.repo}{path}", payload)

    def status(self, name: str) -> StepStatus | None:
        return next((step.status for step in self.report.steps if step.name == name), None)

    def main_sha(self) -> str:
        if self._main_sha is None:
            commit = _mapping(self.get(f"/commits/{branch_model.MAIN}"), "commit")
            self._main_sha = _sha(commit.get("sha"), "commit sha")
        return self._main_sha

    def file(self, path: str, ref: str) -> str | None:
        data = self.get_optional(f"/contents/{_segments(path)}?ref={quote(ref, safe='')}")
        if data is None:
            return None
        data = _mapping(data, f"contents of {path}")
        if data.get("type") != "file" or data.get("encoding") != "base64" or not isinstance(data.get("content"), str):
            raise ReconcileError(f"GitHub API returned {path} at {ref} as something other than a base64 file")
        return base64.b64decode(data["content"]).decode("utf-8")

    def open_pulls(self) -> list[Mapping[str, Any]]:
        return [_mapping(item, "pull request") for item in _paged(self.client, f"/repos/{self.repo}/pulls?state=open")]

    def ruleset_detail(self, identifier: Any) -> Mapping[str, Any]:
        return _mapping(self.get(f"/rulesets/{_number(identifier, 'ruleset id')}"), "ruleset detail")

    def flow_ruleset(self, profile: str) -> Mapping[str, Any] | None:
        existing = _find_existing(list_rulesets(self.client, self.repo), branch_model.PROFILES[profile].name)
        return None if existing is None else self.ruleset_detail(existing.get("id"))


_T = TypeVar("_T")


def _read_back(run: _Run, read: Callable[[], _T], matches: Callable[[_T], bool]) -> _T:
    """Read until ``matches`` holds or ``READBACK_WAIT_SECONDS`` pass; return the last read."""
    deadline = run.clock() + READBACK_WAIT_SECONDS
    value = read()
    while not matches(value) and (remaining := deadline - run.clock()) > 0:
        run.sleep(min(READBACK_POLL_SECONDS, remaining))
        value = read()
    return value


def _outcome(run: _Run, changed: bool) -> StepStatus:
    if not changed:
        return "done"
    return "changed" if run.apply else "would-change"


def _number(value: Any, label: str) -> int:
    """A pull request number or ruleset id from a GitHub response, checked before it goes into a path."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise Refusal(f"GitHub returned {label} {value!r}, not a positive integer")
    return value


def _pull_number(pull: Mapping[str, Any]) -> int:
    return _number(pull.get("number"), "pull request number")


def _rule_type_list(ruleset: Mapping[str, Any]) -> list[str]:
    return sorted(str(_mapping(rule, "ruleset rule").get("type")) for rule in ruleset.get("rules") or [])


def _set_enforcement(run: _Run, ruleset: Mapping[str, Any], value: str) -> Mapping[str, Any]:
    """Change only a ruleset's enforcement; return the read-back detail, its rules checked unchanged."""
    identifier = _number(ruleset.get("id"), "ruleset id")
    run.send("PUT", f"/rulesets/{identifier}", {"enforcement": value})
    readback = run.ruleset_detail(identifier)
    if readback.get("enforcement") != value:
        raise Refusal(f"ruleset {_label(ruleset)} readback is not {value}")
    if _rule_type_list(readback) != _rule_type_list(ruleset):
        raise Refusal(f"ruleset {_label(ruleset)} rules changed when its enforcement was set to {value}: "
                      f"{', '.join(_rule_type_list(ruleset)) or 'none'} before, "
                      f"{', '.join(_rule_type_list(readback)) or 'none'} after; check it by hand")
    return readback


def _switch_default(run: _Run, branch: str, precondition: Callable[[], None] | None = None) -> Step:
    """Make ``branch`` the default branch; ``precondition`` runs only when a switch is needed."""
    if _mapping(run.get(""), "repository").get("default_branch") == branch:
        return Step("default-branch", "done", f"default branch is {branch}")
    if precondition is not None:
        precondition()
    if run.apply:
        run.send("PATCH", "", {"default_branch": branch})
        readback = _read_back(run, lambda: _mapping(run.get(""), "repository"),
                              lambda repository: repository.get("default_branch") == branch)
        if readback.get("default_branch") != branch:
            raise Refusal(f"default branch readback is not {branch}")
    return Step("default-branch", _outcome(run, True), f"switch the default branch to {branch}")


def _retarget_to(run: _Run, numbers: list[int], base: str) -> None:
    for number in numbers:
        run.send("PATCH", f"/pulls/{number}", {"base": base})
        readback = _read_back(run, lambda: _mapping(run.get(f"/pulls/{number}"), "pull request"),
                              lambda pull: _mapping(pull.get("base"), "pull request base").get("ref") == base)
        if _mapping(readback.get("base"), "pull request base").get("ref") != base:
            raise Refusal(f"pull request #{number} readback does not target {base}")


def _differing(repository: Mapping[str, Any], desired: Mapping[str, Any]) -> list[str]:
    return sorted(key for key, value in desired.items() if repository.get(key) != value)


def _patch_settings(run: _Run, desired: Mapping[str, Any]) -> None:
    """PATCH the settings; refuse when GitHub's answer differs, then wait out the read lag."""
    wrong = _differing(_mapping(run.send("PATCH", "", dict(desired)), "repository"), desired)
    if wrong:
        raise Refusal(f"repository settings PATCH answered other values for {', '.join(wrong)}")
    readback = _read_back(run, lambda: _mapping(run.get(""), "repository"),
                          lambda repository: not _differing(repository, desired))
    wrong = _differing(readback, desired)
    if wrong:
        raise Refusal(f"repository settings readback differs for {', '.join(wrong)}")


def _branch_filters(run: _Run) -> Step:
    listing = run.get_optional(f"/contents/.github/workflows?ref={branch_model.MAIN}")
    if listing is None:
        return Step("branch-filters", "done", "no workflows on main")
    if not isinstance(listing, list):
        raise ReconcileError("GitHub API returned .github/workflows as something other than a directory")
    if len(listing) >= _CONTENTS_LIMIT:
        raise Refusal(f".github/workflows lists {len(listing)} entries, more than the contents API returns; check by hand")
    workflows: dict[str, str] = {}
    for entry in listing:
        entry = _mapping(entry, "workflow entry")
        path = entry.get("path")
        if entry.get("type") == "file" and isinstance(path, str) and path.endswith((".yml", ".yaml")):
            text = run.file(path, branch_model.MAIN)
            if text is None:
                raise ReconcileError(f"{path} disappeared while it was read")
            workflows[path] = text
    blocking, notices = scan_filters(workflows, run.options.keep_main)
    if blocking:
        raise Refusal("; ".join(blocking))
    return Step("branch-filters", "done", "; ".join(notices) or f"{len(workflows)} workflows run on dev")


def _own_head(run: _Run, pull: Mapping[str, Any]) -> bool:
    """The pull request's head branch lives in this repository, not in a fork."""
    head_repo = _mapping(pull.get("head"), "pull request head").get("repo")
    full_name = head_repo.get("full_name") if isinstance(head_repo, Mapping) else None
    return isinstance(full_name, str) and full_name.casefold() == run.repo.casefold()


def _head_ref(pull: Mapping[str, Any]) -> str:
    return str(_mapping(pull.get("head"), "pull request head").get("ref", ""))


def _is_release_please_head(name: str) -> bool:
    """A Release Please branch of main: exactly the head, or the head followed by ``--``."""
    return name == _RELEASE_PLEASE_HEAD or name.startswith(f"{_RELEASE_PLEASE_HEAD}--")


def _release_please_refs(run: _Run) -> list[str]:
    names = [str(_mapping(item, "ref").get("ref", "")).removeprefix("refs/heads/") for item in
             _paged(run.client, f"/repos/{run.repo}/git/matching-refs/heads/{_segments(_RELEASE_PLEASE_HEAD)}")]
    return [name for name in names if _is_release_please_head(name)]


def _release_please(run: _Run) -> Step:
    for status in ("in_progress", "queued"):
        runs = _mapping(run.get(f"/actions/runs?branch={branch_model.MAIN}&status={status}&per_page=1"), "workflow runs")
        if runs.get("total_count") or runs.get("workflow_runs"):
            raise Refusal(f"a workflow run on {branch_model.MAIN} is queued or in progress; "
                          "let it finish (a Release Please publish must complete), then re-run")
    pulls = [pull for pull in run.open_pulls() if _is_release_please_head(_head_ref(pull)) and _own_head(run, pull)]
    refs = _release_please_refs(run)
    pull_numbers = [_pull_number(pull) for pull in pulls]
    numbers = ", ".join(f"#{number}" for number in pull_numbers)
    if pulls and not run.options.close_release_please:
        raise Refusal(f"Release Please PR {numbers} is open: merge it and let its publish finish, "
                      "or pass --close-release-please")
    if not pulls and (not refs or not run.options.close_release_please):
        detail = f"left branches: {', '.join(refs)}" if refs else "no open Release Please PR"
        return Step("release-please", "done", detail)
    detail = f"close {numbers or 'no PR'}; delete {', '.join(refs) or 'no branch'}"
    if run.apply:
        for number in pull_numbers:
            run.send("PATCH", f"/pulls/{number}", {"state": "closed"})
            pull = _read_back(run, lambda: _mapping(run.get(f"/pulls/{number}"), "pull request"),
                              lambda readback: readback.get("state") == "closed")
            if pull.get("state") != "closed":
                raise Refusal(f"pull request #{number} is still open after closing it")
        for ref in refs:
            run.send("DELETE", f"/git/refs/heads/{_segments(ref)}")
        if _release_please_refs(run):
            raise Refusal("Release Please branches are still present after deleting them")
    return Step("release-please", _outcome(run, True), detail)


def _required_contexts(ruleset: Mapping[str, Any] | None) -> list[str]:
    if ruleset is None:
        return []
    contexts: list[str] = []
    for rule in ruleset.get("rules") or []:
        rule = _mapping(rule, "ruleset rule")
        if rule.get("type") == "required_status_checks":
            parameters = _mapping(rule.get("parameters"), "status-check parameters")
            for item in parameters.get("required_status_checks") or []:
                context = _mapping(item, "status check").get("context")
                if isinstance(context, str) and context.strip():
                    contexts.append(context)
    return contexts


def _label(ruleset: Mapping[str, Any]) -> str:
    return f"{ruleset.get('id')} ({ruleset.get('name')})"


def _ref_patterns(ruleset: Mapping[str, Any], key: str) -> list[Any]:
    ref_name = _mapping(_mapping(ruleset.get("conditions"), "ruleset conditions").get("ref_name"), "ref_name")
    patterns = ref_name.get(key) or []
    return patterns if isinstance(patterns, list) else []


def _includes(ruleset: Mapping[str, Any]) -> list[Any]:
    return _ref_patterns(ruleset, "include")


def _covers_main(ruleset: Mapping[str, Any]) -> bool:
    """A repository branch ruleset outside ci-kit/flow/ that names main or the default branch."""
    if (ruleset.get("target") != "branch" or ruleset.get("source_type", "Repository") != "Repository"
            or str(ruleset.get("name", "")).startswith(_FLOW_PREFIX)):
        return False
    main_patterns = {f"refs/heads/{branch_model.MAIN}", "~DEFAULT_BRANCH"}
    if main_patterns & set(_ref_patterns(ruleset, "exclude")):
        return False
    return bool(main_patterns & set(_includes(ruleset)))


def _legacy_candidates(run: _Run) -> tuple[list[Mapping[str, Any]], list[str]]:
    """Return the repository rulesets outside ci-kit/flow/ on main (or --legacy-ruleset) and organization notices."""
    rulesets = [_mapping(item, "ruleset") for item in list_rulesets(run.client, run.repo)]
    own = [item for item in rulesets if item.get("source_type", "Repository") == "Repository"]
    notices = [f"organization ruleset {_label(item)} is not managed here" for item in rulesets if item not in own]
    if run.options.legacy_ruleset is not None:
        detail = run.get_optional(f"/rulesets/{run.options.legacy_ruleset}")
        if detail is None:
            raise Refusal(f"ruleset {run.options.legacy_ruleset} does not exist")
        detail = _mapping(detail, "ruleset detail")
        if not _covers_main(detail):
            raise Refusal(f"ruleset {_label(detail)} does not cover {branch_model.MAIN}: it is a "
                          f"{detail.get('source_type', 'Repository')} {detail.get('target')} ruleset including "
                          f"{', '.join(map(str, _includes(detail))) or 'nothing'}")
        return [detail], notices
    candidates = []
    for item in own:
        if str(item.get("name", "")).startswith(_FLOW_PREFIX) or item.get("target") != "branch":
            continue
        detail = run.ruleset_detail(item.get("id"))
        if _covers_main(detail):
            candidates.append(detail)
    return candidates, notices


def _resolve_legacy(run: _Run) -> list[str]:
    """Find the hand-made ruleset the run disables; return notices about organization rulesets."""
    candidates, notices = _legacy_candidates(run)
    if len(candidates) > 1:
        raise Refusal(f"several hand-made rulesets protect {branch_model.MAIN}: "
                      f"{', '.join(_label(item) for item in candidates)}; pass --legacy-ruleset ID")
    run.legacy = candidates[0] if candidates else None
    return notices


def _guard_legacy(legacy: Mapping[str, Any]) -> None:
    """Refuse when disabling the legacy ruleset would drop protection the flow rulesets do not carry."""
    others = [str(ref) for ref in _includes(legacy) if ref not in (f"refs/heads/{branch_model.MAIN}", "~DEFAULT_BRANCH")]
    if others:
        raise Refusal(f"ruleset {_label(legacy)} also protects {', '.join(others)}; disabling it would remove their "
                      "protection. Narrow it to main by hand, or protect those branches with another ruleset, "
                      "then re-run.")
    types: list[str] = []
    for rule in legacy.get("rules") or []:
        rule = _mapping(rule, "ruleset rule")
        types.append(str(rule.get("type")))
        if rule.get("type") == "pull_request":
            parameters = _mapping(rule.get("parameters") or {}, "pull_request parameters")
            approvals = parameters.get("required_approving_review_count") or 0
            if approvals > branch_model.FLEET_APPROVALS:
                plural = "" if approvals == 1 else "s"
                raise Refusal(f"ruleset {_label(legacy)} requires {approvals} approval{plural}; the flow rulesets "
                              f"require {branch_model.FLEET_APPROVALS}. Change it by hand first, then re-run.")
            for key, what in (("require_code_owner_review", "code-owner review"),
                              ("require_last_push_approval", "last-push approval"),
                              ("required_review_thread_resolution", "review thread resolution")):
                if parameters.get(key):
                    raise Refusal(f"ruleset {_label(legacy)} requires {what}; the flow rulesets do not. "
                                  "Change it by hand first, then re-run.")
        if rule.get("type") == "required_status_checks":
            parameters = _mapping(rule.get("parameters") or {}, "status-check parameters")
            for check in parameters.get("required_status_checks") or []:
                check = _mapping(check, "status check")
                if check.get("integration_id") is not None:
                    raise Refusal(f"ruleset {_label(legacy)} binds check {check.get('context')!r} to app "
                                  f"{check.get('integration_id')}; the flow rulesets bind no check to an app. "
                                  "Change it by hand first, then re-run.")
    extra = sorted(set(types) - _LEGACY_RULES)
    if extra:
        raise Refusal(f"ruleset {_label(legacy)} has rules the flow rulesets do not have: {', '.join(extra)}. "
                      "Move or remove them by hand first, then re-run.")


def _reconcile_profile(run: _Run, profile: str, checks: list[str], revision: str | None,
                       allow_unpublished: list[str]) -> Step:
    name = f"ruleset-{profile}"
    try:
        result = reconcile(run.client, run.repo, None, checks, revision, "active", not run.apply, profile=profile,
                           approvals=branch_model.FLEET_APPROVALS, allow_unpublished=allow_unpublished)
    except ReconcileError as exc:
        if "not published" in str(exc):
            raise Refusal(f"{exc}; pass --checks-revision with the head SHA of a recent pull request") from exc
        raise
    action = result.get("action")
    return Step(name, _outcome(run, action != "noop"), f"{branch_model.PROFILES[profile].name}: {action}")


def _dev_exists(run: _Run) -> bool:
    """Whether dev exists; refuse when it does but lacks commits of main."""
    dev = branch_model.DEV
    if run.get_optional(f"/git/ref/heads/{dev}") is None:
        return False
    compare = _mapping(run.get(f"/compare/{dev}...{branch_model.MAIN}"), "comparison")
    if compare.get("status") not in ("behind", "identical"):
        raise Refusal(f"{dev} exists but lacks commits of {branch_model.MAIN} (compare status "
                      f"{compare.get('status')}); merge {branch_model.MAIN} into {dev} first")
    return True


def _release_module_installed(run: _Run, ref: str) -> None:
    if run.file(_RELEASE_ANSWERS, ref) is None and run.file(_DECLARATION, ref) is None:
        raise Refusal(f"the release module is not installed: neither {_RELEASE_ANSWERS} nor {_DECLARATION} at {ref}")


def _resolve_protection(run: _Run) -> None:
    """Read-only refusals of ruleset-main, run before anything is closed or deleted."""
    _release_module_installed(run, branch_model.DEV if _dev_exists(run) else branch_model.MAIN)
    run.notices = _resolve_legacy(run)
    if run.legacy is not None and run.legacy.get("enforcement") != "disabled":
        _guard_legacy(run.legacy)
    checks = list(run.options.checks) or _required_contexts(run.legacy) or _required_contexts(run.flow_ruleset("dev"))
    run.checks = sorted(set(checks) - {branch_model.GUARD_CONTEXT})
    if not run.checks:
        raise Refusal("no required checks found on a legacy ruleset or ci-kit/flow/dev; pass --check")
    revision = run.options.checks_revision or run.main_sha()
    missing = sorted(set(run.checks) - check_contexts(run.client, run.repo, revision))
    if missing:
        raise Refusal(f"required check context(s) not published for {revision}: {', '.join(missing)}; "
                      "pass --checks-revision with the head SHA of a recent pull request")


def _ruleset_main(run: _Run) -> Step:
    revision = run.options.checks_revision or run.main_sha()
    step = _reconcile_profile(run, "main", [*run.checks, branch_model.GUARD_CONTEXT], revision,
                              [branch_model.GUARD_CONTEXT])
    return Step(step.name, step.status, "; ".join([step.detail, *run.notices]))


def _dev_branch(run: _Run) -> Step:
    dev = branch_model.DEV
    if _dev_exists(run):
        return Step("dev-branch", "done", f"{dev} contains {branch_model.MAIN}")
    sha = run.main_sha()
    if run.apply:
        run.send("POST", "/git/refs", {"ref": f"refs/heads/{dev}", "sha": sha})
        readback = _mapping(run.get(f"/git/ref/heads/{dev}"), "ref")
        if _mapping(readback.get("object"), "ref object").get("sha") != sha:
            raise Refusal(f"{dev} readback does not point at {sha}")
    return Step("dev-branch", _outcome(run, True), f"create {dev} at {sha}")


def _desired_settings(current: Mapping[str, Any]) -> dict[str, Any]:
    message, squash = current.get("merge_commit_message"), current.get("squash_merge_commit_message")
    return {**branch_model.REPOSITORY_SETTINGS,
            "merge_commit_message": message if message in _PR_TITLE_MESSAGES else "PR_BODY",
            "squash_merge_commit_message": squash if squash in _PR_TITLE_SQUASH_MESSAGES else "COMMIT_MESSAGES"}


def _settings(run: _Run) -> Step:
    current = _mapping(run.get(""), "repository")
    desired = _desired_settings(current)
    differ = _differing(current, desired)
    if not differ:
        return Step("settings", "done", "merge settings match")
    if run.apply:
        run.report.settings_before = {key: current.get(key) for key in _SETTINGS_KEYS}
        _patch_settings(run, desired)
    return Step("settings", _outcome(run, True), f"set {', '.join(differ)}")


def _main_protection_ready(run: _Run) -> None:
    if run.status("ruleset-main") != "would-change":
        main_ruleset = run.flow_ruleset("main")
        if main_ruleset is None or main_ruleset.get("enforcement") != "active":
            raise Refusal(f"{branch_model.PROFILES['main'].name} is not active: protect main first")


def _default_branch(run: _Run) -> Step:
    return _switch_default(run, branch_model.DEV, lambda: _main_protection_ready(run))


def _legacy_ruleset(run: _Run) -> Step:
    if run.legacy is None:
        return Step("legacy-ruleset", "done", "no hand-made ruleset protects main")
    legacy = run.ruleset_detail(run.legacy.get("id"))
    label = _label(legacy)
    if legacy.get("enforcement") == "disabled":
        return Step("legacy-ruleset", "done", f"ruleset {label} is disabled")
    if run.apply:
        _set_enforcement(run, legacy, "disabled")
    return Step("legacy-ruleset", _outcome(run, True), f"disable ruleset {label}")


def _retarget(run: _Run) -> Step:
    numbers, left = [], []
    dev, main = branch_model.DEV, branch_model.MAIN
    for pull in run.open_pulls():
        head = _head_ref(pull)
        base = _mapping(pull.get("base"), "pull request base").get("ref")
        if base != main or head.startswith((branch_model.RELEASE_PREFIX, "release-please--")):
            continue
        if head == dev and _own_head(run, pull):
            left.append(f"left #{_pull_number(pull)} ({dev} \u2192 {main}) as it is: close it")
        else:
            numbers.append(_pull_number(pull))
    if not numbers:
        return Step("retarget", "done", "; ".join([f"no open pull request to retarget into {dev}", *left]))
    if run.apply:
        _retarget_to(run, numbers, dev)
    return Step("retarget", _outcome(run, True),
                "; ".join([f"retarget {', '.join(f'#{n}' for n in numbers)} to {dev}", *left]))


def _derive_from(run: _Run, config_text: str, ref: str) -> dict[str, Any]:
    try:
        config = json.loads(config_text)
    except json.JSONDecodeError as exc:
        raise Refusal(f"{_RELEASE_PLEASE_DIR}/config.json at {ref} is not valid JSON") from exc
    if not isinstance(config, Mapping):
        raise Refusal(f"{_RELEASE_PLEASE_DIR}/config.json at {ref} is not an object")
    return derive_release_answers(config, run.file(_VERSION_TXT, ref) is not None)


def _flow_pr(run: _Run) -> Step:
    ref = branch_model.MAIN if run.status("dev-branch") == "would-change" else branch_model.DEV
    has_release_please = run.get_optional(f"/contents/{_segments(_RELEASE_PLEASE_DIR)}?ref={quote(ref, safe='')}") is not None
    text = run.file(_RELEASE_ANSWERS, ref)
    if text is None:
        if run.file(_DECLARATION, ref) is None:
            raise Refusal(f"the release module is not installed: neither {_RELEASE_ANSWERS} nor {_DECLARATION} at {ref}")
        if has_release_please:
            return Step("flow-pr", "pending", f"{ref} carries {_DECLARATION} (no Copier answers) and still has "
                                              f"{_RELEASE_PLEASE_DIR}/: `git rm -r {_RELEASE_PLEASE_DIR}/`")
        return Step("flow-pr", "done", f"{ref} carries {_DECLARATION} (no Copier answers)")
    try:
        answers = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise Refusal(f"{_RELEASE_ANSWERS} at {ref} is not valid YAML") from exc
    if not isinstance(answers, Mapping):
        raise Refusal(f"{_RELEASE_ANSWERS} at {ref} is not a mapping")
    if answers.get("release_flow") == "branch" and not has_release_please:
        return Step("flow-pr", "done", f"{ref} runs release_flow: branch")
    config_text = run.file(f"{_RELEASE_PLEASE_DIR}/config.json", ref)
    if config_text is not None:
        try:
            run.report.derived_answers = _derive_from(run, config_text, ref)
        except Refusal as exc:
            return Step("flow-pr", "pending", f"{exc}; write the answers by hand, open the flow PR into "
                                              f"{branch_model.DEV} and `git rm -r {_RELEASE_PLEASE_DIR}/`")
    elif answers.get("release_flow") != "branch":
        raise Refusal(f"no {_RELEASE_PLEASE_DIR}/config.json at {ref} to derive the answers from")
    else:
        return Step("flow-pr", "pending", f"{_RELEASE_PLEASE_DIR}/ is still present at {ref} without a readable "
                                          f"config.json: write the answers by hand and `git rm -r {_RELEASE_PLEASE_DIR}/`")
    return Step("flow-pr", "pending", f"open the flow PR into {branch_model.DEV} with these answers "
                                      f"and `git rm -r {_RELEASE_PLEASE_DIR}/`")


def _peeled_tag(run: _Run, tag: str) -> str | None:
    """Return the commit a tag points at, peeling annotated tags; ``None`` when the tag is absent."""
    data = run.get_optional(f"/git/ref/tags/{_segments(tag)}")
    if data is None:
        return None
    target = _mapping(_mapping(data, "ref").get("object"), "ref object")
    for _ in range(_PAGE_LIMIT):
        sha = _sha(target.get("sha"), f"tag {tag}")
        if target.get("type") != "tag":
            return sha
        target = _mapping(_mapping(run.get(f"/git/tags/{sha}"), "tag object").get("object"), "tag target")
    raise ReconcileError(f"tag {tag} nests more than {_PAGE_LIMIT} tag objects")


def _baseline_tag(run: _Run) -> Step:
    tag, source = run.options.baseline_tag, run.options.baseline_from
    assert tag is not None and source is not None
    sha = _peeled_tag(run, source)
    if sha is None:
        raise Refusal(f"tag {source} does not exist")
    present = _peeled_tag(run, tag)
    if present == sha:
        return Step("baseline-tag", "done", f"{tag} points at {sha}")
    if present is not None:
        raise Refusal(f"{tag} already points at {present}, not {sha}; a tag is never moved")
    if run.apply:
        run.send("POST", "/git/refs", {"ref": f"refs/tags/{tag}", "sha": sha})
        if _peeled_tag(run, tag) != sha:
            raise Refusal(f"{tag} readback does not point at {sha}")
    return Step("baseline-tag", _outcome(run, True), f"create {tag} at {sha} ({source})")


def _run_steps(run: _Run, steps: list[tuple[str, Callable[[_Run], Step | None]]]) -> bool:
    """Run steps in order; return False after the first refusal."""
    for name, step in steps:
        try:
            result = step(run)
        except (ReconcileError, Refusal) as exc:
            run.report.steps.append(Step(name, "refused", str(exc)))
            return False
        except Exception as exc:  # noqa: BLE001 - the report collected so far must survive any failure
            run.report.steps.append(Step(name, "refused", f"unexpected {type(exc).__name__}: {exc}"))
            return False
        if result is not None:
            run.report.steps.append(result)
    return True


def migrate(client: GitHubClient, repo: str, options: Options, *, apply: bool,
            clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> Report:
    """Run the forward steps in order; the first refusal stops the run."""
    run = _Run(client, repo, options, apply, clock=clock, sleep=sleep)
    steps: list[tuple[str, Callable[[_Run], Step | None]]] = [
        ("branch-filters", _branch_filters),
        ("ruleset-main", _resolve_protection),
        ("release-please", _release_please),
        ("ruleset-main", _ruleset_main),
        ("dev-branch", _dev_branch),
        ("ruleset-dev", lambda run: _reconcile_profile(run, "dev", run.checks,
                                                       run.options.checks_revision or run.main_sha(), [])),
        ("settings", _settings),
        ("default-branch", _default_branch),
        ("ruleset-release", lambda run: _reconcile_profile(run, "release", [], None, [])),
        ("ruleset-tags", lambda run: _reconcile_profile(run, "tags", [], None, [])),
        ("legacy-ruleset", _legacy_ruleset),
        ("retarget", _retarget),
        ("flow-pr", _flow_pr),
    ]
    if options.baseline_tag is not None:
        steps.append(("baseline-tag", _baseline_tag))
    if not _run_steps(run, steps):
        return run.report
    pending = any(step.status == "pending" for step in run.report.steps)
    run.report.steps.append(Step(
        "next", "pending" if pending else "done",
        f"{'finish the pending steps, then ' if pending else ''}run `ci-kit release doctor --repository {repo}`, "
        f"then dispatch Release on {branch_model.DEV} with dry-run: true",
    ))
    return run.report


_MERGE_DEV_TITLE = f"chore(ci): merge {branch_model.DEV} back into {branch_model.MAIN}"
_ROLLBACK_PROFILES = ("dev", "main", "release")
_MANUAL_ROLLBACK = ("revert the flow PR; if releases were cut under the new flow, set "
                    ".github/release-please/manifest.json to the latest tag's version before re-enabling Release Please")


def _read_settings_file(path: str, repo: str, *, flag: str = "--settings-from",
                        require_repository: bool = False) -> dict[str, Any] | None:
    """Read ``settings_before`` from a forward report of ``repo``; only the recorded keys with their types pass.

    A ``repository`` field that differs from ``repo`` always refuses. A report without the field is
    accepted unless ``require_repository`` is set: reports written before the field existed have none,
    so ``--settings-from`` accepts them, while the carry-over of ``--report`` requires the field.
    ``None`` means the forward run recorded no change: ``settings_before`` is null in a report that
    names ``repo``.
    """
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise Refusal(f"{flag} {path}: cannot read it: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise Refusal(f"{flag} {path} is not JSON: {exc}") from exc
    if isinstance(document, dict) and "repository" in document and document["repository"] != repo:
        raise Refusal(f"{flag} {path} is the report of {document['repository']!r}, not {repo!r}")
    if require_repository and not (isinstance(document, dict) and "repository" in document):
        raise Refusal(f"{flag} {path} names no repository")
    settings = document.get("settings_before") if isinstance(document, dict) else None
    if (settings is None and isinstance(document, dict) and "settings_before" in document
            and document.get("repository") == repo):
        return None
    if not isinstance(settings, dict):
        raise Refusal(f"{flag} {path} has no settings_before object")
    unknown, missing = sorted(set(settings) - set(_SETTINGS_KEYS)), sorted(set(_SETTINGS_KEYS) - set(settings))
    if unknown or missing:
        raise Refusal(f"{flag} {path}: settings_before must have exactly the keys {', '.join(_SETTINGS_KEYS)}"
                      f"{'; unknown: ' + ', '.join(unknown) if unknown else ''}"
                      f"{'; missing: ' + ', '.join(missing) if missing else ''}")
    for key in _SETTINGS_KEYS:
        expected = type(branch_model.REPOSITORY_SETTINGS.get(key, ""))
        if type(settings[key]) is not expected:
            raise Refusal(f"{flag} {path}: settings_before.{key} must be a {expected.__name__}")
    return {key: settings[key] for key in _SETTINGS_KEYS}


def _rollback_settings_file(run: _Run) -> None:
    if run.options.settings_from is not None:
        # An empty mapping: the forward run recorded no change, so there is nothing to restore.
        run.restore_settings = _read_settings_file(run.options.settings_from, run.repo) or {}


def _rollback_legacy(run: _Run) -> Step:
    candidates, _ = _legacy_candidates(run)
    disabled = [item for item in candidates if item.get("enforcement") == "disabled"]
    if len(disabled) > 1:
        raise Refusal(f"several disabled rulesets could protect {branch_model.MAIN}: "
                      f"{', '.join(_label(item) for item in disabled)}; pass --legacy-ruleset ID")
    if not disabled:
        active = [item for item in candidates if item.get("enforcement") == "active"]
        if not active:
            main = branch_model.MAIN
            waiting = [item for item in candidates if item.get("enforcement") != "disabled"]
            if waiting:
                hint = (f"ruleset {', '.join(_label(item) for item in waiting)} is in "
                        f"{', '.join(sorted({str(item.get('enforcement')) for item in waiting}))}: make it active by hand, "
                        "then re-run")
            else:
                hint = (f"{main} has only {branch_model.PROFILES['main'].name}: create a ruleset on {main} by hand, "
                        "or name the one to re-enable with --legacy-ruleset ID, then re-run")
            raise Refusal(f"no ruleset to re-enable: {main} would be left with no pull-request rule; {hint}")
        run.legacy = active[0]
        return Step("legacy-ruleset", "done", f"ruleset {', '.join(_label(item) for item in active)} is active")
    legacy = run.legacy = disabled[0]
    if run.apply:
        run.legacy = _set_enforcement(run, legacy, "active")
    return Step("legacy-ruleset", _outcome(run, True), f"re-enable ruleset {_label(legacy)}")


def _rollback_default_branch(run: _Run) -> Step:
    return _switch_default(run, branch_model.MAIN)


def _main_kept_protected(run: _Run) -> None:
    """Refuse to disable ci-kit/flow/main unless the re-enabled legacy ruleset covers main right now."""
    if run.legacy is None:
        raise Refusal(f"no legacy ruleset covers {branch_model.MAIN}")
    legacy = run.ruleset_detail(run.legacy.get("id"))
    if not _covers_main(legacy):
        raise Refusal(f"ruleset {_label(legacy)} does not cover {branch_model.MAIN}; "
                      f"{branch_model.MAIN} would be left unprotected")
    if legacy.get("enforcement") != "active":
        raise Refusal(f"ruleset {_label(legacy)} is not active; {branch_model.MAIN} would be left unprotected")
    if f"refs/heads/{branch_model.MAIN}" in _includes(legacy):
        return
    if _mapping(run.get(""), "repository").get("default_branch") != branch_model.MAIN:
        raise Refusal(f"ruleset {_label(legacy)} covers the default branch, which is not {branch_model.MAIN}; "
                      f"{branch_model.MAIN} would be left unprotected")


def _rollback_flow_rulesets(run: _Run) -> Step:
    active = [(profile, ruleset) for profile in _ROLLBACK_PROFILES
              if (ruleset := run.flow_ruleset(profile)) is not None and ruleset.get("enforcement") != "disabled"]
    if not active:
        return Step("flow-rulesets", "done", "the dev, main and release flow rulesets are disabled")
    names = ", ".join(str(ruleset.get("name")) for _, ruleset in active)
    if run.apply:
        _main_kept_protected(run)
        for _, ruleset in active:
            _set_enforcement(run, ruleset, "disabled")
    return Step("flow-rulesets", _outcome(run, True), f"disable {names}; ci-kit/flow/tags stays active")


def _rollback_retarget(run: _Run) -> Step:
    numbers, kept = [], []
    for pull in run.open_pulls():
        head = str(_mapping(pull.get("head"), "pull request head").get("ref", ""))
        if _mapping(pull.get("base"), "pull request base").get("ref") != branch_model.DEV:
            continue
        if head.startswith(branch_model.BACK_MERGE_PREFIX):
            kept.append(f"#{_pull_number(pull)} ({head})")
        else:
            numbers.append(_pull_number(pull))
    left = f"; left on {branch_model.DEV}: {', '.join(kept)}" if kept else ""
    if not numbers:
        return Step("retarget", "done", f"no open pull request to retarget into {branch_model.MAIN}{left}")
    if run.apply:
        _retarget_to(run, numbers, branch_model.MAIN)
    return Step("retarget", _outcome(run, True),
                f"retarget {', '.join(f'#{n}' for n in numbers)} to {branch_model.MAIN}{left}")


def _merge_dev_detail(number: int) -> str:
    dev, main = branch_model.DEV, branch_model.MAIN
    return (f"merge #{number} ({dev} into {main}) with a merge commit, or delete {dev} after a squash merge: "
            f"otherwise {dev} stays diverged from {main} and this step never reads done")


def _merge_dev(run: _Run) -> Step:
    dev, main = branch_model.DEV, branch_model.MAIN
    if run.get_optional(f"/git/ref/heads/{dev}") is None:
        return Step("merge-dev", "done", f"no {dev} branch")
    compare = _mapping(run.get(f"/compare/{main}...{dev}"), "comparison")
    if compare.get("status") in ("behind", "identical"):
        return Step("merge-dev", "done", f"{main} contains {dev}")
    existing = [pull for pull in run.open_pulls()
                if _head_ref(pull) == dev and _own_head(run, pull)
                and _mapping(pull.get("base"), "pull request base").get("ref") == main]
    if existing:
        return Step("merge-dev", "pending", _merge_dev_detail(_pull_number(existing[0])))
    if not run.apply:
        return Step("merge-dev", "would-change", f"open a pull request {dev} into {main}, then merge it")
    created = _mapping(run.send("POST", "/pulls", {"head": dev, "base": main, "title": _MERGE_DEV_TITLE}),
                       "pull request")
    number = _pull_number(created)
    readback = _mapping(run.get(f"/pulls/{number}"), "pull request")
    if _mapping(readback.get("base"), "pull request base").get("ref") != main or readback.get("state") != "open":
        raise Refusal(f"pull request #{number} readback is not an open pull request into {main}")
    return Step("merge-dev", "pending", _merge_dev_detail(number))


def _rollback_settings(run: _Run) -> Step:
    current = _mapping(run.get(""), "repository")
    if run.restore_settings is None:
        today = ", ".join(f"{key}={current.get(key)}" for key in _SETTINGS_KEYS)
        return Step("settings", "pending", f"pass --settings-from <forward report> to restore them; today: {today}")
    if not run.restore_settings:
        return Step("settings", "done", "the forward run recorded no change to the merge settings; nothing to restore")
    differ = _differing(current, run.restore_settings)
    if not differ:
        return Step("settings", "done", "merge settings match the forward report")
    if run.apply:
        _patch_settings(run, run.restore_settings)
    return Step("settings", _outcome(run, True), f"restore {', '.join(differ)}")


def _manual(run: _Run) -> Step:
    """Done only when dev is merged and main's answers and declaration no longer say the branch flow."""
    if run.status("merge-dev") != "done":
        return Step("manual", "pending", _MANUAL_ROLLBACK)
    answers_text = run.file(_RELEASE_ANSWERS, branch_model.MAIN)
    try:
        answers = yaml.safe_load(answers_text) if answers_text is not None else None
    except yaml.YAMLError:
        return Step("manual", "pending", f"{_RELEASE_ANSWERS} on {branch_model.MAIN} is not valid YAML; "
                                         f"{_MANUAL_ROLLBACK}")
    if isinstance(answers, Mapping) and answers.get("release_flow") == "branch":
        return Step("manual", "pending", _MANUAL_ROLLBACK)
    declaration_text = run.file(_DECLARATION, branch_model.MAIN)
    if declaration_text is not None:
        try:
            declaration = yaml.safe_load(declaration_text)
        except yaml.YAMLError:
            declaration = None
        if not isinstance(declaration, Mapping):
            return Step("manual", "pending", f"{_DECLARATION} on {branch_model.MAIN} is not a readable mapping; "
                                             f"{_MANUAL_ROLLBACK}")
        if declaration.get("flow") == "branch":
            return Step("manual", "pending", f"{_DECLARATION} on {branch_model.MAIN} still says flow: branch: "
                                             f"revert the trunk pull request; {_MANUAL_ROLLBACK}")
    return Step("manual", "done", f"{branch_model.MAIN} no longer runs the branch flow; if releases were cut "
                                  "under the new flow, check that .github/release-please/manifest.json holds the "
                                  "latest tag's version before re-enabling Release Please")


def rollback(client: GitHubClient, repo: str, options: Options, *, apply: bool,
             clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> Report:
    """Return a migrated repository to trunk, keeping main protected at every step."""
    run = _Run(client, repo, options, apply, clock=clock, sleep=sleep)
    _run_steps(run, [
        ("settings", _rollback_settings_file),
        ("legacy-ruleset", _rollback_legacy),
        ("default-branch", _rollback_default_branch),
        ("flow-rulesets", _rollback_flow_rulesets),
        ("retarget", _rollback_retarget),
        ("merge-dev", _merge_dev),
        ("settings", _rollback_settings),
        ("manual", _manual),
    ])
    return run.report


def exit_code(report: Report) -> int:
    """Map a report to the exit status: 2 refused, 3 a manual step pending, else 0."""
    if any(step.status == "refused" for step in report.steps):
        return 2
    return 3 if any(step.status == "pending" for step in report.steps) else 0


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


_FORWARD_ONLY = (("checks", "--check"), ("checks_revision", "--checks-revision"), ("keep_main", "--keep-main"),
                 ("close_release_please", "--close-release-please"), ("baseline_tag", "--baseline-tag"),
                 ("baseline_from", "--baseline-from"))


def _flag_error(args: argparse.Namespace) -> str | None:
    """A flag the chosen direction never reads; ``None`` when the combination is valid."""
    if not args.rollback:
        return "--settings-from is read only with --rollback" if args.settings_from is not None else None
    ignored = [flag for key, flag in _FORWARD_ONLY if getattr(args, key) not in (None, False, [])]
    return f"{', '.join(ignored)}: not read by --rollback" if ignored else None


def main(argv: list[str] | None = None) -> int:
    """Run the migration and print its report; exit status from the step statuses."""
    command = parser()
    args = command.parse_args(argv)
    if not _REPO.fullmatch(args.repo):
        command.error("--repo must be OWNER/REPOSITORY")
    if (error := _flag_error(args)) is not None:
        command.error(error)
    if (args.baseline_tag is None) != (args.baseline_from is None):
        command.error("--baseline-tag and --baseline-from go together")
    if args.baseline_tag is not None and not _VERSION_TAG.fullmatch(args.baseline_tag):
        command.error("--baseline-tag must be vX.Y.Z")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("ERROR: set GH_TOKEN or GITHUB_TOKEN; credentials are never accepted as CLI arguments", file=sys.stderr)
        return 2
    options = Options(
        checks=tuple(args.checks), checks_revision=args.checks_revision, legacy_ruleset=args.legacy_ruleset,
        keep_main=tuple(args.keep_main), close_release_please=args.close_release_please,
        baseline_tag=args.baseline_tag, baseline_from=args.baseline_from, rollback=args.rollback,
        settings_from=args.settings_from, report=args.report,
    )
    report = (rollback if args.rollback else migrate)(GitHubClient(token), args.repo, options, apply=args.apply)
    if report.settings_before is None and args.report and Path(args.report).is_file():
        try:
            report.settings_before = _read_settings_file(args.report, args.repo, flag="--report",
                                                         require_repository=True)
        except Refusal as exc:
            print(f"NOTE: overwriting --report {args.report}; its settings are not carried over: {exc}",
                  file=sys.stderr)
    text = json.dumps(asdict(report), indent=2, sort_keys=True)
    print(text)
    if args.report:
        try:
            Path(args.report).write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"ERROR: cannot write --report {args.report}: {exc}", file=sys.stderr)
            return 2
    refused = [step for step in report.steps if step.status == "refused"]
    if refused:
        print(f"ERROR: {refused[0].name}: {refused[0].detail}", file=sys.stderr)
    return exit_code(report)


if __name__ == "__main__":
    raise SystemExit(main())
