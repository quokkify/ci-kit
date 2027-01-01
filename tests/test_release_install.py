"""Install the release jobs' own way into a fresh virtual environment and run the release commands there.

An import of a package that release.lock does not install, a package missing from the lock and a wrong
hash fail here. The install downloads from the package index.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
# Every release handler of cli.py (test_ci_kit_release_cli, test_release_doctor) and every command body
# (the three flow suites). The flow suites replace the GitHub client, so test_release_gh runs the real one.
# The other suites run the declaration loader, the renderer (test_release_render, test_release_replay) and
# the rest of the release package.
# This module is not in the list, so the new environment does not run it again.
SUITES = (
    "test_ci_kit_release_cli", "test_release_gh", "test_release_config", "test_release_doctor",
    "test_release_files", "test_release_commits", "test_release_prepare", "test_release_version",
    "test_release_flow_back_merge", "test_release_flow_cut_refresh", "test_release_flow_guard_tag",
    "test_release_render", "test_release_replay",
)
LOCK_PYTHON = re.search(
    r"--python-version=(\S+)", (ROOT / "requirements/release.lock").read_text(encoding="utf-8")
).group(1)
# The CI job that runs the suites. It never skips: another Python there is a failure, not a skip.
CI_JOB = "unit-tests"
# Installed distributions that nothing in release.in or fleet-build.in asks for, and the reverse.
UNEXPECTED = r"""
import re, sys
from importlib import metadata
from pathlib import Path
from pip._vendor.packaging.requirements import Requirement
from pip._vendor.packaging.utils import canonicalize_name

requirements = Path(sys.argv[1])
todo = (requirements / "release.in").read_text().split()
needed = set()
while todo:
    requirement = Requirement(todo.pop())
    name = canonicalize_name(requirement.name)
    if name in needed or (requirement.marker and not requirement.marker.evaluate({"extra": ""})):
        continue
    needed.add(name)
    try:
        todo += metadata.requires(name) or []
    except metadata.PackageNotFoundError:
        pass
build = [Requirement(pin).name for pin in (requirements / "fleet-build.in").read_text().split()]
needed |= {canonicalize_name(name) for name in [*build, "ci-kit"]}
installed = {canonicalize_name(dist.metadata["Name"]) for dist in metadata.distributions()}
if installed != needed:
    sys.exit(f"not needed: {sorted(installed - needed)}; missing: {sorted(needed - installed)}")
