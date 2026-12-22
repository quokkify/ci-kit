import json
from functools import partial

from compare_commands import Case
from node_package_manager_shadow import CASES as SHADOW_CASES, YARN_V1, materialize


def shadow(case):
    inputs = dict(case.inputs)
    repo = "/".join(filter(None, ("{repo}", inputs.pop("working-directory", ""))))
    args = (f"--repo={repo}", *(f"--{key}={value}" for key, value in inputs.items()))
    return Case(case.name, args, partial(materialize, case=case))


def tree(repo, files, links):
    for name, data in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
    for name, target in links.items():
        (repo / name).symlink_to(target)


def fixture(name, files, *args, links=None, repo="{repo}", difference=""):
    return Case(name, (f"--repo={repo}", *args), partial(tree, files=files, links=links or {}), difference)


def manifest(pin=None, **engine):
    data = {} if pin is None else {"packageManager": pin}
    if engine:
        data["devEngines"] = {"packageManager": engine}
    return json.dumps(data)


def pnpm(name, text, difference=""):
    return fixture(name, {"pnpm-lock.yaml": "", "package.json": text}, difference=difference)


def classic(name, text, difference=""):
    return fixture(name, {"yarn.lock": YARN_V1, "package.json": text}, difference=difference)


def linked(name, text):
    files = {"real/pnpm-lock.yaml": "", "real/package.json": text}
    return fixture(name, files, links={"link": "real"}, repo="{repo}/link")


CASES = [shadow(case) for case in SHADOW_CASES]
CASES += [
    linked("symlinked repository, broken package.json", "{"),
    linked("symlinked repository, NaN in package.json", '{"x":NaN}'),
    linked("symlinked repository, foreign pin", manifest("yarn@4.5.0", name="yarn")),
    fixture("missing repository", {}, "--package-manager=pnpm", repo="{repo}/missing"),
    fixture("missing repository behind a symlink", {"real/x": ""}, "--package-manager=pnpm",
            links={"link": "real"}, repo="{repo}/link/missing"),
    fixture("dot-dot after a symlink", {"real/sub/x": "", "real/pnpm-lock.yaml": "", "real/package.json": "{"},
            links={"link": "real/sub"}, repo="{repo}/link/.."),
    fixture("dot-dot after a missing directory", {"real/pnpm-lock.yaml": "", "real/package.json": "{"},
            "--package-manager=pnpm", links={"link": "real"}, repo="{repo}/missing/../link"),
    fixture("link through a missing directory", {"real/pnpm-lock.yaml": "", "real/package.json": "{"},
            "--package-manager=pnpm", links={"link": "real", "to": "missing/../link"}, repo="{repo}/to"),
    fixture("dangling symlink repository", {}, "--package-manager=pnpm",
            links={"link": "gone"}, repo="{repo}/link"),
    fixture("package.json is a directory", {"pnpm-lock.yaml": "", "package.json/index.js": "process.exit(0)"}),
    fixture("package.json.js is not loaded", {"pnpm-lock.yaml": "", "package.json.js": "console.log('ran')"}),
    pnpm("numeric devEngines version", manifest("pnpm@9.1.2", name="pnpm", version=9)),
    pnpm("range longer than 256 characters", manifest("pnpm@9.1.2", name="pnpm", version="^9" + " || ^8" * 60)),
    pnpm("long range that does not match", manifest("pnpm@9.1.2", name="pnpm", version="^7" + " || ^8" * 60)),
    pnpm("version longer than 256 characters", manifest("pnpm@9.1.2+" + "a" * 260)),
    pnpm("package.json that is not UTF-8", b'{"description":"caf\xe9","packageManager":"pnpm@9.1.2"}'),
    fixture("package.json links to a JSON file of another type",
            {"pnpm-lock.yaml": "", "manifest.txt": manifest("pnpm@9.1.2")}, links={"package.json": "manifest.txt"}),
    classic("exact foreign engine with onFail warn", manifest(name="pnpm", version="9.1.2", onFail="warn")),
    classic("engine name with @", manifest(name="yarn@1")),
    pnpm("prerelease against a plain range", manifest("pnpm@9.1.2-rc.1", name="pnpm", version="^9")),
    classic("unsupported manager", '{"packageManager":"bun@1.0.0"}'),
    fixture("yarn v1 marker inside a line", {
        "yarn.lock": "x # yarn lockfile v1\n", "package.json": manifest("yarn@4.5.0")}),
    fixture("invalid pin in a parent directory", {
        "package.json": '{"packageManager":4}', "sub/yarn.lock": YARN_V1}, repo="{repo}/sub"),
    classic("null packageManager", '{"packageManager":null}'),
    pnpm("null devEngines version", manifest("pnpm@9.1.2", name="pnpm", version=None)),
    classic("null onFail does not reject", manifest(name="pnpm", onFail=None)),
    pnpm("array devEngines.packageManager", json.dumps(
        {"packageManager": "pnpm@9.1.2", "devEngines": {"packageManager": [{"name": "yarn"}]}})),
    *(fixture(f"manifest inside {inside}", {
        "package.json": manifest("yarn@1.22.19"), f"{inside}/package.json": manifest("pnpm@9.1.2"),
        f"{inside}/yarn.lock": YARN_V1}, repo=f"{{repo}}/{inside}")
      for inside in ("node_modules/pkg", "node_modules/@scope/pkg")),
]
CASES += [
    classic("object packageManager beside devEngines",
            '{"packageManager":{},"devEngines":{"packageManager":{"name":"yarn","version":"1.22.19"}}}',
            "A packageManager object or array beside devEngines"),
    pnpm("fractional devEngines version", manifest("pnpm@9.1.2", name="pnpm", version=9.0),
         "Numbers in devEngines.packageManager"),
    pnpm("name that is not a string", '{"name":4,"packageManager":"pnpm@9.1.2"}',
         "Fields that Node.js validates"),
    pnpm("build text inside a range", manifest("pnpm@9.1.2", name="pnpm", version="^9 +b"),
         "Build text inside a range"),
    pnpm("U+FEFF after a version", manifest("pnpm@9.1.2\ufeff"), "Whitespace around a version"),
    pnpm("U+0085 after a version", manifest("pnpm@9.1.2\x85"), "Whitespace around a version"),
    pnpm("lone surrogate in the pin", manifest("pnpm@\ud800"), "A lone surrogate in a message"),
    pnpm("integer of 5000 digits", '{"packageManager":"pnpm@9.1.2","n":' + "1" * 5000 + "}",
         "A very long number"),
    pnpm("nested trailing comma", '{"packageManager":"pnpm@9.1.2","scripts":{"a":"b",}}', "Broken JSON"),
    pnpm("text after the last brace", '{"packageManager":"pnpm@9.1.2"} x}', "Broken JSON"),
    pnpm("-Infinity", '{"packageManager":"pnpm@9.1.2","n":-Infinity}', "Broken JSON"),
]
SHADOWS = ["tests/node_package_manager_controls.py", "tests/node_package_manager_shadow.py"]
