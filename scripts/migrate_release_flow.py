#!/usr/bin/env python3
"""Move one repository from trunk to the dev -> release/X.Y.Z -> main release flow.

Runbook: check the workflow branch filters; protect main, create and protect dev, apply
the merge settings and make dev the default branch; create the release and tags rulesets
and disable the hand-made one; retarget open PRs to dev; check the flow PR.
--delete-legacy-ruleset instead deletes the disabled hand-made ruleset once the four flow
rulesets are active and dev is the default branch.
Dry-run by default; --apply mutates; every step reads its result back.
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


@dataclass(frozen=True)
class Options:
    """The CLI flags of one run, without --repo and --apply."""

    checks: tuple[str, ...] = ()
    checks_revision: str | None = None
    legacy_ruleset: int | None = None
    keep_main: tuple[str, ...] = ()
    baseline_tag: str | None = None
    baseline_from: str | None = None
    report: str | None = None
    delete_legacy: bool = False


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


def _release_answers(run: _Run, ref: str) -> Mapping[str, Any] | None:
    """The release module's Copier answers at ``ref``; refuse answers of the Release Please flow (CIK-REL-016)."""
    text = run.file(_RELEASE_ANSWERS, ref)
    if text is None:
        return None
    try:
        answers = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise Refusal(f"{_RELEASE_ANSWERS} at {ref} is not valid YAML") from exc
    if not isinstance(answers, Mapping):
        raise Refusal(f"{_RELEASE_ANSWERS} at {ref} is not a mapping")
    if "release_flow" in answers or "release_mode" in answers:
        flow = answers.get("release_flow", "release-please")
        if flow != "branch":
            raise Refusal(f"release_flow: {flow} is not supported since ci-kit 5.0.0 (CIK-REL-016); "
                          "migrate with ci-kit v4.6.x")
    return answers


def _release_module_installed(run: _Run, ref: str) -> None:
    if _release_answers(run, ref) is None and run.file(_DECLARATION, ref) is None:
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
        if base != main or head.startswith(branch_model.RELEASE_PREFIX):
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


def _flow_pr(run: _Run) -> Step:
    ref = branch_model.MAIN if run.status("dev-branch") == "would-change" else branch_model.DEV
    has_release_please = run.get_optional(f"/contents/{_segments(_RELEASE_PLEASE_DIR)}?ref={quote(ref, safe='')}") is not None
    if _release_answers(run, ref) is None:
        if run.file(_DECLARATION, ref) is None:
            raise Refusal(f"the release module is not installed: neither {_RELEASE_ANSWERS} nor {_DECLARATION} at {ref}")
        if has_release_please:
            return Step("flow-pr", "pending", f"{ref} carries {_DECLARATION} (no Copier answers) and still has "
                                              f"{_RELEASE_PLEASE_DIR}/: `git rm -r {_RELEASE_PLEASE_DIR}/`")
        return Step("flow-pr", "done", f"{ref} carries {_DECLARATION} (no Copier answers)")
    if has_release_please:
        return Step("flow-pr", "pending", f"{ref} still has {_RELEASE_PLEASE_DIR}/: `git rm -r {_RELEASE_PLEASE_DIR}/`")
    return Step("flow-pr", "done", f"{ref} runs the branch flow")


def _flow_rulesets(run: _Run) -> Step:
    names, problems = [], []
    for profile in branch_model.PROFILES:
        name = branch_model.PROFILES[profile].name
        names.append(name)
        ruleset = run.flow_ruleset(profile)
        if ruleset is None:
            problems.append(f"{name} is missing")
        elif ruleset.get("enforcement") != "active":
            problems.append(f"{name} is {ruleset.get('enforcement')}")
    if problems:
        raise Refusal(f"{'; '.join(problems)}: the legacy ruleset is deleted only while every flow ruleset is "
                      "active; finish the migration first")
    return Step("flow-rulesets", "done", f"{', '.join(names)} are active")


def _default_is_dev(run: _Run) -> Step:
    default = _mapping(run.get(""), "repository").get("default_branch")
    if default != branch_model.DEV:
        raise Refusal(f"default branch is {default}, not {branch_model.DEV}")
    return Step("default-branch", "done", f"default branch is {branch_model.DEV}")


