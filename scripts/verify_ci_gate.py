#!/usr/bin/env python3
"""Read-only, bounded GitHub CI gates for release merges and public fleet pilots."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release.branch_model import MAIN, RELEASE_PREFIX  # noqa: E402
from ci_kit.release.commits import VERSION_PATTERN, is_generated  # noqa: E402

RELEASE_HEAD = re.compile(re.escape(RELEASE_PREFIX) + VERSION_PATTERN, re.ASCII)

API_DEADLINE: float | None = None
# A single failed read used to abort a whole gated rollout; retry it a bounded number of times.
API_RETRY_DELAYS = (5, 15)
# A retry is skipped unless the read deadline leaves this much time after the backoff sleep.
API_RETRY_HEADROOM = 5.0
# 4xx statuses that can clear on a retry: 404 is included because a pull request read seconds after
# its creation can briefly 404 (eventual consistency); missing_ok callers still get a confirmed 404.
RETRYABLE_CLIENT_STATUSES = frozenset({404, 408, 429})


class GateError(RuntimeError):
    """A gate cannot establish that the exact revision is healthy."""


def _failure_detail(exc: BaseException) -> str:
    if isinstance(exc, subprocess.TimeoutExpired):
        return "timed out"
    stderr = getattr(exc, "stderr", None)
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[-1][:200] if lines else type(exc).__name__


def _is_transient(exc: BaseException) -> bool:
    """Timeouts, 5xx, rate limits and unclassified gh failures are transient; other 4xx are not."""
    if not isinstance(exc, subprocess.CalledProcessError):
        return True
    stderr = exc.stderr or ""
    match = re.search(r"\(HTTP (\d{3})\)", stderr)
    if not match:
        return True
    status = int(match[1])
    if status == 403:
        return "rate limit" in stderr.lower()
    return not 400 <= status < 500 or status in RETRYABLE_CLIENT_STATUSES


def api(endpoint: str, *, missing_ok: bool = False) -> object:
    """Use the current gh credential; never write or silently ignore API errors.

    With missing_ok only a confirmed HTTP 404 returns None; transient failures are retried
    within the read deadline, and every failure that remains raises."""
    for attempt in range(len(API_RETRY_DELAYS) + 1):
        timeout = 45.0 if API_DEADLINE is None else min(45.0, API_DEADLINE - time.monotonic())
        if timeout <= 0:
            raise GateError("CI read deadline expired")
        try:
            result = subprocess.run(
                ["gh", "api", endpoint], check=True, capture_output=True, text=True, timeout=timeout
            )
            return json.loads(result.stdout)
        except subprocess.CalledProcessError as exc:
            if missing_ok and "HTTP 404" in (exc.stderr or ""):
                return None
            failure = exc
        except (subprocess.SubprocessError, ValueError) as exc:
            failure = exc
        if attempt == len(API_RETRY_DELAYS) or not _is_transient(failure):
            break
        delay = API_RETRY_DELAYS[attempt]
        # Without headroom the next read would get a near-zero subprocess timeout and a spurious "timed out".
        if API_DEADLINE is not None and time.monotonic() + delay + API_RETRY_HEADROOM > API_DEADLINE:
            break
        time.sleep(delay)
    raise GateError(f"GitHub read failed for {endpoint}: {_failure_detail(failure)}") from failure


def pages(endpoint: str, key: str | None = None) -> list[dict]:
    """Read all pages, with a conservative upper bound instead of truncation."""
    items = []
    separator = "&" if "?" in endpoint else "?"
    for page in range(1, 11):
        payload = api(f"{endpoint}{separator}per_page=100&page={page}")
        batch = payload.get(key) if key and isinstance(payload, dict) else payload
        if not isinstance(batch, list) or not all(isinstance(item, dict) for item in batch):
            raise GateError(f"Malformed GitHub response for {endpoint}")
        items.extend(batch)
        if len(batch) < 100:
            return items
    raise GateError(f"GitHub response exceeded the bounded pagination limit: {endpoint}")


def wait_until(check: Callable[[], bool], timeout: int, interval: int = 15) -> None:
    global API_DEADLINE
    deadline = time.monotonic() + timeout
    previous = API_DEADLINE
    # A zero-timeout freshness check performs one bounded read, without polling.
    API_DEADLINE = deadline if timeout else time.monotonic() + 60
    try:
        while True:
            if check():
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GateError("Timed out waiting for current-revision CI evidence")
            time.sleep(min(interval, remaining))
    finally:
        API_DEADLINE = previous


def association_matches(item: dict, pr: int, snapshot: tuple[str, str, str]) -> bool:
    return any(isinstance(pull, dict) and pull.get("number") == pr
               and pull.get("head", {}).get("sha") == snapshot[0]
               and pull.get("base", {}).get("sha") == snapshot[1]
               for pull in item.get("pull_requests", []))


def workflows_ready(repository: str, sha: str, workflows: tuple[str, ...], release: bool = False,
                    pr: int | None = None, snapshot: tuple[str, str, str] | None = None, *,
                    branch: str = MAIN) -> bool:
    for workflow in workflows:
        filters = f"&event=push&branch={quote(branch, safe='')}" if release else ""
        runs = pages(
            f"repos/{repository}/actions/workflows/{workflow}/runs?head_sha={sha}{filters}",
            "workflow_runs",
        )
        matching = [r for r in runs if r.get("head_sha") == sha
                    and (not release or (r.get("event") == "push" and r.get("head_branch") == branch))]
        if not matching:
            return False
        latest = max(matching, key=lambda r: (r["id"], r.get("run_attempt", 1)))
        if pr is not None and (snapshot is None or not association_matches(latest, pr, snapshot)):
            raise GateError(f"{workflow} lacks CI association with the current pilot head/base; update or rerun the PR")
        if latest.get("status") != "completed":
            return False
        if latest.get("conclusion") != "success":
            raise GateError(f"{workflow} failed for {sha}: {latest.get('conclusion')}")
    return True


def release_ready(repository: str, sha: str, *, branch: str = MAIN) -> bool:
    return workflows_ready(repository, sha, ("validate-toolkit.yml", "codeql.yml"), release=True, branch=branch)


def is_release_merge(repository: str, sha: str) -> bool:
    """Whether sha is the merge of a release pull request into main, decided as `tag` decides it.

    A merged same-repository pull request into main whose merge commit is sha makes the push a release merge
    exactly when its head is release/X.Y.Z. Only when no listed pull request has this merge commit (the list can
    lag behind the merge) is the merge's second parent read, so a release is never mistaken for an ordinary push."""
    pulls = api(f"repos/{repository}/pulls?state=closed&base={MAIN}&sort=updated&direction=desc&per_page=100")
    if not isinstance(pulls, list) or not all(isinstance(pull, dict) for pull in pulls):
        raise GateError(f"Malformed pull request list for {repository}")
    accepted = [pull for pull in pulls if _accepted_pull(repository, sha, pull)]
    if accepted:
        return any(RELEASE_HEAD.fullmatch(str(pull.get("head", {}).get("ref"))) for pull in accepted)
    commit = api(f"repos/{repository}/commits/{sha}")
    parents = commit.get("parents") if isinstance(commit, dict) else None
    if not isinstance(parents, list) or not all(isinstance(p, dict) and isinstance(p.get("sha"), str) for p in parents):
        raise GateError(f"Malformed commit answer for {repository}@{sha}")
    if len(parents) < 2:
        return False
    second = api(f"repos/{repository}/commits/{parents[1]['sha']}")
    message = second.get("commit", {}).get("message") if isinstance(second, dict) else None
    if not isinstance(message, str):
        raise GateError(f"Malformed commit answer for {repository}@{parents[1]['sha']}")
    return is_generated(message.splitlines()[0] if message else "")


