"""Local preview of the PR contract. Keep the workflow authoritative during comparison."""

import re
from typing import Any

TYPES = ("feat", "fix", "perf", "revert", "refactor", "docs", "test", "ci", "chore", "build", "style", "deps")
TITLE = re.compile(r"(?P<type>[a-z]+)\((?P<scope>[^()\s][^()]*)\)(?P<bang>!)?: (?P<subject>\S.*)")
WAIVERS = {"release-notes: internal", "release-notes: title-only"}
HEADINGS = {
    "release note": "release note", "release notes": "release note", "highlight": "release note", "usage example": "usage example",
    "migration": "migration", "breaking change": "migration", "breaking changes": "migration",
}
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")


def sections(body):
    """The published level-2 sections, the same way the release-notes helper reads them."""
    found, seen, current, fence = {}, set(), None, None
    for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        match = FENCE.match(line)
        if match or fence is not None:
            if match:
                marker = match.group(1)
                if fence is None:
                    fence = (marker[0], len(marker))
                elif marker[0] == fence[0] and len(marker) >= fence[1]:
                    fence = None
            if current is not None:
                found[current] += line + "\n"
            continue
        heading = re.match(r"^##[ \t]+([^#].*?)[ \t]*$", line)
        if heading:
            name = heading.group(1).strip().casefold()
            current = HEADINGS.get(name) if name not in seen else None
            seen.add(name)
            if current is not None:
                found[current] = found.get(current, "") + "\n"
            continue
        if current is not None:
            found[current] += line + "\n"
    cleaned = {key: re.sub(r"<!--[\s\S]*?-->", "", value).strip() for key, value in found.items()}
    return {key: value for key, value in cleaned.items() if value}


def prose(value):
    """The lines of a section outside fenced and indented code."""
    kept, fence = [], None
    for line in value.split("\n"):
        match = FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            continue
        if fence is None and not line.startswith(("    ", "\t")):
            kept.append(line)
    return "\n".join(kept)


TECHNICAL = re.compile(
    r"\b[\w./-]+\.(?:py|ya?ml|java|kt|js|ts|md|json|gradle|sh|toml)\b"
    r"|\w\(\)|\b[a-z]+_[a-z0-9_]+\b|\b[a-z]+[A-Z]\w*\b"
)


def unsafe(value: str) -> bool:
    text = prose(value)
    return bool(
        re.search(r"</?(?:details|summary)", value, re.IGNORECASE)
        or "<!--" in text
        or re.search(r"(?m)^ {0,3}#{1,6}(?:[ \t]|$)", text)
        or re.search(r"(?m)^ {0,3}(?:-{3,}|={3,})[ \t]*$", text)
    )


def evaluate(event: dict[str, Any], *, enforce: bool = False) -> dict[str, Any]:
    pr = event.get("pull_request") if isinstance(event, dict) else None
    if not isinstance(pr, dict) or not isinstance(pr.get("title"), str):
        raise ValueError("expected a pull request title")
    user = pr.get("user") or {}
    labels = pr.get("labels") or []
    if not isinstance(user, dict) or not isinstance(labels, list):
        raise ValueError("invalid author or labels")
    if user.get("type") == "Bot" or str(user.get("login")).endswith("[bot]"):
        return {"verdict": "skip", "skipped": "bot", "findings": []}

    title = " ".join(pr["title"].split())
    match = TITLE.fullmatch(title)
    errors, warnings, notices = [], [], []
    if not match or match["type"] not in TYPES:
        errors.append("PR title")
    else:
        found = sections(str(pr.get("body") or ""))
        note = found.get("release note", "")
        waived = any(str(label.get("name")) in WAIVERS for label in labels if isinstance(label, dict))
        if not note and not waived:
            if match["type"] in ("feat", "perf") or match["bang"]:
                errors.append("Release note missing")
            elif match["type"] == "fix":
                notices.append("Release note suggested")
        if match["bang"] and "migration" not in found:
            errors.append("Migration missing")
        if len(title) > 72:
            warnings.append("Long title")
        if TECHNICAL.search(match["subject"]):
            warnings.append("Technical title")
        if len(" ".join(note.split())) > 300 or "\n\n" in note or re.search(r"(?m)^\s*(?:[-*+]|\d+\.)\s", note):
            warnings.append("Long release note")
        warnings.extend("Unsafe markup" for value in found.values() if unsafe(value))

    groups = (("error" if enforce else "warning", errors), ("warning", warnings), ("notice", notices))
    return {
        "verdict": "fail" if errors and enforce else "pass",
        "skipped": None,
        "findings": [{"severity": level, "title": name} for level, names in groups for name in names],
    }
