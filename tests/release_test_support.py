from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ci_kit.release.errors import ReleaseError

# Bound at import so tests that patch subprocess.run (the gh wrapper tests) leave real git untouched.
_run = subprocess.run


class FakeGh:
    def __init__(self, repository: str = "acme/widget",
                 responses: Mapping[tuple[str, str], Any] | None = None, *, missing_pulls: bool = False) -> None:
        self.repository = repository
        self.responses = dict(responses or {})
        # When set, a pull request lookup without a listed response answers 404 instead of failing the test.
        self.missing_pulls = missing_pulls
        self.calls: list[tuple[str, str, Any]] = []

    def api(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        path = path.replace("{repository}", self.repository)
        self.calls.append((method, path, payload))
        key = (method, path)
        if key not in self.responses and self.missing_pulls and method == "GET" \
                and re.fullmatch(rf"repos/{re.escape(self.repository)}/pulls/\d+", path):
            raise ReleaseError(f"gh api GET {path} failed: HTTP 404", status=404)
        if key not in self.responses:
            raise AssertionError(f"unexpected gh call {method} {path}")
        response = self.responses[key]
        if isinstance(response, ReleaseError):
            raise response
        return response


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.git("init", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str) -> str:
        result = _run(["git", *args], cwd=self.root, text=True, capture_output=True, check=False)
        if result.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
        return result.stdout

    def commit(self, subject: str, body: str = "", files: Mapping[str, str] | None = None) -> str:
        for name, content in (files or {}).items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.git("add", "-A")
        message = f"{subject}\n\n{body}" if body else subject
        self.git("commit", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def tag(self, name: str, ref: str = "HEAD") -> None:
        self.git("tag", name, ref)

    def switch(self, branch: str, start: str | None = None) -> None:
        if start is None:
            self.git("switch", branch)
        else:
            self.git("switch", "-c", branch, start)

    def merge(self, branch: str, subject: str) -> str:
        self.git("merge", "--no-ff", "-m", subject, branch)
        return self.git("rev-parse", "HEAD").strip()

    def cherry_pick(self, sha: str) -> str:
        self.git("cherry-pick", "-x", "--allow-empty", sha)
        return self.git("rev-parse", "HEAD").strip()

    def set_origin_main(self, ref: str = "main") -> None:
        self.git("update-ref", "refs/remotes/origin/main", ref)
