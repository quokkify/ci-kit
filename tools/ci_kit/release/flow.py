"""The release-branch commands of the dev-to-main release flow: each returns an exit code and never raises."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ci_kit.cli import _annotations, _escape_data, _escape_property
from ci_kit.release.commits import Commit, last_tag, release_range
from ci_kit.release.config import ReleaseConfig
from ci_kit.release.errors import ReleaseError
from ci_kit.release.gh import Gh
from ci_kit.release.prepare import Prepared, prepare, section_at
from ci_kit.release.version import Bump, is_after, next_version

DEV = "dev"
MAIN = "main"
HEADS = "refs/heads/"
RELEASE_PREFIX = "release/"
BACK_MERGE_PREFIX = "back-merge/"
RELEASE_BRANCH = re.compile(r"^release/((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))$", re.ASCII)
NOTES_START = "<!-- ci-kit:release-notes:start -->"
NOTES_END = "<!-- ci-kit:release-notes:end -->"
CREDENTIALS = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
FALLBACK_TITLE = "ci-kit release"
PAGE_SIZE = 100
_CODE = re.compile(r"^CIK-REL-\d{3}")
_HEADING_DATE = re.compile(r"\((\d{4}-\d{2}-\d{2})\)\s*$")

_PR_BODY = """\
This pull request releases {version}. Merge it with a merge commit; `main` allows no other method.

Merging tags the merge commit `v{version}`, creates the GitHub Release from the notes below, runs the publish job \
when the repository has one, and opens `back-merge/v{version}` into `dev`, which merges itself.

Before merging
- [ ] The notes below describe this release. To fix an entry, edit the source pull request's title or body, then \
push to `release/{version}` or re-run the refresh job.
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
        if _rejected(pushed.stdout, f"{HEADS}{branch}"):
            raise _open_release_error(run, [branch])
        raise _git_failure(("push", branch), pushed)
    url = _ensure_pull_request(run, target, prepared.notes)
    write_outputs(run.github_output, {"version": target, "branch": branch, "pull-request": url})
    return 0


def _refresh(run: Run, *, ref: str) -> int:
    branch = ref.removeprefix(HEADS)
    match = RELEASE_BRANCH.fullmatch(branch) if ref.startswith(HEADS) else None
    if match is None:
        raise ReleaseError(f"CIK-REL-005 {branch} is not release/X.Y.Z")
    version = match.group(1)
    _require_after_last_release(run, version)
    _require_untagged(run, version, f"{branch} names a released version: close its pull request, delete the branch "
                                    "and release from an unreleased version")
    rendered = section_at(run.repo, "HEAD", version)
    dated = _HEADING_DATE.search(rendered.split("\n", 1)[0]) if rendered else None
    prepared = prepare(run.repo, version=version, repository=run.repository,
                       date=dated.group(1) if dated else run.today, config=run.config, gh=run.gh)
    if prepared.changed:
        _commit(run.repo, prepared, f"chore(release): refresh {version}")
        _git(run.repo, "push", "origin", f"HEAD:{HEADS}{branch}", remote=True)
    url = _ensure_pull_request(run, version, prepared.notes)
    write_outputs(run.github_output, {"version": version, "branch": branch, "pull-request": url})
    return 0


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
            return True
    raise _open_release_error(run, branches)


def _open_release_error(run: Run, branches: Sequence[str]) -> ReleaseError:
    described = []
    for branch in branches:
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
    back_merge = next((pull for pull in pulls if _head_ref(pull).startswith(BACK_MERGE_PREFIX)), None)
    action = (f"merge {_html_url(back_merge)}" if back_merge else
              "open a back-merge pull request from main into dev and merge it with a merge commit")
    raise ReleaseError(f"CIK-REL-003 back-merge pending: main is not an ancestor of dev; {action}")


def _require_after_last_release(run: Run, version: str) -> None:
    last = last_tag(run.repo)
    if not is_after(version, last):
        raise ReleaseError(f"CIK-REL-005 {version} is not greater than the last release {str(last).removeprefix('v')}")


def _require_untagged(run: Run, version: str, hint: str) -> None:
    try:
        _api(run, "GET", f"git/ref/tags/v{version}")
    except ReleaseError as error:
        if error.status == 404:
            return
        raise
    raise ReleaseError(f"CIK-REL-004 tag v{version} already exists; {hint}")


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
    owner = run.repository.split("/", 1)[0]
    pulls = _pull_list(run, {"state": "open", "head": f"{owner}:{branch}", "base": base})
    return pulls[0] if pulls else None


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


def _rejected(porcelain: str, ref: str) -> bool:
    """Whether `git push --porcelain` reports `ref` rejected: flag `!` on the line of the ref, whatever the locale."""
    for line in porcelain.splitlines():
        flag, _, rest = line.partition("\t")
        if flag == "!" and rest.split("\t", 1)[0].endswith(f":{ref}"):
            return True
    return False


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
