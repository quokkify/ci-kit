import { build } from "esbuild";
import { createRequire } from "node:module";

// Saxes rejects some Expat names before emitting any events. Extend only
// its name predicates in this bundle, without rewriting report text or
// mutating shared dependencies. checkName enforces the actual byte encoding.
const resolve = createRequire(import.meta.resolve("saxes")).resolve;
await build({
  entryPoints: ["src/index.ts", "src/summary.ts", "src/xml-names.ts"],
  bundle: true,
  platform: "node",
  format: "esm",
  target: "node24",
  outdir: "dist",
  plugins: [{
    name: "expat-name-characters",
    setup(context) {
      context.onResolve({ filter: /^xmlchars\/(xml\/1\.0\/ed5|xmlns\/1\.0\/ed3)$/ }, ({ path }) =>
        ({ path, namespace: "name-check" }));
      context.onLoad({ filter: /.*/, namespace: "name-check" }, ({ path }) => {
        const original = JSON.stringify(resolve(path));
        const name = path.startsWith("xmlchars/xmlns/") ? "isNCName" : "isName";
        return {
          resolveDir: process.cwd(),
          contents: `
            import * as xml from ${original};
            export * from ${original};
            import { extras } from "./src/xml-data.ts";
            const starts = new Set(Object.values(extras).flatMap(pair => pair[0]));
            const continues = new Set(Object.values(extras).flatMap(pair => pair[1]));
            export const ${name}StartChar = cp => xml.${name}StartChar(cp) || starts.has(cp);
            export const ${name}Char = cp => xml.${name}Char(cp) || continues.has(cp);
          `,
        };
      });
    },
  }],
});
