"""Read-only check that a GitHub repository is set up for the release flow.

Every call is a ``GET``. Each check reports ``ok``, ``warn``, ``fail`` or
``unknown`` (the token could not read what the check needs).
"""
from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

from . import branch_model
from .commits import last_tag
from .errors import ReleaseError
from .gh import Gh

Status = Literal["ok", "warn", "fail", "unknown"]

PAGE_SIZE = 100
RECENT_PULLS = 30
CLIENT_ID_VARIABLE = "RELEASE_APP_CLIENT_ID"
PRIVATE_KEY_SECRET = "RELEASE_APP_PRIVATE_KEY"
FLOW_PREFIX = branch_model.FLOW_RULESET_PREFIX
ANSWERS_FILE = branch_model.RELEASE_ANSWERS
DECLARATION = branch_model.DECLARATION
RELEASE_PLEASE_DIR = branch_model.RELEASE_PLEASE_DIR
STACKING_INCLUDES = ("~DEFAULT_BRANCH", f"refs/heads/{branch_model.DEV}", f"refs/heads/{branch_model.MAIN}")
# Accepted on the dev and main rulesets: the reconciler writes it with --codeql-alert-threshold.
OPTIONAL_RULES = {branch_model.DEV: {"code_scanning"}, branch_model.MAIN: {"code_scanning"}}
HIDDEN_BYPASS = "token cannot see the bypass list (it needs to be able to edit rulesets)"
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str


class _Unreadable(ReleaseError):
    """A failed read, carrying what was being read for the 'token cannot read' detail."""

    def __init__(self, what: str, error: ReleaseError) -> None:
        super().__init__(str(error), status=error.status)
        self.what = what


def _unknown(name: str, error: ReleaseError) -> Check:
    if isinstance(error, _Unreadable) and error.status in (403, 404):
        return Check(name, "unknown", f"token cannot read {error.what}")
    return Check(name, "unknown", str(error))


class _Reader:
    """Caches every GET, including its failure, so checks that share a source call it once."""

    def __init__(self, gh: Gh, repository: str) -> None:
        self._gh = gh
        self.repository = repository
        self.base = f"repos/{repository}"
        self._cache: dict[str, tuple[Any, ReleaseError | None]] = {}

    def get(self, path: str, what: str) -> Any:
        if path not in self._cache:
            try:
                self._cache[path] = (self._gh.api("GET", path), None)
            except ReleaseError as error:
                self._cache[path] = (None, _Unreadable(what, error))
        value, error = self._cache[path]
        if error is not None:
            raise error
        return value

    def mapping(self, path: str, what: str) -> dict[str, Any]:
        value = self.get(path, what)
        if not isinstance(value, dict):
            raise ReleaseError(f"unexpected answer reading {what}")
        return value

    def all(self, path: str, what: str, key: str | None = None) -> list[Any]:
        """Every item of a paginated list: a full page means another page may follow."""
        items: list[Any] = []
        page = 1
        while True:
            answer = self.get(path if page == 1 else f"{path}&page={page}", what)
            chunk = answer.get(key) if key is not None and isinstance(answer, dict) else answer
            if not isinstance(chunk, list):
                raise ReleaseError(f"unexpected answer reading {what}")
            items.extend(chunk)
            if len(chunk) < PAGE_SIZE:
                return items
            page += 1


def _guarded(name: str, check: Callable[[_Reader], list[Check]], reader: _Reader) -> list[Check]:
    """Run one check; an answer it cannot handle is ``unknown`` for that check only."""
    try:
        return check(reader)
    except ReleaseError as error:
        return [_unknown(name, error)]
    except Exception as error:  # noqa: BLE001 - one bad answer must not hide the other checks
        return [Check(name, "unknown", f"unexpected answer: {type(error).__name__}")]


def _repository(reader: _Reader) -> dict[str, Any]:
    return reader.mapping(reader.base, "the repository")


