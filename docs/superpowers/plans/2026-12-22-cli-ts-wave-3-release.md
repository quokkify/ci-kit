# TypeScript CLI Wave 3: `release` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port `ci-kit release cut`, `refresh`, `guard`, `tag` and `back-merge`, and the notes renderer they use, from Python to TypeScript. Prove in ci-kit's own CI that both versions leave the same repository behind.

**Architecture:** One private package, `plugins/builtin/release`, with one module per concern. The commands are plain async functions that commander calls directly. They start the same `git` and `gh` processes with the same arguments as Python. A harness runs both versions against a local bare repository and an in-memory GitHub, and compares every call and everything that is left behind.

**Tech Stack:** TypeScript 5.9.3, Node.js 24 or later, commander 14.0.2, `yaml` 2.9.1 (new), `node --test`, Python `unittest` for the harness.

**Spec:** [CLI decisions](../../decisions/cli-platform.md#how-the-migration-works), [roadmap item T4](2026-12-16-cli-next-steps-roadmap.md#t4--release), [release flow design](../specs/2026-12-07-dev-main-release-flow-design.md).

## What TypeScript buys here

Less than in waves 1 and 2, and not shorter rules. The port is about as long as the 2,700 lines of Python that it lets us delete.

| Gain | Number |
| --- | --- |
| Fewer packages in the jobs that hold a write token | `cut`, `refresh`, `tag` and `back-merge` install the lock file (26 packages and 3 build packages); `guard` installs without a lock. After the switch: one verified file |
| Time | "Install ci-kit" takes 9 to 11 seconds (median, 11 public repositories, 14 to 22 December), about 40 seconds per release over four jobs. The back-merge job alone took 3 to 6 minutes, so nobody will notice |
| The handover of the renderer goes away | `CI_KIT_RENDERER`, the private copy and the dynamic import (about 50 lines in `prepare.py`) exist only because the renderer is a separate file |

If only the smaller installation mattered, Python could have it too: the release commands never import Copier, and a small lock file installed in 7 seconds instead of 11 on a developer machine. The reason to port is one language for the CLI, and this wave alone does not reach it. **Nothing here starts before [decision 0](#decisions-for-the-owner).**

**`doctor` gains nothing and is not in this plan.** No workflow calls it. Its 593 lines share the ruleset profiles in `branch_model.py` with the reconciler and the migration script, which stay in Python. A port now would create a second copy of those profiles. It should move together with the reconciler (decision 1 below).

## The commands today

ci-kit's `release.yml` calls the four `release-*.yml` files from its own commit. Consumers call them at `@vX.Y.Z`.

| Command | Workflow and trigger | Token | Effects |
| --- | --- | --- | --- |
| `guard` | `release-guard.yml`, pull request into `main` | none, `contents: read` | None. No network. Required check on `main` |
| `cut --dry-run` | `release-branch.yml`, dispatch | App: contents, pull requests, workflows: write | Reads GitHub. Writes only outputs and the summary |
| `cut` | same | same | Pushes the new branch `release/X.Y.Z` with one commit, then opens the pull request |
| `refresh` | `release-branch.yml`, push to `release/**` or dispatch there | same | Pushes one commit, never forced, if a file changed. Then opens the pull request or updates its notes |
| `back-merge` | `release-back-merge.yml`, after `tag` | same | Creates a marker commit, the branch and the pull request through the API. Arms auto-merge or merges. Comments on a conflict. Polls up to 45 minutes |
| `tag` | `release-tag.yml`, push to `main` | App: contents: write, pull requests: read | Creates the tag `vX.Y.Z`, then the GitHub Release. **The tag cannot be moved or deleted** (ruleset `ci-kit/flow/tags`) |
| `doctor` | none, run by hand | the operator's | Reads GitHub |

The renderer `scripts/enrich_release_notes.py` (917 lines) reads `pulls/N` and writes two files. `cut` and `refresh` start it as a process; `guard` and `tag` import two functions from it.

## Order and size

Lines are estimates: TypeScript, then tests and harness.

| Pull request | Lines | Live comparison in CI | Why here |
| --- | --- | --- | --- |
| 1. Comparison harness | 0 + 450 | Python against Python | Every later step needs it |
| 2. Notes renderer | 800 + 400 | yes, it only reads | All four commands use it. Can run at the same time as 1 |
| 3. `guard` and the shared modules | 500 + 250 | yes | Smallest command, no effects |
| 4. `cut --dry-run` | 650 + 250 | yes | All rules about versions and commits, no push |
| 5. `cut` and `refresh` | 350 + 150 | `refresh`: five past releases | First pushes |
| 6. `back-merge` | 300 + 150 | no | A mistake is visible and can be repaired |
| 7. `tag` | 230 + 150 | five past releases | A mistake cannot be undone |

Then, each on the owner's word: rehearsal, four switches, removal of Python.

## Global Constraints

- Python is the reference: same stdout, stderr, exit code, `--github-output` and `--summary` bytes, same `git` and `gh` calls in the same order with the same payloads, same refs, trees, commits and pull requests. Each accepted difference is a heading in `plugins/builtin/release/known-differences.md` with one fixture.
- No accepted difference may change a ref, a tree, a version, a tag, a notes byte or an exit code from failure to success.
- Pull requests 1 to 7 do not change `tools/ci_kit/**`, `scripts/enrich_release_notes.py` or shipped workflows. Pull request 1 changes the call sites in the four flow suites; the others change no `tests/test_*.py`. Copier, the fleet scripts and the branch model stay as they are in the whole plan.
- No test hook in the shipped file: no variable or option that changes time, routes or checks.
- One new runtime dependency: `yaml` 2.9.1 (no dependencies of its own, 258 kB before minification). `.ci/modules/release.yml` was always read with YAML 1.1 rules, and T5 needs the same reader. No GitHub client: `gh` is on the runner and stays the only way to the API. No schema validator: `release.v1.json` has seven keys, so a hand-written check is enough, and CI compares its verdicts with `jsonschema`.
- Pull requests 1 to 7 go to `dev` with a `chore(cli): …` title and merge after green CI and a clean independent review. Pull requests 5 to 7 also need a security review.
- A rehearsal, a release, a ruleset change or a change in another repository happens only on the owner's word.
- Never write an absolute home path in a tracked file. `scripts/validate.py` rejects it.

## Review Focus

1. **`tag` puts `vX.Y.Z` on a wrong or unreviewed commit.** This is the worst failure: the tag is permanent and the fleet update then spreads it. Task 7 excludes it.
2. **A commit is lost.** The range filter drops a commit that Python lists, or `refresh` overwrites a commit pushed meanwhile (tasks 4 and 5).
3. **The run dies between two effects**: after the push and before the pull request, or after the tag and before the Release. The next run, in either language, must finish the work (tasks 5 to 7).
4. **One differing notes byte.** `refresh` would then push an extra commit and restart all checks, and `tag` would rewrite a published Release (task 2).
5. **`guard` passes where Python fails**, or fails because of an unknown file encoding on a valid branch (task 3).

## File Structure

| File | Responsibility |
| --- | --- |
| `plugins/builtin/release/src/notes.ts` | Render notes from pull requests; escaping, tables, size limit |
| `plugins/builtin/release/src/changelog.ts` | Read and write sections of `CHANGELOG.md`: `topSection`, `topSectionInfo`, `sectionAt`, `writeReleaseSection` |
| `plugins/builtin/release/src/{git,gh}.ts` | Start `git` and `gh`; error texts |
| `plugins/builtin/release/src/{config,files,version,commits}.ts` | Same roles as the Python modules |
| `plugins/builtin/release/src/{guard,cut,tag,back-merge}.ts` | The commands. `cut.ts` also holds `refresh` |
| `plugins/builtin/release/src/branches.ts` | Branch names and title patterns that the commands use. A test compares them with `branch_model.py` |
| `packages/cli/src/release.ts` | Options, outputs, summary, annotations, exit codes 0 to 3 |
| `plugins/builtin/decisions/package.json` | Export `python-text` for reuse |
| `tests/cli/compare_release.py` | Run scenarios with both versions and compare |
| `tests/cli/release/{engine,gh_shim,git_shim,scenarios}.py`, `clock.mjs` | The parts of the harness |
| `tests/release_flow_support.py` | One new function, `call`, that runs a command in Python or through the bundle |

The commands do not go through Core's `run()`. Core renders reporters after a command has ended and knows only the exit codes 0 to 2. `cut` uses 3 for "nothing to release", and `back-merge` must print while it waits.

Each task adds its modules, their tests in `plugins/builtin/release/test/`, its scenarios and its headings in `known-differences.md`. The scenarios come first and must fail before the port starts.

---

### Task 1: Comparison harness

**Interfaces:** produces

```python
def call(command: str, run: Run, **options: object) -> int: ...   # CI_KIT_RELEASE_ENGINE=python (default) | bundle

@dataclass(frozen=True)
class Trace:
    code: int; stdout: str; stderr: str; outputs: str; summary: str
    calls: tuple[Call, ...]                   # git and gh, in order; payloads as parsed JSON, with types
    refs: Mapping[str, str]                   # of the bare repository, with tree and commit bytes
    github: Mapping[str, object]              # pulls, bodies, comments, releases, auto-merge
    waits: tuple[float, ...]                  # seconds of every wait
    checkout: str                             # status, local refs and worktrees of the clone

def compare(scenario: Scenario, first: Engine, second: Engine) -> list[str]: ...
```

What exists and is reused: `Origin` (a bare repository with clones), `StatefulGh` (all routes that the commands use, with scripted failures), `FakeClock`, the four fixture classes, and 115 flow tests in `test_release_flow_{cut_refresh,guard_tag,back_merge,chain}.py`.

- [ ] **Step 1: `gh` shim.** An executable `gh`, first on `PATH`, that sends its arguments and stdin over a loopback socket to a `StatefulGh` in the test process and returns stdout, stderr and exit code as the real `gh` does. An unknown route fails the scenario. Two decisions:
  - The renderer's form, `gh api repos/O/R/pulls/N`, is answered from the `sources` of the tests, as `fake_gh_bin` does today. From `StatefulGh.prs` it would get 404 and never see a title or a body, so equal results would prove nothing.
  - On a GraphQL error the real `gh` prints `gh: <message>` and exits with 1 (tried), while `StatefulGh` returns the body. The shim does what `gh` does.
- [ ] **Step 2: `git` shim.** It records the arguments and then runs the real `git`. Each side starts from its own copy of the same origin, in the same path, one after the other. With fixed `GIT_AUTHOR_DATE` and `GIT_COMMITTER_DATE` both sides must create identical commit SHAs. The test process needs the same dates, because it builds the origin and makes GitHub's merges. The random directory in `worktree add` and `worktree remove` is replaced before the comparison.
- [ ] **Step 3: Time.** Every wait is a call over the socket to `FakeClock` in the test process, because 8 back-merge tests change GitHub when the clock reaches a time (`clock.at`).
  - `clock.mjs`, loaded with `node --import`, replaces `Date`, `performance.now` and the global `setTimeout`. It does not reach `node:timers` and `node:timers/promises` (tried), so the port waits only through the global `setTimeout`.
  - The Python driver replaces the defaults of `back_merge`, never `time.sleep`, which `subprocess` uses too.
- [ ] **Step 4: Route the 115 flow tests through `call`.** With the default engine nothing changes. For the bundle, `call` writes the in-memory configuration to `.ci/modules/release.yml` and hides it in `.git/info/exclude`. The test that checks `status --ignored` needs an exception for it. About 20 tests stay Python only: they patch Python internals, call helpers, or expect a GraphQL text that production never shows (`test_release_flow_back_merge.py`, lines 288, 298, 308 and 369). Each gets a named counterpart. For example, the push race is made by the `git` shim, which pushes a commit just before the real push.
- [ ] **Step 5: Mixed chains.** A scenario can name an engine for each step and a point where the process is killed: after call number N.
- [ ] **Step 6: Prove that the harness fails.** In `test_compare_release.py` these fake candidates must be reported: one more GET, two calls swapped, another payload byte, a push with `--force`, another tree with the same message, a missing comment, exit code 0 instead of 1.
- [ ] **Step 7: Run it in CI** as a new job `release` in `cli-pilot.yml`, Python against Python. The four suites take about 280 seconds on a developer machine, so split them over a matrix, not into the job `commands`. Add the paths `tests/test_release_*.py`, `tests/release_*.py`, `tests/fixtures/release-*/**` and `.github/workflows/release*.yml`. Expected: 0 differences.
- [ ] **Step 8: Commit** as `test(cli): compare release commands by their effects`.

### Task 2: Notes renderer

**Interfaces:** produces `renderRelease(input): { heading: string; notes: string }`, `writeReleaseSection(changelog, heading, notes): string`, `topSection(changelog): { start: number; end: number; text: string }`, `topSectionInfo(changelog): { version: string; source: string | null } | null`, `loadSources(gh, repository, numbers): Sources`. There is no new public command. The comparison calls the module through a test driver.

- [ ] **Step 1: Fixtures**, each compared byte for byte with `scripts/enrich_release_notes.py`:
  - the scenarios of `test_enrich_release_notes.py` (44 tests) and `test_release_render.py` (28 tests), with their literal expected texts also as TypeScript unit tests;
  - the four recorded releases in `tests/fixtures/release-notes-replay`;
  - at least 10,000 generated releases with a fixed seed: pull request bodies built from headings, open and nested fences, comments, `<details>`, Renovate tables, `\r`, U+0085, U+2028, emoji, `İ`, `ß`, long `s`, and notes around the limit of 60,000 characters.
- [ ] **Step 2: Live comparison in CI.** The Python run records the answers of GitHub, and the TypeScript run gets the recorded ones. A request that was not recorded is a difference. So an edited pull request cannot cause a false alarm. It renders the range since the last tag, and the last 100 merged pull requests of ci-kit as one release. A trial of the Python side on 1,110 merged pull requests of twelve public repositories took 0.3 seconds without the network; 591 of them hold characters outside the 16-bit range, 291 a Renovate table.
- [ ] **Step 3: Port.** Decisions the tests do not fix:
  - Do not reuse `sections()` of `pr-contract.ts`. It names `## Highlight` differently, removes comments and keeps trailing spaces. On 21,159 bodies (1,159 real, 20,000 generated) 2,144 results differed.
  - Lines split only at `\n`, as in Python's `_lines`. Patterns get explicit classes for `\s`, `\w` and `\d`, and `(?=\n?$)` where Python uses `$`.
  - Length and sort order count code points. Tables that merge or sort by `casefold()` need a real case folding: `toLowerCase()` gives another result for 297 characters (Python 3.15 and Node.js 26, both Unicode 17). Ship the exceptions as a table generated from Python, with a test that compares all characters on Python 3.15 and Node.js 24.
  - Names from pull requests are keys of a `Map`, never of an object.
- [ ] **Step 4: Cross check of the fixed point**, the answer to "a branch cut by one version, checked by the other". For every fixture: Python writes the section, TypeScript renders it again for the same source commit and leaves the file unchanged, and the reverse. `sectionAt` of either version returns the same notes from either file. With tasks 3 and 5 the same is repeated on whole branches: Python cuts, TypeScript refreshes and pushes nothing, TypeScript guards, and the reverse.
- [ ] **Step 5: Commit** as `chore(cli): port the release notes renderer`.

**What depends on equal bytes.** `guard` does not: `prepare.check` compares the version, the source commit in the marker and the version files, never the text. A release branch with an edited notes line passes it (tried on the 5.2.0 branch). `refresh` does: any differing byte becomes a `chore(release): refresh` commit. `tag` publishes the committed section and does not render, so only the extraction must agree.

### Task 3: `guard` and the shared modules

**Interfaces:** consumes `topSectionInfo`. Produces `guard(run, { headRef, headRepository }): Promise<number>`, `loadConfig(root): ReleaseConfig`, `checkVersionFiles(root, config, version): string[]`, `lastTag(repo, ref): string | null`, `isGenerated(subject): boolean`, and `class ReleaseError { status?: number }`.

- [ ] **Step 1: Fixtures**: the guard tests, `tests/fixtures/release-version-files`, the 8 tests of the configuration, and version files with CRLF, a byte order mark, invalid UTF-8, a symlink, a glob that matches nothing and a path outside the repository.
- [ ] **Step 2: Live comparison**: `guard` on the merged release branches of ci-kit 4.6.0 to 5.2.0. Check out the second parent of the tag, set `origin/main` to the first parent and delete the later tags locally. Python passes all five with no API call (tried).
- [ ] **Step 3: Port.** Read the configuration with `yaml` in 1.1 mode. The library differs from PyYAML in a few inputs: it refuses duplicate keys, reads `1e3` as a number and `y` as true, and only warns about an unknown tag. Treat warnings as errors and test that no such file turns a refusal into a pass. Start `git` with an unlimited output buffer. Convert `\r\n` and `\r` to `\n` where Python reads text, not where it reads bytes.
- [ ] **Step 4: Register `release guard`** in the CLI. Errors go to stderr and, under GitHub Actions, to an annotation, in Python's order.
- [ ] **Step 5: Compare** and commit as `chore(cli): port the release guard`.

### Task 4: `cut --dry-run`

**Interfaces:** consumes tasks 2 and 3. Produces `releaseRange(repo, last, head, gh): Commit[]`, `nextVersion(...)`, `updateVersionFiles(...)`, `prepare(...)` and `cut(run, { ref, bump, version, dryRun })`. Until task 5 the CLI requires `--dry-run`.

- [ ] **Step 1: Fixtures**: the 67 tests of `test_release_commits.py`, the 1,112 version cases of `release-parity`, the 12 histories of `release-history`, and generated histories with reverts, squash merges, back-merges, hotfixes, `BEGIN_COMMIT_OVERRIDE` blocks and `Release-As`. The list of commits must be equal, not only the version.
- [ ] **Step 2: Live comparison** on `dev`, recorded and replayed as in task 2, with a `gh` that refuses everything except GET. Expected: same version, same notes, 0 writes, a clean checkout.
- [ ] **Step 3: Port.** `--version ""` means "not given", because the workflow always passes it; commander accepts it as a separate argument (tried). Version parts are `BigInt`. "Nothing to release" exits with 3.
- [ ] **Step 4: Compare** and commit as `chore(cli): port the dry run of release cut`.

### Task 5: `cut` and `refresh`

- [ ] **Step 1: Run the 48 tests of `test_release_flow_cut_refresh.py` with the bundle.** Expected before the port: they fail.
- [ ] **Step 2: Add mixed scenarios**: cut in one language and refresh in the other; a kill after the push and before the pull request, resumed by the other language; a second cut from an older `dev`; a push by somebody else between fetch and push. In the last one nothing of theirs may disappear.
- [ ] **Step 3: Port.** `cut` pushes with `--force-with-lease=refs/heads/release/X.Y.Z:` (create only), `refresh` without any force option. A test looks for `--force`, `+refs` and `--delete` in every recorded push. The checklist in the pull request body keeps its ticks.
- [ ] **Step 4: Keep the refusal of planted files.** Python refuses a branch that tracks the renderer's path. TypeScript refuses a branch that tracks any path below `.toolkit/` (`git ls-files -- .toolkit`), also with exit 1. The wording and this `git` call are the accepted difference.
- [ ] **Step 5: Replay past releases** 4.6.0, 4.6.1, 5.0.0, 5.1.0 and 5.2.0 in both languages. A local bare repository gets the state of that day: `main` at `vX^1`, the release branch at `vX^2`, `dev` at their merge base, no later tag. `gh` sends only GETs, recorded as in task 2, but answers 404 for the tag `vX`, and records writes without sending them. Without the 404 `refresh` stops before it renders. Expected: exit 0, no push, and `POST pulls` with the notes. Python does this in all five (tried).
- [ ] **Step 6: Compare** and commit as `chore(cli): port release cut and refresh`.

### Task 6: `back-merge`

- [ ] **Step 1: Run the 35 tests of `test_release_flow_back_merge.py` with the bundle**, and the mixed scenarios: a kill after the marker commit, after the branch and after the pull request.
- [ ] **Step 2: Port.** Same waiting times (5 and 30 seconds), the same limit of 45 minutes and the same texts. Output appears while the command waits; Python shows it at the end. That is an accepted difference in time, not in text.
- [ ] **Step 3: Compare** and commit as `chore(cli): port the release back-merge`.

### Task 7: `tag`

- [ ] **Step 1: Write the refusal tests first**, in `plugins/builtin/release/test/tag.test.mjs` and as scenarios. In each of them `POST git/refs` must never be sent: a push that is no release merge; a pull request from a fork; a pull request that is not merged, or merged as another commit; a commit without a second parent; a second parent that is not the reviewed head; a tree that differs from it; a top section of another version; an existing tag on another commit (`CIK-REL-009`, `-010`, `-011`).
- [ ] **Step 2: Generate at least 2,000 states** with a fixed seed from the fields above. For each, TypeScript sends `POST git/refs` exactly when Python does, with the same name and SHA. Both sides run in-process through a test driver; one process per state would take about 40 minutes. At least a quarter of the states must end in a tag.
- [ ] **Step 3: Add the race**: the tag appears on another commit between GET and POST. The POST gets 422, `CIK-REL-009` follows and no Release is made.
- [ ] **Step 4: Port and run the 30 tests of `test_release_flow_guard_tag.py`** and the two chain tests with the bundle. A kill between tag and Release is finished by the other language.
- [ ] **Step 5: Replay the five releases of task 5**, now with `main` at `vX` and a `gh` that answers 404 for the tag and the Release. Expected: `POST git/refs` with the historical SHA, and a Release with the published body. Python does this in all five (tried).
- [ ] **Step 6: Compare** and commit as `chore(cli): port the release tag`.

## What can break equality

Each line is a fixture in the task in brackets.

- **Text:** Python's text mode turns `\r\n` and `\r` into `\n`. `splitlines()` also splits at `\v`, `\f`, U+001C to U+001E, U+0085, U+2028 and U+2029 (2, 3).
- **Unicode:** `\s`, `\w`, `\d`, `casefold()`, length and sort order (2, 4).
- **Numbers and dates:** integers above 2^53 in API answers; the date in the heading is UTC (2, 4).
- **`gh`:** no retry anywhere, 60 seconds per call, then SIGKILL. An HTTP status is read from stderr. Lists are one page of 100, and the commands do not follow further pages. The renderer has no time limit today; it gets the same 60 seconds, an accepted difference (1, 2).
- **`git`:** the texts of `--porcelain` pushes, output above 1 MB, a shallow clone (3, 5). Language and time zone are fixed by the harness to values that differ from the runner's.
- **Accepted differences in wording only:** usage errors of argparse, reasons from the YAML, JSON and schema readers, and system errors such as a missing program.
- **Tokens:** the commands pass `GH_TOKEN` through and never print it. A test puts a marker in the token and looks for it in every output (1).

## Owner step: rehearsal

**Starts only on the owner's word. It publishes and changes things outside this repository.** It needs [part B of the switch plan](2026-12-22-cli-ts-switches.md#part-b--the-first-cli-release): the release workflow for `cli-vX.Y.Z`, a ruleset for `cli-v*` tags like the existing one for `junit-canary-*`, and the pin file. The commands of waves 1 and 2 are planned as generated steps and do not download the file. So part B downloads it first in ci-kit's own CI, without a token.

- [ ] **Step 0: Publish the file.** After task 7, publish `cli-vX.Y.Z` from `dev`. The rehearsal and S1 to S4 pin this one SHA-256. A defect means a new version and a full new rehearsal. One file holds all commands, so a later fix to any of them also replaces `tag`. Therefore the CI job `release` also runs when the pin file changes, and then tests the downloaded pinned file instead of a fresh build.
- [ ] **Step 1: Build one branch with all four switched workflows.** In each, two steps before "Mint release token" replace "Set up Python" and "Install ci-kit": `actions/setup-node`, pinned by SHA, with version 24 and `package-manager-cache: false`; then a download of the CLI without a token into `$RUNNER_TEMP`, checked against the SHA-256 from the pin file in `.toolkit`. A failed download stops the job before a token exists.
- [ ] **Step 2: Pin the sandbox** `quokkify/ci-kit-sandbox-release` to the commit of that branch, by hand in its `release.yml`. The drift check ignores the version after `@`, so `ci / plan` should stay green.
- [ ] **Step 3: Repeat the scenarios 1, 3, 4, 5, 6, 9, 10 and 11** of the [rehearsal log](2026-12-11-release-flow-4-rehearsal.md#scenarios): normal release, fix before release, cancel, hotfix, hotfix during an open release, conflict, red check, re-run and double dispatch.
- [ ] **Step 4: Rehearse the way back**: cut with TypeScript, then let Python refresh, tag and back-merge by hand, as below.
- [ ] **Step 5: Add the results to a rehearsal log** and give it to the owner.

## Owner step: switches

Four pull requests, one workflow each (S2 also changes `release.yml`), merged only by the owner. Python stays until all four have worked.

| Switch | Takes effect in ci-kit | After it |
| --- | --- | --- |
| S1 `release-guard.yml` | on the next release branch | |
| S2 `release-branch.yml` | `cut` at once, because it runs from `dev`; `refresh` on the next release branch | One real ci-kit release with S1 and S2. Cherry-pick one fix onto its release branch, so that `refresh` pushes a commit: on the last six release branches it was skipped |
| S3 `release-back-merge.yml` | in the release that carries it | |
| S4 `release-tag.yml` | in the release that carries it | One real ci-kit release with S3 and S4 |

**The release that carries S4 is itself tagged by the new command.** GitHub takes the workflow for `tag` and `back-merge` from the merge commit on `main`. That is why the rehearsal comes first and `tag` last.

Each switch also changes the rules that fix the exact steps: `release_flow_workflow_errors` in `scripts/validate.py` (from line 1344), the fixtures in `tests/fixtures/release-flow-workflows` (20 for branch, 5 for tag, 3 for guard), `tests/test_release_flow_workflows.py` and `tests/test_privileged_workflow_hardening.py`. The guard keeps its rule "no token".

**The fleet waits for the whole release.** Today `fleet-update` needs only `tag-release`. It starts beside `back-merge` and merges its pull requests itself (`--write --auto-merge`), so consumers can get a version whose back-merge is broken. S2 adds `back-merge` to its `needs` in ci-kit's `release.yml`, and the removal of Python takes it out again. The weekly write run on Monday at 04:17 UTC ignores this rule. If a back-merge is still broken, disable `copier-fleet-auto-update.yml` before Monday. The present rule is fixed in `scripts/validate.py` (line 182) and `tests/test_own_release.py` (line 145).

**Way back.** With that rule, consumers stay on their version until tag and back-merge have worked. A consumer release that is open during the change finishes in the old language, because its branch and merge commit keep the old `@vX.Y.Z`.

| Broken | Repair |
| --- | --- |
| `cut` | Revert S2 on `dev` and cut again |
| `refresh`, `guard` | Revert on `dev` and cherry-pick the revert onto the release branch. A guard that fails blocks the merge; task 3 tests that it does not pass where Python fails |
| `tag`, `back-merge` | A revert on `dev` does not help, and a re-run uses the same file. A maintainer runs `ci-kit release tag` or `back-merge` from a checkout of the last Python version. Both continue where the run stopped. `cut`, `tag` and `back-merge` have been run by hand in the sandbox [before](2026-12-11-release-flow-4-rehearsal.md#the-engine-against-github-without-the-app). Then start `copier-fleet-auto-update.yml` by hand and revert the switch on `dev`. A hotfix branch starts from `main`, so cherry-pick the revert onto it |
| A consumer, before its release is merged | Set its `release.yml` back to the previous ci-kit version by hand; the drift check ignores the version after `@`. Then fix forward in ci-kit |
| A consumer, after the merge to `main` | A changed `release.yml` comes too late. Run `tag` by hand from the last Python version, start the repository's publish workflow if it has one, then run `back-merge` by hand |
| A wrong tag | It stays. Release the next patch version |

There is no variable that selects the language. It would keep Python, pip and two sets of step rules in every job with a write token.

## Owner step: remove Python

One pull request after both real releases.

- **Delete:** `flow.py`, `back_merge.py`, `prepare.py`, `files.py`, `version.py`, `config.py`, most of `commits.py`, the five commands in `cli.py`, `scripts/enrich_release_notes.py`, and their tests, whose expected values then live in the TypeScript tests. Also `tests/test_ci_kit_release_cli.py`, the weights of the deleted suites in `scripts/run_test_suites.py` and the renderer's path in `cli-pilot.yml`.
- **Keep, at the same import paths:** `branch_model.py` (imported by `fleet_health.py`, `migrate_release_flow.py`, `reconcile_ruleset.py` and `verify_ci_gate.py`); from `commits.py` only `VERSION_PATTERN`, `is_generated` and `last_tag` (`verify_ci_gate.py`, `doctor.py`); `doctor.py`, `gh.py` and `errors.py`. So no fleet script changes. A test compares the few names that then exist twice.
- **Keep `schemas/release.v1.json`:** `plan.py` reads it too.
- **Move:** `StatefulGh`, `Origin` and the scenarios stay as the test bed of the bundle, with the recorded traces as expected values. `test_release_replay.py` needs a TypeScript version.
- **Update:** `CONTRIBUTING.md`, `docs/versioning.md`, and the tests that load the renderer (`test_pr_contract.py`, `test_v5_upgrade.py`, `test_v5_cleanup.py`, `deletion_only.py`, `test_copier_update_workflow.py`) or call `load_config` (`test_own_release.py`, `test_modules_render.py`). Take `back-merge` out of the `needs` of `fleet-update`.

## Decisions for the owner

**Decision 0: port `release` now, or decide on it together with Copier (T5)?** This wave does not bring the CLI to one language: `plan`, `doctor`, `release doctor`, `add`, `update` and `drift` stay in Python until the Copier decision. About 2,830 new lines, plus 1,800 for tests, would replace about 2,700, and no rule gets simpler. If T5 keeps Copier, the CLI stays in two languages with either option. A is recommended because the main reason for the port, one language, can only be judged at T5.

| Option | Gain | Cost |
| --- | --- | --- |
| **A. A small lock file now, the port with T5** (recommended) | One pull request with little code. All four jobs install six packages (PyYAML, jsonschema and what they need; `tag` and `refresh` ran with only these) and the 3 build packages: 9 instead of 29. `guard` gets a lock, which it does not have today. At T5 one language is within reach, or it is clear that it is not | The pull request changes all four shipped release workflows, the exact install step in `scripts/validate.py`, the hardening tests and the lock rules. It reaches 13 consumers and needs a real release to prove it. Python and the handover of the renderer stay in jobs with a write token. If the port follows at T5, its 4,600 lines are postponed, not saved. The order of 22 December changes: T5 no longer waits for T4. Changes to the release code until then must be checked against this plan |
| **B. Port now, as planned here** | Keeps the order of 22 December. One verified file and no Python in jobs with a write token, and `guard` no longer installs without a lock. The design and its critique are fresh, and the harness also protects later changes | About 4,600 lines to write and review, a rehearsal, four switches, and two releases with both languages in the release jobs |

Decisions 1 to 4 matter only for the port.

| # | Question | Recommendation |
| --- | --- | --- |
| 1 | Port `doctor` now? | No. Leave it in Python and move it with the [ruleset reconciler](../../research/scripts-to-typescript.md#ruleset-reconciler), if that is ported at all. Until then 860 lines of release Python stay |
| 2 | Delete `scripts/capture_release_fixtures.py` when Python goes? | Yes, as the [assessment](../../research/scripts-to-typescript.md#capture_release_fixturespy) proposes. It imports the deleted modules and only recreates fixtures that are already committed. Keep the fixtures |
| 3 | Accept both languages for two ci-kit releases? | Yes. It is the shortest time in which `tag` can prove itself, and Python is the way back meanwhile |
| 4 | Where is the CLI downloaded for the first time? | In ci-kit's own CI, without a token, before the rehearsal. The switches of waves 1 and 2 need no download, so otherwise it would happen in a job that releases |

## Not verified

- Which part of "Install ci-kit" pip spends on Copier on the runner; the comparison of the two lock files was measured on a developer machine.
- That the sandbox runs a workflow pinned to an unmerged commit without a drift finding. This was only read in `drift.py`.
- That a re-run takes the workflow file of the original commit is GitHub's documented behaviour. It was not tried here.
