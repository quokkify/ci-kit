import assert from "node:assert/strict";
import test from "node:test";
import { gatePlugin } from "../dist/index.js";

const REF = "0123456789abcdef0123";
const DOCS = `https://github.com/quokkify/ci-kit/blob/${REF}/docs/errors`;
const HEADER = "| module | template @ | ci-kit @ | result | category | failing step | code |\n"
  + "| --- | --- | --- | --- | --- | --- | --- |\n";

const [command, ...reporters] = gatePlugin.capabilities;

function needs({ plan = "success", core = "success", java = "success", all, ...extra } = {}) {
  if (all) plan = core = java = all;
  return Object.fromEntries(Object.entries({ plan, "core-checks": core, java, ...extra })
    .map(([name, result]) => [name, { result, outputs: {} }]));
}

const json = value => value === null || typeof value === "string" ? value : JSON.stringify(value);

async function gate(enabled, results, { jobs = null, planCodes = [], commits = {}, ref = REF } = {}) {
  const outcome = await command.execute({
    enabled: json(enabled), needs: json(results), planCodes: json(planCodes), templateCommits: json(commits),
    ref, jobs: json(jobs),
  });
  if (!outcome.ok) return outcome;
  const output = Object.fromEntries(reporters.map(reporter => [reporter.id, reporter.render(outcome)]));
  const rows = Object.fromEntries(outcome.payload.rows.map(row => [row.module, row]));
  return { ...output, failed: outcome.failed, rows, modules: outcome.payload.rows.map(row => row.module) };
}

const failedStep = (name, number = 4) => [
  { name: "ci / core-checks / core-checks", conclusion: "success", steps: [] },
  { name: "ci / java (Application Java) / ci", conclusion: "failure", steps: [
    { name: "Set up job", conclusion: "success", number: 1 },
    { name, conclusion: "failure", number },
    { name: "Post", conclusion: "failure", number: 9 },
  ] },
];
const failedJob = (name, ...steps) => ({ name, conclusion: "failure", steps });
const step = (name, number) => ({ name, conclusion: "failure", number });
const failedJava = name => gate(["core", "java"], needs({ java: "failure" }), { jobs: failedStep(name) });

test("the plugin has one command and three reporters of its kind", () => {
  assert.equal(command.path, "gate");
  assert.equal(command.produces, "gate/v1");
  assert.deepEqual(reporters.map(({ id, accepts }) => [id, accepts]),
    [["table", "gate/v1"], ["annotations", "gate/v1"], ["text", "gate/v1"]]);
});

test("all success passes with the whole table and no findings", async () => {
  const result = await gate(["core", "java"], needs({ all: "success" }), { jobs: [] });
  assert.equal(result.failed, false);
  assert.equal(result.table, `${HEADER}| core | - | 0123456789ab | ok |  |  |  |\n`
    + "| java | - | 0123456789ab | ok |  |  |  |\n");
  assert.equal(result.annotations, "");
  assert.equal(result.text, "");
});

test("a module without a job is not gated", async () => {
  const release = await gate(["core", "java", "release"], needs({ all: "success" }), { jobs: [] });
  assert.equal(release.failed, false);
  assert.deepEqual(release.modules, ["core", "java"]);
  for (const name of ["security", "release", "allure", "renovate", "labels"]) {
    const result = await gate(["core", name], needs({ java: "skipped" }));
    assert.equal(result.failed, false, name);
    assert.deepEqual(result.modules, ["core"], name);
  }
});

test("a cancelled module fails and a disabled skipped one does not", async () => {
  const cancelled = await gate(["core", "java"], needs({ java: "cancelled" }), { jobs: [] });
  assert.equal(cancelled.failed, true);
  assert.equal(cancelled.rows.java.result, "cancelled");
  assert.equal(cancelled.text, "gate java: cancelled\n");
  assert.equal(cancelled.annotations, "::error::java: cancelled\n");
  assert.equal((await gate(["core"], needs({ java: "skipped" }))).failed, false);
});