def _default_branch(reader: _Reader) -> list[Check]:
    value = _repository(reader).get("default_branch")
    if value == branch_model.DEV:
        return [Check("default branch", "ok", branch_model.DEV)]
    return [Check("default branch", "fail", f"{value}: expected {branch_model.DEV}")]


def _settings(reader: _Reader) -> list[Check]:
    data = _repository(reader)
    hidden = [key for key in branch_model.REPOSITORY_SETTINGS if key not in data]
    if hidden:
        return [Check("settings", "unknown", f"token cannot read {', '.join(hidden)}")]
    differences = [f"{key} is {data[key]}, expected {want}"
                   for key, want in branch_model.REPOSITORY_SETTINGS.items() if data[key] != want]
    if differences:
        return [Check("settings", "fail", "; ".join(differences))]
    return [Check("settings", "ok", "merge settings match the flow")]


def _squash_message(reader: _Reader) -> list[Check]:
    value = _repository(reader).get("squash_merge_commit_message", "not returned")
    detail = f"{value}: breaking changes need `!` in the PR title" if value == "BLANK" else str(value)
    return [Check("squash message", "ok", detail)]


def _rulesets(reader: _Reader) -> list[dict[str, Any]]:
    items = reader.all(f"{reader.base}/rulesets?includes_parents=true&per_page={PAGE_SIZE}", "the rulesets")
    return [item for item in items if isinstance(item, dict)]


def _ruleset_detail(reader: _Reader, ruleset_id: Any, name: str) -> dict[str, Any]:
    return reader.mapping(f"{reader.base}/rulesets/{ruleset_id}", f"ruleset {name}")


def _flow_detail(reader: _Reader, profile: branch_model.RulesetProfile) -> dict[str, Any] | None:
    matches = [item for item in _rulesets(reader) if item.get("name") == profile.name]
    if not matches:
        return None
    matches.sort(key=lambda item: item.get("source_type") != "Repository")
    return _ruleset_detail(reader, matches[0].get("id"), profile.name)


def _rule(detail: dict[str, Any], rule_type: str) -> dict[str, Any]:
    for rule in detail.get("rules") or ():
        if isinstance(rule, dict) and rule.get("type") == rule_type:
            parameters = rule.get("parameters")
            return parameters if isinstance(parameters, dict) else {}
    return {}


def _contexts(detail: dict[str, Any]) -> set[str]:
    statuses = _rule(detail, "required_status_checks").get("required_status_checks") or ()
    return {str(item.get("context")) for item in statuses if isinstance(item, dict)}


def _ref_names(detail: dict[str, Any], key: str) -> list[str]:
    ref_name = (detail.get("conditions") or {}).get("ref_name") or {}
    return [str(item) for item in ref_name.get(key) or ()]


def _includes(detail: dict[str, Any]) -> list[str]:
    return _ref_names(detail, "include")


def _on_off(value: Any) -> str:
    return "on" if value else "off"


