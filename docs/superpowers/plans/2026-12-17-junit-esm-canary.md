# JUnit ESM canary implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish the pilot's JUnit collector as a reproducible single ESM pre-release, run it in shadow mode next to
the JUnit Action in `path-of-exile-starter`, and count the evidence that C5 decides on.

**Architecture:** Three pull requests and two owner gates.

1. **PR 1** (into `feat/cli-junit-pilot`) adds `--version`, a tag gate and the `junit-canary.yml` workflow.
2. **Owner gate.** The owner protects the tag pattern and pushes the first tag, which publishes the pre-release.
3. **PR 2** (into `path-of-exile-starter` `dev`) adds one Node script that downloads, verifies, runs and compares, plus
   one shadow step after each of the three JUnit Action calls.
4. **PR 3** (into `feat/cli-junit-pilot`) adds the script that counts runs for the success decision.

**Tech Stack:** TypeScript 5.9.3, esbuild 0.28.2, commander 14.0.2, `node:test`, GitHub Actions, `gh`.

**Spec:** [`docs/superpowers/specs/2026-12-17-junit-esm-canary-design.md`](../specs/2026-12-17-junit-esm-canary-design.md)

## Global Constraints

- Node 24 on the runner. No new npm dependency in the pilot or in the consumer.
- Tag `junit-canary-v<MAJOR.MINOR.PATCH>`. Asset `ci-kit-junit-<version>.mjs` and `ci-kit-junit-<version>.mjs.sha256`
  in `sha256sum` format. Each new build gets a new tag; there is no mutable alias.
- Release with `gh release create <tag> --prerelease --latest=false --verify-tag`. Only the release job has
  `contents: write`; every other job has `contents: read`.
- Every action is SHA-pinned with a `# vX.Y.Z` comment. Every checkout sets `persist-credentials: false`.
- The JUnit Action, its README, the release flow, `dev`, `main` and the fleet stay unchanged.
- The shadow step never changes a job's result: `if: always()`, `continue-on-error: true`, `timeout-minutes: 2`.
- Annotation copy is exact:
  - `::notice title=JUnit canary shadow::match`
  - `::warning title=JUnit canary shadow::<field> action=<value> canary=<value>`
  - `::warning title=JUnit canary unavailable::<reason>`
- Public repositories: no employer information, machine paths or tokens in code, commits or pull requests.
- All pull requests open as Draft. Merging any of them, changing the ruleset and pushing a tag need the owner's word.

## Review Focus

1. **A consumer run is cancelled** (`test.yml` has `cancel-in-progress: true`) or a job dies before the shadow step. It
   must never count as a difference. Tests: Task 5 `cancelled action step is unavailable`; Task 7
   `runs without any shadow verdict are ignored` and `a missing or unavailable verdict makes the run unavailable`.
2. **The pinned version is wrong, or the asset is not uploaded yet (HTTP 404).** The result is "unavailable" and the job
   stays green. Test: Task 5 `download failure is unavailable`.
3. **The canary prints its own workflow commands**, for example `::warning::No regular JUnit XML files matched`. They must
   not become job annotations. Test: Task 5 `canary output cannot issue workflow commands`.
4. **The canary writes to the job's real `GITHUB_OUTPUT` or `GITHUB_STEP_SUMMARY`.** It must not. Test: Task 5
   `job outputs and summary stay untouched`.
5. **A tag names the wrong version.** Nothing is published. Tests: Task 2 gate tests. The ancestor check runs in the
   `gate` job (Task 3).

---

## PR 1: release from the pilot branch (C3)

Worktree `~/Code/quokkify/.worktrees/ci-kit/feat-junit-canary-release`, branch `feat/junit-canary-release` from
`origin/feat/cli-junit-pilot`. Run `pnpm install --frozen-lockfile --ignore-scripts` once, then `pnpm build`.

### Task 1: `--version` and a versioned, repeatable bundle

