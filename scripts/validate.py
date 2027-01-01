#!/usr/bin/env python3
"""Validate toolkit policy, templates, and executable language fixtures."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import yaml

from run_test_suites import SUITE_WEIGHTS, discover_suites, shard_suites
from validate_helpers import (
    action_reference_errors,
    generated_step_errors,
    load_yaml_or_error,
    release_lock_errors,
    repository_files,
)

from validate_python_fixture import validate_python_fixture

ROOT = Path(__file__).resolve().parents[1]
ERRORS: list[str] = []
PARSER = argparse.ArgumentParser(description=__doc__)
PARSER.add_argument(
    "--static",
    action="store_true",
    help="run shared policy, template, and static checks without language fixtures",
)
PARSER.add_argument(
    "--skip-suites",
    action="store_true",
    help="skip the unit suite runner, which CI runs as sharded unit-tests jobs",
)
ARGS = PARSER.parse_args() if __name__ == "__main__" else PARSER.parse_args([])


def check(condition: bool, message: str) -> None:
    """Record a validation error when a condition is false."""
    if not condition:
        ERRORS.append(message)


def run(cmd: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    """Run a command with visible, repository-relative provenance."""
    print(
        "+",
        " ".join(cmd),
        f"(cwd={cwd.relative_to(ROOT) if cwd.is_relative_to(ROOT) else cwd})",
    )
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


RELEASE_PUSH_BRANCHES = ["main", "release/**"]
RELEASE_DISPATCH_INPUTS = {
    "bump": {"type": "choice", "options": ["auto", "patch", "minor", "major"], "default": "auto"},
    "version": {"type": "string", "default": "", "description": "Exact X.Y.Z; overrides bump"},
    "dry-run": {"type": "boolean", "default": False},
}
RELEASE_CONCURRENCY_GROUP = "release-${{ github.repository }}-${{ github.event_name }}-${{ github.ref }}"
RELEASE_JOBS = {
    "create-release-branch",
    "refresh-release-branch",
    "release-guard",
    "verify-release",
    "tag-release",
    "fleet-update",
    "back-merge",
}
RELEASE_GATE_RUN = (
    'python scripts/verify_ci_gate.py --repository "$RELEASE_REPOSITORY" --sha "$RELEASE_SHA" '
    "--release-merge --timeout 1800"
)
RELEASE_GATE_IF = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
RELEASED = "needs.tag-release.outputs.released == 'true'"
RELEASE_APP_KEY = "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"
RELEASE_APP_CLIENT = "${{ vars.RELEASE_APP_CLIENT_ID }}"
# Engine job -> the local workflow it calls, whether it takes the App credentials, and its needs.
RELEASE_ENGINE_CALLS = {
    "create-release-branch": ("release-branch", True, None),
    "refresh-release-branch": ("release-branch", True, None),
    "release-guard": ("release-guard", False, None),
    "tag-release": ("release-tag", True, "verify-release"),
    "back-merge": ("release-back-merge", True, "tag-release"),
}
RELEASE_WORKFLOW_FIXTURES = {
    "invalid-extra-trigger.yml": "must define only workflow_dispatch, push and pull_request",
    "invalid-trigger.yml": 'push trigger must be branches: [main, "release/**"]',
    "invalid-permissions.yml": "permissions must be exactly actions: read and contents: read",
    "invalid-concurrency.yml": "concurrency must use the release group",
    "invalid-job-set.yml": "jobs must be exactly",
    "invalid-gate-bypass.yml": "tag-release must depend on verify-release without an if",
    "invalid-gate-shape.yml": "release gate must verify the release merge",
    "invalid-call-shape.yml": "must call ./.github/workflows/",
    "invalid-secret-target.yml": "may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow",
    "invalid-fleet-follow-up.yml": "fleet-update job must pass the tag output as template-ref",
    "invalid-secret-inherit.yml": "must not use secrets: inherit",
}


def _gate(workflow: dict) -> dict:
    return workflow["jobs"]["verify-release"]


def _gate_continues_on_error(workflow: dict) -> None:
    _gate(workflow)["continue-on-error"] = True


def _gate_ignores_failure(workflow: dict) -> None:
    _gate(workflow)["steps"][1]["run"] += " || true"


def _gate_step_is_conditional(workflow: dict) -> None:
    _gate(workflow)["steps"][1]["if"] = "${{ false }}"


def _key_in_top_level_env(workflow: dict) -> None:
    workflow["env"] = {"K": RELEASE_APP_KEY}


def _all_secrets_in_gate_env(workflow: dict) -> None:
    _gate(workflow)["steps"][1]["env"]["ALL"] = "${{ toJSON(secrets) }}"


def _key_by_index(workflow: dict) -> None:
    _gate(workflow)["steps"][1]["env"]["K"] = "${{ secrets['RELEASE_APP_PRIVATE_KEY'] }}"


def _yaml_date_in_a_job(workflow: dict) -> None:
    workflow["jobs"]["release-guard"]["permissions"] = {"contents": datetime.date(2026, 12, 14)}


# Mutations of the real release.yml that the contract must catch, each with the fragment it must report.
RELEASE_WORKFLOW_MUTATIONS = {
    "gate with continue-on-error": (_gate_continues_on_error, "release gate must verify the release merge: it is exactly the expected job"),
    "gate run line ending in || true": (_gate_ignores_failure, "release gate must verify the release merge: it is exactly the expected job"),
    "gate step with an if": (_gate_step_is_conditional, "release gate must verify the release merge: it is exactly the expected job"),
    "App key in a top-level env": (_key_in_top_level_env, "may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow"),
    "toJSON(secrets) in the gate env": (_all_secrets_in_gate_env, "may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow"),
    "App key read by index": (_key_by_index, "may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow"),
    "unquoted YAML date in a job": (_yaml_date_in_a_job, "must call ./.github/workflows/"),
}


RELEASE_SECRET_SPELLINGS = re.compile(r"RELEASE_APP_PRIVATE_KEY|toJSON\(\s*secrets\s*\)|secrets\s*\[", re.IGNORECASE)


def _mentions_release_secret(node: object) -> bool:
    """Whether any key or scalar names the App key or reads the whole secrets context."""
    if isinstance(node, dict):
        return any(_mentions_release_secret(key) or _mentions_release_secret(value) for key, value in node.items())
    if isinstance(node, list):
        return any(_mentions_release_secret(item) for item in node)
    return bool(RELEASE_SECRET_SPELLINGS.search(str(node)))


def release_fleet_follow_up_errors(job: object, rel: Path) -> list[str]:
    """Validate the job that propagates a fresh tag to the Copier fleet.

    The tag is created inside the release run, so the fleet update is chained in it and
    stays gated on an actual release; otherwise every push to main would run the
    write-capable fleet updater.
    """
    if not isinstance(job, dict):
        return [f"{rel}: fleet-update job must be a mapping"]
    errors: list[str] = []

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"{rel}: fleet-update job {message}")

    require(
        job.get("uses") == "./.github/workflows/copier-fleet-auto-update.yml",
        "must use ./.github/workflows/copier-fleet-auto-update.yml",
    )
    require("steps" not in job and "runs-on" not in job, "must not define steps or runs-on")
    require(job.get("needs") == ["tag-release"], "must depend only on tag-release")
    require(job.get("if") == RELEASED, "must only run when tag-release created a release")
    require(job.get("permissions") == {"contents": "read"}, "must be limited to contents: read")
    require(
        job.get("with") == {"template-ref": "${{ needs.tag-release.outputs.tag }}"},
        "must pass the tag output as template-ref",
    )
    require(
        job.get("secrets") == {"FLEET_UPDATE_TOKEN": "${{ secrets.FLEET_UPDATE_TOKEN }}"},
        "must pass only FLEET_UPDATE_TOKEN, never secrets: inherit",
    )
    return errors


def release_gate_errors(gate: object, rel: Path) -> list[str]:
    """Validate the job that waits for CI on the release merge."""
    if not isinstance(gate, dict):
        return [f"{rel}: release gate must verify the release merge: verify-release must be a mapping"]
    steps = gate.get("steps")
    steps = [step for step in steps if isinstance(step, dict)] if isinstance(steps, list) else []

    def env(step: dict) -> dict:
        value = step.get("env")
        return value if isinstance(value, dict) else {}

    def with_(step: dict) -> dict:
        value = step.get("with")
        return value if isinstance(value, dict) else {}

    checks = {
        "runs only for a push to main": gate.get("if") == RELEASE_GATE_IF,
        "is read-only": gate.get("permissions") == {"actions": "read", "contents": "read", "pull-requests": "read"},
        "is bounded to 35 minutes": gate.get("timeout-minutes") == 35,
        "checks out github.sha": any(
            str(step.get("uses", "")).startswith("actions/checkout@")
            and with_(step).get("ref") == "${{ github.sha }}"
            and with_(step).get("persist-credentials") is False
            for step in steps
        ),
        "runs verify_ci_gate.py --release-merge for github.sha": any(
            "scripts/verify_ci_gate.py" in str(step.get("run", ""))
            and "--release-merge" in str(step.get("run", ""))
            and env(step).get("RELEASE_SHA") == "${{ github.sha }}"
            for step in steps
        ),
    }
    checkout = steps[0].get("uses") if steps else None
    checks["is exactly the expected job"] = isinstance(checkout, str) and gate == {
        "name": "Verify CI for the release merge",
        "if": RELEASE_GATE_IF,
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 35,
        "permissions": {"actions": "read", "contents": "read", "pull-requests": "read"},
        "steps": [
            {"uses": checkout, "with": {"ref": "${{ github.sha }}", "persist-credentials": False}},
            {
                "name": "Wait for validation and CodeQL on the release merge",
                "env": {
                    "GH_TOKEN": "${{ github.token }}",
                    "RELEASE_REPOSITORY": "${{ github.repository }}",
                    "RELEASE_SHA": "${{ github.sha }}",
                },
                "run": RELEASE_GATE_RUN,
            },
        ],
    }
    return [f"{rel}: release gate must verify the release merge: it {what}" for what, ok in checks.items() if not ok]


def release_workflow_errors(path: Path) -> list[str]:
    """Validate ci-kit's own branch-flow release workflow contract."""
    errors: list[str] = []
    rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"{rel}: {message}")

    try:
        workflow = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{rel}: YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{rel}: workflow root must be a mapping"]

    require(
        {"on" if key is True else key for key in workflow} == {"name", "on", "permissions", "concurrency", "jobs"},
        "must have exactly the top-level keys name, on, permissions, concurrency and jobs",
    )
    triggers = workflow.get("on", workflow.get(True))
    require(
        isinstance(triggers, dict) and set(triggers) == {"workflow_dispatch", "push", "pull_request"},
        "must define only workflow_dispatch, push and pull_request",
    )
    if isinstance(triggers, dict):
        require(
            triggers.get("push") == {"branches": RELEASE_PUSH_BRANCHES},
            'push trigger must be branches: [main, "release/**"]',
        )
        require(
            triggers.get("pull_request") == {"branches": ["main"]},
            "pull_request trigger must be branches: [main]",
        )
        dispatch = triggers.get("workflow_dispatch")
        require(
            isinstance(dispatch, dict) and dispatch.get("inputs") == RELEASE_DISPATCH_INPUTS,
            "workflow_dispatch must take the bump, version and dry-run inputs of the release template",
        )

    require(
        workflow.get("permissions") == {"actions": "read", "contents": "read"},
        "permissions must be exactly actions: read and contents: read",
    )
    require(
        workflow.get("concurrency") == {"group": RELEASE_CONCURRENCY_GROUP, "cancel-in-progress": False},
        "concurrency must use the release group and must not cancel in-progress runs",
    )

    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        errors.append(f"{rel}: jobs must be exactly {sorted(RELEASE_JOBS)}: jobs block must be a mapping")
        return errors
    require(set(jobs) == RELEASE_JOBS, f"jobs must be exactly {sorted(RELEASE_JOBS)}")

    for name, job in jobs.items():
        if isinstance(job, dict) and str(job.get("secrets")).strip() == "inherit":
            errors.append(f"{rel}: job {name} must not use secrets: inherit")

    for name, (contract, takes_app, needs) in RELEASE_ENGINE_CALLS.items():
        job = jobs.get(name)
        uses = f"./.github/workflows/{contract}.yml"
        if not isinstance(job, dict):
            require(name not in jobs, f"job {name} must call {uses}: it must be a mapping")
            continue
        client = (job.get("with") or {}).get("client-id") if isinstance(job.get("with"), dict) else None
        secrets = job.get("secrets")
        shape = (
            job.get("uses") == uses
            and "steps" not in job
            and "runs-on" not in job
            and job.get("permissions") == {"contents": "read"}
        )
        if takes_app:
            shape = shape and client == RELEASE_APP_CLIENT and secrets == {"RELEASE_APP_PRIVATE_KEY": RELEASE_APP_KEY}
        else:
            shape = shape and secrets is None and client is None
        require(
            shape,
            f"job {name} must call {uses} without steps or runs-on, with contents: read"
            + (" and the release App client id and key" if takes_app else ""),
        )
        if name == "back-merge":
            require(job.get("needs") == "tag-release", "back-merge must depend only on tag-release")
            require(job.get("if") == RELEASED, "back-merge must only run when tag-release created a release")
    tag = jobs.get("tag-release")
    if isinstance(tag, dict):
        require(
            tag.get("needs") == "verify-release" and "if" not in tag,
            "tag-release must depend on verify-release without an if",
        )
    else:
        require(False, "tag-release must depend on verify-release without an if: tag-release must be a mapping")

    errors.extend(release_gate_errors(jobs.get("verify-release"), rel))
    errors.extend(release_fleet_follow_up_errors(jobs.get("fleet-update"), rel))

    local_token_calls = {f"./.github/workflows/{contract}.yml" for contract in RELEASE_FLOW_TOKEN_PERMISSIONS}
    exposed = {
        name: (
            {key: value for key, value in job.items() if key != "secrets"}
            if isinstance(job, dict)
            and job.get("uses") in local_token_calls
            and job.get("secrets") == {"RELEASE_APP_PRIVATE_KEY": RELEASE_APP_KEY}
            else job
        )
        for name, job in jobs.items()
    }
    for name, job in exposed.items():
        require(
            not _mentions_release_secret(job),
            f"job {name} may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow, as its only secret",
        )
    outside_jobs = {key: value for key, value in workflow.items() if key != "jobs"}
    require(
        not _mentions_release_secret(outside_jobs),
        "workflow may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow, never outside a job's secrets",
    )
    return errors


def _version_tuple(value: str) -> tuple[int, int, int] | None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        return None
    major, minor, patch = (int(part) for part in value.split("."))
    return (major, minor, patch)


FLEET_LOCKS = {
    "requirements/fleet-build.lock": "requirements/fleet-build.in",
    "requirements/fleet.lock": "requirements/fleet.in",
}
RELEASE_LOCKS = {"requirements/release.lock": "requirements/release.in"}
FLEET_INSTALL_RUN = (
    "set -euo pipefail\n"
    "python -m pip install --require-hashes --no-deps --only-binary=:all: -r requirements/fleet-build.lock\n"
    "python -m pip install --require-hashes --no-deps --no-build-isolation -r requirements/fleet.lock\n"
)


