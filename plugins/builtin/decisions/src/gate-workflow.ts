// The script of the step `Evaluate gate` in .github/workflows/validate.yml.
import { appendFileSync, writeFileSync } from "node:fs";
import { annotations, evaluate, readText, table } from "./gate.js";

// Node.js exits with 0 when a script ends, whatever it has done. Only the last line passes.
process.exitCode = 1;

// A carriage return starts a new line of the log, and the runner reads its old `##[` commands anywhere in a line.
const logged = (text: string) => text.replaceAll("\r", " ").replaceAll("##[", "## [");

/** The jobs of NEEDS without a result. evaluate() reads such a job as skipped. */
function withoutResult(needs: string): string[] {
  return Object.entries(JSON.parse(needs) as object)
    .filter(([, job]) => typeof job?.result !== "string").map(([name]) => name);
}

function judge(): boolean {
  const { env } = process;
  const needs = env.NEEDS ?? "";
  const { rows, ok } = evaluate({
    enabled: env.ENABLED || "[]", needs, planCodes: env.PLAN_CODES || "[]",
    templateCommits: env.TEMPLATE_COMMITS || "{}", ref: env.TOOLKIT_REF ?? "", jobs: readText("jobs.json"),
  });
  // A successful plan always writes a list, at least `[]`, so an empty value is an output that got lost.
  if (!env.ENABLED && !rows.length) throw new Error("plan succeeded but named no modules");
  const summary = table(rows);
  const findings = annotations(rows);
  if (/\p{Surrogate}/u.test(summary + findings)) throw new Error("the output is not valid Unicode");
  // Synchronous writes: output that cannot be written is an error before the verdict.
  writeFileSync(1, logged(summary));
  appendFileSync(env.GITHUB_STEP_SUMMARY ?? "", summary);
  writeFileSync(1, findings);
  const missing = withoutResult(needs);
  if (missing.length) throw new Error(`no result for: ${missing.join(", ")}`);
  return ok === true;
}

let ok = false;
try {
  ok = judge();
} catch (error) {
  writeFileSync(2, `${logged(`ci-kit gate: ${(error as Error).message.replaceAll("\n", " ")}`)}\n`);
}
if (ok === true) process.exitCode = 0;
