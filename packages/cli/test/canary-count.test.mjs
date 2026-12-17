import assert from "node:assert/strict";
import test from "node:test";
import { tally } from "../canary/count.mjs";

const expectedJobs = ["aggregator / Test", "webhook / Test", "integration / Test"];
const now = new Date("2026-12-17T12:00:00Z");
const options = { expectedJobs, now };
const match = { title: "JUnit canary shadow", message: "match" };
const unavailable = { title: "JUnit canary unavailable", message: "download failed (HTTP 404)" };
const difference = { title: match.title, message: "tests action=3 canary=4" };

function run(id, createdAt = "2026-12-03T12:00:00Z") {
  return { id, createdAt, jobs: expectedJobs.map(name => ({ name, annotations: [match] })) };
}

test("counts a run whose three jobs match", () => {
  const item = run(1);
  assert.deepEqual(tally([item, item], options), {
    counted: 1, differences: [], unavailable: 0, firstShadowRunAt: item.createdAt,
    days: 14, unavailableRatio: 0, success: false, watch: false,
  });
});

test("a difference in any job fails the run and is listed", () => {
  const item = run(42);
  item.jobs[0].annotations = [unavailable];
  item.jobs[1].annotations = [match, unavailable, difference, { ...difference, message: "passed action=2 canary=3" }];
  const result = tally([item], options);
  assert.equal(result.counted, 0);
  assert.equal(result.unavailable, 0);
  assert.deepEqual(result.differences, [
    { runId: 42, job: "webhook / Test", message: "tests action=3 canary=4" },
    { runId: 42, job: "webhook / Test", message: "passed action=2 canary=3" },
  ]);
});

test("a missing or unavailable verdict makes the run unavailable", () => {
  const missing = run(1);
  missing.jobs.pop();
  const silent = run(2);
  silent.jobs[1].annotations = [];
  const failed = run(3, "2026-12-01T12:00:00Z");
  failed.jobs[0].annotations.push(unavailable);
  const result = tally([missing, silent, failed], options);
  assert.equal(result.unavailable, 3);
  assert.equal(result.firstShadowRunAt, failed.createdAt);
  assert.equal(result.counted, 0);
  assert.deepEqual(result.differences, []);
});

test("runs without any shadow verdict are ignored", () => {
  const early = run(1, "2026-11-01T00:00:00Z");
  for (const job of early.jobs) job.annotations = [{ title: "Other", message: "match" }];
  assert.deepEqual(tally([early, { ...run(2), jobs: [] }], options), {
    counted: 0, differences: [], unavailable: 0, firstShadowRunAt: null,
    days: 0, unavailableRatio: 0, success: false, watch: false,
  });
  assert.equal(tally([early, run(3)], options).days, 14);
});

test("success needs 30 counted runs and 14 days with no difference", () => {
  const runs = Array.from({ length: 30 }, (_, id) => run(id, "2026-12-03T12:00:01Z"));
  assert.equal(tally(runs, options).success, false);
  runs[0] = run(0, "2026-11-27T12:00:00Z");
  assert.equal(tally(runs.slice(0, 29), options).success, false);
  runs[0] = run(0);
  assert.equal(tally(runs, options).success, true);
  const bad = run(30);
  bad.jobs[2].annotations = [difference];
  assert.equal(tally([...runs, bad], options).success, false);
});

test("watch flags more than 10 % unavailable", () => {
  const runs = Array.from({ length: 30 }, (_, id) => run(id));
  for (const item of runs.slice(0, 3)) item.jobs.pop();
  runs[5].jobs[0].annotations = [difference, difference];
  const result = tally(runs, options);
  assert.equal(result.unavailableRatio, 0.1);
  assert.equal(result.watch, false);
  runs[3].jobs.pop();
  assert.equal(tally(runs, options).watch, true);
});