test("an enabled module that was skipped is CIK-CORE-020 with a runbook link", async () => {
  const result = await gate(["core", "java"], needs({ java: "skipped" }), { jobs: [] });
  assert.equal(result.failed, true);
  assert.equal(result.table, `${HEADER}| core | - | 0123456789ab | ok |  |  |  |\n`
    + `| java | - | 0123456789ab | skipped | template |  | [CIK-CORE-020](${DOCS}/CIK-CORE-020.md) |\n`);
  assert.equal(result.text, "CIK-CORE-020 java: skipped (template)\n");
  assert.equal(result.annotations, "::error title=CIK-CORE-020::java: skipped (template)\n");
  const codes = await gate(["java"], needs({ java: "skipped" }), { planCodes: ["CIK-CORE-010"] });
  assert.equal(codes.rows.java.code, "CIK-CORE-020");
});

test("an enabled module whose job is not in needs is skipped and fails", async () => {
  const result = await gate(["java"], { plan: { result: "success" } });
  assert.equal(result.failed, true);
  assert.equal(result.rows.java.result, "skipped");
});

test("a failed step is toolkit or project", async () => {
  const setup = (await failedJava("Set up Java")).rows.java;
  assert.deepEqual([setup.category, setup.failingStep], ["toolkit", "Set up Java"]);
  assert.equal((await failedJava("Gradle test with bounded recovery")).rows.java.category, "project");
  const toolkit = [
    "Check out repository", "Check out toolkit actions", "Resolve build tool for dependency cache", "Set up Java",
    "Resolve build tool and commands", "Upload test artifacts", "Set up Python", "Prepare Python package manager",
    "Cache Python dependencies", "Set up Node.js", "Prepare Node.js package manager", "Cache Node.js dependencies",
    "Set up Docker Buildx",
  ];
  for (const name of toolkit) assert.equal((await failedJava(name)).rows.java.category, "toolkit", name);
  for (const name of ["Test", "Lint", "Build image", "Validate inputs", "set up java"]) {
    assert.equal((await failedJava(name)).rows.java.category, "project", name);
  }
});

test("a failed module test job fails its language as the step says", async () => {
  for (const [name, category] of [["Gradle module test with bounded recovery", "project"], ["Set up Java", "toolkit"]]) {
    const jobs = [failedJob("java (GW) / test (core)", step(name, 3))];
    const result = await gate(["core", "java"], needs({ java: "failure" }), { jobs });
    assert.equal(result.failed, true);
    assert.deepEqual([result.rows.java.category, result.rows.java.failingStep], [category, name]);
  }
});

test("each language module is categorized by its own job", async () => {
  for (const [module, name, category] of [
    ["python", "Set up Python", "toolkit"], ["python", "Test", "project"], ["node", "Set up Node.js", "toolkit"],
    ["node", "Lint", "project"], ["docker", "Set up Docker Buildx", "toolkit"], ["docker", "Build image", "project"],
  ]) {
    const jobs = [failedJob(`ci / ${module} (Component) / ci`, step(name, 2))];
    const found = (await gate(["core", module], needs({ [module]: "failure" }), { jobs })).rows[module];
    assert.deepEqual([found.category, found.failingStep], [category, name]);
  }
});

test("the first failed step by number decides, and only in the first failed job", async () => {
  const jobs = failedStep("Gradle test with bounded recovery", 7);
  jobs[1].steps.push(step("Set up Java", 3));
  const found = await gate(["java"], needs({ java: "failure" }), { jobs });
  assert.equal(found.rows.java.failingStep, "Set up Java");
  const equal = [failedJob("java", step("b", 1), step("a", 1))];
  assert.equal((await gate(["java"], needs({ java: "failure" }), { jobs: equal })).rows.java.failingStep, "b");
  const unnumbered = [failedJob("java", step("b", 1), { name: "a", conclusion: "failure" })];
  assert.equal((await gate(["java"], needs({ java: "failure" }), { jobs: unnumbered })).rows.java.failingStep, "a");
  const later = [failedJob("java (a) / ci"), failedJob("java (b) / ci", step("Set up Java", 1))];
  const first = (await gate(["java"], needs({ java: "failure" }), { jobs: later })).rows.java;
  assert.deepEqual([first.category, first.failingStep], ["unknown", ""]);
});

