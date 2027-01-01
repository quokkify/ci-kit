from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections import Counter
from pathlib import Path

import yaml

STEP_RENDERER = "scripts/render-workflow-steps.mjs"
# The generated steps. scripts/render-workflow-steps.mjs reads the same file.
STEP_LIST = "scripts/workflow-steps.json"
WORKFLOWS = ".github/workflows"


def repository_files(root: Path, *patterns: str) -> list[Path]:
    """List the checkout's own files, without Git metadata, installed npm dependencies and Turborepo output."""
    return sorted(
        path for pattern in patterns for path in root.rglob(pattern)
        if path.is_file() and not {".git", ".turbo", "node_modules"}.intersection(path.relative_to(root).parts)
    )


# Runtime dependencies of pyproject.toml that no release command uses.
FLEET_ONLY_DEPENDENCIES = {"copier"}


def _lock_lines(text: str) -> list[str]:
    """Return the lines of a lock as pip reads them: continuations joined, comments and blank lines gone."""
    lines: list[str] = []
    pending = ""
    for line in text.splitlines():
        comment = re.match(r"\s*#", line)
        if line.endswith("\\") and not comment:
            pending += line.strip("\\")
            continue
        lines.append(pending + (f" {line}" if comment else line))
        pending = ""
    lines.append(pending)
    return [bare for line in lines if (bare := " ".join(re.sub(r"(^|\s+)#.*$", "", line).split()))]


