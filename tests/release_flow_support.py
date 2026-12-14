"""Git origin fixtures and a stateful GitHub API fake for the release flow tests."""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from ci_kit.release.errors import ReleaseError
from module_test_support import GIT_ENV, git

# Bound at import so tests that patch subprocess.run leave the fixture's git untouched.
_run = subprocess.run
MERGED_AT = "2026-12-01T00:00:00Z"


def _git_raw(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = _run(["git", *args], cwd=cwd, capture_output=True, text=True, env={**os.environ, **GIT_ENV})
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed in {cwd}: {result.stderr.strip()}")
    return result


def commit_all(repo: Path, message: str, *, allow_empty: bool = False) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", *(["--allow-empty"] if allow_empty else []), "-m", message)
    return git(repo, "rev-parse", "HEAD")


class Origin:
    """A bare `origin.git`, a `seed` clone that authors history, and fresh clones for the code under test."""

    def __init__(self, tmp: Path, repository: str) -> None:
        self.tmp = tmp
        self.repository = repository
        self.path = tmp / "origin.git"
        self.seed = tmp / "seed"
        self._clones = itertools.count(1)

    @classmethod
    def create(cls, tmp: Path, repository: str = "acme/widget") -> Origin:
        origin = cls(Path(tmp).resolve(), repository)
        origin.tmp.mkdir(parents=True, exist_ok=True)
        git(origin.tmp, "init", "-q", "--bare", "-b", "main", str(origin.path))
        git(origin.tmp, "clone", "-q", str(origin.path), str(origin.seed))
        _configure(origin.seed)
        return origin

    def commit(self, subject: str, body: str = "", files: Mapping[str, str] | None = None, *,
               branch: str = "dev") -> str:
        self._switch_seed(branch)
        for name, content in (files or {}).items():
            target = self.seed / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        sha = commit_all(self.seed, f"{subject}\n\n{body}" if body else subject, allow_empty=True)
        git(self.seed, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return sha

    def merge(self, head: str, base: str, title: str, *, resolve: Mapping[str, str] | None = None) -> str:
        """Merge `head` into `base` with a merge commit; a conflict is resolved with the contents in `resolve`."""
        self._switch_seed(base)
        merged = _git_raw(self.seed, "merge", "-q", "--no-ff", "-m", title, f"origin/{head}", check=False)
        if merged.returncode != 0:
            if resolve is None:
                _git_raw(self.seed, "merge", "--abort", check=False)
                raise AssertionError(f"merging {head} into {base} conflicts: {merged.stdout.strip()}")
            for name, content in resolve.items():
                (self.seed / name).write_text(content, encoding="utf-8")
            git(self.seed, "add", "-A")
            git(self.seed, "commit", "-q", "--no-edit")
        git(self.seed, "push", "-q", "origin", f"HEAD:refs/heads/{base}")
        return git(self.seed, "rev-parse", "HEAD")

    def squash(self, head: str, base: str, title: str) -> str:
        """Squash-merge `head` into `base`: one commit with the merged tree and only `base` as its parent."""
        self._switch_seed(base)
        git(self.seed, "merge", "-q", "--squash", f"origin/{head}")
        git(self.seed, "commit", "-q", "-m", title)
        git(self.seed, "push", "-q", "origin", f"HEAD:refs/heads/{base}")
        return git(self.seed, "rev-parse", "HEAD")

    def cherry_pick(self, sha: str, *, branch: str) -> str:
        """`git cherry-pick -x` of `sha` onto `branch`, pushed."""
        self._switch_seed(branch)
        git(self.seed, "cherry-pick", "-x", sha)
        git(self.seed, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return git(self.seed, "rev-parse", "HEAD")

    def tag(self, name: str, rev: str) -> None:
        git(self.path, "update-ref", f"refs/tags/{name}", self.rev(rev), "")

    def branch(self, name: str, rev: str) -> None:
        git(self.path, "update-ref", f"refs/heads/{name}", self.rev(rev))

    def rev(self, ref: str) -> str:
        return git(self.path, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")

    def rev_or_none(self, ref: str) -> str | None:
        result = _git_raw(self.path, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}",
                          check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    def subject(self, rev: str) -> str:
        return git(self.path, "log", "-1", "--format=%s", rev, "--")

    def show(self, rev: str, path: str) -> str:
        return _git_raw(self.path, "show", f"{rev}:{path}").stdout

    def checkout(self, ref: str = "dev") -> Path:
        clone = self.tmp / f"checkout-{next(self._clones)}"
        git(self.tmp, "clone", "-q", str(self.path), str(clone))
        _configure(clone)
        git(clone, "fetch", "-q", "--tags", "origin")
        if _git_raw(clone, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{ref}", check=False).returncode == 0:
            git(clone, "switch", "-q", "-C", ref, f"origin/{ref}")
        else:
            git(clone, "switch", "-q", "--detach", ref)
        return clone

    def _switch_seed(self, branch: str) -> None:
        git(self.seed, "fetch", "-q", "--prune", "origin")
        if self.rev_or_none(f"refs/heads/{branch}") is not None:
            git(self.seed, "switch", "-q", "-C", branch, f"origin/{branch}")
        elif _git_raw(self.seed, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode == 0:
            raise AssertionError(f"branch {branch} does not exist on origin; create it with Origin.branch first")
        else:
            git(self.seed, "switch", "-q", "--orphan", branch)


def _configure(repo: Path) -> None:
    for key, value in (("user.name", "test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false"),
                       ("tag.gpgsign", "false"), ("core.hooksPath", "/dev/null")):
        git(repo, "config", key, value)


def pull_request(number: int, title: str, *, repository: str = "acme/widget", head: str = "feature",
                 head_sha: str = "0" * 40, base: str = "dev", body: str = "", merged: bool = True,
                 merge_commit_sha: str | None = None) -> dict[str, Any]:
    """A pull request object in the shape of GitHub's REST API."""
    return {
        "number": number,
        "node_id": f"PR_{number}",
        "html_url": f"https://github.com/{repository}/pull/{number}",
        "title": title,
        "body": body,
        "labels": [],
        "state": "closed" if merged else "open",
        "merged": merged,
        "merged_at": MERGED_AT if merged else None,
        "merge_commit_sha": merge_commit_sha,
        "mergeable": None,
        "mergeable_state": "unknown",
        "head": {"ref": head, "sha": head_sha, "repo": {"full_name": repository}},
        "base": {"ref": base, "sha": "0" * 40, "repo": {"full_name": repository}},
    }


def _not_found(method: str, path: str) -> ReleaseError:
    return ReleaseError(f"gh api {method} {path} failed: HTTP 404", status=404)


def _unprocessable(method: str, path: str) -> ReleaseError:
    return ReleaseError(f"gh api {method} {path} failed: HTTP 422", status=422)


class StatefulGh:
    """`Gh` with state: git ref routes read and write the bare origin, the other routes live in memory."""

    def __init__(self, origin: Origin) -> None:
        self.origin = origin
        self.repository = origin.repository
        self.calls: list[tuple[str, str, dict | None]] = []
        self.prs: dict[int, dict] = {}
        self.created_prs: list[dict] = []
        self.comments: dict[int, list[str]] = {}
        self.releases: dict[str, dict] = {}
        self.pr_script: dict[int, list[dict]] = {}
        self.fail: dict[tuple[str, str], ReleaseError] = {}
        # An answer returned verbatim for (method, path), to simulate an API reply of an unexpected shape.
        self.answers: dict[tuple[str, str], Any] = {}
        # Refs under these prefixes are left out of matching-refs answers, as a ref created concurrently would be.
        self.hidden_matching_refs: tuple[str, ...] = ()
        # Set to a message to make enablePullRequestAutoMerge fail the way `Gh` reports a GraphQL error.
        self.auto_merge_error: str | None = None
        # Set to an answer that enablePullRequestAutoMerge returns verbatim, without arming anything.
        self.auto_merge_answer: dict | None = None
        self._auto_merge: dict[int, str] = {}
        self._release_ids = itertools.count(1)

    def writes(self) -> list[tuple[str, str, dict | None]]:
        return [call for call in self.calls if call[0] != "GET"]

    def auto_merge_armed(self, number: int, method: str) -> bool:
        return self._auto_merge.get(number) == method

    def api(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        path = path.replace("{repository}", self.repository)
        self.calls.append((method, path, None if payload is None else dict(payload)))
        if (method, path) in self.fail:
            raise self.fail[(method, path)]
        if (method, path) in self.answers:
            return copy.deepcopy(self.answers[(method, path)])
        self._follow_heads()
        if method == "GET" and payload is not None:
            raise ReleaseError(f"gh api GET {path} cannot carry a payload")
        if path == "graphql" and method == "POST":
            return self._graphql(dict(payload or {}))
        prefix = f"repos/{self.repository}/"
        if not path.startswith(prefix):
            raise AssertionError(f"unexpected gh call {method} {path}")
        route, _, query = path[len(prefix):].partition("?")
        for pattern, handler in self._routes():
            match = re.fullmatch(pattern, f"{method} {route}")
            if match:
                return copy.deepcopy(handler(method, path, parse_qs(query), dict(payload or {}), *match.groups()))
        raise AssertionError(f"unexpected gh call {method} {path}")

    def _follow_heads(self) -> None:
        """An open pull request's head SHA follows its branch, as on GitHub; a closed one keeps its last head."""
        for pull in self.prs.values():
            if pull["state"] == "open":
                sha = self.origin.rev_or_none(f"refs/heads/{pull['head']['ref']}")
                if sha is not None:
                    pull["head"]["sha"] = sha

    def _routes(self) -> list[tuple[str, Any]]:
        return [
            (r"GET git/ref/(.+)", self._get_ref),
            (r"POST git/refs", self._create_ref),
            (r"PATCH git/refs/(.+)", self._update_ref),
            (r"GET git/commits/([0-9a-f]{40})", self._get_commit),
            (r"POST git/commits", self._create_commit),
            (r"GET git/matching-refs/(.*)", self._matching_refs),
            (r"GET pulls", self._list_pulls),
            (r"POST pulls", self._create_pull),
            (r"GET pulls/(\d+)", self._get_pull),
            (r"PATCH pulls/(\d+)", self._update_pull),
            (r"PUT pulls/(\d+)/merge", self._merge_pull),
            (r"GET commits/([0-9a-f]{40})/pulls", self._commit_pulls),
            (r"GET issues/(\d+)/comments", self._list_comments),
            (r"POST issues/(\d+)/comments", self._create_comment),
            (r"GET releases/tags/(.+)", self._get_release),
            (r"POST releases", self._create_release),
            (r"PATCH releases/(\d+)", self._update_release),
        ]

    def _ref_object(self, ref: str, sha: str) -> dict[str, Any]:
        return {"ref": ref, "object": {"sha": sha, "type": "commit"}}

    def _get_ref(self, method, path, query, payload, name):
        sha = self.origin.rev_or_none(f"refs/{name}")
        if sha is None:
            raise _not_found(method, path)
        return self._ref_object(f"refs/{name}", sha)

    def _create_ref(self, method, path, query, payload):
        ref, sha = payload["ref"], payload["sha"]
        if self.origin.rev_or_none(ref) is not None or self.origin.rev_or_none(sha) is None:
            raise _unprocessable(method, path)
        git(self.origin.path, "update-ref", ref, sha, "")
        return self._ref_object(ref, sha)

    def _update_ref(self, method, path, query, payload, name):
        """Without `force`, only a fast-forward, as on GitHub."""
        ref, sha = f"refs/{name}", payload["sha"]
        current = self.origin.rev_or_none(ref)
        if current is None or self.origin.rev_or_none(sha) is None:
            raise _unprocessable(method, path)
        fast_forward = _git_raw(self.origin.path, "merge-base", "--is-ancestor", current, sha, check=False)
        if not payload.get("force", False) and fast_forward.returncode != 0:
            raise _unprocessable(method, path)
        git(self.origin.path, "update-ref", ref, sha, current)
        return self._ref_object(ref, sha)

    def _get_commit(self, method, path, query, payload, sha):
        if self.origin.rev_or_none(sha) is None:
            raise _not_found(method, path)
        return {"sha": sha, "tree": {"sha": git(self.origin.path, "rev-parse", f"{sha}^{{tree}}")}}

    def _create_commit(self, method, path, query, payload):
        if set(payload) != {"message", "tree", "parents"}:
            raise AssertionError(f"a commit made for the App carries no author or committer: {sorted(payload)}")
        parents = [part for parent in payload["parents"] for part in ("-p", parent)]
        made = _git_raw(self.origin.path, "commit-tree", payload["tree"], *parents, "-m", payload["message"])
        return {"sha": made.stdout.strip(), "tree": {"sha": payload["tree"]}}

    def _matching_refs(self, method, path, query, payload, prefix):
        out = git(self.origin.path, "for-each-ref", "--format=%(refname) %(objectname)", "refs/")
        refs = [line.split(" ") for line in out.splitlines()]
        return [self._ref_object(ref, sha) for ref, sha in refs
                if ref.startswith(f"refs/{prefix}") and not ref.startswith(self.hidden_matching_refs)]

    def _list_pulls(self, method, path, query, payload):
        """`head=owner:branch` matches the owner of the head repository, as on GitHub: a fork owned by the same
        account matches too."""
        state = query.get("state", ["open"])[0]
        head = query.get("head", [None])[0]
        base = query.get("base", [None])[0]
        return [
            pull for _, pull in sorted(self.prs.items())
            if state in ("all", pull["state"])
            and (head is None or head == f"{pull['head']['repo']['full_name'].split('/')[0]}:{pull['head']['ref']}")
            and (base is None or base == pull["base"]["ref"])
        ]

    def _create_pull(self, method, path, query, payload):
        head, base = payload["head"], payload["base"]
        head_sha = self.origin.rev_or_none(f"refs/heads/{head}")
        duplicates = [pull for pull in self._list_pulls(method, path, {"head": [f"{self.repository.split('/')[0]}:{head}"],
                                                                        "base": [base]}, {})
                      if pull["head"]["repo"]["full_name"] == self.repository]
        if head_sha is None or duplicates:
            raise _unprocessable(method, path)
        self.created_prs.append(dict(payload))
        number = max(self.prs, default=0) + 1
        pull = pull_request(number, payload["title"], repository=self.repository, head=head, head_sha=head_sha,
                            base=base, body=payload.get("body", ""), merged=False)
        self.prs[number] = pull
        return pull

    def _pull(self, method: str, path: str, number: str) -> dict[str, Any]:
        if int(number) not in self.prs:
            raise _not_found(method, path)
        return self.prs[int(number)]

    def _get_pull(self, method, path, query, payload, number):
        """A scripted state with `merged: True` merges an open pull request for real, with a merge commit."""
        pull = self._pull(method, path, number)
        script = self.pr_script.get(int(number))
        if script:
            state = script.pop(0)
            if state.get("merged") and pull["state"] == "open":
                self.merge(int(number))
            pull.update(state)
        return pull

    def merge(self, number: int, *, squash: bool = False) -> str:
        """Merge an open pull request on the origin, as GitHub would, without recording an API call."""
        pull = self.prs[number]
        head, base = pull["head"]["ref"], pull["base"]["ref"]
        owner = self.repository.split("/")[0]
        title = f"Merge pull request #{number} from {owner}/{head}"
        merge = (self.origin.squash(head, base, f"{pull['title']} (#{number})") if squash
                 else self.origin.merge(head, base, title))
        pull.update(state="closed", merged=True, merged_at=MERGED_AT, merge_commit_sha=merge)
        return merge

    def _update_pull(self, method, path, query, payload, number):
        pull = self._pull(method, path, number)
        pull.update({key: payload[key] for key in ("title", "body", "state") if key in payload})
        return pull

    def _merge_pull(self, method, path, query, payload, number):
        pull = self._pull(method, path, number)
        if pull["state"] != "open":
            raise ReleaseError(f"gh api {method} {path} failed: HTTP 405", status=405)
        if payload.get("sha") not in (None, pull["head"]["sha"]):
            raise ReleaseError(f"gh api {method} {path} failed: HTTP 409", status=409)
        return {"sha": self.merge(int(number)), "merged": True}

    def _commit_pulls(self, method, path, query, payload, sha):
        return [pull for _, pull in sorted(self.prs.items())
                if sha in (pull.get("merge_commit_sha"), pull["head"]["sha"])]

    def _list_comments(self, method, path, query, payload, number):
        self._pull(method, path, number)
        return [{"body": body} for body in self.comments.get(int(number), [])]

    def _create_comment(self, method, path, query, payload, number):
        self._pull(method, path, number)
        self.comments.setdefault(int(number), []).append(payload["body"])
        return {"body": payload["body"]}

    def _get_release(self, method, path, query, payload, tag):
        if tag not in self.releases:
            raise _not_found(method, path)
        return self.releases[tag]

    def _create_release(self, method, path, query, payload):
        tag = payload["tag_name"]
        if tag in self.releases:
            raise _unprocessable(method, path)
        self.releases[tag] = {**payload, "id": next(self._release_ids)}
        return self.releases[tag]

    def _update_release(self, method, path, query, payload, release_id):
        for release in self.releases.values():
            if release["id"] == int(release_id):
                release.update(payload)
                return release
        raise _not_found(method, path)

    def _graphql(self, payload: dict[str, Any]) -> Any:
        query = str(payload.get("query", ""))
        node = str(payload.get("variables", {}).get("id", ""))
        match = re.fullmatch(r"PR_(\d+)", node)
        if match is None or int(match.group(1)) not in self.prs:
            raise ReleaseError(f"gh api POST graphql failed: Could not resolve to a node with the global id of '{node}'")
        number = int(match.group(1))
        if "enablePullRequestAutoMerge" in query:
            if self.auto_merge_error is not None:
                raise ReleaseError(f"gh api POST graphql failed: {self.auto_merge_error}")
            if self.auto_merge_answer is not None:
                return copy.deepcopy(self.auto_merge_answer)
            method = re.search(r"mergeMethod:\s*(\w+)", query)
            self._auto_merge[number] = method.group(1) if method else "MERGE"
            return {"data": {"enablePullRequestAutoMerge": {"clientMutationId": None}}}
        if "autoMergeRequest" in query:
            armed = self._auto_merge.get(number)
            return {"data": {"node": {"autoMergeRequest": {"mergeMethod": armed} if armed else None}}}
        raise AssertionError(f"unexpected GraphQL query {query!r}")


_FAKE_GH = """\
import json
import re
import sys
from pathlib import Path

data = json.loads((Path(__file__).parent / "gh.json").read_text(encoding="utf-8"))
args = sys.argv[1:]
match = re.fullmatch(r"repos/[^/]+/[^/]+/pulls/([0-9]+)", args[1]) if len(args) == 2 and args[0] == "api" else None
if match is None:
    sys.exit(f"fake gh: unexpected arguments {args}")
number = match.group(1)
if number in data["prs"]:
    print(json.dumps(data["prs"][number]))
elif number in data["failures"]:
    sys.exit(f"gh: Server Error (HTTP {data['failures'][number]})")
else:
    sys.exit("gh: Not Found (HTTP 404)")
"""


def fake_gh_bin(tmp: Path, prs: Mapping[int, dict], *, failures: Mapping[int, int] | None = None) -> Path:
    """Write an executable `gh` that serves `gh api repos/<repo>/pulls/<n>` from `prs`, fails with the HTTP status
    in `failures`, answers 404 for any other number and exits 1 for anything else. Returns its directory."""
    directory = Path(tmp) / "fake-gh-bin"
    directory.mkdir(parents=True, exist_ok=True)
    data = {"prs": {str(n): pull for n, pull in prs.items()},
            "failures": {str(n): status for n, status in (failures or {}).items()}}
    (directory / "gh.json").write_text(json.dumps(data), encoding="utf-8")
    script = directory / "gh"
    script.write_text(f"#!{sys.executable}\n{_FAKE_GH}", encoding="utf-8")
    script.chmod(0o755)
    return directory
