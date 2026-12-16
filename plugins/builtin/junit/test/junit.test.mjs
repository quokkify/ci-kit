import assert from "node:assert/strict";
import { mkdtemp, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  collectJUnit, renderJson, renderMarkdown, renderOutputs, renderConsole,
} from "../dist/index.js";
import { parseSummary } from "../dist/summary.js";

const records = [
  "files=1", "tests=9007199254740993", "passed=9007199254740992",
  "failures=1", "errors=0", "skipped=0", "duration=0.000000000000000001",
  "has-failures=true", "",
].join("\n");

test("preserves exact strings, failure flag and Markdown suffix", () => {
  const summary = parseSummary(records, "Unit tests");
  assert.equal(renderOutputs(summary), records);
  const json = JSON.parse(renderJson(summary));
  assert.equal(json.tests, "9007199254740993");
  assert.equal(json.duration, "0.000000000000000001");
  assert.equal(json.hasFailures, true);
  assert.match(renderConsole(summary), /9007199254740993/);
  assert.ok(renderMarkdown(summary).startsWith("### Unit tests (failures)\n\n"));
  assert.ok(renderMarkdown(summary).endsWith("0.000000000000000001s |\n"));
});

test("rejects malformed, truncated and inconsistent data", () => {
  for (const bad of [
    records.trimEnd(), records.slice(8), records + "tests=0\n",
    records.replace("errors", "passed"), records.replace("errors", "other"),
    records.replace("true", "TRUE"), records.replace("true", "false"),
    records.replace("0993", "0992"), records.replace("files=1", "files=0"),
    records.replace("0.000000000000000001", "1e-18"), "0".repeat(4097),
  ]) assert.throws(() => parseSummary(bad, "Unit tests"));
});

test("collector uses only explicit inputs and ignores runner destinations", async (t) => {
  const workspace = await mkdtemp(join(tmpdir(), "junit-test-"));
  t.after(() => rm(workspace, { recursive: true, force: true }));
  const env = {
    GITHUB_OUTPUT: join(workspace, "forbidden"),
    GITHUB_STEP_SUMMARY: join(workspace, "forbidden"),
    GITHUB_WORKSPACE: "/missing", TITLE: "Custom", JUNIT_PATHS: "*.xml",
  };
  const missing = await collectJUnit({ workspace, env });
  assert.equal(missing.files, "0");
  assert.ok(renderMarkdown(missing).startsWith("### Custom\n"));
  await assert.rejects(collectJUnit({
    workspace, env: { ...env, FAIL_ON_MISSING: "true" },
  }), { code: 2 });
  await writeFile(join(workspace, "results.xml"), '<testsuite tests="1" failures="1"/>');
  assert.equal((await collectJUnit({ workspace, env })).hasFailures, true);
  assert.deepEqual(await readdir(workspace), ["results.xml"]);
  await assert.rejects(collectJUnit({
    workspace, env: { LEGACY_CWD: ".", LEGACY_VARIANT: "a\n::error::100%" },
  }), { code: 2, message: /a%0A::error::100%25$/ });
});

test("missing workspace is an input failure", async t => {
  const root = await mkdtemp(join(tmpdir(), "missing-test-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  await assert.rejects(collectJUnit({
    workspace: join(root, "absent"), env: {},
  }), { code: 2, message: /No such file or directory/ });
});

test("rejects a switched directory on entry and ascent and restores cwd", async t => {
  const { mkdirSync, renameSync } = await import("node:fs");
  const original = process.cwd();
  const chdir = process.chdir.bind(process);
  for (const phase of ["entry", "ascent"]) {
    const workspace = await mkdtemp(join(tmpdir(), "junit-swap-"));
    t.after(() => rm(workspace, { recursive: true, force: true }));
    const reports = join(workspace, "reports");
    const moved = join(workspace, "moved");
    mkdirSync(reports);
    mkdirSync(moved);
    await writeFile(join(reports, "unit.xml"), '<testsuite tests="1"/>');
    let switched = false;
    const mock = t.mock.method(process, "chdir", name => {
      if (!switched && name === (phase === "entry" ? "reports" : "..")) {
        switched = true;
        renameSync(reports, join(moved, "reports"));
        mkdirSync(reports);
      }
      chdir(name);
    });
    try {
      await assert.rejects(collectJUnit({ workspace, env: { JUNIT_PATHS: "reports/*.xml" } }),
        { code: 2, message: /Directory changed/ });
      assert.ok(switched);
      assert.equal(process.cwd(), original);
    } finally {
      mock.mock.restore();
    }
  }
});

test("rejects a symlink root, workdir or literal prefix", async t => {
  const { symlink } = await import("node:fs/promises");
  const workspace = await mkdtemp(join(tmpdir(), "junit-links-"));
  t.after(() => rm(workspace, { recursive: true, force: true }));
  const link = join(workspace, "link");
  await symlink(workspace, link);
  const original = process.cwd();
  for (const input of [
    { workspace: link, env: {} },
    { workspace, env: { WORKING_DIRECTORY: "link" } },
    { workspace, env: { JUNIT_PATHS: "link/*.xml" } },
  ]) {
    await assert.rejects(collectJUnit(input), { code: 2 });
    assert.equal(process.cwd(), original);
  }
});

test("worker threads cannot change the collector cwd", async () => {
  const { Worker } = await import("node:worker_threads");
  const { once } = await import("node:events");
  const source = `
    import { parentPort } from "node:worker_threads";
    import { collectJUnit } from "${new URL("../dist/index.js", import.meta.url).href}";
    try {
      await collectJUnit({ workspace: ".", env: {} });
      parentPort.postMessage("unexpected success");
    } catch (error) {
      parentPort.postMessage(error.message);
    }
  `;
  const worker = new Worker(new URL("data:text/javascript," + encodeURIComponent(source)));
  const [message] = await once(worker, "message");
  assert.match(message, /requires a POSIX main thread/);
});
