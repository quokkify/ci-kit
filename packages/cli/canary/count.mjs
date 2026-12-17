import { execFileSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { parseArgs } from "node:util";

const SHADOW = "JUnit canary shadow";
const UNAVAILABLE = "JUnit canary unavailable";
const JOBS = ["aggregator / Test", "webhook / Test", "integration / Test"];

export function tally(runs, { expectedJobs, now }) {
  let counted = 0;
  let unavailable = 0;
  let observed = 0;
  let firstShadowRunAt = null;
  const differences = [];

  // The API returns the latest attempt's jobs. Count each run ID only once.
  for (const run of new Map(runs.map(run => [run.id, run])).values()) {
    const hasVerdict = run.jobs.some(job => job.annotations.some(
      ({ title }) => title === SHADOW || title === UNAVAILABLE,
    ));
    if (!hasVerdict) continue;
    observed++;
    if (firstShadowRunAt === null || Date.parse(run.createdAt) < Date.parse(firstShadowRunAt)) {
      firstShadowRunAt = run.createdAt;
    }

    const before = differences.length;
    let incomplete = false;
    for (const name of expectedJobs) {
      const annotations = run.jobs.find(job => job.name === name)?.annotations ?? [];
      let matched = false;
      for (const { title, message } of annotations) {
        if (title === UNAVAILABLE) incomplete = true;
        if (title !== SHADOW) continue;
        if (message === "match") matched = true;
        else differences.push({ runId: run.id, job: name, message });
      }
      if (!matched) incomplete = true;
    }
    if (differences.length !== before) continue;
    if (incomplete) unavailable++;
    else counted++;
  }

  const days = firstShadowRunAt === null ? 0 : Math.floor((now.getTime() - Date.parse(firstShadowRunAt)) / 86_400_000);
  const unavailableRatio = observed ? unavailable / observed : 0;
  return {
    counted, differences, unavailable, firstShadowRunAt, days, unavailableRatio,
    success: counted >= 30 && days >= 14 && differences.length === 0,
    watch: unavailableRatio > 0.1,
  };
}

function githubPages(endpoint) {
  const output = execFileSync("gh", ["api", "--paginate", "--slurp", endpoint], {
    encoding: "utf8", maxBuffer: 64 * 1024 * 1024,
  });
  return JSON.parse(output);
}

export function collect(repo, workflow, since, pages = githubPages) {
  const base = `repos/${repo}`;
  const endpoint = `${base}/actions/workflows/${encodeURIComponent(workflow)}/runs?status=completed&created=>=${since}`;
  const runPages = pages(endpoint);
  const total = runPages[0].total_count;
  const runs = runPages.flatMap(page => page.workflow_runs);
  // Filtered workflow searches can stop after 1,000 results, even with pagination.
  const unique = new Map(runs.map(run => [run.id, run]));
  if (unique.size < total) {
    throw new Error(`Received only ${unique.size} of ${total} workflow runs. Narrow the date range with --since.`);
  }
  return Array.from(unique.values(), run => {
    const jobs = pages(`${base}/actions/runs/${run.id}/jobs?filter=latest`)
      .flatMap(page => page.jobs)
      .filter(job => JOBS.includes(job.name));
    return {
      id: run.id,
      createdAt: run.created_at,
      jobs: jobs.map(job => ({
        name: job.name,
        annotations: pages(`${base}/check-runs/${job.id}/annotations`).flat(),
      })),
    };
  });
}

if (process.argv[1] && import.meta.filename === realpathSync(process.argv[1])) {
  const { values: { repo, workflow, since } } = parseArgs({
    options: { repo: { type: "string" }, workflow: { type: "string" }, since: { type: "string" } },
  });
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo) || !workflow || !/^\d{4}-\d{2}-\d{2}$/.test(since)) {
    throw new Error("Expected --repo OWNER/REPO --workflow FILE --since YYYY-MM-DD");
  }
  const runs = collect(repo, workflow, since);
  console.log(JSON.stringify(tally(runs, { expectedJobs: JOBS, now: new Date() })));
}
