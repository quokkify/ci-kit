#!/usr/bin/env python3
"""Capture real release history from a read-only clone for the release-engine replay tests."""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_kit.release.commits import (  # noqa: E402
    TAG_PATTERN, apply_override, merged_shas, parse_commit, pull_request_override,
)
from ci_kit.release.errors import ReleaseError  # noqa: E402
from ci_kit.release.gh import Gh  # noqa: E402

CONFIG_PATHS = (".github/release-please/config.json", "release-please-config.json")
# Release Please DEFAULT_CHANGELOG_SECTIONS (build/src/util/filter-commits.js): the types it does not hide.
DEFAULT_SECTION_TYPES = ["feat", "fix", "perf", "revert"]
DROPPED_TRAILERS = re.compile(r"^\s*(?:co-authored-by|signed-off-by):", re.IGNORECASE)
EMAIL = re.compile(r"\S+@\S+\.\S+")
VERSION = re.compile(r"(\d+\.\d+\.\d+)$")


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


def _pull(gh: Gh, number: int, pulls: dict[int, Any]) -> Any:
    if number not in pulls:
        try:
            pulls[number] = gh.api("GET", f"repos/{gh.repository}/pulls/{number}")
        except ReleaseError as error:
            if error.status != 404:
                raise
            pulls[number] = None
    return pulls[number]


def _commit_entries(gh: Gh, sha: str, parents: list[str], subject: str, body: str,
                    pulls: dict[int, Any]) -> list[dict]:
    """The commit as Release Please saw it: merges under their PR title, the merging PR's override applied."""
    shas = merged_shas(sha, body)
    if len(parents) >= 2:
        for pull in gh.api("GET", f"repos/{gh.repository}/commits/{sha}/pulls") or ():
            if pull.get("merge_commit_sha") == sha:
                pulls[pull["number"]] = pull
                subject, body = f"{pull['title']} (#{pull['number']})", ""
                break
        else:
            sys.stderr.write(f"merge commit {sha[:12]} has no pull request; keeping its own subject\n")
    commit = parse_commit(sha, subject, sanitize_body(body).strip())
    pull = _pull(gh, commit.pr, pulls) if commit.pr is not None else None
    override = pull_request_override(pull, commit.pr, shas) if pull is not None else None
    commits = apply_override(commit, sanitize_body(override)) if override else [commit]
    return [{"sha": c.sha, "subject": c.subject, "body": c.body} for c in commits]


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    history = modes.add_parser("history", help="capture every tagged release transition")
    history.add_argument("--repository", required=True)
    history.add_argument("--clone", required=True, type=Path)
    history.add_argument("--out", required=True, type=Path)
    history.add_argument("--tag-pattern", default=TAG_PATTERN)
    history.add_argument("--captured", default=datetime.date.today().isoformat())
    args = parser.parse_args(argv)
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


if __name__ == "__main__":
    raise SystemExit(main())
