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
