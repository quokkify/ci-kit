# TypeScript CLI Wave 2: `gate` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port `ci-kit gate` from Python to TypeScript and compare both in ci-kit's own CI.

**Architecture:** `gate` is a plugin of its own with the kind `gate/v1` and one reporter per output, like `junit summary`. The decision host does not fit: `gate` prints a Markdown table, writes annotations and appends to the job summary. The comparison harness from wave 1 learns environment variables and output files.

**Tech Stack:** TypeScript 5.9.3, Node.js 24 or later, commander 14.0.2, `node --test`, Python `unittest`. No new dependency.

**Spec:** [CLI decisions](../../decisions/cli-platform.md#how-the-migration-works) and [roadmap item T2](2026-12-16-cli-next-steps-roadmap.md#t2--gate-then-plan).

## What TypeScript buys here

The `gate` job of `validate.yml` runs in every consumer pull request. It checks out ci-kit and installs it with pip, Copier included, to turn two JSON values into a table. In one recent run of each of six public repositories the job took 14 to 29 seconds, and the installation took 8 to 13 of them. After the switch the job needs one verified file. The rules themselves (126 lines) get no shorter.

`tools/ci_kit/gate.py` is imported only by `cli.py`, so it can be deleted after the switch.

## Why `plan` is not in this plan

`plan` needs a decision of the owner first:

- `add`, `update`, `drift`, `codeql` and `scripts/update_copier_fleet.py` import `plan.py`. They work through Copier and stay in Python, so `plan.py` cannot be deleted after a switch. Two implementations would live until the Copier decision (T5).
- The `plan` job of `validate.yml` renders modules with Copier to find drift. It keeps Python and pip either way, so the switch saves no time there.
- The text of schema errors comes from the Python `jsonschema` library. A TypeScript validator words them differently.

## Global Constraints

- The Python command is the reference: same stdout bytes, same stderr bytes, same exit code, same bytes appended to `--summary`. Each accepted difference is a heading in `plugins/builtin/decisions/known-differences/gate.md`.
- `gate` fails closed: no input may turn a failed, cancelled, missing or unreadable result into exit code 0.
- `gate` reads only its arguments, the jobs file and `GITHUB_ACTIONS`. It starts no process and uses no network.
- This pull request does not change `tools/ci_kit/**`, `tests/test_*.py`, shipped workflows or Actions.
- The pull request goes to `dev` with a `chore(cli): …` title and merges after green CI and a clean independent review.
- Never write an absolute home path in a tracked file. `scripts/validate.py` rejects it.

## Review Focus

1. An enabled module or a job called `constructor`, `toString` or `__proto__`: treated as any unknown name, never found on an object prototype.
2. `needs` without the job of an enabled module: `skipped`, exit 1, as in Python.
3. A job name or step name with `|`, a line break, `%` or `::`: one table cell and one annotation.
4. A jobs file that is missing, truncated or not a list: the category is `unknown` and the decision does not change.
5. A `--summary` path that cannot be written: exit 1, the table is still on stdout, and no annotation follows.

## File Structure

| File | Responsibility |
| --- | --- |
| `plugins/builtin/decisions/src/gate.ts` | Rules, the table, the findings and `gatePlugin` |
| `packages/cli/src/gate.ts` | Options, reading the jobs file, writing stdout, stderr and the summary |
| `packages/cli/src/main.ts` | Register the command |
| `tests/cli/compare_commands.py` | `Case` gets `env` and `files` |
| `tests/cli/commands/gate.py` | Fixtures |
| `tests/gate_shadow.py` | Run the real workflow step with both commands |
| `plugins/builtin/decisions/known-differences/gate.md` | Accepted differences |

---

### Task 1: Port `gate`

**Files:** as in the table above, plus `plugins/builtin/decisions/test/gate.test.mjs`, `packages/cli/test/gate.test.mjs`, `tests/cli/test_compare_commands.py` and the paths of `.github/workflows/cli-pilot.yml`.

**Interfaces:**

- Consumes: `repr` from `python-text.ts`; `register` and `run` from `@quokkify/ci-core`; `Case` and `load_commands` from the harness.
- Produces, exported from `@quokkify/ci-plugin-decisions`:

```ts
export interface GateRow {
  readonly module: string; readonly ref: string; readonly result: string; readonly category: string;
  readonly failingStep: string; readonly code: string; readonly template: string;
}
export interface GateInput {
  readonly enabled: string; readonly needs: string; readonly planCodes: string; readonly templateCommits: string;
  readonly ref: string;
  /** Text of the jobs file, or null when there is none or it cannot be read. */
  readonly jobs: string | null;
}
/** Kind gate/v1, payload { rows }, failed when the gate fails. Reporters: table, annotations, text. */
export const gatePlugin: Plugin;
```

- [ ] **Step 1: Extend the harness, test first.** `Case` gets `env: Mapping[str, str] = {}`, added to the environment of both sides, and `files: tuple[str, ...] = ()`, paths below the fixture whose bytes are compared. A command may append to such a file, so the harness builds the fixture again in the same directory before the second run. In `test_compare_commands.py` a candidate that writes one other byte to the file must fail, a candidate that does not create it must fail, and existing cases must not change.
- [ ] **Step 2: Write the fixtures** in `tests/cli/commands/gate.py`:
  - every module of `MODULES` with each result of `RESULT_LABELS`, plus `neutral`, a missing job, a job without `result` and a `result` that is not a string. Take the names from `ci_kit.gate` and `ci_kit.modules`, so a new module without a TypeScript counterpart fails;
  - every name in `TOOLKIT_STEPS` as the failing step, and one project step;
  - each scenario of `tests/test_ci_kit_gate.py`, with its literal input;
  - each of these runs with `GITHUB_ACTIONS` unset and set to `true`, and with `--summary` naming a file that already has text;
  - the five inputs of Review Focus;
  - at least 1,000 generated inputs with a fixed seed: 0 to 6 modules, all results, 0 to 8 jobs with nested names (`ci / java (App) / test (core)`), step numbers out of order and missing, plan codes and template commits.
- [ ] **Step 3: Run them.** `python tests/cli/compare_commands.py --command gate`. Expected: `gate: not a registered command of the candidate`.
- [ ] **Step 4: Write the unit tests** in `gate.test.mjs` with the literal expected tables, findings and exit codes of `tests/test_ci_kit_gate.py`. They stay after Python is gone.
- [ ] **Step 5: Implement.** Decisions the tests do not fix:
  - Keep modules and toolkit steps in a `Map` and a `Set`. Read `needs` and `templateCommits` with `Object.hasOwn`.
  - Check the arguments in Python's order: `--enabled` and `--needs` as JSON, then their types, then `--plan-codes` and `--template-commits`. Each problem is a `Failure` with code 1 and Python's sentence. The reason after `is not valid JSON:` is the one of `JSON.parse`, an accepted difference.
  - A jobs file with a shape Python would crash on, such as a step that is not an object, counts as unreadable: the category is `unknown`.
  - The CLI writes stdout, then the summary, then the findings. If the summary fails, it writes `ci-kit gate: cannot write --summary <path>: <reason>` to stderr, exits with 1 and writes no findings.
  - `ref` in the table is cut to 12 code points, not UTF-16 units.
- [ ] **Step 6: Run the comparison and the unit tests.** Expected: `0 mismatches`, all pass. Each accepted difference has a heading and one fixture whose result does not depend on the machine.
- [ ] **Step 7: Run the real workflow step.** `tests/gate_shadow.py` reads the `run` text of the step `Evaluate gate` from `.github/workflows/validate.yml` and executes it with `bash` twice, with the Python command and with the `ci-kit` on `PATH`. It compares the exit code, stdout, stderr and the summary for: all jobs green, a failed Java test, a failed `plan` with empty `ENABLED`, `PLAN_CODES` and `TEMPLATE_COMMITS`, and no `jobs.json`. Like the other shadow scripts it prints `::warning` on a difference. Add it to `SHADOWS`.
- [ ] **Step 8: Run everything** and commit as `chore(cli): port the validate gate`: `pnpm test`, the full comparison, `shadow_commands.py`, `python scripts/validate.py --static --skip-suites` on a clean clone, `actionlint`.

## After this plan

The switch of `validate.yml` needs the first `cli-vX.Y.Z` release and the pin file, like the switches of wave 1. All of them share one plan, and the owner starts it. `validate.yml` decides whether consumer pull requests can merge, so its switch first runs both commands side by side and reports a difference as a warning.
