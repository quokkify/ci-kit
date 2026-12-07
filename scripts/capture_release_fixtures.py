#!/usr/bin/env python3
"""Capture real release history from a read-only clone for the release-engine replay tests."""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release.commits import TAG_PATTERN, previous_tag, release_range, resolve_commit, to_render_json  # noqa: E402
from ci_kit.release.errors import ReleaseError  # noqa: E402
from ci_kit.release.gh import Gh  # noqa: E402

CONFIG_PATHS = (".github/release-please/config.json", "release-please-config.json")
# Release Please DEFAULT_CHANGELOG_SECTIONS (build/src/util/filter-commits.js): the types it does not hide.
DEFAULT_SECTION_TYPES = ["feat", "fix", "perf", "revert"]
DROPPED_TRAILERS = re.compile(r"^\s*(?:co-authored-by|signed-off-by):", re.IGNORECASE)
EMAIL = re.compile(r"\S+@\S+\.\S+")
VERSION = re.compile(r"(\d+\.\d+\.\d+)$")
HEADING_DATE = re.compile(r"\((\d{4}-\d{2}-\d{2})\)$")
RICH_HEADING_TITLES = {
    "release note": "Release note", "highlight": "Highlight", "usage example": "Usage example", "migration": "Migration",
}
NOTES_FILES = ("meta.json", "commits.json", "sources.json")
EXPECTED_SECTION = "expected-section.md"
RENDERED_SECTION = "rendered-section.md"


def _load_renderer() -> Any:
    spec = importlib.util.spec_from_file_location("enrich_release_notes", Path(__file__).with_name("enrich_release_notes.py"))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load scripts/enrich_release_notes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


renderer = _load_renderer()


def sanitize_body(body: str) -> str:
    return "".join(
        line for line in body.splitlines(keepends=True)
        if not DROPPED_TRAILERS.match(line) and not EMAIL.search(line)
    )


def _git(clone: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(clone), *args], text=True, capture_output=True, check=False)
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise ReleaseError(f"git {' '.join(args)} failed: {lines[-1] if lines else 'no output'}")
    return result.stdout


def _file_at(clone: Path, ref: str, path: str) -> str | None:
    result = subprocess.run(["git", "-C", str(clone), "show", f"{ref}:{path}"],
                            text=True, capture_output=True, check=False)
    return result.stdout if result.returncode == 0 else None


def release_config_at(clone: Path, ref: str) -> dict:
    data: dict[str, Any] = {}
    for path in CONFIG_PATHS:
        text = _file_at(Path(clone), ref, path)
        if text is not None:
            data = json.loads(text)
            break
    package = (data.get("packages") or {}).get(".") or {}

    def setting(key: str) -> Any:
        return package[key] if key in package else data.get(key)

    sections = setting("changelog-sections")
    types: list[str] = []
    for section in sections or ():
        if not section.get("hidden") and section["type"] not in types:
            types.append(section["type"])
    return {
        "bump_minor_pre_major": bool(setting("bump-minor-pre-major")),
        "release_types": types or list(DEFAULT_SECTION_TYPES),
    }


def release_tags(clone: Path, branch: str, pattern: str) -> list[tuple[str, str]]:
    """(tag, version) for every matching tag on the first-parent history of origin/<branch>, oldest first."""
    matcher = re.compile(pattern)
    log = _git(clone, "log", "--first-parent", "--reverse", "--decorate-refs=refs/tags/",
               "--format=%H%x00%D", f"origin/{branch}")
    tags: list[tuple[str, str]] = []
    for line in log.splitlines():
        _, _, decoration = line.partition("\x00")
        names = [item[len("tag: "):] for item in decoration.split(", ") if item.startswith("tag: ")]
        for name in sorted(name for name in names if matcher.search(name)):
            tags.append((name, VERSION.search(name).group(1)))
    return tags


