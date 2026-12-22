import assert from "node:assert/strict";
import test from "node:test";
import { DecisionError, compactJson, decisionCommands, decisionPlugin, javaBuildTool } from "../dist/index.js";

test("compactJson escapes like Python's json.dumps", () => {
  assert.equal(compactJson({ a: "é\u007f🚀", b: [null, true] }), '{"a":"\\u00e9\\u007f\\ud83d\\ude80","b":[null,true]}');
  assert.equal(compactJson('q"\\\b\f\n\r\t\u0000\u001f ~\u2028\ud800'),
    '"q\\"\\\\\\b\\f\\n\\r\\t\\u0000\\u001f ~\\u2028\\ud800"');
});

const command = decide => ({ name: "sample", description: "Sample", options: [], decide });
const capabilities = decide => {
  const [execute, reporter] = decisionPlugin(command(decide)).capabilities;
  return { execute, reporter };
};

test("a decision command becomes a versioned plugin with a JSON reporter", async () => {
  const { execute, reporter } = capabilities(options => ({ value: { repo: options.repo }, failed: true }));
  assert.equal(execute.path, "sample");
  assert.equal(execute.produces, "sample/v1");
  assert.equal(reporter.id, "json");
  const outcome = await execute.execute({ repo: "é" });
  assert.deepEqual(outcome, { ok: true, kind: "sample/v1", payload: { repo: "é" }, failed: true });
  assert.equal(reporter.render(outcome), '{"repo":"\\u00e9"}\n');
});

test("a DecisionError becomes a failure and other errors stay unexpected", async () => {
  const refused = capabilities(() => { throw new DecisionError("no", 2); });
  assert.deepEqual(await refused.execute.execute({}), { ok: false, code: 2, message: "no" });
  assert.equal(new DecisionError("no").code, 1);
  const broken = capabilities(() => { throw new TypeError("bug"); });
  await assert.rejects(broken.execute.execute({}), TypeError);
});

test("java-build-tool is registered", () => {
  assert.ok(decisionCommands.includes(javaBuildTool));
  assert.equal(javaBuildTool.name, "java-build-tool");
});