test("only a failed job with the module's own name is read", async () => {
  const jobs = ["javascript", "java(x)", "a/java", "Java", "x java"].map(name => failedJob(name, step("s", 1)));
  jobs.push({ name: "java", conclusion: "success", steps: [step("s", 1)] });
  assert.equal((await gate(["java"], needs({ java: "failure" }), { jobs })).rows.java.category, "unknown");
});

test("a plan failure is template and modules are not blamed", async () => {
  const bare = await gate([], needs({ plan: "failure", core: "skipped", java: "skipped" }), { jobs: [] });
  assert.equal(bare.failed, true);
  assert.deepEqual([bare.rows.plan.category, bare.rows.plan.code], ["template", ""]);
  const result = await gate(["core", "java"], needs({ plan: "failure", core: "skipped", java: "skipped" }),
    { planCodes: ["CIK-CORE-010", "CIK-CORE-003"], commits: { core: "c0ffee" } });
  assert.equal(result.failed, true);
  assert.equal(result.table, `${HEADER}| plan | - | 0123456789ab | fail | template |  | `
    + `[CIK-CORE-010](${DOCS}/CIK-CORE-010.md), [CIK-CORE-003](${DOCS}/CIK-CORE-003.md) |\n`
    + "| core | c0ffee | 0123456789ab | skipped |  | plan failed |  |\n"
    + "| java | - | 0123456789ab | skipped |  | plan failed |  |\n");
  assert.equal(result.annotations, "::error title=CIK-CORE-010%2CCIK-CORE-003::plan: fail (template)\n"
    + "::error::core: skipped (step 'plan failed')\n::error::java: skipped (step 'plan failed')\n");
  assert.equal(result.text, "CIK-CORE-010,CIK-CORE-003 plan: fail (template)\n"
    + "gate core: skipped (step 'plan failed')\ngate java: skipped (step 'plan failed')\n");
  const cancelled = await gate(["core"], needs({ plan: "cancelled", core: "failure" }));
  assert.equal(cancelled.rows.core.result, "fail");
});

test("template commits are shown for modules only, and an empty one stays empty", async () => {
  const commits = { core: "abcdef1234567890", java: "", plan: "x" };
  const { table } = await gate(["core", "java"], needs({ plan: "failure", core: "skipped" }), { commits });
  assert.match(table, /^\| plan \| - \|/m);
  assert.match(table, /^\| core \| abcdef1234567890 \|/m);
  assert.match(table, /^\| java \|  \|/m);
});

test("without jobs the decision stands and the category is unknown", async () => {
  for (const jobs of [null, "{", "", "1", "{}", '{"jobs":1}', "[1]", "[null]", "[[]]", '\ufeff[]',
    '[{}]', '[{"name":5}]', '[{"name":"x","steps":1}]', '[{"name":"x","steps":[1]}]',
    '[{"name":"x","steps":[{}]}]', '[{"name":"x","steps":[{"name":"s","number":"1"}]}]',
    '[{"name":"x","steps":[{"name":"s","number":null}]}]']) {
    const bad = jobs?.startsWith("[{")
      ? JSON.stringify([...JSON.parse(jobs), ...failedStep("Set up Java")]) : jobs;
    const result = await gate(["core", "java"], needs({ java: "failure" }), { jobs: bad });
    assert.equal(result.failed, true, String(jobs));
    assert.equal(result.rows.java.category, "unknown", String(jobs));
  }
});

