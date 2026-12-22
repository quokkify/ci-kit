from __future__ import annotations

import hashlib
import re
from pathlib import Path

import yaml


def repository_files(root: Path, *patterns: str) -> list[Path]:
    """List the checkout's own files, without Git metadata, installed npm dependencies and Turborepo output."""
    return sorted(
        path for pattern in patterns for path in root.rglob(pattern)
        if path.is_file() and not {".git", ".turbo", "node_modules"}.intersection(path.relative_to(root).parts)
    )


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


def pr_contract_errors(root: Path) -> list[str]:
    """Check the generated PR contract workflow against its sources without Node.js.

    scripts/render-pr-contract.mjs writes the template with the script in place of its marker. The script
    starts with the list of its source files, one SHA-256 of them and one of the code below.
    """
    label = ".github/workflows/pr-contract.yml"
    repair = "Run node scripts/render-pr-contract.mjs"
    indent = " " * 10
    try:
        workflow = (root / label).read_text(encoding="utf-8")
        template = (root / "scripts/pr_contract.yml.in").read_text(encoding="utf-8")
        prefix, marker, suffix = template.partition(f"{indent}@PR_CONTRACT@\n")
        if not marker or not workflow.startswith(prefix) or not workflow.endswith(suffix):
            return [f"{label}: does not match its template. {repair}"]
        lines = workflow[len(prefix):len(workflow) - len(suffix)].split("\n")
        if any(line and not line.startswith(indent) for line in lines):
            return [f"{label}: the script is not indented as generated. {repair}"]
        block = "\n".join(line[len(indent):] for line in lines)
        header, found, script = block.partition("// script sha256: ")
        digest, _, script = script.partition("\n")
        if not found or hashlib.sha256(script.encode()).hexdigest() != digest:
            return [f"{label}: the script was edited by hand. {repair}"]
        sources = hashlib.sha256()
        for name in re.findall(r"(?m)^// source: (.+)$", header):
            sources.update(name.encode() + b"\0" + (root / name).read_bytes() + b"\0")
        if f"// sources sha256: {sources.hexdigest()}\n" not in header:
            return [f"{label}: is older than its sources. {repair}"]
    except (OSError, UnicodeDecodeError) as error:
        return [f"{label}: cannot be verified: {error}. {repair}"]
    return []