def _accepted_pull(repository: str, sha: str, pull: dict) -> bool:
    head = pull.get("head")
    base = pull.get("base")
    repo = head.get("repo") if isinstance(head, dict) else None
    full_name = repo.get("full_name") if isinstance(repo, dict) else None
    return (bool(pull.get("merged_at")) and pull.get("merge_commit_sha") == sha
            and isinstance(base, dict) and base.get("ref") == MAIN
            and isinstance(full_name, str) and full_name.lower() == repository.lower())


def preflight_ready(repository: str, sha: str) -> bool:
    current = api(f"repos/{repository}/commits/main")
    if not isinstance(current, dict) or current.get("sha") != sha:
        raise GateError("Main advanced since this release run started; rerun on the current revision")
    trigger_pulls = api(f"repos/{repository}/commits/{sha}/pulls?per_page=100")
    if not isinstance(trigger_pulls, list) or not all(isinstance(item, dict) for item in trigger_pulls):
        raise GateError("Malformed trigger commit pull request response")
    waits = [sha] if any(
        item.get("merged_at") and str(item.get("head", {}).get("ref", "")).startswith("release-please--")
        for item in trigger_pulls
    ) else []
    candidates = pages(f"repos/{repository}/issues?state=closed&labels=autorelease%3A%20pending")
    for issue in candidates:
        if "pull_request" not in issue:
            continue
        pull = api(f"repos/{repository}/pulls/{issue['number']}")
        if not isinstance(pull, dict):
            raise GateError("Malformed pending release PR response")
        if not pull.get("merged") or pull.get("base", {}).get("ref") != "main":
            continue
        candidate_sha = pull.get("merge_commit_sha")
        if not isinstance(candidate_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", candidate_sha):
            raise GateError("Pending release PR has no exact merged revision")
        if candidate_sha not in waits:
            waits.append(candidate_sha)
    for revision in waits:
        if not release_ready(repository, revision):
            return False
    # API reads above can take time. An advanced branch must not pass preflight.
    current = api(f"repos/{repository}/commits/main")
    if not isinstance(current, dict) or current.get("sha") != sha:
        raise GateError("Main advanced during release preflight")
    return True


# Explicit public-pilot policy is usable by a public-scoped token without branch-
# administration access. CodeQL is separately verified by workflow identity;
# its external code-scanning rule need not appear in the check-runs API.
# Only the checks a pilot publishes itself; the template's checks come from template_contexts.
PILOT_CHECKS = {
    "quokkify/gh-pages-subdir-action": ("Scan Git history and current tree", "Validation pipeline complete"),
    "quokkify/skills": ("gitleaks",),
    "quokkify/q4j": ("Scan current tree (legacy history pending baseline)", "Tests pipeline complete"),
}
# Contexts produced only by pull_request workflows. A pilot that is already up to date is verified on its
# default branch, where these checks never run, so waiting for them could only time out.
PILOT_PULL_REQUEST_ONLY_CHECKS = {
    "quokkify/q4j": ("Tests pipeline complete",),
}
PILOT_BRANCH = "automation/copier-template-update"
DEFAULT_PILOT_TIMEOUT = 900
# Pilot CI that outlasts the default wait: the q4j module tests take 16 to 34 minutes.
PILOT_TIMEOUTS = {
    "quokkify/q4j": 2700,
}


def module_answers(repository: str, sha: str, module: str) -> dict:
    """The module's answers at sha; {} when the module is absent (confirmed 404), GateError otherwise."""
    import base64
    import yaml

    contents = api(f"repos/{repository}/contents/.copier-answers.{module}.yml?ref={sha}", missing_ok=True)
    if contents is None:
        return {}
    try:
        answers = yaml.safe_load(base64.b64decode(contents["content"]).decode())
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise GateError(f"Cannot read {module} answers: {repository}@{sha}") from exc
    if not isinstance(answers, dict):
        raise GateError(f"Cannot read {module} answers: {repository}@{sha}")
    return answers


def template_contexts(repository: str, sha: str) -> tuple[str, ...]:
    """The template's checks at sha: core's checks_after plus the codeql/gitleaks contexts of the security answers."""
    from ci_kit.migration_marker import CHECKS_AFTER, security_contexts

    return (*CHECKS_AFTER["core"], *security_contexts(module_answers(repository, sha, "security")))


def pilot_contexts(repository: str, pr: int | None, template: tuple[str, ...]) -> tuple[str, ...]:
    contexts = tuple(dict.fromkeys((*PILOT_CHECKS[repository], *template)))
    # Code scanning publishes an interim neutral CodeQL check run before every analysis has uploaded, so the
    # context is never required; pilot_ready proves CodeQL by the codeql.yml workflow run instead.
    contexts = tuple(context for context in contexts if context != "CodeQL")
    if pr is None:
        pull_request_only = PILOT_PULL_REQUEST_ONLY_CHECKS.get(repository, ())
        contexts = tuple(context for context in contexts if context not in pull_request_only)
    return contexts


def current_snapshot(repository: str, pr: int | None, branch: str = PILOT_BRANCH) -> tuple[str, str, str]:
    metadata = api(f"repos/{repository}")
    if not isinstance(metadata, dict) or metadata.get("visibility") != "public" or metadata.get("private") is not False:
        raise GateError(f"Pilot must be public: {repository}")
    if pr is None:
        commit = api(f"repos/{repository}/commits/{quote(metadata['default_branch'], safe='')}")
        sha = commit.get("sha") if isinstance(commit, dict) else None
        base_sha = merge_sha = ""
    else:
        pull = api(f"repos/{repository}/pulls/{pr}")
        if (not isinstance(pull, dict) or pull.get("state") != "open"
                or pull.get("base", {}).get("ref") != metadata["default_branch"]
                or pull.get("head", {}).get("repo", {}).get("full_name") != repository
                or pull.get("head", {}).get("ref") != branch):
            raise GateError(f"Unexpected pilot PR identity: {repository}#{pr}")
        sha = pull.get("head", {}).get("sha")
        base_sha = pull.get("base", {}).get("sha")
        merge_sha = pull.get("merge_commit_sha")
        if not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) for value in (base_sha, merge_sha)):
            raise GateError(f"Pilot merge/base revision unavailable: {repository}#{pr}; update or rerun the PR")
        target = api(f"repos/{repository}/commits/{quote(metadata['default_branch'], safe='')}")
        if not isinstance(target, dict) or target.get("sha") != base_sha:
            raise GateError(f"Pilot base is behind the current target branch: {repository}#{pr}; update or rerun the PR")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise GateError(f"Missing pilot revision: {repository}")
    return sha, base_sha, merge_sha


