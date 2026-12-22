import type { Outcome, Reporter } from '@quokkify/ci-plugin-api';
import type { Registry } from './registry.js';

export interface Request {
  readonly command: string;
  readonly input: unknown;
  readonly reporters: readonly { readonly id: string; readonly required: boolean }[];
}

export interface RunResult {
  readonly exitCode: 0 | 1 | 2;
  readonly outcome: Outcome;
  readonly outputs: ReadonlyMap<string, string>;
  readonly failedReporters: readonly string[];
}

function failure(code: 1 | 2, message: string): RunResult {
  return {
    exitCode: code,
    outcome: Object.freeze({ ok: false, code, message }),
    outputs: new Map(),
    failedReporters: [],
  };
}

// Copy before freezing so the command retains ownership of its own data.
// Freezing class instances (e.g. Map) would still allow internal state changes.
function snapshot(value: unknown): unknown {
  if (value === null || ['boolean', 'string', 'number'].includes(typeof value)) return value;
  if (Array.isArray(value)) return Object.freeze(Array.from(value, snapshot));
  if (typeof value === 'object') {
    const prototype = Object.getPrototypeOf(value);
    if (prototype === Object.prototype || prototype === null) {
      return Object.freeze(Object.fromEntries(
        Object.entries(value).map(([key, item]) => [key, snapshot(item)]),
      ));
    }
  }
  throw new Error('Expected plain data');
}

function checkedOutcome(value: Outcome, expected: string): Outcome {
  if (value.ok === false && (value.code === 1 || value.code === 2) && typeof value.message === 'string') {
    return Object.freeze({ ok: false, code: value.code, message: value.message });
  }
  if (value.ok !== true || value.kind !== expected) throw new Error('Invalid outcome');
  const { warnings, failed } = value;
  if (failed !== undefined && typeof failed !== 'boolean') throw new Error('Invalid failed flag');
  const success = {
    ok: true, kind: expected, payload: snapshot(value.payload), ...(failed === undefined ? {} : { failed }),
  } as const;
  if (warnings === undefined) return Object.freeze(success);
  if (!Array.isArray(warnings) || !warnings.every(item => typeof item === 'string')) {
    throw new Error('Invalid warnings');
  }
  return Object.freeze({ ...success, warnings: Object.freeze([...warnings]) });
}

export async function run(request: Request, registry: Registry): Promise<RunResult> {
  const command = registry.command(request.command);
  if (!command) return failure(2, 'Unknown command');

  const selected = new Map<Reporter, boolean>();
  for (const { id, required } of request.reporters) {
    const reporter = registry.reporter(id);
    if (!reporter || reporter.accepts !== command.produces || selected.has(reporter)) {
      return failure(2, 'Unknown, incompatible or repeated reporter');
    }
    selected.set(reporter, required);
  }

  let raw: Outcome;
  try {
    raw = await command.execute(request.input);
  } catch {
    return failure(1, 'Command execution failed');
  }
  let outcome: Outcome;
  try {
    outcome = checkedOutcome(raw, command.produces);
  } catch {
    return failure(2, 'Invalid command outcome');
  }
  if (!outcome.ok) return failure(outcome.code, outcome.message);

  const outputs = new Map<string, string>();
  const failedReporters: string[] = [];
  let exitCode: 0 | 1 = outcome.failed ? 1 : 0;
  for (const [reporter, required] of selected) {
    try {
      const text = reporter.render(outcome);
      if (typeof text !== 'string') throw new Error('Invalid reporter output');
      outputs.set(reporter.id, text);
    } catch {
      failedReporters.push(reporter.id);
      if (required) exitCode = 1;
    }
  }
  return { exitCode, outcome, outputs, failedReporters };
}