test("a jobs wrapper and steps that are absent or null are read", async () => {
  const jobs = { jobs: [{ name: "a" }, { name: "b", steps: null }, ...failedStep("Set up Java")] };
  assert.equal((await gate(["java"], needs({ java: "failure" }), { jobs })).rows.java.category, "toolkit");
});

test("a failed job of a module that is not enabled fails the gate", async () => {
  for (const [result, label] of [["failure", "fail"], ["cancelled", "cancelled"], ["neutral", "neutral"]]) {
    const found = await gate([], needs({ core: "skipped", java: result }), { jobs: [] });
    assert.equal(found.failed, true);
    assert.deepEqual([found.rows.java.result, found.rows.java.category], [label, "unknown"]);
  }
  const skipped = await gate([], needs({ core: "skipped", java: "skipped" }), { jobs: [] });
  assert.equal(skipped.failed, false);
  assert.equal(skipped.table, HEADER);
});

test("rows of jobs that are not enabled keep the order of needs", async () => {
  const results = '{"plan":{"result":"success"},"b":{"result":"failure"},"10":{"result":"failure"},"2":{"result":"failure"},'
    + '"a":{"result":"failure","x":{"9":1,"y":"\\"}{"}},"\\u0030":{"result":"failure"},"b":{"result":"cancelled"}}';
  const found = await gate([], results);
  assert.deepEqual(found.text.match(/(?<=gate )[^:]+/g), ["b", "10", "2", "a", "0"]);
  assert.equal(found.rows.b.result, "cancelled");
  const nested = await gate([], '{"plan":{"result":"success"},"a":{"result":"failure","b":1},'
    + '"c":{"result":"failure"},"b":{"result":"failure"}}');
  assert.deepEqual(nested.modules, ["a", "c", "b"]);
});

test("needs with millions of escapes is still decided", async () => {
  const results = `{"plan":{"result":"success"},"a":{"result":"failure","x":"${"\\\\".repeat(5e6)}"}}`;
  assert.deepEqual((await gate([], results)).modules, ["a"]);
});

test("names of object prototypes are unknown names", async () => {
  for (const name of ["constructor", "toString", "__proto__", "hasOwnProperty"]) {
    const missing = await gate([name], needs());
    assert.equal(missing.failed, true, name);
    assert.equal(missing.rows[name].result, "skipped", name);
    assert.match(missing.table, new RegExp(`^\\| ${name} \\| - \\|`, "m"));
    const failed = await gate([], `{"plan":{"result":"success"},"${name}":{"result":"failure"}}`);
    assert.equal(failed.failed, true, name);
    assert.deepEqual(failed.modules, [name]);
    const odd = await gate([], `{"plan":{"result":"success"},"a":{"result":"${name}"}}`);
    assert.equal(odd.text, `gate a: ${name} (unknown)\n`);
  }
  const inherited = await gate(["java"], '{"plan":{"result":"success"},"java":{"__proto__":{"result":"success"}}}');
  assert.equal(inherited.failed, true);
});

test("a step name cannot break the table or an annotation", async () => {
  const found = await failedJava("a | b\n100% ::x\r");
  assert.equal(found.table.split("\n")[3],
    "| java | - | 0123456789ab | fail | project | a \\| b 100% ::x\r |  |");
  assert.equal(found.annotations, "::error::java: fail (project, step 'a | b\\n100%25 ::x\\r')\n");
  const result = await gate([], needs({ java: "a|b\n%" }));
  assert.equal(result.table.slice(HEADER.length), "| java | - | 0123456789ab | a|b\n% | unknown |  |  |\n");
  assert.equal(result.annotations, "::error::java: a|b%0A%25 (unknown)\n");
});

