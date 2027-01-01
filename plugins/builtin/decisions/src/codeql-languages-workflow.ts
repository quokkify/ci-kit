// The script that selects the CodeQL languages in the plan job of .github/workflows/codeql-analysis.yml.
import { appendFileSync } from "node:fs";
import { checkoutSelection, parseOverride } from "./codeql-languages.js";
import { compactJson } from "./decision.js";

// Only these events have a base commit. For any other event BASE_SHA is not read.
const PULL_REQUEST_EVENTS = ["pull_request", "pull_request_target"];

function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set`);
  return value;
}

function select(): readonly string[] {
  const override = parseOverride(setting("OVERRIDE"));
  if (override.length) return override;
  // A pull request could drop a language by deleting its module, so without a readable base there is no selection.
  const base = PULL_REQUEST_EVENTS.includes(setting("EVENT_NAME")) ? (process.env.BASE_SHA ?? "") : undefined;
  const { languages, baseOnly } = checkoutSelection(setting("GITHUB_WORKSPACE"), base);
  for (const language of baseOnly) {
    process.stdout.write(languages.includes(language)
      ? `::notice title=CodeQL languages::${language} is analyzed because the pull request base commit declares its module.\n`
      : `::notice title=CodeQL languages::${language} is not analyzed: the base commit declares its module, but the pull request leaves no ${language} source files.\n`);
  }
  return languages;
}

try {
  appendFileSync(setting("GITHUB_OUTPUT"), `languages=${compactJson(select())}\n`);
} catch {
  // Never the error: it can quote file names of the pull request, which can hold workflow commands.
  process.stdout.write("::error title=CodeQL languages::Cannot select the languages. Check the override, the checkout "
    + "and the base commit of the pull request.\n");
  process.exitCode = 1;
}
