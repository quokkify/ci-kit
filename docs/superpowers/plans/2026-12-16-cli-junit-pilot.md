# CLI and JUnit pilot implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prove that a typed command can produce the same JUnit results locally and under GitHub Actions, then demonstrate that an independently developed reporter needs no edits to Core.

**Architecture:** The first comparison uses the unchanged Python collector behind a private adapter. A second comparison replaces it with a Node collector only if the existing input and filesystem protections hold. The original Action remains the oracle and sole production entry point.

**Tech stack:** Node 24, TypeScript strict ESM, pnpm workspaces, Turborepo, Commander, Node test runner and the existing Python 3.12 test environment with PyYAML. See [tool research](../../research/cli-toolchain.md).

**Spec:** [CLI platform design](../specs/2026-12-16-cli-platform-design.md). See the [decision record](../../decisions/cli-platform.md) for the scope of each gate. Proposed work only.

## Global constraints

Use focused branches into dev following [Contributing](../../../CONTRIBUTING.md). Use separate clean checkouts for existing validation and the Node install. All new packages stay private. No changes to the shipped Python entry point, Action, generated templates, release files, required checks, consumer pins or global PATH. No network during aggregation. Run checks in the remote PR workflow, respecting repository execution rules. The commands below specify future job steps. Capture the failure on the test-only revision before the fix. Never promote a red revision.

## File and dependency map

| Proposed path | Purpose |
| --- | --- |
| Root package.json, pnpm-workspace.yaml, pnpm-lock.yaml, turbo.json, tsconfig.base.json | Private workspace, pinned toolchain and reproducible build |
| packages/plugin-api/src/index.ts | Generic contracts, zero runtime dependencies |
| packages/core/src/registry.ts and run.ts | Validation, single-command execution and required output status |
| packages/cli/src/main.ts | Argument parsing and composition, emitted as packages/cli/dist/main.js |
| plugins/builtin/junit/src/ | Options, bridge, validation, renderers and later the independent collector |
| providers/github/src/files.ts | Explicit append-only destinations |
| tests/cli/ | Differential driver, standalone reporter and CLI acceptance cases |
| .github/workflows/cli-pilot.yml | Isolated read-only comparison on hosted Linux and macOS |

Use package-local build scripts, emitted JavaScript and tests under each package's `test/*.test.mjs`. Root `pnpm build` builds dependencies first. Root `pnpm test` runs package tests against built output. Root `pnpm parity` runs the uncached differential driver. Each task ends with a reviewable commit. A task may share a PR with its prerequisite.

## P0 · First feasibility decision

