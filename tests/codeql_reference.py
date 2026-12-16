"""Language planning and a read-only reference selector for snapshot replay."""
from __future__ import annotations

from collections.abc import Collection

# Preserve the order of the existing ci-kit plan output.
CODEQL_LANGUAGES = {"python": "python", "node": "javascript-typescript", "java": "java-kotlin"}


def planned_languages(discovered: Collection[str]) -> list[str]:
    return ["actions", *(language for module, language in CODEQL_LANGUAGES.items() if module in discovered)]


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _languages(snapshot: dict | None) -> list[str]:
    if not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != 1:
        raise ValueError("Missing or unsupported plan snapshot")
    modules = snapshot.get("discovered_modules")
    if not _strings(modules) or not _strings(snapshot.get("modules")) or not set(snapshot["modules"]) <= set(modules):
        raise ValueError("Invalid module discovery")
    expected = planned_languages(modules)
    if snapshot.get("codeql") != expected:
        raise ValueError("Inconsistent CodeQL languages")
    return expected


def select_languages(
    *, override: list[str], head: dict | None, base_required: bool, base: dict | None, absent: list[str],
) -> list[str]:
    """Mirror the workflow decision. Only explicit absence can drop a base-only language."""
    if not _strings(override):
        raise ValueError("Invalid override")
    if override:
        return list(override)
    if not isinstance(base_required, bool) or not _strings(absent) or not set(absent) <= set(CODEQL_LANGUAGES.values()):
        raise ValueError("Invalid source evidence or base requirement")
    selected = _languages(head)
    if base_required:
        for language in _languages(base):
            if language not in selected and language not in absent:
                selected.append(language)
    return selected
