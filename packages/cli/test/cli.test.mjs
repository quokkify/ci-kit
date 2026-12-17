import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import assert from "node:assert/strict";
import test from "node:test";

const cli = fileURLToPath(new URL("../dist/main.js", import.meta.url));

async function setup(t) {
  const cwd = await mkdtemp(join(tmpdir(), "ci-kit-cli-"));
  t.after(() => rm(cwd, { recursive: true, force: true }));
  const output = join(cwd, "output");
  const summary = join(cwd, "summary");
  await writeFile(output, "previous=1\n");
  await writeFile(summary, "previous\n");
  await writeFile(join(cwd, "unit.xml"), '<testsuite tests="2" failures="1"/>');
  const env = { GITHUB_OUTPUT: output, GITHUB_STEP_SUMMARY: summary };
  const invoke = (...args) => promisify(execFile)(process.execPath, [cli, "junit", "summary", ...args], { cwd, env });
  return { invoke, output, summary };
}

test("local formats do not write to runner destinations", async t => {
  const { invoke, output, summary } = await setup(t);
  const json = await invoke("--format", "json", "--paths", "*.xml");
  assert.equal(JSON.parse(json.stdout).failures, "1");
  assert.equal(json.stderr, "");
  assert.match((await invoke("--paths", "*.xml")).stdout, /tests=2/);
  const missing = await invoke("--format", "json");
  assert.equal(JSON.parse(missing.stdout).files, "0");
  assert.match(missing.stderr, /^::warning::/);
  assert.equal(await readFile(output, "utf8"), "previous=1\n");
  assert.equal(await readFile(summary, "utf8"), "previous\n");
});

test("input errors leave runner files intact, then GitHub appends", async t => {
  const { invoke, output, summary } = await setup(t);
  for (const args of [["--format", "other"], ["--unknown"], ["--format", "github", "--fail-on-missing"]]) {
    await assert.rejects(invoke(...args), { code: 2 });
  }
  assert.equal((await invoke("--format", "github", "--paths", "*.xml")).stdout, "");
  assert.match(await readFile(output, "utf8"), /^previous=1\nfiles=1\ntests=2\n/);
  assert.match(await readFile(summary, "utf8"), /^previous\n### Test results \(failures\)/);
});

test("--version names the workspace build and its file digest", async () => {
  const { stdout, stderr } = await promisify(execFile)(process.execPath, [cli, "--version"]);
  const digest = createHash("sha256").update(await readFile(cli)).digest("hex");
  assert.equal(stdout, `ci-kit-preview workspace commit=unknown sha256=${digest}\n`);
  assert.equal(stderr, "");
});
