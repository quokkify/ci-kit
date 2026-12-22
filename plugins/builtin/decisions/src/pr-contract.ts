// The rules and messages of the PR contract. .github/workflows/pr-contract.yml is generated from this file:
// run scripts/render-workflow-steps.mjs after a change.
// check() and sections() must stay free of Node.js modules; only readJson() reads a file.
import { readFileSync } from "node:fs";
import { DecisionError, type DecisionCommand } from "./decision.js";
import { SPACE, length, repr, strip, words } from "./python-text.js";

export interface Diagnostic { readonly title: string; readonly message: string }
export interface Contract {
  readonly errors: readonly Diagnostic[];
  readonly warnings: readonly Diagnostic[];
  readonly notices: readonly Diagnostic[];
  readonly skipped: string | null;
}

type Fields = Readonly<Record<string, unknown>>;

const TYPES = ["feat", "fix", "perf", "revert", "refactor", "docs", "test", "ci", "chore", "build", "style", "deps"];
const WAIVERS = new Set(["release-notes: internal", "release-notes: title-only"]);
const HEADINGS: ReadonlyMap<string, string> = new Map([
  ["release note", "release note"], ["release notes", "release note"], ["highlight", "release note"],
  ["usage example", "usage example"], ["migration", "migration"], ["breaking change", "migration"],
  ["breaking changes", "migration"],
]);

// Python's \w and \b. JavaScript's own know only ASCII.
const WORD = "[\\p{L}\\p{N}_]";
const BOUNDARY = `(?:(?<=${WORD})(?!${WORD})|(?<!${WORD})(?=${WORD}))`;
// Python's ^ and $ under (?m). JavaScript's m flag also breaks lines at U+2028 and U+2029.
const LINE_START = "(?<=^|\\n)";
const LINE_END = "(?=\\n|$)";

const TITLE = new RegExp(
  `^(?<type>[a-z]+)\\((?<scope>(?!${SPACE})[^()]+)\\)(?<bang>!)?: (?<subject>(?!${SPACE})[^\\n]+)$`, "u");
const TECHNICAL = new RegExp([
  `${BOUNDARY}[\\p{L}\\p{N}_./\\-]+\\.(?:py|ya?ml|java|kt|js|ts|md|json|gradle|sh|toml)${BOUNDARY}`,
  `${WORD}\\(\\)`,
  `${BOUNDARY}[a-z]+_[a-z0-9_]+${BOUNDARY}`,
  `${BOUNDARY}[a-z]+[A-Z]${WORD}*${BOUNDARY}`,
].join("|"), "u");
const FENCE = new RegExp(`^${SPACE}*(\`{3,}|~{3,})`, "u");
const HEADING = /^##[ \t]+([^#][^\n]*)$/u;
const COMMENT = /<!--[\s\S]*?-->/g;
// Python's IGNORECASE also matches İ and ı to i; JavaScript's does not.
const DETAILS = /<\/?(?:deta[iİı]ls|summary)/iu;
const MARKDOWN_HEADING = new RegExp(`${LINE_START} {0,3}#{1,6}(?:[ \\t]|${LINE_END})`, "u");
const RULE = new RegExp(`${LINE_START} {0,3}(?:-{3,}|={3,})[ \\t]*${LINE_END}`, "u");
const LIST_ITEM = new RegExp(`${LINE_START}(?:(?!\\n)${SPACE})*(?:[-*+]|\\p{Nd}+\\.)${SPACE}`, "u");