"""


def copy_checkout(target: Path) -> Path:
    shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns(".git", ".turbo", "node_modules", "__pycache__"))
    return target


def environment(venv: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "VIRTUAL_ENV", "CI_KIT_RENDERER")}
    env.update(PATH=f"{venv / 'bin'}{os.pathsep}{env['PATH']}", PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    return env


def install(tmp: Path, checkout: Path) -> tuple[Path, subprocess.CompletedProcess[str]]:
    """Run the install text of release-tag.yml on `checkout`, then check what it installed."""
    workspace, venv = tmp / "workspace", tmp / "venv"
    toolkit = workspace / ".toolkit"
    shutil.copytree(checkout / "tools", toolkit / "tools", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    shutil.copytree(checkout / "requirements", toolkit / "requirements")
    shutil.copyfile(checkout / "pyproject.toml", toolkit / "pyproject.toml")
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    # The outer Python may have the `copier` program on PATH; the release jobs have none.
    stub = venv / "bin/copier"
    stub.write_text("#!/bin/sh\necho 'copier stub: the release jobs install no copier' >&2\nexit 1\n", encoding="utf-8")
    stub.chmod(0o755)
    workflow = yaml.safe_load((ROOT / ".github/workflows/release-tag.yml").read_text(encoding="utf-8"))
    script = next(step["run"] for step in workflow["jobs"]["tag"]["steps"] if step.get("name") == "Install ci-kit")
    env = {**environment(venv), "GITHUB_WORKSPACE": str(workspace)}
    result = subprocess.run(["bash", "-c", script], cwd=tmp, env=env, capture_output=True, text=True, check=False)
    if result.returncode == 0:
        result = subprocess.run(
            [str(venv / "bin/python"), "-I", "-c", UNEXPECTED, str(toolkit / "requirements")],
            capture_output=True, text=True, check=False,
        )
    return venv, result


def run_suites(venv: Path, checkout: Path, *suites: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(venv / "bin/python"), "-B", "-m", "unittest", *suites],
        cwd=checkout / "tests", env=environment(venv), capture_output=True, text=True, check=False,
    )


class ReleaseInstallPythonTests(unittest.TestCase):
    def test_the_ci_job_runs_the_python_of_the_release_lock(self) -> None:
        workflow = yaml.safe_load((ROOT / ".github/workflows/validate-toolkit.yml").read_text(encoding="utf-8"))
        steps = workflow["jobs"][CI_JOB]["steps"]
        (python,) = [step["with"]["python-version"] for step in steps if step.get("name") == "Set up Python"]
        self.assertEqual(python, LOCK_PYTHON)


@unittest.skipUnless(
    "%d.%d" % sys.version_info[:2] == LOCK_PYTHON or os.environ.get("GITHUB_JOB") == CI_JOB,
    f"requirements/release.lock is made for Python {LOCK_PYTHON}; run this suite with it",
)
class ReleaseInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.tmp = Path(directory.name).resolve()
        cls.checkout = copy_checkout(cls.tmp / "checkout")
        cls.venv, cls.installed = install(cls.tmp, cls.checkout)

    def test_the_release_suites_pass_with_only_the_release_install(self) -> None:
        self.assertEqual(self.installed.returncode, 0, self.installed.stderr)
        result = run_suites(self.venv, self.checkout, *SUITES)
        self.assertEqual(result.returncode, 0, result.stderr[-6000:])

    def test_a_use_of_something_not_installed_fails(self) -> None:
        handler = ("tools/ci_kit/cli.py", "    def handler(args: argparse.Namespace) -> int:\n", " " * 8, "test_ci_kit_release_cli")
        client = ("tools/ci_kit/release/gh.py", '        label = f"gh api {method} {path}"\n', " " * 8, "test_release_gh")
        renderer = ("scripts/enrich_release_notes.py",
                    "def _dependency_rows(entry: Entry) -> list[tuple[str, str | None, str]]:\n", " " * 4, "test_release_render")
        cases = {
            "an import": (handler, "import copier", "No module named 'copier'"),
            "an import by name": (handler, 'importlib.import_module("copier")', "No module named 'copier'"),
            "a module run": (handler, 'subprocess.run([sys.executable, "-m", "copier"], check=True)', "No module named copier"),
            "a program run": (handler, 'subprocess.run(["copier", "--version"], check=True)', "copier stub"),
            "an import in the GitHub client": (client, "import copier", "No module named 'copier'"),
            "an import in the renderer": (renderer, "import copier", "No module named 'copier'"),
        }
        for label, ((path, marker, indent, suite), line, fragment) in cases.items():
            with self.subTest(label):
                # The suite that finds the use; the whole list takes much longer.
                self.assertIn(suite, SUITES)
                source = self.checkout / path
                original = source.read_text(encoding="utf-8")
                self.assertIn(marker, original)
                source.write_text(original.replace(marker, f"{marker}{indent}{line}\n"), encoding="utf-8")
                try:
                    result = run_suites(self.venv, self.checkout, "--failfast", suite)
                finally:
                    source.write_text(original, encoding="utf-8")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(fragment, result.stderr)

    def assert_install_rejects(self, change, fragment: str, name: str = "release.lock") -> None:
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory).resolve()
            checkout = tmp / "checkout"
            for part in ("tools", "requirements"):
                shutil.copytree(ROOT / part, checkout / part, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copyfile(ROOT / "pyproject.toml", checkout / "pyproject.toml")
            lock = checkout / "requirements" / name
            lock.write_text(change(lock.read_text(encoding="utf-8")), encoding="utf-8")
            _, result = install(tmp, checkout)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(fragment, result.stderr)

    def test_a_package_missing_from_the_lock_fails(self) -> None:
        name = transitive_package()
        self.assert_install_rejects(lambda text: without(text, name), f"missing: ['{name}']")

    def test_a_package_that_nothing_needs_fails(self) -> None:
        fleet = (ROOT / "requirements/fleet.lock").read_text(encoding="utf-8")
        self.assert_install_rejects(lambda text: text + block(fleet, "copier"), "not needed: ['copier']")

    def test_a_package_only_in_the_build_lock_fails(self) -> None:
        fleet = (ROOT / "requirements/fleet.lock").read_text(encoding="utf-8")
        self.assert_install_rejects(
            lambda text: text + block(fleet, "copier"), "not needed: ['copier']", "fleet-build.lock"
        )

    def test_a_wrong_hash_fails(self) -> None:
        def change(text: str) -> str:
            old = block(text, transitive_package())
            return text.replace(old, re.sub(r"sha256:[0-9a-f]{64}", "sha256:" + "0" * 64, old))

        self.assert_install_rejects(change, "DO NOT MATCH THE HASHES")


def transitive_package() -> str:
    """Return a package that release.lock holds and release.in does not name."""
    requirements = ROOT / "requirements"
    pinned = {pin.partition("==")[0].lower() for pin in (requirements / "release.in").read_text(encoding="utf-8").split()}
    locked = re.findall(r"(?m)^([\w.-]+)==", (requirements / "release.lock").read_text(encoding="utf-8"))
    return next(name for name in locked if name not in pinned)


def block(lock: str, name: str) -> str:
    """Return the requirement line of `name` with the indented lines under it."""
    return re.search(rf"(?m)^{name}==.*\n(?: .*\n)*", lock).group(0)


def without(lock: str, name: str) -> str:
    return lock.replace(block(lock, name), "")


if __name__ == "__main__":
    unittest.main()