**Files:**

- Create: `packages/cli/src/version.ts`
- Modify: `packages/cli/src/main.ts`, `packages/cli/build.mjs`
- Test: `packages/cli/test/cli.test.mjs` (add one test), `packages/cli/test/bundle.test.mjs` (new)

**Interfaces:**

- Produces: `versionLine(entry: URL): string` in `packages/cli/src/version.ts`. It returns
  `ci-kit-preview <version> commit=<commit> sha256=<hex of the file at entry>`.
- Produces: `node packages/cli/build.mjs [outfile]`. The outfile defaults to `dist/ci-kit.mjs`, so `pnpm bundle` and
  `cli-pilot.yml` are unchanged.
- Produces: the bundle's version comes from the `version` field of `packages/cli/package.json`, and its commit from
  `git rev-parse HEAD`. Both are injected with esbuild `define` as `__CI_KIT_VERSION__` and `__CI_KIT_COMMIT__`.
- Produces: the workspace build (`tsc`) prints version `workspace` and commit `unknown`.

- [ ] **Step 1: Write the failing tests**

```js
// packages/cli/test/cli.test.mjs
test("--version names the workspace build and its file digest", async () => {
  const { stdout, stderr } = await promisify(execFile)(process.execPath, [
    cli,
    "--version",
  ]);
  const digest = createHash("sha256")
    .update(await readFile(cli))
    .digest("hex");
  assert.equal(
    stdout,
    `ci-kit-preview workspace commit=unknown sha256=${digest}\n`,
  );
  assert.equal(stderr, "");
});

// packages/cli/test/bundle.test.mjs: cwd is the repository root; bundle twice into a temp dir
test("bundle is repeatable and --version names version, commit and digest", async (t) => {
  // run: node packages/cli/build.mjs <tmp>/a.mjs, then the same with <tmp>/b.mjs
  assert.deepEqual(await readFile(a), await readFile(b));
  // version: from packages/cli/package.json; head: from `git rev-parse HEAD`
  assert.equal(
    stdout,
    `ci-kit-preview ${version} commit=${head} sha256=${sha256(a)}\n`,
  );
});
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `pnpm build && pnpm --filter @quokkify/ci-kit test`
Expected: both new tests fail. The first gets commander's "unknown option" error; the second gets a bundle with no
`--version`.

- [ ] **Step 3: Implement `versionLine`, register `--version` in `main.ts`, and add the outfile argument and `define` in
      `build.mjs`**

- Declare the globals as `declare const __CI_KIT_VERSION__: string | undefined;`, the same for the commit. Read each
  through a `typeof … === "string"` guard, so the `tsc` build falls back to `workspace` and `unknown`.
- `main.ts` passes `new URL(import.meta.url)`. That is the bundle file when bundled, and `dist/main.js` otherwise.
- Hash the file only when `--version` is given. `tests/cli/compare_junit.py` measures startup time.
- `build.mjs` fails with a clear message when `git rev-parse HEAD` fails.

- [ ] **Step 4: Run the tests and the existing parity check**

Run: `pnpm build && pnpm test && pnpm bundle && pnpm bundle && python3 tests/cli/compare_junit.py --bundle dist/ci-kit.mjs`
Expected: all pass. The two `pnpm bundle` runs leave identical bytes, as `cli-pilot.yml` checks.

- [ ] **Step 5: Commit**

```bash
git add packages/cli/src/version.ts packages/cli/src/main.ts packages/cli/build.mjs packages/cli/test/cli.test.mjs packages/cli/test/bundle.test.mjs
git commit -m "feat(cli): print the canary version, build commit and file digest"
```

### Task 2: tag gate

**Files:**

- Create: `packages/cli/canary/gate.mjs`
- Test: `packages/cli/test/canary-gate.test.mjs`

**Interfaces:**

- Produces: `checkCanaryTag(tag: string, version: string): void`, exported from `packages/cli/canary/gate.mjs`. It
  throws an `Error` on a mismatch.
- Produces: `node packages/cli/canary/gate.mjs <tag>`. It reads `../package.json` relative to the script.
  - On success it prints `tag <tag> matches version <version>` and exits 0.
  - On failure it prints `::error title=JUnit canary gate::<message>` and exits 1.

- [ ] **Step 1: Write the failing tests**

```js
test("accepts the tag that names the package version", () => {
  assert.doesNotThrow(() => checkCanaryTag("junit-canary-v0.1.0", "0.1.0"));
});
test("rejects a tag for another version", () => {
  assert.throws(
    () => checkCanaryTag("junit-canary-v0.1.1", "0.1.0"),
    /tag junit-canary-v0\.1\.1 does not match packages\/cli\/package\.json version 0\.1\.0/,
  );
});
test("rejects toolkit and malformed tags", () => {
  for (const tag of ["v0.1.0", "junit-canary-0.1.0", "junit-canary-v0.1"])
    assert.throws(() => checkCanaryTag(tag, "0.1.0"));
});
test("rejects versions that are not MAJOR.MINOR.PATCH", () => {
  for (const v of ["0.1.0-rc.1", "01.0.0", "0.1"]) {
    assert.throws(
      () => checkCanaryTag(`junit-canary-v${v}`, v),
      /is not MAJOR\.MINOR\.PATCH/,
    );
  }
});
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `node --test packages/cli/test/canary-gate.test.mjs`
Expected: fails with a module-not-found error for `canary/gate.mjs`.

