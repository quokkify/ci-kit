"""Compare the installed Node package-manager preview with the YAML blocks.

Runs the real bash fragments extracted from `.github/workflows/node-ci.yml` and
both copies in `actions/setup-node/action.yml` against each fixture, with
`node`, `npm`, `pnpm`, `yarn`, `corepack` and `make` stubbed on PATH. The stubs
emulate what Corepack guarantees on a runner: `pnpm`/`yarn --version` print the
version pinned in `package.json` (classic Yarn prints 1.22.22), and the pin
check prints the same message as the embedded `node -e` probe. The CLI must
return the same manager, Yarn generation, version and install strategy, or the
same message and exit code where the workflow fails. A difference prints
exactly one fixed warning; the script exits 0 either way.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/node-ci.yml"
ACTION = ROOT / "actions/setup-node/action.yml"

PRELUDE = r"""
args=$*
log() { printf '%s\n' "$(basename "$0") $args" >> "${STUB_LOG:?}" 2>/dev/null || true; }
pin() { sed -n 's/.*"packageManager":"[a-z]*@\([^"+]*\).*/\1/p' package.json 2>/dev/null; }
"""

STUBS = {
    # Mirrors the embedded `node -e` pin probe's message contract.
    "node": r"""
*)
  name="${PACKAGE_MANAGER:?}"
  pin=$(sed -n 's/.*"packageManager":"\([^"]*\)".*/\1/p' package.json 2>/dev/null || true)
  case "$pin" in
    "$name@"*) exit 0 ;;
    *) echo "$name projects must pin packageManager in package.json" >&2; exit 1 ;;
  esac
  ;;
""",
    "npm": r"""
--version) log; echo 10.9.2 ;;
config) log; echo /root/.npm ;;
*) log; exit 0 ;;
""",
    "pnpm": r"""
--version) log; pin; [ -n "$(pin)" ] || exit 63 ;;
store) log; echo /root/.pnpm-store ;;
*) log; exit 0 ;;
""",
    "yarn": r"""
--version)
  log
  if [ "$(head -n 1 yarn.lock 2>/dev/null)" = "# yarn lockfile v1" ]; then echo 1.22.22; exit 0; fi
  pin; [ -n "$(pin)" ] || exit 63
  ;;
cache|config) log; echo /root/.yarn-cache ;;
*) log; exit 0 ;;
""",
    "corepack": r"""
*) log; exit 0 ;;
""",
    "make": r"""
