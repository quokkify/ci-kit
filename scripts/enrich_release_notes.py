"""Render compact, deterministic release notes from the release engine's commits and merged PRs."""
from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

# Level-2 PR body sections that feed the notes; aliases map to one key.
RICH_HEADINGS = {
    "release note": "release note",
    "release notes": "release note",
    "highlight": "highlight",
    "usage example": "usage example",
    "migration": "migration",
    "breaking change": "migration",
    "breaking changes": "migration",
}
NOTES_MARKER = "<!-- project-toolkit:release-notes v2 -->"
# The release engine records the commit its notes were rendered from.
RELEASE_MARKER_PATTERN = re.compile(r"<!-- project-toolkit:release-notes v2(?: source=(?P<source>[0-9a-f]{40}))? -->")
REPOSITORY_PATTERN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
SAFE_TOKEN = re.compile(r"[\w@./:+-]{1,100}")
DIGEST_PATTERN = re.compile(r"[0-9a-f]{7,40}")
TITLE_PATTERN = re.compile(
    r"(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()\r\n]*)\))?(?P<bang>!)?:[ \t]*(?P<subject>\S.*)"
)
DEPENDENCY_TITLE = re.compile(
    r"update (?:dependency |plugin |module )?(?P<name>\S+?)"
    r"(?: (?P<kind>docker tag|docker digest|action|digest|image))? to (?P<to>\S+?)"
    r"(?: \[security\])?"
)
MAX_TABLE_ROWS = 50
MAX_LISTED_REFS = 5
MAX_NOTES_LENGTH = 60_000
INTERNAL_LABEL = "release-notes: internal"

CATEGORIES = ("breaking", "new", "fixed", "faster", "updated", "reverted", "other")
SECTION_TITLES = {
    "breaking": "⚠️ Breaking changes",
    "new": "✨ New",
    "fixed": "🐛 Fixed",
    "faster": "🚀 Faster",
    "updated": "⬆️ Updated",
    "reverted": "↩️ Reverted",
    "other": "📝 Other changes",
}
GLANCE = {
    "breaking": "⚠️ {count} breaking",
    "new": "{count} new",
    "fixed": "{count} fixed",
    "faster": "{count} faster",
    "updated": "{count} updated",
    "reverted": "{count} reverted",
    "other": "{count} other",
    "internal": "{count} internal",
}
VISIBLE_TYPES = {"feat": "new", "fix": "fixed", "perf": "faster", "revert": "reverted"}
KNOWN_TYPES = {
    "feat", "fix", "perf", "revert", "deps", "chore", "docs", "ci",
    "test", "build", "style", "refactor",
}
UNSAFE_HTML = re.compile(r"<(/?)(details|summary)", re.IGNORECASE)
# str.splitlines() also breaks on these; Release Please, Git and GitHub do not. Author
# text that kept one could otherwise start a forged `## x.y.z` changelog heading.
LINE_SEPARATORS = re.compile("[\r\u2028\u2029\x85\x0b\x0c\x1c-\x1e]")
# Outside code: an inline code span is kept, any other `<` is escaped so author
# text cannot open HTML (an unterminated `<!--` would hide the rest of the notes).
PROSE_HTML = re.compile(r"(`+)[^`\n](?:.*?[^`\n])?\1|`+|<")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")


class EnrichmentError(RuntimeError):
    """Raised when release metadata is unsafe or ambiguous."""


class NotAPullRequest(EnrichmentError):
    """A `(#N)` reference that the API does not return as a pull request."""


class PullRequestUnavailable(NotAPullRequest):
    """A pull request lookup that failed for another reason than a 404, so a retry may answer it."""


# ---------------------------------------------------------------- PR bodies


