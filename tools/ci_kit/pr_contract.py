"""Shared PR contract rules and diagnostics for the CLI and reusable workflow."""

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


def markup_problems(value: str) -> list[str]:
    text = prose(value)
    problems = []
    if re.search(r"<\/?(?:details|summary)", value, re.IGNORECASE):
        problems.append("<details>/<summary> markup")
    if "<!--" in text:
        problems.append("an HTML comment without its closing -->")
    if re.search(r"(?m)^ {0,3}#{1,6}(?:[ \t]|$)", text) or re.search(r"(?m)^ {0,3}(?:-{3,}|={3,})[ \t]*$", text):
        problems.append("a heading or --- / === line")
    return problems


def unsafe(value: str) -> bool:
    return bool(markup_problems(value))


def check(event):
    """Return (errors, warnings, notices, skipped reason) for one pull_request event."""
    pr = event.get("pull_request") or {}
    title = " ".join(str(pr.get("title") or "").split())
    body = str(pr.get("body") or "")
    labels = {str(label.get("name", "")) for label in pr.get("labels") or [] if isinstance(label, dict)}
    user = pr.get("user") or {}
    login = str(user.get("login") or "")
    # Exempt by author identity only: anyone can name a fork branch renovate/x,
    # but only GitHub Apps get the Bot type and a "[bot]" login.
    if user.get("type") == "Bot" or login.endswith("[bot]"):
        return [], [], [], f"bot pull request ({login})"
    errors, warnings, notices = [], [], []
    match = TITLE.fullmatch(title)
    if not match or match.group("type") not in TYPES:
        errors.append((
            "PR title",
            f"The title {title!r} is not `type(scope): summary`. Rename the PR to, for example:\n\n"
            "fix(allure): fail component mode instead of publishing an empty report\n\n"
            f"type is one of: {', '.join(TYPES)}. The scope is required; add `!` before the colon for a "
            "breaking change. The title is the release-note headline: say what the user notices, "
            "not which files changed. Editing the PR re-runs this check.",
        ))
        return errors, warnings, notices, None
    kind, breaking = match.group("type"), bool(match.group("bang"))
    found = sections(body)
    waived = labels & WAIVERS
    if (kind in ("feat", "perf") or breaking) and "release note" not in found and not waived:
        errors.append((
            "Release note missing",
            f"{kind}{'!' if breaking else ''} PRs are published in the release notes. Add to the PR body:\n\n"
            "## Release note\n\n"
            "<one paragraph, at most 300 characters, for users: what they can do now or what was broken, "
            "plus the input, flag or step to use>\n\n"
            "If the title already says everything, add the label \"release-notes: title-only\". If only "
            "maintainers notice this change, use a maintainer type (chore, ci, refactor, ...) or add the "
            "label \"release-notes: internal\". Editing the PR re-runs this check.",
        ))
    elif kind == "fix" and "release note" not in found and not waived:
        notices.append((
            "Release note suggested",
            "This fix is published with its title only. To tell users what was broken and how it showed, "
            "add a `## Release note` paragraph to the PR body.",
        ))
    if breaking and "migration" not in found:
        errors.append((
            "Migration missing",
            "A `!` title marks a breaking change. Add to the PR body:\n\n"
            "## Migration\n\n"
            "1. <first step users must take when upgrading>\n"
            "2. <next step>\n\n"
            "If users need to do nothing, the change is not breaking: remove the `!` from the title.",
        ))
    if len(title) > 72:
        warnings.append(("Long title", f"The title has {len(title)} characters; keep it at most 72."))
    subject = match.group("subject")
    if TECHNICAL.search(subject):
        warnings.append((
            "Technical title",
            "The title names a file, function or identifier. Describe what the user notices instead.",
        ))
    note = found.get("release note", "")
    if note and (len(" ".join(note.split())) > 300 or "\n\n" in note or re.search(r"(?m)^\s*(?:[-*+]|\d+\.)\s", note)):
        warnings.append((
            "Long release note",
            "Keep `## Release note` to one paragraph of at most 300 characters, without lists; it is "
            "printed on one line next to the title.",
        ))
    for key, value in found.items():
        problems = markup_problems(value)
        if problems:
            warnings.append((
                "Unsafe markup",
                f"`## {key.capitalize()}` contains {' and '.join(problems)}. The release notes escape it "
                "and it will look broken; use plain text, a **bold** lead-in or a fenced code block.",
            ))
    return errors, warnings, notices, None


def evaluate(event: dict[str, Any], *, enforce: bool = False) -> dict[str, Any]:
    pr = event.get("pull_request") if isinstance(event, dict) else None
    if not isinstance(pr, dict) or not isinstance(pr.get("title"), str):
        raise ValueError("expected a pull request title")
    user = pr.get("user") or {}
    labels = pr.get("labels") or []
    if not isinstance(user, dict) or not isinstance(labels, list):
        raise ValueError("invalid author or labels")
    errors, warnings, notices, skipped = check(event)
    if skipped:
        return {"verdict": "skip", "skipped": "bot", "findings": []}
    groups = (("error" if enforce else "warning", errors), ("warning", warnings), ("notice", notices))
    return {
        "verdict": "fail" if errors and enforce else "pass",
        "skipped": None,
        "findings": [{"severity": level, "title": name} for level, names in groups for name, _ in names],
    }
