"""Build private delivery fixtures from two fixed source trees outside the checkout."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

PINS = ("34335b0573ae61cc77a34ca67f541af590bb2741", "4ba5fb15d3bca6ac5f018e2f123c8dcc4ae72310")
PACKAGES = ("packages/cli", "packages/core", "packages/plugin-api", "plugins/builtin/junit", "providers/github")
COLLECTOR = Path("actions/junit-step-summary/junit_step_summary.py")
NPM = ["--offline", "--ignore-scripts", "--no-audit", "--no-fund"]


def run(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, timeout=300)


def manifest(folder):
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected bridge layout at {old}")
    return text.replace(old, new)


def build(root, pin, packages):
    source = root / pin
    archive = subprocess.check_output(["git", "archive", "--format=tar", pin])
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(source, filter="data")
    a, b, c = (root / "artifacts" / pin / mode for mode in "ABC")
    for folder in (a, b, c):
        folder.mkdir(parents=True)
    for folder in ("tools/ci_kit", "requirements"):
        shutil.copytree(source / folder, c / folder)
    shutil.copyfile(source / "pyproject.toml", c / "pyproject.toml")
    collector = (source / COLLECTOR).read_text() + f"\n# Build {pin}\n"
    (c / "collector.py").write_text(collector)
    if not packages.exists():
        packages.mkdir()
        run(c, sys.executable, "-I", "-m", "pip", "download", "--require-hashes", "--no-deps",
            "--only-binary=:all:", "-r", "requirements/fleet-build.lock", "-r", "requirements/fleet.lock",
            "--dest", packages)
    else:
        for lock in ("fleet-build.lock", "fleet.lock"):
            assert (c / "requirements" / lock).read_bytes() == (root / PINS[0] / "requirements" / lock).read_bytes()

    run(source, "pnpm", "install", "--frozen-lockfile", "--ignore-scripts")
    run(source, "pnpm", "build")
    main = source / "packages/cli/dist/main.js"
    main.write_text(f"// Build {pin}\n" + main.read_text())
    bridge = source / "plugins/builtin/junit/dist/bridge.js"
    original = bridge.read_text()
    # The unmodified workspace URL escapes the npm package. Relocate only the staging copy.
    bridge.write_text(replace_once(original, "../../../../" + str(COLLECTOR), "./collector.py"))
    (bridge.parent / "collector.py").write_text(collector)
    for name in PACKAGES:
        path = source / name / "package.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "files": ["dist"]}))
        run(source, "pnpm", "--dir", name, "pack", "--pack-destination", a)
    commander = (source / "packages/cli/node_modules/commander").resolve()
    run(a, "npm", "pack", "--offline", "--ignore-scripts", commander)
    (a / "package.json").write_text('{"name":"p5-tool","private":true}\n')
    tarballs = sorted("./" + p.name for p in a.glob("*.tgz"))
    assert len(tarballs) == len(PACKAGES) + 1
    run(a, "npm", "install", "--package-lock-only", *NPM, *tarballs)
    locked = json.loads((a / "package-lock.json").read_text())["packages"]
    assert len(locked) == len(tarballs) + 1
    for name, item in locked.items():
        if name:
            assert item["resolved"].startswith("file:") and item["integrity"].startswith("sha512-")

    # B embeds the script. Materialize it only inside the bridge's existing private temp dir.
    code = replace_once(original, 'const collector = fileURLToPath(new URL("../../../../' +
                        str(COLLECTOR) + '", import.meta.url));', 'import { writeFile } from "node:fs/promises";')
    code = replace_once(code, "async function execute(python, cwd, env) {", """async function execute(python, cwd, env) {
    const collector = join(cwd, "collector.py");
    await writeFile(collector, Buffer.from("%s", "base64"), {flag:"wx", mode:0o600});""" %
                        base64.b64encode(collector.encode()).decode())
    bridge.write_text(code)
    run(source, "esbuild", main, "--bundle", "--platform=node", "--format=esm", "--target=node24",
        "--banner:js=// Build " + pin + '\nimport {createRequire} from "node:module";const require=createRequire(import.meta.url);',
        "--outfile=" + str(b / "ci-kit.mjs"))
    assert list(b.iterdir()) == [b / "ci-kit.mjs"]
    return {mode: manifest(folder) for mode, folder in zip("ABC", (a, b, c))}
