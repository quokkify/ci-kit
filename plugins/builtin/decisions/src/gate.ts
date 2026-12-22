// The rules and messages are those of tools/ci_kit/gate.py and of _gate in tools/ci_kit/cli.py.
import type { Outcome, Plugin, Reporter } from "@quokkify/ci-plugin-api";
import { repr } from "./python-text.js";

export interface GateRow {
  readonly module: string; readonly ref: string; readonly result: string; readonly category: string;
  readonly failingStep: string; readonly code: string; readonly template: string;
}
export interface GateInput {
  readonly enabled: string; readonly needs: string; readonly planCodes: string; readonly templateCommits: string;
  readonly ref: string;
  /** Text of the jobs file, or null when there is none or it cannot be read. */
  readonly jobs: string | null;
}

type Fields = Readonly<Record<string, unknown>>;
interface Step { readonly name: string; readonly number?: number; readonly conclusion?: unknown }
interface Job { readonly name: string; readonly steps?: readonly Step[] | null; readonly conclusion?: unknown }

const KIND = "gate/v1";
// ModuleInfo.job of modules.py. A name that is not here is its own job.
const MODULE_JOBS: ReadonlyMap<string, string | null> = new Map([
  ["core", "core-checks"], ["java", "java"], ["python", "python"], ["node", "node"], ["docker", "docker"],
  ["security", null], ["release", null], ["allure", null], ["renovate", null], ["labels", null],
]);
const TOOLKIT_STEPS = new Set([
  "Check out repository", "Check out toolkit actions", "Resolve build tool for dependency cache", "Set up Java",
  "Resolve build tool and commands", "Upload test artifacts", "Set up Python", "Prepare Python package manager",
  "Cache Python dependencies", "Set up Node.js", "Prepare Node.js package manager", "Cache Node.js dependencies",
  "Set up Docker Buildx",
]);
const RESULT_LABELS: ReadonlyMap<string, string> =
  new Map([["success", "ok"], ["failure", "fail"], ["cancelled", "cancelled"], ["skipped", "skipped"]]);
const DOCS_BASE = "https://github.com/quokkify/ci-kit/blob";

class Refusal extends Error {}

