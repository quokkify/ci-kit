import { build } from "esbuild";

// Commander uses CommonJS imports of Node builtins inside the ESM bundle.
await build({
  entryPoints: ["packages/cli/dist/main.js"],
  outfile: "dist/ci-kit.mjs",
  bundle: true,
  format: "esm",
  charset: "utf8",
  platform: "node",
  target: "node24",
  banner: { js: `import { createRequire } from "node:module"; const require = createRequire(import.meta.url);` },
});