def current_revision(repository: str, pr: int | None) -> str:
    return current_snapshot(repository, pr)[0]


def pilot_ready(repository: str, sha: str, contexts: tuple[str, ...], pr: int | None = None,
                snapshot: tuple[str, str, str] | None = None, branch: str = PILOT_BRANCH) -> bool:
    if pr is not None and current_snapshot(repository, pr, branch=branch) != snapshot:
        raise GateError(f"Pilot head/base/merge changed during CI wait: {repository}; update or rerun the PR")
    runs = pages(f"repos/{repository}/commits/{sha}/check-runs?filter=latest", "check_runs")
    statuses = pages(f"repos/{repository}/commits/{sha}/statuses")
    evidence = {}
    latest_runs = {}
    for run in sorted(runs, key=lambda r: r["id"]):
        if run.get("head_sha") != sha:
            continue
        # Only checks produced by GitHub Actions are trusted for this policy.
        if run.get("app", {}).get("slug") not in {"github-actions", "github-advanced-security"}:
            continue
        latest_runs[run["name"]] = run
    for run in latest_runs.values():
        if (pr is not None and run.get("name") in contexts
                and (snapshot is None or not association_matches(run, pr, snapshot))):
            raise GateError(f"Pilot check {run.get('name')} lacks current head/base association; update or rerun the PR")
        evidence[run["name"]] = (run.get("status") == "completed", run.get("conclusion"))
    # Commit statuses are published separately from check runs.
    # GitHub statuses are newest first; preserve the newest status per context.
    latest_statuses = {}
    for status in sorted(statuses, key=lambda s: s["id"], reverse=True):
        latest_statuses.setdefault(status["context"], status)
    # Statuses can block the gate, but cannot satisfy a required Actions check:
    # an arbitrary token must not spoof a required context by display name.
    for context, status in latest_statuses.items():
        if status.get("state") == "pending":
            evidence[f"status:{context}"] = (False, None)
        elif status.get("state") != "success":
            raise GateError(f"Pilot {repository}@{sha}: status {context} is {status.get('state')}")
    ready = True
    for context in contexts:
        completed, outcome = evidence.get(context, (False, None))
        if not completed:
            ready = False
        elif outcome != "success":
            raise GateError(f"Pilot {repository}@{sha}: {context} is {outcome}")
    # Extra failing or unfinished checks also stop propagation. Skip/neutral is
    # allowed only for non-required optional checks, never for pilot contexts.
    for context, (completed, outcome) in evidence.items():
        if not completed:
            ready = False
        elif outcome not in {"success", "skipped", "neutral"}:
            raise GateError(f"Pilot {repository}@{sha}: {context} is {outcome}")
    return workflows_ready(repository, sha, ("codeql.yml",), pr=pr, snapshot=snapshot) and ready