def _records(clone: Path, span: str) -> list[tuple[str, list[str], str, str]]:
    out = _git(clone, "log", "--first-parent", "--format=%H%x00%P%x00%s%x00%b%x1e", span)
    records = []
    for chunk in out.split("\x1e"):
        chunk = chunk.lstrip("\n")
        if chunk:
            sha, parents, subject, body = chunk.split("\x00", 3)
            records.append((sha, parents.split(), subject, body))
    return records


def _commit_entries(gh: Gh, sha: str, parents: list[str], subject: str, body: str,
                    pulls: dict[int, Any]) -> list[dict]:
    """The commit as the engine resolves it, release commits included; bodies sanitized for publication."""
    return [{"sha": commit.sha, "subject": commit.subject, "body": sanitize_body(commit.body).strip()}
            for commit in resolve_commit(sha, parents, subject, body, gh, pulls)]


def capture_history(repository: str, clone: Path, pattern: str, captured: str) -> dict:
    gh = Gh(repository)
    branch = gh.api("GET", f"repos/{repository}")["default_branch"]
    tags = release_tags(clone, branch, pattern)
    pulls: dict[int, Any] = {}
    transitions = []
    for (from_tag, from_version), (to_tag, to_version) in zip(tags, tags[1:]):
        config = release_config_at(clone, to_tag)
        transitions.append({
            "from": from_version,
            "to": to_version,
            "bump_minor_pre_major": config["bump_minor_pre_major"],
            "release_types": config["release_types"],
            "commits": [entry for record in _records(clone, f"{from_tag}..{to_tag}")
                        for entry in _commit_entries(gh, *record, pulls)],
        })
    return {"repository": repository, "captured": captured, "tag_pattern": pattern, "transitions": transitions}


def render(history: dict) -> str:
    """JSON with one transition header and one commit per line, so a re-capture diffs line by line."""
    head = ", ".join(f"{json.dumps(key)}: {json.dumps(history[key], ensure_ascii=False)}"
                     for key in ("repository", "captured", "tag_pattern"))
    blocks = []
    for transition in history["transitions"]:
        fields = ", ".join(f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
                           for key, value in transition.items() if key != "commits")
        commits = ",\n".join(f"   {json.dumps(commit, ensure_ascii=False)}" for commit in transition["commits"])
        blocks.append(f"  {{{fields}, \"commits\": [\n{commits}]}}" if commits else f"  {{{fields}, \"commits\": []}}")
    body = ",\n".join(blocks)
    return f"{{{head},\n \"transitions\": [\n{body}]}}\n" if blocks else f"{{{head},\n \"transitions\": []}}\n"


def _first_dependency_table(body: str) -> str:
    lines = body.replace("\r\n", "\n").split("\n")
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        header = [renderer._cell_text(cell).casefold() for cell in line.strip().strip("|").split("|")]
        if "package" not in header or "change" not in header:
            continue
        end = index + 2
        while end < len(lines) and lines[end].lstrip().startswith("|"):
            end += 1
        return "\n".join(lines[index:end])
    return ""


def published_body(body: str) -> str:
    """Only what the renderer reads: the published sections, then the first Renovate `Package | Change` table."""
    sections = renderer.extract_rich_sections(body)
    parts = [f"## {RICH_HEADING_TITLES[key]}\n\n{text}" for key, text in sections.items()]
    table = _first_dependency_table(body)
    if table:
        parts.append(table)
    kept = "\n\n".join(parts)
    if renderer.extract_rich_sections(kept) != sections or renderer.renovate_rows(kept) != renderer.renovate_rows(body):
        raise ReleaseError("sanitized pull request body does not render like the original")
    return kept


def fixture_source(source: dict) -> dict:
    """A merged pull request as `sources.json` stores it: no number, the body reduced and stripped of addresses."""
    number = source["number"]
    if EMAIL.search(str(source["title"])) or any(EMAIL.search(str(label)) for label in source["labels"]):
        raise ReleaseError(f"pull request #{number} has an e-mail address in its title or a label; not capturing it")
    return {key: value for key, value in source.items() if key != "number"} | {
        "body": published_body(sanitize_body(str(source["body"]))),
    }


