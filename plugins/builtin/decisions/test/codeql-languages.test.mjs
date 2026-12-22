import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { access, mkdir, mkdtemp, readdir, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { DecisionError, codeqlLanguages, decisionCommands } from "../dist/index.js";

const MODULES = ["python", "node", "java"];
// A git hook exports GIT_INDEX_FILE and more, which would redirect the fixtures and the command.
for (const name of Object.keys(process.env)) {
  if (name.startsWith("GIT_")) delete process.env[name];
}
const env = {
  ...process.env,
  GIT_CONFIG_GLOBAL: "/dev/null",
  GIT_CONFIG_NOSYSTEM: "1",
  GIT_AUTHOR_NAME: "t",
  GIT_AUTHOR_EMAIL: "t@example.invalid",
  GIT_COMMITTER_NAME: "t",
  GIT_COMMITTER_EMAIL: "t@example.invalid",
};

function git(repo, args, input) {
  const config = ["-c", "core.excludesFile=/dev/null", "-c", "core.attributesFile=/dev/null"];
  return execFileSync("git", ["-C", repo, ...config, ...args], { env, input, maxBuffer: Infinity }).toString().trim();
}

async function write(repo, files) {
  for (const [name, content] of Object.entries(files)) {
    await mkdir(dirname(join(repo, name)), { recursive: true });
    await writeFile(join(repo, name), content);
  }
}

async function commit(repo, modules, files) {
  for (const name of await readdir(repo)) {
    if (name !== ".git") await rm(join(repo, name), { recursive: true });
  }
  for (const module of ["core", ...modules]) {
    await write(repo, {
      [`.copier-answers.${module}.yml`]: `module: ${module}\n`,
      [`.ci/modules/${module}.yml`]: "schema_version: 1\n",
    });
  }
  await write(repo, files);
  git(repo, ["add", "-A"]);
  git(repo, ["commit", "-q", "-m", "state"]);
  return git(repo, ["rev-parse", "HEAD"]);
}

async function directory(t) {
  const path = await mkdtemp(join(tmpdir(), "ci-kit-codeql-"));
  t.after(() => rm(path, { recursive: true, force: true }));
  return path;
}

async function pullRequest(t, baseModules, headModules, headFiles) {
  const repo = await directory(t);
  git(repo, ["init", "-q", "-b", "main"]);
  const base = await commit(repo, baseModules, {});
  await commit(repo, headModules, headFiles);
  return { repo, base };
}

const languages = options => codeqlLanguages.decide({ repo: ".", override: "[]", ...options }).value;

function refuses(options) {
  assert.throws(() => languages(options), error => error instanceof DecisionError && error.code === 2
    && error.cause instanceof Error && error.message === "ci-kit codeql-languages: check the override, checkout and local base commit");
}

test("codeql-languages is registered", () => {
  assert.ok(decisionCommands.includes(codeqlLanguages));
  assert.equal(codeqlLanguages.name, "codeql-languages");
});

for (const [label, files, expected] of [
  ["TypeScript and Java files", { "web.ts": "", "Main.java": "" }, ["actions", "javascript-typescript", "java-kotlin"]],
  ["a Python script", { "bin/job": "#!/usr/bin/env python3\n" }, ["actions", "python"]],
  ["a Node script", { "bin/job": "#!/usr/bin/env node\n" }, ["actions", "javascript-typescript"]],
  ["documents only", { "docs.md": "" }, ["actions"]],
  ["a script named ..job", { "..job": "#!/usr/bin/env python3\n" }, ["actions", "python"]],
  ["a suffix in capitals", { "Main.JAVA": "" }, ["actions", "java-kotlin"]],
  // Python lowers the Kelvin sign to "k".
  ["a Kelvin sign in the suffix", { "page.nj\u212a": "" }, ["actions", "javascript-typescript"]],
]) {
  test(`codeql-languages: removed modules with ${label}`, async t => {
    const { repo, base } = await pullRequest(t, MODULES, [], files);
    await write(repo, { "untracked.py": "ignored" });
    assert.deepEqual(languages({ repo, base }), expected);
  });
}

for (const declaration of ["[", "schema_version: 999\n"]) {
  test(`codeql-languages: the declaration ${JSON.stringify(declaration)} still counts`, async t => {
    const { repo, base } = await pullRequest(t, MODULES, ["java"], { "keep.py": "" });
    await write(repo, { ".ci/modules/java.yml": declaration });
    git(repo, ["add", ".ci/modules/java.yml"]);
    assert.deepEqual(languages({ repo }), ["actions", "java-kotlin"]);
    assert.deepEqual(languages({ repo, base }), ["actions", "java-kotlin", "python"]);
  });
}

// Literal, so that a lost entry still fails once the comparison with Python is gone.
for (const [module, language, suffixes] of [
  ["python", "python", [".py", ".pyw", ".pyi"]],
  ["node", "javascript-typescript", [
    ".js", ".jsx", ".mjs", ".cjs", ".es6", ".es", ".xsjs", ".xsjslib",
    ".ts", ".tsx", ".mts", ".cts",
    ".htm", ".html", ".xhtm", ".xhtml", ".vue", ".hbs", ".ejs", ".njk", ".erb", ".jsp", ".dot",
  ]],
  ["java", "java-kotlin", [".java"]],
]) {
  for (const suffix of suffixes) {
    test(`codeql-languages: a ${suffix} file keeps ${language}`, async t => {
      const { repo, base } = await pullRequest(t, [module], [], { [`only${suffix}`]: "" });
      assert.deepEqual(languages({ repo, base }), ["actions", language]);
    });
  }
}

for (const [language, module, interpreters] of [
  ["python", "python", ["python", "python3", "python2.7"]],
  ["javascript-typescript", "node", ["node", "nodejs", "bun", "tsx"]],
]) {
  for (const interpreter of interpreters) {
    test(`codeql-languages: a ${interpreter} script keeps ${language}`, async t => {
      const { repo, base } = await pullRequest(t, [module], [], { job: `#!/usr/bin/env ${interpreter}\n` });
      assert.deepEqual(languages({ repo, base }), ["actions", language]);
    });
  }
}

test("codeql-languages: a git variable that is not UTF-8 yields no decision", async t => {
  const { repo, base } = await pullRequest(t, ["python"], [], { "keep.py": "" });
  // Node reads each byte of the environment that is not UTF-8 as U+FFFD.
  process.env.GIT_INDEX_FILE = join(repo, ".git", "index\ufffd");
  t.after(() => delete process.env.GIT_INDEX_FILE);
  refuses({ repo, base });
});

test("codeql-languages: an override needs no checkout", async t => {
  const repo = join(await directory(t), "missing");
  assert.deepEqual(languages({ repo, override: '["ruby","actions"]', base: "" }), ["ruby", "actions"]);
});

for (const override of ["{}", "null", '"python"', "[1]", "[", ""]) {
  test(`codeql-languages: the override ${JSON.stringify(override)} is refused`, async t => {
    refuses({ repo: await directory(t), override });
  });
}

test("codeql-languages: a missing base yields no decision", async t => {
  const { repo } = await pullRequest(t, ["node"], [], {});
  for (const base of ["", "a".repeat(40), "a".repeat(64), "HEAD"]) refuses({ repo, base });
});

test("codeql-languages: an index entry without its object yields no decision", async t => {
  const { repo, base } = await pullRequest(t, ["python"], [], {});
  git(repo, ["update-index", "--index-info"], `100644 ${"1".repeat(40)}\tjob\n`);
  refuses({ repo, base });
});

test("codeql-languages: git output over 1 MB still gives a decision", async t => {
  const { repo, base } = await pullRequest(t, ["python"], [], { job: `#!/bin/python\n${"#".repeat(2 << 20)}` });
  const oid = git(repo, ["hash-object", "-w", "--stdin"], "");
  const entries = Array.from({ length: 12000 }, (_, i) => `100644 ${oid}\tgenerated/${"x".repeat(40)}-${i}.txt\n`);
  git(repo, ["update-index", "--index-info"], entries.join(""));
  assert.ok(git(repo, ["ls-files", "-s", "-z"]).length > 1 << 20);
  assert.deepEqual(languages({ repo, base }), ["actions", "python"]);
});

test("codeql-languages: a module directory that cannot be read yields no decision", async t => {
  const repo = await directory(t);
  await mkdir(join(repo, ".ci"));
  // A link to itself cannot be read by anyone, so this holds for root too.
  await symlink("modules", join(repo, ".ci", "modules"));
  refuses({ repo });
});

test("codeql-languages: a file where the module directory belongs holds no modules", async t => {
  const repo = await directory(t);
  await write(repo, { ".ci": "", ".copier-answers.python.yml": "" });
  assert.deepEqual(languages({ repo }), ["actions", "python"]);
});

test("codeql-languages: git fetches no object that a partial clone lacks", async t => {
  const { repo, base } = await pullRequest(t, ["python"], [], { job: "#!/usr/bin/env python3\n" });
  const promisor = await directory(t);
  execFileSync("git", ["clone", "-q", "--bare", "--no-hardlinks", repo, promisor], { env });
  git(promisor, ["config", "uploadpack.allowFilter", "true"]);
  git(promisor, ["config", "uploadpack.allowAnySHA1InWant", "true"]);
  git(repo, ["remote", "add", "origin", `file://${promisor}`]);
  git(repo, ["config", "remote.origin.promisor", "true"]);
  git(repo, ["config", "extensions.partialClone", "origin"]);
  const oid = git(repo, ["rev-parse", "HEAD:job"]);
  const object = join(repo, ".git", "objects", oid.slice(0, 2), oid.slice(2));
  await rm(object);
  refuses({ repo, base });
  await assert.rejects(access(object));
});
