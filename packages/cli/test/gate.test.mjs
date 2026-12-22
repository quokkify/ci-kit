import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const cli = fileURLToPath(new URL("../dist/main.js", import.meta.url));
const REF = "0123456789abcdef0123";
const HEADER = "| module | template @ | ci-kit @ | result | category | failing step | code |\n"
  + "| --- | --- | --- | --- | --- | --- | --- |\n";
const PASS = ["--enabled", '["core"]', "--needs", '{"plan":{"result":"success"},"core-checks":{"result":"success"}}',
  "--ref", REF];
const FAIL = ["--enabled", '["java"]', "--needs", '{"plan":{"result":"success"},"java":{"result":"failure"}}',
  "--ref", REF];
const OK_TABLE = `${HEADER}| core | - | 0123456789ab | ok |  |  |  |\n`;
const table = (category, step) => `${HEADER}| java | - | 0123456789ab | fail | ${category} | ${step} |  |\n`;
const JOBS = JSON.stringify([{ name: "java", conclusion: "failure", steps: [{ name: "Set up Java", conclusion: "failure" }] }]);

async function setup(t) {
  const cwd = await mkdtemp(join(tmpdir(), "ci-kit-gate-"));
  t.after(() => rm(cwd, { recursive: true, force: true }));
  const invoke = (args, env = {}) => {
    const { status, stdout, stderr } = spawnSync(process.execPath, [cli, "gate", ...args], { cwd, env, encoding: "utf8" });
    return { status, stdout, stderr };
  };
  return { cwd, invoke };
}

test("the table goes to stdout and to the end of the summary, then the findings", async t => {
  const { cwd, invoke } = await setup(t);
  await writeFile(join(cwd, "summary.md"), "existing\n");
  await writeFile(join(cwd, "jobs.json"), JOBS);
  const args = [...FAIL, "--jobs-file", "jobs.json", "--summary", "summary.md"];
  const rows = table("toolkit", "Set up Java");
  assert.deepEqual(invoke(args), { status: 1, stdout: rows, stderr: "gate java: fail (toolkit, step 'Set up Java')\n" });
  assert.deepEqual(invoke(args, { GITHUB_ACTIONS: "true" }),
    { status: 1, stdout: `${rows}::error::java: fail (toolkit, step 'Set up Java')\n`, stderr: "" });
  assert.deepEqual(invoke(args, { GITHUB_ACTIONS: "1" }).stderr, "gate java: fail (toolkit, step 'Set up Java')\n");
  assert.equal(await readFile(join(cwd, "summary.md"), "utf8"), `existing\n${rows}${rows}${rows}`);
});

test("a passing gate exits with zero and an empty --summary writes nothing", async t => {
  const { invoke } = await setup(t);
  assert.deepEqual(invoke([...PASS, "--summary", ""]), { status: 0, stdout: OK_TABLE, stderr: "" });
});

test("a jobs file that cannot be read leaves the category unknown", async t => {
  const { cwd, invoke } = await setup(t);
  await writeFile(join(cwd, "bom.json"), `\ufeff${JOBS}`);
  await writeFile(join(cwd, "latin.json"), Buffer.from(JOBS.replace("}]}]", ',"x":"é"}]}]'), "latin1"));
  for (const path of ["", "no.json", ".", "bom.json", "latin.json"]) {
    const { status, stdout } = invoke([...FAIL, "--jobs-file", path]);
    assert.deepEqual([status, stdout], [1, table("unknown", "")], path);
  }
});

test("a summary that cannot be written fails a passing gate and stops the findings", async t => {
  const { invoke } = await setup(t);
  for (const [args, rows] of [[PASS, OK_TABLE], [FAIL, table("unknown", "")]]) {
    for (const env of [{}, { GITHUB_ACTIONS: "true" }]) {
      const { status, stdout, stderr } = invoke([...args, "--summary", "no/summary.md"], env);
      assert.deepEqual([status, stdout], [1, rows]);
      assert.match(stderr, /^ci-kit gate: cannot write --summary no\/summary\.md: ENOENT[^\n]*\n$/);
    }
  }
});

test("a whole surrogate pair is written as it is", async t => {
  const { invoke } = await setup(t);
  const { status, stdout } = invoke([...PASS, "--template-commits", '{"core":"🚀"}']);
  assert.deepEqual([status, stdout], [0, OK_TABLE.replace("| - |", "| 🚀 |")]);
});

test("a lone surrogate writes nothing but its message", async t => {
  const { cwd, invoke } = await setup(t);
  await writeFile(join(cwd, "summary.md"), "existing\n");
  assert.deepEqual(invoke([...PASS, "--template-commits", '{"core":"\\ud800"}', "--summary", "summary.md"]),
    { status: 1, stdout: "", stderr: "ci-kit gate: the output is not valid Unicode\n" });
  assert.equal(await readFile(join(cwd, "summary.md"), "utf8"), "existing\n");
});

test("refused arguments print only their message", async t => {
  const { invoke } = await setup(t);
  assert.deepEqual(invoke(["--enabled", "{}", "--needs", "{}", "--ref", REF]),
    { status: 1, stdout: "", stderr: "ci-kit gate: --enabled must be a JSON array of strings\n" });
});

test("usage errors exit with two", async t => {
  const { invoke } = await setup(t);
  for (const args of [PASS.slice(2), PASS.slice(0, 2), [...PASS, "--format", "json"], [...PASS, "extra"]]) {
    assert.deepEqual(invoke(args), { status: 2, stdout: "", stderr: "Invalid arguments. See --help\n" });
  }
});
