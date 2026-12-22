from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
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


# The distribution behind each third-party import that a release command may use.
IMPORT_DISTRIBUTIONS = {"copier": "copier", "jsonschema": "jsonschema", "yaml": "pyyaml"}


def _imported_names(tree: ast.Module, package: list[str], only_release_functions: bool) -> list[str]:
    """Return the dotted names a module imports; `from a import b` also gives `a.b`, which may be a module."""
    names: list[str] = []
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            names.extend([module, *(f"{module}.{alias.name}" for alias in node.names)])
        elif (only_release_functions and isinstance(node, ast.FunctionDef)
                and "release" not in node.name and node.name != "main"):
            continue
        pending.extend(ast.iter_child_nodes(node))
    return names


def release_imports(root: Path) -> dict[str, str]:
    """Map each third-party module that the release commands import to a file that imports it.

    The walk starts at the CLI, the release package and the renderer and follows every ci_kit import,
    lazy ones too. In cli.py a lazy import counts only in `main` and in the functions named for release.
    """
    tools = root / "tools"
    cli = tools / "ci_kit/cli.py"
    pending = [cli, tools / "ci_kit/__init__.py", root / "scripts/enrich_release_notes.py",
               *sorted((tools / "ci_kit/release").glob("*.py"))]
    seen: set[Path] = set()
    third_party: dict[str, str] = {}
    while pending:
        path = pending.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        package = list(path.relative_to(tools).parts[:-1]) if path.is_relative_to(tools) else []
        for name in _imported_names(ast.parse(path.read_text(encoding="utf-8")), package, path == cli):
            parts = name.split(".")
            if parts[0] == "ci_kit":
                for end in range(1, len(parts) + 1):
                    target = tools.joinpath(*parts[:end])
                    pending.extend([target.with_suffix(".py"), target / "__init__.py"])
            elif parts[0] not in sys.stdlib_module_names:
                third_party.setdefault(parts[0], path.relative_to(root).as_posix())
    return third_party


def _locked_versions(text: str) -> dict[str, set[str]]:
    """Map each package of a lock to its `version ; marker` texts."""
    versions: dict[str, set[str]] = {}
    for name, version in re.findall(r"^([A-Za-z0-9][\w.-]*)==([^\\\n]+)", text, re.MULTILINE):
        versions.setdefault(name.lower(), set()).add(version.strip())
    return versions


def release_lock_errors(root: Path) -> list[str]:
    """Require the release lock to hold what the release commands import, at the fleet lock's versions."""
    errors: list[str] = []
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        pins = (root / "requirements/release.in").read_text(encoding="utf-8").split()
        release = _locked_versions((root / "requirements/release.lock").read_text(encoding="utf-8"))
        fleet = _locked_versions((root / "requirements/fleet.lock").read_text(encoding="utf-8"))
        imports = release_imports(root)
    except (OSError, UnicodeDecodeError, SyntaxError, tomllib.TOMLDecodeError) as exc:
        return [f"requirements/release.lock: cannot check the release lock: {exc}"]

    dependencies = {pin.split("==")[0].lower(): pin for pin in project["project"]["dependencies"]}
    needed: list[str] = []
    for module, path in sorted(imports.items()):
        pin = dependencies.get(IMPORT_DISTRIBUTIONS.get(module, ""))
        if pin is None or pin not in pins:
            errors.append(f"{path} imports {module}, which the release lock does not contain")
        if pin is not None:
            needed.append(pin)
    if sorted(pins) != sorted(needed):
        errors.append(
            "requirements/release.in must pin exactly the pyproject.toml runtime dependencies "
            f"that the release commands import: {sorted(needed)}, not {sorted(pins)}"
        )
    for pin in pins:
        name, _, version = pin.partition("==")
        if version not in release.get(name.lower(), set()):
            errors.append(f"requirements/release.lock: does not contain {name.lower()}=={version}; regenerate it")
    for name in sorted(release.keys() & fleet.keys()):
        if release[name] != fleet[name]:
            errors.append(
                f"requirements/release.lock: {name} must have the same version as in requirements/fleet.lock, "
                f"{sorted(fleet[name])}, not {sorted(release[name])}"
            )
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