- [ ] **Step 3: Implement `checkCanaryTag` and the command-line entry**

The version must match `^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$`. The tag must equal `junit-canary-v${version}`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `node --test packages/cli/test/canary-gate.test.mjs && node packages/cli/canary/gate.mjs junit-canary-v0.1.0`
Expected: PASS, then `tag junit-canary-v0.1.0 matches version 0.1.0`.

- [ ] **Step 5: Commit**

```bash
git add packages/cli/canary/gate.mjs packages/cli/test/canary-gate.test.mjs
git commit -m "feat(cli): refuse a canary tag that does not match the package version"
```

### Task 3: `junit-canary.yml` workflow and the Copier check

**Files:**

- Create: `.github/workflows/junit-canary.yml`

**Interfaces:**

- Consumes: `node packages/cli/build.mjs <outfile>` and `--version` (Task 1), and `node packages/cli/canary/gate.mjs <tag>`
  (Task 2).
- Produces: a release `junit-canary-v<version>` with the two assets. The workflow uploads the artifacts
  `bundle-Linux` and `bundle-macOS`, each holding `ci-kit-junit-<version>.mjs`.

**Triggers:**

- `push` of tags `junit-canary-v*`.
- `pull_request` with paths `.github/workflows/junit-canary.yml`, `packages/**`, `plugins/**`, `package.json`,
  `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `turbo.json` and `tsconfig.base.json`: everything that changes the
  published bytes or the version.

Top-level `permissions: contents: read`. `concurrency` group `junit-canary-${{ github.ref }}`, with
`cancel-in-progress: false`.

**Jobs.** Each job sets `timeout-minutes`.

| Job       | Runs on                                       | When                                 | Does                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| --------- | --------------------------------------------- | ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `gate`    | `ubuntu-latest`, 5 min                        | always                               | Checkout with `fetch-depth: 0`, then `git fetch --no-tags origin "+refs/heads/$PILOT_BRANCH:refs/remotes/origin/$PILOT_BRANCH"`, with `PILOT_BRANCH: feat/cli-junit-pilot` in job `env`. Run `gate.mjs` with `$GITHUB_REF_NAME` on a tag, or with the tag built from the package version on a pull request. On a tag, `git merge-base --is-ancestor "$GITHUB_SHA" "refs/remotes/origin/$PILOT_BRANCH"`; on a pull request, `git rev-parse --verify` of that ref. Running on pull requests proves this path before the first tag |
| `build`   | matrix `ubuntu-latest` and `macos-15`, 12 min | always                               | Do the setup-node, pnpm install and `pnpm build` steps exactly as `cli-pilot.yml` does them. Bundle twice with `node packages/cli/build.mjs` to two paths and `cmp` them. Copy one to `ci-kit-junit-<version>.mjs`, run it with `--version`, and print `shasum -a 256`. Upload `bundle-${{ runner.os }}` with `if-no-files-found: error` and `retention-days: 7`                                                                                                                                                                |
| `compare` | `ubuntu-latest`, 5 min, `permissions: {}`     | always, needs `build`                | Download both artifacts and `cmp` the two files. This runs on pull requests too, so Linux/macOS identity is proven before any tag                                                                                                                                                                                                                                                                                                                                                                                               |
| `release` | `ubuntu-latest`, 5 min, `contents: write`     | tag push, needs `gate` and `compare` | No checkout. Download `bundle-Linux` and write `ci-kit-junit-<version>.mjs.sha256` with `sha256sum` from inside the asset's directory, so the file name is bare. Run `gh release create "$GITHUB_REF_NAME" --repo "$GITHUB_REPOSITORY" --verify-tag --prerelease --latest=false` with the title and notes below and both files. `GH_TOKEN: ${{ github.token }}` goes on that step only                                                                                                                                          |
| `verify`  | `ubuntu-latest`, 5 min, `permissions: {}`     | tag push, needs `release`            | No token. Use `curl -fsSL --retry 5 --retry-all-errors` against `https://github.com/$GITHUB_REPOSITORY/releases/download/$GITHUB_REF_NAME/<asset>` and its `.sha256`, then `sha256sum -c`, then `cmp` with `bundle-Linux`. Anonymous `api.github.com`: the release has `prerelease == true`, and `releases/latest` still has a `tag_name` matching `^v[0-9]`                                                                                                                                                                    |

