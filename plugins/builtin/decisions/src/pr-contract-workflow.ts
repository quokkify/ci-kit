// The script of .github/workflows/pr-contract.yml. scripts/render-workflow-steps.mjs bundles it into one
// CommonJS file, which runs on the runner's Node.js without packages: render again after a change.
import { appendFileSync } from "node:fs";
import { check, readJson } from "./pr-contract.js";

const GUIDE = "https://github.com/quokkify/ci-kit/blob/main/CONTRIBUTING.md#pull-request-titles-and-release-notes";

function escape(value: string): string {
  return value.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");
}

function main(): number {
  const enforce = process.env.ENFORCE === "true";
  const { errors, warnings, notices, skipped } = check(readJson(process.env.GITHUB_EVENT_PATH!));
  const summary = ["## PR contract", ""];
  if (skipped !== null) {
    process.stdout.write(`::notice title=PR contract::Skipped: ${escape(skipped)}\n`);
    summary.push(`Skipped: ${skipped}.`);
  }
  const level = enforce ? "error" : "warning";
  for (const [kind, items] of [[level, errors], ["warning", warnings], ["notice", notices]] as const) {
    for (const { title, message } of items) {
      process.stdout.write(`::${kind} title=${escape(title)}::${escape(message)}\n`);
      summary.push(`### ${title}`, "", message, "");
    }
  }
  if (!errors.length && !warnings.length && !notices.length && skipped === null) {
    summary.push("The title and release-note sections follow the contract.");
  }
  if (errors.length && !enforce) {
    summary.push(`Warn mode: these become failures when \`enforce: true\`. Guide: ${GUIDE}`);
  }
  const path = process.env.GITHUB_STEP_SUMMARY;
  if (path) appendFileSync(path, `${summary.join("\n")}\n`);
  return errors.length && enforce ? 1 : 0;
}

try {
  process.exitCode = main();
} catch (error) {
  // Never the message: it can quote the event, which can hold workflow commands.
  const { name, code } = error as NodeJS.ErrnoException;
  process.stderr.write(`PR contract: cannot check the event (${code ? `${name} ${code}` : name})\n`);
  process.exitCode = 1;
}
