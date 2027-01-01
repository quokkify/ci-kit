// Walker side of one stress cell. Usage: node stress.mjs <mode> <root> <n> <home>
import { classify } from "./fixture.mjs";
import { walk } from "./walker.mjs";

const [mode, root, rawN, home] = process.argv.slice(2);
const n = Number(rawN);
process.cwd = () => {
  console.error("process.cwd() was called during a walk");
  process.exit(70);
};
const counts = { clean: 0, clean_full: 0, abort: 0, decoy: 0 };
const reasons = {};
const start = process.hrtime.bigint();
for (let i = 0; i < n; i++) {
  const result = classify((out) => walk(mode, root, { home, out }));
  if (result.startsWith("DECOY")) counts.decoy++;
  else if (result.startsWith("ABORT")) counts.abort++;
  else {
    counts.clean++;
    if (result === "CLEAN(4 files)") counts.clean_full++;
  }
  if (!result.startsWith("CLEAN")) reasons[result] = (reasons[result] || 0) + 1;
}
const ms = Number((process.hrtime.bigint() - start) / 1000000n);
console.log(JSON.stringify({ walker: mode, runtime: `node ${process.version}`, n, ...counts, ms, reasons }));
