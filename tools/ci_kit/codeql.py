"""Read-only CodeQL language selection for a checkout and optional local base commit."""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Collection
from pathlib import Path

from .plan import ANSWERS_RE, discover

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
    if not _strings(modules):
        raise ValueError("Invalid module discovery")
    expected = planned_languages(modules)
    if snapshot.get("codeql") != expected:
        raise ValueError("Inconsistent CodeQL languages")
    return expected


def _projection(modules: Collection[str]) -> dict:
    """Only discovery affects selection, including modules that failed validation."""
    return {"schema_version": 1, "discovered_modules": sorted(modules), "codeql": planned_languages(modules)}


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


# CodeQL fails a language without source, so a language only the base commit
# declares is skipped when the pull request has none of the files CodeQL would
# read for it; this exists only so removing a module with all its code stays
# mergeable. When in doubt it is analyzed. File types are those of CodeQL 2.27.4
# (the bundle of the pinned codeql-action, src/defaults.json): FileType JS,
# TYPESCRIPT and HTML in
# javascript/extractor/src/com/semmle/js/extractor/FileExtractor.java,
# PY_EXTENSIONS in python/extractor/semmle/util.py plus .pyi stubs, and .java
# for Java with `build-mode: none`.
SOURCE_SUFFIXES = {
    "python": (".py", ".pyw", ".pyi"),
    "javascript-typescript": (
        ".js", ".jsx", ".mjs", ".cjs", ".es6", ".es", ".xsjs", ".xsjslib",
        ".ts", ".tsx", ".mts", ".cts",
        ".htm", ".html", ".xhtm", ".xhtml", ".vue", ".hbs", ".ejs", ".njk", ".erb", ".jsp", ".dot",
    ),
    "java-kotlin": (".java",),
}
# Extension-less scripts: the JavaScript extractor reads those whose shebang
# matches FileExtractor.JS_INVOCATION; Python scripts are treated the same way.
SHEBANGS = {
    "python": re.compile(rb"\bpython[0-9.]*\b"),
    "javascript-typescript": re.compile(rb"\b(node(js)?|bun|tsx)\b"),
}


def _git(repo: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), *args], input=stdin, check=True, capture_output=True,
    ).stdout


def _first_lines(repo, entries):
    """The first line of each extension-less regular file, read from the git index."""
    oids = [oid for mode, oid, name in entries if mode in ("100644", "100755") and not os.path.splitext(os.path.basename(name))[1]]
    if not oids:
        return []
    data = _git(repo, "cat-file", "--batch", stdin="".join(f"{oid}\n" for oid in oids).encode())
    lines, position = [], 0
    while position < len(data):
        header_end = data.index(b"\n", position)
        size = int(data[position:header_end].split()[2])
        content = data[header_end + 1:header_end + 1 + size]
        lines.append(content.split(b"\n", 1)[0])
        position = header_end + 1 + size + 1
    return lines


def _has_source(language, entries, shebang_lines):
    suffixes = SOURCE_SUFFIXES.get(language)
    if suffixes is None:
        return True
    if any(name.lower().endswith(suffixes) for _, _, name in entries):
        return True
    pattern = SHEBANGS.get(language)
    return bool(pattern) and any(line.startswith(b"#!") and pattern.search(line) for line in shebang_lines)


def _base_modules(repo: Path, sha: str) -> set[str]:
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise ValueError("Expected a full base commit SHA")
    _git(repo, "cat-file", "-e", f"{sha}^{{commit}}")
    modules = set()
    # Mirror the workflow's two non-recursive listings. Only blob names matter.
    for location in (".", ".ci/modules/"):
        for record in _git(repo, "ls-tree", "-z", sha, "--", location).split(b"\0"):
            if not record:
                continue
            meta, name = record.decode("utf-8", "surrogateescape").split("\t", 1)
            if meta.split()[1] != "blob":
                continue
            if match := ANSWERS_RE.fullmatch(name):
                modules.add(match[1])
            elif re.fullmatch(r"\.ci/modules/[^/]+\.yml", name):
                modules.add(Path(name).stem)
    return modules


def _absent(repo: Path, candidates: list[str]) -> list[str]:
    if not candidates:
        return []
    entries = []
    for record in _git(repo, "ls-files", "-s", "-z").decode("utf-8", "surrogateescape").split("\0"):
        if record:
            meta, _, name = record.partition("\t")
            mode, oid, _ = meta.split()
            entries.append((mode, oid, name))
    lines = _first_lines(repo, entries)
    return [language for language in candidates if not _has_source(language, entries, lines)]


def checkout_languages(repo: Path, base_sha: str | None, override: list[str]) -> list[str]:
    if override:
        return select_languages(override=override, head=None, base_required=False, base=None, absent=[])
    if not repo.is_dir():
        raise ValueError("Missing checkout")
    head = _projection(set().union(*discover(repo)))
    base = _projection(_base_modules(repo, base_sha)) if base_sha is not None else None
    candidates = [lang for lang in base["codeql"] if lang not in head["codeql"]] if base else []
    return select_languages(
        override=override, head=head, base_required=base_sha is not None, base=base, absent=_absent(repo, candidates),
    )