def _ruleset_check(profile: branch_model.RulesetProfile) -> Callable[[_Reader], list[Check]]:
    name = f"ruleset {profile.name}"

    def check(reader: _Reader) -> list[Check]:
        detail = _flow_detail(reader, profile)
        if detail is None:
            return [Check(name, "fail", "missing")]
        problems: list[str] = []
        if detail.get("enforcement") != "active":
            problems.append(f"enforcement is {detail.get('enforcement')}")
        if detail.get("target") != profile.target:
            problems.append(f"target is {detail.get('target')}, expected {profile.target}")
        includes = _includes(detail)
        if includes != [profile.include]:
            problems.append(f"include is {', '.join(includes) or 'empty'}, expected {profile.include}")
        excludes = _ref_names(detail, "exclude")
        if excludes:
            problems.append(f"exclude is {', '.join(excludes)}, expected none")
        types = {str(rule.get("type")) for rule in detail.get("rules") or () if isinstance(rule, dict)}
        expected = set(profile.rules)
        extra = types - expected
        accepted = extra & OPTIONAL_RULES.get(profile.key, set())
        if expected - types:
            problems.append(f"rules lack {', '.join(sorted(expected - types))}")
        if extra - accepted:
            problems.append(f"unexpected rules {', '.join(sorted(extra - accepted))}")
        pull_request = _rule(detail, "pull_request")
        approvals = pull_request.get("required_approving_review_count")
        counted = isinstance(approvals, int) and not isinstance(approvals, bool) and approvals >= 0
        if profile.merge_methods is not None and "pull_request" in types:
            if not counted:
                problems.append(f"required_approving_review_count is {approvals!r}, expected a non-negative integer")
            else:
                for flag, want in branch_model.pull_request_flags(approvals).items():
                    if bool(pull_request.get(flag)) != want:
                        problems.append(f"{flag} is {_on_off(pull_request.get(flag))}, expected {_on_off(want)}")
            methods = sorted(pull_request.get("allowed_merge_methods") or branch_model.MERGE_METHODS)
            if methods != sorted(profile.merge_methods):
                problems.append(f"merge methods are {', '.join(methods)}, expected {', '.join(sorted(profile.merge_methods))}")
        if "update" in types and _rule(detail, "update").get("update_allows_fetch_and_merge"):
            problems.append("update_allows_fetch_and_merge is on, expected off")
        if profile.takes_checks and "required_status_checks" in types:
            strict = bool(_rule(detail, "required_status_checks").get("strict_required_status_checks_policy"))
            if strict != profile.strict_checks:
                problems.append(f"strict status checks are {_on_off(strict)}, expected {_on_off(profile.strict_checks)}")
        # GitHub omits bypass_actors when the token cannot edit the ruleset.
        hidden_bypass = "bypass_actors" not in detail
        if detail.get("bypass_actors"):
            problems.append(f"{len(detail['bypass_actors'])} bypass actors, expected none")
        notes = []
        if "pull_request" in types:
            notes.append(f"{approvals} approvals")
        waits = (profile.key == branch_model.DEV and "pull_request" in types and counted
                 and approvals != branch_model.FLEET_APPROVALS)
        if waits:
            notes.append(f"expected {branch_model.FLEET_APPROVALS}: the automatic back-merge would wait for a person")
        if accepted:
            notes.append(f"also {', '.join(sorted(accepted))}")
        if hidden_bypass:
            notes.append(HIDDEN_BYPASS)
        if problems:
            return [Check(name, "fail", "; ".join(problems + notes))]
        if hidden_bypass:
            return [Check(name, "unknown", "; ".join(notes))]
        return [Check(name, "warn" if waits else "ok", "; ".join(["active", *notes]))]

    return check


def _flow_contexts(reader: _Reader, key: str) -> set[str] | None:
    detail = _flow_detail(reader, branch_model.PROFILES[key])
    return None if detail is None else _contexts(detail)


def _required_checks(reader: _Reader) -> list[Check]:
    dev = _flow_contexts(reader, branch_model.DEV)
    main = _flow_contexts(reader, branch_model.MAIN)
    missing = [branch_model.PROFILES[key].name for key, value in (("dev", dev), ("main", main)) if value is None]
    if dev is None or main is None:
        return [Check("required checks", "fail", f"{', '.join(missing)} missing")]
    expected = dev | {branch_model.GUARD_CONTEXT}
    if main == expected:
        return [Check("required checks", "ok", f"main requires dev's {len(dev)} checks and {branch_model.GUARD_CONTEXT}")]
    problems = []
    if expected - main:
        problems.append(f"main lacks {', '.join(sorted(expected - main))}")
    if main - expected:
        problems.append(f"main also requires {', '.join(sorted(main - expected))}, which dev does not")
    return [Check("required checks", "fail", "; ".join(problems))]


def _on_dev(reader: _Reader, path: str, what: str) -> Any | None:
    """A file or directory on dev, or None when GitHub answers 404."""
    try:
        return reader.get(f"{reader.base}/contents/{path}?ref={branch_model.DEV}", what)
    except ReleaseError as error:
        if error.status == 404:
            return None
        raise


