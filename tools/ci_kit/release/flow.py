"""The release-branch commands of the dev-to-main release flow: each returns an exit code and never raises."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ci_kit.cli import _annotations, _escape_data, _escape_property
from ci_kit.release.commits import Commit, is_generated, last_tag, release_range
from ci_kit.release.config import ReleaseConfig
from ci_kit.release.errors import ReleaseError, VersionFileError
from ci_kit.release.gh import Gh
from ci_kit.release.prepare import CHANGELOG, Prepared, check, prepare, private_renderer, section_at
from ci_kit.release.version import Bump, is_after, next_version

DEV = "dev"
MAIN = "main"
HEADS = "refs/heads/"
RELEASE_PREFIX = "release/"
BACK_MERGE_PREFIX = "back-merge/"
_VERSION = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
RELEASE_BRANCH = re.compile(rf"^release/({_VERSION})$", re.ASCII)
NOTES_START = "<!-- ci-kit:release-notes:start -->"
NOTES_END = "<!-- ci-kit:release-notes:end -->"
CREDENTIALS = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
FALLBACK_TITLE = "ci-kit release"
PAGE_SIZE = 100
_CODE = re.compile(r"^CIK-REL-\d{3}")
_SHA = re.compile(r"[0-9a-f]{40}")
_HEADING_DATE = re.compile(r"\((\d{4}-\d{2}-\d{2})\)\s*$")
_RELEASE_TAG = re.compile(rf"^v{_VERSION}$", re.ASCII)
MERGEABLE_WAIT_SECONDS = 60
MERGEABLE_POLL_SECONDS = 5
MERGE_POLL_SECONDS = 30
MAX_TIMEOUT_MINUTES = 50
CONFLICT_MARKER = "<!-- ci-kit:back-merge-conflict -->"
AUTO_MERGE_QUERY = "query($id: ID!) { node(id: $id) { ... on PullRequest { autoMergeRequest { mergeMethod } } } }"
ENABLE_AUTO_MERGE = ("mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: MERGE}) "
                     "{ clientMutationId } }")
_RETRYABLE_MERGE = (405, 409)
LEASE_REJECTED = "[rejected] (stale info)"

_BACK_MERGE_BODY = ("Merges release {version} (`{tag}`, {sha}) back into `dev` so that `main` is an ancestor of `dev` "
                    "again. The release automation merges it with a merge commit; do not squash or rebase it.")

_CONFLICT_COMMENT = """\
{marker}
`{branch}` conflicts with `dev`. Merge `dev` into the back-merge branch, resolve the conflicts, commit the merge and \
push:

```bash
git fetch origin
git switch {branch}
git merge origin/dev
git push origin {branch}
```

{next_step} Do not squash or rebase it, so that `main` stays an ancestor of `dev`.
"""
_ARMED_NEXT = "Auto-merge stays armed: once the push is green, this pull request merges itself with a merge commit."
_DIRECT_NEXT = ("Auto-merge is not armed: once the push is green, re-run the back-merge job of the Release run; it "
                "merges this pull request with a merge commit.")

_PR_BODY = """\
This pull request releases {version}. Merge it with a merge commit; `main` allows no other method.

Merging tags the merge commit `v{version}`, creates the GitHub Release from the notes below, runs the publish job \
when the repository has one, and opens `back-merge/v{version}` into `dev`, which the release automation merges.

Before merging
- [ ] The notes below describe this release. To fix an entry, edit the source pull request's title or body, then \
run the `Release` workflow on `release/{version}`.
- [ ] Every fix for this release was merged into `dev` first and cherry-picked here with `git cherry-pick -x`.
- [ ] `Release guard` and the required checks are green.

After merging
- [ ] The Release run on `main` finished: tag, GitHub Release, publish (if any) and back-merge.
- [ ] The back-merge pull request into `dev` merged.

To cancel, close this pull request and delete `release/{version}`; the next cut computes the same version.

"""


@dataclass(frozen=True)
class Run:
    repo: Path
    repository: str
    gh: Gh
    config: ReleaseConfig
    today: str
    github_output: Path | None = None
    step_summary: Path | None = None


def cut(run: Run, *, ref: str, bump: Bump = "auto", version: str | None = None, dry_run: bool = False) -> int:
    """Cut `release/X.Y.Z` from `dev` with its release commit and open the release pull request."""
    try:
        return _cut(run, ref=ref, bump=bump, version=version, dry_run=dry_run)
    except ReleaseError as error:
        return report(error)


def refresh(run: Run, *, ref: str) -> int:
    """Re-render the notes and version files of a release branch and keep its pull request's notes in step."""
    try:
        return _refresh(run, ref=ref)
    except ReleaseError as error:
        return report(error)


def guard(run: Run, *, head_ref: str, head_repository: str) -> int:
    """Offline: pass only a same-repository `release/X.Y.Z` pull request head that `refresh` left at a fixed point."""
    try:
        return _guard(run, head_ref=head_ref, head_repository=head_repository)
    except ReleaseError as error:
        return report(error)


def tag(run: Run, *, sha: str) -> int:
    """Tag the merge commit of a release pull request `vX.Y.Z` and create or update its GitHub Release."""
    try:
        return _tag(run, sha=sha)
    except ReleaseError as error:
        return report(error)