function isFields(value: unknown): value is Fields {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isStrings(value: unknown): value is readonly string[] {
  return Array.isArray(value) && value.every(item => typeof item === "string");
}

function parse(text: string, option: string): unknown {
  try {
    return JSON.parse(text);
  } catch (error) {
    // The reason can quote the input. On one line it cannot start a workflow command.
    throw new Refusal(`${option} is not valid JSON: ${(error as Error).message.replace(/[\r\n]+/g, " ")}`);
  }
}

function isStep(value: unknown): value is Step {
  return isFields(value) && typeof value.name === "string"
    && (value.number === undefined || typeof value.number === "number");
}

function isJob(value: unknown): value is Job {
  return isFields(value) && typeof value.name === "string"
    && (value.steps === undefined || value.steps === null
      || (Array.isArray(value.steps) && value.steps.every(isStep)));
}

/** A file of another shape counts as no file: it only loses the category. */
function readJobs(text: string | null): readonly Job[] | null {
  if (text === null) return null;
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (isFields(data)) data = data.jobs;
  return Array.isArray(data) && data.every(isJob) ? data : null;
}

function failingStep(jobs: readonly Job[], id: string): string {
  const job = jobs.find(({ name, conclusion }) => conclusion === "failure"
    && name.split(" / ").some(part => part === id || part.startsWith(`${id} (`)));
  let first: Step | undefined;
  for (const step of job?.steps ?? []) {
    if (step.conclusion === "failure" && (!first || (step.number ?? 0) < (first.number ?? 0))) first = step;
  }
  return first?.name ?? "";
}

const COLON = /[ \t\r\n]*:/y;

/**
 * The keys of a JSON object in the order of its text, as Python keeps them. Object.keys puts "10" before "b".
 * The text must be valid JSON. A pattern for a whole string would overflow the stack on millions of escapes.
 */
function keys(text: string): ReadonlySet<string> {
  const found = new Set<string>();
  let depth = 0;
  for (let at = 0; at < text.length; at++) {
    const char = text.charAt(at);
    if (char === "{" || char === "[") depth++;
    else if (char === "}" || char === "]") depth--;
    else if (char === '"') {
      const start = at;
      while (text.charAt(++at) !== '"') if (text.charAt(at) === "\\") at++;
      COLON.lastIndex = at + 1;
      if (depth === 1 && COLON.test(text)) found.add(JSON.parse(text.slice(start, at + 1)) as string);
    }
  }
  return found;
}

function resultOf(needs: Fields, id: string): string {
  const entry = Object.hasOwn(needs, id) ? needs[id] : undefined;
  return isFields(entry) && typeof entry.result === "string" ? entry.result : "skipped";
}

function evaluate(input: GateInput): { rows: GateRow[]; ok: boolean } {
  const enabled = parse(input.enabled, "--enabled");
  const needs = parse(input.needs, "--needs");
  if (!isStrings(enabled)) throw new Refusal("--enabled must be a JSON array of strings");
  if (!isFields(needs)) throw new Refusal("--needs must be a JSON object");
  const planCodes = parse(input.planCodes, "--plan-codes");
  const commits = parse(input.templateCommits, "--template-commits");
  if (!isStrings(planCodes)) throw new Refusal("--plan-codes must be a JSON array of strings");
  if (!isFields(commits) || !isStrings(Object.values(commits))) {
    throw new Refusal("--template-commits must be a JSON object of strings");
  }
  // Node.js puts U+FFFD where an argument is not valid UTF-8, so two names could become one and a job
  // that failed or never ran could count as successful. Python keeps them apart.
  for (const option of ["enabled", "needs"] as const) {
    if (input[option].includes("\ufffd")) throw new Refusal(`--${option} is not valid Unicode`);
  }

  const jobs = readJobs(input.jobs);
  const rows: GateRow[] = [];
  let ok = true;
  const row = (module: string, result: string, category = "", step = "", code = "", template = "-") => rows.push({
    module, ref: input.ref, result: RESULT_LABELS.get(result) ?? result, category, failingStep: step, code, template,
  });
  const handled = new Set(["plan"]);
  const planResult = resultOf(needs, "plan");
  if (planResult !== "success") {
    ok = false;
    row("plan", planResult, "template", "", planCodes.join(","));
  }
  for (const module of enabled) {
    const known = MODULE_JOBS.get(module);
    if (known === null) continue;
    const id = known ?? module;
    handled.add(id);
    const result = resultOf(needs, id);
    const template = Object.hasOwn(commits, module) ? commits[module] as string : "-";
    if (result !== "success") ok = false;
    if (result === "skipped" && planResult !== "success") {
      row(module, result, "", "plan failed", "", template);
    } else if (result === "skipped") {
      row(module, result, "template", "", "CIK-CORE-020", template);
    } else if (result === "failure") {
      const step = jobs ? failingStep(jobs, id) : "";
      const category = !step ? "unknown" : TOOLKIT_STEPS.has(step) ? "toolkit" : "project";
      row(module, result, category, step, "", template);
    } else {
      row(module, result, "", "", "", template);
    }
  }
  for (const id of keys(input.needs)) {
    if (handled.has(id)) continue;
    const result = resultOf(needs, id);
    if (result !== "success" && result !== "skipped") {
      ok = false;
      row(id, result, "unknown");
    }
  }
  return { rows, ok };
}

function cell(value: string): string {
  return value.replaceAll("|", "\\|").replaceAll("\n", " ");
}

function table(rows: readonly GateRow[]): string {
  const lines = [
    "| module | template @ | ci-kit @ | result | category | failing step | code |",
    "| --- | --- | --- | --- | --- | --- | --- |",
  ];
  for (const row of rows) {
    const code = row.code.split(",").filter(Boolean)
      .map(item => `[${item}](${DOCS_BASE}/${row.ref}/docs/errors/${item}.md)`).join(", ");
    const ref = [...row.ref].slice(0, 12).join("");
    const cells = [
      cell(row.module), cell(row.template), cell(ref), row.result, cell(row.category), cell(row.failingStep), code,
    ];
    lines.push(`| ${cells.join(" | ")} |`);
  }
  return `${lines.join("\n")}\n`;
}

function findings(rows: readonly GateRow[]): { code: string; detail: string }[] {
  return rows.filter(row => row.result !== "ok").map(({ module, result, category, failingStep: step, code }) => {
    const parts = [category, step && `step ${repr(step)}`].filter(Boolean);
    return { code, detail: `${module}: ${result}${parts.length ? ` (${parts.join(", ")})` : ""}` };
  });
}

const escapeData = (value: string) => value.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");
const escapeProperty = (value: string) => escapeData(value).replaceAll(":", "%3A").replaceAll(",", "%2C");

function reporter(id: string, render: (rows: readonly GateRow[]) => string): Reporter {
  return { type: "reporter", id, accepts: KIND, render: result => render((result.payload as { rows: GateRow[] }).rows) };
}

export const gatePlugin: Plugin = {
  id: "gate",
  version: "0.1.0",
  apiMajor: 1,
  capabilities: [
    {
      type: "command",
      path: "gate",
      produces: KIND,
      async execute(input): Promise<Outcome> {
        try {
          const { rows, ok } = evaluate(input as GateInput);
          return { ok: true, kind: KIND, payload: { rows }, failed: !ok };
        } catch (error) {
          if (!(error instanceof Refusal)) throw error;
          return { ok: false, code: 1, message: `ci-kit gate: ${error.message}` };
        }
      },
    },
    reporter("table", table),
    reporter("annotations", rows => findings(rows).map(({ code, detail }) =>
      `::error${code ? ` title=${escapeProperty(code)}` : ""}::${escapeData(detail)}\n`).join("")),
    reporter("text", rows => findings(rows).map(({ code, detail }) => `${code || "gate"} ${detail}\n`).join("")),
  ],
};
