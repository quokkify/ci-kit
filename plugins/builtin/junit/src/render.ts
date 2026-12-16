import type { JUnitSummary } from "./summary.js";

export function renderOutputs(s: JUnitSummary): string {
  return [
    `files=${s.files}`, `tests=${s.tests}`, `passed=${s.passed}`,
    `failures=${s.failures}`, `errors=${s.errors}`, `skipped=${s.skipped}`,
    `duration=${s.duration}`, `has-failures=${s.hasFailures}`, "",
  ].join("\n");
}

export function renderMarkdown(s: JUnitSummary): string {
  return [
    `### ${s.title}${s.hasFailures ? " (failures)" : ""}`,
    "",
    "| Files | Tests | Passed | Failed | Errors | Skipped | Duration |",
    "|------:|------:|-------:|-------:|-------:|--------:|---------:|",
    `| ${s.files} | ${s.tests} | ${s.passed} | ${s.failures} | ${s.errors} | ${s.skipped} | ${s.duration}s |`,
    "",
  ].join("\n");
}

export function renderConsole(s: JUnitSummary): string {
  return `Aggregated ${s.files} JUnit file(s): tests=${s.tests} passed=${s.passed} ` +
    `failures=${s.failures} errors=${s.errors} skipped=${s.skipped} duration=${s.duration}s\n`;
}

export function renderJson(summary: JUnitSummary): string {
  return JSON.stringify({ kind: "junit.summary/v1", ...summary }) + "\n";
}