def back_merge(run: Run, *, tag: str, sha: str, timeout_minutes: int = 45,
               clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> int:
    """Merge the released commit `sha` back into `dev` through `back-merge/<tag>`; each run converges from the top."""
    try:
        return _back_merge(run, tag=tag, sha=sha, timeout_minutes=timeout_minutes, clock=clock, sleep=sleep)
    except ReleaseError as error:
        return report(error)


def release_pr_body(version: str, notes: str) -> str:
    return _PR_BODY.format(version=version) + _notes_block(notes)


def replace_notes_block(body: str, notes: str) -> str:
    """Replace everything from the first start marker to the last end marker, so a marker quoted inside the notes
    (they carry pull request titles) cannot split the block; append the block when the markers are gone."""
    start = body.find(NOTES_START)
    end = body.rfind(NOTES_END)
    if start < 0 or end < start + len(NOTES_START):
        return f"{body}\n\n{_notes_block(notes)}" if body.strip() else _notes_block(notes)
    return body[:start] + _notes_block(notes) + body[end + len(NOTES_END):]


def write_outputs(path: Path | None, values: Mapping[str, str]) -> None:
    """Append `key=value` lines to the step output file, or print them when there is none."""
    for key, value in values.items():
        if "\n" in value or "\r" in value:
            raise ReleaseError(f"output {key} holds a line break")
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    if path is None:
        sys.stdout.write(lines)
        return
    _append(path, lines, "outputs")


def report(error: ReleaseError) -> int:
    message = str(error)
    code = _CODE.match(message)
    if _annotations():
        title = code.group(0) if code else FALLBACK_TITLE
        print(f"::error title={_escape_property(title)}::{_escape_data(message)}")
    else:
        print(message, file=sys.stderr)
    return error.exit_code


def _cut(run: Run, *, ref: str, bump: Bump, version: str | None, dry_run: bool) -> int:
    if ref != f"{HEADS}{DEV}":
        raise ReleaseError(f"CIK-REL-001 create-release-branch runs on dev, not {ref}: "
                           "run the Release workflow from the dev branch")
    last = last_tag(run.repo)
    commits = release_range(run.repo, last, "HEAD", run.gh)
    target = next_version(last, commits, run.config, bump=bump, version=version)
    branch = f"{RELEASE_PREFIX}{target}"
    if _resumable(run, target):
        notes = section_at(run.repo, f"refs/remotes/origin/{branch}", target)
        if notes is None:
            raise ReleaseError(f"{branch} carries the release commit but CHANGELOG.md has no {target} section on top")
        if dry_run:
            _write_summary(run, f"### Release {target} (dry run)\n\n{branch} already exists without a pull request; "
                                f"a real run opens it.\n\n{notes}\n")
            write_outputs(run.github_output, {"version": target, "branch": "", "pull-request": ""})
            return 0
        url = _ensure_pull_request(run, target, notes)
        write_outputs(run.github_output, {"version": target, "branch": branch, "pull-request": url})
        return 0
    _require_main_in_dev(run)
    _require_untagged(run, target, "set the version input to an unreleased version")
    if dry_run:
        prepared = _dry_prepare(run, target, commits)
        _write_summary(run, _dry_run_summary(target, commits, prepared.notes))
        write_outputs(run.github_output, {"version": target, "branch": "", "pull-request": ""})
        return 0
    prepared = prepare(run.repo, version=target, repository=run.repository, date=run.today, config=run.config,
                       gh=run.gh, commits=commits)
    _git(run.repo, "switch", "--quiet", "-c", branch)
    _commit(run.repo, prepared, f"chore(release): {target}")
    pushed = _run_git(run.repo, "push", "--porcelain", f"--force-with-lease={HEADS}{branch}:", "origin",
                      f"HEAD:{HEADS}{branch}", remote=True)
    if pushed.returncode != 0:
        if _refusal(pushed.stdout, f"{HEADS}{branch}") == LEASE_REJECTED:
            raise _open_release_error(run, [branch])
        raise _push_failure(branch, pushed)
    url = _ensure_pull_request(run, target, prepared.notes)
    write_outputs(run.github_output, {"version": target, "branch": branch, "pull-request": url})
    return 0


def _refresh(run: Run, *, ref: str) -> int:
    branch = ref.removeprefix(HEADS)
    match = RELEASE_BRANCH.fullmatch(branch) if ref.startswith(HEADS) else None
    if match is None:
        raise ReleaseError(f"CIK-REL-005 {branch} is not release/X.Y.Z")
    version = match.group(1)
    with private_renderer() as renderer:
        _move_to_tip(run, branch)
        _require_renderer_untracked(run, renderer, branch)
        return _refresh_tip(run, branch, version)


def _refresh_tip(run: Run, branch: str, version: str) -> int:
    _require_after_last_release(run, version)
    _require_untagged(run, version, f"{branch} names a released version: close its pull request, delete the branch "
                                    "and release from an unreleased version")
    rendered = section_at(run.repo, "HEAD", version)
    dated = _HEADING_DATE.search(rendered.split("\n", 1)[0]) if rendered else None
    prepared = prepare(run.repo, version=version, repository=run.repository,
                       date=dated.group(1) if dated else run.today, config=run.config, gh=run.gh)
    if prepared.changed:
        _commit(run.repo, prepared, f"chore(release): refresh {version}")
        pushed = _run_git(run.repo, "push", "--porcelain", "origin", f"HEAD:{HEADS}{branch}", remote=True)
        if pushed.returncode != 0:
            refusal = _refusal(pushed.stdout, f"{HEADS}{branch}")
            if refusal is not None and refusal.startswith("[rejected]"):
                raise ReleaseError(f"{branch} moved while this run refreshed it ({refusal}): run the `Release` "
                                   f"workflow on {branch} to refresh its new tip")
            raise _push_failure(branch, pushed)
    url = _ensure_pull_request(run, version, prepared.notes)
    write_outputs(run.github_output, {"version": version, "branch": branch, "pull-request": url})
    return 0


def _require_renderer_untracked(run: Run, renderer: Path, branch: str) -> None:
    """A checkout that tracks the renderer's path could have replaced it: refuse, so that a planted file turns the
    run red instead of being silently bypassed by the private copy."""
    try:
        relative = renderer.resolve().relative_to(run.repo.resolve())
    except ValueError:
        return
    args = ("ls-files", "--error-unmatch", "--", relative.as_posix())
    listed = _run_git(run.repo, *args)
    if listed.returncode not in (0, 1):
        raise _git_failure(args, listed)
    if listed.returncode == 0:
        raise ReleaseError(f"the notes renderer {relative.as_posix()} is tracked by {branch}: a release branch must "
                           "not carry the toolkit's files; remove the path from the branch and run the `Release` "
                           f"workflow on {branch}")


def _move_to_tip(run: Run, branch: str) -> None:
    """Refresh the branch, not the event's commit: a re-run or a superseded run checked out an older commit."""
    remote = f"refs/remotes/origin/{branch}"
    _git(run.repo, "fetch", "--quiet", "origin", f"+{HEADS}{branch}:{remote}", remote=True)
    head = _git(run.repo, "rev-parse", "HEAD").strip()
    tip = _git(run.repo, "rev-parse", remote).strip()
    if head == tip:
        return
    if not _is_ancestor(run, head, remote):
        raise ReleaseError(f"{branch} no longer contains {head}, the commit this run checked out (the branch is at "
                           f"{tip}): it was rewritten after the run started; run the `Release` workflow on {branch}")
    print(f"{branch} moved to {tip} after this run started; refreshing the tip")
    _git(run.repo, "switch", "--quiet", "--detach", tip)


def _guard(run: Run, *, head_ref: str, head_repository: str) -> int:
    match = RELEASE_BRANCH.fullmatch(head_ref)
    if match is None or head_repository != run.repository:
        raise ReleaseError(f"CIK-REL-006 only `release/X.Y.Z` merges into `{MAIN}`; retarget this PR to `{DEV}`")
    version = match.group(1)
    _require_after_last_release(run, version)
    if _has_local_tag(run, version):
        raise _tag_exists_error(version, f"{head_ref} names a released version: close this pull request, delete the "
                                         "branch and release from an unreleased version")
    args = ("merge-base", "--is-ancestor", f"origin/{MAIN}", "HEAD")
    contained = _run_git(run.repo, *args)
    if contained.returncode == 1:
        raise ReleaseError(f"CIK-REL-007 {head_ref} does not contain {MAIN}: merge origin/{MAIN} into it and push")
    if contained.returncode != 0:
        raise _git_failure(args, contained)
    try:
        problems = check(run.repo, version=version, config=run.config)
    except VersionFileError as error:
        raise ReleaseError(f"CIK-REL-008 {head_ref} is not prepared: {error}; fix it on the branch and push") from error
    if problems:
        raise ReleaseError(f"CIK-REL-008 {head_ref} is not prepared: {'; '.join(problems)}; "
                           f"run the `Release` workflow on {head_ref}")
    print(f"{head_ref} is a prepared release of {version}")
    return 0


def _tag(run: Run, *, sha: str) -> int:
    if _SHA.fullmatch(sha) is None:
        raise ReleaseError(f"tag-release needs the full 40-character commit SHA, not {sha!r}")
    pull = _release_pull(run, sha)
    if pull is None:
        print("not a release merge, nothing to do")
        write_outputs(run.github_output, {"released": "false", "version": "", "tag": "", "sha": ""})
        return 0
    branch = _head_ref(pull)
    version = branch.removeprefix(RELEASE_PREFIX)
    name = f"v{version}"
    _require_reviewed_tree(run, sha, branch, _head_sha(pull))
    notes = section_at(run.repo, sha, version)
    if notes is None:
        raise ReleaseError(f"CIK-REL-010 {CHANGELOG} at {sha} has no {version} section on top")
    _ensure_tag(run, name, sha)
    _ensure_release(run, name, notes)
    write_outputs(run.github_output, {"released": "true", "version": version, "tag": name, "sha": sha})
    return 0


def _back_merge(run: Run, *, tag: str, sha: str, timeout_minutes: int, clock: Callable[[], float],
                sleep: Callable[[float], None]) -> int:
    _validate_back_merge(tag, sha, timeout_minutes)
    if _in_dev(run, sha):
        print(f"{tag} is already in {DEV}, nothing to do")
        write_outputs(run.github_output, {"pull-request": ""})
        return 0
    branch = f"{BACK_MERGE_PREFIX}{tag}"
    _ensure_back_merge_branch(run, branch, sha)
    pull = _ensure_back_merge_pull(run, branch, tag, sha)
    url = _html_url(pull)
    write_outputs(run.github_output, {"pull-request": url})
    refusal = _arm_auto_merge(run, pull.get("node_id"))
    wait = _Wait(number=pull.get("number"), url=url, branch=branch, sha=sha, refusal=refusal)
    start = clock()
    current = _wait_mergeable(run, wait, clock, sleep, start)
    _wait_merged(run, wait, current, deadline=start + timeout_minutes * 60, timeout_minutes=timeout_minutes,
                 clock=clock, sleep=sleep)
    return 0


@dataclass
class _Wait:
    """What the polling loops share: `refusal` is None while auto-merge is armed, else why the run merges itself."""
    number: Any
    url: str
    branch: str
    sha: str
    refusal: str | None
    poll_failure: str | None = None


def _validate_back_merge(tag: str, sha: str, timeout_minutes: int) -> None:
    if not isinstance(tag, str) or _RELEASE_TAG.fullmatch(tag) is None:
        raise ReleaseError(f"back-merge needs a release tag vX.Y.Z, not tag {tag!r}")
    if not isinstance(sha, str) or _SHA.fullmatch(sha) is None:
        raise ReleaseError(f"back-merge needs the full 40-character lowercase commit sha of the release, not {sha!r}")
    if (not isinstance(timeout_minutes, int) or isinstance(timeout_minutes, bool)
            or not 1 <= timeout_minutes <= MAX_TIMEOUT_MINUTES):
        raise ReleaseError(f"back-merge timeout-minutes must be between 1 and {MAX_TIMEOUT_MINUTES}, "
                           f"not {timeout_minutes!r}")


def _in_dev(run: Run, sha: str) -> bool:
    _git(run.repo, "fetch", "--quiet", "origin", f"+{HEADS}{DEV}:refs/remotes/origin/{DEV}", remote=True)
    return _is_ancestor(run, sha, f"refs/remotes/origin/{DEV}")


def _is_ancestor(run: Run, sha: str, ref: str) -> bool:
    args = ("merge-base", "--is-ancestor", sha, ref)
    result = _run_git(run.repo, *args)
    if result.returncode not in (0, 1):
        raise _git_failure(args, result)
    return result.returncode == 0


def _ensure_back_merge_branch(run: Run, branch: str, sha: str) -> None:
    """Create the branch at `sha`; keep an existing one only when it contains `sha` (it may carry a resolution)."""
    try:
        _api(run, "GET", f"git/ref/heads/{branch}")
    except ReleaseError as error:
        if error.status != 404:
            raise
        _api(run, "POST", "git/refs", {"ref": f"{HEADS}{branch}", "sha": sha})
        return
    _git(run.repo, "fetch", "--quiet", "origin", f"+{HEADS}{branch}:refs/remotes/origin/{branch}", remote=True)
    if not _is_ancestor(run, sha, f"refs/remotes/origin/{branch}"):
        raise ReleaseError(f"CIK-REL-012 {branch} exists but does not contain {sha}")


def _ensure_back_merge_pull(run: Run, branch: str, tag: str, sha: str) -> dict[str, Any]:
    pull = _open_pull(run, branch, DEV)
    if pull is not None:
        return pull
    version = tag.removeprefix("v")
    created = _api(run, "POST", "pulls", {"title": f"Back-merge release {version}", "head": branch, "base": DEV,
                                          "body": _BACK_MERGE_BODY.format(version=version, tag=tag, sha=sha)})
    if not isinstance(created, dict):
        raise ReleaseError("pulls: expected a pull request object from the API")
    return created


def _arm_auto_merge(run: Run, node_id: Any) -> str | None:
    """Arm auto-merge with a merge commit unless it is armed so; else the reason, and the run merges the PR itself."""
    try:
        if not isinstance(node_id, str) or not node_id:
            raise ReleaseError("pull request: the API answer has no node_id")
        data = _graphql(run, AUTO_MERGE_QUERY, node_id)
        node = data.get("node")
        if not isinstance(node, dict):
            raise ReleaseError(f"graphql: no pull request with node id {node_id}")
        armed = node.get("autoMergeRequest")
        if isinstance(armed, dict) and armed.get("mergeMethod") == "MERGE":
            return None
        enabled = _graphql(run, ENABLE_AUTO_MERGE, node_id).get("enablePullRequestAutoMerge")
        if not isinstance(enabled, dict):
            raise ReleaseError("enablePullRequestAutoMerge: the API answer does not confirm auto-merge")
        return None
    except ReleaseError as error:
        print(f"::warning::auto-merge unavailable ({_escape_data(str(error))}); "
              "merging in this run when the checks pass")
        return str(error)


def _graphql(run: Run, query: str, node_id: str) -> dict[str, Any]:
    answer = run.gh.api("POST", "graphql", {"query": query, "variables": {"id": node_id}})
    if not isinstance(answer, dict):
        raise ReleaseError("graphql: expected a JSON object from the API")
    errors = answer.get("errors")
    if errors:
        first = errors[0] if isinstance(errors, list) else errors
        raise ReleaseError(str(first.get("message") if isinstance(first, dict) else first))
    data = answer.get("data")
    if not isinstance(data, dict):
        raise ReleaseError("graphql: the API answer has no data")
    return data


def _wait_mergeable(run: Run, wait: _Wait, clock: Callable[[], float], sleep: Callable[[float], None],
                    start: float) -> dict[str, Any] | None:
    pull = _poll(run, wait)
    while ((pull is None or (pull.get("mergeable") is None and not _ended(pull)))
           and clock() - start < MERGEABLE_WAIT_SECONDS):
        sleep(MERGEABLE_POLL_SECONDS)
        pull = _poll(run, wait)
    return pull


def _wait_merged(run: Run, wait: _Wait, pull: dict[str, Any] | None, *, deadline: float, timeout_minutes: int,
                 clock: Callable[[], float], sleep: Callable[[float], None]) -> None:
    while True:
        if pull is not None:
            if pull.get("merged"):
                _require_merge_commit(run, wait)
                return
            if pull.get("state") == "closed":
                raise ReleaseError(f"CIK-REL-014 {wait.url} was closed without merging")
            if pull.get("mergeable") is False:
                _comment_conflict(run, wait.number, wait.branch, armed=wait.refusal is None)
                tail = ("auto-merge stays armed" if wait.refusal is None
                        else "auto-merge is not armed, re-run the back-merge job after resolving the conflict")
                raise ReleaseError(f"CIK-REL-013 {wait.branch} conflicts with {DEV}: resolution steps are on "
                                   f"{wait.url}; {tail}")
            if wait.refusal is not None and pull.get("mergeable_state") == "clean" and _merge_directly(run, wait, pull):
                _require_merge_commit(run, wait)
                return
        remaining = deadline - clock()
        if remaining <= 0:
            raise _merge_timeout(wait, timeout_minutes)
        sleep(min(MERGE_POLL_SECONDS, remaining))
        pull = _poll(run, wait)


def _merge_timeout(wait: _Wait, timeout_minutes: int) -> ReleaseError:
    tail = ("auto-merge stays armed" if wait.refusal is None
            else f"auto-merge is not armed ({wait.refusal}), re-run the back-merge job")
    failure = f"; the last poll failed: {wait.poll_failure}" if wait.poll_failure else ""
    return ReleaseError(f"CIK-REL-014 {wait.url} was not merged within {timeout_minutes} minutes; {tail}{failure}")


def _poll(run: Run, wait: _Wait) -> dict[str, Any] | None:
    """The pull request, or None after a failure that may pass (no status or 5xx); a 4xx fails the run."""
    try:
        pull = _api(run, "GET", f"pulls/{wait.number}")
        if not isinstance(pull, dict):
            raise ReleaseError(f"pulls/{wait.number}: expected a pull request object from the API")
        wait.poll_failure = None
        return pull
    except ReleaseError as error:
        if error.status is not None and error.status < 500:
            raise
        wait.poll_failure = str(error)
        print(f"::warning::{_escape_data(f'reading {wait.url} failed ({error}); polling again')}")
        return None


def _merge_directly(run: Run, wait: _Wait, pull: Mapping[str, Any]) -> bool:
    """Merge with a merge commit, only at the head just read; False when GitHub refuses it for now."""
    try:
        _api(run, "PUT", f"pulls/{wait.number}/merge", {"merge_method": "merge", "sha": _head_sha(pull)})
    except ReleaseError as error:
        if error.status not in _RETRYABLE_MERGE:
            raise
        if str(error) != wait.refusal:
            print(f"::warning::direct merge refused ({_escape_data(str(error))})")
            wait.refusal = str(error)
        return False
    return True


def _require_merge_commit(run: Run, wait: _Wait) -> None:
    """Only a merge commit makes the release an ancestor of dev; a squash or rebase merge leaves it out."""
    if not _in_dev(run, wait.sha):
        raise ReleaseError(f"CIK-REL-015 {wait.url} was merged without a merge commit: {wait.sha} is not in {DEV}; "
                           "re-run the back-merge job to open a new pull request and let it merge with a merge commit")
    print(f"{wait.url} merged")


def _comment_conflict(run: Run, number: Any, branch: str, *, armed: bool) -> None:
    comments = _api(run, "GET", f"issues/{number}/comments?per_page={PAGE_SIZE}")
    if not isinstance(comments, list):
        raise ReleaseError(f"issues/{number}/comments: expected a JSON list of comments from the API")
    if any(isinstance(item, dict) and str(item.get("body") or "").startswith(CONFLICT_MARKER) for item in comments):
        return
    _api(run, "POST", f"issues/{number}/comments",
         {"body": _CONFLICT_COMMENT.format(marker=CONFLICT_MARKER, branch=branch,
                                           next_step=_ARMED_NEXT if armed else _DIRECT_NEXT)})


def _ended(pull: Mapping[str, Any]) -> bool:
    return bool(pull.get("merged")) or pull.get("state") == "closed"


def _require_reviewed_tree(run: Run, sha: str, branch: str, head: str) -> None:
    """The merge commit's second parent is the pull request head that was reviewed, and the merge has its tree."""
    mismatch = f"CIK-REL-011 merge commit {sha} does not have the tree of {branch}"
    parents = _parents(run, sha)
    if len(parents) < 2:
        raise ReleaseError(f"{mismatch}: it is not a merge commit")
    second = parents[1]
    if _run_git(run.repo, "cat-file", "-e", f"{second}^{{commit}}").returncode != 0:
        raise ReleaseError(f"the parents of release merge {sha} are not in this checkout: "
                           "check it out with its full history (fetch-depth: 0)")
    if second != head:
        raise ReleaseError(f"{mismatch}: its second parent is {second}, the reviewed head is {head}")
    if _git(run.repo, "rev-parse", f"{sha}^{{tree}}") != _git(run.repo, "rev-parse", f"{second}^{{tree}}"):
        raise ReleaseError(mismatch)


def _head_sha(pull: Mapping[str, Any]) -> str:
    head = pull.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    if not isinstance(sha, str) or _SHA.fullmatch(sha) is None:
        raise ReleaseError("pull request: the API answer has no head.sha")
    return sha


def _release_pull(run: Run, sha: str) -> dict[str, Any] | None:
    """The merged same-repository pull request into main whose merge commit is `sha`, when its head is
    `release/X.Y.Z`; None for any other push to main.

    One read of the most recently updated closed pull requests into main, matched by merge commit: no lookup by
    commit and none keyed on the CHANGELOG, so a release branch merged without its release commit is still found
    (and stopped by CIK-REL-010). A merge whose second parent is a release commit that no listed pull request
    explains fails, naming the candidates it rejected, instead of passing as "not a release merge". Among several
    accepted pull requests with this merge commit, the one with a release head wins."""
    pulls = _pull_list(run, {"state": "closed", "base": MAIN, "sort": "updated", "direction": "desc",
                             "per_page": str(PAGE_SIZE)})
    rejected = []
    accepted = []
    for pull in pulls:
        if pull.get("merge_commit_sha") != sha:
            continue
        reason = _not_a_merged_pull_of_this_repository(run, pull)
        if reason is None:
            accepted.append(pull)
        else:
            rejected.append(f"{_describe(pull)} {reason}")
    if accepted:
        return next((pull for pull in accepted if RELEASE_BRANCH.fullmatch(_head_ref(pull))), None)
    second = _parents(run, sha)[1:2]
    if second:
        subject = _git(run.repo, "log", "-1", "--format=%s", second[0], "--").strip()
        if is_generated(subject):
            named = f" (rejected: {'; '.join(rejected)})" if rejected else ""
            raise ReleaseError(f"{sha} merges the release commit {second[0]} ({subject}) but none of the last "
                               f"{PAGE_SIZE} closed pull requests into {MAIN} from {run.repository} has it as its "
                               f"merge commit{named}: merge a release only through its release pull request. "
                               "Re-run this job if the list lagged behind the merge; otherwise release the merged "
                               "state as the next patch through a hotfix")
    return None


def _not_a_merged_pull_of_this_repository(run: Run, pull: Mapping[str, Any]) -> str | None:
    head = pull.get("head")
    repo = head.get("repo") if isinstance(head, dict) else None
    base = pull.get("base")
    if not pull.get("merged_at"):
        return "was closed without merging"
    if not isinstance(base, dict) or base.get("ref") != MAIN:
        return f"does not merge into {MAIN}"
    if not _from_this_repository(run, pull):
        return f"has its head in {repo.get('full_name') if isinstance(repo, dict) else None}"
    return None


def _describe(pull: Mapping[str, Any]) -> str:
    url = pull.get("html_url")
    return url if isinstance(url, str) and url else f"#{pull.get('number')}"


def _parents(run: Run, sha: str) -> list[str]:
    header = _git(run.repo, "cat-file", "commit", sha).split("\n\n", 1)[0]
    return [line.split(" ", 1)[1] for line in header.splitlines() if line.startswith("parent ")]


def _ensure_tag(run: Run, name: str, sha: str) -> None:
    """Create the lightweight tag at `sha`; accept it already there, refuse it anywhere else."""
    current = _remote_tag(run, name)
    if current is None:
        try:
            _api(run, "POST", "git/refs", {"ref": f"refs/tags/{name}", "sha": sha})
            return
        except ReleaseError as error:
            if error.status != 422:
                raise
            current = _remote_tag(run, name)
            if current is None:
                raise
    if current != sha:
        raise ReleaseError(f"CIK-REL-009 tag {name} points at {current}, not {sha}; a release tag is never moved")


def _remote_tag(run: Run, name: str) -> str | None:
    try:
        ref = _api(run, "GET", f"git/ref/tags/{name}")
    except ReleaseError as error:
        if error.status == 404:
            return None
        raise
    target = ref.get("object") if isinstance(ref, dict) else None
    sha = target.get("sha") if isinstance(target, dict) else None
    if not isinstance(sha, str) or not sha:
        raise ReleaseError(f"git/ref/tags/{name}: the API answer has no object.sha")
    return sha


def _ensure_release(run: Run, name: str, notes: str) -> None:
    try:
        release = _api(run, "GET", f"releases/tags/{name}")
    except ReleaseError as error:
        if error.status != 404:
            raise
        _api(run, "POST", "releases", {"tag_name": name, "name": name, "body": notes, "make_latest": "true"})
        return
    release_id = release.get("id") if isinstance(release, dict) else None
    if not isinstance(release_id, int):
        raise ReleaseError(f"releases/tags/{name}: the API answer has no id")
    if release.get("body") != notes:
        _api(run, "PATCH", f"releases/{release_id}", {"body": notes})


def _has_local_tag(run: Run, version: str) -> bool:
    args = ("rev-parse", "--verify", "--quiet", f"refs/tags/v{version}")
    found = _run_git(run.repo, *args)
    if found.returncode not in (0, 1):
        raise _git_failure(args, found)
    return found.returncode == 0


def _resumable(run: Run, version: str) -> bool:
    """No release branch: False. Only `release/<version>` with its release commit and no pull request: True (a
    re-run after a failure between push and pull request). Anything else is an open release: refused."""
    refs = _api(run, "GET", f"git/matching-refs/heads/{RELEASE_PREFIX}")
    if not isinstance(refs, list) or not all(isinstance(item, dict) and isinstance(item.get("ref"), str)
                                             for item in refs):
        raise ReleaseError("git/matching-refs: expected a JSON list of ref objects from the API")
    branches = sorted(item["ref"].removeprefix(HEADS) for item in refs)
    if not branches:
        return False
    branch = f"{RELEASE_PREFIX}{version}"
    if branches == [branch]:
        _git(run.repo, "fetch", "--quiet", "origin", f"+{HEADS}{branch}:refs/remotes/origin/{branch}", remote=True)
        subject = _git(run.repo, "log", "-1", "--format=%s", f"refs/remotes/origin/{branch}", "--").strip()
        if subject == f"chore(release): {version}" and _open_pull(run, branch, MAIN) is None:
            _require_cut_from_head(run, branch)
            return True
    raise _open_release_error(run, branches)


def _require_cut_from_head(run: Run, branch: str) -> None:
    """A resumed cut is a re-run of the cut that pushed the branch: its release commit sits on this run's commit."""
    parent = _git(run.repo, "rev-parse", f"refs/remotes/origin/{branch}^").strip()
    head = _git(run.repo, "rev-parse", "HEAD").strip()
    if parent != head:
        raise ReleaseError(f"CIK-REL-002 finish or cancel the open release first: {branch} was cut from {parent}, "
                           f"not from {head}: delete the branch to cut again")


def _open_release_error(run: Run, branches: Sequence[str]) -> ReleaseError:
    described = []
    for branch in branches:
        match = RELEASE_BRANCH.fullmatch(branch)
        if match is not None and _has_local_tag(run, match.group(1)):
            described.append(f"{branch} (released as v{match.group(1)}: delete the branch)")
            continue
        pull = _open_pull(run, branch, MAIN)
        described.append(f"{branch} ({_html_url(pull)})" if pull else branch)
    return ReleaseError(f"CIK-REL-002 finish or cancel the open release first: {', '.join(described)}")


def _require_main_in_dev(run: Run) -> None:
    args = ("merge-base", "--is-ancestor", f"origin/{MAIN}", "HEAD")
    result = _run_git(run.repo, *args)
    if result.returncode == 0:
        return
    if result.returncode != 1:
        raise _git_failure(args, result)
    pulls = _pull_list(run, {"state": "open", "base": DEV, "per_page": str(PAGE_SIZE)})
    back_merge = next((pull for pull in pulls
                       if _head_ref(pull).startswith(BACK_MERGE_PREFIX) and _from_this_repository(run, pull)), None)
    last = last_tag(run.repo)
    action = (f"merge {_html_url(back_merge)}" if back_merge else
              f"re-run the back-merge job of the last Release run, or create {BACK_MERGE_PREFIX}{last or 'vX.Y.Z'} at "
              f"origin/{MAIN}, open its pull request into {DEV} and merge it with a merge commit")
    raise ReleaseError(f"CIK-REL-003 back-merge pending: main is not an ancestor of dev; {action}")


def _require_after_last_release(run: Run, version: str) -> None:
    last = last_tag(run.repo)
    if not is_after(version, last):
        raise ReleaseError(f"CIK-REL-005 {version} is not greater than the last release {str(last).removeprefix('v')}")


def _require_untagged(run: Run, version: str, hint: str) -> None:
    if _remote_tag(run, f"v{version}") is not None:
        raise _tag_exists_error(version, hint)


def _tag_exists_error(version: str, hint: str) -> ReleaseError:
    return ReleaseError(f"CIK-REL-004 tag v{version} already exists; {hint}")


def _ensure_pull_request(run: Run, version: str, notes: str) -> str:
    """Open the release pull request, or bring the notes block of the open one up to date."""
    branch = f"{RELEASE_PREFIX}{version}"
    pull = _open_pull(run, branch, MAIN)
    if pull is None:
        created = _api(run, "POST", "pulls", {"title": f"Release {version}", "head": branch, "base": MAIN,
                                              "body": release_pr_body(version, notes)})
        return _html_url(created)
    body = pull.get("body") or ""
    updated = replace_notes_block(body, notes)
    if updated != body:
        _api(run, "PATCH", f"pulls/{pull.get('number')}", {"body": updated})
    return _html_url(pull)


def _open_pull(run: Run, branch: str, base: str) -> dict[str, Any] | None:
    """The open pull request of `branch` of this repository: `head=owner:branch` also matches a fork that the same
    owner holds, so the head repository is checked."""
    owner = run.repository.split("/", 1)[0]
    pulls = _pull_list(run, {"state": "open", "head": f"{owner}:{branch}", "base": base})
    return next((pull for pull in pulls if _from_this_repository(run, pull)), None)


def _from_this_repository(run: Run, pull: Mapping[str, Any]) -> bool:
    head = pull.get("head")
    repo = head.get("repo") if isinstance(head, dict) else None
    return isinstance(repo, dict) and repo.get("full_name") == run.repository


def _pull_list(run: Run, query: Mapping[str, str]) -> list[dict[str, Any]]:
    pulls = _api(run, "GET", f"pulls?{urlencode(query)}")
    if not isinstance(pulls, list) or not all(isinstance(pull, dict) for pull in pulls):
        raise ReleaseError("pulls: expected a JSON list of pull request objects from the API")
    return pulls


def _head_ref(pull: Mapping[str, Any]) -> str:
    head = pull.get("head")
    ref = head.get("ref") if isinstance(head, dict) else None
    return ref if isinstance(ref, str) else ""


def _html_url(pull: Any) -> str:
    url = pull.get("html_url") if isinstance(pull, dict) else None
    if not isinstance(url, str) or not url:
        raise ReleaseError("pull request: the API answer has no html_url")
    return url


def _api(run: Run, method: str, route: str, payload: Mapping[str, Any] | None = None) -> Any:
    return run.gh.api(method, f"repos/{run.repository}/{route}", payload)


def _dry_prepare(run: Run, version: str, commits: Sequence[Commit]) -> Prepared:
    """`prepare` in a throwaway worktree of HEAD, so the caller's checkout keeps no trace of the dry run."""
    with tempfile.TemporaryDirectory(prefix="ci-kit-dry-run-") as directory:
        tree = Path(directory) / "tree"
        _git(run.repo, "worktree", "add", "--quiet", "--detach", str(tree), "HEAD")
        try:
            prepared = prepare(tree, version=version, repository=run.repository, date=run.today, config=run.config,
                               gh=run.gh, commits=commits)
        finally:
            removed = _run_git(run.repo, "worktree", "remove", "--force", str(tree))
        if removed.returncode != 0:
            raise _git_failure(("worktree", "remove", str(tree)), removed)
    return prepared


def _dry_run_summary(version: str, commits: Sequence[Commit], notes: str) -> str:
    lines = [f"### Release {version} (dry run)", ""]
    for commit in commits:
        flag = f" (override from #{commit.override_pr})" if commit.override_pr is not None else ""
        lines.append(f"- {commit.subject}{flag}")
    return "\n".join([*lines, "", notes, ""])


def _write_summary(run: Run, text: str) -> None:
    if run.step_summary is None:
        sys.stdout.write(text)
        return
    _append(run.step_summary, text, "the step summary")


def _append(path: Path, text: str, label: str) -> None:
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as error:
        raise ReleaseError(f"cannot write {label} to {path}: {error}") from error


def _commit(repo: Path, prepared: Prepared, subject: str) -> None:
    _git(repo, "add", "--", *prepared.paths)
    _git(repo, "commit", "--quiet", "--allow-empty", "-m", subject)


def _notes_block(notes: str) -> str:
    return f"{NOTES_START}\n{notes}\n{NOTES_END}"


def _refusal(porcelain: str, ref: str) -> str | None:
    """The summary `git push --porcelain` gives a refused `ref` (flag `!`), such as `[rejected] (stale info)`; None
    when the ref was not refused. Porcelain summaries are not translated."""
    for line in porcelain.splitlines():
        flag, _, rest = line.partition("\t")
        target, _, summary = rest.partition("\t")
        if flag == "!" and target.endswith(f":{ref}"):
            return summary.strip()
    return None


def _push_failure(branch: str, result: subprocess.CompletedProcess[str]) -> ReleaseError:
    """A refused push with the ref's summary and what the remote said; any other push failure as a git failure."""
    args = ("push", "origin", f"HEAD:{HEADS}{branch}")
    refusal = _refusal(result.stdout, f"{HEADS}{branch}")
    if refusal is None:
        return _git_failure(args, result)
    said = [line.strip() for line in result.stderr.splitlines() if line.startswith("remote:")]
    return ReleaseError(f"git {' '.join(args)} was refused: {refusal}" + "".join(f"; {line}" for line in said))


def _run_git(repo: Path, *args: str, remote: bool = False) -> subprocess.CompletedProcess[str]:
    argv = ["git", "-c", "core.hooksPath=/dev/null", *(CREDENTIALS if remote else ()), *args]
    try:
        return subprocess.run(argv, cwd=repo, encoding="utf-8", errors="replace", capture_output=True, check=False)
    except OSError as error:
        raise ReleaseError(f"cannot run git in {repo}: {error}") from error


def _git(repo: Path, *args: str, remote: bool = False) -> str:
    result = _run_git(repo, *args, remote=remote)
    if result.returncode != 0:
        raise _git_failure(args, result)
    return result.stdout


def _git_failure(args: Sequence[str], result: subprocess.CompletedProcess[str]) -> ReleaseError:
    lines = result.stderr.strip().splitlines()
    return ReleaseError(f"git {' '.join(args)} failed: {lines[-1] if lines else f'exit code {result.returncode}'}")
