"""Run the Python CLI and the TypeScript bundle on the same fixtures and compare the results."""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = Path(__file__).resolve().parent / "commands"
KNOWN = ROOT / "plugins/builtin/decisions/known-differences"
REFERENCE = [sys.executable, "-m", "ci_kit.cli"]
# Fixture modules import this file by name and reuse the fixtures of the shadow scripts.
sys.modules.setdefault("compare_commands", sys.modules[__name__])
sys.path.append(str(ROOT / "tests"))


@dataclass(frozen=True)
class Case:
    name: str
    args: tuple[str, ...]
    build: Callable[[Path], Mapping[str, str] | None]
    difference: str = ""


def load_commands(directory: Path = COMMANDS) -> dict:
    modules = {}
    for path in sorted(directory.glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"command_fixtures_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules[path.stem.replace("_", "-")] = module
    return modules


def run(argv: list[str], cwd: str) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", cwd), "PYTHONPATH": str(ROOT / "tools")}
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
        placeholders = {"repo": fixture, **(case.build(Path(fixture)) or {})}
        args = [command]
        for arg in case.args:
            for key, value in placeholders.items():
                arg = arg.replace("{" + key + "}", value)
            args.append(arg)
        results = [run(side + args, cwd) for side in (REFERENCE, candidate)]
    reference, result = ((item.returncode, item.stdout, item.stderr) for item in results)
    if case.difference:
        return "unused difference: the results are equal" if reference == result else None
    if b"Traceback (most recent call last)" in reference[2]:
        return f"reference traceback: {reference[2].decode(errors='replace').strip().splitlines()[-1]}"
    if reference != result:
        return f"(code, stdout, stderr)\n  reference {reference}\n  candidate {result}"
    return None


def compare(candidate: list[str], name: str | None = None, commands: Path = COMMANDS, known: Path = KNOWN) -> list[str]:
    modules = load_commands(commands)
    selected = [name] if name else list(modules)
    failures = []
    if not selected:
        print(f"No fixture modules in {commands}")
        return [str(commands)]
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
        cases = modules[command].CASES
        with ThreadPoolExecutor(max_workers=8) as pool:
            problems = list(pool.map(lambda case: check(command, case, candidate, known), cases))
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
