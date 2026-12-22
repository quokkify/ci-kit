# TypeScript CLI Wave 2: `gate` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port `ci-kit gate` from Python to TypeScript and compare both in ci-kit's own CI.

**Architecture:** `gate` is a plugin of its own with the kind `gate/v1` and one reporter per output, like `junit summary`. The decision host does not fit: `gate` prints a Markdown table, writes annotations and appends to the job summary. The comparison harness from wave 1 learns environment variables and output files.

**Tech Stack:** TypeScript 5.9.3, Node.js 24 or later, commander 14.0.2, `node --test`, Python `unittest`. No new dependency.

**Spec:** [CLI decisions](../../decisions/cli-platform.md#how-the-migration-works) and [roadmap item T2](2026-12-16-cli-next-steps-roadmap.md#t2--gate-then-plan).

## What TypeScript buys here

The `gate` job of `validate.yml` runs in every consumer pull request. It checks out ci-kit and installs it with pip, Copier included, to turn two JSON values into a table. In one recent run of each of six public repositories the job took 14 to 29 seconds, and the installation took 8 to 13 of them. After the switch the job needs one verified file. The rules themselves (126 lines) get no shorter.

`tools/ci_kit/gate.py` can be deleted after the switch: only `cli.py` and two test files import it. The table of modules and their jobs then exists in `modules.py` and in `gate.ts`. An older pinned gate would not know a new module and would fail every consumer that enables it, so the switch adds a check that compares `modules.py` with the table in the pinned file.

## Why `plan` is not in this plan

The owner decides first. `plan.py` cannot be deleted after a switch while Copier stays: `add`, `update` and `doctor` need its `build_plan`, and all three render modules with Copier. The other importers are no obstacle. `drift.py` and `scripts/update_copier_fleet.py` use a few small definitions, and `codeql.py` goes away with its own switch.

A port has one more risk than `gate`. `plan` reads YAML with PyYAML, which follows YAML 1.1: `yes` is true, `010` is 8 and `1:30` is 90. Another parser could change matrix values. It also needs a schema validator in the bundle, whose error texts differ.

| Option | Gain | Cost |
| --- | --- | --- |
| **A. Move `plan` to T5**, next to the Copier decision. T2 is `gate` only | T3 and T4 can start after `gate`. No rule exists twice | The `plan` job keeps installing ci-kit with pip (7 to 19 seconds in 16 public repositories) |
| **B. Port `plan --no-drift` now**, and move the drift check to a parallel Python job that `gate` also needs | Language jobs no longer wait for pip | `build_plan` exists twice until T5. A drift finding no longer stops the language jobs |
| **C. Port all of `plan` now** and call Copier from TypeScript | One entry point for the workflow | As B, and the `plan` job still needs Python and Copier |

**Recommendation: A**, because the owner wants no long period with two implementations. B is worth a second look at T5: it shortens every consumer's `Validate` run. The roadmap changes after the decision. As written, T3 and T4 wait for all of T2, so leaving `plan` open would block them.

## Global Constraints

- The Python command is the reference: same stdout bytes, same stderr bytes, same exit code, same bytes appended to `--summary`. Each accepted difference is a heading in `plugins/builtin/decisions/known-differences/gate.md`.
- `gate` fails closed: no input may turn a failed, cancelled, missing or unreadable result into exit code 0.
- Every `gate` fixture with an accepted difference names the exit code that TypeScript must return.
- `gate` reads only its arguments, the jobs file and `GITHUB_ACTIONS`. It starts no process and uses no network.
- This pull request does not change `tools/ci_kit/**`, `tests/test_*.py`, shipped workflows or Actions.
- The pull request goes to `dev` with a `chore(cli): …` title and merges after green CI and a clean independent review.
- Never write an absolute home path in a tracked file. `scripts/validate.py` rejects it.

## Review Focus

1. An enabled module or a job called `constructor`, `toString` or `__proto__`: treated as any unknown name, never found on an object prototype.
2. `needs` without the job of an enabled module: `skipped`, exit 1, as in Python.
3. A step name with `|`, a line feed, `%` or `::`: one table cell and one annotation. As in Python, a carriage return stays in the cell and `result` is not escaped.
4. A jobs file that is missing, truncated, not UTF-8 or of another shape: the category is `unknown` and the decision does not change.
5. A `--summary` path that cannot be written: exit 1, the table is still on stdout, and no annotation follows.

## File Structure

| File | Responsibility |
| --- | --- |
| `plugins/builtin/decisions/src/gate.ts` | Rules, the table, the findings and `gatePlugin` |
| `packages/cli/src/gate.ts` | Options, reading the jobs file, writing stdout, stderr and the summary |
| `packages/cli/src/main.ts` | Register the command |
| `tests/cli/compare_commands.py` | `Case` gets `env`, `files` and `code` |
| `tests/cli/commands/gate.py` | Fixtures |
| `tests/gate_shadow.py` | Run the real workflow step with both commands |
| `plugins/builtin/decisions/known-differences/gate.md` | Accepted differences |
| `plugins/builtin/decisions/known-differences/common.md` | `gate` has no `--format`, so "every TypeScript command" is no longer true |

---

### Task 1: Port `gate`

**Files:** as in the table above, plus `plugins/builtin/decisions/test/gate.test.mjs`, `packages/cli/test/gate.test.mjs`, `tests/cli/test_compare_commands.py` and two paths in `.github/workflows/cli-pilot.yml`: `.github/workflows/validate.yml` and `tests/test_ci_kit_gate.py`.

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

- [ ] **Step 1: Extend the harness, test first.** `Case` gets three fields:
  - `env: Mapping[str, str] = field(default_factory=dict)`, added to the environment of both sides;
  - `files: tuple[str, ...] = ()`, paths below the fixture whose bytes are part of the comparison, also for a case with a `difference`. A command may append to such a file. So only when `files` is set, the harness runs the reference, reads the files, empties the directory, builds the fixture again and runs the candidate. Other cases must not be built twice: the CodeQL fixtures create new commits each time;
  - `code: int | None = None`, the exit code the candidate must return. Without it a case with a `difference` accepts a candidate that wrongly passes.

  In `test_compare_commands.py` these candidates must fail: one that writes another byte to the file, one that does not create it, and one that exits with 0 where `code` is 1.
- [ ] **Step 2: Write the fixtures** in `tests/cli/commands/gate.py`:
  - every module of `MODULES` with each result of `RESULT_LABELS`, plus `neutral`, a missing job, a job without `result` and a `result` that is not a string. Take the names from `ci_kit.gate` and `ci_kit.modules`, so a new module without a TypeScript counterpart fails;
  - every name in `TOOLKIT_STEPS` as the failing step, and one project step;
  - each scenario of `tests/test_ci_kit_gate.py`, with its literal input;
  - each of these runs with `GITHUB_ACTIONS` unset and set to `true`, and with `--summary` naming a file that already has text;
  - the five inputs of Review Focus;
  - `--summary ""` (nothing is written), `--jobs-file ""`, an empty template commit (an empty cell, not `-`), and a first matching failed job without a failed step (`unknown`, even if a later job has one);
  - at least 1,000 generated inputs with a fixed seed: 0 to 6 modules, all results, 0 to 8 jobs with nested names (`ci / java (App) / test (core)`), step numbers out of order and missing, plan codes and template commits.
- [ ] **Step 3: Run them.** `python tests/cli/compare_commands.py --command gate`. Expected: `gate: not a registered command of the candidate`.
- [ ] **Step 4: Write the unit tests** in `gate.test.mjs` with the literal expected tables, findings and exit codes of `tests/test_ci_kit_gate.py`. They stay after Python is gone.
- [ ] **Step 5: Implement.** Decisions the tests do not fix:
  - Keep modules, toolkit steps and result labels in a `Map` or `Set`. Read `needs` and `templateCommits` with `Object.hasOwn`.
  - Check the arguments in Python's order: `--enabled` and `--needs` as JSON, then their types, then `--plan-codes` and `--template-commits` as JSON, then their types. Each problem is a `Failure` with code 1 and Python's sentence. The reason after `is not valid JSON:` is the one of `JSON.parse`, an accepted difference.
  - Decode the jobs file as strict UTF-8 without removing a byte order mark, like `readJson` in the `pr-contract` port. It is valid when it is a list of objects, or an object with such a list under `jobs`, and in every job `name` is a string, `steps` is absent, null or a list of objects, and in every step `name` is a string and `number` is absent or a number. Anything else makes the whole file unreadable, and every category is `unknown`. Python answers some of these files differently or crashes. That is one accepted difference, and it never changes a result into a pass.
  - Refuse output that is not well-formed Unicode (`isWellFormed()`) with exit 1. Python fails on it too, with a traceback.
  - List three more differences with their exit codes. An integer of more than 4,300 digits and very deep nesting fail in Python and are accepted by `JSON.parse`. `NaN` is accepted by Python and refused by `JSON.parse`. Very deep nesting gets no fixture, because the limit depends on the machine.
  - The CLI writes stdout, then the summary, then the findings. If the summary fails, it writes `ci-kit gate: cannot write --summary <path>: <reason>` to stderr, exits with 1 and writes no findings. The reason is the one of Node.js, an accepted difference. Its fixture uses a missing parent directory, which gives the same error on every system.
  - `ref` in the table is cut to 12 code points, not UTF-16 units.
- [ ] **Step 6: Run the comparison and the unit tests.** Expected: `0 mismatches`, all pass. Each accepted difference has a heading and one fixture whose result does not depend on the machine.
- [ ] **Step 7: Run the real workflow step.** `tests/gate_shadow.py` reads the `run` text of the step `Evaluate gate` from `.github/workflows/validate.yml` and executes it with `bash` twice: once with a shim named `ci-kit` for the Python command first on `PATH`, once with the `ci-kit` that is already there. Both runs have `GITHUB_ACTIONS=true` and a summary file of their own. It compares the exit code, stdout, stderr and the summary for: all jobs green, a failed Java test, a failed `plan` with empty `ENABLED`, `PLAN_CODES` and `TEMPLATE_COMMITS`, and no `jobs.json`. Like the other shadow scripts it prints `::warning` on a difference. Add it to `SHADOWS`.
- [ ] **Step 8: Run everything** and commit as `chore(cli): port the validate gate`: `pnpm test`, the full comparison, `shadow_commands.py`, `python scripts/validate.py --static --skip-suites` on a clean clone, `actionlint`.

## After this plan

The switch of `validate.yml` needs the first `cli-vX.Y.Z` release and the pin file, like the switches of wave 1. All of them share one plan, and the owner starts it. `validate.yml` decides whether consumer pull requests can merge, so its switch first runs both commands side by side and reports a difference as a warning.