The spec puts the byte and tag checks in the release job. This plan moves them into `gate` and `compare`, which
`release` needs, so the release job can stay without a checkout. The effect is the same: nothing is published unless
every check passes.

**Release copy:**

- Title: `JUnit canary <version>`.
- Notes: `Pre-release canary of the ci-kit JUnit summary as a single ESM file. Shadow use only; the JUnit Action stays authoritative. Commit: <GITHUB_SHA>. SHA-256: <hex>.`

**Pinned actions** (the SHAs already used in this repository):

- `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1`
- `actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce # v7.2.0`
- `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2`
- `actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2`

No other workflow in the pilot triggers on a tag push (checked 17 December 2026).

- [ ] **Step 1: Write the workflow**

- [ ] **Step 2: Lint it**

Run: `actionlint -ignore 'property "workflow_(repository|sha)" is not defined' .github/workflows/junit-canary.yml && python3 scripts/validate.py --static --skip-suites`
Expected: no findings.

- [ ] **Step 3: Check that Copier ignores canary tags**

- Install Copier 9.19.1 from `requirements/fleet.lock` with `--require-hashes`, then clone `ci-kit` from GitHub into a
  scratch directory.
- Create a **local** tag `junit-canary-v0.1.0` at `origin/feat/cli-junit-pilot`. Never push it.
- Call the function `copier update` uses to pick the newest tag when `--vcs-ref` is not given. In 9.19.1 that is
  `get_latest_tag` in `copier/_vcs.py`, called from `copier/_template.py` when no ref is given.

Expected: it returns the newest `v*` tag (`v5.2.0` on 17 December 2026). Paste the command and the output into the pull
request.

- [ ] **Step 4: Commit, push, open the Draft PR and check the PR run**

