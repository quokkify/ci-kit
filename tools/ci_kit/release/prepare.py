"""Render the release section and the version files of a checkout, and check that a checkout holds them."""
from __future__ import annotations

import contextlib
import functools
import shutil
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from ci_kit.release.commits import Commit, is_generated, last_tag, release_range, to_render_json
from ci_kit.release.config import ReleaseConfig
from ci_kit.release.errors import ReleaseError
from ci_kit.release.files import check_version_files, update_version_files
from ci_kit.release.gh import Gh

CHANGELOG = "CHANGELOG.md"
RENDERER_ENV = "CI_KIT_RENDERER"
_DEFAULT_RENDERER = Path(__file__).resolve().parents[3] / "scripts/enrich_release_notes.py"
# Set by `private_renderer`: the copy every renderer use in this process goes to while it is active.
_private_renderer: Path | None = None


@dataclass(frozen=True)
class Prepared:
    changed: bool
    notes: str
    source_sha: str
    paths: tuple[str, ...]


def _git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=repo, encoding="utf-8",
                                errors="replace", capture_output=True, check=False)
    except OSError as error:
        raise ReleaseError(f"cannot run git in {repo}: {error}") from error
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise ReleaseError(f"git {' '.join(args)} failed: {lines[-1] if lines else 'no output'}")
    return result.stdout


def _renderer_path() -> Path:
    if _private_renderer is not None:
        return _private_renderer
    return _configured_renderer()


def _configured_renderer() -> Path:
    path = Path(os.environ.get(RENDERER_ENV) or _DEFAULT_RENDERER)
    if not path.is_file():
        raise ReleaseError(f"renderer not found at {path}; set {RENDERER_ENV} to the toolkit's "
                           "scripts/enrich_release_notes.py")
    return path


@functools.cache
def _load(path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("ci_kit_release_renderer", path)
    if spec is None or spec.loader is None:
        raise ReleaseError(f"renderer at {path} cannot be imported")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_renderer() -> types.ModuleType:
    return _load(_renderer_path())


@contextlib.contextmanager
def private_renderer() -> Iterator[Path]:
    """Copy the configured renderer outside any checkout and send every use in this process to the copy, both the
    in-process load and the subprocess, until the block ends. Enter it before a command changes the work tree:
    the toolkit may be checked out inside the caller's tree, where a switch can replace the file. Yields the
    original path, so the caller can check that the checkout does not track it."""
    global _private_renderer
    original = _configured_renderer()
    with tempfile.TemporaryDirectory(prefix="ci-kit-renderer-") as directory:
        copy = Path(directory) / original.name
        try:
            shutil.copyfile(original, copy)
        except OSError as error:
            raise ReleaseError(f"cannot copy the renderer {original}: {error}") from error
        previous, _private_renderer = _private_renderer, copy
        try:
            yield original
        finally:
            _private_renderer = previous


def source_commit(repo: Path, ref: str = "HEAD") -> str:
    """The newest first-parent commit of `ref` that a release did not generate: the commit notes are rendered from."""
    for line in _git(repo, "log", "--first-parent", "--format=%H%x00%s", ref, "--").splitlines():
        sha, _, subject = line.partition("\x00")
        if not is_generated(subject):
            return sha
    raise ReleaseError(f"{ref} has no commit that a release did not generate")


def section_at(repo: Path, rev: str, version: str) -> str | None:
    """The top CHANGELOG section of `rev`, stripped, when it is the section of `version`."""
    listed = _git(repo, "ls-tree", "--name-only", rev, "--", CHANGELOG).strip()
    if not listed:
        return None
    text = _git(repo, "show", f"{rev}:{CHANGELOG}")
    renderer = load_renderer()
    info = renderer.top_section_info(text)
    if info is None or info[0] != version:
        return None
    return renderer.top_section(text)[2].strip()


def _render(argv: list[str], cwd: Path) -> None:
    try:
        result = subprocess.run(argv, cwd=cwd, encoding="utf-8", errors="replace", capture_output=True, check=False)
    except OSError as error:
        raise ReleaseError(f"cannot run the renderer: {error}") from error
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise ReleaseError(f"the renderer failed: {lines[-1] if lines else f'exit code {result.returncode}'}")


def prepare(repo: Path, *, version: str, repository: str, date: str, config: ReleaseConfig, gh: Gh,
            commits: Sequence[Commit] | None = None) -> Prepared:
    """Write the release section of `version` into CHANGELOG.md and the version into the declared files.

    `commits` is the release range when the caller already computed it; otherwise it is read through `gh`."""
    changelog = repo / CHANGELOG
    if changelog.is_symlink():
        raise ReleaseError(f"{CHANGELOG} is a symbolic link; a release writes only a regular file")
    if changelog.exists() and not changelog.is_file():
        raise ReleaseError(f"{CHANGELOG} is not a regular file")
    renderer = _renderer_path()
    last = last_tag(repo)
    if commits is None:
        commits = release_range(repo, last, "HEAD", gh)
    source = source_commit(repo)
    created = not changelog.exists()
    with tempfile.TemporaryDirectory(prefix="ci-kit-release-") as directory:
        work = Path(directory)
        (work / "commits.json").write_text(json.dumps(to_render_json(commits)), encoding="utf-8")
        argv = [
            sys.executable, "-I", str(renderer), "--render-release", "--repository", repository,
            "--version", version, *(["--previous-tag", last] if last else []), "--date", date,
            "--commits", str(work / "commits.json"), "--changelog", str(changelog),
            "--notes-out", str(work / "notes.md"), "--source-sha", source,
        ]
        if created:
            changelog.write_text("", encoding="utf-8")
        try:
            _render(argv, work)
        except ReleaseError:
            if created:
                changelog.unlink(missing_ok=True)
            raise
        notes = (work / "notes.md").read_text(encoding="utf-8").strip()
    written = update_version_files(repo, config, version)
    paths = (CHANGELOG, *(path.as_posix() for path in written))
    changed = bool(_git(repo, "status", "--porcelain", "--", *paths).strip())
    return Prepared(changed=changed, notes=notes, source_sha=source, paths=paths)


def check(repo: Path, *, version: str, config: ReleaseConfig) -> list[str]:
    """Offline: report every way the checkout differs from what `prepare` would leave for `version`."""
    problems: list[str] = []
    changelog = repo / CHANGELOG
    if not changelog.is_file():
        problems.append(f"{CHANGELOG} is missing")
    else:
        info = load_renderer().top_section_info(changelog.read_text(encoding="utf-8"))
        if info is None:
            problems.append(f"{CHANGELOG} has no version section, expected {version}")
        elif info[0] != version:
            problems.append(f"{CHANGELOG} top section is {info[0]}, expected {version}")
        elif info[1] is None:
            problems.append(f"{CHANGELOG} top section has no source marker")
        else:
            head = source_commit(repo)
            if info[1] != head:
                problems.append(f"{CHANGELOG} top section was rendered from {info[1]}, the branch head is {head}")
    return problems + check_version_files(repo, config, version)
