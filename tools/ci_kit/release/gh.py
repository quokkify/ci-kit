from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Mapping
from typing import Any

from .errors import ReleaseError

METHODS = frozenset({"GET", "POST", "PATCH", "PUT", "DELETE"})
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
HTTP_STATUS = re.compile(r"\(HTTP (\d{3})\)")
TIMEOUT_SECONDS = 60
MAX_MESSAGE = 200
DEFAULT_TOKEN_ENV = "GH_TOKEN"


class Gh:
    def __init__(self, repository: str, *, token_env: str = DEFAULT_TOKEN_ENV) -> None:
        if not REPOSITORY.fullmatch(repository):
            raise ReleaseError(f"invalid repository {repository!r}: expected owner/name")
        self.repository = repository
        self._token_env = token_env

    def api(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        if method not in METHODS:
            raise ReleaseError(f"unsupported gh api method {method!r}")
        path = path.replace("{repository}", self.repository)
        if path.startswith("/") or "://" in path:
            raise ReleaseError(f"invalid gh api path {path!r}: use a relative API path")
        if method == "GET" and payload is not None:
            raise ReleaseError(f"gh api GET {path} cannot carry a payload")
        env = self._environment()
        argv = ["gh", "api", "--method", method, path]
        body = None
        if payload is not None:
            argv += ["--input", "-"]
            body = json.dumps(payload)
        label = f"gh api {method} {path}"
        try:
            result = subprocess.run(argv, input=body, encoding="utf-8", errors="replace", capture_output=True,
                                    timeout=TIMEOUT_SECONDS, env=env)
        except subprocess.TimeoutExpired as error:
            raise ReleaseError(f"{label} timed out after {TIMEOUT_SECONDS}s") from error
        except OSError as error:
            raise ReleaseError(f"{label} failed: cannot run gh: {error}") from error
        if result.returncode != 0:
            raise _failure(label, result.stderr, result.stdout)
        if not result.stdout.strip():
            return None
        try:
            answer = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ReleaseError(f"{label} failed: response is not JSON") from error
        if path == "graphql" and isinstance(answer, dict) and answer.get("errors"):
            raise ReleaseError(f"{label} failed: {_first_graphql_error(answer["errors"])}")
        return answer

    def _environment(self) -> dict[str, str] | None:
        if self._token_env == DEFAULT_TOKEN_ENV:
            return None
        token = os.environ.get(self._token_env)
        if not token:
            raise ReleaseError(f"{self._token_env} is not set")
        return {**os.environ, DEFAULT_TOKEN_ENV: token}


def _failure(label: str, stderr: str, stdout: str = "") -> ReleaseError:
    match = HTTP_STATUS.search(stderr)
    if match:
        status = int(match.group(1))
        detail = _http_detail(stderr, stdout)
        return ReleaseError(f"{label} failed: HTTP {status}{f': {detail}' if detail else ''}", status=status)
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    detail = lines[-1] if lines else "no error output"
    return ReleaseError(f"{label} failed: {detail[:MAX_MESSAGE]}")


def _http_detail(stderr: str, stdout: str) -> str:
    """gh's error lines and the API's `message` and `errors`, deduplicated, on one bounded line."""
    parts: list[str] = [HTTP_STATUS.sub("", line).strip().removeprefix("gh:").strip() for line in stderr.splitlines()]
    try:
        answer = json.loads(stdout)
    except ValueError:
        answer = None
    if isinstance(answer, dict):
        parts.append(str(answer.get("message") or ""))
        errors = answer.get("errors")
        for item in errors if isinstance(errors, list) else ():
            if isinstance(item, dict):
                parts.append(str(item.get("message") or " ".join(str(item[key]) for key in ("resource", "field", "code")
                                                                 if item.get(key))))
            else:
                parts.append(str(item))
    unique = dict.fromkeys(" ".join(part.split()) for part in parts)
    return "; ".join(part for part in unique if part)[:MAX_MESSAGE]


def _first_graphql_error(errors: Any) -> str:
    first = errors[0] if isinstance(errors, list) and errors else errors
    message = first.get("message") if isinstance(first, dict) else first
    return str(message)[:MAX_MESSAGE]