```bash
git add .github/workflows/junit-canary.yml
git commit -m "ci(cli): publish the JUnit canary as a pre-release from a tag"
git push -u origin feat/junit-canary-release
gh pr create --draft --base feat/cli-junit-pilot --title "feat(cli): publish the JUnit ESM canary as a pre-release"
```

Expected on the PR run:

- `build` passes on both systems and `compare` passes;
- `gate`, `release` and `verify` are skipped;
- `cli-pilot.yml` stays green.

If `compare` fails, stop and report the first differing byte range. Do not loosen the check.

## Owner gate: publish `junit-canary-v0.1.0` (C3)

### Task 4: protect the tag, publish, verify

Claude and the owner do this task, not the builder.

- [ ] **Step 1:** The owner merges PR 1 into `feat/cli-junit-pilot`.
- [ ] **Step 2:** The owner adds `refs/tags/junit-canary-*` to the include list of ruleset `ci-kit/flow/tags`
      (id 29490531).
      Run: `gh api repos/quokkify/ci-kit/rulesets/29490531 --jq '.conditions.ref_name.include'`
      Expected: `["refs/tags/v*","refs/tags/junit-canary-*"]`.
- [ ] **Step 3:** On the owner's word, push an annotated tag `junit-canary-v0.1.0` at the merged pilot head.
- [ ] **Step 4:** Check the run and the release. - The `junit-canary.yml` run passes all five jobs. - `gh release view junit-canary-v0.1.0 --repo quokkify/ci-kit --json isPrerelease,isLatest,assets` shows
      `isPrerelease: true`, `isLatest: false` and two assets. - `gh api repos/quokkify/ci-kit/releases/latest --jq .tag_name` prints `v5.2.0`. - Record the SHA-256 from the `.sha256` asset for Task 6.

## PR 2: shadow step in `path-of-exile-starter` (C4)

Worktree `~/Code/quokkify/.worktrees/path-of-exile-starter/ci-junit-canary-shadow`, branch `ci/junit-canary-shadow`
from `origin/dev`. Never switch branches in the existing clone.

`.github/workflows/test.yml` is the consumer's own file; no Copier module generates it (checked 17 December 2026).

### Task 5: shadow script

**Files:**

- Create: `.github/scripts/junit-canary-shadow.mjs`
- Test: `.github/scripts/junit-canary-shadow.test.mjs`

**Interfaces:**

- Produces: `node .github/scripts/junit-canary-shadow.mjs`, with no arguments. It always exits 0.
- Environment it reads:

| Variable                                      | Meaning                                            | Default                                                |
| --------------------------------------------- | -------------------------------------------------- | ------------------------------------------------------ |
| `JUNIT_CANARY_VERSION`, `JUNIT_CANARY_SHA256` | pinned version and digest                          | required                                               |
| `ACTION_OUTCOME`                              | `${{ steps.junit.outcome }}`                       | required                                               |
| `ACTION_OUTPUTS`                              | `${{ toJSON(steps.junit.outputs) }}`               | required                                               |
| `JUNIT_CANARY_BASE_URL`                       | release download base                              | `https://github.com/quokkify/ci-kit/releases/download` |
| `JUNIT_CANARY_TIMEOUT_MS`                     | limit for the download, and separately for the run | `45000`                                                |
| the eleven Action inputs                      | the call site's `with:` value                      | `ACTION_DEFAULTS`                                      |

- `ACTION_DEFAULTS` is a constant copied from `actions/junit-step-summary/action.yml` at v5.1.0:
  - `JUNIT_PATHS=test-results/**/*.xml`, `WORKING_DIRECTORY=.`, `TITLE=Test results`, `FAIL_ON_MISSING=false`;
  - `MAX_FILES=200`, `MAX_FILE_BYTES=10485760`, `MAX_TOTAL_BYTES=52428800`, `MAX_SCAN_ENTRIES=100000`, `MAX_DEPTH=64`;
  - `LEGACY_CWD=` and `LEGACY_VARIANT=`, both empty.
