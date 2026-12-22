import { appendFileSync } from "node:fs";
import { register, run } from "@quokkify/ci-core";
import { gatePlugin, readText, type GateInput } from "@quokkify/ci-plugin-decisions";

export type GateOptions = Omit<GateInput, "jobs"> & { readonly jobsFile?: string; readonly summary?: string };

export async function gate({ jobsFile, summary, ...args }: GateOptions): Promise<void> {
  const annotate = process.env.GITHUB_ACTIONS === "true";
  const findings = annotate ? "annotations" : "text";
  const input: GateInput = { ...args, jobs: readText(jobsFile) };
  const reporters = ["table", findings].map(id => ({ id, required: true }));
  const result = await run({ command: "gate", input, reporters }, register([gatePlugin]));
  process.exitCode = result.exitCode;
  if (!result.outcome.ok) {
    console.error(result.outcome.message);
    return;
  }
  if (result.failedReporters.length) {
    console.error("Could not complete the command");
    return;
  }
  const table = result.outputs.get("table")!;
  const lines = result.outputs.get(findings)!;
  if (/\p{Surrogate}/u.test(table + lines)) {
    process.exitCode = 1;
    console.error("ci-kit gate: the output is not valid Unicode");
    return;
  }
  process.stdout.write(table);
  if (summary) {
    try {
      appendFileSync(summary, table);
    } catch (error) {
      process.exitCode = 1;
      console.error(`ci-kit gate: cannot write --summary ${summary}: ${(error as Error).message}`);
      return;
    }
  }
  (annotate ? process.stdout : process.stderr).write(lines);
}
