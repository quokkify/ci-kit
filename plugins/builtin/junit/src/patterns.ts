import { compareNames, strip } from "./text.js";

export function parts(value: string, name: string): string[] {
  const path = value.split("/");
  if (!value || value.startsWith("/") || path.includes("..") || /[\\\0]/.test(value)) {
    throw new Error(name + " must be a relative POSIX path without traversal");
  }
  return path.filter(part => part && part !== ".");
}

function compile(raw: string): string[] {
  if ([...raw].length > 1024) throw new Error("junit-paths entries must not exceed 1024 characters");
  const pattern = parts(raw, "junit-paths entry")
    .filter((part, i, all) => part !== "**" || all[i - 1] !== "**");
  if (pattern.some(part => part !== "**" && part.includes("**"))) {
    throw new Error("junit-paths supports ** only as a complete path segment");
  }
  if (pattern.filter(part => part === "**").length > 4) {
    throw new Error("junit-paths entries must not contain more than 4 ** segments");
  }
  if (/[\[\]{}]/.test(raw)) {
    throw new Error("junit-paths supports only literal characters, *, ?, and ** wildcards");
  }
  return pattern;
}

// Retry only the last star. Apply the same matcher to code points within a
// filename and to complete components within a path, without regex backtracking.
function match(pattern: string[], path: string[], star: string, accepts: (p: string, s: string) => boolean) {
  let i = 0, j = 0, retry = -1, start = 0;
  while (j < path.length) {
    if (pattern[i] === star) {
      // Python compiles a terminal ** to .* without DOTALL.
      if (star === "**" && i === pattern.length - 1) {
        if (!path.slice(j).some(part => part.includes("\n"))) return true;
        if (retry < 0) return false;
        // An earlier **/ can absorb the newline before a later literal match.
        i = retry;
        j = ++start;
        continue;
      }
      retry = ++i;
      start = j;
    } else if (i < pattern.length && accepts(pattern[i], path[j])) {
      i++;
      j++;
    } else if (retry >= 0) {
      i = retry;
      j = ++start;
    } else return false;
  }
  // A final "/**" still requires a descendant in the reference glob.
  return i === pattern.length || (star === "*" && pattern[i] === star && i + 1 === pattern.length);
}

function segment(pattern: string, name: string) {
  return pattern === name || (/[?*]/.test(pattern) &&
    match([...pattern], [...name], "*", (p, s) => p === "?" || p === s));
}

export function plan(raw: string) {
  const lines = raw.split(/[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]/).map(strip).filter(Boolean);
  if (!lines.length) throw new Error("junit-paths must contain at least one non-empty path or glob");
  if (lines.length > 64) throw new Error("junit-paths must not contain more than 64 entries");
  const patterns = lines.map(compile);
  const grouped = new Map<string, { root: string[], depth: number }>();
  for (const pattern of patterns) {
    const wildcard = pattern.findIndex(s => /[?*]/.test(s));
    const root = pattern.slice(0, wildcard);
    const key = root.join("/");
    const depth = pattern.includes("**") ? Infinity : pattern.length;
    grouped.set(key, { root, depth: Math.max(depth, grouped.get(key)?.depth ?? 0) });
  }
  const roots = [...grouped.values()].filter(child => ![...grouped.values()].some(parent =>
    parent !== child && parent.depth >= child.depth && parent.root.every((s, i) => child.root[i] === s)
  )).sort((a, b) => a.root.length - b.root.length || compareNames(a.root.join("\0"), b.root.join("\0")));
  return { roots, matches: (path: string[]) => patterns.some(p => match(p, path, "**", segment)) };
}