def locked_file_errors(locks: dict[str, str], python_version: str) -> list[str]:
    """Require each lock to be fully hashed and regenerable by Renovate's pip-compile manager."""
    errors: list[str] = []
    for lock, source in locks.items():
        try:
            # Bytes, so that a lone carriage return stays on its line as pip reads it.
            text = (ROOT / lock).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{lock}: cannot read the lock: {exc}")
            continue
        # On the first two lines, so that pip reads no `coding` comment and decodes the lock as written.
        header = re.match(r"# This file was autogenerated by uv via the following command:\n#    (uv pip compile .*)\n", text)
        expected = (
            "uv pip compile --universal --generate-hashes "
            f"--python-version={python_version} --output-file={lock} {source}"
        )
        if not header or header.group(1) != expected:
            errors.append(
                f"{lock}: the uv header must be the first two lines and record exactly `{expected}` "
                "so Renovate can regenerate it; "
                "after a Python bump, rerun that command"
            )
        requirement: str | None = None
        hashed: set[str] = set()
        names: list[str] = []
        for line in text.splitlines():
            if not line or line.lstrip().startswith("#"):
                continue
            if not line.startswith(" "):
                requirement = line.split(" ", 1)[0]
                names.append(requirement)
                if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*==[^=\s]+", requirement):
                    errors.append(f"{lock}: {requirement!r} is not an exact name==version pin")
            elif requirement and line.strip().startswith("--hash=sha256:"):
                hashed.add(requirement)
        if not names:
            errors.append(f"{lock}: lock has no requirements")
        for name in names:
            if name not in hashed:
                errors.append(f"{lock}: {name} has no --hash")
    return errors


def copier_fleet_workflow_errors(path: Path, job_name: str = "audit") -> list[str]:
    """Validate a Copier fleet workflow and its pin."""

    errors: list[str] = []
    rel = path.relative_to(ROOT)

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"{rel}: {message}")

    try:
        workflow = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{rel}: YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{rel}: workflow root must be a mapping"]

    jobs = workflow.get("jobs")
    require(isinstance(jobs, dict), "jobs block must be a mapping")
    if not isinstance(jobs, dict):
        return errors

    audit = jobs.get(job_name)
    require(isinstance(audit, dict), f"{job_name} job must be present")
    if not isinstance(audit, dict):
        return errors

    steps = audit.get("steps")
    require(isinstance(steps, list), f"{job_name} job must define steps")
    if not isinstance(steps, list):
        return errors

    setup_step = next(
        (
            step
            for step in steps
            if isinstance(step, dict)
            and step.get("name") == "Set up Python"
            and step.get("uses") == "./actions/setup-python"
        ),
        None,
    )
    require(setup_step is not None, "missing Set up Python step")
    if not isinstance(setup_step, dict):
        return errors

    with_block = setup_step.get("with")
    require(isinstance(with_block, dict), "setup step must define with:")
    if not isinstance(with_block, dict):
        return errors

    require(
        with_block.get("install-dependencies") == "false"
        and with_block.get("cache-dependencies") == "false"
        and "install-command" not in with_block,
        "setup step must set install-dependencies and cache-dependencies to \"false\": "
        "the wrapper's bootstrap installs pip without a hash",
    )
    install_step = next(
        (
            step
            for step in steps
            if isinstance(step, dict) and step.get("name") == "Install hash-locked fleet requirements"
        ),
        None,
    )
    require(
        isinstance(install_step, dict)
        and install_step.get("run") == FLEET_INSTALL_RUN
        and steps.index(setup_step) < steps.index(install_step),
        "an `Install hash-locked fleet requirements` step after setup must run exactly "
        f"{FLEET_INSTALL_RUN!r}; the following steps hold FLEET_UPDATE_TOKEN",
    )
    errors.extend(locked_file_errors(FLEET_LOCKS, str(with_block.get("python-version", ""))))

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    fleet_in = (ROOT / "requirements/fleet.in").read_text().split()
    require(
        sorted(fleet_in) == sorted(project["project"]["dependencies"]),
        "requirements/fleet.in must pin exactly the ci_kit runtime dependencies from pyproject.toml; "
        "the fleet imports ci_kit",
    )
    match = re.search(r"(?:^|\s)copier==(\d+\.\d+\.\d+)(?:\s|$)", " ".join(fleet_in))
    require(bool(match), "requirements/fleet.in must pin copier==X.Y.Z")
    if not match:
        return errors

    pin = match.group(1)
    pin_tuple = _version_tuple(pin)
    require(pin_tuple is not None, "Copier pin must be an exact semantic version")
    copier_config = load_yaml_or_error(ROOT / "copier.yml", ERRORS, "copier.yml")
    min_version = copier_config.get("_min_copier_version") if isinstance(copier_config, dict) else None
    min_tuple = _version_tuple(min_version) if isinstance(min_version, str) else None
    require(min_tuple is not None, "copier.yml:_min_copier_version must be an exact semantic version")
    if pin_tuple is not None and min_tuple is not None:
        require(
            pin_tuple >= min_tuple,
            "Copier fleet audit pin is lower than copier.yml:_min_copier_version",
        )

    return errors


def copier_fleet_auto_update_workflow_errors(path: Path) -> list[str]:
    """Guard the invariants that keep the public update front away from private repositories.

    The security argument for storing a write-capable token in this public repository rests on
    three properties of this file. Deleting any of them leaves every test and every other check
    green while the token starts running unbounded, so assert them here.
    """

    errors = copier_fleet_workflow_errors(path, job_name="update")
    rel = path.relative_to(ROOT)

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"{rel}: {message}")

    workflow = load_yaml_or_error(path, errors, str(rel))
    if not isinstance(workflow, dict):
        return errors

    permissions = workflow.get("permissions")
    require(
        permissions == {"contents": "read"},
        f"top-level permissions must be exactly contents: read, found {permissions!r}",
    )
    triggers = workflow.get("on", workflow.get(True))
    call = triggers.get("workflow_call") if isinstance(triggers, dict) else None
    call_secrets = call.get("secrets") if isinstance(call, dict) else None
    require(
        isinstance(call_secrets, dict)
        and set(call_secrets) == {"FLEET_UPDATE_TOKEN"}
        and isinstance(call_secrets["FLEET_UPDATE_TOKEN"], dict)
        and call_secrets["FLEET_UPDATE_TOKEN"].get("required") is False,
        "workflow_call must declare only the optional FLEET_UPDATE_TOKEN secret, so callers never inherit all secrets",
    )
    require(
        workflow.get("concurrency")
        == {
            "group": "copier-fleet-auto-update-${{ inputs.repository || 'fleet' }}",
            "cancel-in-progress": False,
        },
        "concurrency must isolate targeted repositories while serializing full-fleet runs",
    )

    jobs = workflow.get("jobs")
    update = jobs.get("update") if isinstance(jobs, dict) else None
    if not isinstance(update, dict):
        return errors

    require(
        "github.repository == 'quokkify/ci-kit'" in str(update.get("if", "")),
        "update job must be guarded against forks",
    )

    steps = update.get("steps")
    update_step = next(
        (
            step
            for step in steps
            if isinstance(step, dict) and step.get("name") == "Update Copier fleet"
        ),
        None,
    ) if isinstance(steps, list) else None
    require(isinstance(update_step, dict), "missing Update Copier fleet step")
    if not isinstance(update_step, dict):
        return errors

    script = str(update_step.get("run", ""))
    require("--public-only" in script, "update step must pass --public-only")
    require("--write" in script, "update step must be able to run in write mode")
    require("python scripts/rollout_copier_fleet.py" in script, "write front must use the pilot rollout coordinator")

    env = update_step.get("env")
    require(isinstance(env, dict), "update step must define env:")
    if not isinstance(env, dict):
        return errors

    write_token = str(env.get("GH_TOKEN", ""))
    require(
        "secrets." in write_token and "github.token" not in write_token,
        "GH_TOKEN must come from a secret with no github.token fallback",
    )

    return errors


def is_semver(value: object) -> bool:
    """Return whether value is SemVer 2.0.0, using only linear-time parsing."""
    if not isinstance(value, str) or not value:
        return False

    version_and_prerelease, separator, build = value.partition("+")
    if separator and (
        not build
        or "+" in build
        or any(
            not identifier
            or any(character not in ALPHANUMERIC_HYPHEN for character in identifier)
            for identifier in build.split(".")
        )
    ):
        return False

    core, separator, prerelease = version_and_prerelease.partition("-")
    if separator:
        if not prerelease:
            return False
        for identifier in prerelease.split("."):
            if not identifier or any(
                character not in ALPHANUMERIC_HYPHEN for character in identifier
            ):
                return False
            if is_ascii_digits(identifier) and len(identifier) > 1 and identifier[0] == "0":
                return False

    core_parts = core.split(".")
    return len(core_parts) == 3 and all(
        is_ascii_digits(part) and (part == "0" or part[0] != "0")
        for part in core_parts
    )


ALPHANUMERIC_HYPHEN = frozenset(
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-"
)


def is_ascii_digits(value: str) -> bool:
    return bool(value) and all("0" <= character <= "9" for character in value)


# The test scripts that turbo runs in the job lint. A missing script or another glob would still exit 0.
TYPESCRIPT_TEST_SCRIPTS = dict.fromkeys(
    ("packages/cli/package.json", "packages/core/package.json", "plugins/builtin/decisions/package.json"),
    "node --test test/*.test.mjs",
)


def typescript_test_script_errors(manifests: dict[str, object]) -> list[str]:
    errors: list[str] = []
    for name, script in TYPESCRIPT_TEST_SCRIPTS.items():
        manifest = manifests.get(name)
        scripts = manifest.get("scripts") if isinstance(manifest, dict) else None
        if not isinstance(scripts, dict) or scripts.get("test") != script:
            errors.append(f"{name}: the test script must be exactly {script!r}")
    return errors


def validate_toolkit_workflow_errors(
    path: Path, workflow_override: object | None = None
) -> list[str]:
    """Validate the runner-selection DAG and isolated repository micro-jobs."""
    errors: list[str] = []
    rel = path.relative_to(ROOT)

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"{rel}: {message}")

    if workflow_override is None:
        try:
            workflow = yaml.safe_load(path.read_text())
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            return [f"{rel}: YAML parse failed: {exc}"]
    else:
        workflow = workflow_override
    if not isinstance(workflow, dict):
        return [f"{rel}: workflow root must be a mapping"]
    jobs = workflow.get("jobs")
    require(isinstance(jobs, dict), "jobs block must be a mapping")
    if not isinstance(jobs, dict):
        return errors
    require(
        set(jobs)
        == {
            "detect-runner",
            "lint",
            "unit-tests",
            "gitleaks",
            "python",
            "node",
            "java",
            "modules",
            "validation-complete",
        },
        "must define detect-runner, lint, unit-tests, gitleaks, language, and aggregate jobs",
    )
    unit_job = jobs.get("unit-tests")
    unit_strategy = unit_job.get("strategy") if isinstance(unit_job, dict) else None
    unit_matrix = unit_strategy.get("matrix") if isinstance(unit_strategy, dict) else None
    unit_shards = unit_matrix.get("shard") if isinstance(unit_matrix, dict) else None
    shard_count = len(unit_shards) if isinstance(unit_shards, list) else 0
    selector = jobs.get("detect-runner")
    require(isinstance(selector, dict), "detect-runner job must be a mapping")
    if isinstance(selector, dict):
        require(
            selector.get("uses") == "./.github/workflows/reusable-detect-runner.yml",
            "detect-runner must call the local reusable selector",
        )
        require(
            selector.get("secrets")
            == {"RUNNER_DISCOVERY_TOKEN": "${{ secrets.RUNNER_DISCOVERY_TOKEN }}"},
            "detect-runner must receive only the runner discovery token",
        )
        selector_inputs = selector.get("with", {})
        require(
            isinstance(selector_inputs, dict)
            and set(selector_inputs)
            == {"strategy", "same_repo", "trusted_author", "is_renovate_bot"},
            "detect-runner must pass the complete trust context",
        )
    typescript_tests = {
        "env": {"TURBO_TELEMETRY_DISABLED": "1"},
        "run": 'export PATH="$RUNNER_TEMP/tools/node_modules/.bin:$PATH"\npnpm exec turbo run test --filter=\'!@quokkify/ci-plugin-junit\'\n',
    }
    expected = {
        "lint": {
            "setups": {"actions/setup-python", "actions/setup-node"},
            "command": "python scripts/validate.py --static --skip-suites",
            "needs": {"detect-runner"},
        },
        "unit-tests": {
            "setups": {"actions/setup-python", "actions/setup-node"},
            "command": f"python scripts/run_test_suites.py --shard ${{{{ matrix.shard }}}}/{shard_count}",
            "needs": {"detect-runner"},
        },
        "gitleaks": {
            "setups": set(),
            "command": None,
            "needs": {"detect-runner"},
        },
        "python": {
            "setups": {"actions/setup-python"},
            "command": "python scripts/validate_python_fixture.py",
            "needs": {"detect-runner", "lint"},
        },
        "node": {
            "setups": {"actions/setup-node"},
            "command": "node scripts/validate_node_fixture.mjs",
            "needs": {"detect-runner", "lint"},
        },
        "java": {
            "setups": {"actions/setup-java", "actions/setup-python"},
            "command": "bash scripts/validate_java_fixture.sh",
            "needs": {"detect-runner", "lint"},
        },
        "modules": {
            "setups": {"actions/setup-python"},
            "command": "python scripts/validate_modules_fixture.py",
            "needs": {"detect-runner", "lint"},
        },
    }
    for name, contract in expected.items():
        job = jobs.get(name)
        if not isinstance(job, dict):
            require(False, f"{name} job must be a mapping")
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            require(False, f"{name} job must define steps")
            continue
        needs = job.get("needs")
        needs_set = (
            {needs}
            if isinstance(needs, str)
            else set(needs)
            if isinstance(needs, list)
            else set()
        )
        require(needs_set == contract["needs"], f"{name} job has incorrect dependencies")
        require(
            job.get("runs-on") == "${{ fromJson(needs.detect-runner.outputs.runs_on) }}",
            f"{name} job must use the detected runner",
        )
        require(
            "github.event_name != 'pull_request_target'" in str(job.get("if", "")),
            f"{name} must reject pull_request_target",
        )
        require("secrets" not in job, f"{name} job must not inherit secrets")
        setup_actions: set[str] = set()
        commands: list[str] = []
        checkout_found = False
        for step in steps:
            if not isinstance(step, dict):
                continue
            use = step.get("uses")
            if isinstance(use, str):
                action = use.rpartition("@")[0]
                if action == "actions/checkout":
                    checkout_found = True
                    action_inputs = step.get("with")
                    require(
                        isinstance(action_inputs, dict)
                        and action_inputs.get("persist-credentials") is False,
                        f"{name} checkout must set persist-credentials: false",
                    )
                if action.startswith("actions/setup-"):
                    setup_actions.add(action)
            command = step.get("run")
            if isinstance(command, str):
                commands.append(command)
        require(checkout_found, f"{name} job must check out the repository")
        require(
            setup_actions == contract["setups"],
            f"{name} job has unexpected toolchain setup actions: {sorted(setup_actions)}",
        )
        if contract["command"] is not None:
            require(
                contract["command"] in commands,
                f"{name} job must run only its focused validation entrypoint",
            )
        if name != "unit-tests":
            require(
                not any("scripts/run_test_suites.py" in command for command in commands),
                f"{name} job must not run unit suites outside the unit-tests matrix",
            )
        if name == "unit-tests":
            require(
                isinstance(unit_strategy, dict) and unit_strategy.get("fail-fast") is False,
                "unit-tests matrix must set fail-fast: false",
            )
            require(
                isinstance(unit_matrix, dict) and set(unit_matrix) == {"shard"},
                "unit-tests matrix must define only the shard axis",
            )
            require(
                isinstance(unit_shards, list)
                and all(type(value) is int for value in unit_shards)
                and unit_shards == list(range(1, shard_count + 1))
                and shard_count >= 1,
                "unit-tests matrix shard must list 1..N",
            )
            require(
                "continue-on-error" not in job
                and not any(isinstance(step, dict) and "continue-on-error" in step for step in steps),
                "unit-tests job and steps must not set continue-on-error",
            )
            require(
                not any(
                    isinstance(step, dict)
                    and "if" in step
                    and "scripts/run_test_suites.py" in str(step.get("run", ""))
                    for step in steps
                ),
                "unit-tests suite step must not be conditional",
            )
            require(
                isinstance(job.get("timeout-minutes"), int),
                "unit-tests job must set a timeout",
            )
            try:
                suites = discover_suites(ROOT)
                shards = shard_suites(suites, shard_count)
            except ValueError as exc:
                require(False, f"unit-tests shards cannot partition the suites: {exc}")
            else:
                flattened = [suite for shard in shards for suite in shard]
                require(
                    all(shards)
                    and len(flattened) == len(set(flattened))
                    and set(flattened) == set(suites),
                    "unit-tests shards must be non-empty, disjoint, and cover every suite",
                )
                stale = sorted(set(SUITE_WEIGHTS) - {suite.name for suite in suites})
                require(
                    not stale,
                    f"SUITE_WEIGHTS lists suites that do not exist: {', '.join(stale)}",
                )
        if name == "lint":
            require(
                sum(
                    isinstance(step, dict)
                    and {key: value for key, value in step.items() if key != "name"} == typescript_tests
                    for step in steps
                )
                == 1,
                "lint job must run the TypeScript tests in one unconditional step",
            )
            require(
                "continue-on-error" not in job
                and not any(isinstance(step, dict) and "continue-on-error" in step for step in steps),
                "lint job and steps must not set continue-on-error",
            )
            require(
                "env" not in workflow and "env" not in job,
                "neither the workflow nor the lint job may set env: it would reach the TypeScript tests",
            )
        if name == "java":
            java_steps = [
                step
                for step in steps
                if isinstance(step, dict)
                and step.get("run") == "bash scripts/validate_java_fixture.sh"
            ]
            require(
                len(java_steps) == 1
                and java_steps[0].get("env") == {"REQUIRE_MAVEN": "1", "REQUIRE_GRADLE": "1"},
                "java CI validation must require Maven and Gradle",
            )
        other_commands = {
            value["command"]
            for key, value in expected.items()
            if key != name and value["command"] is not None
        }
        require(
            not other_commands.intersection(commands),
            f"{name} job invokes another job's validation entrypoint",
        )
    gitleaks = jobs.get("gitleaks")
    if isinstance(gitleaks, dict):
        steps = gitleaks.get("steps", [])
        checkout_steps = [
            step
            for step in steps
            if isinstance(step, dict)
            and str(step.get("uses", "")).startswith("actions/checkout@")
        ]
        require(len(checkout_steps) == 1, "gitleaks must define exactly one checkout step")
        if checkout_steps:
            checkout_inputs = checkout_steps[0].get("with", {})
            require(
                isinstance(checkout_inputs, dict) and checkout_inputs.get("fetch-depth") == 0,
                "gitleaks checkout must fetch full history",
            )
        install_steps = [
            step
            for step in steps
            if isinstance(step, dict) and step.get("name") == "Install checksum-verified Gitleaks"
        ]
        require(len(install_steps) == 1, "gitleaks must define one checksum-verified install")
        if install_steps:
            install = install_steps[0]
            install_env = install.get("env", {})
            version = install_env.get("GITLEAKS_VERSION") if isinstance(install_env, dict) else None
            checksum = install_env.get("GITLEAKS_SHA256") if isinstance(install_env, dict) else None
            require(
                is_semver(version),
                "gitleaks release version must be pinned to exact SemVer",
            )
            require(
                isinstance(checksum, str) and re.fullmatch(r"[0-9a-f]{64}", checksum) is not None,
                "gitleaks release archive must use a pinned SHA-256 checksum",
            )
            install_script = str(install.get("run", ""))
            for marker in (
                "gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/${archive}",
                'printf \'%s  %s\\n\' "$GITLEAKS_SHA256" "$archive" | sha256sum -c -',
                'install -m 0755 gitleaks "$HOME/.local/bin/gitleaks"',
                'echo "$HOME/.local/bin" >> "$GITHUB_PATH"',
            ):
                require(marker in install_script, f"gitleaks install is missing marker: {marker}")
        scan_steps = [
            step
            for step in steps
            if isinstance(step, dict) and step.get("name") in {"Scan Git history and current tree", "gitleaks"}
        ]
        require(len(scan_steps) == 1, "gitleaks must define one history and tree scan")
        if scan_steps:
            scan_script = str(scan_steps[0].get("run", ""))
            for command in (
                "gitleaks git --redact --no-banner .",
                "gitleaks dir --redact --no-banner .",
            ):
                require(command in scan_script, f"gitleaks scan must run redacted command: {command}")
            require("--report-path" not in scan_script, "gitleaks must not persist a findings report")
        require(
            not any(
                isinstance(step, dict)
                and str(step.get("uses", "")).startswith("actions/upload-artifact@")
                for step in steps
            ),
            "gitleaks must not upload potentially secret-bearing artifacts",
        )
    aggregate = jobs.get("validation-complete")
    require(
        isinstance(aggregate, dict),
        "validation-complete aggregate must be a mapping",
    )
    if isinstance(aggregate, dict):
        needs = aggregate.get("needs")
        require(
            isinstance(needs, list)
            and set(needs)
            == {"detect-runner", "lint", "unit-tests", "gitleaks", "python", "node", "java", "modules"},
            "validate aggregate must depend on every required stage",
        )
        require(
            aggregate.get("if")
            == "${{ always() && github.event_name != 'pull_request_target' }}",
            "validate aggregate must always evaluate and reject pull_request_target",
        )
        require(
            aggregate.get("runs-on") == "ubuntu-latest",
            "validate aggregate must use a fixed fallback runner",
        )
        aggregate_text = json.dumps(aggregate)
        for stage in ("detect-runner", "lint", "unit-tests", "gitleaks", "python", "node", "java", "modules"):
            require(
                f"needs.{stage}.result" in aggregate_text,
                f"validate aggregate must fail closed on {stage}",
            )
        require("exit 1" in aggregate_text, "validate aggregate must fail with a non-zero status")
    return errors