- Asset URL: `${base}/junit-canary-v${version}/ci-kit-junit-${version}.mjs`. The script checks the SHA-256 before the
  file is ever executed.
- It runs the canary as `process.execPath <file> junit summary --format github`.
  - `cwd` is `GITHUB_WORKSPACE`.
  - The environment is exactly the eleven inputs, plus `PATH`, `GITHUB_WORKSPACE`, and `GITHUB_OUTPUT` and
    `GITHUB_STEP_SUMMARY` pointing at fresh temporary files.
  - It captures the canary's stdout and stderr and prints them after the verdict, between
    `::stop-commands::<random token>` and `::<token>::`.
- It parses the canary's output file as `key=value` lines, splitting at the first `=` and ignoring other lines.
- It compares fields in this order: `files`, `tests`, `passed`, `failures`, `errors`, `skipped`, `duration`,
  `has-failures`, `outcome`.
  - `outcome` is the Action's `success` or `failure` against the canary's `success` (exit 0) or `failure` (any other
    exit).
  - A missing value prints as `<none>`.
  - Annotation messages are escaped by the workflow-command rules: `%` becomes `%25`, CR becomes `%0D` and LF becomes
    `%0A`.
- "Unavailable" reasons, exactly:
  - `action step <outcome>`, for any outcome other than `success` or `failure`;
  - `download failed (<HTTP status or error>)`;
  - `digest mismatch`;
  - `canary timed out after <ms> ms`;
  - `shadow error: <message>`, for anything else, including unparseable `ACTION_OUTPUTS`.

- [ ] **Step 1: Write the failing tests**

Each test serves a generated fake canary from a local `node:http` server and computes its SHA-256. It then runs the
script with `execFile` and checks the first stdout line and the exit code, which is 0 in every case.

| Test                                                     | Setup                                                                          | Expected first line                                                                           |
| -------------------------------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- |
| `match when outputs and success agree`                   | same 8 outputs, Action `success`, canary exits 0                               | `::notice title=JUnit canary shadow::match`                                                   |
| `reports each differing field`                           | Action `tests=3 passed=2`, canary `tests=4 passed=3`                           | two lines: `…::tests action=3 canary=4`, then `…::passed action=2 canary=3`                   |
| `compares outcome as success against non-success`        | Action `failure` and canary exit 2 → match; Action `failure` and canary exit 0 | `…::outcome action=failure canary=success`                                                    |
| `empty outputs on both sides match`                      | `ACTION_OUTPUTS={}`, Action `failure`, canary writes nothing and exits 2       | `…::match`                                                                                    |
| `cancelled action step is unavailable`                   | `ACTION_OUTCOME=cancelled`                                                     | `::warning title=JUnit canary unavailable::action step cancelled`                             |
| `download failure is unavailable`                        | server answers 404                                                             | `…unavailable::download failed (HTTP 404)`                                                    |
| `digest mismatch is unavailable and never runs the file` | wrong digest; fake writes a marker file if run                                 | `…unavailable::digest mismatch`, and no marker file                                           |
| `canary timeout is unavailable`                          | `JUNIT_CANARY_TIMEOUT_MS=300`, fake sleeps 5 s                                 | `…unavailable::canary timed out after 300 ms`                                                 |
| `job outputs and summary stay untouched`                 | real `GITHUB_OUTPUT` and `GITHUB_STEP_SUMMARY` hold `previous`                 | both files still hold exactly `previous`                                                      |
| `canary output cannot issue workflow commands`           | fake prints `::error::boom`                                                    | `::error::boom` appears only between the stop-commands markers                                |
| `passes Action inputs and defaults to the canary`        | step sets `JUNIT_PATHS` and `TITLE`; fake dumps its environment to a file      | the eleven values are the two set ones plus `ACTION_DEFAULTS`, and `ACTION_OUTPUTS` is absent |

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `node --test .github/scripts/junit-canary-shadow.test.mjs`
Expected: fails with module not found.

