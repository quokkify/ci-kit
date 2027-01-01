import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

declare const __CI_KIT_VERSION__: string | undefined;
declare const __CI_KIT_COMMIT__: string | undefined;

export function versionLine(entry: URL): string {
  const version = typeof __CI_KIT_VERSION__ === "string" ? __CI_KIT_VERSION__ : "workspace";
  const commit = typeof __CI_KIT_COMMIT__ === "string" ? __CI_KIT_COMMIT__ : "unknown";
  const digest = createHash("sha256").update(readFileSync(entry)).digest("hex");
  return `ci-kit-preview ${version} commit=${commit} sha256=${digest}`;
}
