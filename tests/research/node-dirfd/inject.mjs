// Deterministic checks: kernel and Node primitives, then each attack injected synchronously at every
// hook point of every walker. Prints one JSON record per line. Usage: node --no-warnings inject.mjs <base>
import fs from "node:fs";
import path from "node:path";
import { Worker } from "node:worker_threads";
import { WASI } from "node:wasi";
import { build, classify, MARKER } from "./fixture.mjs";
import { walk, MODES } from "./walker.mjs";

const { O_RDONLY, O_DIRECTORY, O_NOFOLLOW } = fs.constants;
const base = fs.realpathSync(process.argv[2]);
const env = { platform: process.platform, arch: process.arch, runtime: `node ${process.version}` };
const emit = (record) => console.log(JSON.stringify({ ...env, ...record }));
const realCwd = process.cwd.bind(process);
const idOf = (s) => `${s.dev}:${s.ino}`;
const statId = (p) => idOf(fs.statSync(p, { bigint: true }));
const fdId = (fd) => idOf(fs.fstatSync(fd, { bigint: true }));
const code = (fn) => {
  try {
    return fn();
  } catch (error) {
    return error.code || error.message;
  }
};

function scratch(name) {
  const dir = path.join(base, name);
  process.chdir(base);
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
  process.chdir(dir);
  return dir;
}

function primitive(id, desc, expected, got) {
  emit({ kind: "primitive", id, desc, expected, got: String(got), ok: String(got) === expected });
}

// A minimal module that exports memory, so uvwasi path_open can be called from JavaScript.
const WASM = new Uint8Array([
  0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00, 0x01, 0x04, 0x01, 0x60, 0x00, 0x00, 0x03, 0x02, 0x01, 0x00, 0x05,
  0x03, 0x01, 0x00, 0x01, 0x07, 0x18, 0x02, 0x06, ...Buffer.from("memory"), 0x02, 0x00, 0x0b,
  ...Buffer.from("_initialize"), 0x00, 0x00, 0x0a, 0x04, 0x01, 0x02, 0x00, 0x0b,
]);

function wasiRead(root, rel) {
  const wasi = new WASI({ version: "preview1", preopens: { "/sandbox": root }, returnOnExit: true });
  const instance = new WebAssembly.Instance(new WebAssembly.Module(WASM), wasi.getImportObject());
  wasi.initialize(instance);
  const memory = new Uint8Array(instance.exports.memory.buffer);
  const view = new DataView(instance.exports.memory.buffer);
  const bytes = Buffer.from(rel);
  memory.set(bytes, 1024);
  // lookupflags 0 (no follow), oflags 0, rights FD_READ only, fd written at offset 16.
  const errno = wasi.wasiImport.path_open(3, 0, 1024, bytes.length, 0, 0x2n, 0n, 0, 16);
  if (errno !== 0) return `errno ${errno}`;
  const fd = view.getUint32(16, true);
  view.setUint32(32, 4096, true);
  view.setUint32(36, 8192, true);
  wasi.wasiImport.fd_read(fd, 32, 1, 48);
  wasi.wasiImport.fd_close(fd);
  return Buffer.from(memory.subarray(4096, 4096 + view.getUint32(48, true))).toString();
}

