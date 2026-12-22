import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { build } from "esbuild";

const { version } = JSON.parse(await readFile(new URL("./package.json", import.meta.url), "utf8"));
let commit;
try {
  commit = execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim();
} catch (cause) {
  throw new Error("Cannot determine the build commit with git rev-parse HEAD", { cause });
}

// Commander uses CommonJS imports of Node builtins inside the ESM bundle.
await build({
  entryPoints: ["packages/cli/dist/main.js"],
  outfile: process.argv[2] ?? "dist/ci-kit.mjs",
  define: {
    __CI_KIT_VERSION__: JSON.stringify(version),
    __CI_KIT_COMMIT__: JSON.stringify(commit),
  },
  bundle: true,
  format: "esm",
  charset: "utf8",
  platform: "node",
  target: "node24",
  banner: { js: `import { createRequire as bundleRequire } from "node:module"; const require = bundleRequire(import.meta.url);` },
});
