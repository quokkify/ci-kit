// The host loads only the compiled, external reporter. The reporter cannot import this host.
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import test from "node:test";
import { register, run } from "@quokkify/ci-core";
import { junitPlugin } from "@quokkify/ci-plugin-junit";

const { plugin } = await import(pathToFileURL(process.argv[2]).href);
const request = {
  command: "junit summary",
  input: undefined,
  reporters: [{ id: "failure-share", required: true }],
};

test("a separate v1 reporter consumes one real JUnit result alongside JSON", async t => {
  const workspace = await mkdtemp(join(process.env.RUNNER_TEMP, "junit-"));
  t.after(() => rm(workspace, { recursive: true, force: true }));
  const file = join(workspace, "suite.xml");
  const sentinel = join(workspace, "runner-file");
  await writeFile(sentinel, "unchanged");
  const source = junitPlugin({ workspace, env: {
    JUNIT_PATHS: "*.xml", GITHUB_OUTPUT: sentinel, GITHUB_STEP_SUMMARY: sentinel,
  } });
  let calls = 0;
  const capabilities = source.capabilities.map(capability => capability.type !== "command"
    ? capability
    : { ...capability, execute(input) { calls++; return capability.execute(input); } });
  const registry = register([{ ...source, capabilities }, plugin]);
  for (const [xml, expected] of [
    ['<testsuite tests="7" failures="1" errors="2" skipped="2"/>', "3/5"],
    ['<testsuite tests="2" skipped="2"/>', "no executed tests"],
    ['<testsuite tests="0"/>', "no executed tests"],
    ["<testsuites>" + '<testsuite tests="999999999999" failures="1"/>'.repeat(9009)
      + "</testsuites>", "9009/" + (999999999999n * 9009n)],
  ]) {
    await writeFile(file, xml);
    const before = calls;
    const result = await run({
      ...request, reporters: [...request.reporters, { id: "json", required: true }],
    }, registry);
    assert.equal(calls, before + 1);
    assert.equal(result.exitCode, 0);
    assert.equal(result.outcome.kind, "junit.summary/v1");
    assert.ok(Object.isFrozen(result.outcome));
    assert.ok(Object.isFrozen(result.outcome.payload));
    assert.equal(result.outputs.get("failure-share"), expected);
    assert.equal(JSON.parse(result.outputs.get("json")).tests, result.outcome.payload.tests);
    assert.equal(await readFile(sentinel, "utf8"), "unchanged");
  }
});

test("incompatible producers are rejected before execution and invalid counts before rendering", async () => {
  let calls = 0;
  function producer(produces) {
    return { id: "fixture", version: "1.0.0", apiMajor: 1, capabilities: [{
      type: "command", path: request.command, produces,
      async execute() {
        calls++;
        return { ok: true, kind: produces, payload: {
          title: "Mismatch", files: "1", tests: "1", passed: "1", failures: "1",
          errors: "0", skipped: "0", duration: "0", hasFailures: true,
        } };
      },
    }] };
  }
  const unknown = await run(request, register([producer("junit.summary/v2"), plugin]));
  assert.equal(unknown.exitCode, 2);
  assert.equal(calls, 0);
  const invalid = await run(request, register([producer("junit.summary/v1"), plugin]));
  assert.equal(calls, 1);
  assert.equal(invalid.exitCode, 1);
  assert.deepEqual(invalid.failedReporters, ["failure-share"]);
  assert.equal(invalid.outputs.size, 0);
});
