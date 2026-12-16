// One JSON request on stdin. No checkout access, git, plugin loading or Actions outputs.
import { readFileSync } from "node:fs";

const mapping = [
  ["python", "python"],
  ["node", "javascript-typescript"],
  ["java", "java-kotlin"],
] as const;

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Expected object");
  return value as Record<string, unknown>;
}

function strings(value: unknown): string[] {
  if (!Array.isArray(value) || !value.every(item => typeof item === "string")) {
    throw new Error("Expected a list of strings");
  }
  return value;
}

// Decode only the versioned projection relevant to this decision.
function languages(snapshot: unknown): string[] {
  const plan = object(snapshot);
  if (plan.schema_version !== 1) throw new Error("Unsupported snapshot version");
  const discovered = new Set(strings(plan.discovered_modules));
  if (strings(plan.modules).some(name => !discovered.has(name))) throw new Error("Invalid modules");
  const expected = ["actions"];
  for (const [name, language] of mapping) {
    if (discovered.has(name)) expected.push(language);
  }
  const supplied = strings(plan.codeql);
  if (supplied.length !== expected.length || expected.some((value, i) => value !== supplied[i])) {
    throw new Error("Inconsistent languages");
  }
  return expected;
}

function selectLanguages(input: unknown): string[] {
  const request = object(input);
  const override = strings(request.override);
  if (override.length) return override;
  const absent = strings(request.absent);
  if (typeof request.base_required !== "boolean" ||
      absent.some(value => !mapping.some(([, language]) => language === value))) {
    throw new Error("Invalid source evidence or base requirement");
  }
  const selected = languages(request.head);
  if (request.base_required) {
    for (const language of languages(request.base)) {
      if (!selected.includes(language) && !absent.includes(language)) selected.push(language);
    }
  }
  return selected;
}

try {
  const selected = selectLanguages(JSON.parse(readFileSync(0, "utf8")));
  process.stdout.write(JSON.stringify(selected) + "\n");
} catch {
  console.error("Invalid CodeQL shadow request");
  process.exitCode = 2;
}
