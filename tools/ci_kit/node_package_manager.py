"""Preview Node CI decisions without activating tools or running project code."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .node_semver import parse_version, satisfies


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


def _project(repo: Path) -> tuple[Path, dict]:
    # Corepack replaces the selection at each manifest until it sees a truthy
    # packageManager. devEngines alone does not stop the search.
    selected = (repo / "package.json", {})
    for directory in (repo, *repo.parents):
        if re.search(r"/node_modules/(?:@[^/]*/)?[^@/][^/]*$", directory.as_posix()):
            continue
        path = directory / "package.json"
        if path.exists():
            data = _manifest(path, node=False)
            selected = path, data
            pin = data.get("packageManager")
            if pin or isinstance(pin, (dict, list)):
                break
    return selected


def _engine_constraint(manifest: dict, manager: str, path: Path) -> str | None:
    engines = manifest.get("devEngines")
    rule = engines.get("packageManager") if isinstance(engines, dict) else None
    if not isinstance(rule, dict):
        return None

    def reject(message: str) -> None:
        if rule.get("onFail", "error") == "error":
            raise DecisionError(message)

    def quote(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    name, constraint = rule.get("name"), rule.get("version")
    if not isinstance(name, str) or "@" in name:
        value = quote(name) if "name" in rule else "undefined"
        reject(f"The value of devEngines.packageManager.name {value} is not a supported string value")
        return None
    pin = manifest.get("packageManager")
    raw = pin.partition("@")[2] if isinstance(pin, str) else ""
    if constraint is not None:
        try:
            if not isinstance(constraint, str):
                raise ValueError
            matches = satisfies(parse_version(raw), constraint)
        except ValueError:
            reject(f"The value of devEngines.packageManager.version {quote(constraint)} is not a valid semver range")
            return None
    if pin:
        prefix = f'"packageManager" field is set to {quote(pin)} which does not match the '
        if not isinstance(pin, str) or not pin.startswith(name + "@"):
            reject(prefix + f'"devEngines.packageManager" field set to {quote(name)}')
        elif constraint is not None and not matches:
            reject(prefix + f'value defined in "devEngines.packageManager" for {quote(name)} of {quote(constraint)}')
        return None

    if name != manager:
        message = f'This project is configured to use {name} because {path} has a "devEngines.packageManager" field'
        if constraint and parse_version(constraint):
            raise DecisionError(message)
        reject(message)
        return None
    return constraint


def _version(repo: Path, manager: str, classic: bool, corepack: str) -> str | None:
    path = repo.resolve() / "package.json"
    if not classic:
        pin = _manifest(path, node=True).get("packageManager")
        if not isinstance(pin, str) or not pin.startswith(manager + "@"):
            raise DecisionError(f"{manager} projects must pin packageManager in package.json")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", corepack):
        raise DecisionError("corepack-version must be an exact version", 2)

    # The activated Yarn release is a fallback. The shim still reads the project.
    path, manifest = _project(repo.resolve())
    constraint = _engine_constraint(manifest, manager, path)
    if constraint:
        # Only Corepack can resolve a range against the available releases.
        return parse_version(constraint)
    source = path.relative_to(repo.resolve(), walk_up=True).as_posix()
    pin = manifest.get("packageManager", "yarn@1.22.22")
    if not isinstance(pin, str):
        raise DecisionError(f"Invalid package manager specification in {source}; expected a string")
    name, _, raw = pin.partition("@")
    if not raw:
        raise DecisionError(f'No version specified for {pin} in "packageManager" of {source}')
    version = parse_version(raw)
    if version is None:
        raise DecisionError(f"Invalid package manager specification in {source} ({pin}); expected a semver version")
    if name not in ("pnpm", "yarn", "npm"):
        raise DecisionError(f"Unsupported package manager specification ({pin})")
    if name != manager:
        raise DecisionError(f'This project is configured to use {name} because {path} has a "packageManager" field')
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
