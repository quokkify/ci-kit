import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const cli = fileURLToPath(new URL("../dist/main.js", import.meta.url));

async function setup(t, files = []) {
  const cwd = await mkdtemp(join(tmpdir(), "ci-kit-decisions-"));
  t.after(() => rm(cwd, { recursive: true, force: true }));
  for (const name of files) await writeFile(join(cwd, name), "");
  return (...args) => promisify(execFile)(process.execPath, [cli, "java-build-tool", ...args], { cwd });
}

test("a decision is one line of JSON on stdout", async t => {
  const invoke = await setup(t, ["pom.xml"]);
  for (const args of [[], ["--repo", ".", "--format", "json"]]) {
    assert.deepEqual(await invoke(...args), { stdout: '{"tool":"maven"}\n', stderr: "" });
  }
});

test("a refused decision prints only its message and exits with its code", async t => {
  const invoke = await setup(t);
  await assert.rejects(invoke(), { code: 2, stdout: "", stderr: "Could not detect Gradle or Maven\n" });
});

test("usage errors exit with two", async t => {
  const invoke = await setup(t, ["pom.xml"]);
  for (const args of [["--format", "yaml"], ["--unknown"], ["extra"], ["--version"]]) {
    await assert.rejects(invoke(...args), { code: 2, stdout: "", stderr: "Invalid arguments. See --help\n" });
  }
});

async function directory(t, files) {
  const cwd = await mkdtemp(join(tmpdir(), "ci-kit-decisions-"));
  t.after(() => rm(cwd, { recursive: true, force: true }));
  for (const [name, content] of Object.entries(files)) await writeFile(join(cwd, name), content);
  return (...args) => promisify(execFile)(process.execPath, [cli, ...args], { cwd });
}

test("pr-contract exits with one for errors only with --enforce and keeps the event text to itself", async t => {
  const invoke = await directory(t, { "event.json": '{"pull_request":{"title":"private %0A::error::"}}' });
  const findings = severity => `"findings":[{"severity":"${severity}","title":"PR title"}]}\n`;
  assert.deepEqual(await invoke("pr-contract", "--event", "event.json"),
    { stdout: `{"verdict":"pass","skipped":null,${findings("warning")}`, stderr: "" });
  await assert.rejects(invoke("pr-contract", "--event", "event.json", "--enforce"),
    { code: 1, stdout: `{"verdict":"fail","skipped":null,${findings("error")}`, stderr: "" });
  await assert.rejects(invoke("pr-contract"), { code: 2, stdout: "", stderr: "Invalid arguments. See --help\n" });
});

test("node-package-manager passes every option to the decision", async t => {
  const invoke = await directory(t, { "pnpm-lock.yaml": "", "package.json": '{"packageManager":"pnpm@9.1.2"}' });
  const node = (...args) => invoke("node-package-manager", ...args);
  const answer = (name, version, strategy) =>
    `{"name":${name},"classic":false,"version":${version},"strategy":${strategy}`;
  assert.equal((await node()).stdout,
    `${answer('"pnpm"', '"9.1.2"', '"pnpm install --frozen-lockfile"')},"cache-path":null}\n`);
  assert.equal((await node("--package-manager", "npm", "--cache-dependencies", "false")).stdout,
    `${answer('"npm"', null, '"npm install"')}}\n`);
  assert.equal((await node("--install-command", "make deps")).stdout,
    `${answer('"npm"', null, '"custom"')},"cache-path":null}\n`);
  assert.equal((await node("--install-dependencies", "false")).stdout,
    `${answer('"pnpm"', '"9.1.2"', null)},"cache-path":null}\n`);
  await assert.rejects(node("--corepack-version", "0.37"),
    { code: 2, stdout: "", stderr: "corepack-version must be an exact version\n" });
});
