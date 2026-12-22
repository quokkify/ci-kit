import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { DecisionError } from "../dist/decision.js";
import { check, prContract, sections } from "../dist/pr-contract.js";

const NOTE = "## Release note\n\nYou can now upload one results directory per component.\n";
const MIGRATION = "## Migration\n\n1. Rename `x` to `y`.\n";

function event(title, body = "", { labels = [], login = "octocat", type = "User", branch = "feat/x" } = {}) {
  return { pull_request: {
    title, body, labels: labels.map(name => ({ name })), user: { login, type }, head: { ref: branch },
  } };
}

const titles = items => items.map(item => item.title);

function assertContract(payload, { errors = [], warnings = [], notices = [] } = {}) {
  const result = check(payload);
  assert.deepEqual(
    { errors: titles(result.errors), warnings: titles(result.warnings), notices: titles(result.notices), skipped: result.skipped },
    { errors, warnings, notices, skipped: null });
}

for (const [name, payload, expected] of [
  ["feat with release note", event("feat(allure): upload one directory per component", NOTE)],
  ["feat without release note", event("feat(allure): upload one directory per component", "## Summary\nlong"),
    { errors: ["Release note missing"] }],
  ["legacy highlight counts", event("feat(core): add x", "## Highlight\nUsers get x.")],
  ["comment-only release note", event("perf(core): faster x", "## Release note\n<!-- guidance -->\n"),
    { errors: ["Release note missing"] }],
  ["fenced heading is not a section", event("feat(core): add x", "## Usage example\n```md\n## Release note\ntext\n```\n"),
    { errors: ["Release note missing"] }],
  ["fix without note is a notice", event("fix(core): stop the crash on start"), { notices: ["Release note suggested"] }],
  ["chore needs nothing", event("chore(ci-kit): update the shared template")],
  ["title-only label", event("feat(core): add x", "", { labels: ["release-notes: title-only"] })],
  ["internal label", event("feat(core): add x", "", { labels: ["release-notes: internal"] })],
  ["breaking needs both", event("feat(api)!: drop v1 endpoints"), { errors: ["Release note missing", "Migration missing"] }],
  ["breaking with alias heading", event("fix(api)!: drop v1 endpoints", `${NOTE}## Breaking change\n\nUse v2.\n`)],
  ["breaking label does not waive migration",
    event("feat(api)!: drop v1", NOTE, { labels: ["release-notes: title-only"] }), { errors: ["Migration missing"] }],
  ["workflow characters", event("bad %0A::warning::x\r\n::error::y"), { errors: ["PR title"] }],
  ["mixed levels", event("fix(core): change file.py"),
    { warnings: ["Technical title"], notices: ["Release note suggested"] }],
  ["missing scope", event("feat: add x", NOTE), { errors: ["PR title"] }],
  ["unknown type", event("feature(core): add x", NOTE), { errors: ["PR title"] }],
  ["long technical title",
    event("fix(core): handle the edge case in safe_extract.py when the parse_args() call gets odd input", NOTE),
    { warnings: ["Long title", "Technical title"] }],
  ["long note", event("feat(core): add x", `## Release note\n\n${"word ".repeat(70)}\n\n- list\n`),
    { warnings: ["Long release note"] }],
  ["heading in migration", event("feat(api)!: drop v1", `${NOTE}## Migration\n\n### Steps\n1. Do it.\n`),
    { warnings: ["Unsafe markup"] }],
  ["setext line in usage example prose",
    event("feat(core): add x", `${NOTE}## Usage example\n\nTitle\n---\n\`\`\`yaml\na: 1\n\`\`\`\n`),
    { warnings: ["Unsafe markup"] }],
  ["fenced heading is fine", event("feat(core): add x", `${NOTE}## Usage example\n\n\`\`\`md\n# Title\n---\n<!-- x\n\`\`\`\n`)],
  ["unterminated comment", event("feat(core): add x", `${NOTE}## Migration\n\n<!-- guidance that lost its end\n`),
    { warnings: ["Unsafe markup"] }],
  ["unsafe markup", event("feat(core): add x", "## Release note\nSee <details><summary>x 1.2.3</summary>.\n"),
    { warnings: ["Unsafe markup"] }],
  ["title of 72 code points", event(`chore(core): ${"🚀".repeat(59)}`)],
  ["title of 73 code points", event(`chore(core): ${"🚀".repeat(60)}`), { warnings: ["Long title"] }],
  ["release note of 200 emoji", event("feat(core): add x", `## Release note\n${"🚀".repeat(200)}\n`)],
  ["U+2028 does not start a line",
    event("feat(core): add x", `${NOTE}## Usage example\n\ntext\u2028# heading\u2028---\n`)],
  ["U+2028 does not start a list item", event("feat(core): add x", "## Release note\ntext\u2028- item\n")],
  ["long s in markup", event("feat(core): add x", "## Release note\nSee <detailſ>\n"), { warnings: ["Unsafe markup"] }],
  ["dotted capital I in markup", event("feat(core): add x", "## Release note\nSee <DETAİLS>\n"), { warnings: ["Unsafe markup"] }],
  ["dotless i in markup", event("feat(core): add x", "## Release note\nSee <detaıls>\n"), { warnings: ["Unsafe markup"] }],
  ["long s in a heading", event("feat(core): add x", "## Uſage example\nrun\n## Release noteſ\nNew.\n")],
  ["non-ASCII word characters", event("chore(core): call функция()"), { warnings: ["Technical title"] }],
  ["no boundary inside a non-ASCII word", event("chore(core): fixédFooBar and ёsnake_case")],
  ["no boundary between an extension and a non-ASCII letter", event("chore(core): open file.pyé")],
  ["tilde fence hides a heading", event("feat(core): add x", "~~~\n## Release note\nx\n~~~"),
    { errors: ["Release note missing"] }],
  ["a waiver label silences the fix notice", event("fix(core): x", "", { labels: ["release-notes: internal"] })],
  ["release note of two paragraphs", event("feat(core): add x", "## Release note\nA.\n\nB."),
    { warnings: ["Long release note"] }],
  ["file name after a hyphen", event("chore(core): open -.py and é.py"), { warnings: ["Technical title"] }],
  ["empty title", event(""), { errors: ["PR title"] }],
  ["Python whitespace in the title and a heading",
    event("\u001cfeat(core):\u0085add\u3000x\u001f", "##\tRelease note\u0085\n\u001cNew.\u001f")],
  ["byte order mark is not whitespace", event("\ufeffchore(core): x"), { errors: ["PR title"] }],
  ["fence after Python whitespace hides a heading", event("feat(core): add x", "\u0085```\n## Release note\nx\n```"),
    { errors: ["Release note missing"] }],
  ["non-ASCII digit numbers a list", event("feat(core): add x", "## Release note\n\u0663. item"),
    { warnings: ["Long release note"] }],
  ["lone surrogate in a title", event("chore(core): \ud800")],
  ["body that is not text", event("feat(core): add x", ["## Release note", "x"]), { errors: ["Release note missing"] }],
]) {
  test(`check: ${name}`, () => assertContract(payload, expected));
}

