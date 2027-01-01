import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { promisify } from "node:util";
import { checkCanaryTag } from "../canary/gate.mjs";

test("accepts the tag that names the package version", () => {
  assert.doesNotThrow(() => checkCanaryTag("junit-canary-v0.1.0", "0.1.0"));
});

test("rejects a tag for another version", () => {
  assert.throws(
    () => checkCanaryTag("junit-canary-v0.1.1", "0.1.0"),
    /tag junit-canary-v0\.1\.1 does not match packages\/cli\/package\.json version 0\.1\.0/,
  );
});

test("rejects toolkit and malformed tags", () => {
  for (const tag of ["v0.1.0", "junit-canary-0.1.0", "junit-canary-v0.1"]) {
    assert.throws(() => checkCanaryTag(tag, "0.1.0"));
  }
});

test("rejects versions that are not MAJOR.MINOR.PATCH", () => {
  for (const version of ["0.1.0-rc.1", "01.0.0", "0.01.0", "0.1.00", "0.1"]) {
    assert.throws(() => checkCanaryTag(`junit-canary-v${version}`, version), /is not MAJOR\.MINOR\.PATCH/);
  }
});

test("gate command reads the package version and annotates failures", async () => {
  const { version } = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
  const invoke = tag => promisify(execFile)(process.execPath, ["packages/cli/canary/gate.mjs", tag], {
    cwd: new URL("../../../", import.meta.url),
  });
  const tag = `junit-canary-v${version}`;
  const result = await invoke(tag);
  assert.equal(result.stdout, `tag ${tag} matches version ${version}\n`);
  assert.equal(result.stderr, "");
  await assert.rejects(invoke("v1.0.0"), {
    code: 1,
    stderr: `::error title=JUnit canary gate::tag v1.0.0 does not match packages/cli/package.json version ${version}\n`,
  });
});
