import { existsSync, readFileSync, readlinkSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, isAbsolute, join, relative } from "node:path";
import semver from "semver";
import { DecisionError, type DecisionCommand } from "./decision.js";

type Manifest = Readonly<Record<string, unknown>>;

const MANAGERS = ["pnpm", "yarn", "npm"];
const YARN_V1 = "# yarn lockfile v1";
const IN_NODE_MODULES = /\/node_modules\/(?:@[^/]*\/)?[^@/][^/]*$/;
const DEFAULTS = {
  repo: ".", packageManager: "auto", installCommand: "", corepackVersion: "0.37.0",
  cacheDependencies: "true", installDependencies: "true",
};

const isObject = (value: unknown): value is Manifest =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const escape = (value: string) => value.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");

function isFile(path: string): boolean {
  try {
    return statSync(path).isFile();
  } catch {
    return false;
  }
}

function linkTarget(path: string): string | undefined {
  try {
    return readlinkSync(path);
  } catch {
    return undefined;
  }
}

/**
 * Python's Path.resolve(): follows the links one name at a time, applies ".." to what they lead to and keeps
 * what does not exist. realpathSync applies ".." first, and its native form needs the whole path to exist.
 */
function resolvePath(path: string): string {
  // What each link led to, undefined while it is being followed. A link met again then is a loop and stays.
  const links = new Map<string, string | undefined>();
  // Names still to walk. An object marks the end of the target of its link.
  const pending: (string | { link: string })[] = path.split("/").reverse();
  let resolved = isAbsolute(path) ? "/" : process.cwd();
  while (pending.length) {
    const name = pending.pop()!;
    if (typeof name !== "string") {
      links.set(name.link, resolved);
      continue;
    }
    // join applies "..", "." and empty names, and no link is left in front of them.
    const next = join(resolved, name);
    const target = links.has(next) ? undefined : linkTarget(next);
    if (target === undefined) {
      resolved = links.get(next) ?? next;
      continue;
    }
    links.set(next, undefined);
    if (isAbsolute(target)) resolved = "/";
    pending.push({ link: next }, ...target.split("/").reverse());
  }
  return resolved;
}

function isClassic(lock: string): boolean {
  if (!isFile(lock)) return false;
  try {
    const data = readFileSync(lock);
    return data.indexOf(YARN_V1) === 0 || data.includes(`\n${YARN_V1}`);
  } catch {
    return false;
  }
}

/**
 * The project's own manifest, with the messages of the workflow's require(). Node only resolves the path:
 * require() would load a linked file by the name of its target and run it.
 */
function ownManifest(path: string): Manifest {
  if (!existsSync(path)) throw new DecisionError(`Cannot find module '${path}'`);
  // resolve() would accept package.json/index.js.
  if (!isFile(path)) throw new DecisionError(`Invalid package config ${path}.`);
  let file = path;
  try {
    file = createRequire(path).resolve(path);
    return JSON.parse(readFileSync(file, "utf8").replace(/^\ufeff/, "")) as Manifest;
  } catch (error) {
    const { name, message } = error as Error;
    const line = message.split("\n", 1)[0]!;
    throw new DecisionError(name === "SyntaxError" ? `SyntaxError: ${file}: ${line}` : line);
  }
}

/** A manifest as Corepack reads it: a byte order mark makes it invalid. */
function corepackManifest(path: string): Manifest {
  let data: unknown;
  try {
    data = JSON.parse(readFileSync(path, "utf8"));
  } catch {
    data = undefined;
  }
  if (typeof data !== "object" || data === null) throw new DecisionError("Invalid package.json in package.json");
  return data as Manifest;
}

function findProject(repo: string): { path: string; manifest: Manifest } {
  let selected: { path: string; manifest: Manifest } = { path: join(repo, "package.json"), manifest: {} };
  for (let directory = repo; ; directory = dirname(directory)) {
    const path = join(directory, "package.json");
    if (!IN_NODE_MODULES.test(directory) && existsSync(path)) {
      selected = { path, manifest: corepackManifest(path) };
      if (selected.manifest.packageManager) break;
    }
    if (dirname(directory) === directory) break;
  }
  return selected;
}

function engineConstraint(manifest: Manifest, manager: string, path: string): string | undefined {
  const rule = isObject(manifest.devEngines) ? manifest.devEngines.packageManager : undefined;
  if (!isObject(rule)) return undefined;
  const reject = (message: string): undefined => {
    if (rule.onFail === undefined || rule.onFail === "error") throw new DecisionError(message);
  };

  const { name } = rule;
  if (typeof name !== "string" || name.includes("@")) {
    return reject(`The value of devEngines.packageManager.name ${JSON.stringify(name)} is not a supported string value`);
  }
  const version = rule.version ?? undefined;
  if (version !== undefined && (typeof version !== "string" || semver.validRange(version) === null)) {
    return reject(`The value of devEngines.packageManager.version ${JSON.stringify(version)} is not a valid semver range`);
  }
  const pin = manifest.packageManager;
  if (pin) {
    const prefix = `"packageManager" field is set to ${JSON.stringify(pin)} which does not match the `;
    if (typeof pin !== "string" || !pin.startsWith(`${name}@`)) {
      return reject(`${prefix}"devEngines.packageManager" field set to ${JSON.stringify(name)}`);
    }
    if (version !== undefined && !semver.satisfies(pin.slice(name.length + 1), version)) {
      return reject(`${prefix}value defined in "devEngines.packageManager" for ${JSON.stringify(name)} of ${JSON.stringify(version)}`);
    }
    return undefined;
  }

  if (name !== manager) {
    const message = `This project is configured to use ${name} because ${path} has a "devEngines.packageManager" field`;
    if (version && semver.valid(version)) throw new DecisionError(message);
    return reject(message);
  }
  return version;
}