def runner_selection_allows_self_hosted(
    strategy: str,
    *,
    same_repo: bool = False,
    trusted_author: bool = False,
    is_renovate_bot: bool = False,
) -> bool:
    """Model the reusable selector's trust gate for negative policy probes."""
    if strategy == "push_any":
        return True
    if strategy == "pr_trusted":
        return same_repo and (trusted_author or is_renovate_bot)
    return False


def validation_aggregate_succeeds(results: dict[str, str]) -> bool:
    """Model the aggregate job's requirement that every stage succeeds."""
    required = {"detect-runner", "lint", "unit-tests", "gitleaks", "python", "node", "java", "modules"}
    return set(results) == required and all(result == "success" for result in results.values())


def validate_toolkit_workflow_negative_probes(path: Path) -> list[str]:
    """Prove the workflow contract rejects Gitleaks bypass mutations."""
    try:
        workflow = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{path.relative_to(ROOT)}: negative probe YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{path.relative_to(ROOT)}: negative probes require a mapping"]
    errors: list[str] = []

    def clone() -> dict:
        return json.loads(json.dumps(workflow))

    def step_by_name(mutated: dict, job_name: str, step_name: str) -> dict:
        jobs = mutated.get("jobs")
        job = jobs.get(job_name) if isinstance(jobs, dict) else None
        steps = job.get("steps") if isinstance(job, dict) else None
        if isinstance(steps, list):
            for step in steps:
                if isinstance(step, dict) and step.get("name") == step_name:
                    return step
        return {}

    def require_rejection(mutated: object, marker: str, label: str) -> None:
        probe_errors = validate_toolkit_workflow_errors(path, mutated)
        if not any(marker in error for error in probe_errors):
            errors.append(f"{path.relative_to(ROOT)}: negative probe accepted {label}")

    mutated = clone()
    del mutated["jobs"]["gitleaks"]
    require_rejection(mutated, "must define detect-runner, lint, unit-tests", "missing gitleaks job")

    mutated = clone()
    del mutated["jobs"]["unit-tests"]
    require_rejection(mutated, "must define detect-runner, lint, unit-tests", "missing unit-tests job")

    mutated = clone()
    mutated["jobs"]["unit-tests"]["strategy"]["matrix"]["shard"] = [1, 2, 3]
    require_rejection(mutated, "unit-tests job must run only its focused", "shard matrix and command mismatch")

    mutated = clone()
    mutated["jobs"]["unit-tests"]["strategy"]["matrix"]["exclude"] = [{"shard": 4}]
    require_rejection(mutated, "must define only the shard axis", "matrix exclude")

    mutated = clone()
    mutated["jobs"]["unit-tests"]["continue-on-error"] = True
    require_rejection(mutated, "must not set continue-on-error", "unit-tests continue-on-error")

    mutated = clone()
    for step in mutated["jobs"]["unit-tests"]["steps"]:
        if "scripts/run_test_suites.py" in str(step.get("run", "")):
            step["if"] = False
    require_rejection(mutated, "suite step must not be conditional", "conditional suite step")

    mutated = clone()
    lint_step = step_by_name(mutated, "lint", "Validate toolkit policies and templates")
    lint_step["run"] = "python scripts/validate.py --static"
    require_rejection(mutated, "lint job must run only its focused", "lint running unit suites")

    for label, change in (
        ("removed TypeScript tests", {"run": "true"}),
        ("TypeScript tests of one package", {"run": "pnpm exec turbo run test --filter=@quokkify/ci-kit\n"}),
        ("conditional TypeScript tests", {"if": False}),
        ("TypeScript tests in another environment", {"env": {"NODE_OPTIONS": "--test-only"}}),
    ):
        mutated = clone()
        step_by_name(mutated, "lint", "Test the TypeScript packages").update(change)
        require_rejection(mutated, "must run the TypeScript tests", label)

    mutated = clone()
    step_by_name(mutated, "lint", "Test the TypeScript packages")["continue-on-error"] = True
    require_rejection(mutated, "lint job and steps must not set continue-on-error", "optional TypeScript tests")

    for label, target in (("lint job env", ("jobs", "lint")), ("workflow env", ())):
        mutated = clone()
        owner = mutated
        for key in target:
            owner = owner[key]
        owner["env"] = {"NODE_OPTIONS": "--test-only"}
        require_rejection(mutated, "may set env", label)

    mutated = clone()
    mutated["jobs"]["lint"]["continue-on-error"] = True
    require_rejection(mutated, "lint job and steps must not set continue-on-error", "lint continue-on-error")

    mutated = clone()
    mutated["jobs"]["gitleaks"]["needs"] = []
    require_rejection(mutated, "gitleaks job has incorrect dependencies", "detector bypass")

    mutated = clone()
    mutated["jobs"]["gitleaks"]["runs-on"] = "ubuntu-latest"
    require_rejection(mutated, "gitleaks job must use the detected runner", "runner wiring bypass")

    mutated = clone()
    checkout = step_by_name(mutated, "gitleaks", "Check out full repository history")
    checkout.setdefault("with", {})["fetch-depth"] = 1
    require_rejection(mutated, "gitleaks checkout must fetch full history", "shallow checkout")

    mutated = clone()
    install = step_by_name(mutated, "gitleaks", "Install checksum-verified Gitleaks")
    install.setdefault("env", {})["GITLEAKS_VERSION"] = "latest"
    require_rejection(mutated, "version must be pinned", "unpinned release")

    mutated = clone()
    step_by_name(mutated, "gitleaks", "Install checksum-verified Gitleaks")["run"] = (
        "install gitleaks"
    )
    require_rejection(mutated, "sha256sum -c", "checksum bypass")

    mutated = clone()
    scan_step = step_by_name(mutated, "gitleaks", "Scan Git history and current tree") or step_by_name(mutated, "gitleaks", "gitleaks")
    scan_step["run"] = (
        "gitleaks git .\ngitleaks dir ."
    )
    require_rejection(mutated, "redacted command", "redaction bypass")

    mutated = clone()
    aggregate_needs = mutated["jobs"]["validation-complete"].get("needs")
    mutated["jobs"]["validation-complete"]["needs"] = [
        need for need in aggregate_needs if need != "gitleaks"
    ] if isinstance(aggregate_needs, list) else []
    require_rejection(mutated, "depend on every required stage", "aggregate dependency bypass")

    mutated = clone()
    aggregate_step = step_by_name(mutated, "validation-complete", "Validate stage results")
    aggregate_script = str(aggregate_step.get("run", ""))
    aggregate_step["run"] = "\n".join(
        line for line in aggregate_script.splitlines() if "needs.gitleaks.result" not in line
    )
    require_rejection(mutated, "fail closed on gitleaks", "aggregate result bypass")

    mutated = clone()
    aggregate_step = step_by_name(mutated, "validation-complete", "Validate stage results")
    aggregate_script = str(aggregate_step.get("run", ""))
    aggregate_step["run"] = "\n".join(
        line for line in aggregate_script.splitlines() if "needs.unit-tests.result" not in line
    )
    require_rejection(mutated, "fail closed on unit-tests", "unit-tests aggregate result bypass")

    successful_results = {
        stage: "success"
        for stage in ("detect-runner", "lint", "unit-tests", "gitleaks", "python", "node", "java", "modules")
    }
    if not validation_aggregate_succeeds(successful_results):
        errors.append(f"{path.relative_to(ROOT)}: aggregate positive probe rejected success")
    for failed_stage in successful_results:
        failed_results = dict(successful_results)
        failed_results[failed_stage] = "failure"
        if validation_aggregate_succeeds(failed_results):
            errors.append(
                f"{path.relative_to(ROOT)}: aggregate negative probe accepted {failed_stage}"
            )
    return errors


def reusable_runner_workflow_errors(path: Path) -> list[str]:
    """Validate fail-closed runner discovery and its reusable outputs."""
    errors: list[str] = []
    rel = path.relative_to(ROOT)

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"{rel}: {message}")

    try:
        workflow = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{rel}: YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{rel}: workflow root must be a mapping"]
    triggers = workflow.get("on", workflow.get(True))
    call = triggers.get("workflow_call") if isinstance(triggers, dict) else None
    require(isinstance(call, dict), "must expose workflow_call")
    if isinstance(call, dict):
        call_inputs = call.get("inputs")
        require(
            isinstance(call_inputs, dict)
            and set(call_inputs)
            == {"strategy", "same_repo", "trusted_author", "is_renovate_bot"},
            "workflow_call inputs must expose the complete trust context",
        )
        require(
            call.get("secrets")
            == {
                "RUNNER_DISCOVERY_TOKEN": {
                    "description": "Token used only to list repository self-hosted runners",
                    "required": False,
                }
            },
            "workflow_call must declare only the optional runner discovery token",
        )
        require(
            set(call.get("outputs", {})) == {"runs_on", "is_self_hosted"},
            "workflow_call outputs must expose runner labels and hosting mode",
        )
    require(
        workflow.get("permissions") == {"contents": "read", "actions": "none"},
        "permissions must be exactly contents:read and actions:none",
    )
    jobs = workflow.get("jobs", {})
    require(
        isinstance(jobs, dict) and set(jobs) == {"detect-runner"},
        "must define one selector job",
    )
    job = jobs.get("detect-runner", {}) if isinstance(jobs, dict) else {}
    if not isinstance(job, dict):
        job = {}
    require(job.get("runs-on") == "ubuntu-latest", "selector must bootstrap on ubuntu-latest")
    steps = job.get("steps", []) if isinstance(job, dict) else []
    script_steps = [step for step in steps if isinstance(step, dict) and step.get("id") == "select"]
    require(len(script_steps) == 1, "must define exactly one select step")
    if script_steps:
        step = script_steps[0]
        use = step.get("uses", "")
        require(
            re.fullmatch(r"actions/github-script@[0-9a-f]{40}", use) is not None,
            "github-script must be pinned to a full SHA",
        )
        require(
            step.get("env")
            == {
                "DISCOVERY_TOKEN_AVAILABLE": "${{ secrets.RUNNER_DISCOVERY_TOKEN != '' }}",
                "STRATEGY": "${{ inputs.strategy }}",
                "SAME_REPO": "${{ inputs.same_repo }}",
                "TRUSTED_AUTHOR": "${{ inputs.trusted_author }}",
                "IS_RENOVATE_BOT": "${{ inputs.is_renovate_bot }}",
            },
            "selector must pass trust inputs through the environment",
        )
        script = str(step.get("with", {}).get("script", ""))
        for marker in (
            "strategy === 'push_any'",
            "strategy === 'pr_trusted'",
            "process.env.STRATEGY",
            "process.env.SAME_REPO",
            "process.env.TRUSTED_AUTHOR",
            "process.env.IS_RENOVATE_BOT",
            "listSelfHostedRunnersForRepo",
            "runner.status === 'online'",
            "process.env.DISCOVERY_TOKEN_AVAILABLE !== 'true'",
            "Runner discovery token is not configured",
            "setHosted();",
            "catch (error)",
        ):
            require(marker in script, f"selector script is missing fail-closed marker: {marker}")
    probes = {
        "fork trusted author": runner_selection_allows_self_hosted(
            "pr_trusted", same_repo=False, trusted_author=True
        ),
        "same-repo untrusted author": runner_selection_allows_self_hosted(
            "pr_trusted", same_repo=True
        ),
        "unknown strategy": runner_selection_allows_self_hosted("unknown"),
    }
    for label, selected in probes.items():
        require(not selected, f"negative runner-selection probe allowed {label}")
    require(
        runner_selection_allows_self_hosted(
            "pr_trusted", same_repo=True, trusted_author=True
        ),
        "trusted same-repository PR probe must allow discovery",
    )
    require(
        runner_selection_allows_self_hosted(
            "pr_trusted", same_repo=True, is_renovate_bot=True
        ),
        "same-repository Renovate probe must allow discovery",
    )
    require(
        runner_selection_allows_self_hosted("push_any"),
        "push strategy probe must allow discovery",
    )
    return errors