def _lines(text: str, *, keepends: bool = False) -> list[str]:
    """Split on newline only; see LINE_SEPARATORS."""
    parts = text.split("\n")
    if keepends:
        parts = [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    return parts


def _without_comments(lines: Iterable[str]) -> str:
    text = "\n".join(lines).strip()
    return re.sub(r"<!--[\s\S]*?-->", "", text).strip()


def _fence_step(line: str, fence: tuple[str, int] | None) -> tuple[bool, tuple[str, int] | None]:
    """Return whether the line is a fence delimiter and the fence state after it."""
    match = FENCE.match(line)
    if not match:
        return False, fence
    marker = match.group(1)
    if fence is None:
        return True, (marker[0], len(marker))
    if marker[0] == fence[0] and len(marker) >= fence[1]:
        return True, None
    return True, fence


def extract_rich_sections(body: str) -> dict[str, str]:
    """Extract the published level-2 sections, retaining Markdown and fences."""
    result: dict[str, str] = {}
    seen: set[str] = set()
    current: str | None = None
    fence: tuple[str, int] | None = None
    for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        is_fence, fence_after = _fence_step(line, fence)
        if is_fence or fence is not None:
            fence = fence_after
            if current is not None:
                result[current] += line + "\n"
            continue
        match = re.match(r"^##[ \t]+([^#].*?)[ \t]*$", line)
        if match:
            heading = match.group(1).strip().casefold()
            key = RICH_HEADINGS.get(heading)
            current = None
            if key is not None and heading not in seen:
                seen.add(heading)
                current = key
                if key in result:
                    result[key] += "\n"
                else:
                    result[key] = ""
            continue
        if current is not None:
            result[current] += line + "\n"
    # Trailing spaces would fail `git diff --check` once the notes are committed.
    cleaned = {
        key: "\n".join(line.rstrip() for line in _lines(value.strip()))
        for key, value in result.items()
    }
    return {key: value for key, value in cleaned.items() if _without_comments(_lines(value))}


def _neutralize(text: str) -> str:
    """Make author Markdown inert for Release Please and this tool, without dropping words."""
    text = LINE_SEPARATORS.sub(" ", text)
    lines: list[str] = []
    fence: tuple[str, int] | None = None
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            cleaned = re.sub(r"<!--[\s\S]*?-->", "", "\n".join(buffer))
            cleaned = PROSE_HTML.sub(lambda match: "&lt;" if match.group(0) == "<" else match.group(0), cleaned)
            lines.extend(cleaned.split("\n"))
            buffer.clear()

    for line in text.split("\n"):
        is_fence, fence_after = _fence_step(line, fence)
        if fence is None and not is_fence:
            buffer.append(line)
        else:
            flush()
            lines.append(line)
        fence = fence_after
    flush()
    if fence is not None:
        lines.append(fence[0] * fence[1])
    # A <details>/<summary> pair whose summary ends in x.y.z would be read by
    # Release Please as a component release and suppress the GitHub release.
    joined = "\n".join(line.rstrip() for line in lines)
    joined = UNSAFE_HTML.sub(lambda match: "&lt;" + match.group(1) + match.group(2), joined)
    # An HTML parser (Release Please reads component bodies with one) does not know
    # about code fences: an unclosed comment even inside code would swallow the rest.
    opened = joined.rfind("<!--")
    while opened >= 0 and "-->" not in joined[opened:]:
        joined = joined[:opened] + "&lt;!--" + joined[opened + 4 :]
        opened = joined.rfind("<!--", 0, opened)
    return re.sub(r"\n{3,}", "\n\n", joined).strip("\n")


def _one_line(text: str) -> tuple[str, str]:
    """Collapse prose to one line; return it and any fenced blocks it contained."""
    prose: list[str] = []
    fenced: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.split("\n"):
        is_fence, fence_after = _fence_step(line, fence)
        if is_fence or fence is not None:
            fenced.append(line)
        else:
            prose.append(line)
        fence = fence_after
    return " ".join(" ".join(prose).split()), "\n".join(fenced).strip("\n")


def _escape_title(title: str) -> str:
    title = " ".join(LINE_SEPARATORS.sub(" ", title).split()).replace("<", "&lt;").replace(">", "&gt;")
    return UNSAFE_HTML.sub(lambda match: "&lt;" + match.group(1) + match.group(2), title)


def _cell_text(cell: str) -> str:
    cell = cell.strip()
    link = re.match(r"\[`?([^\]`]+)`?\]\(", cell)
    if link:
        return link.group(1).strip()
    return re.split(r"\s+\(", cell, maxsplit=1)[0].strip().strip("`")


def renovate_rows(body: str) -> list[tuple[str, str, str]]:
    """Read (package, from, to) rows from the first Renovate `Package | Change` table."""
    lines = body.replace("\r\n", "\n").split("\n")
    rows: list[tuple[str, str, str]] = []
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        header = [_cell_text(cell).casefold() for cell in line.strip().strip("|").split("|")]
        if "package" not in header or "change" not in header:
            continue
        package_column = header.index("package")
        change_column = header.index("change")
        for row in lines[index + 2 :]:
            if not row.lstrip().startswith("|") or len(rows) >= MAX_TABLE_ROWS:
                break
            cells = row.strip().strip("|").split("|")
            if len(cells) <= max(package_column, change_column):
                continue
            name = _cell_text(cells[package_column])
            change = re.search(r"`([^`]+)`\s*(?:→|->)\s*`([^`]+)`", cells[change_column])
            if not change or not SAFE_TOKEN.fullmatch(name):
                continue
            old, new = change.group(1).strip(), change.group(2).strip()
            if SAFE_TOKEN.fullmatch(old) and SAFE_TOKEN.fullmatch(new) and (name, old, new) not in rows:
                rows.append((name, old, new))
        break
    return rows


# --------------------------------------------------------------- entry model


class Entry:
    """One merged PR (or an unattributed line) as the renderer sees it."""

    def __init__(
        self,
        number: int | None,
        type: str,
        scope: str | None,
        subject: str,
        breaking: bool = False,
        labels: tuple[str, ...] = (),
        sections: dict[str, str] | None = None,
        body: str = "",
        order: str = "",
    ) -> None:
        self.number = number
        self.type = type
        self.scope = scope
        self.subject = subject
        self.breaking = breaking
        self.labels = labels
        self.sections = sections or {}
        self.body = body
        self.order = order
        self.footer: list[str] = []


def _parse_title(title: str) -> tuple[str, str | None, bool, str] | None:
    match = TITLE_PATTERN.fullmatch(" ".join(title.split()))
    if not match or match.group("type").casefold() not in KNOWN_TYPES:
        return None
    scope = (match.group("scope") or "").strip() or None
    return match.group("type").casefold(), scope, bool(match.group("bang")), match.group("subject").strip()


def make_entry(number: int, source: Mapping[str, object], fallback_type: str | None = None) -> Entry:
    """Build an entry from a merged PR's title, body and labels."""
    title = str(source.get("title") or "")
    parsed = _parse_title(title)
    labels_value = source.get("labels") or []
    labels = tuple(
        str(label.get("name") if isinstance(label, Mapping) else label)
        for label in labels_value
        if isinstance(labels_value, list)
    )
    body = str(source.get("body") or "")
    order = str(source.get("merged_at") or "")
    if parsed is None:
        return Entry(
            number, fallback_type or "other", None, _escape_title(title) or f"PR {number}",
            labels=labels, sections=extract_rich_sections(body), body=body, order=order,
        )
    kind, scope, bang, subject = parsed
    return Entry(
        number, kind, _escape_title(scope) if scope else None, _escape_title(subject), bang,
        labels, extract_rich_sections(body), body, order,
    )


def is_dependency(entry: Entry) -> bool:
    return entry.type == "deps" or (entry.scope or "").casefold() == "deps"


def _is_security(entry: Entry) -> bool:
    return "[security]" in entry.subject.casefold() or any(
        label.casefold() == "security" for label in entry.labels
    )


def classify(entry: Entry) -> str:
    """Return the section key for one entry: a visible category or `internal`."""
    if entry.breaking:
        return "breaking"
    if INTERNAL_LABEL in entry.labels:
        return "internal"
    if is_dependency(entry) and _is_security(entry):
        return "fixed"
    category = VISIBLE_TYPES.get(entry.type)
    if category is None:
        return "other" if entry.type == "other" else "internal"
    if is_dependency(entry) and entry.type in {"feat", "fix"}:
        return "updated"
    return category


# ----------------------------------------------------------------- rendering


def compress_refs(numbers: Iterable[int], link: Callable[[int], str]) -> str:
    """`[#1], [#3]–[#5]`: runs of three or more consecutive PRs become a range."""
    ordered = sorted(set(numbers))
    parts: list[str] = []
    index = 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and ordered[end + 1] == ordered[end] + 1:
            end += 1
        if end - index >= 2:
            parts.append(f"{link(ordered[index])}–{link(ordered[end])}")
        else:
            parts.extend(link(number) for number in ordered[index : end + 1])
        index = end + 1
    return ", ".join(parts)


def _authored(entry: Entry) -> bool:
    return any(key in entry.sections for key in ("release note", "highlight", "usage example", "migration"))


def _dependency_rows(entry: Entry) -> list[tuple[str, str | None, str]]:
    rows = renovate_rows(entry.body)
    named = DEPENDENCY_TITLE.fullmatch(entry.subject)
    if named:
        name = named.group("name")
        if "digest" in (named.group("kind") or "") and ":" in name:
            name = name.rsplit(":", 1)[0]
        if not SAFE_TOKEN.fullmatch(name):
            return []
        if rows:
            preferred = [row for row in rows if row[0] == name] or [
                row for row in rows if not DIGEST_PATTERN.fullmatch(row[1])
            ] or rows
            return [(name, preferred[0][1], preferred[0][2])]
        target = named.group("to")
        return [(name, None, target)] if SAFE_TOKEN.fullmatch(target) else []
    return [(name, old, new) for name, old, new in rows]


def _major(version: str) -> int | None:
    match = re.match(r"v?(\d+)", version)
    return int(match.group(1)) if match else None


def ref_summary(numbers: Iterable[int], link: Callable[[int], str]) -> str:
    """Compressed references; more than MAX_LISTED_REFS become a count and the two endpoints."""
    ordered = sorted(set(numbers))
    if len(ordered) > MAX_LISTED_REFS:
        return f"{len(ordered)} PRs, {link(ordered[0])}–{link(ordered[-1])}"
    return compress_refs(ordered, link)


def _package_prefix(name: str) -> str:
    cut = max(name.rfind("/"), name.rfind(":"))
    return name[: cut + 1] if cut > 0 else ""


def dependency_lines(
    entries: Sequence[Entry], link: Callable[[int], str], *, compact: bool = False
) -> tuple[list[str], list[Entry]]:
    """One line per package with real from → to; entries without a package are returned.

    `compact` (the collapsed Internal list) joins packages that share a name prefix
    and the same change, and shortens long reference lists.
    """
    packages: dict[str, list[tuple[tuple[str, int], str | None, str]]] = {}
    refs: dict[str, set[int]] = {}
    rest: list[Entry] = []
    for entry in entries:
        rows = _dependency_rows(entry)
        if not rows or entry.number is None:
            rest.append(entry)
            continue
        for name, old, new in rows:
            packages.setdefault(name, []).append(((entry.order, entry.number), old, new))
            refs.setdefault(name, set()).add(entry.number)
    changes_by_key: dict[tuple[str, str, str], list[str]] = {}
    order: list[tuple[str, str, str]] = []
    for name in sorted(packages, key=lambda value: (value.casefold(), value)):
        changes = sorted(packages[name], key=lambda item: item[0])
        versions = [
            change for change in changes
            if not DIGEST_PATTERN.fullmatch(change[2]) and not (change[1] and DIGEST_PATTERN.fullmatch(change[1]))
        ]
        chosen = versions or changes
        old, new = chosen[0][1], chosen[-1][2]
        change = f"{old} → {new}" if old else f"→ {new}"
        if versions and old:
            before, after = _major(old), _major(new)
            if before is not None and after is not None and after > before:
                change += " · major"
        prefix = _package_prefix(name) if compact else ""
        key = (prefix, change, name if not prefix else "")
        if key not in changes_by_key:
            changes_by_key[key] = []
            order.append(key)
        changes_by_key[key].append(name)
    lines: list[str] = []
    for key in order:
        names = changes_by_key[key]
        numbers = {number for name in names for number in refs[name]}
        references = ref_summary(numbers, link) if compact else compress_refs(numbers, link)
        lines.append(f"- {', '.join(names)} {key[1]} ({references})")
    return lines, rest


def _indent(text: str, prefix: str) -> list[str]:
    return [(prefix + line).rstrip() if line else prefix.rstrip() for line in text.split("\n")]


def _headline(entry: Entry) -> tuple[str, str]:
    """Return the one-line headline and any fenced blocks from the release note."""
    note_source = entry.sections.get("release note") or entry.sections.get("highlight") or ""
    note, fenced = _one_line(_neutralize(note_source)) if note_source else ("", "")
    text = f"**{entry.scope}:** {entry.subject}" if entry.scope else entry.subject
    if note:
        text += f" — {note}"
    return text, fenced


def _entry_lines(entry: Entry, link: Callable[[int], str]) -> list[str]:
    headline, fenced = _headline(entry)
    ref = f" ({link(entry.number)})" if entry.number is not None else ""
    lines = [f"- {headline}{ref}"]
    for block in (fenced, _neutralize(entry.sections.get("usage example", ""))):
        if block:
            lines.extend(_indent(block, "  "))
    migration = _neutralize(entry.sections.get("migration", ""))
    if migration:
        lines.append("")
        lines.extend(_indent("**Migration**\n\n" + migration, "  > "))
    return lines


def _breaking_lines(entry: Entry, link: Callable[[int], str]) -> list[str]:
    headline, fenced = _headline(entry)
    ref = f" ({link(entry.number)})" if entry.number is not None else ""
    body: list[str] = [f"{headline}{ref}"]
    migration = _neutralize(entry.sections.get("migration", ""))
    footer = [
        note for note in (_neutralize(text) for text in entry.footer)
        if note and " ".join(note.split()) != " ".join(entry.subject.split())
    ]
    for block in (fenced, migration or "\n\n".join(footer), _neutralize(entry.sections.get("usage example", ""))):
        if block:
            body.extend(("", block))
    return ["> [!WARNING]", *_indent("\n".join(body), "> ")]


def render_notes(
    entries: Sequence[Entry],
    unattributed: Sequence[tuple[str | None, bool, str]],
    link: Callable[[int], str],
) -> str:
    """Render the notes that follow the version heading (marker included)."""
    groups: dict[str, list[Entry]] = {key: [] for key in (*CATEGORIES, "internal")}
    for entry in entries:
        groups[classify(entry)].append(entry)
    for key in groups:
        groups[key].sort(key=lambda item: ((item.scope or "").casefold(), item.subject.casefold(), item.number or 0))
    extra: dict[str, list[str]] = {key: [] for key in (*CATEGORIES, "internal")}
    for kind, is_breaking, text in unattributed:
        safe = _neutralize(text)
        if not safe:
            continue
        if is_breaking:
            extra["breaking"].append(safe)
        elif kind in VISIBLE_TYPES:
            extra[VISIBLE_TYPES[kind]].append(safe)
        elif kind in KNOWN_TYPES:
            extra["internal"].append(safe)
        else:
            extra["other"].append(safe)

    counts = {key: len(groups[key]) + len(extra[key]) for key in groups}
    glance = [GLANCE[key].format(count=counts[key]) for key in (*CATEGORIES, "internal") if counts[key]]
    blocks: list[str] = [NOTES_MARKER + ("\n**At a glance:** " + " · ".join(glance) if glance else "")]

    for key in CATEGORIES:
        lines: list[str] = []
        if key == "breaking":
            alerts = [_breaking_lines(entry, link) for entry in groups[key]]
            alerts += [["> [!WARNING]", *_indent(text, "> ")] for text in extra[key]]
            for alert in alerts:
                lines.extend((*alert, ""))
            lines = lines[:-1]
        else:
            plain = [entry for entry in groups[key] if not is_dependency(entry) or _authored(entry)]
            grouped = [entry for entry in groups[key] if entry not in plain]
            dependency, ungrouped = dependency_lines(grouped, link)
            for entry in sorted([*plain, *ungrouped], key=lambda item: ((item.scope or "").casefold(), item.subject.casefold(), item.number or 0)):
                lines.extend(_entry_lines(entry, link))
            lines.extend(dependency)
            lines.extend("- " + "\n  ".join(text.split("\n")) for text in extra[key])
        if lines:
            blocks.append(f"### {SECTION_TITLES[key]}\n\n" + "\n".join(lines))

    internal = groups["internal"]
    if internal or extra["internal"]:
        dependencies = [entry for entry in internal if is_dependency(entry) and not _authored(entry)]
        dependency, ungrouped = dependency_lines(dependencies, link, compact=True)
        maintenance = [entry for entry in internal if entry not in dependencies]
        merged: dict[tuple[str, ...], list[int]] = {}
        detailed: list[list[str]] = []
        for entry in [*maintenance, *ungrouped]:
            if _authored(entry) or entry.number is None:
                detailed.append(_entry_lines(entry, link))
                continue
            key_text = f"**{entry.scope}:** {entry.subject}" if entry.scope else entry.subject
            merged.setdefault((key_text.casefold(), key_text), []).append(entry.number)
        maintenance_lines = [
            f"- {text} ({ref_summary(numbers, link)})"
            for (_, text), numbers in sorted(merged.items(), key=lambda item: (item[0][0].lstrip("*"), item[0][0]))
        ]
        maintenance_lines.extend("- " + "\n  ".join(text.split("\n")) for text in extra["internal"])
        authored = [line for lines in detailed for line in lines]
        total = counts["internal"]
        summary = f"<details><summary>Internal changes ({total} {'PR' if total == 1 else 'PRs'})</summary>"

        def internal_block(dependency: list[str], maintenance: list[str], dropped: int) -> str:
            parts = [summary]
            if dependency:
                parts.append("**Dependencies**\n\n" + "\n".join(dependency))
            tail = [f"- … and {dropped} more; see the compare link in the heading"] if dropped else []
            if maintenance or authored or tail:
                parts.append("**Maintenance**\n\n" + "\n".join([*maintenance, *authored, *tail]))
            parts.append("</details>")
            return "\n\n".join(parts)

        # GitHub caps a PR body at 65,536 characters. Authored text is never cut:
        # one-line entries are dropped from the end instead.
        visible = "\n\n".join(blocks)
        dropped = 0
        while True:
            block = internal_block(dependency, maintenance_lines, dropped)
            if len(visible) + 2 + len(block) <= MAX_NOTES_LENGTH or not (dependency or maintenance_lines):
                break
            if maintenance_lines:
                maintenance_lines = maintenance_lines[:-1]
            else:
                dependency = dependency[:-1]
            dropped += 1
        blocks.append(block)
    rendered = "\n\n".join(blocks)
    if len(rendered) > MAX_NOTES_LENGTH:
        raise EnrichmentError(f"rendered release notes exceed {MAX_NOTES_LENGTH} characters")
    return rendered


def pull_link(repository: str) -> Callable[[int], str]:
    return lambda number: f"[#{number}](https://github.com/{repository}/pull/{number})"


# ----------------------------------------------------------- changelog/body


def _version_ranges(changelog: str) -> list[tuple[int, int]]:
    def scan(use_fences: bool) -> tuple[list[int], bool]:
        offsets: list[int] = []
        offset = 0
        fence: tuple[str, int] | None = None
        for line in _lines(changelog, keepends=True):
            is_fence, fence_after = _fence_step(line, fence) if use_fences else (False, None)
            if not is_fence and fence is None and re.match(r"^##[ \t]+.*$", line):
                offsets.append(offset)
            fence = fence_after
            offset += len(line)
        return offsets, fence is not None

    offsets, unterminated = scan(True)
    if unterminated:
        # An unclosed fence must not hide the older versions behind it.
        offsets, _ = scan(False)
    return [(start, offsets[i + 1] if i + 1 < len(offsets) else len(changelog)) for i, start in enumerate(offsets)]


def top_section(changelog: str) -> tuple[int, int, str]:
    ranges = _version_ranges(changelog)
    if not ranges:
        raise EnrichmentError("changelog has no version section")
    start, end = ranges[0]
    return start, end, changelog[start:end]


def rendered_notes_of(top: str) -> str | None:
    """Return the notes of an already rendered top section, or None."""
    heading, _, rest = top.partition("\n")
    rest = rest.strip("\n")
    if not RELEASE_MARKER_PATTERN.fullmatch(rest.split("\n", 1)[0]):
        return None
    return rest.rstrip()


# ------------------------------------------------------- engine release section

VERSION_HEADING = re.compile(r"^##[ \t]+\[?(\d+\.\d+\.\d+)\]?")


def release_marker(source_sha: str) -> str:
    if not SHA_PATTERN.fullmatch(source_sha):
        raise EnrichmentError("source SHA must be 40 lowercase hex characters")
    return f"<!-- project-toolkit:release-notes v2 source={source_sha} -->"


def release_heading(repository: str, version: str, previous_tag: str | None, date: str) -> str:
    if previous_tag is None:
        return f"## {version} ({date})"
    return f"## [{version}](https://github.com/{repository}/compare/{previous_tag}...v{version}) ({date})"


def _unattributed_text(commit: Mapping[str, object]) -> str:
    subject = str(commit["subject"])
    breaking_notes = [str(note) for note in commit["breaking_notes"]]  # type: ignore[union-attr]
    if commit["breaking"] and breaking_notes:
        return "; ".join(breaking_notes)
    parsed = _parse_title(subject)
    if parsed is None:
        return subject
    _, scope, _, summary = parsed
    return f"**{scope}:** {summary}" if scope else summary


def release_entries(
    commits: Sequence[Mapping[str, object]], sources: Mapping[int, Mapping[str, object]]
) -> tuple[list[Entry], list[tuple[str | None, bool, str]]]:
    """One entry per PR (its newest commit wins the subject); commits without a PR stay unattributed."""
    by_pr: dict[int, list[Mapping[str, object]]] = {}
    unattributed: list[tuple[str | None, bool, str]] = []
    for commit in commits:
        kind = str(commit["type"]).casefold() if commit["type"] else None
        number = commit["pr"]
        if isinstance(number, int):
            by_pr.setdefault(number, []).append(commit)
        else:
            unattributed.append((kind, bool(commit["breaking"]), _unattributed_text(commit)))
    entries: list[Entry] = []
    for number, group in by_pr.items():
        newest = group[0]
        source = sources.get(number)
        if source is not None:
            fallback = str(newest["type"]).casefold() if newest["type"] else None
            entry = make_entry(number, source, fallback_type=fallback)
        else:
            title = re.sub(rf"\s*\(#{number}\)$", "", str(newest["subject"]))
            entry = make_entry(number, {"title": title})
        entry.breaking = any(bool(commit["breaking"]) for commit in group)
        footer: list[str] = []
        for commit in group:
            for note in commit["breaking_notes"]:  # type: ignore[union-attr]
                if str(note) not in footer:
                    footer.append(str(note))
        entry.footer = footer
        entries.append(entry)
    return entries, unattributed


def render_release(
    *,
    repository: str,
    version: str,
    previous_tag: str | None,
    date: str,
    commits: Sequence[Mapping[str, object]],
    sources: Mapping[int, Mapping[str, object]],
    source_sha: str,
) -> tuple[str, str]:
    """Return the heading and the notes of one release rendered from the engine's commits."""
    marker = release_marker(source_sha)
    entries, unattributed = release_entries(commits, sources)
    rendered = render_notes(entries, unattributed, pull_link(repository))
    notes = marker + rendered[len(NOTES_MARKER):]
    return release_heading(repository, version, previous_tag, date), notes


def write_release_section(changelog: str, heading: str, notes: str) -> str:
    """Put the section at the top; every section of the same version, wherever it is, is removed first, so the
    changelog keeps one section per version."""
    section = heading + "\n\n" + notes
    if not changelog.strip():
        return "# Changelog\n\n" + section + "\n"
    ranges = _version_ranges(changelog)
    if not ranges:
        return changelog.rstrip("\n") + "\n\n" + section + "\n"
    new = VERSION_HEADING.match(heading)

    def same_version(start: int, end: int) -> bool:
        current = VERSION_HEADING.match(changelog[start:end])
        return bool(current and new and current.group(1) == new.group(1))

    kept = [(start, end) for start, end in ranges if not same_version(start, end)]
    rest = changelog[ranges[0][0]:]
    if len(kept) < len(ranges):
        rest = "".join(changelog[start:end] for start, end in kept)
        rest = rest.rstrip("\n") + "\n" if rest else ""
    return changelog[:ranges[0][0]] + section + ("\n\n" + rest if rest else "\n")


def top_section_info(changelog_text: str) -> tuple[str, str | None] | None:
    """Return the top version and the source SHA its notes were rendered from, if recorded."""
    ranges = _version_ranges(changelog_text)
    if not ranges:
        return None
    start, end = ranges[0]
    heading, _, rest = changelog_text[start:end].partition("\n")
    match = VERSION_HEADING.match(heading)
    if not match:
        return None
    first = next((line for line in rest.split("\n") if line.strip()), "")
    marker = RELEASE_MARKER_PATTERN.fullmatch(first.strip())
    return match.group(1), marker.group("source") if marker else None


# -------------------------------------------------------------- git / gh


def _run_gh(arguments: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run GitHub CLI without a shell, preserving its real response contract."""
    completed = subprocess.run(["gh", *arguments], text=True, capture_output=True, check=False)
    if check and completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise EnrichmentError(f"gh {' '.join(arguments)} failed: {detail}")
    return completed


def _gh_json(arguments: list[str]) -> Any:
    """Run a GitHub CLI command whose stdout is one JSON document."""
    completed = _run_gh(arguments)
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise EnrichmentError(f"gh {' '.join(arguments)} returned invalid JSON") from exc


def _source_pr(repository: str, number: int) -> dict[str, Any]:
    """Fetch one merged PR into this repository; a fork head is allowed (titles are escaped)."""
    try:
        source = _gh_json(["api", f"repos/{repository}/pulls/{number}"])
    except EnrichmentError as error:
        unreadable = NotAPullRequest if "(HTTP 404)" in str(error) else PullRequestUnavailable
        raise unreadable(f"#{number} is not a readable pull request ({error})") from error
    if not isinstance(source, dict):
        raise EnrichmentError(f"source PR {number} response must be a JSON object")
    base = source.get("base")
    base_repo = base.get("repo") if isinstance(base, dict) else None
    if not isinstance(base_repo, dict) or base_repo.get("full_name") != repository:
        raise EnrichmentError(f"source PR {number} repository validation failed")
    if source.get("state") != "closed" or not source.get("merged_at"):
        raise EnrichmentError(f"source PR {number} is not merged")
    if source.get("number") != number:
        raise EnrichmentError(f"source PR {number} response number does not match")
    head = source.get("head")
    head_repo = head.get("repo") if isinstance(head, dict) else None
    if not isinstance(head_repo, dict) or head_repo.get("full_name") != repository:
        print(f"::warning::source PR {number} came from a fork; rendering it from its title and body")
    return source


def _source_prs(
    repository: str, numbers: Iterable[int], *, strict: bool = True, retryable_fails: bool = False
) -> dict[int, dict[str, object]]:
    sources: dict[int, dict[str, object]] = {}
    for number in sorted(set(numbers)):
        try:
            source = _source_pr(repository, number)
        except EnrichmentError as error:
            if strict and not isinstance(error, NotAPullRequest):
                raise
            if retryable_fails and isinstance(error, PullRequestUnavailable):
                raise
            # A hidden commit's `(#N)` may not be a merged PR; keep its commit subject.
            print(f"::warning::{error}; listing #{number} from its commit subject")
            continue
        labels = source.get("labels") or []
        sources[number] = {
            "number": number,
            "title": str(source.get("title", "")),
            "body": str(source.get("body") or ""),
            "labels": [str(label.get("name", "")) for label in labels if isinstance(label, dict)],
            "merged_at": str(source.get("merged_at") or ""),
        }
    return sources


RELEASE_COMMIT_KEYS = frozenset(("sha", "subject", "type", "scope", "breaking", "breaking_notes", "pr"))


def _valid_release_commit(row: object) -> bool:
    if not isinstance(row, dict) or set(row) != RELEASE_COMMIT_KEYS:
        return False
    pr = row["pr"]
    notes = row["breaking_notes"]
    return (
        isinstance(row["sha"], str) and SHA_PATTERN.fullmatch(row["sha"]) is not None
        and isinstance(row["subject"], str)
        and (row["type"] is None or isinstance(row["type"], str))
        and (row["scope"] is None or isinstance(row["scope"], str))
        and isinstance(row["breaking"], bool)
        and isinstance(notes, list) and all(isinstance(note, str) for note in notes)
        and (pr is None or (isinstance(pr, int) and not isinstance(pr, bool) and pr > 0))
    )


def load_release_commits(path: Path) -> list[dict[str, object]]:
    """Read the engine's commits.json and reject anything outside its shape."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EnrichmentError(f"cannot read commits from {path}: {exc}") from exc
    if not isinstance(rows, list):
        raise EnrichmentError("commits must be a JSON array")
    for index, row in enumerate(rows):
        if not _valid_release_commit(row):
            raise EnrichmentError(f"commit {index} does not have the release commit shape")
    return rows


def _render_release_command(args: argparse.Namespace) -> None:
    if not REPOSITORY_PATTERN.fullmatch(args.repository):
        raise EnrichmentError("repository must be OWNER/NAME")
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version, re.ASCII):
        raise EnrichmentError("version must be X.Y.Z")
    if args.previous_tag is not None and not re.fullmatch(r"v\d+\.\d+\.\d+", args.previous_tag, re.ASCII):
        raise EnrichmentError("previous tag must be vX.Y.Z")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date, re.ASCII):
        raise EnrichmentError("date must be YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(args.date)
    except ValueError as exc:
        raise EnrichmentError(f"date {args.date} is not a real date") from exc
    if not SHA_PATTERN.fullmatch(args.source_sha):
        raise EnrichmentError("source SHA must be 40 lowercase hex characters")
    commits = load_release_commits(args.commits)
    numbers = [commit["pr"] for commit in commits if isinstance(commit["pr"], int)]
    # A deterministic answer degrades an entry to its commit subject; a failed lookup fails, so a re-run can retry it.
    sources = _source_prs(args.repository, numbers, strict=False, retryable_fails=True)
    heading, notes = render_release(
        repository=args.repository, version=args.version, previous_tag=args.previous_tag,
        date=args.date, commits=commits, sources=sources, source_sha=args.source_sha,
    )
    changelog = args.changelog.read_text(encoding="utf-8") if args.changelog.exists() else ""
    with args.changelog.open("w", encoding="utf-8", newline="\n") as changelog_file:
        changelog_file.write(write_release_section(changelog, heading, notes))
    with args.notes_out.open("w", encoding="utf-8", newline="\n") as notes_file:
        notes_file.write(heading + "\n\n" + notes + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-release", action="store_true", help="write one release section from commits.json")
    parser.add_argument("--repository", help="OWNER/NAME of the released repository")
    parser.add_argument("--version", help="X.Y.Z of the release")
    parser.add_argument("--previous-tag", help="vX.Y.Z of the previous release; omit for the first one")
    parser.add_argument("--date", help="YYYY-MM-DD of the release")
    parser.add_argument("--commits", type=Path, help="the release engine's commits.json")
    parser.add_argument("--changelog", type=Path, help="the CHANGELOG.md to write the section into")
    parser.add_argument("--notes-out", type=Path, help="where to write the heading and notes")
    parser.add_argument("--source-sha", help="commit the notes are rendered from")
    args = parser.parse_args()
    if not args.render_release:
        parser.error("--render-release is required")
    required = ("repository", "version", "date", "commits", "changelog", "notes_out", "source_sha")
    missing = ["--" + name.replace("_", "-") for name in required if not getattr(args, name)]
    if missing:
        parser.error("--render-release requires " + ", ".join(missing))
    _render_release_command(args)


def cli() -> None:
    try:
        main()
    except EnrichmentError as error:
        raise SystemExit(f"enrich_release_notes: {error}") from error


if __name__ == "__main__":
    cli()
