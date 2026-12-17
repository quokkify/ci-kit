"""Preview the Node.js package-manager and install strategy from node-ci.yml.

Reads the three decision blocks of `.github/workflows/node-ci.yml` and its
copies in `actions/setup-node/action.yml` without running Corepack, a package
manager or any project script. Tool activation and cache probing stay in CI.
"""

from __future__ import annotations

import json
from pathlib import Path


def _read_package_json(repo: Path) -> dict[str, object]:
    path = repo / "package.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class DecisionError(Exception):
    """A validation or pin error mirroring the workflow's message and code."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def preview(
    repo: Path,
    package_manager: str = "auto",
    install_command: str = "",
    corepack_version: str = "0.37.0",
    cache_dependencies: bool = True,
    install_dependencies: bool | None = None,
) -> dict[str, object]:
    """Return the manager, Yarn generation and install strategy for one checkout.

    Raises :class:`DecisionError` when the workflow exits 2 on the same inputs,
    or with code 1 for a missing `packageManager` pin.
    """
    if install_dependencies is None:
        # node-ci.yml hardcodes `install-dependencies: true` and does not expose
        # the input; the setup-node action does, so the flag is validated only
        # when the caller supplies it.
        install_dependencies = True
    repo = Path(repo)
    for name, value in (
        ("cache-dependencies", cache_dependencies),
        ("install-dependencies", install_dependencies),
    ):
        if value not in (True, False):
            raise DecisionError(f"{name} must be 'true' or 'false': {_escape(str(value))}", 2)
    if str(package_manager) not in ("auto", "npm", "pnpm", "yarn"):
        raise DecisionError(f"Unsupported package-manager: {_escape(str(package_manager))}", 2)

    manager = str(package_manager)
    if str(install_command):
        # Custom installers own their tooling; retain only the runtime package cache.
        manager = "npm"

    classic = False
    if manager == "auto":
        if (repo / "pnpm-lock.yaml").is_file():
            manager = "pnpm"
        elif (repo / "yarn.lock").is_file():
            manager = "yarn"
        else:
            manager = "npm"

    if manager == "yarn" and _is_yarn_classic(repo / "yarn.lock"):
        classic = True

    pin: str | None = None
    if manager != "npm":
        if not classic:
            # The workflow parses package.json rather than matching arbitrary
            # nested keys or text; a missing or foreign pin fails the job.
            pin = _package_manager_pin(_read_package_json(repo), manager)
            if pin is None:
                raise DecisionError(f"{manager} projects must pin packageManager in package.json", 1)
        if not _is_exact_version(str(corepack_version)):
            raise DecisionError("corepack-version must be an exact version", 2)
        if classic:
            pin = "1.22.22"  # corepack prepare yarn@1.22.22 --activate

    version: str | None = pin
    if manager == "npm":
        version = None  # `npm --version` is runner state; activation stays in CI.

    strategy: str | None
    if str(install_command):
        strategy = "custom"
    elif manager == "npm":
        strategy = "npm ci" if (repo / "package-lock.json").is_file() or (repo / "npm-shrinkwrap.json").is_file() else "npm install"
    elif manager == "pnpm":
        strategy = "pnpm install --frozen-lockfile"
    else:
        strategy = "yarn install --frozen-lockfile" if classic else "yarn install --immutable"

    result: dict[str, object] = {"name": manager, "classic": classic, "version": version, "strategy": strategy}
    if cache_dependencies is True:
        # The cache path comes from running the manager (`npm config get cache`,
        # `pnpm store path`, `yarn cache dir`); cache probing stays in CI.
        result["cache-path"] = None
    return result


def _is_yarn_classic(lock: Path) -> bool:
    """Mirror `grep -q '^# yarn lockfile v1' yarn.lock`: a prefix match on
    any line, with the pattern free of the trailing newline and carriage
    return, not a whole-line comparison."""
    try:
        with lock.open("r", encoding="utf-8", errors="strict") as handle:
            for line in handle:
                if line.rstrip("\r\n").startswith("# yarn lockfile v1"):
                    return True
    except (OSError, UnicodeDecodeError):
        return False
    return False


def _is_exact_version(value: str) -> bool:
    parts = value.split(".")
    if len(parts) != 3:
        return False
    return all(part.isdigit() for part in parts)


def _package_manager_pin(manifest: dict[str, object], manager: str) -> str | None:
    value = manifest.get("packageManager")
    if not isinstance(value, str) or not value.startswith(f"{manager}@"):
        return None
    version = value[len(manager) + 1:].split("+", 1)[0]
    return version or None


def _escape(value: str) -> str:
    """Mirror the workflow's `command_text` escaping for error annotations."""
    value = value.replace("%", "%25")
    value = value.replace("\r", "%0D")
    return value.replace("\n", "%0A")