- [ ] **Step 3: Implement the script**

Download with `fetch` and `AbortSignal.timeout`. Hash with `node:crypto`. Run with `execFile` and a `timeout`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `node --test .github/scripts/junit-canary-shadow.test.mjs`
Expected: 11 passing.

- [ ] **Step 5: Commit**

```bash
git add .github/scripts/junit-canary-shadow.mjs .github/scripts/junit-canary-shadow.test.mjs
git commit -m "ci(tests): add the JUnit canary shadow comparison script"
```

### Task 6: wire the shadow step into `test.yml`

Start only after Task 4 has published the release.

**Files:**

- Modify: `.github/workflows/test.yml`

**Interfaces:**

- Consumes: `node .github/scripts/junit-canary-shadow.mjs` (Task 5), and the version and digest from Task 4.

- [ ] **Step 1: Edit the workflow**

- Add `JUNIT_CANARY_VERSION: "0.1.0"` and `JUNIT_CANARY_SHA256: "<digest from Task 4>"` to the workflow-level `env`.
- Give each of the three "Publish JUnit summary" steps `id: junit`. Change nothing else in them.
- Right after each of those steps, add:

```yaml
- name: Compare JUnit canary (shadow)
  if: ${{ always() }}
  continue-on-error: true
  timeout-minutes: 2
  env:
    ACTION_OUTCOME: ${{ steps.junit.outcome }}
    ACTION_OUTPUTS: ${{ toJSON(steps.junit.outputs) }}
    JUNIT_PATHS: ${{ matrix.results_path }}/build/test-results/**/TEST-*.xml # same as the Action step
    TITLE: ${{ matrix.name }} test results
  run: node .github/scripts/junit-canary-shadow.mjs
```

The integration job uses `JUNIT_PATHS: modules/springless-integration-testng/build/test-results/**/TEST-*.xml` and
`TITLE: integration test results`.

- [ ] **Step 2: Lint it**

Run: `actionlint .github/workflows/test.yml`
Expected: no findings.

- [ ] **Step 3: Commit, push, open the Draft PR and read the verdicts**

```bash
git add .github/workflows/test.yml
git commit -m "ci(tests): run the JUnit canary in shadow mode next to the JUnit summary"
git push -u origin ci/junit-canary-shadow
gh pr create --draft --base dev --title "ci(tests): compare the JUnit canary with the JUnit summary"
```

For each of the jobs `aggregator / Test`, `webhook / Test` and `integration / Test` in the PR run, run
`gh api repos/quokkify/path-of-exile-starter/check-runs/<job id>/annotations`.

Expected: one `JUnit canary shadow` annotation reading `match` per job, and every job's result is unchanged. Paste the
three verdicts into the pull request. The owner merges it.

## PR 3: counting (C4)

Same worktree as PR 1, new branch `feat/junit-canary-count` from `origin/feat/cli-junit-pilot`. This can run in
parallel with PR 2.

### Task 7: count shadow runs

**Files:**

- Create: `packages/cli/canary/count.mjs`
- Test: `packages/cli/test/canary-count.test.mjs`

**Interfaces:**

- Produces: `tally(runs: Run[], options: { expectedJobs: string[], now: Date }): Tally`.
  - `Run = { id: number, createdAt: string, jobs: { name: string, annotations: { title: string, message: string }[] }[] }`
  - `Tally = { counted: number, differences: { runId: number, job: string, message: string }[], unavailable: number, firstShadowRunAt: string | null, days: number, unavailableRatio: number, success: boolean, watch: boolean }`
