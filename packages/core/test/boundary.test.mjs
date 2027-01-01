import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

test("Core depends only on local modules and the public plugin API", async () => {
  const dir = new URL("../src/", import.meta.url);
  const pkg = JSON.parse(await readFile(new URL("../package.json", import.meta.url)));
  assert.deepEqual(Object.keys(pkg.dependencies), ["@quokkify/ci-plugin-api"]);
  for (const path of await readdir(dir, { recursive: true })) {
    if (!path.endsWith(".ts")) continue;
    const source = await readFile(new URL(path, dir), "utf8");
    for (const { fileName } of ts.preProcessFile(source, true, true).importedFiles) {
      if (fileName === "@quokkify/ci-plugin-api") continue;
      assert.ok(fileName.startsWith(".") && new URL(fileName, new URL(path, dir)).href.startsWith(dir.href),
        "Unexpected Core dependency in " + path);
    }
  }
});
