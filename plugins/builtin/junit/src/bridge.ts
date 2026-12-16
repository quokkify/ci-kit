import { execFile } from "node:child_process";
import { mkdtemp, open, realpath, rm } from "node:fs/promises";
import { isAbsolute, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { MAX_OUTPUT_BYTES, parseSummary, type JUnitSummary } from "./summary.js";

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
const collector = fileURLToPath(new URL(
  "../../../../actions/junit-step-summary/junit_step_summary.py", import.meta.url,
));
const inputNames = [
  "FAIL_ON_MISSING", "JUNIT_PATHS", "LEGACY_CWD", "LEGACY_VARIANT", "MAX_DEPTH",
  "MAX_FILES", "MAX_FILE_BYTES", "MAX_SCAN_ENTRIES", "MAX_TOTAL_BYTES",
  "TITLE", "WORKING_DIRECTORY",
];

export function junitEnvironment(source: JUnitInput["env"]): JUnitInput["env"] {
  return Object.fromEntries(inputNames.map(name => [name, source[name]]));
}

function outside(root: string, path: string): boolean {
  const part = relative(root, path);
  return part === ".." || part.startsWith(".." + sep);
}

function execute(python: string, cwd: string, env: Record<string, string>): Promise<void> {
  return new Promise((resolve, reject) => {
    execFile(python, ["-I", "-B", "-X", "utf8", collector], {
      cwd, env, timeout: 60_000, killSignal: "SIGKILL", maxBuffer: 64 * 1024,
      encoding: "utf8",
    }, (error, _stdout, stderr) => {
      if (!error) return resolve();
      // Forward only the collector's single, already escaped diagnostic.
      if (error.code === 2 && /^junit-step-summary: [^\r\n]+\n$/.test(stderr)) {
        return reject(new CollectorError(2, stderr.slice(0, -1)));
      }
      reject(new CollectorError(1, "Could not run the JUnit collector"));
    });
  });
}

async function collect(input: JUnitInput): Promise<JUnitSummary> {
  if (!input.workspace) throw new CollectorError(2, "junit-step-summary: GITHUB_WORKSPACE is required");
  const workspace = await realpath(input.workspace).catch((error: NodeJS.ErrnoException) => {
    if (error.code === "ENOENT") {
      throw new CollectorError(2, "junit-step-summary: No such file or directory");
    }
    throw new CollectorError(2, "junit-step-summary: Invalid workspace");
  });
  const temporary = await realpath("/tmp");
  // Use the host's setup-python installation or the system interpreter. Never
  // search PATH or resolve executables relative to the scanned checkout.
  const installation = process.env["pythonLocation"] ?? "/usr";
  if (!isAbsolute(installation)) throw new Error("Invalid Python installation");
  const python = await realpath(join(installation, "bin", "python3"));
  if (!outside(workspace, temporary) || !outside(workspace, python)) {
    throw new CollectorError(1, "JUnit collection requires isolated temporary storage and Python");
  }
  const directory = await mkdtemp(join(temporary, "ci-kit-junit-"));
  try {
    const output = join(directory, "outputs");
    const env: Record<string, string> = { GITHUB_WORKSPACE: workspace, GITHUB_OUTPUT: output };
    for (const name of inputNames) {
      const value = input.env[name];
      if (value !== undefined) env[name] = value;
    }
    const file = await open(output, "wx+", 0o600);
    try {
      await execute(python, directory, env);
      const size = (await file.stat()).size;
      if (size > MAX_OUTPUT_BYTES) throw new Error("JUnit collector output exceeds limit");
      const data = Buffer.alloc(size);
      const { bytesRead } = await file.read(data, 0, size, 0);
      if (bytesRead !== size) throw new Error("Incomplete JUnit collector output");
      return parseSummary(data.toString("utf8"), env["TITLE"] ?? "Test results");
    } finally {
      await file.close();
    }
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

export async function collectViaPython(input: JUnitInput): Promise<JUnitSummary> {
  try {
    return await collect(input);
  } catch (error) {
    if (error instanceof CollectorError) throw error;
    throw new CollectorError(1, "Unable to collect a valid JUnit summary");
  }
}
