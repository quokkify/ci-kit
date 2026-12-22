import { execFileSync } from "node:child_process";
import { readdirSync, statSync } from "node:fs";
import { DecisionError, type DecisionCommand, type Options } from "./decision.js";

// The order of the ci-kit plan output.
const LANGUAGES = [["python", "python"], ["node", "javascript-typescript"], ["java", "java-kotlin"]] as const;
type Language = (typeof LANGUAGES)[number][1];

// CodeQL fails a language without source, so a language that only the base commit declares is skipped when
// the checkout has none of the files CodeQL would read for it. When in doubt it is analyzed. The file types
// are those of tools/ci_kit/codeql.py, which names their sources in CodeQL.
const SOURCE_SUFFIXES: Record<Language, readonly string[]> = {
  "python": [".py", ".pyw", ".pyi"],
  "javascript-typescript": [
    ".js", ".jsx", ".mjs", ".cjs", ".es6", ".es", ".xsjs", ".xsjslib",
    ".ts", ".tsx", ".mts", ".cts",
    ".htm", ".html", ".xhtm", ".xhtml", ".vue", ".hbs", ".ejs", ".njk", ".erb", ".jsp", ".dot",
  ],
  "java-kotlin": [".java"],
};
// Extension-less scripts: the JavaScript extractor reads those with these shebangs.
const SHEBANGS: Partial<Record<Language, RegExp>> = {
  "python": /\bpython[0-9.]*\b/,
  "javascript-typescript": /\b(node(js)?|bun|tsx)\b/,
};

interface Entry {
  readonly mode: string;
  readonly oid: string;
  readonly name: string;
}

function git(repo: string, args: readonly string[], input?: string): Buffer {
  // Node re-encodes the environment for git: a byte that is not UTF-8 has become U+FFFD,
  // and git takes the GIT_INDEX_FILE that results for an empty index.
  if (Object.entries(process.env).some(([name, value]) => name.startsWith("GIT_") && value?.includes("\ufffd"))) {
    throw new Error("A GIT_ environment variable is not UTF-8");
  }
  return execFileSync("git", ["-C", repo, ...args], { input, maxBuffer: Infinity, stdio: "pipe" });
}

/** The NUL-terminated records of git. */
function records(output: Buffer): string[] {
  return output.toString().split("\0").filter(Boolean);
}

function listing(directory: string): Set<string> {
  try {
    return new Set(readdirSync(directory));
  } catch {
    // As Python's glob, which finds nothing in a directory it cannot read.
    return new Set();
  }
}

function headLanguages(repo: string): Language[] {
  // Not path.join: it collapses ".." lexically and would follow another directory than Python behind a symlink.
  const answers = listing(repo);
  const declarations = listing(`${repo}/.ci/modules`);
  return LANGUAGES
    .filter(([module]) => answers.has(`.copier-answers.${module}.yml`) || declarations.has(`${module}.yml`))
    .map(([, language]) => language);
}

function baseLanguages(repo: string, sha: string): Language[] {
  if (!/^([0-9a-f]{40}|[0-9a-f]{64})$/.test(sha)) throw new Error("Expected a full base commit SHA");
  git(repo, ["cat-file", "-e", `${sha}^{commit}`]);
  const blobs = new Set<string>();
  // Mirror the workflow's two non-recursive listings. Only blob names matter.
  for (const location of [".", ".ci/modules/"]) {
    for (const record of records(git(repo, ["ls-tree", "-z", sha, "--", location]))) {
      const tab = record.indexOf("\t");
      if (record.slice(0, tab).split(" ")[1] === "blob") blobs.add(record.slice(tab + 1));
    }
  }
  return LANGUAGES
    .filter(([module]) => blobs.has(`.copier-answers.${module}.yml`) || blobs.has(`.ci/modules/${module}.yml`))
    .map(([, language]) => language);
}

function indexEntries(repo: string): Entry[] {
  return records(git(repo, ["ls-files", "-s", "-z"])).map(record => {
    const tab = record.indexOf("\t");
    const [mode, oid] = record.slice(0, tab).split(" ") as [string, string];
    return { mode, oid, name: record.slice(tab + 1) };
  });
}

function extensionless({ name }: Entry): boolean {
  // As Python's splitext: leading dots start no extension, unlike Node's extname for "..job".
  return !name.slice(name.lastIndexOf("/") + 1).replace(/^\.+/, "").includes(".");
}

/** The shebang line of each extension-less regular file that has one, read from the git index. */
function shebangLines(repo: string, entries: readonly Entry[]): string[] {
  const scripts = entries.filter(entry => (entry.mode === "100644" || entry.mode === "100755") && extensionless(entry));
  if (!scripts.length) return [];
  const data = git(repo, ["cat-file", "--batch"], scripts.map(({ oid }) => `${oid}\n`).join(""));
  const lines: string[] = [];
  let position = 0;
  while (position < data.length) {
    const headerEnd = data.indexOf("\n", position);
    const size = Number(data.toString("latin1", position, headerEnd).split(" ")[2]);
    if (!Number.isInteger(size)) throw new Error("Missing object");
    const content = data.subarray(headerEnd + 1, headerEnd + 1 + size);
    if (content.toString("latin1", 0, 2) === "#!") {
      const end = content.indexOf("\n");
      lines.push(content.toString("latin1", 0, end < 0 ? content.length : end));
    }
    position = headerEnd + 1 + size + 1;
  }
  return lines;
}

function withSource(repo: string, candidates: readonly Language[]): Language[] {
  if (!candidates.length) return [];
  const entries = indexEntries(repo);
  const lines = shebangLines(repo, entries);
  const names = entries.map(({ name }) => name.toLowerCase());
  return candidates.filter(language =>
    names.some(name => SOURCE_SUFFIXES[language].some(suffix => name.endsWith(suffix)))
    || lines.some(line => SHEBANGS[language]?.test(line)));
}

function select(options: Options): string[] {
  const override: unknown = JSON.parse(options.override as string);
  if (!Array.isArray(override) || !override.every(item => typeof item === "string")) throw new Error("Invalid override");
  if (override.length) return override;
  const repo = (options.repo as string | undefined) || ".";
  if (!statSync(repo).isDirectory()) throw new Error("Missing checkout");
  const head = headLanguages(repo);
  const base = options.base === undefined ? [] : baseLanguages(repo, options.base as string);
  return ["actions", ...head, ...withSource(repo, base.filter(language => !head.includes(language)))];
}

export const codeqlLanguages: DecisionCommand = {
  name: "codeql-languages",
  description: "Print the CodeQL language array for a checkout",
  options: [
    { flags: "--repo <path>", description: "Repository directory", default: "." },
    { flags: "--base <sha>", description: "Full pull request base SHA available locally" },
    { flags: "--override <json>", description: "Explicit JSON array for local replay", default: "[]" },
  ],
  decide(options) {
    try {
      return { value: select(options) };
    } catch (cause) {
      const failure = new DecisionError("ci-kit codeql-languages: check the override, checkout and local base commit", 2);
      failure.cause = cause;
      throw failure;
    }
  },
};
