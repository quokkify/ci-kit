import assert from "node:assert/strict";
import { mkdir, mkdtemp, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { DecisionError } from "../dist/index.js";
import { nodePackageManager } from "../dist/node-package-manager.js";

const YARN_V1 = "# generated\n# yarn lockfile v1\n";
const LOCKS = {
  "yarn.lock:classic": YARN_V1,
  "yarn.lock:latin1": Buffer.concat([Buffer.from(YARN_V1), Buffer.from("# caf\xe9\n", "latin1")]),
};
const PIN_PNPM = '{"name":"x","packageManager":"pnpm@9.1.2+sha512.abc123"}';
const PIN_PNPM_NOSHA = '{"name":"x","packageManager":"pnpm@10.0.0"}';
const PIN_YARN = '{"name":"x","packageManager":"yarn@4.5.0"}';
const NO_PIN = '{"name":"x"}';
const DEFAULTS = {
  packageManager: "auto", installCommand: "", corepackVersion: "0.37.0",
  cacheDependencies: "true", installDependencies: "true",
};
const FROZEN = "pnpm install --frozen-lockfile";
const YARN_FROZEN = "yarn install --frozen-lockfile";

async function directory(t, files = {}) {
  const repo = await realpath(await mkdtemp(join(tmpdir(), "ci-kit-node-")));
  t.after(() => rm(repo, { recursive: true, force: true }));
  for (const [name, data] of Object.entries(files)) {
    await mkdir(dirname(join(repo, name)), { recursive: true });
    await writeFile(join(repo, name), data);
  }
  return repo;
}

const project = (t, locks, manifest) => directory(t, {
  ...Object.fromEntries(locks.map(lock => [lock.split(":")[0], LOCKS[lock] ?? ""])),
  ...(manifest === null ? {} : { "package.json": manifest }),
});

const decide = (repo, options = {}) => nodePackageManager.decide({ ...DEFAULTS, repo, ...options });

const fails = (code, message) => error => {
  assert.ok(error instanceof DecisionError, String(error));
  assert.equal(error.code, code);
  assert.equal(error.message, message);
  return true;
};

const answer = (name, classic, version, strategy) => ({ name, classic, version, strategy, "cache-path": null });

for (const [label, options, locks, manifest, expected] of [
  ["pnpm lock", { packageManager: "pnpm" }, ["pnpm-lock.yaml"], PIN_PNPM, answer("pnpm", false, "9.1.2", FROZEN)],
  ["yarn berry", {}, ["yarn.lock"], PIN_YARN, answer("yarn", false, "4.5.0", "yarn install --immutable")],
  ["yarn classic", {}, ["yarn.lock:classic"], NO_PIN, answer("yarn", true, "1.22.22", YARN_FROZEN)],
  ["npm package-lock", {}, ["package-lock.json"], PIN_PNPM, answer("npm", false, null, "npm ci")],
  ["npm shrinkwrap without package.json", {}, ["npm-shrinkwrap.json"], null, answer("npm", false, null, "npm ci")],
  ["npm with package.json only", {}, [], PIN_PNPM, answer("npm", false, null, "npm install")],
  ["npm empty directory", {}, [], null, answer("npm", false, null, "npm install")],
  ["pnpm before yarn", {}, ["pnpm-lock.yaml", "yarn.lock"], PIN_PNPM, answer("pnpm", false, "9.1.2", FROZEN)],
  ["yarn before npm", {}, ["yarn.lock", "package-lock.json"], PIN_YARN,
    answer("yarn", false, "4.5.0", "yarn install --immutable")],
  ["pnpm pin without hash", {}, ["pnpm-lock.yaml"], PIN_PNPM_NOSHA, answer("pnpm", false, "10.0.0", FROZEN)],
  ["yarn classic with berry pin", {}, ["yarn.lock:classic"], PIN_YARN, answer("yarn", true, "4.5.0", YARN_FROZEN)],
  ["override npm on pnpm repo", { packageManager: "npm" }, ["pnpm-lock.yaml"], PIN_PNPM,
    answer("npm", false, null, "npm install")],
  ["classic old pin", {}, ["yarn.lock:classic"], '{"packageManager":"yarn@1.22.19"}',
    answer("yarn", true, "1.22.19", YARN_FROZEN)],
  ["classic Latin-1", {}, ["yarn.lock:latin1"], null, answer("yarn", true, "1.22.22", YARN_FROZEN)],
  ["custom install command", { installCommand: 'printf custom >> "$INSTALL_LOG"' }, ["pnpm-lock.yaml"], PIN_PNPM,
    answer("npm", false, null, "custom")],
  ["skip both", { installDependencies: "false", cacheDependencies: "false" }, ["pnpm-lock.yaml"], NO_PIN,
    { name: null, classic: null, version: null, strategy: null }],
  ["cache disabled", { cacheDependencies: "false" }, ["pnpm-lock.yaml"], PIN_PNPM,
    { name: "pnpm", classic: false, version: "9.1.2", strategy: FROZEN }],
  ["yarn classic install disabled", { installDependencies: "false" }, ["yarn.lock:classic"], NO_PIN,
    answer("yarn", true, "1.22.22", null)],
  ["trailing newline", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@9.1.2\\n"}', answer("pnpm", false, "9.1.2", FROZEN)],
  ["trailing space", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@9.1.2 "}', answer("pnpm", false, "9.1.2", FROZEN)],
  ["pin with a leading v", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@v9.1.2"}', answer("pnpm", false, "9.1.2", FROZEN)],
  ["override yarn on pnpm repo", { packageManager: "yarn" }, ["pnpm-lock.yaml"], PIN_YARN,
    answer("yarn", false, "4.5.0", "yarn install --immutable")],
  ["override pnpm on yarn berry repo", { packageManager: "pnpm" }, ["yarn.lock"], PIN_PNPM,
    answer("pnpm", false, "9.1.2", FROZEN)],
  ["npm ignores a bad corepack-version", { corepackVersion: "0.37" }, ["package-lock.json"], PIN_PNPM,
    answer("npm", false, null, "npm ci")],
]) {
  test(`node-package-manager: ${label}`, async t => {
    const repo = await project(t, locks, manifest);
    const { value } = decide(repo, options);
    assert.deepEqual(value, expected);
    assert.deepEqual(Object.keys(value), Object.keys(expected));
  });
}

for (const [label, options, locks, manifest, code, message] of [
  ["non-ASCII digit in corepack-version", { corepackVersion: "0.37.٠" }, ["yarn.lock:classic"], null,
    2, "corepack-version must be an exact version"],
  ["fullwidth corepack-version", { corepackVersion: "１.0.0" }, ["pnpm-lock.yaml"], PIN_PNPM,
    2, "corepack-version must be an exact version"],
  ["corepack-version before the hash", { corepackVersion: "bad" }, ["pnpm-lock.yaml"],
    '{"packageManager":"pnpm@+sha512.abc"}', 2, "corepack-version must be an exact version"],
  ["corepack-version before the pin", { corepackVersion: "bad" }, ["pnpm-lock.yaml"],
    '{"packageManager":"pnpm@"}', 2, "corepack-version must be an exact version"],
  ["empty classic manifest", {}, ["yarn.lock:classic"], "", 1, "Invalid package.json in package.json"],
  ["classic manifest with a byte order mark", {}, ["yarn.lock:classic"], `\ufeff${PIN_YARN}`,
    1, "Invalid package.json in package.json"],
  ["classic numeric pin", {}, ["yarn.lock:classic"], '{"packageManager":4}',
    1, "Invalid package manager specification in package.json; expected a string"],
  ["classic null pin", {}, ["yarn.lock:classic"], '{"packageManager":null}',
    1, "Invalid package manager specification in package.json; expected a string"],
  ["tag pin", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@latest"}',
    1, "Invalid package manager specification in package.json (pnpm@latest); expected a semver version"],
  ["pnpm missing pin", {}, ["pnpm-lock.yaml"], NO_PIN, 1, "pnpm projects must pin packageManager in package.json"],
  ["yarn berry missing pin", {}, ["yarn.lock"], NO_PIN, 1, "yarn projects must pin packageManager in package.json"],
  ["pnpm with the pin of another manager", {}, ["pnpm-lock.yaml"], PIN_YARN,
    1, "pnpm projects must pin packageManager in package.json"],
  ["pin without a version", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@"}',
    1, 'No version specified for pnpm@ in "packageManager" of package.json'],
  ["pin with a version longer than 256 characters", {}, ["pnpm-lock.yaml"],
    `{"packageManager":"pnpm@9.1.2+${"a".repeat(260)}"}`, 1,
    `Invalid package manager specification in package.json (pnpm@9.1.2+${"a".repeat(260)}); expected a semver version`],
  ["U+0085 after a version", {}, ["pnpm-lock.yaml"], '{"packageManager":"pnpm@9.1.2\u0085"}',
    1, "Invalid package manager specification in package.json (pnpm@9.1.2\u0085); expected a semver version"],
  ["classic manifest that is null", {}, ["yarn.lock:classic"], "null", 1, "Invalid package.json in package.json"],
  // Node.js strips the byte order mark when it loads the manifest; Corepack does not.
  ["berry manifest with a byte order mark", {}, ["yarn.lock"], `\ufeff${PIN_YARN}`,
    1, "Invalid package.json in package.json"],
  ["unsupported manager with a newline", { packageManager: "pnp\nrm -rf /" }, [], "",
    2, "Unsupported package-manager: pnp%0Arm -rf /"],
  ["bad cache-dependencies", { cacheDependencies: "maybe" }, [], "",
    2, "cache-dependencies must be 'true' or 'false': maybe"],
  ["empty install-dependencies", { installDependencies: "" }, [], "",
    2, "install-dependencies must be 'true' or 'false': "],
]) {
  test(`node-package-manager: ${label}`, async t => {
    const repo = await project(t, locks, manifest);
    assert.throws(() => decide(repo, options), fails(code, message));
  });
}

test("node-package-manager: Node.js reports the manifest it cannot load", async t => {
  const missing = await project(t, ["yarn.lock"], null);
  assert.throws(() => decide(missing), fails(1, `Cannot find module '${missing}/package.json'`));

  const broken = await project(t, ["pnpm-lock.yaml"], "{");
  assert.throws(() => decide(broken), fails(1, `Invalid package config ${broken}/package.json.`));

  const nan = await project(t, ["pnpm-lock.yaml"], '{"x":NaN}');
  assert.throws(() => decide(nan), error =>
    error.message.startsWith(`SyntaxError: ${nan}/package.json: Unexpected token 'N'`) && !error.message.includes("\n"));
});

test("node-package-manager: messages name the resolved directory", async t => {
  const root = await directory(t, {
    "real/sub/x": "", "real/pnpm-lock.yaml": "", "real/package.json": "{",
  });
  await symlink("real", join(root, "link"));
  await symlink("real/sub", join(root, "deep"));
  await symlink("gone", join(root, "dangling"));
  // Not path.join: it would remove ".." before the link is followed.
  for (const repo of [`${root}/link`, `${root}/deep/..`]) {
    assert.throws(() => decide(repo, { packageManager: "pnpm" }), fails(1, `Invalid package config ${root}/real/package.json.`));
  }
  // With auto detection, the lock file itself has to be found behind the link.
  assert.throws(() => decide(`${root}/deep/..`), fails(1, `Invalid package config ${root}/real/package.json.`));
  for (const [repo, resolved] of [["link/missing", "real/missing"], ["dangling", "gone"]]) {
    assert.throws(() => decide(join(root, repo), { packageManager: "pnpm" }),
      fails(1, `Cannot find module '${root}/${resolved}/package.json'`));
  }
});

// Following a dangling link must not come back to it for ever.
test("node-package-manager: resolving a repository ends on link loops", async t => {
  const root = await directory(t);
  for (const [link, target] of [
    ["self", "self"], ["first", "second"], ["second", "first"], ["through", "missing/../through"],
    ["hop", "skip"], ["skip", "missing/../hop"], ["deeper", "missing/../deeper/x"],
  ]) await symlink(target, join(root, link));
  for (const [repo, shown] of [
    ["self", "self"], ["first", "first"], ["through", "through"], ["hop", "hop"], ["deeper", "deeper/x"],
  ]) {
    assert.throws(() => decide(join(root, repo), { packageManager: "pnpm" }),
      fails(1, `Cannot find module '${root}/${shown}/package.json'`), repo);
  }
});

// Regression guard: require() alone would run these files.
test("node-package-manager: never runs project code", async t => {
  const script = "globalThis.ciKitRan = true;";
  const extension = await directory(t, { "pnpm-lock.yaml": "", "package.json.js": script });
  assert.throws(() => decide(extension), fails(1, `Cannot find module '${extension}/package.json'`));
  const nested = await directory(t, { "pnpm-lock.yaml": "", "package.json/index.js": script });
  assert.throws(() => decide(nested), fails(1, `Invalid package config ${nested}/package.json.`));
  const linked = await directory(t, { "pnpm-lock.yaml": "", "code.js": script });
  await symlink("code.js", join(linked, "package.json"));
  assert.throws(() => decide(linked), fails(1, `Invalid package config ${linked}/package.json.`));
  assert.equal(globalThis.ciKitRan, undefined);
});

for (const [label, parent, local, lock, expected] of [
  ["ancestor Yarn", '{"packageManager":"yarn@1.22.19"}', NO_PIN, "yarn.lock:classic", "1.22.19"],
  ["no local manifest", '{"packageManager":"yarn@1.22.19"}', null, "yarn.lock:classic", "1.22.19"],
  ["ancestor pnpm", PIN_PNPM_NOSHA, NO_PIN, "yarn.lock:classic", /has a "packageManager" field$/],
  ["invalid ancestor", "{", NO_PIN, "yarn.lock:classic", /Invalid package\.json in package\.json$/],
  ["local Berry", PIN_PNPM_NOSHA, PIN_YARN, "yarn.lock", "4.5.0"],
  ["local pnpm", PIN_YARN, PIN_PNPM, "pnpm-lock.yaml", "9.1.2"],
]) {
  test(`node-package-manager: nested project with ${label}`, async t => {
    const root = await directory(t, {
      "package.json": parent,
      [`sub/${lock.split(":")[0]}`]: LOCKS[lock] ?? "",
      ...(local === null ? {} : { "sub/package.json": local }),
    });
    const run = () => decide(join(root, "sub"));
    if (expected instanceof RegExp) assert.throws(run, error => expected.test(error.message) && error.code === 1);
    else assert.equal(run().value.version, expected);
  });
}

test("node-package-manager: a manifest directly inside node_modules is skipped", async t => {
  for (const inside of ["node_modules/pkg", "node_modules/@scope/pkg"]) {
    const root = await directory(t, {
      "package.json": '{"packageManager":"yarn@1.22.19"}',
      [`${inside}/package.json`]: PIN_PNPM,
      [`${inside}/yarn.lock`]: YARN_V1,
    });
    assert.equal(decide(join(root, inside)).value.version, "1.22.19");
  }
});

for (const [label, rule, pinned, expected] of [
  ["classic foreign engine", { name: "pnpm" }, false, /has a "devEngines\.packageManager" field$/],
  ["classic exact engine", { name: "yarn", version: "1.22.19" }, false, "1.22.19"],
  ["conflicting manager", { name: "yarn" }, true, /field set to "yarn"$/],
  ["conflicting range", { name: "pnpm", version: "^8.0.0" }, true, /for "pnpm" of "\^8\.0\.0"$/],
  ["matching range", { name: "pnpm", version: "^9.0.0" }, true, "9.1.2"],
  ["warning only", { name: "pnpm", onFail: "warn" }, false, "1.22.22"],
  ["null onFail", { name: "pnpm", onFail: null }, false, "1.22.22"],
]) {
  test(`node-package-manager: engines with ${label}`, async t => {
    const manifest = { ...(pinned ? { packageManager: "pnpm@9.1.2" } : {}), devEngines: { packageManager: rule } };
    const repo = await project(t, [pinned ? "pnpm-lock.yaml" : "yarn.lock:classic"], JSON.stringify(manifest));
    if (expected instanceof RegExp) assert.throws(() => decide(repo), error => expected.test(error.message));
    else assert.equal(decide(repo).value.version, expected);
  });
}

test("node-package-manager: a classic Yarn range is left to Corepack", async t => {
  for (const constraint of ["^4", ">=1.22.0 <1.22.20", "^1.22.0"]) {
    const manifest = JSON.stringify({ devEngines: { packageManager: { name: "yarn", version: constraint } } });
    const repo = await project(t, ["yarn.lock:classic"], manifest);
    assert.deepEqual(decide(repo).value, answer("yarn", true, null, YARN_FROZEN));
  }
});

test("node-package-manager: Node.js refuses a null manifest and one that is not UTF-8", async t => {
  for (const manifest of ["null", Buffer.from('{"description":"caf\xe9","packageManager":"pnpm@9.1.2"}', "latin1")]) {
    const repo = await project(t, ["pnpm-lock.yaml"], manifest);
    assert.throws(() => decide(repo), fails(1, `Invalid package config ${repo}/package.json.`));
  }
});

const LONG = " || ^8".repeat(60);
for (const [label, engines, expected] of [
  ["a numeric version", { name: "pnpm", version: 9 }, /version 9 is not a valid semver range$/],
  ["a null version", { name: "pnpm", version: null }, "9.1.2"],
  ["a range longer than 256 characters", { name: "pnpm", version: `^9${LONG}` }, "9.1.2"],
  ["a long range that does not match", { name: "pnpm", version: `^7${LONG}` }, /does not match the value defined/],
  ["an array, which is ignored", [{ name: "yarn" }], "9.1.2"],
]) {
  test(`node-package-manager: devEngines with ${label}`, async t => {
    const manifest = JSON.stringify({ packageManager: "pnpm@9.1.2", devEngines: { packageManager: engines } });
    const repo = await project(t, ["pnpm-lock.yaml"], manifest);
    if (expected instanceof RegExp) assert.throws(() => decide(repo), error => expected.test(error.message) && error.code === 1);
    else assert.equal(decide(repo).value.version, expected);
  });
}

const INVALID = /is not a valid semver range$/;
const MISMATCH = /does not match the value defined/;
for (const [constraint, expected] of [
  ["~=9.1"], ["^v=9"], ["~=8", MISMATCH], ["=9"], [">=v9.0.0"],
  [">==9.0.0", INVALID], ["^ =9"], ["<=9.1.2 >=v9"],
  ["~  v = 9", INVALID], ["< = 9.1.2", INVALID], ["> =9"], ["~> v9"], ["<v=9.2"],
  ["^vv9"], ["^==9"], [">= v9.0.0"], ["^9 <v=9.2"], ["> =9.1.1"],
  ["^v=8 || ~= 9"], ["=v=9.1.2", INVALID], ["v=v9.1.2", INVALID],
  [">=  9"], ["<= 9.1.2"], ["~ 9"], ["^ v9"],
  ["9 - 10"], ["9.x || >= 10"], [">=\t9"], ["^\tv9"],
  ["~>\t9.1"], ["^= 9"], ["~= 9.1"], ["~> 9.1"],
  [">= =9"], ["< =9.2"], ["=  9.1.2"], ["9.1.2 -  9.2.0"],
  ["^ 8 || ~ 9"], ["> = 9.1.1", INVALID], ["<\t=\t9.2", INVALID], ["~ v=9"],
  ["^  =  9"], ["9.x.1", INVALID], ["X.1", INVALID], ["9.*.x"], ["^9.x.1"], ["~9.x.1"],
  ["^=9"], ["^=8", MISMATCH], ["^9"], ["^8", MISMATCH], ["~9.1"], ["~9.0", MISMATCH], ["9.x"],
  ["8 - 9"], [">=9.0 <9.1", MISMATCH], ["^8 || >=9.1.2"], ["latest", INVALID],
]) {
  test(`node-package-manager: range ${JSON.stringify(constraint)}`, async t => {
    const manifest = JSON.stringify({
      packageManager: "pnpm@9.1.2", devEngines: { packageManager: { name: "pnpm", version: constraint } },
    });
    const repo = await project(t, ["pnpm-lock.yaml"], manifest);
    const run = () => decide(repo, { packageManager: "pnpm" });
    if (expected) assert.throws(run, error => expected.test(error.message) && error.code === 1);
    else assert.equal(run().value.version, "9.1.2");
  });
}

// Where Corepack and Node.js disagree with the former Python command, they win: see known-differences.
test("node-package-manager: ranges and versions are read as semver reads them", async t => {
  const manifest = JSON.stringify({
    packageManager: "pnpm@9.1.2\ufeff", devEngines: { packageManager: { name: "pnpm", version: "^9 +b" } },
  });
  const repo = await project(t, ["pnpm-lock.yaml"], manifest);
  assert.equal(decide(repo).value.version, "9.1.2");
});

test("node-package-manager: an empty object pin does not satisfy devEngines", async t => {
  const manifest = '{"packageManager":{},"devEngines":{"packageManager":{"name":"yarn","version":"1.22.19"}}}';
  const repo = await project(t, ["yarn.lock:classic"], manifest);
  assert.throws(() => decide(repo), fails(1,
    '"packageManager" field is set to {} which does not match the "devEngines.packageManager" field set to "yarn"'));
});

test("node-package-manager: Node.js validates the manifest it loads", async t => {
  const repo = await project(t, ["pnpm-lock.yaml"], '{"name":4,"packageManager":"pnpm@9.1.2"}');
  assert.throws(() => decide(repo), fails(1, `Invalid package config ${repo}/package.json.`));
});

// Regression guard: this text passes Node's package.json reader, and require() then ran it by the link target's name.
for (const target of ["code.js", "code"]) {
  test(`node-package-manager: a package.json link to ${target} is not run`, async t => {
    const repo = await directory(t, { "pnpm-lock.yaml": "", [target]: "{}; globalThis.ciKitRan = true; {}" });
    await symlink(target, join(repo, "package.json"));
    delete globalThis.ciKitRan;
    let failure;
    try {
      decide(repo);
    } catch (error) {
      failure = error;
    }
    assert.equal(globalThis.ciKitRan, undefined, "the linked file ran");
    assert.ok(failure instanceof DecisionError, String(failure));
    assert.ok(failure.message.startsWith(`SyntaxError: ${repo}/package.json: `), failure.message);
  });
}

for (const [label, files, sub, message] of [
  ["an exact foreign engine fails even with onFail warn",
    { "package.json": '{"devEngines":{"packageManager":{"name":"pnpm","version":"9.1.2","onFail":"warn"}}}' }, "",
    /^This project is configured to use pnpm because .* has a "devEngines\.packageManager" field$/],
  ["an engine name with @ is refused", { "package.json": '{"devEngines":{"packageManager":{"name":"yarn@1"}}}' }, "",
    /^The value of devEngines\.packageManager\.name "yarn@1" is not a supported string value$/],
  ["a plain range does not match a prerelease",
    { "package.json": '{"packageManager":"yarn@1.22.19-rc.1","devEngines":{"packageManager":{"name":"yarn","version":"^1"}}}' },
    "", /does not match the value defined/],
  ["an unsupported manager has its own message", { "package.json": '{"packageManager":"bun@1.0.0"}' }, "",
    /^Unsupported package manager specification \(bun@1\.0\.0\)$/],
  ["the message names a parent manifest by its relative path", { "package.json": '{"packageManager":4}' }, "sub",
    /^Invalid package manager specification in \.\.\/package\.json; expected a string$/],
]) {
  test(`node-package-manager: ${label}`, async t => {
    const root = await directory(t, { ...files, [join(sub, "yarn.lock")]: YARN_V1 });
    assert.throws(() => decide(join(root, sub)), error => error.code === 1 && message.test(error.message));
  });
}

test("node-package-manager: the Yarn v1 marker counts only at the start of a line", async t => {
  const repo = await directory(t, { "yarn.lock": "x # yarn lockfile v1\n", "package.json": PIN_YARN });
  assert.equal(decide(repo).value.classic, false);
});

test("node-package-manager: a linked manifest of another type is read as JSON", async t => {
  const repo = await directory(t, { "pnpm-lock.yaml": "", "manifest.txt": PIN_PNPM });
  await symlink("manifest.txt", join(repo, "package.json"));
  assert.equal(decide(repo).value.version, "9.1.2");
});

// Regression guard: "exports" can make resolve() return another file of the project.
test("node-package-manager: reads package.json itself, not what exports points it to", async t => {
  const repo = await directory(t, {
    "pnpm-lock.yaml": "", "other.json": "{}",
    "package.json": '{"name":"","exports":{"./*":"./other.json"},"packageManager":"pnpm@9.1.2"}',
  });
  assert.equal(decide(repo).value.version, "9.1.2");
});

test("node-package-manager: an error of Node's own checks keeps Node's words", async t => {
  const repo = await project(t, ["pnpm-lock.yaml"], '{"exports":{"a":1,},"packageManager":"pnpm@9.1.2"}');
  assert.throws(() => decide(repo),
    fails(1, "SyntaxError: Expected double-quoted property name in JSON at position 7 (line 1 column 8)"));
});