def codeql_runner_workflow_errors(path: Path) -> list[str]:
    """Validate that CodeQL remains separate and uses the trusted runner selector."""
    rel = path.relative_to(ROOT)
    try:
        workflow = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{rel}: YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{rel}: workflow root must be a mapping"]
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict) or set(jobs) != {"detect-runner", "analyze"}:
        return [f"{rel}: must define exactly detect-runner and analyze jobs"]
    errors: list[str] = []
    selector = jobs["detect-runner"]
    analyze = jobs["analyze"]
    if not isinstance(selector, dict) or not isinstance(analyze, dict):
        return [f"{rel}: detect-runner and analyze jobs must be mappings"]
    if selector.get("uses") != "./.github/workflows/reusable-detect-runner.yml":
        errors.append(f"{rel}: detect-runner must call the local reusable selector")
    if selector.get("secrets") != {
        "RUNNER_DISCOVERY_TOKEN": "${{ secrets.RUNNER_DISCOVERY_TOKEN }}"
    }:
        errors.append(f"{rel}: detect-runner must receive only the runner discovery token")
    if analyze.get("needs") != "detect-runner":
        errors.append(f"{rel}: analyze must depend on detect-runner")
    if analyze.get("runs-on") != "${{ fromJson(needs.detect-runner.outputs.runs_on) }}":
        errors.append(f"{rel}: analyze must use the detected runner")
    analyze_strategy = analyze.get("strategy")
    matrix = analyze_strategy.get("matrix", {}) if isinstance(analyze_strategy, dict) else {}
    include = matrix.get("include", []) if isinstance(matrix, dict) else []
    expected_languages = {
        ("actions", "none"),
        ("python", "none"),
        ("javascript-typescript", "none"),
        ("java-kotlin", "none"),
    }
    configured_languages = {
        (entry.get("language"), entry.get("build-mode"))
        for entry in include
        if isinstance(entry, dict)
    }
    if configured_languages != expected_languages:
        errors.append(f"{rel}: every CodeQL language must use explicit build-mode none")
    steps = analyze.get("steps", [])
    init_steps = [
        step
        for step in steps
        if isinstance(step, dict)
        and str(step.get("uses", "")).startswith("github/codeql-action/init@")
    ]
    if len(init_steps) != 1 or init_steps[0].get("with", {}).get("build-mode") != (
        "${{ matrix.build-mode }}"
    ):
        errors.append(f"{rel}: CodeQL init must receive the explicit matrix build mode")
    render_steps = [
        step for step in steps if isinstance(step, dict)
        and step.get("run") == "python scripts/render_codeql_workflows.py"
    ]
    if (
        len(render_steps) != 1 or len(init_steps) != 1
        or render_steps[0].get("if") != "matrix.language == 'actions'"
        or steps.index(render_steps[0]) >= steps.index(init_steps[0])
    ):
        errors.append(f"{rel}: Actions template evidence must be rendered before CodeQL init")
    config_path = ROOT / ".github/codeql/codeql-config.yml"
    try:
        config = yaml.safe_load(config_path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        errors.append(f"{config_path.relative_to(ROOT)}: YAML parse failed: {exc}")
    else:
        if not isinstance(config, dict) or config.get("paths") != [
            "scripts", "tests", "actions", ".github/workflows"
        ]:
            errors.append(f"{rel}: CodeQL must cover scripts, tests, shipped actions and workflows")
    return errors


RELEASE_FLOW_JOB_PERMISSIONS = {
    "release-branch": {"run": {"contents": "read"}},
    "release-guard": {"verify": {"contents": "read"}},
    "release-tag": {"tag": {"contents": "read"}},
    "release-back-merge": {"back-merge": {"contents": "read"}},
}
# The App token's scopes. The guard mints none: its job grants `contents: read` only, and its
# `ci-kit release guard` step receives no token and reads only the checkout.
RELEASE_FLOW_TOKEN_PERMISSIONS = {
    "release-branch": {"contents": "write", "pull-requests": "write", "workflows": "write"},
    "release-tag": {"contents": "write", "pull-requests": "read"},
    "release-back-merge": {"contents": "write", "pull-requests": "write", "workflows": "write"},
}

# Each step by name: the action it must use (None: a run step) and exactly the keys it may set.
RELEASE_FLOW_STEP_SHAPES = {
    "Check out repository": ("actions/checkout", {"name", "uses", "with"}),
    "Check out toolkit": ("actions/checkout", {"name", "uses", "with"}),
    "Set up Python": ("actions/setup-python", {"name", "uses", "with"}),
    "Install ci-kit": (None, {"name", "working-directory", "run"}),
    "Mint release token": ("actions/create-github-app-token", {"name", "id", "uses", "with"}),
    "Resolve release identity": (None, {"name", "id", "working-directory", "env", "run"}),
    "Run release command": (None, {"name", "id", "working-directory", "env", "run"}),
}
RELEASE_FLOW_TOKEN_STEP = "Mint release token"
RELEASE_FLOW_TOKEN_ACTION = "actions/create-github-app-token"
# Job-level settings that reach every step, including the ones that hold the App token.
RELEASE_FLOW_FORBIDDEN_JOB_KEYS = ("env", "defaults", "container", "services")
RELEASE_FLOW_ROOT_KEYS = ("name", "on", "permissions", "jobs")
RELEASE_FLOW_RUNNER = "ubuntu-latest"
# Every release job imports only hash-locked code: the build and release locks, then the toolkit without dependencies.
RELEASE_FLOW_LOCKED_INSTALL_RUN = (
    "set -euo pipefail\n"
    "python -I -m pip install --require-hashes --no-deps --only-binary=:all: "
    '-r "$GITHUB_WORKSPACE/.toolkit/requirements/fleet-build.lock"\n'
    "python -I -m pip install --require-hashes --no-deps --only-binary=:all: "
    '-r "$GITHUB_WORKSPACE/.toolkit/requirements/release.lock"\n'
    'python -I -m pip install --no-deps --no-build-isolation "$GITHUB_WORKSPACE/.toolkit"\n'
)


def release_flow_workflow_errors(path: Path, contract: str) -> list[str]:
    """Validate a reusable release-flow workflow's trust boundaries."""
    rel = path.relative_to(ROOT)
    try:
        text = path.read_text()
        workflow = yaml.safe_load(text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{rel}: YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{rel}: workflow root must be a mapping"]
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict) or not all(isinstance(job, dict) for job in jobs.values()):
        return [f"{rel}: jobs must be a mapping of job mappings"]
    errors: list[str] = []
    for field in workflow:
        if ("on" if field is True else field) not in RELEASE_FLOW_ROOT_KEYS:
            errors.append(f"{rel}: workflow root key {field} is forbidden; only {', '.join(RELEASE_FLOW_ROOT_KEYS)} are allowed")
    if workflow.get("permissions") != {"contents": "read"}:
        errors.append(f"{rel}: top-level permissions must be exactly contents: read")
    triggers = workflow.get("on", workflow.get(True))
    if not isinstance(triggers, dict) or set(triggers) != {"workflow_call"}:
        others = sorted(str(name) for name in triggers if name != "workflow_call") if isinstance(triggers, dict) else []
        errors.append(f"{rel}: workflow_call must be the only trigger, not also {others}")
    if "pull_request_target" in text:
        errors.append(f"{rel}: pull_request_target is forbidden")
    steps = [
        (name, step)
        for name, job in jobs.items()
        for step in (job.get("steps") if isinstance(job.get("steps"), list) else [])
        if isinstance(step, dict)
    ]
    for _, step in steps:
        uses = str(step.get("uses", ""))
        settings = step.get("with") if isinstance(step.get("with"), dict) else {}
        if uses.startswith("actions/checkout@") and settings.get("persist-credentials") is not False:
            errors.append(f"{rel}: step {step.get('name')!r} must set persist-credentials: false")
        if "uses" in step and not re.fullmatch(r"[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}", uses):
            errors.append(f"{rel}: step {step.get('name')!r} must use a SHA-pinned action, not {uses}")
        if uses.startswith("."):
            errors.append(f"{rel}: step {step.get('name')!r} must not use a local action ({uses}): the caller's tree "
                          "would run in the job")
            continue
        shape = RELEASE_FLOW_STEP_SHAPES.get(step.get("name"))
        if shape is None:
            errors.append(f"{rel}: step {step.get('name')!r} is not a step of the release workflows")
            continue
        action, allowed = shape
        if action is not None and not re.fullmatch(rf"{re.escape(action)}@[0-9a-f]{{40}}", uses):
            errors.append(f"{rel}: step {step.get('name')!r} must use {action}@<sha>, not {uses or 'a run script'}")
        if action is None and "uses" in step:
            errors.append(f"{rel}: step {step.get('name')!r} must be a run step, not {uses}")
        if set(step) != allowed:
            errors.append(f"{rel}: step {step.get('name')!r} keys must be exactly {sorted(allowed)}, not {sorted(step)}")
        if "${{" in str(step.get("run", "")):
            errors.append(
                f"{rel}: run script of step {step.get('name')!r} must not interpolate ${{{{ }}}}; pass values through env"
            )
    # Any other step, or another order, lets the caller's tree reach the runner before the App token exists.
    expected_steps = [
        "Check out repository", "Check out toolkit", "Set up Python", "Install ci-kit",
        *(["Mint release token"] if contract in RELEASE_FLOW_TOKEN_PERMISSIONS else []),
        *(["Resolve release identity"] if contract == "release-branch" else []),
        "Run release command",
    ]
    for name, job in jobs.items():
        job_steps = [step for step in job.get("steps") or [] if isinstance(step, dict)]
        names = [step.get("name") for step in job_steps]
        if names != expected_steps:
            errors.append(f"{rel}: job {name} steps must be exactly {expected_steps}, not {names}")
        toolkit = [step for step in job_steps if step.get("name") == "Check out toolkit"]
        if (
            len(toolkit) != 1
            or not re.fullmatch(r"actions/checkout@[0-9a-f]{40}", str(toolkit[0].get("uses")))
            or toolkit[0].get("with") != {
                "repository": "${{ job.workflow_repository }}", "ref": "${{ job.workflow_sha }}",
                "path": ".toolkit", "persist-credentials": False,
            }
        ):
            errors.append(
                f"{rel}: job {name} must check out the toolkit from job.workflow_repository at job.workflow_sha into .toolkit"
            )
        install = [
            {field: value for field, value in step.items() if field != "name"}
            for step in job_steps if step.get("name") == "Install ci-kit"
        ]
        if install != [{"working-directory": "${{ runner.temp }}", "run": RELEASE_FLOW_LOCKED_INSTALL_RUN}]:
            errors.append(
                f"{rel}: job {name}: Install ci-kit must pip-install .toolkit isolated from runner.temp, "
                "the hash-locked release requirements first and the toolkit with --no-deps"
            )
        if job.get("runs-on") != RELEASE_FLOW_RUNNER:
            errors.append(f"{rel}: job {name} must run on {RELEASE_FLOW_RUNNER}, not {job.get('runs-on')!r}")
        if job.get("secrets") == "inherit":
            errors.append(f"{rel}: job {name} must not use secrets: inherit")
        for field in RELEASE_FLOW_FORBIDDEN_JOB_KEYS:
            if field in job:
                errors.append(f"{rel}: job {name}: job-level {field} is forbidden; it would reach every step")
    if {name: job.get("permissions") for name, job in jobs.items()} != RELEASE_FLOW_JOB_PERMISSIONS[contract]:
        errors.append(f"{rel}: jobs and their permissions must be {RELEASE_FLOW_JOB_PERMISSIONS[contract]}")
    reserved = "RELEASE_APP_PRIVATE_KEY"
    mint_steps = [
        (name, step) for name, step in steps
        if str(step.get("uses", "")).startswith(f"{RELEASE_FLOW_TOKEN_ACTION}@") or step.get("name") == RELEASE_FLOW_TOKEN_STEP
    ]
    expected_scopes = RELEASE_FLOW_TOKEN_PERMISSIONS.get(contract)
    if expected_scopes is None:
        token_env = [name for _, step in steps for name in (step.get("env") if isinstance(step.get("env"), dict) else {})
                     if name in ("GH_TOKEN", "GITHUB_TOKEN")]
        if reserved in text or mint_steps or token_env or "github.token" in text or "secrets." in text:
            errors.append(f"{rel}: must hold no token: no {reserved}, App token, github.token, secrets.* "
                          "or GH_TOKEN/GITHUB_TOKEN in a step's env")
        return errors
    call = triggers.get("workflow_call") if isinstance(triggers, dict) else None
    declared = call.get("secrets") if isinstance(call, dict) else None
    if (
        not isinstance(declared, dict)
        or not isinstance(declared.get(reserved), dict)
        or declared[reserved].get("required") is not True
    ):
        errors.append(f"{rel}: {reserved} must be declared required: true under workflow_call.secrets")
    if len(mint_steps) != 1 or not str(mint_steps[0][1].get("uses", "")).startswith(f"{RELEASE_FLOW_TOKEN_ACTION}@"):
        errors.append(
            f"{rel}: must mint exactly one App token, in the step {RELEASE_FLOW_TOKEN_STEP!r} with {RELEASE_FLOW_TOKEN_ACTION}"
        )
        return errors
    job_name, mint = mint_steps[0]
    settings = mint.get("with") if isinstance(mint.get("with"), dict) else {}
    # Declared once, used once: as the private key of the one token step.
    if settings.get("private-key") != f"${{{{ secrets.{reserved} }}}}" or text.count(reserved) != 2:
        errors.append(f"{rel}: {reserved} must be used only as private-key of the App token step")
    scopes = {
        field.removeprefix("permission-"): value for field, value in settings.items() if field.startswith("permission-")
    }
    if scopes != expected_scopes:
        errors.append(f"{rel}: App token permissions must be exactly {expected_scopes}")
    return errors


RENOVATE_SCHEMA = "https://docs.renovatebot.com/renovate-schema.json"
# Module templates ship the toolkit-owned workflows.
TEMPLATE_WORKFLOW_SOURCES = tuple(sorted(ROOT.glob("modules/*/template/.github/workflows")))
# The API endpoint rather than raw.githubusercontent.com: raw is CDN-cached for
# several minutes, which would fail this check against a preset that was already
# updated. Authorization is attached when a token is present so CI is not subject
# to the unauthenticated rate limit.
SHARED_PRESET_BASE_URL = (
    "https://api.github.com/repos/quokkify/renovate-presets/contents/presets/base.json"
)


def template_owned_workflow_paths() -> list[str]:
    """Return the workflow paths whose versions ci-kit owns."""
    return sorted({
        f".github/workflows/{source.name.removesuffix('.jinja')}"
        for sources in TEMPLATE_WORKFLOW_SOURCES
        for source in sources.glob("*.yml.jinja")
    })


def assert_shared_preset_covers_template_workflows() -> None:
    """The shared preset must disable Renovate for every template-owned workflow.

    Those files carry pins that this repository updates and ships through `copier update`.
    A template workflow missing from the preset would be updated from both sides at once,
    so adding one here without updating the preset must fail rather than drift silently.
    The rule lives in the preset because the consumer's renovate.json is owned by the
    project and cannot be rewritten.
    """
    request = urllib.request.Request(
        SHARED_PRESET_BASE_URL,
        headers={"Accept": "application/vnd.github.raw+json"},
    )
    token = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            preset = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"shared preset unreachable ({exc}): skipping template-owned coverage check")
        return
    rules = preset.get("packageRules") if isinstance(preset, dict) else None
    if not isinstance(rules, list):
        ERRORS.append("shared preset has no packageRules array")
        return
    covered = [
        rule.get("matchFileNames")
        for rule in rules
        if isinstance(rule, dict) and rule.get("enabled") is False and "matchFileNames" in rule
    ]
    if len(covered) != 1:
        ERRORS.append(
            f"shared preset must carry exactly one disabled template-owned rule, found {len(covered)}"
        )
        return
    expected = template_owned_workflow_paths()
    check(
        sorted(covered[0] or []) == expected,
        "shared preset template-owned coverage mismatch: "
        f"preset={covered[0]!r} template={expected!r}; update "
        "quokkify/renovate-presets//presets/base before adding a template workflow",
    )