def release_lock_errors(root: Path) -> list[str]:
    """Require the release lock to be a part of the fleet lock and release.in to pin what it must.

    That this part is enough for the release commands is checked by tests/test_release_install.py.
    """
    errors: list[str] = []
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        pins = (root / "requirements/release.in").read_text(encoding="utf-8").split()
        release = _lock_lines((root / "requirements/release.lock").read_text(encoding="utf-8"))
        fleet = _lock_lines((root / "requirements/fleet.lock").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return [f"requirements/release.lock: cannot check the release lock: {exc}"]

    needed = [
        pin for pin in project["project"]["dependencies"] if pin.split("==")[0].lower() not in FLEET_ONLY_DEPENDENCIES
    ]
    if sorted(pins) != sorted(needed):
        errors.append(
            "requirements/release.in must pin exactly the pyproject.toml runtime dependencies "
            f"without {', '.join(sorted(FLEET_ONLY_DEPENDENCIES))}: {sorted(needed)}, not {sorted(pins)}"
        )
    blocks = {line for line in fleet if re.match(r"[A-Za-z0-9][\w.-]*==", line)}
    for line in release:
        if line not in blocks:
            errors.append(
                f"requirements/release.lock: {line.split(' --hash')[0]!r} is not in requirements/fleet.lock "
                "with the same version, marker and hashes"
            )
    for pin in pins:
        name, _, version = pin.partition("==")
        if not any(line.startswith(f"{name.lower()}=={version} ") for line in release):
            errors.append(f"requirements/release.lock: does not contain {name.lower()}=={version}; regenerate it")
    return errors


def load_yaml_or_error(path: Path, errors: list[str], label: str) -> object | None:
    """Load YAML and record a validation error instead of raising."""
    try:
        return yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        errors.append(f"{label}: YAML parse failed: {exc}")
        return None


def action_reference_errors(text: str, label: str, *, require_toolkit_pin: bool = False) -> list[str]:
    """Check immutable action refs while accepting legacy toolkit release tags."""
    errors: list[str] = []
    uses = re.compile(r"^\s*(?:-\s+)?uses:\s*([^\s#]+)(?:[ \t]+#([^\n]*))?", re.MULTILINE)
    for match in uses.finditer(text):
        use = match[1].strip("\"'")
        if use.startswith("./"):
            continue
        target, sep, ref = use.rpartition("@")
        if not sep:
            errors.append(f"{label}: action without ref: {use}")
            continue
        toolkit = target.startswith(("quokkify/ci-kit/.github/workflows/", "quokkify/ci-kit/actions/"))
        digest = bool(re.fullmatch(r"[0-9a-f]{40}", ref))
        release = bool(re.fullmatch(r"v\d+\.\d+\.\d+", (match[2] or "").strip()))
        if toolkit:
            legacy_tag = bool(re.fullmatch(r"v\d+\.\d+\.\d+", ref))
            if not ((digest and release) or (legacy_tag and not require_toolkit_pin)):
                errors.append(f"{label}: toolkit reference requires a full SHA with # vMAJOR.MINOR.PATCH" +
                              ("" if require_toolkit_pin else " or an exact release tag") + f": {use}")
        elif not digest:
            errors.append(f"{label}: external action is not SHA-pinned: {use}")
    return errors


def generated_step_errors(root: Path) -> list[str]:
    """Check the generated workflow steps against their sources without Node.js.

    scripts/render-workflow-steps.mjs writes each script: a header with the list of its source files,
    one SHA-256 of them and one of the code below, then that code. The whole header has to be as
    generated, so that no other line can hide among its comments. Each workflow holds as many
    generated scripts as the list names for it. The rest of the workflow is not checked.
    """
    try:
        steps = json.loads((root / STEP_LIST).read_text(encoding="utf-8"))
        entries = [(step["workflow"], step["step"], step["entry"]) for step in steps]
        # GitHub runs only the files directly in this folder, so only they are searched for scripts.
        elsewhere = [label for label, _, _ in entries
                     if Path(label).parent != Path(WORKFLOWS) or Path(label).suffix not in (".yml", ".yaml")]
        if any(len(step) != 3 for step in steps):
            return [f"{STEP_LIST}: an entry has only the keys workflow, step and entry"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [f"{STEP_LIST}: cannot be read: {error!r}"]
    # An empty list would check nothing.
    if not entries:
        return [f"{STEP_LIST}: names no step"]
    if elsewhere:
        return [f"{STEP_LIST}: not a workflow file in {WORKFLOWS}: {', '.join(elsewhere)}"]
    problems = {(label, name): problem for label, name, entry in entries
                if (problem := _generated_step_problem(root, label, name, entry))}
    errors = [f"{label}: step {name!r} {problem}. Run node {STEP_RENDERER}"
              for (label, name), problem in problems.items()]
    failed = {label for label, _ in problems}
    expected = Counter(label for label, _ in {(label, name) for label, name, _ in entries})
    for path in sorted(path for pattern in ("*.yml", "*.yaml") for path in (root / WORKFLOWS).glob(pattern)):
        label = path.relative_to(root).as_posix()
        found = path.read_bytes().decode(errors="replace").count(f"Generated by {STEP_RENDERER}")
        if label not in failed and found != expected[label]:
            errors.append(f"{label}: has {found} generated scripts and {expected[label]} entries in {STEP_LIST}. "
                          f"Correct the list, then run node {STEP_RENDERER}")
    return errors


def _text_holds_block(workflow: str, name: str, block: str) -> bool:
    """Whether the step that the generator finds by its text is the one with this parsed script."""
    lines = workflow.split("\n")
    named = [index for index, line in enumerate(lines) if line.lstrip(" ") == f"- name: {name}"]
    if len(named) != 1:
        return False
    keys = len(lines[named[0]]) - len(lines[named[0]].lstrip(" ")) + 2
    try:
        run = lines.index(f"{' ' * keys}run: |", named[0])
    except ValueError:
        return False
    indented = "\n".join(" " * (keys + 2) + line if line else "" for line in block.split("\n"))
    return "\n".join(lines[run + 1:]).startswith(indented)


def _generated_step_problem(root: Path, label: str, name: str, entry: str) -> str | None:
    try:
        text = (root / label).read_bytes().decode()
        # The parsed value is what the runner runs, whatever the text of the workflow looks like.
        workflow = yaml.safe_load(text)
        runs = [step.get("run") for job in workflow["jobs"].values()
                for step in job.get("steps", []) if step.get("name") == name]
        if len(runs) != 1 or not isinstance(runs[0], str):
            return "must appear once, with a script block"
        block = runs[0]
        # The runner would evaluate it with text of the pull request.
        if "${{" in block:
            return "contains an Actions expression"
        lines = block.split("\n")
        names = []
        for line in lines[1:]:
            if not line.startswith("// source: "):
                break
            names.append(line.removeprefix("// source: "))
        if entry not in names or STEP_RENDERER not in names:
            return f"is not generated from {entry}"
        sources = hashlib.sha256()
        for source in names:
            sources.update(source.encode() + b"\0" + (root / source).read_bytes() + b"\0")
        script = "\n".join(lines[len(names) + 3:])
        header = "".join(f"{line}\n" for line in (
            f"// Generated by {STEP_RENDERER}. Do not edit: change a source and run it again.",
            *(f"// source: {source}" for source in names),
            f"// sources sha256: {sources.hexdigest()}",
            f"// script sha256: {hashlib.sha256(script.encode()).hexdigest()}",
        ))
        if block != header + script:
            return "was edited by hand or is older than its sources"
        if not _text_holds_block(text, name, block):
            return f'runs another script than the one under the text "- name: {name}"'
    except (OSError, ValueError, yaml.YAMLError, AttributeError, KeyError, TypeError) as error:
        return f"cannot be verified: {error}"
    return None
