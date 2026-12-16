"""Opt-in P5 measurements. Never install into the checkout or publish packages."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from build import NPM, PINS, build, manifest, run

HERE = Path(__file__).resolve().parent
NODE = Path(shutil.which("node")).resolve()
EXPECTED = dict(files="1", tests="7", passed="2", failures="1", errors="2", skipped="2", duration="1.25")
ENTRY = dict(A="node_modules/@quokkify/ci-kit/dist/main.js", B="ci-kit.mjs", C="collector.py")


def elapsed(start):
    return round((time.perf_counter() - start) * 1000, 2)


class BadDigest(Exception):
    pass


def install(source, trusted, tool, cache, wheels, mode):
    start = time.perf_counter()
    if any(p.is_symlink() for p in source.rglob("*")) or manifest(source) != trusted:
        raise BadDigest
    shutil.copytree(source, tool)
    if mode == "A":
        run(tool, "npm", "ci", *NPM, "--cache", cache)
        for archive in tool.glob("*.tgz"):
            archive.unlink()
    elif mode == "C":
        run(tool, sys.executable, "-I", "-m", "venv", "venv")
        pip = [tool / "venv/bin/python", "-I", "-m", "pip", "install", "--no-deps",
               "--no-index", "--find-links", wheels, "--cache-dir", cache, "--disable-pip-version-check"]
        run(tool, *pip, "--require-hashes", "--only-binary=:all:", "-r", "requirements/fleet-build.lock")
        run(tool, *pip, "--require-hashes", "--no-build-isolation", "-r", "requirements/fleet.lock")
        run(tool, *pip, "--no-build-isolation", ".")
        for directory in ("build", "tools", "requirements"):
            shutil.rmtree(tool / directory)
        (tool / "pyproject.toml").unlink()
    return elapsed(start)


def exercise(java, tool, mode, pin, offline=False):
    entry = tool / ENTRY[mode]
    assert pin in entry.read_text()
    env = {"HOME": str(tool.parent), "PATH": "/usr/bin:/bin", "GITHUB_WORKSPACE": str(java),
           "pythonLocation": str(Path(sys.executable).parent.parent)}
    prefix = [sys.executable, "-I", HERE / "offline.py"] if offline else []

    def invoke(*args):
        start = time.perf_counter()
        result = subprocess.run([*prefix, *args], env=env, cwd=java, text=True,
                                stdout=subprocess.PIPE, timeout=90, check=True)
        return result.stdout, elapsed(start)

    if mode == "C":
        help_text, help_ms = invoke(tool / "venv/bin/ci-kit", "--help")
        output = tool.parent / "outputs"
        output.write_text("")
        env.update(GITHUB_OUTPUT=str(output), JUNIT_PATHS="target/surefire-reports/*.xml")
        _, junit_ms = invoke(tool / "venv/bin/python", "-I", "-B", entry)
        data = dict(line.split("=", 1) for line in output.read_text().splitlines())
        assert data["has-failures"] == "true"
    else:
        help_text, help_ms = invoke(NODE, entry, "--help")
        text, junit_ms = invoke(NODE, entry, "junit", "summary", "--format", "json",
                                "--paths", "target/surefire-reports/*.xml", "--fail-on-missing")
        data = json.loads(text)
        assert data["hasFailures"] is True
    assert "usage:" in help_text.lower()
    assert all(data[k] == v for k, v in EXPECTED.items()), data
    return help_ms, junit_ms


def measure(root, mode, pins):
    lab = root / mode
    java = shutil.copytree(HERE.parents[1] / "fixtures/java", lab / "consumer")
    reports = java / "target/surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-App.xml").write_text(
        '<testsuite tests="7" failures="1" errors="2" skipped="2" time="1.25"/>'
    )
    before = manifest(java)
    assert (java / "pom.xml").exists() and not (java / "package.json").exists()
    cache = lab / "cache"
    tool = lab / "tool"
    previous, current = PINS

    def restore(pin):
        return install(root / "artifacts" / pin / mode, pins[pin][mode], tool, cache, root / "wheels", mode)

    # A bad input must fail at the digest gate, before staging or invoking any installer.
    corrupt = shutil.copytree(root / "artifacts" / current / mode, lab / "corrupt")
    victim = next(corrupt.glob("quokkify-ci-kit-*.tgz")) if mode == "A" else corrupt / ENTRY[mode]
    with victim.open("ab") as stream:
        stream.write(b"\nmodified\n")
    try:
        install(corrupt, pins[current][mode], tool, cache, root / "wheels", mode)
    except BadDigest:
        assert not tool.exists() and not cache.exists()
    else:
        raise AssertionError("Tampered artifact accepted")

    cold = restore(current)
    size = sum(p.stat().st_size for p in tool.rglob("*") if p.is_file() and not p.is_symlink())
    help_ms, junit_ms = exercise(java, tool, mode, current)
    exercise(java, tool, mode, current, offline=True)
    shutil.rmtree(tool)
    warm = restore(current)
    exercise(java, tool, mode, current)
    shutil.rmtree(tool)
    restore(previous)
    exercise(java, tool, mode, previous, offline=True)
    assert before == manifest(java) and not (java / "package.json").exists()
    return dict(method=mode, cold_ms=cold, warm_ms=warm, bytes=size, help_ms=help_ms, junit_ms=junit_ms,
                root_clean=True, offline=True, refused=True, rollback=True)


def main():
    host = f"{platform.system()}-{platform.machine()}"
    if host not in ("Darwin-arm64", "Linux-x86_64") or not __debug__:
        raise RuntimeError("Use a supported native host without Python optimization")
    print(host, sys.version, flush=True)
    for program in ("node", "npm", "pnpm", "esbuild"):
        run(HERE, program, "--version")
    with tempfile.TemporaryDirectory(prefix="ci-delivery-") as path:
        root = Path(path).resolve()
        os.environ.update(TURBO_TELEMETRY_DISABLED="1", npm_config_audit="false", npm_config_fund="false")
        pins = {pin: build(root, pin, root / "wheels") for pin in PINS}
        rows = []
        for mode in "ABC":
            row = measure(root, mode, pins)
            print("P5", host, json.dumps(row), flush=True)
            rows.append(row)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
                print(f"## Delivery on {host}\n\nAll root, offline, tamper and rollback checks passed.\n", file=summary)
                print("| Method | Cold ms | Warm ms | Bytes | Help ms | JUnit ms |\n|---|---:|---:|---:|---:|---:|", file=summary)
                for row in rows:
                    print("| {method} | {cold_ms} | {warm_ms} | {bytes} | {help_ms} | {junit_ms} |".format(**row), file=summary)


if __name__ == "__main__":
    main()