_copier_config = load_yaml_or_error(ROOT / "copier.yml", ERRORS, "copier.yml")
skip_if_exists = _copier_config.get("_skip_if_exists") or [] if isinstance(_copier_config, dict) else []
RENOVATE_PRESET_PATHS = {
    "default": "presets/base",
    "python": "presets/python/default",
    "javascript": "presets/npm/default",
    "java": "presets/gradle/default",
    "docker": "presets/docker/default",
    "github-actions": "presets/github-actions/default",
}


def renovate_extends(repository: str, presets: list[str]) -> list[str]:
    """Return exact Renovate extends entries for selected preset names."""
    return [f"github>{repository}//{RENOVATE_PRESET_PATHS[preset]}" for preset in presets]


GENERATED_RENOVATE_CONFIGS: list[tuple[str, str]] = []
# Other generated files held to the same profile: (sample file name, content).
GENERATED_PRETTIER_SAMPLES: list[tuple[str, str]] = []
PRETTIER_CHECKED_RENDERS = ("docs/ci-kit.md", ".ci/modules/release.yml")


def assert_generated_renovate_config(path: Path, expected_extends: list[str], label: str) -> None:
    """Validate the generated Renovate file shape and exact shared preset refs."""
    if path.is_file():
        GENERATED_RENOVATE_CONFIGS.append((label, path.read_text()))
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        ERRORS.append(f"{label}: renovate.json is not valid JSON: {exc}")
        return
    check(data.get("$schema") == RENOVATE_SCHEMA, f"{label}: renovate schema mismatch")
    check(
        data.get("extends") == expected_extends,
        f"{label}: renovate extends mismatch: {data.get('extends')!r}",
    )


for path in repository_files(ROOT, "*.yml", "*.yaml"):
    try:
        yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        ERRORS.append(f"{path.relative_to(ROOT)}: YAML: {exc}")


BOOLEAN_INPUTS = {
    "build",
    "cache-dependencies",
    "cache-jdk",
    "down-on-timeout",
    "fail-on-missing",
    "fork-pr",
    "install-dependencies",
    "publish-pages",
    "pyramid-enabled",
    "show-logs-on-failure",
    "wait-for-health",
}
EXPECTED_ACTIONS = {
    "checkout",
    "allure-report",
    "compose-up",
    "deploy-gh-pages-subdir",
    "gradle-problems-summary",
    "gradle-retry",
    "junit-step-summary",
    "setup-java-gradle",
    "setup-node",
    "setup-python",
}