def _release_answers(reader: _Reader) -> list[Check]:
    name = "release answers"
    answer = _on_dev(reader, ANSWERS_FILE, f"{ANSWERS_FILE} on {branch_model.DEV}")
    if answer is None:
        if _on_dev(reader, DECLARATION, f"{DECLARATION} on {branch_model.DEV}") is not None:
            return [Check(name, "ok", f"no Copier answers; {DECLARATION} is on {branch_model.DEV}")]
        return [Check(name, "fail", f"neither {ANSWERS_FILE} nor {DECLARATION} on {branch_model.DEV}: "
                                    "the release module is not installed")]
    try:
        data = _yaml_file(answer)
    except (binascii.Error, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ReleaseError(f"cannot parse {ANSWERS_FILE} on {branch_model.DEV}") from error
    if not isinstance(data, dict):
        return [Check(name, "fail", f"{ANSWERS_FILE} on {branch_model.DEV} is not a mapping")]
    if "release_flow" in data or "release_mode" in data:
        flow = data.get("release_flow", "release-please")
        if flow == "branch":
            return [Check(name, "ok", "release_flow: branch")]
        return [Check(name, "fail", f"release_flow: {flow} is not supported since ci-kit 5.0.0 (CIK-REL-016): "
                                    "move to the branch flow with ci-kit v4.6.x first")]
    declaration = _on_dev(reader, DECLARATION, f"{DECLARATION} on {branch_model.DEV}")
    try:
        declared = _yaml_file(declaration) if declaration is not None else None
    except (binascii.Error, UnicodeDecodeError, yaml.YAMLError):
        declared = None
    if isinstance(declared, dict) and declared.get("flow") == "branch":
        return [Check(name, "ok", f"no release_flow answer; {DECLARATION} says flow: branch")]
    return [Check(name, "fail", f"{ANSWERS_FILE} has no release_flow answer and {DECLARATION} on {branch_model.DEV} "
                                "does not say flow: branch")]


def _yaml_file(answer: Any) -> Any:
    """The YAML of a file read through the contents API; anything but a file reads as no document."""
    if not isinstance(answer, dict):
        return None
    return yaml.safe_load(base64.b64decode(str(answer.get("content", ""))).decode("utf-8"))


def _release_please_directory(reader: _Reader) -> list[Check]:
    name = "release-please directory"
    if _on_dev(reader, RELEASE_PLEASE_DIR, f"{RELEASE_PLEASE_DIR}/ on {branch_model.DEV}") is not None:
        return [Check(name, "fail", f"{RELEASE_PLEASE_DIR}/ is still on {branch_model.DEV}: remove it (Copier does not delete it)")]
    try:
        reader.get(f"{reader.base}/branches/{branch_model.DEV}", f"branch {branch_model.DEV}")
    except ReleaseError as error:
        if error.status == 404:
            return [Check(name, "fail", f"no {branch_model.DEV} branch: cannot read {RELEASE_PLEASE_DIR}/ on it")]
        raise
    return [Check(name, "ok", f"absent on {branch_model.DEV}")]


def _published(reader: _Reader, sha: str) -> set[str]:
    commit = f"{reader.base}/commits/{sha}"
    runs = reader.all(f"{commit}/check-runs?per_page={PAGE_SIZE}", f"check runs of {sha}", "check_runs")
    statuses = reader.all(f"{commit}/statuses?per_page={PAGE_SIZE}", f"statuses of {sha}")
    return ({str(item.get("name")) for item in runs if isinstance(item, dict)}
            | {str(item.get("context")) for item in statuses if isinstance(item, dict)})


def _head(pull: dict[str, Any]) -> tuple[str, str]:
    head = pull.get("head") or {}
    return str(head.get("ref", "")), str(head.get("sha", ""))


def _recent_pulls(reader: _Reader, state: str, base: str) -> list[dict[str, Any]]:
    path = (f"{reader.base}/pulls?state={state}&base={base}&sort=updated&direction=desc&per_page={RECENT_PULLS}")
    pulls = reader.get(path, f"pull requests into {base}")
    if not isinstance(pulls, list):
        raise ReleaseError(f"unexpected answer reading pull requests into {base}")
    return [pull for pull in pulls if isinstance(pull, dict)]


def _published_contexts(reader: _Reader) -> list[Check]:
    name = "published contexts"
    dev = _flow_contexts(reader, branch_model.DEV)
    if dev is None:
        return [Check(name, "fail", f"{branch_model.PROFILES['dev'].name} missing")]
    merged = next((pull for pull in _recent_pulls(reader, "closed", branch_model.DEV) if pull.get("merged_at")), None)
    if merged is None:
        return [Check(name, "warn", f"no merged pull request into {branch_model.DEV} to read published contexts from")]
    never = sorted(dev - _published(reader, _head(merged)[1]))
    if never:
        return [Check(name, "fail", f"never published on #{merged.get('number')}: {', '.join(never)}")]
    release = next((pull for pull in _recent_pulls(reader, "all", branch_model.MAIN)
                    if _head(pull)[0].startswith(branch_model.RELEASE_PREFIX)), None)
    dev_detail = f"{len(dev)} dev checks published on #{merged.get('number')}"
    if release is None or branch_model.GUARD_CONTEXT not in _published(reader, _head(release)[1]):
        return [Check(name, "warn", f"{dev_detail}; {branch_model.GUARD_CONTEXT} not published yet: expected until the first release PR")]
    return [Check(name, "ok", f"{dev_detail}; {branch_model.GUARD_CONTEXT} on #{release.get('number')}")]


def _app_pull_number(reader: _Reader, slug: Any) -> Any | None:
    """The number of a recent pull request opened by the App, or None."""
    path = f"{reader.base}/pulls?state=all&sort=updated&direction=desc&per_page={PAGE_SIZE}"
    pulls = reader.get(path, "the recent pull requests")
    if not isinstance(pulls, list):
        raise ReleaseError("unexpected answer reading the recent pull requests")
    bot = f"{slug}[bot]".casefold()
    return next((pull.get("number") for pull in pulls
                 if isinstance(pull, dict) and isinstance(pull.get("user"), dict)
                 and str(pull["user"].get("login")).casefold() == bot), None)


def _release_app(reader: _Reader) -> list[Check]:
    name = "release app"
    owner = reader.repository.split("/", 1)[0]
    problems: list[str] = []
    notes: list[str] = []
    warnings: list[str] = []
    unknown: list[Check] = []

    def read(callback: Callable[[], None]) -> None:
        try:
            callback()
        except ReleaseError as error:
            unknown.append(_unknown(name, error))

    client_id: list[str] = []

    def variable() -> None:
        variables = reader.all(f"{reader.base}/actions/organization-variables?per_page={PAGE_SIZE}",
                               "organization variables", "variables")
        value = next((item.get("value") for item in variables
                      if isinstance(item, dict) and item.get("name") == CLIENT_ID_VARIABLE), None)
        if value:
            client_id.append(str(value))
            notes.append(f"{CLIENT_ID_VARIABLE} set")
        else:
            problems.append(f"{CLIENT_ID_VARIABLE} missing")

    def secret() -> None:
        secrets = reader.all(f"{reader.base}/actions/organization-secrets?per_page={PAGE_SIZE}",
                             "organization secrets", "secrets")
        if any(isinstance(item, dict) and item.get("name") == PRIVATE_KEY_SECRET for item in secrets):
            notes.append(f"{PRIVATE_KEY_SECRET} set")
        else:
            problems.append(f"{PRIVATE_KEY_SECRET} missing")

    def installation() -> None:
        installations = reader.all(f"orgs/{owner}/installations?per_page={PAGE_SIZE}",
                                   f"the installations of {owner}", "installations")
        found = next((item for item in installations
                      if isinstance(item, dict) and item.get("client_id") == client_id[0]), None)
        if found is None:
            problems.append(f"the App named by {CLIENT_ID_VARIABLE} is not installed on {owner}")
            return
        slug = found.get("app_slug")
        if found.get("suspended_at"):
            problems.append(f"installation {slug} is suspended")
            return
        if found.get("repository_selection") == "selected":
            try:
                repositories = reader.all(f"user/installations/{found.get('id')}/repositories?per_page={PAGE_SIZE}",
                                          f"the repositories of installation {slug}", "repositories")
            except _Unreadable as refusal:
                if refusal.status not in (403, 404) or not isinstance(slug, str) or not slug:
                    raise
                number = _app_pull_number(reader, slug)
                if number is None:
                    warnings.append(f"installation {slug}: this token cannot list its repositories and none of the "
                                    f"last {PAGE_SIZE} updated pull requests here was opened by {slug} "
                                    "(expected until the first release pull request)")
                else:
                    notes.append(f"installation {slug} (selected repositories, not verified: this token cannot list them; "
                                 f"{slug} opened pull request #{number} here)")
                return
            if not any(isinstance(item, dict) and str(item.get("full_name")).casefold() == reader.repository.casefold()
                       for item in repositories):
                problems.append(f"installation {slug} is not installed on {reader.repository}")
                return
            notes.append(f"installation {slug} (selected repositories)")
        else:
            notes.append(f"installation {slug} (all repositories)")

    read(variable)
    read(secret)
    if client_id:
        read(installation)
    if problems:
        return [Check(name, "fail", "; ".join(problems + [item.detail for item in unknown]))]
    if unknown:
        return [Check(name, "unknown", "; ".join(item.detail for item in unknown))]
    if warnings:
        return [Check(name, "warn", "; ".join([", ".join(notes), *warnings]))]
    return [Check(name, "ok", ", ".join(notes))]


def _main_ancestor_of_dev(reader: _Reader) -> list[Check]:
    name = "main ancestor of dev"
    compare = reader.mapping(f"{reader.base}/compare/{branch_model.DEV}...{branch_model.MAIN}",
                             f"the comparison {branch_model.DEV}...{branch_model.MAIN}")
    status = compare.get("status")
    if status in ("behind", "identical"):
        return [Check(name, "ok", str(status))]
    detail = f"main is not an ancestor of dev (compare status: {status}; {compare.get('ahead_by')} commits dev lacks)"
    try:
        pulls = reader.all(f"{reader.base}/pulls?state=open&base={branch_model.DEV}&per_page={PAGE_SIZE}",
                           f"open pull requests into {branch_model.DEV}")
    except ReleaseError as error:
        return [Check(name, "fail", f"{detail}; {_unknown(name, error).detail}")]
    back_merges = [f"#{pull.get('number')} {_head(pull)[0]}" for pull in pulls
                   if isinstance(pull, dict) and _head(pull)[0].startswith(branch_model.BACK_MERGE_PREFIX)]
    if back_merges:
        return [Check(name, "fail", f"{detail}; open back-merge: {', '.join(back_merges)}")]
    return [Check(name, "fail", f"{detail}; no open back-merge pull request")]


def _effective_rules(reader: _Reader, branch: str) -> list[Any] | None:
    """The rules that apply to ``branch`` from every ruleset; None when the branch does not exist."""
    try:
        return reader.all(f"{reader.base}/rules/branches/{branch}?per_page={PAGE_SIZE}", f"the rules of {branch}")
    except ReleaseError as error:
        if error.status == 404:
            return None
        raise


def _foreign_rules(reader: _Reader, rulesets: list[dict[str, Any]], name: str) -> tuple[list[Check], set[Any]]:
    """One warning per ruleset outside the flow that adds rules to dev or main, and the ids warned about."""
    flow_names = {profile.name for profile in branch_model.PROFILES.values()}
    flow_ids = {item.get("id") for item in rulesets if item.get("name") in flow_names}
    names = {item.get("id"): str(item.get("name")) for item in rulesets}
    warnings: list[Check] = []
    seen: set[Any] = set()
    for branch in (branch_model.MAIN, branch_model.DEV):
        grouped: dict[Any, tuple[str, set[str]]] = {}
        for rule in _effective_rules(reader, branch) or ():
            if not isinstance(rule, dict) or rule.get("ruleset_id") in flow_ids:
                continue
            ruleset_id = rule.get("ruleset_id")
            label = names.get(ruleset_id) or (f"ruleset {ruleset_id} "
                                              f"({rule.get('ruleset_source_type')} {rule.get('ruleset_source')})")
            grouped.setdefault(ruleset_id, (label, set()))[1].add(str(rule.get("type")))
        for ruleset_id, (label, types) in grouped.items():
            seen.add(ruleset_id)
            warnings.append(Check(name, "warn", f"{label} on {branch}: {', '.join(sorted(types))}; "
                                                "its rules stack on the flow's"))
    return warnings, seen


def _classic_protection(reader: _Reader, name: str) -> list[Check]:
    results = []
    for branch in (branch_model.MAIN, branch_model.DEV):
        what = f"the classic branch protection of {branch}"
        try:
            reader.get(f"{reader.base}/branches/{branch}/protection", what)
        except ReleaseError as error:
            if error.status == 404:
                continue
            results.append(_unknown(name, error))
            continue
        results.append(Check(name, "warn", f"classic branch protection is also on {branch}"))
    return results


def _other_rulesets(reader: _Reader) -> list[Check]:
    name = "other rulesets"
    rulesets = _rulesets(reader)
    warnings, seen = _foreign_rules(reader, rulesets, name)
    for item in rulesets:
        ruleset = str(item.get("name"))
        if (ruleset.startswith(FLOW_PREFIX) or item.get("target") != "branch" or item.get("enforcement") != "active"
                or item.get("id") in seen):
            continue
        stacking = [include for include in _includes(_ruleset_detail(reader, item.get("id"), ruleset))
                    if include in STACKING_INCLUDES]
        if stacking:
            warnings.append(Check(name, "warn", f"{ruleset} on {', '.join(stacking)}: its rules stack on the flow's"))
    warnings.extend(_classic_protection(reader, name))
    return warnings or [Check(name, "ok", "none on dev or main")]


def _last_release(repo: Path) -> Callable[[_Reader], list[Check]]:
    def check(_: _Reader) -> list[Check]:
        tag = last_tag(repo)
        return [Check("last release", "ok", tag or "none: the first release will be 0.1.0")]

    return check


def collect(repository: str, gh: Gh, repo: Path | None = None) -> list[Check]:
    reader = _Reader(gh, repository)
    checks: list[tuple[str, Callable[[_Reader], list[Check]]]] = [
        ("default branch", _default_branch),
        ("settings", _settings),
        ("squash message", _squash_message),
        *((f"ruleset {profile.name}", _ruleset_check(profile)) for profile in branch_model.PROFILES.values()),
        ("required checks", _required_checks),
        ("release answers", _release_answers),
        ("release-please directory", _release_please_directory),
        ("published contexts", _published_contexts),
        ("release app", _release_app),
        ("main ancestor of dev", _main_ancestor_of_dev),
        ("other rulesets", _other_rulesets),
    ]
    if repo is not None:
        checks.append(("last release", _last_release(repo)))
    return [result for name, check in checks for result in _guarded(name, check, reader)]


def _one_line(text: str) -> str:
    return _CONTROL.sub(" ", text)


def doctor(repository: str, gh: Gh, repo: Path | None = None) -> int:
    results = collect(repository, gh, repo)
    for check in results:
        print(f"{check.status:<7} {_one_line(check.name)}: {_one_line(check.detail)}")
    return 1 if any(check.status in ("fail", "unknown") for check in results) else 0