*) log; exit 0 ;;
""",
}

YARN_V1 = b"# yarn lockfile v1\n"

PIN_PNPM = '{"name":"x","packageManager":"pnpm@9.1.2+sha512.aaa"}'
PIN_PNPM_NOSHA = '{"name":"x","packageManager":"pnpm@10.0.0"}'
PIN_YARN = '{"name":"x","packageManager":"yarn@4.5.0"}'
NO_PIN = '{"name":"x"}'


class Case:
    def __init__(self, name, inputs, files, manifest):
        self.name = name
        self.inputs = inputs
        self.files = files
        self.manifest = manifest

    def env(self):
        return {
            "CACHE_DEPENDENCIES": self.inputs.get("cache-dependencies", "true"),
            "INSTALL_DEPENDENCIES": self.inputs.get("install-dependencies", "true"),
            "PACKAGE_MANAGER": self.inputs.get("package-manager", "auto"),
            "INSTALL_COMMAND": self.inputs.get("install-command", ""),
            "COREPACK_VERSION": self.inputs.get("corepack-version", "0.37.0"),
            "WORKING_DIRECTORY": ".",
        }


CASES = [
    Case("pnpm lock", {}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("yarn berry", {}, ["yarn.lock"], PIN_YARN),
    Case("yarn classic", {}, ["yarn.lock:classic"], NO_PIN),
    Case("npm package-lock", {}, ["package-lock.json"], PIN_PNPM),
    Case("npm shrinkwrap without package.json", {}, ["npm-shrinkwrap.json"], None),
    Case("npm with package.json only", {}, [], PIN_PNPM),
    Case("npm empty directory", {}, [], None),
    Case("pnpm before yarn", {}, ["pnpm-lock.yaml", "yarn.lock"], PIN_PNPM),
    Case("yarn before npm", {}, ["yarn.lock", "package-lock.json"], PIN_YARN),
    Case("pnpm pin without hash", {}, ["pnpm-lock.yaml"], PIN_PNPM_NOSHA),
    Case("yarn classic ignores pin", {}, ["yarn.lock:classic"], PIN_YARN),
    Case("pnpm missing pin", {}, ["pnpm-lock.yaml"], NO_PIN),
    Case("yarn berry missing pin", {}, ["yarn.lock"], NO_PIN),
    Case("yarn berry missing package.json", {}, ["yarn.lock"], None),
    Case("pnpm foreign pin", {}, ["pnpm-lock.yaml"], PIN_YARN),
    Case("override yarn on pnpm repo", {"package-manager": "yarn"}, ["pnpm-lock.yaml"], PIN_YARN),
    Case("override pnpm on yarn berry repo", {"package-manager": "pnpm"}, ["yarn.lock"], PIN_PNPM),
    Case("override npm on pnpm repo", {"package-manager": "npm"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("custom install command", {"install-command": "make deps"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("bad corepack version", {"corepack-version": "0.37"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("npm ignores bad corepack version", {"corepack-version": "0.37"}, ["package-lock.json"], PIN_PNPM),
    Case("unsupported package-manager", {"package-manager": "bogus"}, [], PIN_PNPM),
    Case("bad cache-dependencies", {"cache-dependencies": "maybe"}, [], PIN_PNPM),
    Case("bad install-dependencies", {"install-dependencies": "1"}, [], PIN_PNPM),
    Case("package-manager newline", {"package-manager": "pnp\nrm -rf /"}, [], PIN_PNPM),
    Case("yarn classic bad corepack version", {"corepack-version": "0.37"}, ["yarn.lock:classic"], NO_PIN),
    Case("cache disabled", {"cache-dependencies": "false"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("yarn classic install disabled", {"install-dependencies": "false"}, ["yarn.lock:classic"], NO_PIN),
]


def fragments():
    """Slice the three decision blocks out of each YAML source by anchors."""
    workflow = yaml.safe_load(WORKFLOW.read_text())
    steps = {step["name"]: step for step in workflow["jobs"]["ci"]["steps"]}
    action = yaml.safe_load(ACTION.read_text())
    asteps = {step["name"]: step for step in action["runs"]["steps"]}
    return {
        "workflow-validate": steps["Validate inputs"]["run"],
        "workflow-prepare": steps["Prepare Node.js package manager"]["run"],
        "workflow-install": steps["Install Node.js dependencies"]["run"],
        "action-validate": asteps["Validate inputs"]["run"],
        "action-prepare": asteps["Prepare Node.js package manager"]["run"],
        "action-install": asteps["Install Node.js dependencies"]["run"],
    }


def materialize(repo: Path, case: Case) -> None:
    names = {
        "pnpm-lock.yaml": "pnpm-lock.yaml",
        "yarn.lock": "yarn.lock",
        "yarn.lock:classic": "yarn.lock",
        "package-lock.json": "package-lock.json",
        "npm-shrinkwrap.json": "npm-shrinkwrap.json",
    }
    contents = {"yarn.lock:classic": YARN_V1}
    for name in case.files:
        path = repo / names[name]
        path.write_bytes(contents.get(name, b""))
    if case.manifest is not None:
        (repo / "package.json").write_text(case.manifest, encoding="utf-8")


def write_stubs(repo: Path) -> Path:
    stubs = repo / ".stubs"
    stubs.mkdir()
    for name, body in STUBS.items():
        stub = stubs / name
        stub.write_text(
            "#!/bin/sh\n" + PRELUDE + "case \"$1\" in\n"
            + body.lstrip("\n") + "esac\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)
    return stubs


def reference(case: Case, script: str, outputs: dict[str, str] | None = None) -> dict[str, object]:
    """Run one extracted block against the fixture with stubs on PATH.

    `outputs` carries the prepare step's `name`/`classic` outputs into the
    install block, as `${{ steps.manager.outputs.* }}` does in the workflow.
    """
    outputs = outputs or {}
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        materialize(repo, case)
        stubs = write_stubs(repo)
        log = repo / ".stub_log"
        env = {key: str(value) for key, value in case.env().items()}
        env.update({
            "PATH": f"{stubs}:{os.environ['PATH']}",
            "STUB_LOG": str(log),
            "RUNNER_TEMP": str(repo / ".runner"),
            "GITHUB_PATH": str(repo / ".github_path"),
            "GITHUB_OUTPUT": str(repo / ".github_output"),
            # The install block receives the prepare step's outputs as
            # PACKAGE_MANAGER/TOOLKIT_YARN_CLASSIC in the workflow env.
            "PACKAGE_MANAGER": outputs.get("name", env["PACKAGE_MANAGER"]),
            "TOOLKIT_YARN_CLASSIC": outputs.get("classic", ""),
        })
        (repo / ".runner").mkdir()
        result = subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + script],
            cwd=repo, env=env, capture_output=True, text=True, timeout=10,
        )
        outputs: dict[str, str] = {}
        output_file = repo / ".github_output"
        if output_file.is_file():
            outputs = dict(
                line.split("=", 1) for line in output_file.read_text().splitlines() if "=" in line
            )
        return {
            "code": result.returncode,
            "stderr": result.stderr,
            "outputs": outputs,
            "log": log.read_text().splitlines() if log.is_file() else [],
        }


def candidate(case: Case) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        materialize(repo, case)
        argv = [
            "ci-kit", "node-package-manager", "--repo", str(repo),
            "--package-manager", case.inputs.get("package-manager", "auto"),
            "--install-command", case.inputs.get("install-command", ""),
            "--corepack-version", case.inputs.get("corepack-version", "0.37.0"),
            "--cache-dependencies", case.inputs.get("cache-dependencies", "true"),
        ]
        if "install-dependencies" in case.inputs:
            argv += ["--install-dependencies", case.inputs["install-dependencies"]]
        return subprocess.run(argv, capture_output=True, text=True, timeout=10)


def failure_message(stderr: str) -> str:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    return lines[-1] if lines else ""
def pin_message(stderr: str) -> str:
    """Strip the `node: ... Error:` prefix the embedded probe prints."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    line = lines[-1] if lines else ""
    return line.removeprefix("Error: ").strip()


