import { accessSync, constants, openSync, realpathSync, statSync, type BigIntStats } from "node:fs";
import { getSystemErrorMessage } from "node:util";
import { decodeName, filename } from "./text.js";

function quote(name: string) {
  const delimiter = name.includes("'") && !name.includes('"') ? '"' : "'";
  let result = delimiter;
  for (const c of name) {
    if (c === delimiter || c === "\\") result += "\\" + c;
    else if (c === "\n") result += "\\n";
    else if (c === "\r") result += "\\r";
    else if (c === "\t") result += "\\t";
    else if (c !== " " && /[\p{C}\p{Z}]/u.test(c)) {
      const n = c.codePointAt(0)!;
      const width = n <= 0xff ? 2 : n <= 0xffff ? 4 : 8;
      result += (width === 2 ? "\\x" : width === 4 ? "\\u" : "\\U") + n.toString(16).padStart(width, "0");
    } else result += c;
  }
  return result + delimiter;
}

export function diagnostic(error: unknown): string {
  if (!(error instanceof Error)) return "Cannot safely access JUnit reports";
  const { errno, path } = error as NodeJS.ErrnoException;
  if (typeof errno !== "number" || errno >= 0) return error.message;
  const reason = getSystemErrorMessage(errno);
  const name = path;
  return "[Errno " + -errno + "] " + reason[0].toUpperCase() + reason.slice(1) +
    (name ? ": " + quote(name) : "");
}

// Node formats Buffer paths lossily on syscall errors. Keep the original
// surrogateescaped spelling for Python-style OSError diagnostics.
export function openName(name: string, flags: number) {
  try {
    return openSync(filename(name), flags);
  } catch (error) {
    if (error instanceof Error) Object.assign(error, { path: name });
    throw error;
  }
}

export function verify(expected: BigIntStats) {
  const actual = statSync(".", { bigint: true });
  if (actual.dev !== expected.dev || actual.ino !== expected.ino) {
    throw new Error("Directory changed during JUnit collection");
  }
}

function saveCwd() {
  // stat needs no read permission on the directory. A deleted cwd has no
  // pathname to restore and process.cwd() can still hold a stale cached name.
  try {
    const path = process.cwd();
    accessSync(path, constants.X_OK);
    const before = statSync(".", { bigint: true });
    const target = statSync(path, { bigint: true });
    if (before.dev === target.dev && before.ino === target.ino) return { path, before };
  } catch (error) {
    if (!["ENOENT", "EACCES", "EPERM"].includes((error as NodeJS.ErrnoException).code ?? "")) throw error;
  }
  return undefined;
}

export function inWorkspace(root: string, visit: (resolved: string) => void) {
  const resolved = decodeName(realpathSync.native(root, { encoding: "buffer" }));
  const original = saveCwd();
  let completed = false;
  try {
    visit(resolved);
    completed = true;
  } finally {
    try {
      process.chdir(original?.path ?? "/");
      if (original) verify(original.before);
    } catch (restoreError) {
      // Do not leak a report directory to the caller or mask a walk failure.
      try {
        process.chdir("/");
      } finally {
        if (completed) throw restoreError;
      }
    }
  }
}