- [ ] Before allocating work to an independent parser, compare [Node 24 file opening](https://nodejs.org/docs/latest-v24.x/api/fs.html) with the collector’s descriptor-relative directory walk. The documented `fsPromises.open(path, flags, mode)` has no directory-descriptor argument. Record a platform-specific safety argument or mark the native port blocked. A passing stress test alone cannot establish equivalence.
- [ ] Require Node 24 on Linux x64 and macOS arm64, plus Node 26 on Linux x64. Gate B allows JavaScript dependencies only, with no Python, native addon, helper binary or install-time compiler. If blocked, PRs 1–3 can still test the host. Stop before PR 4 and review a reduced reporting-only scope.

## PR 1 · Lock down the reference

- [ ] Read [the Action](../../../actions/junit-step-summary/action.yml), [collector](../../../actions/junit-step-summary/junit_step_summary.py), [11 existing tests](../../../tests/test_composite_actions.py#L624) and [escaping regression](../../../tests/test_workflow_command_escaping.py#L23). Record the baseline SHA and Python patch version.
- [ ] Add `tests/cli/compare_junit.py` with `compare_case(case: Case, candidate: list[str]) -> None`. Build two equivalent fresh fixture trees, normalize only temporary root prefixes and use fresh output files per invocation. Compare status, parsed key set, exact string values, summary bytes including final newline, warning kind and escaped diagnostics. On failure report case and field without raw untrusted output.
- [ ] Add `tests/cli/test_compare.py`. Use a fake candidate that mutates a single counter, one that adds a newline and one that silently succeeds on invalid input. Assert each mismatch fails the driver. Implement comparison only after these tests fail. Use Python twice as the positive control.
- [ ] Run `python -m unittest discover -s tests/cli -p test_compare.py` and `python tests/cli/compare_junit.py --self-check`. Require zero exit, positive case count and all negative controls caught. Include the isolated PR-only Python comparison job in this commit. The [legacy suite discovery](../../../scripts/run_test_suites.py) searches only the top level of tests, so invoke the nested pilot suite explicitly.

| Input family | Required assertion |
| --- | --- |
| Two mixed reports from the existing suite | `(files, tests, passed, failures, errors, skipped, duration, has-failures) == ("2","6","2","1","1","2","10.5","true")`, exit 0 |
| Nested namespaced suites | Counts 5/2/1/1/1 for tests/passed/failures/errors/skipped, 4s. Suite attributes take precedence over child totals |
| Optional and required missing files | Warning and zero table versus exit 2 with no writes |
| Invalid counts, extreme exponent, malformed XML, UTF-16 DTD, hostile newline in path | Exit 2, no partial result, no injected command, escaped hostile path includes `%0A` and `%25` |
| Traversal, symlink, overlap, deep folders, scan pruning | No reads outside root. De-duplicate files. Assert each original scan limit and pattern boundary |
| Legacy cwd and variant | All three mappings, missing pair, conflicting generic input and unsupported variant match the collector |
| Precision | Counts above 2^53 and summed decimal fractions preserve Python output exactly |

## PR 2 · Prove extension without engine changes

- [ ] Pin exact compatible tool versions and lock them. Configure explicit workspace paths, build outputs `dist/**`, no remote cache and no caching for comparisons or output writers. Extend the hosted PR-only pilot workflow using read-only contents, no persisted credentials, pinned Actions and no deployment. Verify clean frozen install and a second build. Keep the existing validator job independent. Add a check that a frozen install leaves tracked files unchanged. Keep pnpm store, Turbo cache and generated reports out of the legacy validation checkout.
- [ ] Specify `Plugin = { id, version, apiMajor, capabilities }` with API major 1. Use a discriminated union of command and reporter. Command `execute(input: unknown): Promise<Outcome>` returns either success with a versioned payload or a typed error with code 1 or 2. Reporter `render(result: Readonly<Success>): string` declares an accepted payload kind. Keep output destinations separate.
- [ ] Write registry tests before implementation. Assert `register(plugins: readonly Plugin[]): Registry` rejects duplicate plugin IDs, duplicate command paths, duplicate reporter IDs and unsupported API majors before any handler runs. An incompatible renderer must fail selection before execution. Build `run(request: Request, registry: Registry): Promise<RunResult>` with one invocation, immutable result and isolated rendering errors. A failed required renderer sets exit 1. Never rerun the command.
- [ ] Add a synthetic command plus two reporters. Assert `calls === 1`, both see the same frozen result and a throwing first renderer leaves the second usable. Add a test fixture importing only the API. Reject imports of concrete plugins from Core in the dependency check. Commit after `pnpm build` and `pnpm test` pass.

## PR 3 · Bridge one real command

- [ ] First run the driver against `node packages/cli/dist/main.js junit summary --format github` with absolute entry path and the fixture as workspace. Confirm failure before registering the command. Add `--format json|console|github` with console default. Unknown format or flag exits 2. Keep parity env inputs exactly as mapped by the composite Action. Add local `--paths` and `--fail-on-missing` overrides. Use process cwd locally when no workspace was supplied. The private pilot takes explicit command arguments and Action environment inputs only. Configuration is outside the pilot.
- [ ] Implement `collectViaPython(input: JUnitInput): Promise<JUnitSummary>` in `bridge.ts`. Resolve the reviewed script from the built package location, never the fixture. Invoke the trusted interpreter directly with isolated Python mode, explicit arguments and a minimal allowlist of input variables. Give the child a fresh private output file outside the scanned tree. Omit the summary destination and runner credentials. Bound subprocess output and runtime, remove temp data on every exit. Keep collector escaping intact. Map optional missing output to one fixed warning on stderr. Reject malformed, truncated or oversized output before any renderer is called. Missing interpreter or timeout exits 1. An input rejection exits 2. A valid summary with failed test cases exits 0.
- [ ] In `summary.ts`, parse exactly one of each of the eight outputs. Reject duplicates, missing keys, inconsistent totals and invalid booleans. Keep counts and plain decimal duration as strings through serialization. Use arbitrary precision for validation. Map `has-failures` to a boolean in payload `junit.summary/v1`. Recompute the table from the payload in `render.ts`. Never reuse generated Markdown from Python.
- [ ] In `files.ts`, append the eight ordered output lines and table only to host-provided GitHub destinations after validation. Missing destinations follow the Python behavior. Test appending to prefilled files. JSON mode emits a single parseable document, diagnostics go to stderr, neither JSON nor console writes runner files. Add assertions for escaping, exact title suffix and warning handling.
- [ ] Run `pnpm build`, `pnpm test`, `pnpm parity` on the P0 matrix in isolated jobs. Keep required legacy checks green on the same SHA. Commit and attach a sanitized result table with tool versions, case count, mismatches and median elapsed time over five warm repeats per implementation. The bridge measures integration overhead only.

**Gate A.** Follow the [external reporter contract](../specs/2026-12-16-cli-platform-design.md#gate-a). Require zero unexplained differences, zero changes to Core to add the real JUnit plugin and a test-only third-party renderer, and no mutations outside declared output paths. Record any interface revisions and repeat the extension check on a frozen API. If it fails, simplify the contract before adding features. A passing bridge proves composition only.

## PR 4 · Decide whether the Node port is safe

- [ ] Before porting XML, write boundary tests for directory replacement during traversal, symlink swaps, nonregular files, duplicate globs, total bytes and bounded reads. Review [the existing descriptor-relative walk](../../../actions/junit-step-summary/junit_step_summary.py#L237). Document how each guarantee survives concurrent modification. A string prefix or a realpath check followed by a separate path open is insufficient.
- [ ] If an equivalent safe reader cannot be demonstrated, stop the drop-in replacement. Keep the original trusted collector or narrow the prototype to immutable staged inputs. Record the missing guarantee. Do not market the narrower version as Action-compatible.
- [ ] Otherwise implement `collectNative(input: JUnitInput): Promise<JUnitSummary>` behind the same contract with separate `scan.ts`, `xml.ts` and `decimal.ts`. Qualify the parser against malformed encodings, DTD rejection, bounded nesting and total precedence before adoption. Match the collector's actual decimal policy. Add deterministic differential cases with recorded seeds. No automatic fallback to Python.
- [ ] Repeat all three checks with both collectors and run the compiled candidate alone in a Node-only environment against captured expected results. Include a clean packed-artifact import test outside the workspace. Confirm the old metadata test still requires Python for the shipped Action. Commit only the bounded candidate or the documented decision to stop.

**Gate B for a proposed Action replacement only.** Require a clean Node-only run, parity for every fixture and no weaker containment, then compare setup cost, cold start, five warm runs, memory and installed bytes on the same runner. Record regressions and their justification. Stop promotion for any safety regression or an unexplained doubling of median execution time on a representative corpus. The timing threshold is a proposed investigation trigger. No automatic release follows.

## Pilot evidence sheet

Record one row per platform and implementation. Attach machine-readable comparisons to the PR. Keep raw XML and arbitrary child output out of PR comments.

| Evidence | Required record |
| --- | --- |
| Identity | Source SHA, job URL, OS and architecture, Python and Node versions, lock digest, corpus revision |
| Correctness | Cases run, diverging fields, negative controls caught, protected-path reads, exit mismatches |
| Extensibility | Diff of core and API after the independent reporter, imports from private modules, required dependency additions |
| Cost | Install time, installed bytes, cold time, median of five warm runs, peak memory on a fixed corpus of 100 XML files with 100 passing cases per file |
| Decision | Continue, narrow or stop, with a named reviewer and links to the unresolved differences |

Measure equivalent input trees in alternating order on the same runner. Time each process from launch to exit, exclude fixture creation and report install time separately. Record the first run after setup as cold without claiming an empty OS cache. Compare Python, the bridge and the independent collector separately. For the last one run the oracle in the comparison job and copy only fixtures and expected results to the independent runtime check.

## Review focus and rollback

Watch for false positives from reusing Python output, counting assertion failures as process failures, silent precision loss, dependency directories changing legacy validation and checking a path before a racing file swap. PRs 1–4 cover these respectively through mutated controls, mixed reports, exact output, separate clean jobs and concurrent path tests. If the experiment fails, disable the isolated comparison and revert the affected PRs in reverse order. No published tag, workflow pin, package or consumer needs restoration during the pilot.
