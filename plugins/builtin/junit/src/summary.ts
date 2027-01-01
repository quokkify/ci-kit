export type JUnitSummary = Readonly<{
  title: string;
  files: string;
  tests: string;
  passed: string;
  failures: string;
  errors: string;
  skipped: string;
  duration: string;
  hasFailures: boolean;
}>;

export const MAX_OUTPUT_BYTES = 4096;

function invalid(): never {
  throw new Error("Invalid JUnit collector output");
}

export function parseSummary(raw: string, title: string): JUnitSummary {
  if (Buffer.byteLength(raw) > MAX_OUTPUT_BYTES || !raw.endsWith("\n")) invalid();
  const lines = raw.slice(0, -1).split("\n");
  if (lines.length !== 8) invalid();
  const fields = new Map<string, string>();
  for (const line of lines) {
    const separator = line.indexOf("=");
    const key = line.slice(0, separator);
    if (separator <= 0 || fields.has(key)) invalid();
    fields.set(key, line.slice(separator + 1));
  }

  function count(key: string): string {
    const value = fields.get(key);
    if (value === undefined || !/^(0|[1-9][0-9]*)$/.test(value)) invalid();
    return value;
  }

  const files = count("files");
  const tests = count("tests");
  const passed = count("passed");
  const failures = count("failures");
  const errors = count("errors");
  const skipped = count("skipped");
  const duration = fields.get("duration");
  const hasFailures = failures !== "0" || errors !== "0";
  if (
    duration === undefined || !/^(0|[1-9][0-9]*)(\.[0-9]{1,18})?$/.test(duration) ||
    fields.get("has-failures") !== String(hasFailures) ||
    BigInt(tests) !== BigInt(passed) + BigInt(failures) + BigInt(errors) + BigInt(skipped) ||
    BigInt(files) > 10000n || (files === "0" && (tests !== "0" || duration !== "0"))
  ) invalid();

  return { title, files, tests, passed, failures, errors, skipped, duration, hasFailures };
}