def verify_pilot(repository: str, pr: int | None, target: str, timeout: int,
                 expected_snapshot: tuple[str, str, str] | None = None, branch: str = PILOT_BRANCH) -> str:
    import base64
    import yaml
    from update_copier_fleet import normalize_template_source

    snapshot = current_snapshot(repository, pr, branch=branch)
    if expected_snapshot is not None and snapshot != expected_snapshot:
        raise GateError(f"Pilot changed before fanout: {repository}; update or rerun the PR")
    sha = snapshot[0]
    # Fail closed: a missing core answers file is a read error, not an empty answer.
    contents = api(f"repos/{repository}/contents/.copier-answers.core.yml?ref={sha}")
    try:
        answers = yaml.safe_load(base64.b64decode(contents["content"]).decode())
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise GateError(f"Cannot read pilot answers: {repository}@{sha}") from exc
    if not isinstance(answers, dict) or answers.get("_commit") != target:
        raise GateError(f"Pilot {repository}@{sha} is not on {target}")
    source = answers.get("_src_path")
    if not isinstance(source, str) or normalize_template_source(source) != "quokkify/ci-kit":
        raise GateError(f"Pilot {repository}@{sha} uses a different template source")
    contexts = pilot_contexts(repository, pr, template_contexts(repository, sha))
    wait_until(lambda: pilot_ready(repository, sha, contexts, pr=pr, snapshot=snapshot, branch=branch), timeout)
    if current_snapshot(repository, pr, branch=branch) != snapshot:
        raise GateError(f"Pilot head/base/merge changed while checking: {repository}; update or rerun the PR")
    return sha


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    revision = parser.add_mutually_exclusive_group(required=True)
    revision.add_argument("--sha")
    revision.add_argument("--ref", help="Verify the actual released tag revision")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--release-merge", action="store_true",
                        help="Wait for CI only when --sha is a release merge; exit 0 at once otherwise")
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repository) or (args.sha and not re.fullmatch(r"[0-9a-f]{40}", args.sha)):
        parser.error("repository and exact SHA must be valid")
    if not 0 <= args.timeout <= 3600:
        parser.error("timeout must be between 0 and 3600 seconds")
    if args.release_merge and (args.ref or args.preflight):
        parser.error("--release-merge cannot be combined with --ref or --preflight")
    try:
        if args.release_merge and not is_release_merge(args.repository, args.sha):
            print(f"Not a release merge: {args.repository}@{args.sha}; nothing to verify")
            return 0
        if args.ref:
            if args.preflight or not re.fullmatch(r"v\d+\.\d+\.\d+", args.ref):
                raise GateError("Post-release gate requires an exact release tag")
            commit = api(f"repos/{args.repository}/commits/{quote(args.ref, safe='')}")
            args.sha = commit.get("sha") if isinstance(commit, dict) else None
            if not isinstance(args.sha, str) or not re.fullmatch(r"[0-9a-f]{40}", args.sha):
                raise GateError("Release tag did not resolve to an exact SHA")
        check = preflight_ready if args.preflight else release_ready
        wait_until(lambda: check(args.repository, args.sha), args.timeout)
    except GateError as exc:
        print(exc)
        return 1
    print(f"Release CI verified for {args.repository}@{args.sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
