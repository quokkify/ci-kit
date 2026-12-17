// Probe walkers for the Node directory-walk research. These are not a collector port.
// Each walker reads every regular *.xml below rootAbs into `out` (relative path -> text).
// No walker calls process.cwd(): a removed working directory makes it throw ENOENT.
import fs from "node:fs";
import path from "node:path";

const { O_RDONLY, O_DIRECTORY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
const DIR_FLAGS = O_RDONLY | O_DIRECTORY | O_NOFOLLOW;
const FILE_FLAGS = O_RDONLY | O_NOFOLLOW | O_NONBLOCK;
const FOLLOWING_FILE_FLAGS = O_RDONLY | O_NONBLOCK;
const MAX_BYTES = 1 << 20;
const MAX_DEPTH = 64;
const chunk = Buffer.allocUnsafe(1 << 16);

export class Abort extends Error {
  constructor(reason) {
    super(reason);
    this.reason = reason;
  }
}

const idOfFd = (fd) => {
  const s = fs.fstatSync(fd, { bigint: true });
  return `${s.dev}:${s.ino}`;
};
const idOfCwd = () => {
  const s = fs.statSync(".", { bigint: true });
  return `${s.dev}:${s.ino}`;
};
const idOfLink = (p) => {
  const s = fs.lstatSync(p, { bigint: true });
  return s.isDirectory() ? `${s.dev}:${s.ino}` : "not-dir";
};
const byName = (a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
const isReport = (entry) => entry.isFile() && entry.name.endsWith(".xml");

function openOrAbort(target, flags, what) {
  try {
    return fs.openSync(target, flags);
  } catch (error) {
    throw new Abort(`${what}:${error.code}`);
  }
}

function readBounded(fd) {
  const stat = fs.fstatSync(fd);
  if (!stat.isFile()) throw new Abort("not-regular");
  if (stat.size > MAX_BYTES) throw new Abort("too-big");
  const parts = [];
  let total = 0;
  for (;;) {
    const n = fs.readSync(fd, chunk, 0, Math.min(chunk.length, MAX_BYTES + 1 - total), null);
    if (n === 0) break;
    parts.push(Buffer.from(chunk.subarray(0, n)));
    total += n;
    if (total > MAX_BYTES) throw new Abort("too-big");
  }
  return Buffer.concat(parts).toString("utf8");
}

function readInto(out, key, fd) {
  try {
    out.set(key, readBounded(fd));
  } finally {
    fs.closeSync(fd);
  }
}

// Candidate: descend with O_NOFOLLOW open -> chdir(name) -> stat(".") must equal fstat(fd);
// ascend with chdir("..") -> stat(".") must equal the held parent. Controls drop one check.
function walkChdir(rootAbs, { home, verify, fileFlags, hook, out }) {
  const stack = [];
  try {
    const rootFd = openOrAbort(rootAbs, DIR_FLAGS, "open-root");
    stack.push({ fd: rootFd, id: idOfFd(rootFd) });
    process.chdir(rootAbs);
    if (verify && idOfCwd() !== stack[0].id) throw new Abort("root-mismatch");
    const visit = (rel) => {
      hook("before-list", null, rel);
      const entries = fs.readdirSync(".", { withFileTypes: true }).sort(byName);
      for (const entry of entries) {
        if (entry.isSymbolicLink()) continue;
        if (entry.isDirectory()) {
          if (rel.length + 1 > MAX_DEPTH) throw new Abort("depth");
          hook("before-open-dir", entry.name, rel);
          const fd = openOrAbort(entry.name, DIR_FLAGS, "open-dir");
          const want = idOfFd(fd);
          stack.push({ fd, id: want });
          hook("between-open-and-chdir", entry.name, rel);
          process.chdir(entry.name);
          hook("between-chdir-and-verify", entry.name, rel);
          if (verify && idOfCwd() !== want) throw new Abort("descend-mismatch");
          hook("after-verify", entry.name, rel);
          visit([...rel, entry.name]);
          hook("before-ascend", entry.name, rel);
          process.chdir("..");
          hook("between-ascend-and-verify", entry.name, rel);
          fs.closeSync(stack.pop().fd);
          if (verify && idOfCwd() !== stack[stack.length - 1].id) throw new Abort("ascend-mismatch");
          continue;
        }
        if (!isReport(entry)) continue;
        hook("before-open-file", entry.name, rel);
        readInto(out, [...rel, entry.name].join("/"), openOrAbort(entry.name, fileFlags, "open-file"));
      }
    };
    visit([]);
  } finally {
    for (const { fd } of stack) {
      try {
        fs.closeSync(fd);
      } catch {
        // Already closed after a successful ascent.
      }
    }
    process.chdir(home);
  }
}

// Linux candidate: every open resolves through the held directory's /proc/self/fd magic link.
function walkProc(rootAbs, { hook, out }) {
  const held = [];
  try {
    const rootFd = openOrAbort(rootAbs, DIR_FLAGS, "open-root");
    held.push(rootFd);
    const visit = (dirFd, rel) => {
      hook("before-list", null, rel);
      const entries = fs.readdirSync(`/proc/self/fd/${dirFd}`, { withFileTypes: true }).sort(byName);
      for (const entry of entries) {
        if (entry.isSymbolicLink()) continue;
        const child = `/proc/self/fd/${dirFd}/${entry.name}`;
        if (entry.isDirectory()) {
          if (rel.length + 1 > MAX_DEPTH) throw new Abort("depth");
          hook("before-open-dir", entry.name, rel);
          const fd = openOrAbort(child, DIR_FLAGS, "open-dir");
          held.push(fd);
          hook("after-verify", entry.name, rel);
          visit(fd, [...rel, entry.name]);
          hook("before-ascend", entry.name, rel);
          fs.closeSync(held.pop());
          continue;
        }
        if (!isReport(entry)) continue;
        hook("before-open-file", entry.name, rel);
        readInto(out, [...rel, entry.name].join("/"), openOrAbort(child, FILE_FLAGS, "open-file"));
      }
    };
    visit(rootFd, []);
  } finally {
    for (const fd of held) {
      try {
        fs.closeSync(fd);
      } catch {
        // Already closed after a successful ascent.
      }
    }
  }
}

// Controls: absolute path strings. path-check adds lstat ancestor checks before and after each open.
function walkPath(rootAbs, { check, hook, out }) {
  const chain = [{ abs: rootAbs, id: idOfLink(rootAbs) }];
  const verifyChain = (what) => {
    for (const link of chain) if (idOfLink(link.abs) !== link.id) throw new Abort(`${what}-chain-mismatch`);
  };
  const visit = (abs, rel) => {
    hook("before-list", null, rel);
    const entries = fs.readdirSync(abs, { withFileTypes: true }).sort(byName);
    for (const entry of entries) {
      if (entry.isSymbolicLink()) continue;
      const child = path.join(abs, entry.name);
      if (entry.isDirectory()) {
        if (rel.length + 1 > MAX_DEPTH) throw new Abort("depth");
        hook("before-open-dir", entry.name, rel);
        if (check) {
          const id = idOfLink(child);
          if (id === "not-dir") throw new Abort("dir-became-non-dir");
          chain.push({ abs: child, id });
        }
        visit(child, [...rel, entry.name]);
        if (check) chain.pop();
        hook("before-ascend", entry.name, rel);
        continue;
      }
      if (!isReport(entry)) continue;
      hook("before-open-file", entry.name, rel);
      if (check) verifyChain("pre");
      hook("between-precheck-and-open", entry.name, rel);
      const fd = openOrAbort(child, FILE_FLAGS, "open-file");
      try {
        hook("between-open-and-check", entry.name, rel);
        if (check) verifyChain("post");
        out.set([...rel, entry.name].join("/"), readBounded(fd));
      } finally {
        fs.closeSync(fd);
      }
    }
  };
  visit(rootAbs, []);
}

export const CANDIDATES = ["chdir", "proc"];
export const MODES = ["chdir", "proc", "chdir-noverify", "chdir-follow", "naive", "path-check"];

export function walk(mode, rootAbs, { home, hook = () => {}, out = new Map() }) {
  const base = { home, hook, out };
  switch (mode) {
    case "chdir":
      walkChdir(rootAbs, { ...base, verify: true, fileFlags: FILE_FLAGS });
      break;
    case "chdir-noverify":
      walkChdir(rootAbs, { ...base, verify: false, fileFlags: FILE_FLAGS });
      break;
    case "chdir-follow":
      walkChdir(rootAbs, { ...base, verify: true, fileFlags: FOLLOWING_FILE_FLAGS });
      break;
    case "proc":
      walkProc(rootAbs, base);
      break;
    case "naive":
      walkPath(rootAbs, { ...base, check: false });
      break;
    case "path-check":
      walkPath(rootAbs, { ...base, check: true });
      break;
    default:
      throw new Error(`unknown mode ${mode}`);
  }
  return out;
}
