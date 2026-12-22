# JUnit ESM canary design

The owner approved this design on 17 December 2026. It settles item C2 of the
[next steps roadmap](https://github.com/quokkify/ci-kit/blob/dev/docs/superpowers/plans/2026-12-16-cli-next-steps-roadmap.md)
and governs C3 (build and publish) and C4 (shadow run). The
[decision record](../../decisions/cli-platform.md) sets the scope: one release asset and its digest, one consumer,
shadow mode only, no Action replacement.

**Changed on 22 December 2026.** The pilot code moves to `dev` with [#680](https://github.com/quokkify/ci-kit/pull/680).
The branch `feat/cli-junit-pilot` stays, and canary releases are still built from it.

## Intent

The JUnit collector now runs on Node inside the pilot. Before anyone proposes a JavaScript Action that replaces the Python
one (C5), the single ESM file has to prove itself on real reports in a real consumer. The canary gathers that evidence
without changing what any consumer sees: the Python Action stays authoritative, and the canary only compares.

**Goals**

- Publish a reproducible, versioned single ESM file and its SHA-256 from the pilot branch.
- Run it next to the JUnit Action in one consumer and compare the eight outputs and the step result on every run.
- Collect a clear success or failure signal for C5.

**Non-goals**

- No change to the JUnit Action, its README, the release flow, `dev`, `main` or the fleet.
- No npm package, installer or `latest` channel.
- No Markdown comparison in the consumer. The pilot's own parity tests and fuzzing cover Markdown on fixtures.

**Anti-goals.** The canary fails its purpose if any of these happens, even when the comparison works:

- a consumer job fails or slows noticeably because of the canary;
- the canary release reaches any other consumer through Renovate, the fleet update or Copier;
- the consumer runs bytes whose digest it did not pin itself.

## Approaches

| Question        | Options considered                                                                                                         | Chosen                  | Why                                                                                                                                                                               |
| --------------- | -------------------------------------------------------------------------------------------------------------------------- | ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Channel         | (a) move the pilot to `dev` and attach the asset to every ci-kit release; (b) a separate pre-release from the pilot branch | (b)                     | Leaves the release flow and `dev` alone; rollback only touches the canary                                                                                                         |
| Consumer        | `path-of-exile-starter` (190 runs since 2 December, pins by SHA); `car-service-platform` (91 runs, four call sites)        | `path-of-exile-starter` | Twice the runs, already pins dependencies by SHA                                                                                                                                  |
| Pin updates     | manual consumer pull request; an update bot                                                                                | manual                  | Few canary builds are expected; a bot adds configuration for little gain                                                                                                          |
| Publish trigger | `workflow_dispatch`; pushing a tag                                                                                         | tag push                | GitHub only dispatches workflows that exist on the default branch (`dev`), and the canary workflow lives on the pilot branch. A tag push runs the workflow from the tagged commit |

## Design

### 1. Version, tag and asset names

- The tag is `junit-canary-v<MAJOR.MINOR.PATCH>`, starting at `junit-canary-v0.1.0`. It is never `v*`, so it never
  matches the toolkit release tags.
- The asset is `ci-kit-junit-<version>.mjs`, and its digest file is `ci-kit-junit-<version>.mjs.sha256`. The digest file
  uses the `sha256sum` format.
- There is no mutable alias. Each new build gets a new tag.

### 2. Build, reproducibility and release

A new workflow, `junit-canary.yml`, lives on `feat/cli-junit-pilot` and runs on `push` of tags matching
`junit-canary-v*`.

1. **Build job (matrix `ubuntu-latest`, `macos-15`, Node 24).**
   - Install the workspace with the pinned pnpm and `--frozen-lockfile --ignore-scripts`.
   - Run `pnpm build` (TypeScript), then `pnpm bundle` twice, and require both `dist/ci-kit.mjs` files to be identical,
     as `cli-pilot.yml` already does.
   - Rename the bundle to the asset name, upload it and print its SHA-256.

   The asset is that bundle: the `ci-kit-preview` CLI, which registers only `junit summary`.

2. **Release job.** It needs both build jobs. It fails without publishing unless:
   - the Linux and macOS bundles are byte-identical;
   - the tag is exactly `junit-canary-v<version>`, where `<version>` is the `version` field of
     `packages/cli/package.json` at the tagged commit;
   - the tagged commit is an ancestor of `origin/feat/cli-junit-pilot`, checked with `git merge-base --is-ancestor` after
     a full fetch. If the pilot later merges elsewhere, the branch name in this check changes in the same pull request.

   Then it creates the release with `gh release create <tag> --prerelease --latest=false --verify-tag`, using the two
   asset files. Only this job gets `contents: write`; every other job gets `contents: read`. The release job does not
   check out the repository. It uses the uploaded artifacts and passes the token only to the `gh` step.

3. **Verify job.** It downloads the published asset anonymously and checks it against the bytes built in step 1.

`--version` is required by the roadmap. `ci-kit-preview --version` prints three things:

- the canary version, read from `packages/cli/package.json`, and the build commit; both are injected at bundle time
  through esbuild `define`;
- the SHA-256 of the running file, computed at run time from `import.meta.url`.

Bundling twice must stay byte-identical with these values injected. The same commit always yields the same bytes. A new
version needs a pull request that bumps `packages/cli/package.json` before the new tag is pushed.

### 3. Tag protection

Add `refs/tags/junit-canary-*` to the include list of the existing tag ruleset `ci-kit/flow/tags`. That ruleset
currently covers only `refs/tags/v*` and blocks deletion and update, with no bypass actors. The owner applies or approves
this change before the first canary tag is pushed. Without it, a canary tag could be moved after a consumer pins its
digest. The digest check would catch a moved tag, but it would turn the comparison into an "unavailable" result.

### 4. Isolation from other consumers

- **Fleet update.** `scripts/update_copier_fleet.py` resolves its target from the repository's latest release and refuses
  any tag that is not `vMAJOR.MINOR.PATCH` (verified, lines 213–223). The canary release is never marked latest.
- **Copier.** `copier update` picks the newest PEP 440 tag. `junit-canary-v0.1.0` does not parse as PEP 440, so Copier
  should ignore it (inferred). C3 verifies this by listing the versions Copier sees in a clone that has a canary tag.
- **Renovate.** Consumers pin ci-kit actions by SHA with a `# vX.Y.Z` comment. Renovate should treat `junit-canary-*` as
  an invalid version for those references (inferred). C4 verifies it: after the first canary tag exists, no consumer
  Renovate run proposes it. If one does, the fix goes into the consumer's Renovate configuration, never into a shared
  preset.

### 5. Shadow step in the consumer

In `path-of-exile-starter`, `.github/workflows/test.yml` calls the JUnit Action in three jobs: the two `unit-tests`
matrix entries and the integration job. Each call has `if: always()` and passes only `junit-paths` and `title`:

- `junit-paths: ${{ matrix.results_path }}/build/test-results/**/TEST-*.xml`, with title
  `${{ matrix.name }} test results`, in the `unit-tests` matrix;
- `junit-paths: modules/springless-integration-testng/build/test-results/**/TEST-*.xml`, with title
  `integration test results`, in the integration job.

All other inputs use the Action's defaults (verified 17 December 2026). Each job gets:

- an `id` on the existing "Publish JUnit summary" step, which is otherwise unchanged;
- a new step right after it: `if: always()`, `continue-on-error: true`, `timeout-minutes: 2`.

The new step does four things:

1. **Download.** It fetches the pinned asset URL anonymously. Two workflow-level variables pin it: `JUNIT_CANARY_VERSION`
   and `JUNIT_CANARY_SHA256`.
2. **Verify.** It checks the pinned SHA-256 with `sha256sum -c`. The digest comes only from the consumer's own
   repository, never from the release page.
3. **Run.** It runs `node <file> junit summary --format github`. The canary reads the same eleven environment variables
   as the Action's composite step (`FAIL_ON_MISSING`, `JUNIT_PATHS`, `LEGACY_CWD`, `LEGACY_VARIANT`, `MAX_DEPTH`,
   `MAX_FILES`, `MAX_FILE_BYTES`, `MAX_SCAN_ENTRIES`, `MAX_TOTAL_BYTES`, `TITLE`, `WORKING_DIRECTORY`). The step sets
   each of them to the value the Action step receives: the call site's `with:` value, or the default from `action.yml`. `GITHUB_OUTPUT` and `GITHUB_STEP_SUMMARY` point at temporary files, so the job's real summary and outputs are
   untouched.
4. **Compare.** It compares these values with the Action step's outputs:
   - the eight outputs `files`, `tests`, `passed`, `failures`, `errors`, `skipped`, `duration` and `has-failures`, read
     from the temporary output file;
   - the step result: the Action step's `outcome` against the canary's exit status, compared as success or non-success.
     Both sides exit 0 on a successful aggregation, including failed tests and, with `fail-on-missing: false`, no
     matched files. The Action exits 2 on an input or limit error (verified in `junit_step_summary.py`). The canary
     exits 2 on an input error and 1 on a rendering error, so only success against non-success is compared. On an error,
     neither side writes outputs, so empty outputs on both sides match.

   If the Action step's `outcome` is neither `success` nor `failure`, for example `cancelled`, the verdict is
   "unavailable".

It reports exactly one of three verdicts, each as one annotation:

| Verdict     | Annotation                                                                                            |
| ----------- | ----------------------------------------------------------------------------------------------------- |
| match       | `::notice title=JUnit canary shadow::match`                                                           |
| difference  | `::warning title=JUnit canary shadow::<field> action=<value> canary=<value>` for each differing field |
| unavailable | `::warning title=JUnit canary unavailable::<reason>`, for a download, digest or timeout failure       |

The runner runs Node 24 on `ubuntu-latest` (ubuntu-26.04, verified), so the step needs no `setup-node`. Checkout uses
`persist-credentials: false`, and no step exports a token, so the downloaded file runs without credentials.

### 6. Success, counting and rollback

- **Unit of count.** A run of the consumer's test workflow, from any of its triggers (pull requests and pushes to `dev`
  or `main`), whose shadow steps all report "match". Each run ID counts once, using its latest attempt. A run with any "difference" is a failure. A run with an "unavailable" step and no "difference" does not
  count either way.
- **Success.** At least 30 counted runs and at least 14 days since the first shadow run, whichever comes later, with zero
  differences.
- **Watch.** If more than 10 % of runs are "unavailable", that is a finding: investigate it before the canary continues.
- **Measurement.** Count from the run annotations through the GitHub API. The script that counts belongs to the C4 plan.
- **Rollback.** Remove the shadow steps and the two variables in one consumer pull request. The pre-release can stay; it
  is protected and harmless.
- **New build.** Push a new tag, then open a consumer pull request that changes both variables. A digest change alone
  never happens, because tags are immutable.

## Owner approvals still required

Approving this design is not approval to publish. Each of these steps needs the owner's word when it comes up:

1. the ruleset change in section 3;
2. pushing the first canary tag, which publishes the pre-release;
3. merging the consumer pull request in `path-of-exile-starter`.

## Left to the builder

- whether the shadow logic is inline shell or a small script committed in the consumer;
- exact step names, temporary paths and the comparison code, within the verdicts above;
- the counting script's shape and where it runs.
