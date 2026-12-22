# CLI Next Steps Roadmap

**Goal:** Move the CLI from Python to TypeScript one command at a time (track T). Two earlier tracks continue behind it:

- track P moved the next workflow decisions from YAML into the Python CLI on `dev`. Its open items now finish in TypeScript;
- track C tests, in one real consumer, whether the single-file Node JUnit bundle can replace a delivery step. The shipped JUnit Action does not change.

**Changed on 22 December 2026.** The owner decided to migrate everything except Copier without waiting for the canary to finish. Track T was added. P4, P5, the scope limits and the open records below were updated to match. The migration rules are in the [CLI decisions](../../decisions/cli-platform.md#how-the-migration-works).

**Inputs:**

- the [CLI decisions](../../decisions/cli-platform.md), changed on 22 December 2026;
- the [YAML logic inventory](../../research/yaml-logic-inventory.md);
- the delivery experiment in [#685](https://github.com/quokkify/ci-kit/pull/685);
- the Gate B walk research and harness, `docs/research/node-dirfd.md` in [#688](https://github.com/quokkify/ci-kit/pull/688).

This document is a roadmap, not a task-by-task plan. Each item gets its own plan in `docs/superpowers/plans/` when its entry gate is met. Item C2 gets a design spec in `docs/superpowers/specs/` before any plan. This roadmap fixes the order, the entry gates, the exit checks and what stays out of scope.

## Where things stand on 16 December 2026

- **`dev`:** the merged work, none of it released yet:
  - [#684](https://github.com/quokkify/ci-kit/pull/684) compares CodeQL language selection between the CLI and the automatic workflow, in shadow mode;
  - [#686](https://github.com/quokkify/ci-kit/pull/686) ranks the remaining YAML decisions;
  - [#687](https://github.com/quokkify/ci-kit/pull/687) adds `ci-kit pr-contract`. Its shadow comparison runs only in ci-kit's own validation (27 fixtures and the toolkit PR).
- **Pilot branch `feat/cli-junit-pilot`** ([#680](https://github.com/quokkify/ci-kit/pull/680), Draft):
  - the Node JUnit collector, built as one ESM file that needs no Python ([#689](https://github.com/quokkify/ci-kit/pull/689)). Parity with the Python collector is on results; [`known-differences.md`](https://github.com/quokkify/ci-kit/blob/feat/cli-junit-pilot/plugins/builtin/junit/known-differences.md) lists the accepted differences;
  - the corrected Gate B decision and its stress harness on x64, arm64 and macOS runners (#688).
- **Still Draft:** [#681](https://github.com/quokkify/ci-kit/pull/681) (plan snapshot export) and #685 (delivery experiment).

## Status on 22 December 2026

- **Track P:** P1, P2 and P3 are done. ci-kit 5.1.0 and 5.2.0 are released. P4 and P5 continue as track T items.
- **Track C:** C0–C3 are done. The shadow step of C4 is merged in `path-of-exile-starter`, and C4 is collecting runs.
- **Track T:** T0 is done (#680). The four T1 ports are in `dev` (#716, #719, #720, #721), and `pr-contract.yml` is generated from TypeScript (#722). The [switch plan](2026-12-22-cli-ts-switches.md) proposes generated steps for `gate` and `codeql-languages`, so they do not wait for a CLI release. No workflow calls the other two T1 commands. T2 is in progress.

## Order at a glance

| Item                                     | Track | Can start                                                           | Runs in parallel with |
| ---------------------------------------- | ----- | ------------------------------------------------------------------- | --------------------- |
| T0 · Bring the pilot into `dev`          | T     | now                                                                 | everything            |
| T1 · Read-only commands                  | T     | plan now, merge after T0                                            | C items               |
| T2 · `gate`                              | T     | after the T1 ports merge                                            | C items               |
| T3 · Assess the helper scripts           | T     | after the T2 port merges                                            | T4                    |
| T4 · `release`                           | T     | after the T2 port merges and a rehearsal in `ci-kit-sandbox-release` | T3                    |
| T5 · Decide on Copier and `plan`         | T     | after T4                                                            | —                     |
| P1 · Release ci-kit                      | P     | now (owner)                                                         | everything            |
| P2 · Java build tool                     | P     | now                                                                 | C items               |
| P3 · Node package manager preview        | P     | after P2 merges                                                     | C items               |
| P4 · Generate `pr-contract` from the CLI | P     | moved to T1                                                         | —                     |
| P5 · CodeQL selection switch             | P     | moved to T1; switches after one clean release with the comparison   | —                     |
| C0 · Record the canary decision          | C     | now                                                                 | P items               |
| C1 · Differential parity fuzzing         | C     | now                                                                 | P items, C0           |
| C2 · Canary design spec                  | C     | now                                                                 | P items, C1           |
| C3 · Build and publish the asset         | C     | after C0 merges, C1 passes its exit check and the owner approves C2 | P items               |
| C4 · Shadow run in one consumer          | C     | after C3 release                                                    | P items               |
| C5 · Decide                              | C     | after C4 exit check                                                 | —                     |

## Rules for every item

- **One branch, one PR.** Each item is one branch and one PR. Two items run in parallel only when they touch disjoint files. P2 and P3 edit `tools/ci_kit/cli.py` and the shadow steps in `validate-toolkit.yml`, and P4 edits `scripts/validate.py` and the workflows those shadow steps compare against, so only one of them is open at a time, in that order.
- **Shadow before switch.** A change to a consumer-facing workflow first runs in shadow mode. The new path runs next to the old one, reports any difference as a warning and never changes the job result. Switching over is a separate PR that merges only after the item's exit check. In P4 the generation PR is that switch, so it may wait as a Draft until then. A **release cycle** is the time from one tagged ci-kit release to the next. Counting starts with the first release that contains the shadow step.
- **Independent review.** The author of a change does not approve it. A change that walks directories or parses untrusted reports also gets an adversarial check: the node-dirfd harness, or a differential fuzz run like C1.
- **Owner actions.** PRs open as Draft. The owner merges #680, every switch from Python to TypeScript and every consumer PR, and decides on releases. Any other PR into `dev` can be marked ready and merged once CI is green and an independent review is clean.
- **Untouched by default.** Unless an item says so explicitly, nothing here changes:
  - the JUnit Action or its README guarantee;
  - the release branch model;
  - the fleet, Copier, permissions or rulesets.

  An item that needs one of these changes names it in its plan, and the owner approves it before work starts.

## Track T · Move the CLI to TypeScript

Every item follows the [migration rules](../../decisions/cli-platform.md#how-the-migration-works). Each command takes three pull requests: the port with its shadow comparison in ci-kit's own CI, the switch, and the removal of the Python version after the switch.

### T0 · Bring the pilot into `dev`

**Work:** merge `dev` into `feat/cli-junit-pilot`, record the decisions, and prove that the TypeScript packages leave `validate.py`, the release dry run and the rendered template unchanged.

**Exit:** the owner merges #680. The branch `feat/cli-junit-pilot` must survive that merge, because canary releases are built from it.

### T1 · Read-only commands

**Work:** port `node-package-manager`, `java-build-tool`, `codeql-languages` and `pr-contract`. The wave gets its own plan in `docs/superpowers/plans/`.

- `node-package-manager` replaces the hand-ported node-semver code with the library itself.
- `pr-contract` generates its workflow from the TypeScript rules instead of the Python module. #722 did this, and #702 is closed.
- The switch of `codeql-languages` waits for one release with the comparison, without a difference, because it changes what consumers run. No gate applies to `java-build-tool` and `node-package-manager`, which no consumer workflow calls.

**Exit:** each command matches its Python version on every fixture, runs in shadow in ci-kit's CI, and has an open switch pull request.

### T2 · `gate`

**Work:** port `gate`. See the [wave 2 plan](2026-12-22-cli-ts-wave-2-gate.md).

**Switch:** the [switch plan](2026-12-22-cli-ts-switches.md) generates the rules into the step of `validate.yml`. No release runs it in shadow mode first. Instead, `tests/test_gate_step.py` runs the generated step in the required tests, also with each of its rules broken, `cli-pilot.yml` runs it on the Node.js of the runner images, and a replay gives Python and the step the inputs of real public jobs.

**Exit:** as for T1.

### T3 · Assess the helper scripts

**Work:** list what in `scripts/` is worth porting, with size, callers and tests. Scripts that work through Copier are out.

**Exit:** the owner picks what to port.

### T4 · `release`

**Work:** port the release commands (about 2,600 lines of Python) and the notes renderer `scripts/enrich_release_notes.py` (917 lines) that they use. The [wave 3 plan](2026-12-22-cli-ts-wave-3-release.md) has the order, the comparison and the way back, and first asks the owner whether to port now or together with T5. Rehearse cut, refresh, guard, tag and back-merge in `ci-kit-sandbox-release` before ci-kit uses them.

**Exit:** a full rehearsal, then the owner approves the switch.

### T5 · Decide on Copier and `plan`

**Work:** `plan` moved here from T2 on 22 December 2026 by the owner's decision. `add`, `update` and `doctor` need its Python code while Copier stays, so a port before this decision would leave two implementations. The [wave 2 plan](2026-12-22-cli-ts-wave-2-gate.md#why-plan-is-not-in-this-plan) lists the options and their costs. A port starts from the version 1 snapshot in #681.

**Exit:** the owner decides, with evidence from the ports and the [projen comparison](../../research/projen-vs-copier.md).

## Track P · Python CLI on `dev`

### P1 · Release ci-kit

**Who:** the owner. Running `Release` on `dev` cuts `release/X.Y.Z` and opens a pull request into `main`; merging that pull request tags the release (see [versioning](../../versioning.md)).

**Why first:** the shadow steps collect evidence only once consumers run the released workflows. P4 and P5 depend on it.

**Exit:**

- the release tag exists and fleet update PRs are open;
- the CodeQL shadow comparison from #684 runs in consumer pull requests.

### P2 · One Java build-tool answer for the CLI and YAML

**Problem:** the two implementations disagree when a repository has no build markers:

- `_java_build_tool` in [`test_modules.py`](../../../tools/ci_kit/test_modules.py) returns `gradle`;
- the build-tool step in [`java-ci.yml`](../../../.github/workflows/java-ci.yml), together with its two copies, exits 2.

The inventory ranks this second.

**Work:**

1. Use the git history to decide whether the Gradle default for Allure paths is deliberate.
2. Add a CLI preview that returns the YAML's answer for these cases:
   - Maven only;
   - Gradle only;
   - both;
   - neither;
   - a wrapper without a build file.
3. Compare the preview with the YAML on fixtures in `validate-toolkit.yml`, as #687 does.

**Exit:**

- the preview and the YAML agree on every fixture;
- the `_java_build_tool` default is either fixed or documented as intentional with a test that pins it.

### P3 · Node package-manager preview

**Scope:** inventory rank 3: `node-ci.yml` and its copies in `actions/setup-node`.

**Work:** return the selected manager, version and install strategy without running any script. Keep the inventory's order: pnpm, then Yarn, then npm, then the custom installer fallback. Tool activation and cache probing stay in CI.

**Exit:** the preview and the YAML agree on fixtures covering each lockfile, each `packageManager` field and the override inputs.

### P4 · Generate the `pr-contract` check from the CLI module

**Superseded on 22 December 2026 by T1.** The text below records the Python plan and its constraints, which still hold for the TypeScript version.

**Decision:** on 17 December 2026 the owner chose generation. The inline Python in [`pr-contract.yml`](../../../.github/workflows/pr-contract.yml) is generated from [`tools/ci_kit/pr_contract.py`](../../../tools/ci_kit/pr_contract.py). Consumers keep the job they have: no checkout, token or installer is added. That is the constraint the [inventory](../../research/yaml-logic-inventory.md#first-pr--compare-pr-feedback-in-shadow-mode) set for this path.

**Shadow:** the comparison from #687 already replays the reference fixtures and each ci-kit pull request against the CLI in `validate-toolkit.yml`. It is the shadow for this item.

**Work:**

1. A generator renders the module into the `run:` block of `pr-contract.yml`. The rendered code uses only the standard library, like the inline code today. The module imports only `re` and `typing`, so nothing else needs inlining.
2. `validate.py` fails when the workflow differs from the generator's output.
3. The generated check keeps fork isolation, the escaped annotations and the warning semantics that the inventory notes, and passes the existing `pr-contract` fixtures.

**Exit:** the #687 comparison reports no difference for two release cycles, counted from P1. The generator can be written earlier and wait as a Draft PR.

**Switch:** merging the generation PR replaces the hand-written inline Python. No consumer pull request changes.

### P5 · Switch CodeQL language selection to the CLI

**Superseded on 22 December 2026 by T1.** The switch goes straight to the TypeScript command. Its entry gate stays.

**Entry:** one release with the comparison, with no shadow warning from the consumers that use automatic selection.

**Work:** replace the YAML selection with the CLI result. Reverting the PR is the rollback.

**Exit:** after the switch, consumer CodeQL runs analyze the same languages as before it.

## Track C · ESM canary for JUnit

**Owner decision, 16 December 2026.** Publish the single ESM file as a GitHub Release asset together with its SHA-256, and run it in shadow mode in one consumer. The JUnit Action stays Python and unchanged. This widens the ADR, which said that reopening the TypeScript track does not authorize publication.

### C0 · Record the decision

**Work:** a pull request into `feat/cli-junit-pilot`, as #688 and #689 were:

- In `docs/decisions/cli-platform.md`, rewrite the three statements that forbid the canary:
  - the status line, "Nothing is published and releases do not change";
  - the end of "When to resume", "Reopening the track does not authorize … publication";
  - ADR 04, "Keep packages private".

  Replace them with the canary scope: one release asset and its digest, one consumer, shadow mode only, and no Action replacement.

- Bring `docs/roadmap/cli-platform.md` in line with the ADR. It still says P3–P8 are paused, and its P5 row says JUnit requires Python, which stopped being true with #689.

**Exit:** the owner merges the pull request. No publishing work (C3) starts before that.

### C1 · Differential parity fuzzing

**Work:**

1. Generate JUnit reports and run each one through both collectors. Cover:
   - encodings and byte order marks;
   - DTD text inside CDATA;
   - malformed XML;
   - large counts and decimal times;
   - nested directories and names that are not valid UTF-8.
2. Fix every mismatch in outputs or in the accept-or-reject decision, or add it to `known-differences.md`.

**Exit:** 10,000 generated cases with no unexplained difference.

### C2 · Canary design spec

The spec must settle these questions:

1. **Channel.** The pilot is not on `dev`, and `release-tag.yml` creates releases from `main` with no assets. There are two options:
   - (a) move the pilot's `packages/` and `plugins/` to `dev` and attach the asset in the tag job, which changes the release flow;
   - (b) cut a separate pre-release, with its own tag namespace, from the pilot branch, which leaves the release flow alone. This option may need a tag ruleset change, which the owner approves.

   Either way, the canary release must not become the repository's `latest` release. Renovate and the fleet update must not offer it to consumers.

2. **Version and name.** The version equals the tag, and the asset name carries the version. There is no mutable `latest`.
3. **Verification.** The consumer pins the digest in its own repository, so the digest does not come from the same page as the file. The spec says how the pin moves to a new canary build: by hand in a consumer pull request, or by an update bot. Build provenance attestation is optional.
4. **Reproducibility.** A rebuild from the tagged commit in CI must match the uploaded asset byte for byte. Two builds on one machine already match; builds on different operating systems have not been compared.
5. **Consumer.** Choose between `car-service-platform` and `path-of-exile-starter`, which both call `junit-step-summary` at v5.0.0 on `ubuntu-latest`. Prefer the one with more JUnit report runs per week and more varied reports.
6. **Success and rollback.** Set the number of shadow runs that count as success and how long the shadow stays. The proposed default is 30 runs and at least two weeks, whichever comes later. Rollback is removing the shadow step.

**Exit:** the owner approves the spec.

### C3 · Build and publish the asset

**Work:** implement the C2 spec:

- `--version` output that names the build commit and the digest;
- the reproducibility check;
- the release step and its docs.

**Estimate:** the delivery research estimated 3–5 working days. That estimate assumed the Python bridge, which #689 removed, so this part is now smaller.

### C4 · Shadow run in one consumer

**Work:** in the consumer's test workflow:

1. Download the pinned asset and check its SHA-256 against the pinned value.
2. Run it on the same reports as the Action.
3. Compare counts and outputs, and warn on any difference. The job result never changes.

**Exit:** the C2 number of runs with no difference.

### C5 · Decide

The owner chooses one of two outcomes:

- stop and record the result;
- propose a JavaScript Action that replaces the Python one. That needs a new ADR covering the README guarantee, the Gate B evidence and macOS support.

## Out of scope

- Replacing the JUnit Action or editing its README guarantee (C5 can only propose it).
- Named scripts, parallel groups, lifecycle hooks and TypeScript configuration (ADR 02 and 03).
- Leaving Copier without a three-way merge for editable managed files (ADR 05).
- Copier itself, and everything that works through it: `add`, `update`, `drift` and the fleet scripts (T5 decides).
- Publishing to npm.

## Open records

- #681 stays Draft and feeds T5. #685 stays Draft as a record.
