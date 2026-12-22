# TypeScript CLI Switches and First Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Consumers run the TypeScript version of `gate` and `codeql-languages`, and the Python versions of all commands ported in waves 1 and 2 are deleted.

**Architecture:** Both rules are generated into their workflow step, as [#722](https://github.com/quokkify/ci-kit/pull/722) did for `pr-contract.yml`. This needs no download, no pin and no CLI release. The first `cli-v*` release is planned in [part B](#part-b--the-first-cli-release) and waits for a command that needs it.

**Tech Stack:** TypeScript 5.9.3, esbuild, the Node.js of the runner image, Python `unittest`. No new dependency.

**Spec:** [CLI decisions](../../decisions/cli-platform.md#how-the-migration-works) and [roadmap track T](2026-12-16-cli-next-steps-roadmap.md#track-t--move-the-cli-to-typescript).

## The answer first

**The first CLI release does not pay for the commands of waves 1 and 2.** Only two of the five commands run in a shipped workflow, each in one step. Generating the step saves more time than downloading a file, and adds no new way to fail.

| | Generated step (recommended) | Downloaded file |
| --- | --- | --- |
| `gate` job, median 17 s today | 12 s less: toolkit checkout, Python and pip go | 10 s less, minus about 1 s for the download. The checkout stays, because it holds the pin |
| Needed before the first switch | A generator that covers three workflows | Release workflow, ruleset, tag, pin file, download script |
| New failure | None. PyPI is no longer needed in the job | GitHub's release download, a wrong checksum |
| A fix for one command | Changes only its own step | Replaces every command in the file |
| New module | `modules.py` and the step change in one commit | The gate needs a CLI release first |
| Cost | `validate.yml` grows from 228 to about 440 lines, of which 240 are generated | One more thing to release |

The prototype of the generated gate step, placed in the real `validate.yml`, gave the right exit code in 6 of 6 cases on Node.js 22.24.0 and on 26.11.1. The script has 240 lines (9 kB). The CodeQL script has 151 (6 kB). `pr-contract.yml` already carries one of 14 kB.

ADR 04 names the release file as the delivery. Task 2 adds the exception: a rule that one step needs is generated into that step.

## Who runs what today

| Command | Caller | What to do |
| --- | --- | --- |
| `gate` | `validate.yml`, job `gate`, step `Evaluate gate`. Every consumer | Switch (task 2) |
| `codeql-languages` | `codeql-analysis.yml`, job `plan`, step `shadow`. Its result is only compared. Inline Python decides | Switch (task 3) |
| `pr-contract` | None. `pr-contract.yml` is generated since #722. Python runs only in a shadow in `validate-toolkit.yml` | Nothing to switch. Delete Python (task 4) |
| `java-build-tool`, `node-package-manager` | None. Only shadows in `validate-toolkit.yml` | Nothing to switch. Delete Python (task 4) |

A code search in the organization finds no other user. [Usage](../../usage.md) documents the last three as previews.

## What consumers notice

Measured from public runs between 14 and 22 December:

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

ci-kit calls neither workflow in its own runs, and a release leaves no pause: `fleet-update` starts right after `tag-release`, beside `back-merge` (`release.yml` 91–103), and runs with `--write --auto-merge` (`copier-fleet-auto-update.yml` 120). So each switch passes four checks first:

1. **Replay.** Python and TypeScript get the inputs of real public jobs. For this plan, the bundle of #726 (commit `f4c6985`) replayed all 567 public gate jobs since 7 November, 37 of them red. Exit code, output, error output and summary were identical in 567 of 567, and the verdict was that of the real job.
2. **The real step in the required tests.** The unit tests read the script from the workflow file and run it with literal expected results.
3. **The runner's own Node.js.** `cli-pilot.yml` runs the same tests on `ubuntu-latest` and `ubuntu-24.04` without `setup-node`.
4. **A rehearsal in `office-sandbox`** (owner). A Draft pull request there points `validate.yml` and `codeql.yml` at the `dev` commit: one green run and one with a failing check.

After the tag, the rollout updates three pilots one after another and requires `ci / gate` in each. A gate that fails wrongly stops at the first pilot. **A gate that passes wrongly does not stop there**, so only checks 1 and 2 protect against it.

**Way back:** revert the pull request on `dev`, then release a patch.

| Step | Measured |
| --- | --- |
| ci-kit's checks on the revert | Median 4.5 minutes, 6.7 at most (15 runs) |
| Release pull request, opened to merged | 4 to 26 minutes (last 4 releases) |
| Tag to the last merged public consumer | 50 to 115 minutes (last 4 releases) |

So a full way back takes one to two and a half hours. One repository can return at once by pinning the previous tag. One switch per ci-kit release keeps the cause clear.

## Global Constraints

- The owner merges tasks 2, 3 and 4 and decides on every release. Agents open Draft pull requests.
- **Owner steps** are marked. They cover releases, tags, rulesets and other repositories.
- Python is deleted in the pull request that switches, not in a third one as the roadmap says. One revert then restores both.
- Workflow names, inputs, job names, outputs and the `ci / gate` check do not change. No npm package, no `package.json` for consumers.
- A step script uses only Node.js built-ins and contains no `${{`.
- `gate` fails closed: every path without a verdict ends with a nonzero exit code.

## Review Focus

1. **The gate script ends without a verdict.** Node.js exits with 0 when a promise never settles (tested). The script sets `process.exitCode = 1` first and 0 only after a passing verdict.
2. **`jobs.json` is missing or is an error page.** The verdict stays the same. Only the failing step's name is missing.
3. **The consumer has its own `package.json`, `node_modules` or `json.mjs`.** The script lives in the runner's temporary directory and loads none of them.
4. **The base commit cannot be fetched.** CodeQL planning fails. It never trusts the pull request alone.
5. **Someone edits a generated block or deletes it.** `validate.py` fails without Node.js in both cases.

## File Structure

| File | Task | Purpose |
| --- | --- | --- |
| `scripts/render-workflow-steps.mjs` | 1 | Replaces `render-pr-contract.mjs`. Writes the script blocks into the workflows |
| `scripts/validate_helpers.py` | 1 | `generated_step_errors(root)` replaces `pr_contract_errors` |
| `plugins/builtin/decisions/src/gate-workflow.ts` | 2 | Script of `Evaluate gate` |
| `tests/test_gate_step.py` | 2 | Runs the step of `validate.yml` |
| `plugins/builtin/decisions/src/codeql-languages-workflow.ts` | 3 | Script of `Select languages` |

## Order

| Pull request | Can start | Lines, without generated ones | Reaches consumers |
| --- | --- | --- | --- |
| 1 `ci: generate workflow steps in place` | Now | +100 −90 | No change in behavior |
| 2 `ci(validate): run the gate without Python` | After 1 and [#726](https://github.com/quokkify/ci-kit/pull/726) | +180 −900 | The next ci-kit release |
| 3 `ci(codeql): select languages without Python` | After 2 is released | +220 −1,000 | The release after that |
| 4 `chore(cli): delete the Python previews` | After 1. Not in parallel with 2 or 3: all edit `cli.py` | +30 −1,000 | Any release |

---

### Task 1: Generate steps in place

**Files:** Create `scripts/render-workflow-steps.mjs`. Delete `scripts/render-pr-contract.mjs`, `scripts/pr_contract.yml.in`. Modify `scripts/validate_helpers.py`, `scripts/validate.py`, `.github/workflows/pr-contract.yml`, `.github/workflows/cli-pilot.yml`, `CONTRIBUTING.md`, `tests/test_pr_contract.py`.

**Interfaces:** Produces `node scripts/render-workflow-steps.mjs [--check]` and a list of pairs (workflow, entry file). Tasks 2 and 3 add one pair each.

The template file goes away. `validate.yml` and `codeql-analysis.yml` hold 16 pinned Actions, and Renovate would have to update a second copy of each. The generator replaces the `run: |` block that starts with its header line, up to the end of that block.

- [ ] **Step 1:** Extend the tests in `tests/test_pr_contract.py`: an edited script, an edited source, a changed source list, an added `${{` and a missing block each give an error that names the command to run.
- [ ] **Step 2:** Write the generator and `generated_step_errors`. The Python list of workflows is fixed, so that a deleted block is an error.
- [ ] **Step 3:** Generate. In `pr-contract.yml` only header lines may change: `git diff` shows it.
- [ ] **Step 4:** Without the template, nothing compares the lines around the script. Assert `permissions: {}`, the step count and `shell: node {0}` in the test.

### Task 2: Switch `gate`

**Files:** Create `gate-workflow.ts`, `tests/test_gate_step.py`. Modify `.github/workflows/validate.yml`, `cli-pilot.yml`, `tools/ci_kit/cli.py`, `tests/test_modular_validate_workflow.py`, `tests/cli/compare_commands.py`, `docs/decisions/cli-platform.md`, the roadmap. Delete `tools/ci_kit/gate.py`, `tests/test_ci_kit_gate.py`, `tests/cli/commands/gate.py`, `tests/gate_shadow.py`.

**Interfaces:** Consumes the `gate/v1` plugin of #726. The step keeps its name and its variables `ENABLED`, `NEEDS`, `PLAN_CODES`, `TEMPLATE_COMMITS` and `TOOLKIT_REF`, and reads `jobs.json` from the working directory.

The step has no command line. This closes the exception found in the review of #726, where `--ref` takes the next option as its value (`--ref --needs=…`). A name with invalid UTF-8 cannot arrive either, because `toJSON(needs)` is valid text.

- [ ] **Step 1: Failing tests** in `tests/test_gate_step.py`, each with a literal exit code and table:

  | Case | Exit |
  | --- | --- |
  | All jobs passed | 0 |
  | `java` enabled and skipped; `java` enabled and absent from `NEEDS` | 1, `CIK-CORE-020` |
  | `plan` failed, `ENABLED` empty | 1 |
  | `NEEDS` empty; `ENABLED` is `{` | 1, no table |
  | `jobs.json` absent, or HTML | As without the file |
  | The plugin never answers | 1 |

- [ ] **Step 2: The module table.** Run the step with every name from `modules.py` and with `NEEDS` made from the `needs` list of the job, all `success`. It passes when the exit code is 0 and the rows are exactly the modules that have a job. Negative controls: a job removed, a job renamed, a module added without a job. The prototype detected all three.
- [ ] **Step 3:** Write the script, add the pair, and generate. In the job `gate`, remove `Check out toolkit`, `Set up Python` and `Install ci-kit`. `Fetch job results` stays.
- [ ] **Step 4:** Add the job `steps` to `cli-pilot.yml`: `ubuntu-latest` and `ubuntu-24.04`, no `setup-node`, `python -m unittest` on the step tests. Add `validate.yml` to its paths.
- [ ] **Step 5:** Repeat the replay with the generated step of this pull request, before `gate.py` is deleted. Report the counts. One difference blocks the switch.
- [ ] **Step 6:** Delete the Python files and the parser in `cli.py`. `compare_commands.py` gets a list of commands without a reference.
- [ ] **Step 7:** Add the exception to ADR 04, and record in the roadmap that the replay replaced the shadow release.
- [ ] **OWNER:** Allow the rehearsal in `office-sandbox`. Merge. Release ci-kit.

`scripts/validate.py` has no rule for the steps of this job. `tests/test_modular_validate_workflow.py` has: it requires the toolkit checkout and the isolated pip call in `gate`, and both assertions move to `plan` alone.

### Task 3: Switch CodeQL selection

**Files:** Create `codeql-languages-workflow.ts`. Modify `codeql-languages.ts`, `.github/workflows/codeql-analysis.yml`, `cli-pilot.yml`, `cli.py`, `tests/test_codeql_module.py`, `docs/usage.md`, `CONTRIBUTING.md`. Delete `tools/ci_kit/codeql.py`, `tests/test_codeql_languages.py`, `tests/cli/commands/codeql_languages.py`.

**Entry:** two release cycles without a difference, as the roadmap says. The first (5.1.0 to 5.2.0) lasted five hours. The second ends with the release of task 2. So far 51 public comparisons (25 pull requests) gave no warning.

Those cycles compared Python with Python. For TypeScript, the replay counts: 37 of 45 public selections could be repeated, and all 37 gave the same languages. The logs of the other 8 had no usable data.

**New steps of the job `plan`:**

| Step | Content |
| --- | --- |
| `Read languages override` | `jq` instead of Python. Accepts exactly one array of strings |
| `Check out repository` | Unchanged. Skipped for an explicit list |
| `Fetch the base commit` | Pull requests only: check the SHA by pattern, `git fetch --no-tags --depth=1` when it is missing |
| `Select languages` | Generated script. Writes `languages` |

- [ ] **Step 1:** Two fixes in `codeql-languages.ts`. `listing()` treats every read error as an empty directory. Only `ENOENT` and `ENOTDIR` may count as empty. `git` runs with `GIT_NO_LAZY_FETCH=1`.
- [ ] **Step 2:** Rewrite the step tests in `tests/test_codeql_module.py` against the generated script. Keep every scenario. Add review focus 3 and 4.
- [ ] **Step 3:** Write the script. It keeps both `CodeQL languages` notices, and moves the comment on file types (CodeQL 2.27.4) from `codeql.py` into TypeScript.
- [ ] **Step 4:** Replace the steps. `toolkit-ref` stays as an input without effect, because removing it is a breaking change. Its description says so, and no repository in the organization sets it.
- [ ] **Step 5:** Repeat the replay. Then delete the Python files and the `codeql` output of `plan` (`cli.py` 47–50), which nothing else reads.
- [ ] **OWNER:** Allow the rehearsal, merge, release ci-kit.

Consumers lose one warning, `ci-kit plan reported findings`. Validate reports the same findings.

### Task 4: Delete the Python previews

**Files:** Delete `tools/ci_kit/node_package_manager.py`, `node_semver.py`, `pr_contract.py`, `tests/test_java_build_tool.py`, `test_node_package_manager.py`, `test_pr_contract_shadow.py`, `pr_contract_shadow.py`. Modify `cli.py`, `validate-toolkit.yml`, `docs/usage.md`, `CONTRIBUTING.md`, `tests/cli/`.

- [ ] **Step 1:** Remove the three commands from `cli.py` and their shadow steps from the job `modules`. `java_build_tool.py` stays: `test_modules.py`, which `plan` imports, calls `detect`.
- [ ] **Step 2:** The YAML shadows for Java and Node.js keep running against the TypeScript bundle in `cli-pilot.yml` (`shadow_commands.py`).
- [ ] **Step 3:** Remove the previews from the documentation. [Versioning](../../versioning.md) does not list commands as a contract, so this is no breaking change. The release note names them.
- [ ] **Step 4:** After tasks 2 to 4 no command has a Python reference. Delete `compare_commands.py` and its fixtures, unless the port of `release` uses them.
- [ ] **OWNER:** Merge.

**The TypeScript previews then have no caller.** Their use is to replace the rules in YAML: 9 lines in six places of `java-ci.yml`, and 62 lines in two places for Node.js. The generator of task 1 can do that. If nobody plans it by T5, delete them too.

## What stays in Python

| Stays | Because |
| --- | --- |
| `plan.py`, `drift.py`, `inputs.py`, `codes.py`, `test_modules.py`, `java_build_tool.py` | `plan` and `doctor` |
| `add.py`, `update.py`, `migration_marker.py`, `annotations.py` | Copier, the fleet, `release` |
| `modules.py` | `plan`, and `scripts/update_copier_fleet.py` imports it. The table exists twice until T5, and task 2 compares both |
| `release/` | T4 |

---

## Part B · The first CLI release

**Start it only** when the owner decides to port `release` (T4), or wants the previews as a file to run locally. Until then none of it is needed.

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

- [ ] **Step 1:** Write the workflow and its tests. Build for `node22`, so that both runner images are covered. The current file passed the whole comparison on 22.24.0: 2,998 cases, no difference.
- [ ] **OWNER, first:** create the ruleset `ci-kit/cli/tags` for `refs/tags/cli-v*`: no deletion, no update, no bypass, like `ci-kit/canary/tags`.
- [ ] **OWNER, then:** push `cli-v0.2.0` on a green `dev` commit. Releases are immutable. A failed tag is not reused, and the next patch version replaces it.

### Task B2: Pin and download

**Files:** Create `tools/cli/pin.sha256`, `tools/cli/install.sh`, `tests/test_cli_pin.py`, `tests/test_cli_install.py`. Modify `tests/test_transient_retries.py`, `cli-pilot.yml`.

- **Pin:** one line in `sha256sum` format, `<sha256>  ci-kit-0.2.0.mjs`. It travels with the toolkit checkout at `job.workflow_sha`, so a consumer on an old tag keeps its old file.
- **Download:** `install.sh <directory>` uses `curl` without a token and the retry flags that `test_transient_retries.py` requires. It checks the SHA-256 before anything runs, requires Node.js 22 or later, and writes an executable `ci-kit`.
- **Failure:** a clear `::error` and exit 1. No fallback to Python, which would keep two implementations alive. A re-run repeats the download. The same kind of download, `actionlint`, worked in 566 of 566 public runs since 7 November.
- **No cache and no `setup-node`:** the 330 kB canary file takes 0.4 to 0.7 s. A cache costs more and can fail by itself.
- **Calls:** every value is quoted and passed as `--option="$VALUE"`. Tested with `gate`: `--ref=--needs={}` stays the value of `--ref` in both versions, while `--ref "--needs=…"` made TypeScript lose the real `--needs` and pass.

- [ ] **Step 1:** Test the script offline with a fake `curl`: failed download, wrong checksum, old or missing Node.js. Nothing may run in any of these cases.
- [ ] **Step 2:** `test_cli_pin.py` downloads the pinned file in the required tests, and checks its checksum and version. If a workflow ever runs `gate` from the file, the module table test of task 2 runs against it too.
- [ ] **Step 3: One pin holds all commands**, so a fix for one replaces the others. When `tools/cli/**` changes, `cli-pilot.yml` compares **the downloaded file**, not a fresh build: with Python where it still exists, otherwise with the previously pinned file on the same fixtures. Each difference is listed in the pull request. The full comparison took 1:42 minutes on a laptop.

## Decisions for the owner

| # | Decision | Recommendation |
| --- | --- | --- |
| 1 | Deliver `gate` and CodeQL selection as generated steps, and change ADR 04 accordingly | Yes |
| 2 | Replace the shadow release of `gate` by the replay and the rehearsal. The roadmap asks for a shadow first | Yes. A shadow sees about 230 runs a week. The replay covers six weeks, including every red run |
| 3 | Rehearse each switch in a Draft pull request in `office-sandbox` | Yes |
| 4 | Count the CodeQL release cycles again for TypeScript | No. The replay covers it |
| 5 | Merge tasks 2, 3 and 4, with one switch per ci-kit release | Yes, in this order |
| 6 | Keep the TypeScript previews that nobody calls | Until T5, then use them for the YAML copies or delete them |
| 7 | Part B: ruleset and `cli-v0.2.0` | Not now. With T4, yes: the ruleset before the tag |

## Not verified

- #726 is still in review. Its last changes can alter texts, so task 2 repeats the replay.
- The generated `gate` and CodeQL steps have not run on a GitHub runner. The generated step of `pr-contract.yml` has, on `ubuntu-latest` with the Node.js of the image.
- Private consumers were not measured.
- Whether someone outside the organization uses the previews.
- The replay uses the job list after the run. The gate reads it while its own job still runs.