test("every text cell is escaped, and an annotation keeps its own characters apart", async () => {
  const hostile = "a|b\nc";
  const found = await gate([hostile], { plan: { result: "success" } }, { commits: { [hostile]: hostile }, ref: hostile });
  assert.equal(found.table.slice(HEADER.length),
    `| a\\|b c | a\\|b c | a\\|b c | skipped | template |  | [CIK-CORE-020]`
    + `(https://github.com/quokkify/ci-kit/blob/${hostile}/docs/errors/CIK-CORE-020.md) |\n`);
  const plan = await gate([], needs({ plan: "a\rb" }), { planCodes: ["x:y,z%"] });
  assert.equal(plan.annotations, "::error title=x%3Ay%2Cz%25::plan: a%0Db (template)\n");
});

test("empty plan codes give no link, no title and the word gate", async () => {
  const found = await gate([], needs({ plan: "failure" }), { planCodes: [""] });
  assert.equal(found.table, `${HEADER}| plan | - | 0123456789ab | fail | template |  |  |\n`);
  assert.equal(found.text, "gate plan: fail (template)\n");
  assert.equal(found.annotations, "::error::plan: fail (template)\n");
});

test("the ref is cut to 12 code points", async () => {
  const found = await gate(["core"], needs(), { ref: "🚀".repeat(13) });
  assert.match(found.table, new RegExp(`\\| ${"🚀".repeat(12)} \\| ok`, "u"));
});

test("the reason for invalid JSON stays on one line", async () => {
  const outcome = await gate("[", "x\n::stop-commands::t\r\n");
  assert.equal(outcome.code, 1);
  const second = await gate("[]", "x\n::stop-commands::t\r\n");
  assert.match(second.message, /^ci-kit gate: --needs is not valid JSON: [^\r\n]+$/);
});

test("malformed arguments are refused in Python's order", async () => {
  const invalid = /^ci-kit gate: (--[a-z-]+) is not valid JSON: ./;
  for (const [args, message] of [
    [["[", "nope"], "--enabled is not valid JSON"], [["{}", "nope"], "--needs is not valid JSON"],
    [["{}", "[]"], "--enabled must be a JSON array of strings"], [["[1]", {}], "--enabled must be a JSON array of strings"],
    [["[]", "[]"], "--needs must be a JSON object"], [["[]", "null"], "--needs must be a JSON object"],
    [[[], {}, "1", "{"], "--template-commits is not valid JSON"],
    [[[], {}, "[", "1"], "--plan-codes is not valid JSON"],
    [[[], {}, '{"a":1}', "1"], "--plan-codes must be a JSON array of strings"],
    [[[], {}, "[1]"], "--plan-codes must be a JSON array of strings"],
    [[[], {}, "[]", "[]"], "--template-commits must be a JSON object of strings"],
    [[[], {}, "[]", '{"core":1}'], "--template-commits must be a JSON object of strings"],
  ]) {
    const [enabled, results, planCodes = [], commits = {}] = args;
    const outcome = await gate(enabled, results, { planCodes, commits });
    assert.equal(outcome.code, 1, message);
    if (message.endsWith("JSON")) assert.equal(invalid.exec(outcome.message)?.[1], message.split(" ")[0]);
    else assert.equal(outcome.message, `ci-kit gate: ${message}`);
  }
});

test("a replacement character in --enabled or --needs is refused", async () => {
  // Node.js puts it where an argument is not valid UTF-8, so two different names could become one.
  const passing = { plan: { result: "success" }, "a\ufffd": { result: "success" } };
  assert.deepEqual(await gate(["a\ufffd"], passing), { ok: false, code: 1, message: "ci-kit gate: --enabled is not valid Unicode" });
  assert.deepEqual(await gate([], passing), { ok: false, code: 1, message: "ci-kit gate: --needs is not valid Unicode" });
  assert.equal((await gate('["a\\ufffd"]', '{"a\\ufffd":{"result":"success"},"plan":{"result":"success"}}')).failed, false);
});
