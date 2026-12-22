import assert from "node:assert/strict";
import { chmod, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { DecisionError, javaBuildTool } from "../dist/index.js";

async function fixture(t, markers) {
  const repo = await mkdtemp(join(tmpdir(), "ci-kit-java-"));
  t.after(() => rm(repo, { recursive: true, force: true }));
  for (const marker of markers) {
    const path = join(repo, marker.replace("+x", ""));
    await writeFile(path, "");
    await chmod(path, marker.endsWith("+x") ? 0o755 : 0o644);
  }
  return repo;
}

for (const [markers, tool] of [
  [["pom.xml"], "maven"],
  [["build.gradle"], "gradle"],
  [["build.gradle.kts"], "gradle"],
  [["pom.xml", "build.gradle"], "gradle"],
  [["gradlew+x"], "gradle"],
  [["gradlew+x", "pom.xml"], "gradle"],
  [["gradlew", "pom.xml"], "maven"],
  [[], null],
  [["gradlew"], null],
  [["mvnw"], null],
]) {
  test(`java-build-tool: ${markers.join(" and ") || "empty"} gives ${tool ?? "an error"}`, async t => {
    const repo = await fixture(t, markers);
    if (tool) {
      assert.deepEqual(javaBuildTool.decide({ repo }), { value: { tool } });
      return;
    }
    assert.throws(() => javaBuildTool.decide({ repo }), error =>
      error instanceof DecisionError && error.code === 2 && error.message === "Could not detect Gradle or Maven");
  });
}