def capture_notes(repository: str, clone: Path, tag: str) -> tuple[dict, list[dict], dict, str]:
    """meta, commits, sources and the published top CHANGELOG section of one release."""
    match = VERSION.search(tag)
    if not match:
        raise ReleaseError(f"tag {tag!r} carries no X.Y.Z version")
    changelog = _file_at(Path(clone), tag, "CHANGELOG.md")
    if changelog is None:
        raise ReleaseError(f"{tag} has no CHANGELOG.md")
    expected = renderer.top_section(changelog)[2]
    date = HEADING_DATE.search(expected.partition("\n")[0].rstrip())
    if not date:
        raise ReleaseError(f"the top CHANGELOG.md heading at {tag} carries no date")
    previous = previous_tag(clone, tag)
    commits = to_render_json(release_range(clone, previous, tag, Gh(repository)))
    numbers = [commit["pr"] for commit in commits if isinstance(commit["pr"], int)]
    sources = {
        str(number): fixture_source(source)
        for number, source in renderer._source_prs(repository, numbers, strict=False).items()
    }
    meta = {
        "repository": repository, "version": match.group(1), "previous_tag": previous,
        "date": date.group(1), "source_sha": _git(clone, "rev-parse", f"{tag}^1").strip(),
    }
    return meta, commits, sources, expected


def _json_text(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
    if json.loads(text) != value:
        raise ReleaseError("rendered JSON does not round-trip")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    history = modes.add_parser("history", help="capture every tagged release transition")
    history.add_argument("--repository", required=True)
    history.add_argument("--clone", required=True, type=Path)
    history.add_argument("--out", required=True, type=Path)
    history.add_argument("--tag-pattern", default=TAG_PATTERN)
    history.add_argument("--captured", default=datetime.date.today().isoformat())
    notes = modes.add_parser("notes", help="capture one release's commits, sources and published notes section")
    notes.add_argument("--repository", required=True)
    notes.add_argument("--clone", required=True, type=Path)
    notes.add_argument("--tag", required=True)
    notes.add_argument("--out", required=True, type=Path, help="fixture directory to write")
    notes.add_argument("--with-rendered", action="store_true",
                       help=f"also write {RENDERED_SECTION}, the section the renderer produces (for a recorded divergence)")
    args = parser.parse_args(argv)
    if args.mode == "notes":
        return _notes_command(args)
    try:
        captured = capture_history(args.repository, args.clone, args.tag_pattern, args.captured)
    except (ReleaseError, json.JSONDecodeError) as error:
        sys.stderr.write(f"capture failed: {error}\n")
        return 1
    text = render(captured)
    if json.loads(text) != captured:
        sys.stderr.write("capture failed: rendered JSON does not round-trip\n")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    return 0


def _notes_command(args: argparse.Namespace) -> int:
    try:
        meta, commits, sources, expected = capture_notes(args.repository, args.clone, args.tag)
        texts = dict(zip(NOTES_FILES, (_json_text(meta), _json_text(commits), _json_text(sources))))
        # The section ends with the blank line that separates it from the next version; one newline ends the file.
        texts[EXPECTED_SECTION] = expected.rstrip("\n") + "\n"
        if args.with_rendered:
            heading, rendered = renderer.render_release(
                **meta, commits=commits, sources={int(number): {"number": int(number), **source}
                                                  for number, source in sources.items()},
            )
            texts[RENDERED_SECTION] = f"{heading}\n\n{rendered}\n"
    except (ReleaseError, json.JSONDecodeError, renderer.EnrichmentError) as error:
        sys.stderr.write(f"capture failed: {error}\n")
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (args.out / name).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