for (const [login, type] of [["renovate[bot]", "Bot"], ["github-actions[bot]", "Bot"], ["dependabot[bot]", "User"]]) {
  test(`check: ${login} is exempt`, () => {
    assert.deepEqual(check(event("chore: bump", "", { login, type })),
      { errors: [], warnings: [], notices: [], skipped: `bot pull request (${login})` });
  });
}

test("check: the Bot type alone is exempt", () => {
  assert.equal(check(event("x", "", { login: "app", type: "Bot" })).skipped, "bot pull request (app)");
});

test("check: only the two release-notes labels waive the release note", () => {
  for (const label of ["bug", "release-notes: other", "release-notes", "Release-Notes: internal"]) {
    assertContract(event("feat(core): add x", "", { labels: [label] }), { errors: ["Release note missing"] });
  }
});

for (const [characters, warnings] of [[300, []], [301, ["Long release note"]]]) {
  test(`check: a release note of ${characters} characters`, () => {
    assertContract(event("feat(core): add x", `## Release note\n${"x".repeat(characters)}\n`), { warnings });
  });
}

test("check: labels that are not objects waive nothing", () => {
  const pr = { title: "feat(core): add x", labels: ["release-notes: internal", null, { name: 1 }] };
  assertContract({ pull_request: pr }, { errors: ["Release note missing"] });
});

test("check: a login that is not text does not exempt", () => {
  const pr = { title: "feat(core): add x", user: { login: ["a[bot]"] } };
  assertContract({ pull_request: pr }, { errors: ["Release note missing"] });
});