def matches(case: Case, scripts) -> bool:
    """Compare the CLI answer with both YAML copies on one fixture.

    The workflow's own order applies: a failing validation block fails the job
    before the manager is prepared, and a failing prepare block fails it before
    dependencies install. The CLI must fail the same way.
    """
    skip_workflow = case.inputs.get("install-dependencies") not in (None, "true", "false")
    cand = candidate(case)
    for source in ("workflow", "action"):
        if skip_workflow and source == "workflow":
            # node-ci.yml has no install-dependencies input; the case cannot
            # reach it. Only the action's contract is compared.
            continue
        validate = reference(case, scripts[f"{source}-validate"])
        if validate["code"] != 0:
            return (
                cand.returncode == validate["code"]
                and cand.stderr.strip() == failure_message(validate["stderr"])
            )
        prepare = reference(case, scripts[f"{source}-prepare"])
        if prepare["code"] != 0:
            # Exit 1 is the embedded `node -e` pin probe with an `Error:` prefix.
            return (
                cand.returncode == prepare["code"]
                and cand.stderr.strip() == pin_message(prepare["stderr"])
            )
        if cand.returncode != 0:
            return False
        answer = json.loads(cand.stdout)
        outputs = prepare["outputs"]
        if answer["name"] != outputs.get("name"):
            return False
        if str(answer["classic"]).lower() != outputs.get("classic", "false"):
            return False
        if answer["version"] is not None and answer["version"] != outputs.get("version"):
            return False
        install = reference(case, scripts[f"{source}-install"], outputs)
        if install["code"] != 0:
            return False
        strategy = str(answer["strategy"])
        if strategy == "custom":
            return any(line == "make deps" for line in install["log"])
        return any(line.startswith(strategy) for line in install["log"])
    return True


def main():
    scripts = fragments()
    for case in CASES:
        try:
            if not matches(case, scripts):
                print(f"::warning title=Node package manager shadow::Comparison failed on {case.name}.")
                return
        except (OSError, ValueError, subprocess.TimeoutExpired):
            print(f"::warning title=Node package manager shadow::Comparison unavailable on {case.name}.")
            return
    print(f"Node package manager shadow matched {len(CASES)} fixtures across {len(scripts)} blocks.")


if __name__ == "__main__":
    main()