- Produces: `node packages/cli/canary/count.mjs --repo quokkify/path-of-exile-starter --workflow test.yml --since <YYYY-MM-DD>`.
  It prints the `Tally` as one JSON line.
  - It calls `gh api --paginate` on:
    - `repos/{repo}/actions/workflows/{workflow}/runs?status=completed&created=>={since}`;
    - `repos/{repo}/actions/runs/{id}/jobs?filter=latest`, so only the latest attempt counts;
    - `repos/{repo}/check-runs/{job id}/annotations`.
  - `expectedJobs` is `["aggregator / Test", "webhook / Test", "integration / Test"]`.

**Rules:**

- **Job verdict:**
  - a `JUnit canary shadow` annotation whose message is not `match` is a difference;
  - otherwise a `JUnit canary unavailable` annotation means unavailable;
  - otherwise `match` is a match;
  - no shadow annotation at all means unavailable.
- **Run verdict:**
  - a difference if any expected job differs;
  - otherwise unavailable if any expected job is unavailable;
  - otherwise counted.
- **Runs left out:** a run with no shadow annotation on any job is ignored. That covers runs before the merge and runs
  cancelled before any test job finished.
- **Figures:**
  - `firstShadowRunAt` is the earliest `createdAt` among runs that are not ignored.
  - `days` is the number of whole days from `firstShadowRunAt` to `now`.
  - `unavailableRatio` is unavailable runs divided by runs that are not ignored.
  - `success` is `counted >= 30 && days >= 14 && differences.length === 0`.
  - `watch` is `unavailableRatio > 0.1`.

- [ ] **Step 1: Write the failing tests**

- `counts a run whose three jobs match`
- `a difference in any job fails the run and is listed`
- `a missing or unavailable verdict makes the run unavailable`
- `runs without any shadow verdict are ignored`
- `success needs 30 counted runs and 14 days with no difference`: 29 runs over 20 days → false; 30 over 13 days →
  false; 30 over 14 days → true; 30 over 14 days with one difference → false
- `watch flags more than 10 % unavailable`: 3 of 30 → false; 4 of 30 → true

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `node --test packages/cli/test/canary-count.test.mjs`
Expected: fails with module not found.

- [ ] **Step 3: Implement `tally` and the `gh api` wrapper**

- [ ] **Step 4: Run the tests, then run the script once against the real consumer**

Run: `node --test packages/cli/test/canary-count.test.mjs`, then the command-line entry with `--since` set to the date
PR 2 opened.
Expected: PASS. The real run counts the PR 2 run or reports it as unavailable, with zero differences.

- [ ] **Step 5: Commit and open the Draft PR**

```bash
git add packages/cli/canary/count.mjs packages/cli/test/canary-count.test.mjs
git commit -m "feat(cli): count JUnit canary shadow runs for the C5 decision"
git push -u origin feat/junit-canary-count
gh pr create --draft --base feat/cli-junit-pilot --title "feat(cli): count JUnit canary shadow runs"
```

## Running the canary (C4)

### Task 8: watch, check isolation, report

Claude does this task.

- [ ] **Weekly:** run the count script and record the JSON in the board.
- [ ] **Seven days after the tag:** check Renovate isolation. - `gh search prs --owner quokkify junit-canary --state all` finds nothing. - The Renovate dependency dashboards of `path-of-exile-starter` and one other consumer do not mention
      `junit-canary`. - If either does, fix the consumer's own Renovate configuration, never a shared preset.
- [ ] **On any difference:** stop counting and investigate. A fix ships as a new version: bump
      `packages/cli/package.json`, push a new tag, and update both consumer variables. The count restarts at the first
      run on the new version.
- [ ] **If `watch` is true:** investigate the unavailable runs before continuing.
- [ ] **If a difference follows a JUnit Action pin bump in the consumer:** compare `action.yml` defaults with
      `ACTION_DEFAULTS` first.
- [ ] **Rollback, whenever the owner asks or the canary harms a job:** one consumer pull request removes the three
      shadow steps, the two variables and the script. The pre-release stays.
- [ ] **When `success` is true:** write the C5 input to the board (counts, dates, run links). The C5 decision is the
      owner's.