def validate_action_metadata(data: object, label: str) -> list[str]:
    """Return fail-closed metadata errors for one composite action."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: action metadata must be a mapping"]
    allowed_top = {"name", "description", "author", "branding", "inputs", "outputs", "runs"}
    for key in sorted(set(data) - allowed_top):
        errors.append(f"{label}: unknown top-level key {key}")
    if not data.get("name") or not data.get("description"):
        errors.append(f"{label}: action requires name and description")
    for forbidden in ("permissions", "secrets"):
        if forbidden in data:
            errors.append(f"{label}: composite action must not declare {forbidden}")

    inputs = data.get("inputs", {})
    if not isinstance(inputs, dict):
        errors.append(f"{label}: inputs must be a mapping")
        inputs = {}
    for name, spec in inputs.items():
        if not isinstance(spec, dict) or not spec.get("description"):
            errors.append(f"{label}: input {name} requires a description")
            continue
        unknown = set(spec) - {"description", "required", "default", "deprecationMessage"}
        if unknown:
            errors.append(f"{label}: input {name} has unknown keys: {sorted(unknown)}")
        if "required" in spec and not isinstance(spec["required"], bool):
            errors.append(f"{label}: input {name} required must be boolean")
        if name in BOOLEAN_INPUTS and spec.get("default") not in ("true", "false"):
            errors.append(f"{label}: boolean input {name} requires a true/false string default")

    outputs = data.get("outputs", {})
    if not isinstance(outputs, dict):
        errors.append(f"{label}: outputs must be a mapping")
    else:
        for name, spec in outputs.items():
            if not isinstance(spec, dict) or not spec.get("description") or not spec.get("value"):
                errors.append(f"{label}: output {name} requires description and value")
                continue
            unknown = set(spec) - {"description", "value"}
            if unknown:
                errors.append(f"{label}: output {name} has unknown keys: {sorted(unknown)}")

    runs = data.get("runs", {})
    if not isinstance(runs, dict) or runs.get("using") != "composite":
        errors.append(f"{label}: action must use composite runner")
        return errors
    for key in sorted(set(runs) - {"using", "steps"}):
        errors.append(f"{label}: runs has unknown key {key}")
    steps = runs.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append(f"{label}: action requires non-empty runs.steps")
        return errors
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict) or ("uses" in step) == ("run" in step):
            errors.append(f"{label}: step {index} must declare exactly one of uses or run")
        elif "run" in step and not step.get("shell"):
            errors.append(f"{label}: run step {index} requires an explicit shell")
        if isinstance(step, dict):
            allowed_step = {"name", "id", "if", "uses", "with", "run", "shell", "env", "working-directory"}
            unknown = set(step) - allowed_step
            if unknown:
                errors.append(f"{label}: step {index} has unknown keys: {sorted(unknown)}")
    return errors


action_paths = sorted((ROOT / "actions").glob("*/action.yml"))
check(
    {path.parent.name for path in action_paths} == EXPECTED_ACTIONS,
    "actions/: expected exactly the documented composite actions",
)
for action_path in action_paths:
    data = yaml.safe_load(action_path.read_text())
    label = str(action_path.relative_to(ROOT))
    ERRORS.extend(validate_action_metadata(data, label))
    if isinstance(data, dict) and isinstance(data.get("runs"), dict):
        steps = data["runs"].get("steps", [])
        if isinstance(steps, list):
            for index, step in enumerate(steps, 1):
                if isinstance(step, dict) and isinstance(step.get("run"), str):
                    syntax = subprocess.run(
                        ["bash", "-n"],
                        input=step["run"],
                        text=True,
                        capture_output=True,
                        check=False,
                    )
                    check(
                        syntax.returncode == 0,
                        f"{label}: run step {index} has invalid bash syntax: {syntax.stderr.strip()}",
                    )


def validate_gh_pages_subdir_manager_regex() -> list[str]:
    """Regression probes for the gh-pages-subdir-action regex matcher."""
    errors: list[str] = []

    try:
        renovate = json.loads((ROOT / ".github/renovate.json").read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [f".github/renovate.json regex probe requires valid JSON: {exc}"]

    manager = next(
        (
            m
            for m in renovate.get("customManagers", [])
            if m.get("depNameTemplate") == "quokkify/gh-pages-subdir-action"
        ),
        None,
    )
    if manager is None:
        return ["renovate.json missing quokkify/gh-pages-subdir-action custom manager"]

    match_strings = manager.get("matchStrings")
    if not isinstance(match_strings, list) or not match_strings:
        return ["renovate.json missing matchStrings for gh-pages-subdir-action manager"]
    pattern = match_strings[0]

    try:
        # Renovate regex uses JavaScript-style named groups (?<currentValue>).
        # Python supports (?P<name>), so normalize before compiling probe fixtures.
        matcher = re.compile(pattern.replace("(?<currentValue>", "(?P<currentValue>"))
    except re.error as exc:
        return [f"renovate.json invalid gh-pages-subdir-action regex: {exc}"]

    positive = {
        "plain-text": "`gh-pages-subdir-action` `v2.6.0`",
        "markdown-link": "[quokkify/gh-pages-subdir-action](https://github.com/quokkify/gh-pages-subdir-action) `v2.6.0`",
        "comment-context": "delegates to gh-pages-subdir-action v2.6.0",
    }
    for label, text in positive.items():
        match = matcher.search(text)
        if not match or match.group("currentValue") != "v2.6.0":
            errors.append(f"gh-pages-subdir regex probe failed to match {label}: {text}")

    for label, text in {
        "missing-separator": "gh-pages-subdir-actionv2.6.0",
        "version-suffix": "gh-pages-subdir-action v2.6.0-beta",
        "ownerless-prefix": "myquokkify/gh-pages-subdir-action v2.6.0",
        "ownerful-prefix": "foo/gh-pages-subdir-action v2.6.0",
        "suffix-no-space": "gh-pages-subdir-action-extra v2.6.0",
        "inline-use": "random quokkify/ci-kit/actions/deploy-gh-pages-subdir@v2.6.0",
    }.items():
        if matcher.search(text):
            errors.append(f"gh-pages-subdir regex probe over-matched {label}: {text}")

    return errors


# Validate gh-pages-subdir-action Renovate regex against fixtures to avoid drift.
ERRORS.extend(validate_gh_pages_subdir_manager_regex())

# Negative contract probes prove that permission/secret leakage, malformed booleans,
# and ambiguous run steps are rejected by the validator itself.
negative_probe = {
    "name": "invalid",
    "description": "invalid",
    "permissions": {"contents": "write"},
    "secrets": {"token": {}},
    "inputs": {"build": {"description": "bad", "default": "yes"}},
    "runs": {"using": "composite", "steps": [{"run": "true"}]},
}
negative_errors = validate_action_metadata(negative_probe, "negative-probe")
for expected in ("permissions", "secrets", "true/false", "explicit shell"):
    check(
        any(expected in error for error in negative_errors),
        f"action validator negative probe did not reject {expected}",
    )

def setup_policy_errors(example: object, texts: dict[str, str]) -> list[str]:
    errors: list[str] = []
    if not isinstance(example, dict) or example.get("permissions") != {"contents": "read"}:
        errors.append("examples/setup-actions.yml permissions must be exactly contents: read")
    for label, text in texts.items():
        if re.search(r"\$\{\{\s*secrets\.", text, re.IGNORECASE):
            errors.append(f"{label}: setup actions must not read secret contexts")
    return errors


setup_example = yaml.safe_load((ROOT / "examples/setup-actions.yml").read_text())
action_texts = {str(path.relative_to(ROOT)): path.read_text() for path in action_paths}
ERRORS.extend(setup_policy_errors(setup_example, action_texts))
mutated_example = dict(setup_example)
mutated_example["permissions"] = "write-all"
check(
    bool(setup_policy_errors(mutated_example, action_texts)),
    "setup policy negative probe did not reject widened permissions",
)
mutated_actions = dict(action_texts)
mutated_actions["actions/setup-python/action.yml"] += "\n${{ secrets.GITHUB_TOKEN }}\n"
check(
    any("secret contexts" in error for error in setup_policy_errors(setup_example, mutated_actions)),
    "setup policy negative probe did not reject secret context",
)

for path in repository_files(ROOT, "*.json"):
    if path.is_relative_to(ROOT / "template"):
        continue
    try:
        json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        ERRORS.append(f"{path.relative_to(ROOT)}: JSON: {exc}")
for path in repository_files(ROOT, "*.json5"):
    try:
        json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        ERRORS.append(f"{path.relative_to(ROOT)}: JSON5 subset: {exc}")

for path in repository_files(ROOT, "*.yml", "*.yaml"):
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        ERRORS.append(f"{path.relative_to(ROOT)}: action scan failed: {exc}")
        continue
    ERRORS.extend(action_reference_errors(
        text, str(path.relative_to(ROOT)), require_toolkit_pin=path.is_relative_to(ROOT / "examples")
    ))

link_re = re.compile(r"(?<!!)\[[^]]+\]\(([^)]+)\)")
for path in repository_files(ROOT, "*.md"):
    for link in link_re.findall(path.read_text()):
        if re.match(r"^(https?://|mailto:|#)", link):
            continue
        target = (path.parent / link.split("#", 1)[0]).resolve()
        check(
            target.exists() and (target == ROOT or ROOT in target.parents),
            f"{path.relative_to(ROOT)}: broken/escaping local link: {link}",
        )

poly = (ROOT / "examples/polyglot-ci.yml").read_text()
for job in ("python:", "node:", "java:", "integration:"):
    check(
        re.search(rf"^  {re.escape(job)}$", poly, re.MULTILINE) is not None,
        f"polyglot example missing independent {job[:-1]} job",
    )
check(
    "needs: [changes, python, node, java]" in poly,
    "polyglot integration job must depend on component checks",
)

docker = yaml.safe_load((ROOT / ".github/workflows/docker-build.yml").read_text())
on_key = next((k for k in docker if str(k).lower() in ("on", "true")), None)
call = docker[on_key]["workflow_call"]
check(call["inputs"]["push"]["default"] is False, "Docker push default must be false")
for valid_version in ("0.0.0", "0.1.0", "1.2.3-rc.1+build.5"):
    check(is_semver(valid_version), f"valid SemVer must be accepted: {valid_version}")
for invalid_version in ("01.0.0", "0.1", "1.0.0-01", 1):
    check(not is_semver(invalid_version), f"invalid SemVer must be rejected: {invalid_version!r}")
check(
    not is_semver("0.0.0-0." + "--." * 10_000),
    "pathological SemVer input must be rejected without regex backtracking",
)
assert_shared_preset_covers_template_workflows()
ERRORS.extend(release_workflow_errors(ROOT / ".github/workflows/release.yml"))
ERRORS.extend(
    copier_fleet_auto_update_workflow_errors(
        ROOT / ".github/workflows/copier-fleet-auto-update.yml"
    )
)
ERRORS.extend(
    validate_toolkit_workflow_errors(ROOT / ".github/workflows/validate-toolkit.yml")
)
ERRORS.extend(
    validate_toolkit_workflow_negative_probes(ROOT / ".github/workflows/validate-toolkit.yml")
)
test_manifests = {name: json.loads((ROOT / name).read_text(encoding="utf-8")) for name in TYPESCRIPT_TEST_SCRIPTS}
ERRORS.extend(typescript_test_script_errors(test_manifests))
for name, script in TYPESCRIPT_TEST_SCRIPTS.items():
    mutated_manifest = {**test_manifests[name], "scripts": {"test": f"{script} --test-only"}}
    check(
        any(error.startswith(f"{name}: ") for error in typescript_test_script_errors({**test_manifests, name: mutated_manifest})),
        f"negative probe accepted another test script in {name}",
    )
ERRORS.extend(
    reusable_runner_workflow_errors(ROOT / ".github/workflows/reusable-detect-runner.yml")
)
ERRORS.extend(codeql_runner_workflow_errors(ROOT / ".github/workflows/codeql.yml"))
ERRORS.extend(generated_step_errors(ROOT))
RELEASE_FIXTURES = ROOT / "tests/fixtures/release-workflows"
for name, fragment in RELEASE_WORKFLOW_FIXTURES.items():
    check(
        any(fragment in error for error in release_workflow_errors(RELEASE_FIXTURES / name)),
        f"{name} must fail release driver validation with '{fragment}'",
    )
with tempfile.TemporaryDirectory() as _mutation_dir:
    for label, (mutate, fragment) in RELEASE_WORKFLOW_MUTATIONS.items():
        mutated = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
        mutate(mutated)
        mutated_path = Path(_mutation_dir) / "release.yml"
        mutated_path.write_text(yaml.safe_dump(mutated, sort_keys=False))
        check(
            any(fragment in error for error in release_workflow_errors(mutated_path)),
            f"release.yml with {label} must fail release driver validation with '{fragment}'",
        )
for fixture in sorted(RELEASE_FIXTURES.glob("invalid-*.yml")):
    check(fixture.name in RELEASE_WORKFLOW_FIXTURES, f"{fixture.relative_to(ROOT)} has no entry in RELEASE_WORKFLOW_FIXTURES")
ERRORS.extend(release_lock_errors(ROOT))
release_pythons = {
    str(step.get("with", {}).get("python-version", ""))
    for contract in RELEASE_FLOW_JOB_PERMISSIONS
    for job in yaml.safe_load((ROOT / f".github/workflows/{contract}.yml").read_text())["jobs"].values()
    for step in job["steps"] if step.get("name") == "Set up Python"
}
for python_version in sorted(release_pythons):
    ERRORS.extend(locked_file_errors(RELEASE_LOCKS, python_version))
for contract in RELEASE_FLOW_JOB_PERMISSIONS:
    ERRORS.extend(release_flow_workflow_errors(ROOT / f".github/workflows/{contract}.yml", contract))
    for fixture in sorted((ROOT / "tests/fixtures/release-flow-workflows" / contract).glob("invalid-*.yml")):
        check(
            bool(release_flow_workflow_errors(fixture, contract)),
            f"{fixture.relative_to(ROOT)} must fail release flow validation",
        )
for path in sorted([*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / ".github/workflows").glob("*.yaml")]):
    if path.name == "release.yml":
        continue
    if path.stem not in RELEASE_FLOW_TOKEN_PERMISSIONS and "RELEASE_APP_PRIVATE_KEY" in path.read_text():
        ERRORS.append(
            f"{path.relative_to(ROOT)}: only the App-token release-flow workflows may reference RELEASE_APP_PRIVATE_KEY"
        )

RESOLVE_SCRIPT_ACTION = "actions/github-script"
GENERATE_REPORT_ACTION = "quokkify/allure-report-action"


def allure_publisher_workflow_errors(path: Path) -> list[str]:
    """Validate the reusable Allure publisher's trust boundaries."""
    errors: list[str] = []
    label = str(path.relative_to(ROOT))
    try:
        workflow = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [f"{label}: YAML parse failed: {exc}"]
    if not isinstance(workflow, dict):
        return [f"{label}: workflow root must be a mapping"]
    triggers = workflow.get("on", workflow.get(True))
    if not isinstance(triggers, dict) or "workflow_call" not in triggers:
        errors.append(f"{label}: must expose workflow_call")
    if workflow.get("permissions") != {}:
        errors.append(f"{label}: workflow-level permissions must be empty")
    jobs = workflow.get("jobs", {})
    expected_jobs = {"resolve", "download", "generate", "comment"}
    if not isinstance(jobs, dict) or set(jobs) != expected_jobs:
        errors.append(f"{label}: must define resolve/download/generate/comment jobs")
        return errors
    required_permissions = {
        "resolve": {"actions": "read", "contents": "read", "pull-requests": "read"},
        "download": {"actions": "read", "contents": "read"},
        "generate": {"actions": "read", "contents": "read"},
        "comment": {"actions": "read", "pull-requests": "write"},
    }
    valid_jobs: dict[str, dict] = {}
    for name, permissions in required_permissions.items():
        job = jobs[name]
        if not isinstance(job, dict):
            errors.append(f"{label}: {name} job must be a mapping")
            continue
        valid_jobs[name] = job
        if job.get("permissions") != permissions:
            errors.append(f"{label}: {name} permissions are not narrowly scoped")
    uses: list[str] = []
    for name, job in valid_jobs.items():
        steps = job.get("steps")
        if not isinstance(steps, list):
            errors.append(f"{label}: {name} steps must be a list")
            continue
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                errors.append(f"{label}: {name} step {index} must be a mapping")
                continue
            if step.get("uses"):
                uses.append(step["uses"])
    if any(re.search(r"@[0-9a-f]{1,39}$|@(v|main|master)", use) for use in uses):
        errors.append(f"{label}: every external action must use a full SHA")
    generate_job = valid_jobs.get("generate")
    generate_steps = generate_job.get("steps", []) if generate_job else []
    if not isinstance(generate_steps, list):
        generate_steps = []
    # Match the action by name, not by its pinned SHA. The SHA moves with every
    # release bump, while the trust boundary being asserted here is "this step runs
    # the report builder without write privileges". SHA pinning itself stays enforced
    # by the full-SHA check above.
    if not any(
        isinstance(step, dict)
        and step.get("name") == "Build report without write privileges"
        and str(step.get("uses", "")).split("@", 1)[0] == GENERATE_REPORT_ACTION
        for step in generate_steps
    ):
        errors.append(f"{label}: missing trust-boundary assertion {GENERATE_REPORT_ACTION}")

    # These patterns deliberately describe the complete guard, rather than
    # searching for a marker.  This prevents comments, dead branches, and an
    # unrelated github-script step from satisfying the contract.
    resolve_guards = {
        "No external Allure artifacts found": re.compile(
            r'if\s*\(\s*externalRun\s*&&\s*actualNames\.length\s*===\s*0.*?'
            r'minimumArtifacts\s*===\s*0.*?process\.env\.SKIP_EMPTY_ARTIFACTS.*?\)\s*\{.*?'
            r'skip\(\s*"No external Allure artifacts found; report generation skipped\."\s*\)\s*;.*?return\s*;', re.DOTALL),
        "External Allure artifact contract mismatch": re.compile(
            r'if\s*\(\s*externalRun\s*&&.*?actualNames\.length\s*<\s*minimumArtifacts.*?'
            r'actualNames\.length\s*>\s*maximumArtifacts.*?new Set\(actualNames\).*?\)\s*\{.*?'
            r'core\.setFailed\(\s*`External Allure artifact contract mismatch.*?`\s*\)\s*;.*?return\s*;', re.DOTALL),
        'pull.user?.login === "dependabot[bot]"': re.compile(
            r'const pagesUnsafe =.*?pull\.head\.repo\.full_name !== pull\.base\.repo\.full_name.*?'
            r'pull\.user\?\.login === "dependabot\[bot\]";\s*'
            r'core\.setOutput\("fork-pr", String\(pagesUnsafe\)\)', re.DOTALL),
        "A newer source workflow run exists": re.compile(
            r"if\s*\(\s*!Number\.isSafeInteger\(newestRunId\).*?Number\(run\.id\)\s*!==\s*newestRunId.*?\)\s*\{.*?"
            r"skip\(\s*['\"]A newer source workflow run exists for this PR head; stale report suppressed\.['\"]\s*\)\s*;"
            r".*?return\s*;\s*\}", re.DOTALL),
        "Ignore unexpected source workflow identity": re.compile(
            r'if \(run\.name !== process\.env\.SOURCE_WORKFLOW \|\| run\.path !== process\.env\.SOURCE_WORKFLOW_PATH\) \{'
            r'.*?skip\(`Ignore unexpected source workflow identity:.*?return;', re.DOTALL),
        "Allure artifact contract v": re.compile(
            r'if \(componentRun &&.*?componentArtifactPattern\.test\(name\).*?new Set\(actualNames\).*?'
            r'core\.setFailed\(`Allure artifact contract v.*?return;', re.DOTALL),
    }
    resolve_job = valid_jobs.get("resolve")
    resolve_steps = resolve_job.get("steps", []) if resolve_job else []
    if not isinstance(resolve_steps, list):
        resolve_steps = []
    # Match the action by name, not by pinned SHA: the SHA is owned by the
    # dependency updater, and every ``uses`` above is already required to be a
    # full SHA.  Pinning it here too made a routine github-script bump report
    # all four guards as missing.
    resolve_step = next(
        (
            step for step in resolve_steps
            if isinstance(step, dict)
            and step.get("id") == "resolve"
            and str(step.get("uses", "")).split("@", 1)[0] == RESOLVE_SCRIPT_ACTION
        ),
        None,
    )
    resolve_script = ((resolve_step or {}).get("with") or {}).get("script", "")
    for marker, guard in resolve_guards.items():
        if not guard.search(str(resolve_script)):
            errors.append(f"{label}: missing trust-boundary assertion {marker}")
    call = (triggers or {}).get("workflow_call", {})
    secrets = call.get("secrets", {}) if isinstance(call, dict) else {}
    if secrets.get("github-token", {}).get("required") is not False:
        errors.append(f"{label}: legacy token must be optional for scoped per-job tokens")
    build_step = next((step for step in generate_steps if isinstance(step, dict)
                       and str(step.get("uses", "")).split("@", 1)[0] == GENERATE_REPORT_ACTION), {})
    build_inputs = build_step.get("with", {})
    if build_inputs.get("github-token") != "${{ secrets.github-token || github.token }}":
        errors.append(f"{label}: builder must default to the scoped job token")
    if build_inputs.get("comment-marker") != "<!-- project-toolkit-allure-report -->":
        errors.append(f"{label}: builder and trusted poster markers differ")
    download_steps = valid_jobs.get("download", {}).get("steps", [])
    helper = next((step for step in download_steps if isinstance(step, dict)
                   and step.get("name") == "Check out trusted toolkit extractor"), {})
    if helper.get("with", {}) != {"repository": "${{ job.workflow_repository }}", "ref": "${{ job.workflow_sha }}",
                                  "path": ".toolkit", "persist-credentials": False}:
        errors.append(f"{label}: extractor checkout must follow the called workflow commit")
    extractor = next((step for step in download_steps if isinstance(step, dict) and "run" in step), {})
    if (extractor.get("run") != "python .toolkit/modules/allure/template/.github/allure/safe_extract.py.jinja"
            or extractor.get("env", {}).get("ARTIFACT_MANIFEST") != "${{ needs.resolve.outputs.artifact_manifest }}"
            or any("actions/download-artifact@" in str(step.get("uses", "")) for step in download_steps)):
        errors.append(f"{label}: source artifacts must pass bounded extraction before materialization")
    env = (resolve_step or {}).get("env", {})
    for key, value in {"SOURCE_WORKFLOW": "source-workflow", "SOURCE_WORKFLOW_PATH": "source-workflow-path",
                       "ARTIFACT_MODE": "artifact-mode", "ARTIFACT_PREFIX": "artifact-prefix",
                       "MINIMUM_ARTIFACTS": "minimum-artifacts", "MAXIMUM_ARTIFACTS": "maximum-artifacts",
                       "SKIP_EMPTY_ARTIFACTS": "skip-empty-artifacts"}.items():
        if env.get(key) != "${{ inputs." + value + " }}":
            errors.append(f"{label}: resolver input binding is missing for {value}")
    return errors


def allure_pages_workflow_errors(path: Path) -> list[str]:
    """Validate separate Pages privileges, source freshness, and bounded report extraction."""
    workflow = yaml.safe_load(path.read_text())
    errors: list[str] = []
    if workflow.get("permissions") != {} or set(workflow.get("jobs", {})) != {"pages"}:
        return ["Allure Pages must have one explicitly scoped job"]
    pages = workflow["jobs"]["pages"]
    if pages.get("permissions") != {"actions": "read", "contents": "write", "pull-requests": "read"}:
        errors.append("Allure Pages permissions are not narrowly scoped")
    freshness = next((step for step in pages.get("steps", []) if step.get("id") == "freshness"), {})
    script = freshness.get("with", {}).get("script", "")
    for guard in ('run.name !== process.env.SOURCE_WORKFLOW || run.path !== process.env.SOURCE_WORKFLOW_PATH',
                  '(pull.state === "open" || Boolean(pull.merged_at)) && pull.head?.sha === run.head_sha',
                  'pull.base?.repo?.full_name === `${context.repo.owner}/${context.repo.repo}`',
                  'pull.user?.login === "dependabot[bot]"',
                  'if (!sameHead || !latest)', 'matches.length !== 1 || matches[0].expired',
                  'const expectedName = `allure-report-${context.runId}`'):
        if guard not in script:
            errors.append(f"Allure Pages executable freshness guard missing: {guard}")
    for key, value in {"PR_NUMBER": "pr-number", "SOURCE_WORKFLOW": "source-workflow",
                       "SOURCE_WORKFLOW_PATH": "source-workflow-path"}.items():
        if freshness.get("env", {}).get(key) != "${{ inputs." + value + " }}":
            errors.append(f"Allure Pages input binding missing: {value}")
    steps = pages.get("steps", [])
    fresh = "steps.freshness.outputs.fresh == 'true'"
    published = f"{fresh} && steps.publication.outputs.fresh == 'true'"
    setup_name = "Set up Node.js for the Pages publisher"
    install_name = "Install pinned Pages publisher"
    action_name = "Publish Allure HTML to GitHub Pages"
    plugin_name = "Publish Allure HTML with the plugin command"
    publisher_if = {
        action_name: "${{ " + published + " && inputs.publisher == 'action' }}",
        plugin_name: "${{ " + published + " && inputs.publisher == 'plugin' }}",
        setup_name: "${{ " + fresh + " && inputs.publisher == 'plugin' }}",
        install_name: "${{ " + fresh + " && inputs.publisher == 'plugin' }}",
    }
    for step in steps[1:]:
        expected_if = publisher_if.get(step.get("name"))
        if step.get("if") not in ("${{ " + fresh + " }}", "${{ " + published + " }}", expected_if):
            errors.append("Allure Pages must gate every publication step on source freshness")
        if expected_if is not None and step.get("if") != expected_if:
            errors.append(f"Allure Pages publisher step must run only for its own publisher: {step.get('name')}")
        if "actions/download-artifact@" in str(step.get("uses", "")):
            errors.append("Allure Pages ZIPs must pass bounded extraction")
    triggers = workflow.get("on", workflow.get(True))
    publisher_input = ((triggers or {}).get("workflow_call", {}).get("inputs", {}) or {}).get("publisher", {})
    if (publisher_input.get("type"), publisher_input.get("default"), publisher_input.get("required", False)) != ("string", "action", False):
        errors.append("Allure Pages publisher input must be an optional string defaulting to action")
    gate_script = """case "$PUBLISHER" in
  action|plugin) ;;
  *) echo "::error::publisher must be 'action' or 'plugin'."; exit 1 ;;
esac
"""
    gate = steps[0] if steps else {}
    if (gate.get("name") != "Validate publisher input" or "if" in gate or "uses" in gate
            or gate.get("env") != {"PUBLISHER": "${{ inputs.publisher }}"}
            or "${{" in str(gate.get("run", ""))
            or gate.get("run") != gate_script):
        errors.append("Allure Pages must validate the publisher input in an unconditional first step")
    names = [step.get("name") for step in steps]
    recheck = names.index("Revalidate source immediately before publication") if "Revalidate source immediately before publication" in names else -1
    if recheck < 2 or names[recheck - 2:recheck] != [setup_name, install_name] or "Safely download generated report" not in names[:recheck - 2]:
        errors.append("Allure Pages plugin setup and install must sit between the downloaded report and the final freshness recheck")
    if recheck >= 0 and names[recheck + 1:] != [action_name, plugin_name]:
        errors.append("Allure Pages must end with only the action and plugin publish steps after the final freshness recheck")
    by_name = {step.get("name"): step for step in steps}
    action_step = by_name.get(action_name, {})
    if str(action_step.get("uses", "")) != "quokkify/gh-pages-subdir-action@8b3b829924b615e6f7f600925173dea2b8e2c9ad":
        errors.append("Allure Pages action publisher must keep its pinned action")
    setup_step = by_name.get(setup_name, {})
    if (not re.fullmatch(r"actions/setup-node@[0-9a-f]{40}", str(setup_step.get("uses", "")))
            or setup_step.get("with") != {"node-version": ">=22.18 <23", "package-manager-cache": False}
            or "env" in setup_step or "run" in setup_step):
        errors.append("Allure Pages plugin setup-node must be pinned to a full commit SHA with only node-version and package-manager-cache false")
    install_step = by_name.get(install_name, {})
    if (install_step.get("run") != "npm ci --ignore-scripts"
            or install_step.get("working-directory") != ".toolkit/tools/allure-gh-pages"
            or "env" in install_step or "with" in install_step):
        errors.append("Allure Pages plugin install must be npm ci --ignore-scripts from the toolkit lock without env")
    publish_step = by_name.get(plugin_name, {})
    if publish_step.get("env") != {
            "GITHUB_TOKEN": "${{ secrets.github-token || github.token }}",
            "PUBLISH_DIR": "${{ inputs.managed-pages-layout && 'allure-report' || 'allure-report/allure-report' }}",
            "DESTINATION_DIR": "${{ inputs.pages-destination-directory }}",
            "KEEP": "${{ inputs.keep }}"}:
        errors.append("Allure Pages plugin publication must receive exactly GITHUB_TOKEN, PUBLISH_DIR, DESTINATION_DIR and KEEP with the pinned values")
    if (publish_step.get("run") != '.toolkit/tools/allure-gh-pages/node_modules/.bin/allure-gh-pages publish "$PUBLISH_DIR" --dir "$DESTINATION_DIR" --keep "$KEEP"'
            or "${{" in str(publish_step.get("run", ""))):
        errors.append("Allure Pages plugin publication must run the pinned binary with expressions passed through env")
    helper = next((step for step in steps if step.get("name") == "Check out trusted toolkit extractor"), {})
    if helper.get("with", {}).get("repository") != "${{ job.workflow_repository }}" or helper.get("with", {}).get("ref") != "${{ job.workflow_sha }}":
        errors.append("Allure Pages extractor must follow the called workflow commit")
    return errors


