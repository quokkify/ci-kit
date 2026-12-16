import {
  closeSync, constants, fstatSync, opendirSync, readSync, type BigIntStats,
} from "node:fs";
import { isMainThread } from "node:worker_threads";
import { inWorkspace, openName, verify } from "./filesystem.js";
import { compareNames, decodeName } from "./text.js";
import type { plan } from "./patterns.js";

const { O_RDONLY, O_NOFOLLOW, O_DIRECTORY, O_NONBLOCK } = constants;
type Limits = { files: number, entries: number, depth: number, bytes: number, total: number };

// Keep each directory pinned until the return to its parent is verified.
// On any failure unwind directly to the original cwd without further reads.
function enter(name: string, parent: BigIntStats | undefined, optional: boolean,
               visit: (here: BigIntStats) => void) {
  let fd: number;
  try {
    fd = openName(name, O_RDONLY | O_DIRECTORY | (parent ? O_NOFOLLOW : 0));
  } catch (error) {
    // Only missing literal scan prefixes are optional, never discovered entries.
    const code = (error as NodeJS.ErrnoException).code;
    if (optional && code === "ENOENT") return;
    throw error;
  }
  try {
    const here = fstatSync(fd, { bigint: true });
    // Node chdir only accepts strings. On Linux the pinned fd lets us
    // enter undecodable names without passing a lossy pathname to chdir.
    if (!/[\udc80-\udcff]/u.test(name)) process.chdir(name);
    else if (process.platform === "linux") process.chdir("/proc/self/fd/" + fd);
    else throw new Error("Cannot enter a non-UTF-8 directory on this platform");
    verify(here);
    visit(here);
    if (parent) {
      process.chdir("..");
      verify(parent);
    }
  } finally {
    closeSync(fd);
  }
}

function descend(parent: BigIntStats, path: string[], optional: boolean,
                 visit: (here: BigIntStats) => void, index = 0): void {
  if (index === path.length) return visit(parent);
  enter(path[index], parent, optional, child => descend(child, path, optional, visit, index + 1));
}

function read(path: string[], limit: number): Buffer {
  const source = path.join("/");
  const fd = openName(path.at(-1)!, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  try {
    const metadata = fstatSync(fd, { bigint: true });
    if (!metadata.isFile()) throw new Error(source + ": matched path is no longer a regular file");
    if (metadata.size > limit) {
      throw new Error(source + ": file size " + metadata.size + " exceeds max-file-bytes=" + limit);
    }
    const chunks: Buffer[] = [];
    let length = 0;
    while (length <= limit) {
      const chunk = Buffer.allocUnsafe(Math.min(65536, limit + 1 - length));
      const size = readSync(fd, chunk);
      if (!size) return Buffer.concat(chunks, length);
      chunks.push(chunk.subarray(0, size));
      length += size;
    }
    throw new Error(source + ": content exceeds max-file-bytes=" + limit);
  } finally {
    closeSync(fd);
  }
}

export function walk(root: string, workdir: string[], patterns: ReturnType<typeof plan>, limits: Limits,
                     consume: (data: Buffer, source: string) => void): number {
  if (!isMainThread || !O_DIRECTORY || !O_NOFOLLOW || !O_NONBLOCK) {
    throw new Error("JUnit collection requires a POSIX main thread");
  }
  const found = new Map<string, string[]>();
  let scanned = 0;
  function scan(here: BigIntStats, path: string[], depth: number) {
    // @types/node 24 omits the supported buffer encoding from OpenDirOptions.
    const directory = opendirSync(".", { encoding: "buffer" as BufferEncoding, bufferSize: 1 });
    try {
      for (let entry; (entry = directory.readSync()) !== null;) {
        if (++scanned > limits.entries) {
          throw new Error("scanned more than max-scan-entries=" + limits.entries + " filesystem entries");
        }
        if (entry.isSymbolicLink()) continue;
        const name = decodeName(entry.name as unknown as Buffer);
        const next = [...path, name];
        if (entry.isDirectory() && next.length < depth) {
          if (next.length > limits.depth) throw new Error("directory depth exceeds max-depth=" + limits.depth);
          enter(name, here, false, child => scan(child, next, depth));
        } else if (entry.isFile() && patterns.matches(next)) {
          found.set(next.join("/"), next);
          if (found.size > limits.files) throw new Error("matched more than max-files=" + limits.files + " unique files");
        }
      }
    } finally {
      directory.closeSync();
    }
  }

  // This whole section must remain synchronous. Relative paths refer to the
  // kernel cwd, never to a cached absolute pathname from process.cwd().
  inWorkspace(root, resolved => {
    enter(resolved, undefined, false, workspace => descend(workspace, workdir, false, base => {
      for (const { root: prefix, depth } of patterns.roots) {
        if (prefix.length > limits.depth) {
          throw new Error("junit-paths static prefix exceeds max-depth=" + limits.depth);
        }
        descend(base, prefix, true, here => scan(here, prefix, depth));
      }
      let total = 0;
      const sources = [...found.keys()].sort(compareNames);
      for (const source of sources) {
        const path = found.get(source)!;
        descend(base, path.slice(0, -1), false, () => {
          const data = read(path, limits.bytes);
          total += data.length;
          if (total > limits.total) throw new Error("matched content exceeds max-total-bytes=" + limits.total);
          consume(data, source);
        });
      }
    }));
  });
  return found.size;
}