function managerVersion(repo: string, manager: string, classic: boolean, corepack: string): string | null {
  const root = resolvePath(repo);
  if (!classic) {
    const pin = ownManifest(join(root, "package.json")).packageManager;
    if (typeof pin !== "string" || !pin.startsWith(`${manager}@`)) {
      throw new DecisionError(`${manager} projects must pin packageManager in package.json`);
    }
  }
  if (!/^[0-9]+\.[0-9]+\.[0-9]+$/.test(corepack)) throw new DecisionError("corepack-version must be an exact version", 2);

  // The activated Yarn release is a fallback. The shim still reads the project.
  const { path, manifest } = findProject(root);
  const constraint = engineConstraint(manifest, manager, path);
  // Only Corepack can resolve a range against the available releases.
  if (constraint) return semver.valid(constraint);
  const source = relative(root, path);
  const pin = "packageManager" in manifest ? manifest.packageManager : "yarn@1.22.22";
  if (typeof pin !== "string") {
    throw new DecisionError(`Invalid package manager specification in ${source}; expected a string`);
  }
  const at = pin.indexOf("@");
  const name = at < 0 ? pin : pin.slice(0, at);
  const raw = at < 0 ? "" : pin.slice(at + 1);
  if (!raw) throw new DecisionError(`No version specified for ${pin} in "packageManager" of ${source}`);
  const version = semver.valid(raw);
  if (version === null) {
    throw new DecisionError(`Invalid package manager specification in ${source} (${pin}); expected a semver version`);
  }
  if (!MANAGERS.includes(name)) throw new DecisionError(`Unsupported package manager specification (${pin})`);
  if (name !== manager) {
    throw new DecisionError(`This project is configured to use ${name} because ${path} has a "packageManager" field`);
  }
  return version;
}

function installStrategy(repo: string, manager: string, classic: boolean, installCommand: string): string {
  if (installCommand) return "custom";
  if (manager === "npm") {
    const locked = ["package-lock.json", "npm-shrinkwrap.json"].some(file => isFile(`${repo}/${file}`));
    return locked ? "npm ci" : "npm install";
  }
  if (manager === "pnpm") return "pnpm install --frozen-lockfile";
  return classic ? "yarn install --frozen-lockfile" : "yarn install --immutable";
}

export const nodePackageManager: DecisionCommand = {
  name: "node-package-manager",
  description: "Preview the Node.js package manager and install strategy",
  options: [
    { flags: "--repo <path>", description: "Repository directory", default: DEFAULTS.repo },
    { flags: "--package-manager <name>", description: "auto, npm, pnpm or yarn", default: DEFAULTS.packageManager },
    { flags: "--install-command <command>", description: "Custom install command", default: DEFAULTS.installCommand },
    { flags: "--corepack-version <version>", description: "Exact Corepack version", default: DEFAULTS.corepackVersion },
    { flags: "--cache-dependencies <boolean>", description: "true or false", default: DEFAULTS.cacheDependencies },
    { flags: "--install-dependencies <boolean>", description: "true or false (setup-node input)", default: DEFAULTS.installDependencies },
  ],
  decide(options) {
    const { repo: given, packageManager, installCommand, corepackVersion, cacheDependencies, installDependencies } =
      { ...DEFAULTS, ...options as Partial<typeof DEFAULTS> };
    // Not path.join below: it collapses ".." lexically and would follow another directory than Python behind a symlink.
    const repo = given || DEFAULTS.repo;
    for (const [name, value] of [["cache-dependencies", cacheDependencies], ["install-dependencies", installDependencies]]) {
      if (value !== "true" && value !== "false") {
        throw new DecisionError(`${name} must be 'true' or 'false': ${escape(value!)}`, 2);
      }
    }
    if (!["auto", ...MANAGERS].includes(packageManager)) {
      throw new DecisionError(`Unsupported package-manager: ${escape(packageManager)}`, 2);
    }
    const cache = cacheDependencies === "true";
    const install = installDependencies === "true";
    if (!install && !cache) return { value: { name: null, classic: null, version: null, strategy: null } };

    let manager = installCommand ? "npm" : packageManager;
    if (manager === "auto") {
      if (isFile(`${repo}/pnpm-lock.yaml`)) manager = "pnpm";
      else manager = isFile(`${repo}/yarn.lock`) ? "yarn" : "npm";
    }
    const classic = manager === "yarn" && isClassic(`${repo}/yarn.lock`);
    const version = manager === "npm" ? null : managerVersion(repo, manager, classic, corepackVersion);
    const strategy = install ? installStrategy(repo, manager, classic, installCommand) : null;
    const value = { name: manager, classic, version, strategy };
    return { value: cache ? { ...value, "cache-path": null } : value };
  },
};