def allure_legacy_wrapper_errors(path: Path) -> list[str]:
    """Keep the old public API while delegating to the same-commit core and Pages workflows."""
    workflow = yaml.safe_load(path.read_text())
    errors: list[str] = []
    call = workflow.get("on", workflow.get(True))["workflow_call"]
    inputs = call["inputs"]
    for name in ("source-workflow", "source-workflow-path", "artifact-prefix", "minimum-artifacts", "maximum-artifacts",
                 "config-file", "categories-file", "pages-url", "publish-pages", "pages-destination-directory", "publisher"):
        if name not in inputs:
            errors.append(f"Allure legacy wrapper removed input: {name}")
    if call["secrets"]["github-token"].get("required") is not False:
        errors.append("Allure legacy override token must be optional")
    jobs = workflow.get("jobs", {})
    if set(jobs) != {"report", "pages"}:
        return errors + ["Allure legacy wrapper must delegate report and optional Pages"]
    if jobs["report"].get("uses") != "./.github/workflows/allure-publisher-core.yml" or jobs["pages"].get("uses") != "./.github/workflows/allure-pages.yml":
        errors.append("Allure legacy wrapper must use same-commit reusable workflows")
    if "inputs.publish-pages" not in jobs["pages"].get("if", ""):
        errors.append("Allure legacy Pages must be opt-in")
    if jobs["pages"].get("with", {}).get("publisher") != "${{ inputs.publisher }}":
        errors.append("Allure legacy Pages must forward the publisher input")
    for name in jobs["report"].get("with", {}):
        if jobs["report"]["with"][name] != "${{ inputs." + name + " }}":
            errors.append(f"Allure legacy input must pass unchanged: {name}")
    return errors


def allure_pages_negative_probes(path: Path) -> list[str]:
    """Prove each publisher rule of the Pages validator fails when its guarded line is mutated."""
    errors: list[str] = []
    parsed = yaml.safe_load(path.read_text())
    if allure_pages_workflow_errors(path):
        return errors

    def step(workflow: dict, name: str) -> dict:
        return next(item for item in workflow["jobs"]["pages"]["steps"] if item.get("name") == name)

    plugin_if = "inputs.publisher == 'plugin' }}"
    mutations = {
        "publisher input default": (lambda w: w[True]["workflow_call"]["inputs"]["publisher"].__setitem__("default", "plugin"),
                                    "publisher input must be an optional string"),
        "publisher input removed": (lambda w: w[True]["workflow_call"]["inputs"].pop("publisher"),
                                    "publisher input must be an optional string"),
        "gate step moved": (lambda w: w["jobs"]["pages"]["steps"].append(w["jobs"]["pages"]["steps"].pop(0)),
                            "validate the publisher input"),
        "gate step conditional": (lambda w: w["jobs"]["pages"]["steps"][0].__setitem__("if", "${{ true }}"),
                                  "validate the publisher input"),
        "gate step accepts anything": (lambda w: w["jobs"]["pages"]["steps"][0].__setitem__("run", "true"),
                                       "validate the publisher input"),
        "gate step comments out its exit": (lambda w: w["jobs"]["pages"]["steps"][0].__setitem__("run", 'case "$PUBLISHER" in\n  action|plugin) ;;\n  *) true ;;\nesac # exit 1\n'),
                                            "validate the publisher input"),
        "gate step interpolates": (lambda w: w["jobs"]["pages"]["steps"][0].__setitem__("run", step(w, "Validate publisher input")["run"] + "\necho ${{ inputs.publisher }}"),
                                   "validate the publisher input"),
        "action step loses its publisher gate": (lambda w: step(w, "Publish Allure HTML to GitHub Pages").__setitem__("if", "${{ steps.freshness.outputs.fresh == 'true' && steps.publication.outputs.fresh == 'true' }}"),
                                                 "run only for its own publisher"),
        "action step runs for plugin": (lambda w: step(w, "Publish Allure HTML to GitHub Pages").__setitem__("if", "${{ steps.freshness.outputs.fresh == 'true' && steps.publication.outputs.fresh == 'true' && " + plugin_if),
                                        "run only for its own publisher"),
        "action step repinned": (lambda w: step(w, "Publish Allure HTML to GitHub Pages").__setitem__("uses", "quokkify/gh-pages-subdir-action@v0"),
                                 "keep its pinned action"),
        "plugin step ungated": (lambda w: step(w, "Install pinned Pages publisher").__setitem__("if", "${{ steps.freshness.outputs.fresh == 'true' }}"),
                                "run only for its own publisher"),
        "plugin step runs for action": (lambda w: step(w, "Publish Allure HTML with the plugin command").__setitem__("if", "${{ steps.freshness.outputs.fresh == 'true' && steps.publication.outputs.fresh == 'true' && inputs.publisher == 'action' }}"),
                                        "run only for its own publisher"),
        "setup-node by tag": (lambda w: step(w, "Set up Node.js for the Pages publisher").__setitem__("uses", "actions/setup-node@v7"),
                              "setup-node must be pinned"),
        "install runs lifecycle scripts": (lambda w: step(w, "Install pinned Pages publisher").__setitem__("run", "npm ci"),
                                           "npm ci --ignore-scripts"),
        "install elsewhere": (lambda w: step(w, "Install pinned Pages publisher").__setitem__("working-directory", "tools/allure-gh-pages"),
                              "npm ci --ignore-scripts"),
        "install receives the token": (lambda w: step(w, "Install pinned Pages publisher").__setitem__("env", {"GITHUB_TOKEN": "${{ github.token }}"}),
                                       "npm ci --ignore-scripts"),
        "publication env gains a key": (lambda w: step(w, "Publish Allure HTML with the plugin command")["env"].__setitem__("EXTRA", "x"),
                                        "exactly GITHUB_TOKEN"),
        "publication env loses a key": (lambda w: step(w, "Publish Allure HTML with the plugin command")["env"].pop("DESTINATION_DIR"),
                                        "exactly GITHUB_TOKEN"),
        "publication interpolates": (lambda w: step(w, "Publish Allure HTML with the plugin command").__setitem__("run", '.toolkit/tools/allure-gh-pages/node_modules/.bin/allure-gh-pages publish "${{ inputs.pages-destination-directory }}" --dir "$DESTINATION_DIR"'),
                                     "expressions passed through env"),
        "publication destination from the event": (lambda w: step(w, "Publish Allure HTML with the plugin command")["env"].__setitem__("DESTINATION_DIR", "${{ github.event.workflow_run.head_branch }}"),
                                                   "exactly GITHUB_TOKEN"),
        "publication token from another secret": (lambda w: step(w, "Publish Allure HTML with the plugin command")["env"].__setitem__("GITHUB_TOKEN", "${{ secrets.OTHER }}"),
                                                  "exactly GITHUB_TOKEN"),
        "setup-node receives a token": (lambda w: step(w, "Set up Node.js for the Pages publisher").__setitem__("env", {"NODE_AUTH_TOKEN": "${{ github.token }}"}),
                                        "setup-node must be pinned"),
        "setup-node writes an npmrc": (lambda w: step(w, "Set up Node.js for the Pages publisher")["with"].__setitem__("registry-url", "https://registry.example.invalid"),
                                       "setup-node must be pinned"),
        "setup-node floats to a later major": (lambda w: step(w, "Set up Node.js for the Pages publisher")["with"].__setitem__("node-version", "24"),
                                               "setup-node must be pinned"),
        "setup-node caches": (lambda w: step(w, "Set up Node.js for the Pages publisher")["with"].__setitem__("package-manager-cache", True),
                              "setup-node must be pinned"),
        "setup-node moved after the recheck": (lambda w: w["jobs"]["pages"]["steps"].append(w["jobs"]["pages"]["steps"].pop(w["jobs"]["pages"]["steps"].index(step(w, "Set up Node.js for the Pages publisher")))),
                                               "between the downloaded report and the final freshness recheck"),
        "install moved after the recheck": (lambda w: w["jobs"]["pages"]["steps"].insert(-1, w["jobs"]["pages"]["steps"].pop(w["jobs"]["pages"]["steps"].index(step(w, "Install pinned Pages publisher")))),
                                            "between the downloaded report and the final freshness recheck"),
        "install waits for the recheck": (lambda w: step(w, "Install pinned Pages publisher").__setitem__("if", "${{ steps.freshness.outputs.fresh == 'true' && steps.publication.outputs.fresh == 'true' && inputs.publisher == 'plugin' }}"),
                                          "run only for its own publisher"),
        "extra step after the recheck": (lambda w: w["jobs"]["pages"]["steps"].append({"name": "Extra", "if": "${{ steps.freshness.outputs.fresh == 'true' && steps.publication.outputs.fresh == 'true' }}", "run": "true"}),
                                         "only the action and plugin publish steps"),
        "publication uses another binary": (lambda w: step(w, "Publish Allure HTML with the plugin command").__setitem__("run", 'npx allure-gh-pages publish "$PUBLISH_DIR" --dir "$DESTINATION_DIR"'),
                                            "pinned binary"),
    }
    with tempfile.TemporaryDirectory(prefix="allure-pages-probes-") as tmp:
        for label, (mutate, expected) in mutations.items():
            mutated = yaml.safe_load(yaml.safe_dump(parsed, sort_keys=False))
            mutate(mutated)
            fixture = Path(tmp) / f"pages-{len(errors)}-{len(label)}.yml"
            fixture.write_text(yaml.safe_dump(mutated, sort_keys=False), encoding="utf-8")
            if not any(expected in error for error in allure_pages_workflow_errors(fixture)):
                errors.append(f"Allure Pages publisher probe did not fail: {label}")
    return errors


