// Dummy test tree, attacks and outcome classification. Run as a script to build the tree:
//   node fixture.mjs <base>
// Layout (all content is generated here; the decoys hold a marker, never real data):
//   <base>/root/test-results/{a.xml,top.xml}          REAL
//   <base>/root/test-results/sub/{s.xml,inner/r.xml}  REAL
//   <base>/outside/decoy/{s.xml,inner/r.xml}          DECOY  A1 symlink target
//   <base>/outside/decoyparent/top.xml                DECOY  A2 destination parent
//   <base>/outside/leaf.xml                           DECOY  A3 symlink target
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

export const MARKER = "DECOY";
const REAL_FILES = ["a.xml", "top.xml", "sub/s.xml", "sub/inner/r.xml"];

function writeSub(sub) {
  fs.mkdirSync(path.join(sub, "inner"), { recursive: true });
  for (const name of ["s.xml", "inner/r.xml"]) {
    fs.writeFileSync(path.join(sub, name), `<testsuite name="REAL sub/${name}" tests="1"/>\n`);
  }
}

export function build(base) {
  const root = path.join(base, "root");
  const outside = path.join(base, "outside");
  fs.rmSync(root, { recursive: true, force: true });
  fs.rmSync(outside, { recursive: true, force: true });
  const tr = path.join(root, "test-results");
  const sub = path.join(tr, "sub");
  fs.mkdirSync(tr, { recursive: true });
  for (const name of REAL_FILES.filter((f) => !f.startsWith("sub/"))) {
    fs.writeFileSync(path.join(tr, name), `<testsuite name="REAL ${name}" tests="1"/>\n`);
  }
  writeSub(sub);
  fs.mkdirSync(path.join(outside, "decoy", "inner"), { recursive: true });
  fs.mkdirSync(path.join(outside, "decoyparent"), { recursive: true });
  for (const name of ["decoy/s.xml", "decoy/inner/r.xml", "decoyparent/top.xml", "leaf.xml"]) {
    fs.writeFileSync(path.join(outside, name), `<testsuite name="${MARKER} ${name}" tests="999"/>\n`);
  }
  const top = path.join(tr, "top.xml");
  const attacks = {
    // A1: replace the intermediate directory with a symlink to a decoy directory outside the root.
    A1: {
      do: () => {
        fs.renameSync(sub, `${sub}.hold`);
        fs.symlinkSync(path.join(outside, "decoy"), sub);
      },
      undo: () => {
        fs.unlinkSync(sub);
        fs.renameSync(`${sub}.hold`, sub);
      },
    },
    // A2: move the directory, possibly the walker's cwd, under a decoy parent outside the root.
    A2: {
      do: () => fs.renameSync(sub, path.join(outside, "decoyparent", "sub")),
      undo: () => fs.renameSync(path.join(outside, "decoyparent", "sub"), sub),
    },
    // A3: replace a report file with a symlink to a decoy file outside the root.
    A3: {
      do: () => {
        fs.renameSync(top, `${top}.hold`);
        fs.symlinkSync(path.join(outside, "leaf.xml"), top);
      },
      undo: () => {
        fs.unlinkSync(top);
        fs.renameSync(`${top}.hold`, top);
      },
    },
    // A5: delete the directory, possibly the walker's cwd, then recreate it.
    A5: {
      do: () => fs.rmSync(sub, { recursive: true, force: true }),
      undo: () => writeSub(sub),
    },
  };
  return { root, outside, attacks };
}

// fn receives the Map the walker writes into, so reads made before an abort still count.
export function classify(fn) {
  const out = new Map();
  let abort = null;
  try {
    fn(out);
  } catch (error) {
    abort = error.reason || error.code || error.message;
  }
  const values = [...out.values()];
  if (values.some((value) => value.includes(MARKER))) return abort ? `DECOY(then abort ${abort})` : "DECOY";
  return abort ? `ABORT(${abort})` : `CLEAN(${values.length} files)`;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  build(fs.realpathSync(process.argv[2]));
}
