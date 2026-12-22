"""Compare the TypeScript preview with each Java workflow auto-detection block."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CASES = (
    ("pom.xml",),
    ("build.gradle",),
    ("build.gradle.kts",),
    ("pom.xml", "build.gradle"),
    (),
    ("gradlew",),
    ("mvnw",),
    ("gradlew+x",),
    ("gradlew+x", "pom.xml"),
    ("gradlew", "pom.xml"),
)


def detectors():
    workflow = yaml.safe_load((ROOT / ".github/workflows/java-ci.yml").read_text())
    for job in ("ci", "checks", "test"):
        steps = {step["name"]: step for step in workflow["jobs"][job]["steps"] if "name" in step}
        for name in ("Resolve build tool for dependency cache", "Resolve build tool and commands"):
            script = steps[name]["run"]
            start = script.index('tool="$BUILD_TOOL"')
            # Stop before cache output or command preparation can change the fixture.
            end = script.index('echo "tool=$tool"' if name.endswith("cache") else 'case "$tool" in', start)
            yield script[start:end] + 'printf "%s\\n" "$tool"'


def fixture(repo, markers):
    for marker in markers:
        path = repo / marker.removesuffix("+x")
        path.touch()
        path.chmod(0o755 if marker.endswith("+x") else 0o644)


def matches(repo, scripts):
    env = {"PATH": os.environ["PATH"]}
    candidate = subprocess.run(
        ["ci-kit", "java-build-tool", "--repo", str(repo), "--format", "json"],
        cwd=repo, env=env, capture_output=True, timeout=5,
    )
    for script in scripts:
        ref = subprocess.run(
            ["bash", "-ec", script], cwd=repo, env={**env, "BUILD_TOOL": "auto"},
            capture_output=True, timeout=5,
        )
        if candidate.returncode != ref.returncode or candidate.stderr != ref.stderr:
            return False
        if ref.returncode == 0:
            if json.loads(candidate.stdout) != {"tool": ref.stdout.decode().strip()}:
                return False
        elif ref.returncode != 2 or candidate.stdout or ref.stdout:
            return False
    return True


def main():
    scripts = list(detectors())
    for markers in CASES:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            fixture(repo, markers)
            try:
                if matches(repo, scripts):
                    continue
            except (OSError, ValueError, subprocess.TimeoutExpired, RecursionError):
                pass
            print("::warning title=Java build tool shadow::Comparison failed.")
            return
    print(f"Java build tool shadow matched {len(CASES)} fixtures across {len(scripts)} workflow blocks.")


if __name__ == "__main__":
    main()
