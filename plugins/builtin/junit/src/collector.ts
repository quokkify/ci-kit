import { CodecError } from "./xml-encoding.js";
import { diagnostic } from "./filesystem.js";
import { parts, plan } from "./patterns.js";
import type { JUnitSummary } from "./summary.js";
import { walk } from "./walk.js";
import { parseJUnit, Stats } from "./xml.js";

export type JUnitInput = Readonly<{
  workspace: string;
  env: Readonly<Record<string, string | undefined>>;
}>;

export class CollectorError extends Error {
  constructor(readonly code: 1 | 2, message: string) {
    super(message);
  }
}

export const MISSING_WARNING = "::warning::No regular JUnit XML files matched junit-paths";
const inputNames = [
  "FAIL_ON_MISSING", "JUNIT_PATHS", "LEGACY_CWD", "LEGACY_VARIANT", "MAX_DEPTH",
  "MAX_FILES", "MAX_FILE_BYTES", "MAX_SCAN_ENTRIES", "MAX_TOTAL_BYTES",
  "TITLE", "WORKING_DIRECTORY",
];

export function junitEnvironment(source: JUnitInput["env"]): JUnitInput["env"] {
  return Object.fromEntries(inputNames.map(name => [name, source[name]]));
}

const variants = new Map([
  ["frontend-single", "test-results/junit.xml"],
  ["backend-pytest", "test-results/*.xml"],
  ["e2e-playwright", "test-results/e2e-junit.xml"],
]);

function contract(env: JUnitInput["env"]) {
  const defaults = "test-results/**/*.xml";
  let { WORKING_DIRECTORY: directory = ".", JUNIT_PATHS: paths = defaults } = env;
  const { LEGACY_CWD: cwd, LEGACY_VARIANT: variant } = env;
  if (cwd || variant) {
    if (!cwd || !variant) throw new Error("deprecated cwd and variant inputs must be supplied together");
    if (directory !== "." || paths !== defaults) {
      throw new Error("deprecated cwd/variant inputs cannot be combined with working-directory/junit-paths");
    }
    const pattern = variants.get(variant);
    if (!pattern) throw new Error("unsupported deprecated variant: " + variant);
    directory = cwd;
    paths = pattern;
  }
  return { workdir: parts(directory, "working-directory"), patterns: plan(paths) };
}

function collect({ workspace, env }: JUnitInput): JUnitSummary {
  if (!workspace) throw new Error("GITHUB_WORKSPACE is required");
  const missing = env.FAIL_ON_MISSING ?? "false";
  if (missing !== "true" && missing !== "false") throw new Error("fail-on-missing must be 'true' or 'false'");
  const title = env.TITLE ?? "Test results";
  if (!title || [...title].length > 200 || /[\x00-\x1f]/.test(title)) {
    throw new Error("title must be a non-empty single line of at most 200 characters");
  }
  function limit(name: string, fallback: number, max: number) {
    const raw = env[name] ?? String(fallback);
    if (!/^\d+$/.test(raw) || raw.length > String(max).length || Number(raw) < 1 || Number(raw) > max) {
      throw new Error(name.toLowerCase().replaceAll("_", "-") + " must be an integer from 1 through " + max);
    }
    return Number(raw);
  }
  const limits = {
    files: limit("MAX_FILES", 200, 10000),
    bytes: limit("MAX_FILE_BYTES", 10485760, 104857600),
    total: limit("MAX_TOTAL_BYTES", 52428800, 1073741824),
    entries: limit("MAX_SCAN_ENTRIES", 100000, 1000000),
    depth: limit("MAX_DEPTH", 64, 256),
  };
  const { workdir, patterns } = contract(env);
  const total = new Stats();
  const files = walk(workspace.replace(/\/+$/, "") || "/", workdir, patterns, limits,
    (data, source) => total.add(parseJUnit(data, source)));
  if (!files && missing === "true") throw new Error("no regular JUnit XML files matched junit-paths");
  return {
    title, files: String(files), tests: String(total.tests), passed: String(total.passed),
    failures: String(total.failures), errors: String(total.errors), skipped: String(total.skipped),
    duration: total.duration.toFixed(), hasFailures: !!(total.failures || total.errors),
  };
}

export async function collectJUnit(input: JUnitInput): Promise<JUnitSummary> {
  try {
    return collect(input);
  } catch (error) {
    if (error instanceof CodecError) throw new CollectorError(1, error.message);
    const message = diagnostic(error).replace(/[\udc80-\udcff]/gu, c => "\\u" + c.charCodeAt(0).toString(16));
    const escaped = message.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");
    throw new CollectorError(2, "junit-step-summary: " + escaped);
  }
}
