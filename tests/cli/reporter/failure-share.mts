// Consumer fixture for API major 1 and junit.summary/v1 at 34335b0.
import type { Plugin } from "@quokkify/ci-plugin-api";
import type { JUnitSummary } from "@quokkify/ci-plugin-junit";

const kind = "junit.summary/v1";

function count(value: unknown): string {
  if (typeof value !== "string" || !/^(0|[1-9][0-9]*)$/.test(value)) {
    throw new Error("Invalid count");
  }
  return value;
}

function decode(value: unknown): JUnitSummary {
  if (!value || typeof value !== "object" ||
      !("title" in value) || typeof value.title !== "string" ||
      !("duration" in value) || typeof value.duration !== "string" ||
      !/^(0|[1-9][0-9]*)(\.[0-9]{1,18})?$/.test(value.duration) ||
      !("hasFailures" in value) || typeof value.hasFailures !== "boolean" ||
      !("files" in value && "tests" in value && "passed" in value &&
        "failures" in value && "errors" in value && "skipped" in value)) {
    throw new Error("Invalid JUnit summary");
  }
  const summary: JUnitSummary = {
    title: value.title, duration: value.duration, hasFailures: value.hasFailures,
    files: count(value.files), tests: count(value.tests), passed: count(value.passed),
    failures: count(value.failures), errors: count(value.errors), skipped: count(value.skipped),
  };
  const failed = BigInt(summary.failures) + BigInt(summary.errors);
  if (BigInt(summary.tests) !== failed + BigInt(summary.passed) + BigInt(summary.skipped) ||
      summary.hasFailures !== (failed > 0n) ||
      (summary.files === "0" && (summary.tests !== "0" || summary.duration !== "0"))) {
    throw new Error("Inconsistent totals");
  }
  return summary;
}

export const plugin: Plugin = {
  id: "external-failure-share", version: "1.0.0", apiMajor: 1,
  capabilities: [{
    type: "reporter", id: "failure-share", accepts: kind,
    render(result) {
      if (result.kind !== kind) throw new Error("Unsupported JUnit version");
      const data = decode(result.payload);
      const executed = BigInt(data.tests) - BigInt(data.skipped);
      const failed = BigInt(data.failures) + BigInt(data.errors);
      return executed === 0n ? "no executed tests" : `${failed}/${executed}`;
    },
  }],
};