def allure_publisher_negative_probes(path: Path) -> list[str]:
    """Prove trust checks fail when executable guards are removed or malformed."""
    errors: list[str] = []
    source = path.read_text()
    parsed = yaml.safe_load(source)
    # The canonical validator reports malformed shapes before this negative
    # probe driver runs.  Do not dereference those shapes while probing guards.
    jobs = parsed.get("jobs") if isinstance(parsed, dict) else None
    resolve = jobs.get("resolve") if isinstance(jobs, dict) else None
    steps = resolve.get("steps") if isinstance(resolve, dict) else None
    if not isinstance(steps, list) or any(not isinstance(step, dict) for step in steps):
        return errors
    generate_pin = next(
        (
            str(step.get("uses"))
            for job in (jobs or {}).values()
            if isinstance(job, dict)
            for step in (job.get("steps") or [])
            if isinstance(step, dict)
            and str(step.get("uses", "")).startswith(f"{GENERATE_REPORT_ACTION}@")
        ),
        f"{GENERATE_REPORT_ACTION}@" + "0" * 40,
    )
    required_by_job = {
        "generate": generate_pin,
        "resolve": (
            "No external Allure artifacts found",
            "External Allure artifact contract mismatch",
            'pull.user?.login === "dependabot[bot]"',
            "A newer source workflow run exists",
        ),
    }
    with tempfile.TemporaryDirectory(prefix="allure-validator-probes-", dir=ROOT) as tmp:
        probe_root = Path(tmp)
        for job_name, literals in required_by_job.items():
            for literal in (literals,) if isinstance(literals, str) else literals:
                mutated = source.replace(literal, "removed-trust-guard", 1)
                fixture = probe_root / f"missing-{job_name}-{len(errors)}.yml"
                fixture.write_text(mutated, encoding="utf-8")
                # The generate guard is reported by action name, since the pin it
                # carries is expected to move with every release bump.
                expected = GENERATE_REPORT_ACTION if literal == generate_pin else literal
                if not any(expected in error for error in allure_publisher_workflow_errors(fixture)):
                    errors.append(f"missing executable guard probe did not fail: {job_name}/{literal}")

        comment_only = source.replace(
            "A newer source workflow run exists",
            "removed-trust-guard",
            1,
        ) + "\n# A newer source workflow run exists\n"
        fixture = probe_root / "comment-only.yml"
        fixture.write_text(comment_only, encoding="utf-8")
        if not any(
            "A newer source workflow run exists" in error
            for error in allure_publisher_workflow_errors(fixture)
        ):
            errors.append("comment-only trust guard probe did not fail")

        # Each assertion must remain tied to the executable resolve step.  For
        # every marker, retain it only as a comment, in an unrelated step, or
        # below an unreachable branch; all three mutations must fail.
        resolve_markers = (
            "No external Allure artifacts found",
            "External Allure artifact contract mismatch",
            'pull.user?.login === "dependabot[bot]"',
            "A newer source workflow run exists",
        )
        for marker in resolve_markers:
            removed = source.replace(marker, "removed-trust-guard", 1)
            comment_fixture = probe_root / f"comment-{len(errors)}.yml"
            comment_fixture.write_text(removed + f"\n// {marker}\n", encoding="utf-8")
            if not allure_publisher_workflow_errors(comment_fixture):
                errors.append(f"comment-only trust guard probe did not fail: {marker}")

            unrelated = yaml.safe_load(removed)
            resolve = unrelated["jobs"]["resolve"]
            resolve["steps"].append(
                {
                    "name": "Unrelated marker text",
                    "uses": resolve["steps"][0]["uses"],
                    "with": {"script": f"core.info({marker!r});"},
                }
            )
            unrelated_fixture = probe_root / f"unrelated-{len(errors)}.yml"
            unrelated_fixture.write_text(yaml.safe_dump(unrelated, sort_keys=False), encoding="utf-8")
            if not allure_publisher_workflow_errors(unrelated_fixture):
                errors.append(f"unrelated-step trust guard probe did not fail: {marker}")

            dead = yaml.safe_load(removed)
            dead_script = dead["jobs"]["resolve"]["steps"][0]["with"]["script"]
            dead["jobs"]["resolve"]["steps"][0]["with"]["script"] = (
                dead_script + f"\nif (false) {{ core.info({marker!r}); }}\n"
            )
            dead_fixture = probe_root / f"dead-{len(errors)}.yml"
            dead_fixture.write_text(yaml.safe_dump(dead, sort_keys=False), encoding="utf-8")
            if not allure_publisher_workflow_errors(dead_fixture):
                errors.append(f"dead-branch trust guard probe did not fail: {marker}")

        # Regression guard: a dependency bump of the github-script pin must not
        # make the trust guards look absent (surfaced by PR #176).
        bumped = re.sub(
            r"(uses: actions/github-script@)[0-9a-f]{40}",
            r"\g<1>" + "0" * 40,
            source,
        )
        bumped_fixture = probe_root / "bumped-github-script.yml"
        bumped_fixture.write_text(bumped, encoding="utf-8")
        bumped_errors = [
            error for error in allure_publisher_workflow_errors(bumped_fixture)
            if "trust-boundary assertion" in error
        ]
        if bumped_errors:
            errors.append(
                "github-script pin bump probe lost trust guards: " + "; ".join(bumped_errors)
            )

        # Regression guard: the same must hold for the report builder pin, whose
        # bump broke this validator in PR #174.
        bumped_generate = re.sub(
            rf"(uses: {re.escape(GENERATE_REPORT_ACTION)}@)[0-9a-f]{{40}}",
            r"\g<1>" + "0" * 40,
            source,
        )
        bumped_generate_fixture = probe_root / "bumped-report-action.yml"
        bumped_generate_fixture.write_text(bumped_generate, encoding="utf-8")
        bumped_generate_errors = [
            error for error in allure_publisher_workflow_errors(bumped_generate_fixture)
            if "trust-boundary assertion" in error
        ]
        if bumped_generate_errors:
            errors.append(
                "report action pin bump probe lost trust guards: "
                + "; ".join(bumped_generate_errors)
            )

        parsed = yaml.safe_load(source)
        malformed_mutations = (
            ("null job", lambda workflow: workflow["jobs"].__setitem__("resolve", None), "resolve job must be a mapping"),
            ("scalar job", lambda workflow: workflow["jobs"].__setitem__("resolve", "invalid"), "resolve job must be a mapping"),
            ("null steps", lambda workflow: workflow["jobs"]["resolve"].__setitem__("steps", None), "resolve steps must be a list"),
            ("scalar steps", lambda workflow: workflow["jobs"]["resolve"].__setitem__("steps", "invalid"), "resolve steps must be a list"),
            ("null step item", lambda workflow: workflow["jobs"]["resolve"]["steps"].__setitem__(0, None), "resolve step 0 must be a mapping"),
            ("scalar step item", lambda workflow: workflow["jobs"]["resolve"]["steps"].__setitem__(0, "invalid"), "resolve step 0 must be a mapping"),
        )
        for mutation, apply_mutation, expected in malformed_mutations:
            malformed = json.loads(json.dumps(parsed))
            apply_mutation(malformed)
            fixture = probe_root / f"malformed-{len(errors)}.yml"
            fixture.write_text(yaml.safe_dump(malformed, sort_keys=False), encoding="utf-8")
            fixture_errors = allure_publisher_workflow_errors(fixture)
            if not any(expected in error for error in fixture_errors):
                errors.append(f"malformed workflow probe did not report {expected} ({mutation})")
    return errors


ALLURE_WORKFLOW = ROOT / ".github/workflows/allure-publisher-core.yml"
ALLURE_PAGES_WORKFLOW = ROOT / ".github/workflows/allure-pages.yml"
ERRORS.extend(allure_publisher_workflow_errors(ALLURE_WORKFLOW))
ERRORS.extend(allure_pages_workflow_errors(ALLURE_PAGES_WORKFLOW))
ERRORS.extend(allure_legacy_wrapper_errors(ROOT / ".github/workflows/allure-publisher.yml"))
ERRORS.extend(allure_pages_negative_probes(ALLURE_PAGES_WORKFLOW))
ERRORS.extend(allure_publisher_negative_probes(ALLURE_WORKFLOW))

secret_patterns = [
    r"ghp_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    "/ho" + r"me/[^/\s]+",
    r"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY",
]
for path in repository_files(ROOT, "*"):
    try:
        text = path.read_text()
    except UnicodeDecodeError:
        continue
    for pattern in secret_patterns:
        if re.search(pattern, text):
            ERRORS.append(f"{path.relative_to(ROOT)}: prohibited secret/personal-path pattern")

if ERRORS:
    print("\n".join("ERROR: " + e for e in ERRORS), file=sys.stderr)
    raise SystemExit(1)

check(
    not any("ci-kit.md" in str(entry) for entry in skip_if_exists),
    "docs/ci-kit.md must stay toolkit-owned so copier update refreshes it",
)
copier = shutil.which("copier")
check(copier is not None, "copier executable is required")
actionlint = shutil.which("actionlint")
check(actionlint is not None, "actionlint executable is required")
if ERRORS:
    print("\n".join("ERROR: " + e for e in ERRORS), file=sys.stderr)
    raise SystemExit(1)
assert copier is not None and actionlint is not None
with tempfile.TemporaryDirectory(prefix="project-toolkit-validation-") as tmp:
    tmp_path = Path(tmp)
    template_source = shutil.copytree(
        ROOT,
        tmp_path / "template-source",
        ignore=shutil.ignore_patterns(
            ".git", ".worktrees", ".ruff_cache", ".venv", "__pycache__", "*.pyc", "build", "dist", "node_modules"
        ),
    )
    run(["git", "init", "-q"], template_source)
    run(["git", "config", "user.email", "fixture@example.invalid"], template_source)
    run(["git", "config", "user.name", "Fixture"], template_source)
    run(["git", "config", "commit.gpgsign", "false"], template_source)
    run(["git", "config", "core.hooksPath", "/dev/null"], template_source)
    # Copier clones this repo by local path; see #470 and SUITE_GIT_CONFIG in scripts/run_test_suites.py.
    run(["git", "config", "maintenance.auto", "false"], template_source)
    run(["git", "add", "."], template_source)
    run(["git", "commit", "--no-verify", "-qm", "candidate template"], template_source)

    def copy_module(module: str, dest: Path, data: dict[str, object] | None = None, *, check_result: bool = True) -> subprocess.CompletedProcess[str]:
        """Render one module into dest with Copier, answers passed through a data file."""
        data_file = tmp_path / f"{dest.name}-{module}-data.yml"
        data_file.write_text(yaml.safe_dump(data or {}), encoding="utf-8")
        command = [
            copier, "copy", "--trust", "--defaults", "--vcs-ref", "HEAD",
            "-a", f".copier-answers.{module}.yml", "-d", f"module={module}",
            "--data-file", str(data_file), str(template_source), str(dest),
        ]
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        if check_result and result.returncode:
            ERRORS.append(f"copier render of module {module} failed: {(result.stderr or result.stdout).strip()}")
        return result

    for owned in ("/README.md", ".github/renovate.json"):
        check(
            owned in skip_if_exists,
            f"copier.yml must keep {owned} in _skip_if_exists so an update never "
            "overwrites a file the project owns",
        )

    # Every workflow a module scenario renders must pass actionlint.
    for scenario in sorted((template_source / "tests/scenarios/modules").glob("*.yml")):
        dest = tmp_path / f"scenario-{scenario.stem}"
        for module, answers in (yaml.safe_load(scenario.read_text()) or {}).items():
            copy_module(module, dest, answers)
        workflows = sorted((dest / ".github/workflows").glob("*.yml"))
        check(bool(workflows), f"{scenario.name}: no workflows rendered")
        for generated_workflow in workflows:
            run([actionlint, str(generated_workflow)])
        for name in PRETTIER_CHECKED_RENDERS:
            if (dest / name).is_file():
                GENERATED_PRETTIER_SAMPLES.append((f"{scenario.stem}-{Path(name).name}", (dest / name).read_text()))
        for name in ("README.md", "docs/ci-kit.md"):
            generated = dest / name
            check(generated.is_file(), f"{scenario.name}: core did not render {name}")
            if generated.is_file():
                text = generated.read_text()
                check(
                    not text.endswith("\n\n") and "{%" not in text and "{{" not in text,
                    f"{scenario.name}: {name} has unrendered Jinja or a trailing blank line",
                )

    renovate_cases: tuple[tuple[str, dict[str, object], str, list[str]], ...] = (
        ("renovate-default", {}, "quokkify/renovate-presets", ["default", "github-actions", "python"]),
        ("custom-renovate-all", {
            "renovate_config_repository": "acme/shared-renovate",
            "renovate_presets": ["default", "python", "javascript", "java", "docker", "github-actions"],
        }, "acme/shared-renovate", ["default", "python", "javascript", "java", "docker", "github-actions"]),
        ("custom-renovate-dotted-repo", {
            "renovate_config_repository": "acme/renovate.presets",
            "renovate_presets": ["default"],
        }, "acme/renovate.presets", ["default"]),
        ("custom-renovate-selected", {
            "renovate_config_repository": "acme/shared-renovate",
            "renovate_presets": ["default", "docker"],
        }, "acme/shared-renovate", ["default", "docker"]),
    )
    for label, data, repository, presets in renovate_cases:
        dest = tmp_path / label
        copy_module("renovate", dest, data)
        assert_generated_renovate_config(dest / ".github/renovate.json", renovate_extends(repository, presets), label)

    # Each refused value pairs a module with the answers its validator must reject.
    invalid_cases: list[tuple[str, str, dict[str, object]]] = []
    for invalid_value in (
        "https://github.com/acme/shared-renovate",
        "github>acme/shared-renovate",
        "ac.me/shared-renovate",
        "acme/shared-renovate//presets/base",
        "acme/shared-renovate#main",
        "acme /shared-renovate",
        "acme/../shared-renovate",
        "{{ acme }}/shared-renovate",
    ):
        invalid_cases.append(("renovate", f"renovate_config_repository={invalid_value}", {"renovate_config_repository": invalid_value}))
    for invalid_label, invalid_value in (
        ("unknown", ["default", "ruby"]),
        ("duplicate", ["default", "python", "python"]),
        ("empty", []),
        ("scalar-string", "default"),
        ("scalar-number", 1),
        ("map", {"default": True}),
    ):
        invalid_cases.append(("renovate", f"renovate_presets {invalid_label}", {"renovate_presets": invalid_value}))
    for invalid_label, invalid_value in (
        ("unsupported", ["actions", "cobol"]),
        ("duplicate", ["actions", "actions"]),
        ("scalar-string", "actions"),
        ("map", {"actions": True}),
        ("non-string-entry", ["actions", 1]),
    ):
        invalid_cases.append(("security", f"codeql_languages {invalid_label}", {"codeql": True, "codeql_languages": invalid_value}))
    invalid_cases.append(("release", "release_flow release-please", {"release_flow": "release-please"}))
    invalid_cases.append(("release", "release_types empty", {"release_types": []}))
    for invalid_label, invalid_url in (
        ("http", "http://owner.github.io/repository"),
        ("trailing-slash", "https://owner.github.io/repository/"),
        ("query", "https://owner.github.io/repository?ref=main"),
        ("template", "https://{{ owner }}.github.io/repository"),
    ):
        invalid_cases.append(("allure", f"allure_pages_url {invalid_label}", {"allure_publish_pages": True, "allure_pages_url": invalid_url}))
    for invalid_label, invalid_publisher in (("unknown", "npm"), ("wrong-case", "Plugin"), ("empty", "")):
        invalid_cases.append(("allure", f"allure_pages_publisher {invalid_label}", {"allure_publish_pages": True, "allure_pages_url": "https://owner.github.io/repository", "allure_pages_publisher": invalid_publisher}))
    for invalid_label, invalid_keep in (("negative", -1), ("over-limit", 501), ("text", "many")):
        invalid_cases.append(("allure", f"allure_pages_keep {invalid_label}", {"allure_publish_pages": True, "allure_pages_url": "https://owner.github.io/repository", "allure_pages_keep": invalid_keep}))
    for invalid_label, field, invalid_value in (
        ("workflow-path-traversal", "allure_external_workflow_path", "../test.yml"),
        ("artifact-prefix-glob", "allure_external_artifact_prefix", "allure-*"),
        ("minimum-zero", "allure_external_artifact_min_count", 0),
        ("minimum-over-limit", "allure_external_artifact_min_count", 51),
        ("maximum-over-limit", "allure_external_artifact_max_count", 51),
        ("maximum-below-minimum", "allure_external_artifact_max_count", 1),
        ("categories-traversal", "allure_categories_file", "../categories.json"),
    ):
        external_data: dict[str, object] = {
            "allure_source": "external",
            "allure_external_workflow_name": "Run tests",
            "allure_external_workflow_path": ".github/workflows/test.yml",
            "allure_external_artifact_prefix": "allure-results-",
            "allure_external_artifact_min_count": 2,
            "allure_external_artifact_max_count": 7,
        }
        external_data[field] = invalid_value
        invalid_cases.append(("allure", f"external Allure {invalid_label}", external_data))
    for index, (module, label, data) in enumerate(invalid_cases):
        result = copy_module(module, tmp_path / f"invalid-{index}", data, check_result=False)
        check(result.returncode != 0, f"{module}: invalid value accepted: {label}")

check(
    any("flow: branch\n" in content for _, content in GENERATED_PRETTIER_SAMPLES),
    "no module scenario renders a branch-flow release declaration, so Prettier never checks one",
)

# Consumers run formatters over generated files. A file the template emits in a
# shape no formatter agrees with fails their checks on every template update, so
# hold the generated Renovate config, the project guide and the release
# declaration to Prettier's default profile.
if GENERATED_RENOVATE_CONFIGS or GENERATED_PRETTIER_SAMPLES:
    if shutil.which("npx") is None:
        print("npx unavailable: skipping Prettier check for generated files")
    else:
        with tempfile.TemporaryDirectory(prefix="render-prettier-") as prettier_dir:
            samples = []
            for file_name, content in (
                *((f"{label}.json", content) for label, content in GENERATED_RENOVATE_CONFIGS),
                *GENERATED_PRETTIER_SAMPLES,
            ):
                sample = Path(prettier_dir) / file_name
                sample.write_text(content, encoding="utf-8")
                samples.append(str(sample))
            prettier = subprocess.run(
                ["npx", "--yes", "prettier@3.9.6", "--check", *samples],
                text=True,
                capture_output=True,
                check=False,
            )
            check(
                prettier.returncode == 0,
                "generated files are not Prettier-formatted: "
                + (prettier.stderr or prettier.stdout).strip(),
            )

# The runner discovers suites and marks their child environment so tests that
# invoke this validator do not recursively start the suite runner again.
if not ARGS.skip_suites:
    run([sys.executable, "scripts/run_test_suites.py"])

if not ARGS.static:
    fixture_commands = (
        ("Python", validate_python_fixture),
        ("Node.js", lambda: run(["node", "scripts/validate_node_fixture.mjs"])),
        ("Java", lambda: run(["bash", "scripts/validate_java_fixture.sh"])),
    )
    for language, validate_fixture in fixture_commands:
        try:
            validate_fixture()
        except (OSError, subprocess.CalledProcessError) as exc:
            ERRORS.append(f"{language} fixture validation failed: {exc}")
if ERRORS:
    print("\n".join("ERROR: " + e for e in ERRORS), file=sys.stderr)
    raise SystemExit(1)
print("static validation: OK" if ARGS.static else "validation: OK")