function isFields(value: unknown): value is Fields {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function fields(value: unknown): Fields {
  return isFields(value) ? value : {};
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** The fence that is open after a line with this marker. */
function toggle(fence: string | null, marker: string): string | null {
  if (fence === null) return marker;
  return marker.startsWith(fence.charAt(0)) && marker.length >= fence.length ? null : fence;
}

/** The published level-2 sections, the same way the release-notes helper reads them. */
export function sections(body: string): ReadonlyMap<string, string> {
  const found = new Map<string, string>();
  const seen = new Set<string>();
  let current: string | undefined;
  let fence: string | null = null;
  const keep = (line: string) => {
    if (current !== undefined) found.set(current, `${found.get(current) ?? ""}${line}\n`);
  };
  for (const line of body.replace(/\r\n?/g, "\n").split("\n")) {
    const marker = FENCE.exec(line)?.[1];
    if (marker !== undefined || fence !== null) {
      if (marker !== undefined) fence = toggle(fence, marker);
      keep(line);
      continue;
    }
    const heading = HEADING.exec(line)?.[1];
    if (heading === undefined) {
      keep(line);
      continue;
    }
    // Enough of casefold() for the published names: the long s is the one letter that lower case misses.
    const name = strip(heading).toLowerCase().replaceAll("ſ", "s");
    current = seen.has(name) ? undefined : HEADINGS.get(name);
    seen.add(name);
    keep("");
  }
  return new Map([...found]
    .map(([key, value]) => [key, strip(value.replace(COMMENT, ""))] as const)
    .filter(([, value]) => value));
}

/** The lines of a section outside fenced and indented code. */
function prose(value: string): string {
  let fence: string | null = null;
  return value.split("\n").filter(line => {
    const marker = FENCE.exec(line)?.[1];
    if (marker !== undefined) {
      fence = toggle(fence, marker);
      return false;
    }
    return fence === null && !line.startsWith("    ") && !line.startsWith("\t");
  }).join("\n");
}

function unsafeMarkup(key: string, value: string): Diagnostic | undefined {
  const outside = prose(value);
  const problems: string[] = [];
  if (DETAILS.test(value)) problems.push("<details>/<summary> markup");
  if (outside.includes("<!--")) problems.push("an HTML comment without its closing -->");
  if (MARKDOWN_HEADING.test(outside) || RULE.test(outside)) problems.push("a heading or --- / === line");
  if (!problems.length) return undefined;
  return {
    title: "Unsafe markup",
    message: `\`## ${key.charAt(0).toUpperCase()}${key.slice(1)}\` contains ${problems.join(" and ")}. The release `
      + "notes escape it and it will look broken; use plain text, a **bold** lead-in or a fenced code block.",
  };
}

/** A missing or mistyped part of the event reads as empty. */
export function check(event: unknown): Contract {
  const pr = fields(fields(event).pull_request);
  const title = words(text(pr.title)).join(" ");
  const user = fields(pr.user);
  const login = text(user.login);
  const errors: Diagnostic[] = [];
  const warnings: Diagnostic[] = [];
  const notices: Diagnostic[] = [];
  // Exempt by author identity only: anyone can name a fork branch renovate/x,
  // but only GitHub Apps get the Bot type and a "[bot]" login.
  if (user.type === "Bot" || login.endsWith("[bot]")) {
    return { errors, warnings, notices, skipped: `bot pull request (${login})` };
  }

  const match = TITLE.exec(title)?.groups;
  if (!match || !TYPES.includes(match.type!)) {
    errors.push({
      title: "PR title",
      message: `The title ${repr(title)} is not \`type(scope): summary\`. Rename the PR to, for example:\n\n`
        + "fix(allure): fail component mode instead of publishing an empty report\n\n"
        + `type is one of: ${TYPES.join(", ")}. The scope is required; add \`!\` before the colon for a `
        + "breaking change. The title is the release-note headline: say what the user notices, "
        + "not which files changed. Editing the PR re-runs this check.",
    });
    return { errors, warnings, notices, skipped: null };
  }
  const kind = match.type!;
  const breaking = match.bang !== undefined;
  const found = sections(text(pr.body));
  const labels = Array.isArray(pr.labels) ? pr.labels : [];
  const waived = labels.some(label => isFields(label) && WAIVERS.has(text(label.name)));
  if ((kind === "feat" || kind === "perf" || breaking) && !found.has("release note") && !waived) {
    errors.push({
      title: "Release note missing",
      message: `${kind}${breaking ? "!" : ""} PRs are published in the release notes. Add to the PR body:\n\n`
        + "## Release note\n\n"
        + "<one paragraph, at most 300 characters, for users: what they can do now or what was broken, "
        + "plus the input, flag or step to use>\n\n"
        + "If the title already says everything, add the label \"release-notes: title-only\". If only "
        + "maintainers notice this change, use a maintainer type (chore, ci, refactor, ...) or add the "
        + "label \"release-notes: internal\". Editing the PR re-runs this check.",
    });
  } else if (kind === "fix" && !found.has("release note") && !waived) {
    notices.push({
      title: "Release note suggested",
      message: "This fix is published with its title only. To tell users what was broken and how it showed, "
        + "add a `## Release note` paragraph to the PR body.",
    });
  }
  if (breaking && !found.has("migration")) {
    errors.push({
      title: "Migration missing",
      message: "A `!` title marks a breaking change. Add to the PR body:\n\n"
        + "## Migration\n\n"
        + "1. <first step users must take when upgrading>\n"
        + "2. <next step>\n\n"
        + "If users need to do nothing, the change is not breaking: remove the `!` from the title.",
    });
  }
  if (length(title) > 72) {
    warnings.push({ title: "Long title", message: `The title has ${length(title)} characters; keep it at most 72.` });
  }
  if (TECHNICAL.test(match.subject!)) {
    warnings.push({
      title: "Technical title",
      message: "The title names a file, function or identifier. Describe what the user notices instead.",
    });
  }
  const note = found.get("release note");
  if (note !== undefined && (length(words(note).join(" ")) > 300 || note.includes("\n\n") || LIST_ITEM.test(note))) {
    warnings.push({
      title: "Long release note",
      message: "Keep `## Release note` to one paragraph of at most 300 characters, without lists; it is "
        + "printed on one line next to the title.",
    });
  }
  for (const [key, value] of found) {
    const warning = unsafeMarkup(key, value);
    if (warning) warnings.push(warning);
  }
  return { errors, warnings, notices, skipped: null };
}

/** Python treats null, false, 0, "", [] and {} as absent. */
function empty(value: unknown): boolean {
  return !value || (typeof value === "object" && Object.keys(value).length === 0);
}

export function readJson(path: string): unknown {
  // Strict UTF-8, and a byte order mark stays in the text so that JSON.parse refuses it.
  const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
  return JSON.parse(decoder.decode(readFileSync(path)));
}

function readEvent(path: string): unknown {
  const event = readJson(path);
  const pr = fields(fields(event).pull_request);
  if (typeof pr.title !== "string"
    || !(empty(pr.user) || isFields(pr.user))
    || !(empty(pr.labels) || Array.isArray(pr.labels))) {
    throw new Error("not a pull request event");
  }
  return event;
}

export const prContract: DecisionCommand = {
  name: "pr-contract",
  description: "Preview PR contract findings from a local event",
  options: [
    { flags: "--event <path>", description: "Pull request event file", required: true },
    { flags: "--enforce", description: "Fail on contract errors" },
  ],
  decide(options) {
    let event: unknown;
    try {
      event = readEvent(options.event as string);
    } catch {
      throw new DecisionError("ci-kit pr-contract: expected a readable pull request event", 2);
    }
    const { errors, warnings, notices, skipped } = check(event);
    if (skipped !== null) return { value: { verdict: "skip", skipped: "bot", findings: [] }, failed: false };
    const failed = options.enforce === true && errors.length > 0;
    const findings = ([[options.enforce ? "error" : "warning", errors], ["warning", warnings], ["notice", notices]] as const)
      .flatMap(([severity, items]) => items.map(({ title }) => ({ severity, title })));
    return { value: { verdict: failed ? "fail" : "pass", skipped: null, findings }, failed };
  },
};