def _delete_legacy(run: _Run) -> Step:
    candidates, _ = _legacy_candidates(run)
    if not candidates:
        return Step("legacy-ruleset", "done", f"no legacy ruleset covers {branch_model.MAIN}")
    if len(candidates) > 1:
        raise Refusal(f"several hand-made rulesets protect {branch_model.MAIN}: "
                      f"{', '.join(_label(item) for item in candidates)}; pass --legacy-ruleset ID")
    legacy = candidates[0]
    label = _label(legacy)
    enforcement = legacy.get("enforcement")
    if enforcement != "disabled":
        raise Refusal(f"ruleset {label} is {enforcement}: only a disabled legacy ruleset is deleted")
    _guard_legacy(legacy)
    if run.apply:
        identifier = _number(legacy.get("id"), "ruleset id")
        run.send("DELETE", f"/rulesets/{identifier}")
        try:
            readback = _read_back(run, lambda: run.get_optional(f"/rulesets/{identifier}"), lambda found: found is None)
        except ReconcileError as exc:
            raise Refusal(f"DELETE of ruleset {label} was sent; its read-back failed: {exc}. "
                          "Re-run the dry run to see whether it is gone") from exc
        if readback is not None:
            raise Refusal(f"ruleset {label} is still present after DELETE")
    return Step("legacy-ruleset", _outcome(run, True), f"delete ruleset {label}")


def delete_legacy_ruleset(client: GitHubClient, repo: str, options: Options, *, apply: bool,
                          clock: Callable[[], float] = time.monotonic,
                          sleep: Callable[[float], None] = time.sleep) -> Report:
    """Delete the disabled hand-made ruleset on main of a migrated repository; the first refusal stops the run."""
    run = _Run(client, repo, options, apply, clock=clock, sleep=sleep)
    _run_steps(run, [
        ("flow-rulesets", _flow_rulesets),
        ("default-branch", _default_is_dev),
        ("legacy-ruleset", _delete_legacy),
    ])
    return run.report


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


def _read_settings_file(path: str, repo: str, *, flag: str = "--report",
                        require_repository: bool = False) -> dict[str, Any] | None:
    """Read ``settings_before`` from a forward report of ``repo``; only the recorded keys with their types pass.

    A ``repository`` field that differs from ``repo`` always refuses. A report without the field is
    accepted unless ``require_repository`` is set; the carry-over of ``--report`` requires the field.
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
    command.add_argument("--rollback", action="store_true", help=argparse.SUPPRESS)
    command.add_argument("--check", action="append", default=[], dest="checks",
                         help="Required check context of the dev and main rulesets; repeatable")
    command.add_argument("--checks-revision", help="Commit SHA used to preflight the published check contexts")
    command.add_argument("--legacy-ruleset", type=int, help="ID of the hand-made ruleset to disable or delete")
    command.add_argument("--delete-legacy-ruleset", action="store_true",
                         help="Delete the disabled hand-made ruleset of a migrated repository instead of migrating")
    command.add_argument("--keep-main", action="append", default=[],
                         help="Workflow path that legitimately filters on main only; repeatable")
    command.add_argument("--baseline-tag", help="Baseline tag vX.Y.Z to create (with --baseline-from)")
    command.add_argument("--baseline-from", help="Existing tag whose commit the baseline tag points at")
    command.add_argument("--report", help="Write the run's report to this path")
    return command


def main(argv: list[str] | None = None) -> int:
    """Run the migration and print its report; exit status from the step statuses."""
    command = parser()
    args = command.parse_args(argv)
    if not _REPO.fullmatch(args.repo):
        command.error("--repo must be OWNER/REPOSITORY")
    if args.rollback:
        command.error("--rollback was removed in ci-kit 5.0.0: the Release Please flow no longer exists; "
                      "fix a release forward with a hotfix (docs/ci-kit.md, Releasing)")
    if args.delete_legacy_ruleset:
        for flag, value in (("--check", args.checks), ("--checks-revision", args.checks_revision),
                            ("--keep-main", args.keep_main), ("--baseline-tag", args.baseline_tag),
                            ("--baseline-from", args.baseline_from)):
            if value:
                command.error(f"{flag} does not go with --delete-legacy-ruleset")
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
        keep_main=tuple(args.keep_main), baseline_tag=args.baseline_tag, baseline_from=args.baseline_from,
        report=args.report, delete_legacy=args.delete_legacy_ruleset,
    )
    operation = delete_legacy_ruleset if options.delete_legacy else migrate
    report = operation(GitHubClient(token), args.repo, options, apply=args.apply)
    if report.settings_before is None and args.report and Path(args.report).is_file():
        try:
            report.settings_before = _read_settings_file(args.report, args.repo, require_repository=True)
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