async function primitives() {
  {
    const dir = scratch("p1");
    fs.mkdirSync("A");
    fs.writeFileSync("A/f", "orig");
    process.chdir("A");
    fs.renameSync(path.join(dir, "A"), path.join(dir, "B"));
    fs.mkdirSync(path.join(dir, "A"));
    fs.writeFileSync(path.join(dir, "A/f"), "replacement");
    const got = fs.readFileSync(fs.openSync("f", O_RDONLY | O_NOFOLLOW), "utf8");
    primitive("P1", "relative open after the cwd is renamed and replaced reads the held directory", "orig", got);
  }
  {
    const dir = scratch("p2");
    fs.mkdirSync("sub");
    fs.mkdirSync("outside");
    const fd = fs.openSync("sub", O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    fs.renameSync("sub", "hold");
    fs.symlinkSync(path.join(dir, "outside"), "sub");
    process.chdir("sub");
    const got = statId(".") === fdId(fd) ? "not detected" : "detected";
    fs.closeSync(fd);
    primitive("P2", "chdir follows a symlink swapped in after the open; the dev:ino check detects it", "detected", got);
  }
  {
    const dir = scratch("p3");
    fs.mkdirSync("P/C", { recursive: true });
    fs.mkdirSync("Q");
    process.chdir("P");
    const parent = statId(".");
    process.chdir("C");
    fs.renameSync(path.join(dir, "P/C"), path.join(dir, "Q/C"));
    process.chdir("..");
    const got = statId(".") === parent ? "not detected" : "detected";
    primitive("P3", "chdir('..') after the cwd moves reaches the new parent; the dev:ino check detects it", "detected", got);
  }
  {
    const dir = scratch("p4");
    fs.mkdirSync("gone");
    process.chdir("gone");
    fs.rmdirSync(path.join(dir, "gone"));
    primitive("P4", "process.cwd() after the cwd is removed", "ENOENT", code(() => realCwd()));
  }
  {
    const dir = scratch("p5");
    fs.mkdirSync("a");
    fs.writeFileSync("a/r.xml", "orig");
    const fd = fs.openSync("a", O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    fs.renameSync("a", "moved");
    fs.mkdirSync("a");
    fs.writeFileSync("a/r.xml", "replacement");
    const got = code(() => fs.readFileSync(fs.openSync(`/proc/self/fd/${fd}/r.xml`, O_RDONLY | O_NOFOLLOW), "utf8"));
    fs.closeSync(fd);
    const expected = process.platform === "linux" ? "orig" : "ENOENT";
    primitive("P5", "/proc/self/fd/<n>/<name> binds to the held directory (Linux only)", expected, got);
    process.chdir(dir);
  }
  {
    const fx = build(path.join(scratch("p6"), "tree"));
    fx.attacks.A1.do();
    const got = wasiRead(fx.root, "test-results/sub/inner/r.xml").includes(MARKER) ? "DECOY" : "refused";
    primitive("P6", "node:wasi preopen follows an intermediate symlink to a directory outside it", "DECOY", got);
  }
  const got = await new Promise((resolve) => {
    const worker = new Worker(
      'const {parentPort}=require("node:worker_threads");try{process.chdir("/");parentPort.postMessage("ok")}catch(e){parentPort.postMessage(e.code)}',
      { eval: true },
    );
    worker.once("message", (message) => {
      resolve(message);
      worker.terminate();
    });
  });
  primitive("P7", "process.chdir in worker_threads", "ERR_WORKER_UNSUPPORTED_OPERATION", got);
  process.chdir(base);
}

const DIR_POINTS = [
  "before-open-dir",
  "between-open-and-chdir",
  "between-chdir-and-verify",
  "after-verify",
  "before-ascend",
  "between-ascend-and-verify",
];
const FILE_POINTS = ["before-open-file", "between-precheck-and-open", "between-open-and-check"];
const POINTS = [...DIR_POINTS, "before-list", ...FILE_POINTS];

function targets(attack, point, name, rel) {
  const where = rel.join("/");
  if (attack === "A3") return FILE_POINTS.includes(point) && name === "top.xml";
  if (DIR_POINTS.includes(point)) return name === "sub" && where === "test-results";
  if (point === "before-list") return where === "test-results/sub";
  return rel[1] === "sub";
}

function matrix() {
  const modes = MODES.filter((mode) => mode !== "proc" || process.platform === "linux");
  const home = base;
  const treeBase = path.join(base, "tree");
  fs.mkdirSync(treeBase, { recursive: true });
  for (const mode of modes) {
    const baseline = build(treeBase);
    emit({ kind: "inject", mode, point: "none", attack: "none", style: "none",
      result: classify((out) => walk(mode, baseline.root, { home, out })) });
    for (const point of POINTS) {
      for (const attack of ["A1", "A2", "A3", "A5"]) {
        for (const style of ["stay", "revert-next"]) {
          const fx = build(treeBase);
          const state = { fired: false, reverted: false };
          const hook = (p, name, rel) => {
            if (state.fired && !state.reverted && style === "revert-next") {
              fx.attacks[attack].undo();
              state.reverted = true;
              return;
            }
            if (!state.fired && p === point && targets(attack, p, name, rel)) {
              fx.attacks[attack].do();
              state.fired = true;
            }
          };
          const result = classify((out) => walk(mode, fx.root, { home, hook, out }));
          if (state.fired && !state.reverted) fx.attacks[attack].undo();
          if (state.fired) emit({ kind: "inject", mode, point, attack, style, result });
        }
      }
    }
  }
}

await primitives();
process.cwd = () => {
  console.error("process.cwd() was called during a walk");
  process.exit(70);
};
matrix();