test("regression guard: bot-like branch names do not exempt a human or a fork", () => {
  for (const branch of ["renovate/x", "release-please--branches--main", "ci-kit/update", "automation/y"]) {
    assertContract(event("feat: add x", "", { branch }), { errors: ["PR title"] });
  }
});

test("check reads a malformed event as empty", () => {
  for (const value of [null, 1, "x", [], {}, { pull_request: null }, { pull_request: [] }]) {
    assert.deepEqual(titles(check(value).errors), ["PR title"]);
  }
});

// The body comes from anyone who opens a pull request. A quadratic pattern takes over 10 seconds on these.
for (const [name, body] of [
  ["spaces inside a heading", `## a${" ".repeat(200_000)}b`],
  ["blank-looking lines in a release note", `## Release note\na${" \n".repeat(100_000)}b`],
]) {
  test(`check takes linear time on ${name}`, () => {
    const start = performance.now();
    check(event("chore(core): x", body));
    const elapsed = performance.now() - start;
    assert.ok(elapsed < 5000, `took ${Math.round(elapsed)} ms`);
  });
}

test("check writes the messages of the workflow", () => {
  assert.equal(check(event("it's  wrong")).errors[0].message,
    "The title \"it's wrong\" is not `type(scope): summary`. Rename the PR to, for example:\n\n"
    + "fix(allure): fail component mode instead of publishing an empty report\n\n"
    + "type is one of: feat, fix, perf, revert, refactor, docs, test, ci, chore, build, style, deps. "
    + "The scope is required; add `!` before the colon for a breaking change. The title is the release-note "
    + "headline: say what the user notices, not which files changed. Editing the PR re-runs this check.");

  const breaking = check(event("feat(api)!: drop v1"));
  assert.deepEqual(breaking.errors, [{
    title: "Release note missing",
    message: "feat! PRs are published in the release notes. Add to the PR body:\n\n## Release note\n\n"
      + "<one paragraph, at most 300 characters, for users: what they can do now or what was broken, "
      + "plus the input, flag or step to use>\n\nIf the title already says everything, add the label "
      + "\"release-notes: title-only\". If only maintainers notice this change, use a maintainer type (chore, "
      + "ci, refactor, ...) or add the label \"release-notes: internal\". Editing the PR re-runs this check.",
  }, {
    title: "Migration missing",
    message: "A `!` title marks a breaking change. Add to the PR body:\n\n## Migration\n\n"
      + "1. <first step users must take when upgrading>\n2. <next step>\n\n"
      + "If users need to do nothing, the change is not breaking: remove the `!` from the title.",
  }]);
  assert.match(check(event("perf(api): x")).errors[0].message, /^perf PRs are published/);

  assert.equal(check(event("fix(core): x")).notices[0].message,
    "This fix is published with its title only. To tell users what was broken and how it showed, "
    + "add a `## Release note` paragraph to the PR body.");

  const long = check(event(`chore(core): parse_args() ${"é".repeat(60)}`, `## Release note\n${"word ".repeat(70)}`));
  assert.deepEqual(long.warnings.map(item => item.message), [
    "The title has 86 characters; keep it at most 72.",
    "The title names a file, function or identifier. Describe what the user notices instead.",
    "Keep `## Release note` to one paragraph of at most 300 characters, without lists; it is "
      + "printed on one line next to the title.",
  ]);

  const unsafe = check(event("chore(core): x", "## Usage example\n<summary>\n<!--\n# H\n## Highlight\n---\n"));
  assert.deepEqual(unsafe.warnings.map(item => item.message), [
    "`## Usage example` contains <details>/<summary> markup and an HTML comment without its closing --> and "
      + "a heading or --- / === line. The release notes escape it and it will look broken; use plain text, "
      + "a **bold** lead-in or a fenced code block.",
    "`## Release note` contains a heading or --- / === line. The release notes escape it and it will look "
      + "broken; use plain text, a **bold** lead-in or a fenced code block.",
  ]);
});

