import { appendFileSync, readFileSync } from "node:fs";
import { register, run } from "@quokkify/ci-core";
import { gatePlugin, type GateInput } from "@quokkify/ci-plugin-decisions";

export type GateOptions = Omit<GateInput, "jobs"> & { readonly jobsFile?: string; readonly summary?: string };

function readText(path: string | undefined): string | null {
  if (!path) return null;
  try {
    // Strict UTF-8, and a byte order mark stays in the text so that JSON.parse refuses it.
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(readFileSync(path));
  } catch {
    return null;
  }
}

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
