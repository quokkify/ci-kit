"""The back-merge of the release flow: merge the released commit into `dev`, so that `main` stays its ancestor."""
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ci_kit.annotations import escape_data
from ci_kit.release.branch_model import BACK_MERGE_PREFIX, DEV
from ci_kit.release.errors import ReleaseError
from ci_kit.release.flow import (HEADS, PAGE_SIZE, _RELEASE_TAG, _SHA, Run, _api, _git, _head_sha, _html_url, _is_ancestor, _open_pull, report, write_outputs)

MERGEABLE_WAIT_SECONDS = 60
MERGEABLE_POLL_SECONDS = 5
MERGE_POLL_SECONDS = 30
MAX_TIMEOUT_MINUTES = 50
CONFLICT_MARKER = "<!-- ci-kit:back-merge-conflict -->"
AUTO_MERGE_QUERY = "query($id: ID!) { node(id: $id) { ... on PullRequest { autoMergeRequest { mergeMethod } } } }"
ENABLE_AUTO_MERGE = ("mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: MERGE}) "
                     "{ clientMutationId } }")
_RETRYABLE_MERGE = (405, 409)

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


def back_merge(run: Run, *, tag: str, sha: str, timeout_minutes: int = 45,
               clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> int:
    """Merge the released commit `sha` back into `dev` through `back-merge/<tag>`; each run converges from the top."""
    try:
        return _back_merge(run, tag=tag, sha=sha, timeout_minutes=timeout_minutes, clock=clock, sleep=sleep)
    except ReleaseError as error:
        return report(error)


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


def _ensure_back_merge_branch(run: Run, branch: str, sha: str) -> None:
    """Give the branch a head of its own on top of `sha`: required checks are bound to the head commit, and `main`
    already ran them on `sha`. An existing branch that carries more than `sha` (a resolution) stays as it is."""
    try:
        existing = _api(run, "GET", f"git/ref/heads/{branch}")
    except ReleaseError as error:
        if error.status != 404:
            raise
        _api(run, "POST", "git/refs", {"ref": f"{HEADS}{branch}", "sha": _marker_commit(run, branch, sha)})
        return
    _git(run.repo, "fetch", "--quiet", "origin", f"+{HEADS}{branch}:refs/remotes/origin/{branch}", remote=True)
    if not _is_ancestor(run, sha, f"refs/remotes/origin/{branch}"):
        raise ReleaseError(f"CIK-REL-012 {branch} exists but does not contain {sha}")
    if _ref_sha(existing, branch) == sha:
        _api(run, "PATCH", f"git/refs/heads/{branch}", {"sha": _marker_commit(run, branch, sha), "force": False})


def _marker_commit(run: Run, branch: str, sha: str) -> str:
    """An empty commit on top of `sha`, made through the API so that GitHub signs it for the App."""
    release = _api(run, "GET", f"git/commits/{sha}")
    tree = release.get("tree") if isinstance(release, dict) else None
    tree_sha = tree.get("sha") if isinstance(tree, dict) else None
    if not isinstance(tree_sha, str) or _SHA.fullmatch(tree_sha) is None:
        raise ReleaseError(f"git/commits/{sha}: expected a commit object with a tree sha from the API")
    version = branch.removeprefix(BACK_MERGE_PREFIX).removeprefix("v")
    made = _api(run, "POST", "git/commits",
                {"message": f"chore(release): back-merge {version}", "tree": tree_sha, "parents": [sha]})
    created = made.get("sha") if isinstance(made, dict) else None
    if not isinstance(created, str) or _SHA.fullmatch(created) is None:
        raise ReleaseError("git/commits: expected a commit object with a sha from the API")
    return created


def _ref_sha(ref: Any, branch: str) -> str:
    target = ref.get("object") if isinstance(ref, dict) else None
    sha = target.get("sha") if isinstance(target, dict) else None
    if not isinstance(sha, str):
        raise ReleaseError(f"git/ref/heads/{branch}: expected a ref object with a sha from the API")
    return sha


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
        print(f"::warning::auto-merge unavailable ({escape_data(str(error))}); "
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
        print(f"::warning::{escape_data(f'reading {wait.url} failed ({error}); polling again')}")
        return None


def _merge_directly(run: Run, wait: _Wait, pull: Mapping[str, Any]) -> bool:
    """Merge with a merge commit, only at the head just read; False when GitHub refuses it for now."""
    try:
        _api(run, "PUT", f"pulls/{wait.number}/merge", {"merge_method": "merge", "sha": _head_sha(pull)})
    except ReleaseError as error:
        if error.status not in _RETRYABLE_MERGE:
            raise
        if str(error) != wait.refusal:
            print(f"::warning::direct merge refused ({escape_data(str(error))})")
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