for (const [body, keys] of [
  [NOTE + MIGRATION, ["release note", "migration"]],
  ["## Release note\n<!-- only a comment -->\n## Migration\nStep.\n", ["migration"]],
  ["## Usage example\n````md\n```java\n## Migration\n```\n````\n## Migration\nApply.\n", ["usage example", "migration"]],
  ["## Highlight\nLegacy.\n## Breaking changes\nOld alias.\n## Checklist\n- [ ] x\n", ["release note", "migration"]],
  ["## Release note\nfirst\n## Release note\nduplicate\n", ["release note"]],
  ["## Release notes\nLegacy plural.\n## Release note\nCurrent.\n", ["release note"]],
  ["## Highlight\nLegacy.\n## Release notes\nLegacy plural.\n", ["release note"]],
  ["## Description\nReviewer only.\n", []],
]) {
  test(`sections: ${JSON.stringify(body.slice(0, 30))}`, () => {
    assert.deepEqual([...sections(body).keys()], keys);
  });
}

test("sections keeps the first heading of a name and joins the aliases", () => {
  assert.deepEqual([...sections("## Release note\r\nfirst\r## RELEASE NOTE\ndropped\n## Highlight\nmore\n")],
    [["release note", "first\n\nmore"]]);
});

async function eventFile(t, content) {
  const directory = await mkdtemp(join(tmpdir(), "ci-kit-contract-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "event.json");
  if (content !== undefined) await writeFile(path, content);
  return path;
}

test("pr-contract warns on errors and passes without --enforce", async t => {
  const path = await eventFile(t, JSON.stringify(event("fix(api)!: drop file.py")));
  assert.deepEqual(prContract.decide({ event: path }), {
    value: { verdict: "pass", skipped: null, findings: [
      { severity: "warning", title: "Release note missing" },
      { severity: "warning", title: "Migration missing" },
      { severity: "warning", title: "Technical title" },
    ] },
    failed: false,
  });
});

test("pr-contract fails on errors with --enforce", async t => {
  const path = await eventFile(t, JSON.stringify(event("fix(api)!: drop v1")));
  const { value, failed } = prContract.decide({ event: path, enforce: true });
  assert.equal(failed, true);
  assert.equal(value.verdict, "fail");
  assert.deepEqual(value.findings.map(finding => finding.severity), ["error", "error"]);
});

test("pr-contract with --enforce passes on warnings and keeps notices as notices", async t => {
  const path = await eventFile(t, JSON.stringify(event("fix(core): change file.py")));
  assert.deepEqual(prContract.decide({ event: path, enforce: true }), {
    value: { verdict: "pass", skipped: null, findings: [
      { severity: "warning", title: "Technical title" },
      { severity: "notice", title: "Release note suggested" },
    ] },
    failed: false,
  });
});

test("pr-contract skips a bot without its login", async t => {
  const path = await eventFile(t, JSON.stringify(event("x", "", { login: "a[bot]" })));
  assert.deepEqual(prContract.decide({ event: path, enforce: true }),
    { value: { verdict: "skip", skipped: "bot", findings: [] }, failed: false });
});

for (const [name, content] of [
  ["a missing file", undefined],
  ["invalid JSON", "{"],
  ["NaN, which JSON does not have", '{"pull_request":{"title":"chore(core): x"},"number":NaN}'],
  ["a byte order mark", `\ufeff${JSON.stringify(event("chore(core): x"))}`],
  ["invalid UTF-8", Buffer.from('{"pull_request":{"title":"\xff"}}', "latin1")],
  ["an array", "[]"],
  ["no pull request", "{}"],
  ["a missing title", '{"pull_request":{}}'],
  ["a title that is not text", '{"pull_request":{"title":1}}'],
  ["a user that is not an object", '{"pull_request":{"title":"x","user":"a"}}'],
  ["a user that is a list", '{"pull_request":{"title":"x","user":["x"]}}'],
  ["labels that are not a list", '{"pull_request":{"title":"x","labels":{"a":1}}}'],
]) {
  test(`pr-contract rejects ${name}`, async t => {
    const path = await eventFile(t, content);
    assert.throws(() => prContract.decide({ event: path }), error => error instanceof DecisionError
      && error.code === 2 && error.message === "ci-kit pr-contract: expected a readable pull request event");
  });
}

test("pr-contract takes empty values for the user and labels, as Python does", async t => {
  for (const empty of [null, false, 0, "", [], {}]) {
    const payload = { pull_request: { title: "chore(core): x", user: empty, labels: empty } };
    const path = await eventFile(t, JSON.stringify(payload));
    assert.equal(prContract.decide({ event: path }).value.verdict, "pass");
  }
});
