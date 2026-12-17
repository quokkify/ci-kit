import { realpathSync } from "node:fs";
import { readFile } from "node:fs/promises";

export function checkCanaryTag(tag, version) {
  if (typeof version !== "string" || !/^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.test(version)) {
    throw new Error(`packages/cli/package.json version ${version} is not MAJOR.MINOR.PATCH`);
  }
  if (tag !== `junit-canary-v${version}`) {
    throw new Error(`tag ${tag} does not match packages/cli/package.json version ${version}`);
  }
}

if (process.argv[1] && import.meta.filename === realpathSync(process.argv[1])) {
  try {
    const tag = process.argv[2];
    const { version } = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
    checkCanaryTag(tag, version);
    console.log(`tag ${tag} matches version ${version}`);
  } catch (error) {
    const message = error.message.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");
    console.error(`::error title=JUnit canary gate::${message}`);
    process.exitCode = 1;
  }
}
