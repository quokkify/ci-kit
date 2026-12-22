import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { promisify } from "node:util";

const exec = promisify(execFile);
const cwd = new URL("../../../", import.meta.url);

test("bundle is repeatable and --version names version, commit and digest", async t => {
  const dir = await mkdtemp(join(tmpdir(), "ci-kit-bundle-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const a = join(dir, "a.mjs");
  const b = join(dir, "b.mjs");
  for (const outfile of [a, b]) {
    await exec(process.execPath, ["packages/cli/build.mjs", outfile], { cwd });
  }
  const bytes = await readFile(a);
  assert.deepEqual(bytes, await readFile(b));

  const { version } = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
  const head = (await exec("git", ["rev-parse", "HEAD"], { cwd })).stdout.trim();
  const digest = createHash("sha256").update(bytes).digest("hex");
  const { stdout, stderr } = await exec(process.execPath, [a, "--version"], { cwd: dir });
  assert.equal(stdout, `ci-kit-preview ${version} commit=${head} sha256=${digest}\n`);
  assert.equal(stderr, "");
});

test("the bundle runs a decision command", async t => {
  const dir = await mkdtemp(join(tmpdir(), "ci-kit-bundle-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const bundle = join(dir, "ci-kit.mjs");
  await exec(process.execPath, ["packages/cli/build.mjs", bundle], { cwd });
  await writeFile(join(dir, "pom.xml"), "");
  const result = await exec(process.execPath, [bundle, "java-build-tool"], { cwd: dir });
  assert.deepEqual(result, { stdout: '{"tool":"maven"}\n', stderr: "" });
});
