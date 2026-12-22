"""Run the Python CLI and the TypeScript bundle on the same fixtures and compare the results."""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = Path(__file__).resolve().parent / "commands"
KNOWN = ROOT / "plugins/builtin/decisions/known-differences"
REFERENCE = [sys.executable, "-m", "ci_kit.cli"]
# A Node.js stack trace, or what the host prints when a command breaks instead of deciding.
CRASH = re.compile(
    rb"^\s+at .+:\d+:\d+\)?$|^Node\.js v\d"
    rb"|^(Command execution failed|Invalid command outcome|Could not complete the command)$", re.MULTILINE)
NOT_DECISIONS = {"junit", "help"}
# Fixture modules import this file by name and reuse the fixtures of the shadow scripts.
sys.modules.setdefault("compare_commands", sys.modules[__name__])
sys.path.append(str(ROOT / "tests"))


@dataclass(frozen=True)
class Case:
    name: str
    args: tuple[str, ...]
    build: Callable[[Path], Mapping[str, str] | None]
    difference: str = ""
    env: Mapping[str, str] = field(default_factory=dict)  # added to the environment of both sides
    files: tuple[str, ...] = ()  # below the fixture; their bytes are compared, with or without a difference
    code: int | None = None  # the exit code the candidate must return


def load_commands(directory: Path = COMMANDS) -> dict:
    modules = {}
    for path in sorted(directory.glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"command_fixtures_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules[path.stem.replace("_", "-")] = module
    return modules


def run(argv: list[str], cwd: str, extra: Mapping[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", cwd), "PYTHONPATH": str(ROOT / "tools"),
           **(extra or {})}
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=60)


def headings(command: str, known: Path) -> set[str]:
    paths = (known / "common.md", known / f"{command}.md")
    return {line.lstrip("#").strip()
            for path in paths if path.is_file()
            for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")}


def check(command: str, case: Case, candidate: list[str], known: Path) -> str | None:
    if case.difference and case.difference not in headings(command, known):
        return f"no heading {case.difference!r} in the known differences"
    with tempfile.TemporaryDirectory() as fixture, tempfile.TemporaryDirectory() as cwd:
        root = Path(fixture)

        def build() -> list[str]:
            placeholders = {"repo": fixture, **(case.build(root) or {})}
            args = [command]
            for arg in case.args:
                for key, value in placeholders.items():
                    arg = arg.replace("{" + key + "}", value)
                args.append(arg)
            return args

        def read() -> dict[str, bytes | None]:
            return {name: (root / name).read_bytes() if (root / name).is_file() else None for name in case.files}

        args = build()
        first = run(REFERENCE + args, cwd, case.env)
        written = [read()]
        if case.files:  # a command may append to them, so the candidate gets a fixture of its own
            for item in root.iterdir():
                shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()
            args = build()
        second = run(candidate + args, cwd, case.env)
        written.append(read())
    reference, result = ((item.returncode, item.stdout, item.stderr) for item in (first, second))
    if case.code is not None and result[0] != case.code:
        return f"candidate returned exit code {result[0]} instead of {case.code}: {result}"
    if case.files and not any(content is not None for content in written[0].values()):
        return f"the reference has none of the files {case.files}"
    if written[0] != written[1]:
        return f"files\n  reference {written[0]}\n  candidate {written[1]}"
    if case.difference:
        if result[0] not in (0, 1, 2) or not (result[1] or result[2]) or CRASH.search(result[2]):
            return f"candidate crashed: (code, stdout, stderr) {result}"
        return "unused difference: the results are equal" if reference == result else None
    if b"Traceback (most recent call last)" in reference[2]:
        return f"reference traceback: {reference[2].decode(errors='replace').strip().splitlines()[-1]}"
    if reference != result:
        return f"(code, stdout, stderr)\n  reference {reference}\n  candidate {result}"
    return None


def unfixtured(candidate: list[str], modules: Mapping) -> list[str]:
    with tempfile.TemporaryDirectory() as cwd:
        result = run([*candidate, "--help"], cwd)
    _, found, listing = result.stdout.decode(errors="replace").partition("\nCommands:\n")
    if result.returncode or not found:
        print("Cannot read the command list in the --help of the candidate")
        return ["--help"]
    missing = [name for name in re.findall(r"(?m)^  ([a-z][\w-]*)", listing)
               if name not in NOT_DECISIONS and name not in modules]
    for name in missing:
        print(f"{name}: registered command without a fixture module")
    return missing


def checked(command: str, case: Case, candidate: list[str], known: Path) -> str | None:
    try:
        return check(command, case, candidate, known)
    except Exception as error:  # a broken fixture or a hang must not hide the other results
        return f"{type(error).__name__}: {error}"


def compare(candidate: list[str], name: str | None = None, commands: Path = COMMANDS, known: Path = KNOWN) -> list[str]:
    modules = load_commands(commands)
    selected = [name] if name else list(modules)
    if not selected:
        print(f"No fixture modules in {commands}")
        return [str(commands)]
    failures = [] if name else unfixtured(candidate, modules)
    for command in selected:
        if command not in modules:
            print(f"{command}: no fixture module")
            failures.append(command)
            continue
        with tempfile.TemporaryDirectory() as cwd:
            help_result = run([*candidate, command, "--help"], cwd)
        if help_result.returncode or f" {command} [".encode() not in help_result.stdout:
            print(f"{command}: not a registered command of the candidate")
            failures.append(command)
            continue
        cases = getattr(modules[command], "CASES", None)
        if cases is None:
            with tempfile.TemporaryDirectory() as cwd:
                in_python = not run([*REFERENCE, command, "--help"], cwd).returncode
            if in_python:
                print(f"{command}: the Python CLI has this command, but its fixture module has no CASES")
                failures.append(command)
            else:
                print(f"{command}: no Python version to compare with")
            continue
        if all(case.difference for case in cases):
            print(f"{command}: no cases without a difference")
            failures.append(command)
            continue
        with ThreadPoolExecutor(max_workers=8) as pool:
            problems = list(pool.map(lambda case: checked(command, case, candidate, known), cases))
        for case, problem in zip(cases, problems, strict=True):
            if problem:
                print(f"{command}/{case.name}: {problem}")
                failures.append(f"{command}/{case.name}")
        print(f"{command}: {len(cases)} cases, {sum(map(bool, problems))} mismatches")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "dist/ci-kit.mjs", help="candidate bundle")
    parser.add_argument("--command", help="compare only this command")
    args = parser.parse_args(argv)
    candidate = [shutil.which("node") or "node", str(args.bundle.resolve())]
    return int(bool(compare(candidate, name=args.command)))


if __name__ == "__main__":
    raise SystemExit(main())
