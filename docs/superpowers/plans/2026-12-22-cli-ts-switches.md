# TypeScript CLI Switches and First Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Consumers run the TypeScript version of `gate` and `codeql-languages`. Then the Python versions of all commands ported in waves 1 and 2 are deleted.

**Architecture:** Both rules are generated into their workflow step, as [#722](https://github.com/quokkify/ci-kit/pull/722) did for `pr-contract.yml`. This needs no download, no pin and no CLI release. The first `cli-v*` release is planned in [part B](#part-b--the-first-cli-release) and waits for a command that needs it.

**Tech Stack:** TypeScript 5.9.3, esbuild, the Node.js of the runner image, Python `unittest`. No new dependency.

**Spec:** [CLI decisions](../../decisions/cli-platform.md#how-the-migration-works) and [roadmap track T](2026-12-16-cli-next-steps-roadmap.md#track-t--move-the-cli-to-typescript).

## The answer first

**The first CLI release does not pay for the commands of waves 1 and 2.** Only two of the five commands run in a shipped workflow, each in one step. Both ways save about the same time. A generated step does it without a second release process.

| | Generated step (recommended) | Downloaded file |
| --- | --- | --- |
| `gate` job, median 17 s today | 12 s less: toolkit checkout, Python and pip go | About 11 s less. Address and SHA-256 can stand in the step, so it needs no checkout either |
| Needed before the first switch | A generator that covers three workflows | Release workflow, ruleset, tag, download step |
| New way to fail | The Node.js of the runner image, which changes without a ci-kit release | The same, and GitHub's release download |
| A fix for one command | Changes its step. A change to shared code (`python-text.ts`, `decision.ts`, the generator) can change several steps | A new file with all commands. Each step moves to it when its checksum changes |
| New module | `modules.py` and the step change in one commit | A CLI release first, then the checksum |
| Lasting cost | About 240 generated lines in `validate.yml`, which has 228 today | Releases with their own versions, tags and ruleset |

The gate prototype has about 240 lines (9 kB) and ran from the real `validate.yml` on Node.js 22.24.0 and 26.11.1. The CodeQL script has 151 (6 kB). `pr-contract.yml` already carries one of 14 kB.

The owner chose the release file on 22 December (ADR 04), before this comparison existed. So decision 1 asks for an exception, which task 3 adds: a rule that one step needs is generated into that step.

## Who runs what today

| Command | Caller | What to do |
| --- | --- | --- |
| `gate` | `validate.yml`, job `gate`, step `Evaluate gate`. Every consumer | Switch (task 3) |
| `codeql-languages` | `codeql-analysis.yml`, job `plan`, step `shadow`. Its result is only compared. Inline Python decides | Shadow (task 2), then switch (task 5) |
| `pr-contract` | None. `pr-contract.yml` is generated since #722. Python runs only in a shadow in `validate-toolkit.yml` | Nothing to switch. Delete Python (task 7) |
| `java-build-tool`, `node-package-manager` | None. Only shadows in `validate-toolkit.yml` | Nothing to switch. Delete Python (task 7) |

A code search in the organization finds no other user. [Usage](../../usage.md) documents the last three as previews.

## What consumers notice

Measured from public runs. The two jobs: 14 to 22 December. The whole run: the newest 60 runs of each repository.

| | Sample | Median today | Goes away |
| --- | --- | --- | --- |
| `gate` job | 112 jobs, 15 repositories | 17 s | 12 s, of which pip takes 10 |
| CodeQL `plan` job, automatic selection | 45 jobs, 6 repositories | 20 s | 12 s |
| CodeQL `plan` job, explicit list | 50 jobs, 7 repositories | about 4 s | Nothing |
| Whole Validate run | 509 green first attempts | 104 s | About 12 s, because `gate` runs last |

- 11 public repositories make about 230 Validate runs a week. The gain is waiting time, not money: public runs are free, and private ones are billed in whole minutes.
- 27 packages from PyPI, 24 of them not pinned directly, leave the job that decides whether a pull request can merge.
- The `plan` job of `validate.yml` keeps its own pip installation until the Copier decision (T5).
- The step runs on the Node.js of the image: 24.24.0 on `ubuntu-latest` (26.04), 22.23.5 on 24.04. The script is built for `node20`, so it needs no `setup-node`. That step would cost a median of 2 s (242 steps, 13 s at most). Consumers cannot change the runner of these jobs.
- The texts for invalid JSON differ. The [known differences](../../../plugins/builtin/decisions/known-differences) of each command list the rest.

## How a switch is proven before consumers get it

ci-kit calls neither workflow in its own runs, and a release leaves no pause: `fleet-update` starts right after `tag-release`, beside `back-merge` (`release.yml` 91–103), and runs with `--write --auto-merge` (`copier-fleet-auto-update.yml` 120). So each switch passes four checks before its merge:

1. **The real step in the required tests.** `unit-tests` reads the script from the workflow file and runs it with literal inputs. Only this check proves the rules that real runs do not reach.
2. **Replay.** Python and TypeScript get the inputs of real public jobs. For `gate`, 650 jobs gave the same exit code, output, error output and summary in both: 530 green ones, and all 120 red ones since 7 November (86 last attempts, 34 earlier ones). The red ones have two causes: an enabled job failed (116), or `plan` failed (4). **No real job contains** a cancelled job, an enabled job that was skipped after a good plan, or a failed job that is not enabled.
3. **The runner's own Node.js.** `cli-pilot.yml`, which is not a required check, runs the step tests on `ubuntu-latest` and `ubuntu-24.04` without `setup-node`.
4. **A rehearsal in `office-sandbox`** (owner). A Draft pull request there points to the head commit of the switch pull request.

After the tag, the rollout updates three pilots one after another and requires `ci / gate` in each. A gate that fails wrongly stops at the first pilot. **A gate that passes wrongly does not stop there**, so only checks 1 and 2 protect against it.

**Way back:** one revert on `dev`, then a patch release. After Python is deleted it takes two reverts: first the deletion, then the switch.

| Step | Measured |
| --- | --- |
| ci-kit's checks on the revert | Median 4.5 minutes, 6.7 at most (15 runs) |
| Release pull request, opened to merged | 4 to 26 minutes (last 4 releases) |
| Tag to the last merged public consumer | 50 to 115 minutes (last 4 releases) |

So a full way back takes one to two and a half hours. One repository can return at once by pinning the previous tag.

## Global Constraints

- The owner merges both switches (tasks 3 and 5) and task 7, and decides on every release. Agents open Draft pull requests.
- **Owner steps** are marked. They cover releases, tags, rulesets and other repositories.
- A switch deletes no Python. The Python version and its comparison go in the next pull request, after one ci-kit release in which the switch worked: all fleet pull requests are merged, and a replay of the new jobs shows no difference.
- The switch is the last pull request before its release that touches these files, so that its revert applies cleanly. Until its Python is deleted, nothing changes the generator, `python-text.ts`, `decision.ts` or the esbuild version either, because each of them rewrites the generated blocks.
- Workflow names, inputs, job names, outputs and the `ci / gate` check do not change. No npm package, no `package.json` for consumers.
- A step script uses only Node.js built-ins and contains no `${{`.
- `gate` fails closed: every path without a verdict ends with a nonzero exit code.

## Review Focus

1. **The gate script ends without a verdict.** Without an error Node.js exits with 0, whatever the script has done. So the script sets `process.exitCode = 1` first. Its last statement sets 0, only if `ok === true`.
2. **`jobs.json` is missing or is an error page.** The verdict stays the same. Only the failing step's name is missing.
3. **The consumer has its own `package.json`, `node_modules` or `json.mjs`.** The script lives in the runner's temporary directory and loads none of them.
4. **A pull request event without a usable base commit.** CodeQL planning fails. It never trusts the pull request alone.
5. **Someone edits a generated block.** `validate.py` finds a changed script or source without Node.js. It does not find an edit with a new hash. Only `--check` does, so that runs in the required job `lint`.

## File Structure

| File | Task | Purpose |
| --- | --- | --- |
| `scripts/render-workflow-steps.mjs` | 1 | Replaces `render-pr-contract.mjs`. Writes the script blocks into the workflows |
| `scripts/validate_helpers.py` | 1 | `generated_step_errors(root)` replaces `pr_contract_errors` |
| `plugins/builtin/decisions/src/codeql-languages-workflow.ts` | 2 | Script that selects the languages |
| `plugins/builtin/decisions/src/gate-workflow.ts` | 3 | Script of `Evaluate gate` |
| `tests/test_gate_step.py` | 3 | Runs the step of `validate.yml` |

## Order

Release A and B are ordinary ci-kit releases. A is the first after pull request 3, and B the first after pull request 5.

| Pull request | Can start | Lines, without generated ones |
| --- | --- | --- |
| 1 `ci: generate workflow steps in place` | Now | +130 −90 |
| 2 `ci(codeql): compare with the generated selection` | After 1 | +150 −30 |
| 3 `ci(validate): run the gate without Python` | After 2 and [#726](https://github.com/quokkify/ci-kit/pull/726) | +260 −40 |
| **Release A** | After 3 | |
| 4 `chore(cli): delete the Python gate` | After release A worked | +20 −880 |
| 5 `ci(codeql): select languages without Python` | After 4, and no warning from the comparison in release A | +180 −520 |
| **Release B** | After 5 | |
| 6 `chore(cli): delete the Python CodeQL selection` | After release B worked | +10 −520 |
| 7 `chore(cli): delete the Python previews` | After 1. Not at the same time as 4 or 6, because all three edit `cli.py` | +40 −850 |

---

### Task 1: Generate steps in place

**Files:** Create `scripts/render-workflow-steps.mjs`. Delete `scripts/render-pr-contract.mjs`, `scripts/pr_contract.yml.in`. Modify `scripts/validate_helpers.py`, `scripts/validate.py`, `.github/workflows/pr-contract.yml`, `validate-toolkit.yml`, `cli-pilot.yml`, `CONTRIBUTING.md`, `tests/test_pr_contract.py`.

**Interfaces:** Produces `node scripts/render-workflow-steps.mjs [--check]` and a list of triples (workflow, step name, entry file). Tasks 2 and 3 add one each.

The template file goes away. `validate.yml` and `codeql-analysis.yml` hold 16 pinned Actions, and Renovate would have to update a second copy of each. The generator finds the step by its name and replaces its whole `run: |` block, header included. A new step starts with a block of one placeholder line.

- [ ] **Step 1:** Extend the tests in `tests/test_pr_contract.py`: an edited script, an edited source, a changed source list, an added `${{` and a missing block each give an error that names the command to run.
- [ ] **Step 2:** Write the generator and `generated_step_errors`. The Python list of triples is fixed, so that a deleted block is an error.
- [ ] **Step 3:** Generate. In `pr-contract.yml` only header lines may change: `git diff` shows it.
- [ ] **Step 4:** Without the template, nothing compares the lines around the script. The test compares the whole job except the script with a literal value.
- [ ] **Step 5:** Run `--check` in the required job `lint`, which has Node.js 24 already. The workspace installation takes 3 s on the runner.

### Task 2: Compare CodeQL selection with the generated script

**Files:** Create `codeql-languages-workflow.ts`. Modify `codeql-languages.ts`, `scripts/render-workflow-steps.mjs`, `scripts/validate_helpers.py`, `.github/workflows/codeql-analysis.yml`, `cli-pilot.yml`, `tests/test_codeql_module.py`, `tests/test_codeql_languages.py` (its tests of the step `shadow`).

**Interfaces:** Produces a script that reads `OVERRIDE`, `EVENT_NAME` and `BASE_SHA` and writes the output `languages`. Task 5 uses it unchanged.

- [ ] **Step 1:** Two fixes in `codeql-languages.ts`. `listing()` treats every read error as an empty directory. Only `ENOENT` and `ENOTDIR` may count as empty. `git` runs with `GIT_NO_LAZY_FETCH=1`.
- [ ] **Step 2: Who needs a base.** For `pull_request` and `pull_request_target` the script requires `BASE_SHA`: an empty, invalid or missing commit fails. For every other event it does not read the variable. Test each case: a base that cannot be read never drops a language silently.
- [ ] **Step 3:** Write the script. It keeps both `CodeQL languages` notices, and gets the comment on file types (CodeQL 2.27.4) from `codeql.py`.
- [ ] **Step 4:** The script runs as the new step `Select languages with TypeScript`, with `continue-on-error: true` and a limit of one minute. `Select languages` is still the inline Python. The existing step `shadow` compares its output with `EXPECTED` instead of calling the Python command. The inline Python still decides.

### Task 3: Switch `gate`

**Files:** Create `gate-workflow.ts`, `tests/test_gate_step.py`. Modify `plugins/builtin/decisions/src/gate.ts`, `scripts/render-workflow-steps.mjs`, `scripts/validate_helpers.py`, `.github/workflows/validate.yml`, `cli-pilot.yml`, `tests/test_modular_validate_workflow.py`, `tests/cli/commands/gate.py`, `docs/decisions/cli-platform.md`, the roadmap. Delete `tests/gate_shadow.py` and its `SHADOWS` entry: it runs the step with Bash.

**Interfaces:** Consumes `evaluate`, `table` and `findings` of `gate.ts`, which become exports. The step keeps its name and its variables `ENABLED`, `NEEDS`, `PLAN_CODES`, `TEMPLATE_COMMITS` and `TOOLKIT_REF`, and reads `jobs.json` from the working directory.

The script calls these functions directly and synchronously. In the plugin `failed` is optional, and a missing field would read as a pass. Without a command line, the exception from the review of #726 (`--ref --needs=…`) cannot occur. A name with invalid UTF-8 cannot arrive either, because `toJSON(needs)` is valid text.

- [ ] **Step 1: Failing tests** in `tests/test_gate_step.py`, in the required `unit-tests`:

  | Case | Exit |
  | --- | --- |
  | All jobs passed | 0 |
  | `failure`, `cancelled`, `skipped` and `timed_out`, one at a time, for `plan`, `core-checks`, an enabled `java` and a `node` that is not enabled (16 cases) | 1, except `node` skipped: 0 |
  | `java` enabled and absent from `NEEDS` | 1, `CIK-CORE-020` |
  | `plan` failed, `ENABLED` empty | 1 |
  | `NEEDS` empty; `ENABLED` is `{` | 1, no table |
  | `jobs.json` absent, or HTML | As without the file |
  | The summary cannot be written | 1 |

  The test computes the expected code with its own rule: 0 only if `plan` and every enabled job are `success` and every other job is `success` or `skipped`.
- [ ] **Step 2: Break every rule once.** The test replaces one rule in the text of the generated script, and a case must fail. In a trial with 14 such changes these cases and step 3 found all 14.
- [ ] **Step 3: The module table.** Run the step with every name from `modules.py` and with `NEEDS` made from the `needs` list of the job, all `success`. It passes when the exit code is 0 and the rows are exactly the modules that have a job. Negative controls: a job removed, a job renamed, a module added without a job.
- [ ] **Step 4:** Write the script and generate. In the job `gate`, remove `Check out toolkit`, `Set up Python` and `Install ci-kit`. `Fetch job results` stays. A test compares the whole job except the script with a literal value: steps, `env`, `shell`, no `if` and no `continue-on-error` on a step.
- [ ] **Step 5:** Add the job `steps` to `cli-pilot.yml`: `ubuntu-latest` and `ubuntu-24.04`, no `setup-node`, the step tests. Add `validate.yml` to its paths.
- [ ] **Step 6:** Repeat the replay with the generated step: every public red job of all attempts since 7 November and at least 500 green ones. Report the counts. One difference blocks the switch.
- [ ] **Step 7:** Add the exception to ADR 04, and record in the roadmap how the replay and the tests replace the shadow release. If the owner accepts decision 4, correct the two release cycles in roadmap items T1 and P5.
- [ ] **OWNER, before the merge:** allow the rehearsal in `office-sandbox`: one green run and one with a failing check.
- [ ] **OWNER:** merge, then make release A.

`scripts/validate.py` has no rule for the steps of this job. `tests/test_modular_validate_workflow.py` has: it requires the toolkit checkout and the isolated pip call in `gate`, and both assertions move to `plan` alone.

### Task 4: Delete the Python gate

**Files:** Delete `tools/ci_kit/gate.py`, `tests/test_ci_kit_gate.py`, `tests/cli/commands/gate.py`. Modify `cli.py`, `tests/test_modular_validate_workflow.py`, `tests/cli/compare_commands.py`, `docs/usage.md`.

- [ ] **Step 1:** Replay the consumers' `gate` jobs that ran release A, red ones included. Python is still the reference. One difference means a revert of task 3 instead.
- [ ] **Step 2:** Delete the files, the parser in `cli.py` and the `gate` row in `docs/usage.md`. `compare_commands.py` gets a list of commands without a Python reference.

### Task 5: Switch CodeQL selection

**Files:** Modify `.github/workflows/codeql-analysis.yml`, `scripts/render-workflow-steps.mjs`, `scripts/validate_helpers.py` (the script moves to the step `Select languages`), `tests/test_codeql_module.py`, `tests/test_codeql_languages.py`. The last one loses its comparison with the workflow steps and keeps the tests of the Python command until task 6.

**Why counting proves little here.** The hard rule concerns a language that only the base commit declares. The workflow has it since 21 November, and none of the 148 public pull request runs with automatic selection since then reached it. So neither the 51 comparisons so far (25 pull requests, no warning) nor the 37 replayed selections (all equal) say anything about it. Its proof is `tests/test_codeql_module.py` and a rehearsal that reaches it.

**New steps of the job `plan`:**

| Step | Content |
| --- | --- |
| `Read languages override` | `jq` instead of Python, with the filter below |
| `Check out repository` | Unchanged. Skipped for an explicit list |
| `Fetch the base commit` | Pull requests only: `git fetch --no-tags --depth=1` when the commit is missing. `Select languages` fails if it is still missing |
| `Select languages` | The script of task 2, with `EVENT_NAME`. Decides now |

```sh
jq -ers 'if length == 1 and (.[0] | type == "array" and all(.[]; type == "string"))
  then .[0] | length == 0 | tostring
  else error("languages-override must be a JSON list of CodeQL language names") end'
```

It prints `true` when languages must be selected. Without `-s` and `-e`, an empty string and two documents pass (tried).

- [ ] **Step 1:** Rewrite the step tests in `tests/test_codeql_module.py` against the script. Keep every scenario, above all `test_pull_request_deleting_answers_keeps_base_language`, `test_removed_module_without_source_is_not_analyzed` and `test_unreadable_base_fails_closed`. Add review focus 3 and 4, and the inputs `''`, `[] []`, `{}`, `[1]` and `null` for the override.
- [ ] **Step 2:** Replace the steps. `toolkit-ref` stays as an input without effect, because removing it is a breaking change. Its description says so, and no repository in the organization sets it.
- [ ] **OWNER, before the merge:** allow the rehearsal. `office-sandbox` has no language module, so it needs a base branch that adds the Python module, and a pull request into it that removes the module and keeps a `.py` file. Python must still be analyzed.
- [ ] **OWNER:** merge, then make release B.

Consumers lose one warning, `ci-kit plan reported findings`. Validate reports the same findings.

### Task 6: Delete the Python CodeQL selection

**Files:** Delete `tools/ci_kit/codeql.py`, `tests/test_codeql_languages.py`, `tests/cli/commands/codeql_languages.py`. Modify `cli.py`, `tests/test_ci_kit_plan.py`, `docs/usage.md`, `CONTRIBUTING.md`.

- [ ] **Step 1:** Replay the selections that ran release B. Then delete the files and the `codeql` output of `plan` (`cli.py` 47–50), which nothing else reads.

### Task 7: Delete the Python previews

**Files:** Delete `tools/ci_kit/node_package_manager.py`, `node_semver.py`, `pr_contract.py`, `tests/test_node_package_manager.py`, `test_pr_contract_shadow.py`, `pr_contract_shadow.py`. Modify `cli.py`, `validate-toolkit.yml`, `docs/usage.md`, `CONTRIBUTING.md`, `tests/test_java_build_tool.py`, `tests/cli/`.

- [ ] **Step 1:** Remove the three commands from `cli.py` and their shadow steps from the job `modules`. `java_build_tool.py` stays: `test_modules.py`, which `plan` imports, calls `detect`. The ten marker cases of `test_preview` now call `detect` directly.
- [ ] **Step 2:** Only the Python side of the comparison goes. `compare_commands.py`, the fixture modules and the YAML shadows stay while a TypeScript preview or part B exists, because `shadow_commands.py` loads them. The shadows for Java and Node.js keep running against the bundle in `cli-pilot.yml`.
- [ ] **Step 3:** Remove the previews from the documentation. [Versioning](../../versioning.md) does not list commands as a contract, so this is no breaking change. The release note names them.
- [ ] **OWNER:** merge (decision 6).

**The TypeScript previews then have no caller.** Their use is to replace the rules in YAML: 9 lines in six places of `java-ci.yml`, and 62 lines in two places for Node.js. The generator of task 1 can do that. If nobody plans it by T5, delete them too.

## What stays in Python

| Stays | Because |
| --- | --- |
| `plan.py`, `drift.py`, `inputs.py`, `codes.py`, `test_modules.py`, `java_build_tool.py` | `plan` and `doctor` |
| `add.py`, `update.py`, `migration_marker.py`, `annotations.py` | Copier, the fleet, `release` |
| `modules.py` | `plan`, and `scripts/update_copier_fleet.py` imports it. The table exists twice until T5, and task 3 compares both |
| `release/` | T4 |

---

## Part B · The first CLI release

**Start it only** when the owner decides to port [`release`](2026-12-22-cli-ts-wave-3-release.md), in T4 or together with T5. Until then none of it is needed.

### Task B1: Release workflow

**Files:** Create `.github/workflows/cli-release.yml`. Delete `junit-canary.yml` on `dev`; the canary keeps the copy on its own branch, from which its releases are built. Modify `packages/cli/build.mjs` and `package.json`, and rename `ci-kit-preview` to `ci-kit`.

| Question | Decision |
| --- | --- |
| Who builds | GitHub Actions, on a pushed tag `cli-v<version>`. Pull requests run everything but the release job |
| Commit | The tagged one. It must be an ancestor of `origin/dev`, and the tag must match `packages/cli/package.json` |
| Version | SemVer of its own, starting with `0.2.0`, because the canary used `0.1.0`. Patch: same output. Minor: a new command or changed output |
| Permissions | `contents: read`. Only the release job has `contents: write`, and it checks out and installs nothing |
| Reproducible | Built twice on Linux and twice on macOS, all four files identical |
| Checked | `pnpm test` and the comparison run on the exact file. The canary workflow runs neither. A last job downloads the file without a token and compares it |
| Assets | `ci-kit-<version>.mjs` and its `.sha256` |

**It does not disturb ci-kit's releases** (checked in the code):

- `release.yml` reacts to branches, not to tags. `last_tag` accepts only `vX.Y.Z` (`release/commits.py` 18 and 194–202), so versions and release notes ignore `cli-v*`.
- **The fleet update would stop if a CLI release became `latest`**: it takes the latest release and refuses anything but `vX.Y.Z` (`update_copier_fleet.py` 213–223). So the release uses `--prerelease --latest=false`, and the last job checks `releases/latest`.
- Copier and Renovate reject `cli-v0.2.0` as a version. The canary tag has been public since 17 December without a Renovate pull request.
- The canary has its own tag pattern and ruleset.

- [ ] **Step 1:** Write the workflow and its tests. The build target stays `node24`.
- [ ] **OWNER, first:** create the ruleset `ci-kit/cli/tags` for `refs/tags/cli-v*`: no deletion, no update, no bypass, like `ci-kit/canary/tags`.
- [ ] **OWNER, then:** push `cli-v0.2.0` on a green `dev` commit. Releases are immutable. A failed tag is not reused, and the next patch version replaces it.

### Task B2: Pin and download

**Files:** Create `tools/cli/pin.sha256`, `tools/cli/install.sh`, `tests/test_cli_pin.py`, `tests/test_cli_install.py`. Modify `tests/test_transient_retries.py`, `cli-pilot.yml`.

- **Pin:** one line in `sha256sum` format, `<sha256>  ci-kit-0.2.0.mjs`. It travels with the toolkit checkout at `job.workflow_sha`, so a consumer on an old tag keeps its old file.
- **Download:** `install.sh <directory>` uses `curl` without a token and the retry flags that `test_transient_retries.py` requires. It checks the SHA-256 before anything runs, requires Node.js 24 or later, and writes an executable `ci-kit`.
- **Failure:** a clear `::error` and exit 1. No fallback to Python, which would keep two implementations alive. A re-run repeats the download. The same kind of download, `actionlint`, worked in all 566 public runs that were checked.
- **Node.js:** `actions/setup-node` with version 24, as in the release plan. A tag cannot be taken back, so its job must not change with the runner image. The step costs a median of 2 s.
- **No cache:** the 330 kB canary file takes 0.4 to 0.7 s. A cache costs more and can fail by itself.
- **Calls:** every value is quoted and passed as `--option="$VALUE"`. Tested with `gate`: `--ref=--needs={}` stays the value of `--ref` in both versions, while `--ref "--needs=…"` made TypeScript lose the real `--needs` and pass.

- [ ] **Step 1:** Test the script offline with a fake `curl`: failed download, wrong checksum, old or missing Node.js. Nothing may run in any of these cases.
- [ ] **Step 2: The first download happens in ci-kit's own CI**, before any job that releases: `test_cli_pin.py` runs `install.sh` in the required `unit-tests` without a token, and checks checksum and version. If a workflow ever runs `gate` from the file, the module table test of task 3 runs against it too.
- [ ] **Step 3: One pin holds all commands**, so a fix for one replaces the others. When `tools/cli/**` changes, `cli-pilot.yml` compares **the downloaded file**, not a fresh build: with Python where it still exists, otherwise with the previously pinned file on the same fixtures. Each difference is listed in the pull request. The full comparison took 1:42 minutes on a laptop.

## Decisions for the owner

| # | Decision | Recommendation |
| --- | --- | --- |
| 1 | Deliver `gate` and CodeQL selection as generated steps or as a released file? | Generated steps, with an exception in ADR 04. Both save about the same time, but the file needs a second release process |
| 2 | Switch `gate` without a shadow release, although the roadmap and the wave 2 plan ask for one? | Yes. A shadow would see about 230 runs a week, with the job list as the gate really gets it. But neither it nor the replay reaches cancelled jobs or failed jobs that are not enabled. Only the tests prove those |
| 3 | Rehearse both switches in Draft pull requests in `office-sandbox`, before the merge? They are public, and the CodeQL one also needs a temporary base branch with a Python module | Yes. It is the only run on a real runner before consumers get the switch |
| 4 | Count two release cycles again for CodeQL in TypeScript? | No. One release with the comparison is enough, because real runs do not reach the hard rule. The tests and the rehearsal prove it |
| 5 | Merge the switches (3 and 5) and make releases A and B? Each Python version then stays for one more release, and after tasks 4 and 6 a way back needs two reverts | Yes, one switch per release. Tasks 4 and 6 then follow without a new question, once the release worked |
| 6 | Delete the Python commands `java-build-tool`, `node-package-manager` and `pr-contract`? They never switched, and `docs/usage.md` lists them. Anyone who runs them by hand loses them, and use outside the organization was not checked | Yes, with a release note. No workflow calls them |
| 7 | Keep the TypeScript previews that nobody calls? | Until T5. Then use them for the YAML copies or delete them |
| 8 | Part B: ruleset and `cli-v0.2.0`? | Not now. With the port of `release` yes, and the ruleset before the tag |

## Not verified

- #726 is still in review. Its last changes can alter texts, so task 3 repeats the replay.
- The generated `gate` and CodeQL steps have not run on a GitHub runner. The generated step of `pr-contract.yml` has, on `ubuntu-latest` with the Node.js of the image.
- Private consumers were not measured.
- Whether someone outside the organization uses the previews.
- The replay uses the job list after the run. The gate reads it while its own job still runs.
