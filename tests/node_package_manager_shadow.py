"""Compare the TypeScript preview against both Node CI definitions, advisory only."""

import base64
import json
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/node-ci.yml"
ACTION = ROOT / "actions/setup-node/action.yml"
WORKER = ROOT / "tests/node_package_manager_reference.py"
IMAGE = "node:22@sha256:a9d1a8d55c021ed343f07bf360b214da01a663c00e1ea1ab925e64b296611a31"
WARNING = "::warning title=Node package manager shadow::Comparison failed on {case}."
YARN_V1 = b"# generated\n# yarn lockfile v1\n"

PIN_PNPM = '{"name":"x","packageManager":"pnpm@9.1.2+sha512.HASH"}'
PIN_PNPM_NOSHA = '{"name":"x","packageManager":"pnpm@10.0.0"}'
PIN_YARN = '{"name":"x","packageManager":"yarn@4.5.0"}'
NO_PIN = '{"name":"x"}'


class Case:
    def __init__(self, name, inputs, files, manifest, *, parent=None, download_version=None, registry_version=None):
        self.name = name
        self.inputs = inputs
        self.files = files
        self.manifest = manifest
        self.parent = parent
        self.download_version = download_version
        self.registry_version = registry_version


CASES = [
    Case("pnpm lock", {"package-manager": "pnpm"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("yarn berry", {}, ["yarn.lock"], PIN_YARN),
    Case("yarn classic", {}, ["yarn.lock:classic"], NO_PIN),
    Case("npm package-lock", {}, ["package-lock.json"], PIN_PNPM),
    Case("npm shrinkwrap without package.json", {}, ["npm-shrinkwrap.json"], None),
    Case("npm with package.json only", {}, [], PIN_PNPM),
    Case("npm empty directory", {}, [], None),
    Case("pnpm before yarn", {}, ["pnpm-lock.yaml", "yarn.lock"], PIN_PNPM),
    Case("yarn before npm", {}, ["yarn.lock", "package-lock.json"], PIN_YARN),
    Case("pnpm pin without hash", {}, ["pnpm-lock.yaml"], PIN_PNPM_NOSHA),
    Case("yarn classic with berry pin", {}, ["yarn.lock:classic"], PIN_YARN),
    Case("pnpm missing pin", {}, ["pnpm-lock.yaml"], NO_PIN),
    Case("yarn berry missing pin", {}, ["yarn.lock"], NO_PIN),
    Case("yarn berry missing package.json", {}, ["yarn.lock"], None),
    Case("pnpm foreign pin", {}, ["pnpm-lock.yaml"], PIN_YARN),
    Case("override yarn on pnpm repo", {"package-manager": "yarn"}, ["pnpm-lock.yaml"], PIN_YARN),
    Case("override pnpm on yarn berry repo", {"package-manager": "pnpm"}, ["yarn.lock"], PIN_PNPM),
    Case("override npm on pnpm repo", {"package-manager": "npm"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("custom install command", {"install-command": 'printf custom >> "$INSTALL_LOG"'}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("bad corepack version", {"corepack-version": "0.37"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("npm ignores bad corepack version", {"corepack-version": "0.37"}, ["package-lock.json"], PIN_PNPM),
    Case("unsupported package-manager", {"package-manager": "bogus"}, [], PIN_PNPM),
    Case("bad cache-dependencies", {"cache-dependencies": "maybe"}, [], PIN_PNPM),
    Case("bad install-dependencies", {"install-dependencies": "1"}, [], PIN_PNPM),
    Case("package-manager newline", {"package-manager": "pnp\nrm -rf /"}, [], PIN_PNPM),
    Case("yarn classic bad corepack version", {"corepack-version": "0.37"}, ["yarn.lock:classic"], NO_PIN),
    Case("cache disabled", {"cache-dependencies": "false"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("yarn classic install disabled", {"install-dependencies": "false"}, ["yarn.lock:classic"], NO_PIN),
    Case("classic old pin", {}, ["yarn.lock:classic"], '{"packageManager":"yarn@1.22.19"}'),
    Case("classic Latin-1", {}, ["yarn.lock:latin1"], None),
    Case("classic foreign pin", {}, ["yarn.lock:classic"], PIN_PNPM_NOSHA),
    Case("classic npm", {}, ["yarn.lock:classic"], '{"packageManager":"npm@10.9.2"}'),
    Case("skip both", {"install-dependencies": "false", "cache-dependencies": "false"},
         ["pnpm-lock.yaml"], NO_PIN),
    Case("invalid ASCII version", {"corepack-version": "0.37.٠"}, ["yarn.lock:classic"], None),
    Case("invalid fullwidth version", {"corepack-version": "１.0.0"}, ["pnpm-lock.yaml"], PIN_PNPM),
    Case("invalid hash", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@9.1.2+sha512.deadbeef"}', download_version="9.1.2"),
    Case("missing release", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@99.0.0"}', download_version="99.0.0"),
    Case("NaN", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@9.1.2","x":NaN}'),
    Case("pin order", {"corepack-version": "bad"}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@"}'),
    Case("hash order", {"corepack-version": "bad"}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@+sha512.abc"}'),
]
for lock, manager in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("yarn.lock:classic", "yarn")):
    for suffix in ("latest", "4", "^9.1.2", "", "+sha512.abc"):
        CASES.append(Case(f"{lock} pin {suffix}", {}, [lock], json.dumps({"packageManager": f"{manager}@{suffix}"})))
    for index, text in enumerate(("", "{", "null", '{"packageManager":4}', "\ufeff" + PIN_YARN)):
        CASES.append(Case(f"{lock} manifest {index}", {}, [lock], text))
for suffix in (" ", "\n"):
    CASES.append(Case(f"trailing {ord(suffix)}", {}, ["pnpm-lock.yaml"],
                      json.dumps({"packageManager": "pnpm@9.1.2" + suffix})))

for label, parent, local, lock in (
    ("ancestor Yarn", '{"packageManager":"yarn@1.22.19"}', NO_PIN, "yarn.lock:classic"),
    ("no local manifest", '{"packageManager":"yarn@1.22.19"}', None, "yarn.lock:classic"),
    ("ancestor pnpm", PIN_PNPM_NOSHA, NO_PIN, "yarn.lock:classic"),
    ("invalid ancestor", "{", NO_PIN, "yarn.lock:classic"),
    ("local Berry", PIN_PNPM_NOSHA, PIN_YARN, "yarn.lock"),
    ("local pnpm", PIN_YARN, PIN_PNPM, "pnpm-lock.yaml"),
):
    CASES.append(Case(label, {"working-directory": "sub"}, [lock], local, parent=parent))

for label, rule, pinned in (
    ("classic foreign engine", {"name": "pnpm"}, False),
    ("classic exact engine", {"name": "yarn", "version": "1.22.19"}, False),
    ("conflicting manager", {"name": "yarn"}, True),
    ("conflicting range", {"name": "pnpm", "version": "^8.0.0"}, True),
    ("matching range", {"name": "pnpm", "version": "^9.0.0"}, True),
    ("warning only", {"name": "pnpm", "onFail": "warn"}, False),
):
    manifest = {"devEngines": {"packageManager": rule}}
    if pinned:
        manifest["packageManager"] = "pnpm@9.1.2"
    CASES.append(Case(label, {}, ["pnpm-lock.yaml" if pinned else "yarn.lock:classic"], json.dumps(manifest)))
CASES.append(Case("leading v", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@v9.1.2"}'))


for constraint in (
    "^=9", "~=9.1", "^v=9", "~=8", "=9", ">=v9.0.0", ">==9.0.0", "^ =9", "<=9.1.2 >=v9",
    "~  v = 9", "< = 9.1.2", "> =9", "~> v9", "<v=9.2", "^vv9", "^==9", ">= v9.0.0",
    "^9 <v=9.2", "> =9.1.1", "^v=8 || ~= 9", "=v=9.1.2", "v=v9.1.2",
    ">=  9", "<= 9.1.2", "~ 9", "^ v9", "9 - 10", "9.x || >= 10",
    ">=\t9", "^\tv9", "~>\t9.1", "^= 9", "~= 9.1", "~> 9.1",
    ">= =9", "< =9.2", "=  9.1.2", "9.1.2 -  9.2.0", "^ 8 || ~ 9", "> = 9.1.1",
    "<\t=\t9.2", "~ v=9", "^  =  9", "9.x.1", "X.1", "9.*.x", "^9.x.1", "~9.x.1",
):
    rule = {"name": "pnpm", "version": constraint}
    manifest = {"packageManager": "pnpm@9.1.2", "devEngines": {"packageManager": rule}}
    CASES.append(Case(f"pnpm range {constraint}", {}, ["pnpm-lock.yaml"], json.dumps(manifest)))

for constraint, resolved in (("^4", "4.5.0"), (">=1.22.0 <1.22.20", "1.22.19")):
    rule = {"name": "yarn", "version": constraint}
    CASES.append(Case(f"classic range {constraint}", {}, ["yarn.lock:classic"],
                      json.dumps({"devEngines": {"packageManager": rule}}), registry_version=resolved))


def fragments():
    workflow = yaml.safe_load(WORKFLOW.read_text())
    action = yaml.safe_load(ACTION.read_text())
    steps = {"workflow": workflow["jobs"]["ci"]["steps"], "action": action["runs"]["steps"]}
    names = ("Validate inputs", "Prepare Node.js package manager", "Install Node.js dependencies")
    result = {}
    for source, definitions in steps.items():
        by_name = {step["name"]: step for step in definitions}
        for key, name in zip(("validate", "prepare", "install"), names, strict=True):
            result[f"{source}-{key}"] = by_name[name]
    return result


def files(case):
    locks = {"yarn.lock:classic": YARN_V1, "yarn.lock:latin1": YARN_V1 + b"# caf\xe9\n"}
    data = {lock.split(":")[0]: locks.get(lock, b"") for lock in case.files}
    if case.manifest is not None:
        data["package.json"] = case.manifest.encode()
    if case.parent is not None:
        data = {f"sub/{name}": contents for name, contents in data.items()}
        data["package.json"] = case.parent.encode()
    return data


def materialize(repo, case, digest=None):
    for name, data in files(case).items():
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_bytes(data.replace(b"+sha512.HASH", b"+sha512." + digest.encode() if digest else b""))


def job(case, source, scripts):
    inputs = {"working-directory": ".", "package-manager": "auto", "install-command": "",
              "corepack-version": "0.37.0", "cache-dependencies": "true", "install-dependencies": "true",
              **case.inputs}
    if source == "workflow":
        inputs["install-dependencies"] = "true"
    steps = []
    for key in ("validate", "prepare", "install"):
        step = scripts[f"{source}-{key}"]
        condition = step.get("if")
        if source == "action" and key != "validate":
            expected = "${{ inputs.install-dependencies == 'true' }}"
            if key == "prepare":
                expected = "${{ inputs.install-dependencies == 'true' || inputs.cache-dependencies == 'true' }}"
            if condition != expected:
                raise ValueError("Unexpected action condition")
            if inputs["install-dependencies"] != "true" and (key == "install" or inputs["cache-dependencies"] != "true"):
                continue
        elif condition is not None:
            raise ValueError("Unexpected condition")
        steps.append({"run": step["run"], "env": step["env"]})
    return dict(steps=steps, inputs=inputs, files={k: base64.b64encode(v).decode() for k, v in files(case).items()})


def reference(jobs):
    # No checkout mount, credentials or external network in the reference process.
    result = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-i", IMAGE, "python3", "-c", WORKER.read_text()],
        input=json.dumps(jobs), capture_output=True, text=True, timeout=160, check=True,
    )
    return json.loads(result.stdout)


def candidate(repo, inputs):
    argv = ["ci-kit", "node-package-manager", "--repo", str(repo)]
    argv.extend(f"--{key}={value}" for key, value in inputs.items() if key != "working-directory")
    return subprocess.run(argv, capture_output=True, text=True, timeout=10)


def matches(row, result, repo, registry_version=None):
    if registry_version and row.get("outputs", {}).get("version") != registry_version:
        return False
    if row["code"] != result.returncode:
        return False
    if row["code"]:
        # Preserve the complete diagnostic line without Node's runtime stack.
        error = row["error"].strip()
        message = next((line.removeprefix("Error: ") for line in error.splitlines()
                        if line.startswith(("Error: ", "SyntaxError: "))), error)
        return not result.stdout and message == result.stderr.strip().replace(str(repo.resolve()), "<repo>")
    outputs = row["outputs"]
    expected = dict(name=None, classic=None, version=None, strategy=None)
    if outputs:
        expected.update(name=outputs["name"], classic={"true": True, "false": False}[outputs["classic"]],
                        version=None if registry_version or outputs["name"] == "npm" else outputs["version"])
        if "cache-path" in outputs:
            expected["cache-path"] = None
    if row["commands"]:
        expected["strategy"], = row["commands"]
    return not result.stderr and json.loads(result.stdout) == expected


def download_matches(case, row, result, catalog):
    # These failures occur after selection. Verify the precise registry failure
    # and the offline decision separately, without teaching the CLI about it.
    version = case.download_version
    if version == "9.1.2":
        digest = catalog["releases"]["pnpm/9.1.2"]["sha512"]
        error = f"Error: Mismatch hashes. Expected deadbeef, got {digest}"
    else:
        error = (f"Error: Server answered with HTTP 404 when performing the request to {catalog['registry']}/pnpm/{version}; "
                 "for troubleshooting help, see https://github.com/nodejs/corepack#troubleshooting")
    expected = {"name": "pnpm", "classic": False, "version": version,
                "strategy": "pnpm install --frozen-lockfile", "cache-path": None}
    return (row["code"] == 1 and error in row["error"].splitlines()
            and result.returncode == 0 and not result.stderr and json.loads(result.stdout) == expected)


def compare(cases, scripts):
    pairs = [(case, job(case, source, scripts)) for case in cases for source in ("workflow", "action")]
    batch = reference([request for _, request in pairs])
    digest = batch["catalog"]["releases"]["pnpm/9.1.2"]["sha512"]
    failures = []
    with tempfile.TemporaryDirectory() as directory:
        for index, ((case, request), row) in enumerate(zip(pairs, batch["rows"], strict=True)):
            repo = Path(directory) / str(index)
            repo.mkdir()
            materialize(repo, case, digest)
            result = candidate(repo / request["inputs"]["working-directory"], request["inputs"])
            try:
                if case.download_version:
                    ok = download_matches(case, row, result, batch["catalog"])
                else:
                    ok = matches(row, result, repo, case.registry_version)
            except (ValueError, KeyError, TypeError):
                ok = False
            if not ok:
                source = "action" if index % 2 else "workflow"
                failures.append(f"{case.name} ({source})")
    return failures


def main(cases=CASES, scripts=None):
    try:
        failures = compare(cases, scripts or fragments())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("::warning title=Node package manager shadow::Comparison unavailable.")
        return
    if failures:
        print(WARNING.format(case=failures[0]))
    else:
        downloads = sum(case.download_version is not None for case in cases)
        print(f"Node package manager shadow matched {len(cases) - downloads} fixtures across both YAML copies. "
              f"Checked {downloads} download failures separately.")


if __name__ == "__main__":
    main()
