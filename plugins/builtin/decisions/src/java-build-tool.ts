import { accessSync, constants, statSync } from "node:fs";
import { DecisionError, type DecisionCommand } from "./decision.js";

function executable(path: string): boolean {
  try {
    accessSync(path, constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function isFile(path: string): boolean {
  try {
    return statSync(path).isFile();
  } catch {
    return false;
  }
}

function detect(repo: string): "gradle" | "maven" | undefined {
  // Not path.join: it collapses ".." lexically and would follow another directory than Python behind a symlink.
  const at = (name: string) => `${repo}/${name}`;
  if (executable(at("gradlew")) || isFile(at("build.gradle")) || isFile(at("build.gradle.kts"))) return "gradle";
  return isFile(at("pom.xml")) ? "maven" : undefined;
}

export const javaBuildTool: DecisionCommand = {
  name: "java-build-tool",
  description: "Preview Java build-tool auto detection",
  options: [{ flags: "--repo <path>", description: "Repository directory", default: "." }],
  decide(options) {
    const tool = detect((options.repo as string | undefined) || ".");
    if (!tool) throw new DecisionError("Could not detect Gradle or Maven", 2);
    return { value: { tool } };
  },
};
