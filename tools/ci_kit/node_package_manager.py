"""Preview Node CI decisions without activating tools or running project code."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path


class DecisionError(Exception):
    """Validation, Node or Corepack failure with the corresponding exit status."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def _escape(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _classic(lock: Path) -> bool:
    # grep matches a prefix on any LF-delimited line, regardless of encoding.
    if not lock.is_file():
        return False
    try:
        with lock.open("rb") as stream:
            return any(line.startswith(b"# yarn lockfile v1") for line in stream)
    except OSError:
        return False


def _manifest(path: Path, *, node: bool) -> dict:
    # Node's require() strips the BOM. Corepack later parses the original text.
    if not path.exists():
        if node:
            raise DecisionError(f"Cannot find module '{path}'")
        return {}

    def reject_constant(token: str):
        if not node:
            raise ValueError
        pos = text.index(token)
        start, end = max(0, pos - 10), pos + 10
        excerpt = ('...' if start else '') + '"' + text[start:end] + '"' + ('...' if end < len(text) else '')
        raise DecisionError(f"SyntaxError: {path}: Unexpected token '{token[0]}', {excerpt} is not valid JSON")

    try:
        text = path.read_bytes().decode("utf-8-sig" if node else "utf-8", errors="strict" if node else "replace")
        data = json.loads(text, parse_constant=reject_constant)
        if isinstance(data, dict):
            return data
        if not node and isinstance(data, list):
            return {}
    except (OSError, ValueError, RecursionError):
        pass
    if node:
        raise DecisionError(f"Invalid package config {path}.")
    raise DecisionError("Invalid package.json in package.json")


def _semver(raw: str) -> str | None:
    # node-semver's strict form accepts a leading v and trims the range.
    if len(raw) > 256:
        return None
    version, plus, build = raw.strip().removeprefix("v").partition("+")
    core, dash, pre = version.partition("-")
    parts = core.split(".")
    if len(parts) != 3 or any(not re.fullmatch(r"0|[1-9][0-9]*", p) or int(p) > 2**53 - 1 for p in parts):
        return None
    for marker, value in ((dash, pre), (plus, build)):
        if marker:
            for part in value.split("."):
                if not re.fullmatch(r"[a-zA-Z0-9-]+", part) or (marker == "-" and re.fullmatch(r"0[0-9]+", part)):
                    return None
    return version


def _check_registry(manager: str, version: str, pin: str) -> None:
    """Check availability and integrity only against an explicitly supplied offline catalog."""
    snapshot = os.environ.get("CI_KIT_NODE_REGISTRY_SNAPSHOT")
    if not snapshot:
        return
    try:
        catalog = json.loads(Path(snapshot).read_text(encoding="utf-8"))
        base = catalog["registry"].rstrip("/")
        releases = catalog["releases"]
        if not isinstance(releases, dict):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise DecisionError("Invalid Node registry snapshot", 2) from error
    package = "@yarnpkg/cli-dist" if manager == "yarn" and int(version.split(".")[0]) >= 2 else manager
    key = f"{package}/{version}"
    if key not in releases:
        raise DecisionError(f"Server answered with HTTP 404 when performing the request to {base}/{key}; "
                            "for troubleshooting help, see https://github.com/nodejs/corepack#troubleshooting")
    build = pin.partition("+")[2].strip().split(".")
    if len(build) >= 2:
        digests = releases[key]
        if not isinstance(digests, dict) or build[0] not in digests:
            raise DecisionError("Missing digest in Node registry snapshot", 2)
        actual = digests[build[0]]
        if build[1] != actual:
            raise DecisionError(f"Mismatch hashes. Expected {build[1]}, got {actual}")


def _version(repo: Path, manager: str, classic: bool, corepack: str) -> str:
    path = repo.resolve() / "package.json"
    if not classic:
        pin = _manifest(path, node=True).get("packageManager")
        if not isinstance(pin, str) or not pin.startswith(manager + "@"):
            raise DecisionError(f"{manager} projects must pin packageManager in package.json")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", corepack):
        raise DecisionError("corepack-version must be an exact version", 2)

    # The activated Yarn release is a fallback. The shim still reads the project.
    manifest = _manifest(path, node=False)
    pin = manifest.get("packageManager", "yarn@1.22.22")
    if not isinstance(pin, str):
        raise DecisionError("Invalid package manager specification in package.json; expected a string")
    name, _, raw = pin.partition("@")
    if not raw:
        raise DecisionError(f'No version specified for {pin} in "packageManager" of package.json')
    version = _semver(raw)
    if version is None:
        raise DecisionError(f"Invalid package manager specification in package.json ({pin}); expected a semver version")
    if name not in ("pnpm", "yarn", "npm"):
        raise DecisionError(f"Unsupported package manager specification ({pin})")
    if name != manager:
        raise DecisionError(f'This project is configured to use {name} because {path} has a "packageManager" field')
    _check_registry(manager, version, pin)
    return version


def preview(
    repo: Path,
    package_manager: str = "auto",
    install_command: str = "",
    corepack_version: str = "0.37.0",
    cache_dependencies: bool | str = True,
    install_dependencies: bool | str = True,
) -> dict[str, object]:
    for name, value in (("cache-dependencies", cache_dependencies), ("install-dependencies", install_dependencies)):
        if not isinstance(value, bool):
            raise DecisionError(f"{name} must be 'true' or 'false': {_escape(str(value))}", 2)
    if package_manager not in ("auto", "npm", "pnpm", "yarn"):
        raise DecisionError(f"Unsupported package-manager: {_escape(package_manager)}", 2)
    if not install_dependencies and not cache_dependencies:
        return dict(name=None, classic=None, version=None, strategy=None)

    manager = "npm" if install_command else package_manager
    if manager == "auto":
        if (repo / "pnpm-lock.yaml").is_file():
            manager = "pnpm"
        elif (repo / "yarn.lock").is_file():
            manager = "yarn"
        else:
            manager = "npm"
    classic = manager == "yarn" and _classic(repo / "yarn.lock")
    version = None if manager == "npm" else _version(repo, manager, classic, corepack_version)
    if not install_dependencies:
        strategy = None
    elif install_command:
        strategy = "custom"
    elif manager == "npm":
        locked = any((repo / file).is_file() for file in ("package-lock.json", "npm-shrinkwrap.json"))
        strategy = "npm ci" if locked else "npm install"
    elif manager == "pnpm":
        strategy = "pnpm install --frozen-lockfile"
    else:
        strategy = "yarn install --frozen-lockfile" if classic else "yarn install --immutable"

    result = dict(name=manager, classic=classic, version=version, strategy=strategy)
    if cache_dependencies:
        result["cache-path"] = None
    return result
