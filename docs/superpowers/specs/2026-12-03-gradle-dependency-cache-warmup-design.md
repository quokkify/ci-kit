# Warm a complete Gradle dependency cache once per run

Date: 2026-12-03. Issue: #596. Pilot consumer: quokkify/q4j.

## Intent

Wide Gradle matrices that use `setup-java-gradle` download most of their dependencies from Maven Central in
every job, in parallel, and Central answers `429 Too Many Requests`. `gradle-retry` (hardened four times, last in
#597) spreads the requests out but does not remove them. The owner wants the cause removed in ci-kit, not another
retry change, and not a fix that lives only in q4j.

### Evidence (quokkify/q4j, 2026-12-03)

- `setup-java-gradle` passes `cache: gradle` to `actions/setup-java`. The key is
  `setup-java-<os>-<arch>-gradle-<hash of build files>`, shared by every job. The first job to finish saves it;
  the key is never saved again.
- Run 47169803413 (q4j #934): `core / Build` logged `Cache saved with the key:
  setup-java-Linux-x64-gradle-4716…`. In the same run `jackson-xml / Build` logged `Cache hit for:
  setup-java-Linux-x64-gradle-4716…` (70 MB restored) and then failed four times with
  `Could not GET '…/jackson-bom-2.23.0.pom'` / `Received status code 429`.
- Every Gradle dependency cache in the repository is 46–75 MB (`gh cache list`); the current one for `main` is
  46 MB.
- `actions/setup-java` (pinned v6.3.0) sets no restore keys for the dependency cache
  (`src/cache.ts`: "No restoreKeys is set, to start with a clear cache after dependency update"), so every change
  to a build file, which is what a Renovate Gradle PR is, starts all jobs from an empty dependency cache.
- Eight q4j PRs needed reruns for this reason on 2026-12-03; one job failed three reruns in a row.

Not established: whether Central's limit is per runner IP or reacts to the repository's own burst. A single
re-run job also got `429`, while other full runs of the repository were in progress.

## Goals

1. A consumer can make one job per workflow run resolve every dependency of the build and save one complete
   Gradle cache, and make its other jobs restore that cache without saving.
2. A change to the build files restores the latest complete cache and downloads only what changed.
3. Existing consumers see no change until they opt in.
4. On the q4j pilot, matrix jobs stop requesting artifacts from `repo.maven.apache.org` when the cache is warm.

## Non-goals

- Wiring the warm-up into the reusable workflow `java-ci.yml` (its `test-modules` matrix). That follows once the
  pilot has proven the building blocks; tracked in #596.
- Replacing `actions/setup-java` or adopting `gradle/actions/setup-gradle`.
- A repository mirror or proxy for Maven Central.
- Changing `gradle-retry`.
- Maven builds.

## Anti-goals

- A cache that reports a hit but is incomplete, which is today's failure. The warm-up must fail the job when a
  dependency cannot be downloaded, so that nothing is saved.
- Pull requests filling the repository's 10 GB cache quota with full-size copies and evicting the cache of the
  default branch.
- A new input that changes behaviour for consumers who did not set it.

## Constraints

- Composite actions cannot run a step at the end of the job. A save after the consumer's Gradle command is only
  possible through the post step of a nested action (`actions/cache`).
- A cache saved on a pull request ref is readable only by that pull request; a cache saved on the default branch
  is readable by every ref.
- A GitHub cache key is immutable: once saved for a ref, it is never overwritten.
- ci-kit rules (`CONTRIBUTING.md`): third-party actions are pinned to a full commit SHA and covered by Renovate;
  a new composite action needs evidence of repeated step-level logic; feature work creates no release tags.
- `actions/cache` is already pinned in the repository (`55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0`,
  used by `setup-node` and `setup-python`); `actions/cache/restore` comes from the same repository and release.
- The setup actions support Linux and macOS runners.

## Approaches

1. **ci-kit-managed cache with a fallback key (picked).** In the new modes the action stops using
   `actions/setup-java` for dependency caching and manages `~/.gradle/caches` and `~/.gradle/wrapper` itself
   through `actions/cache`, with a restore-key prefix. A changed catalog restores the last complete cache and
   downloads the difference. More code in ci-kit; the cache accumulates old versions over time.
2. **Expose `cache-read-only` of `actions/setup-java`.** Small, same mechanism. But without restore keys each
   key change makes the warm-up job download everything again, and the incomplete caches already saved under
   current keys stay until a build file changes.
3. **`gradle/actions/setup-gradle`.** Built for Gradle caching, but it replaces the mechanism for every Java
   consumer and its caching and terms of use were not evaluated.

The owner picked 1: a single job also received `429` on 2026-12-03, so a design that still downloads everything
on each Renovate PR is not known to be enough, and the fallback key removes the need to download.

## Design

### `setup-java-gradle`: input `dependency-cache-mode`

| Value | Dependency cache | Saves |
|---|---|---|
| `shared` (default) | today's behaviour: `actions/setup-java` `cache: gradle` | first job to finish, per key |
| `warm` | ci-kit-managed, restored with fallback | at the end of the job, see "Save policy" |
| `restore` | ci-kit-managed, restored with fallback | never |

- Any other value fails in the existing "Validate inputs" step, before anything else runs, like the boolean
  inputs do.
- `cache-dependencies: "false"` disables dependency caching in every mode, as today.
- In `warm` and `restore`, `actions/setup-java` gets `cache: ''`. `cache-jdk` keeps working: it is passed
  explicitly.
- Key: `gradle-deps-v<generation>-<runner.os>-<runner.arch>-<hash>`, where `<hash>` covers the same files as
  today (`**/gradle-wrapper.properties`, `**/*.gradle*`, `**/gradle.properties`, `**/*.versions.toml` under
  `working-directory`). Restore key: the same string without `<hash>`.
- Paths: `~/.gradle/caches` and `~/.gradle/wrapper` in one cache entry, so that the wrapper distribution, which
  `actions/setup-java` cached separately, is still cached.
- New input `dependency-cache-generation` (default `"1"`): part of the key; raising it starts a fresh cache.
  This is the manual reset for a cache that has grown or was saved incomplete.
- `restore` uses `actions/cache/restore`. `warm` uses `actions/cache` when the save policy allows saving and
  `actions/cache/restore` otherwise.
- New output `dependency-cache-hit`: `true` when the exact key was restored.

### Save policy

New input `dependency-cache-save` (default `default-branch`): `default-branch` or `always`.

- `default-branch`: a `warm` job saves only when the workflow runs on the repository's default branch. Pull
  requests restore the default branch's cache and download their own difference in each job; they save nothing.
  This keeps full-size caches off pull request refs.
- `always`: a `warm` job saves on any ref. A pull request that changes the build files then saves its own
  complete cache, and that pull request's `restore` jobs get an exact hit instead of each downloading the
  difference. The cost is one full-size entry per such pull request, until GitHub evicts it.

With `default-branch`, the downloads of a pull request's warm-up job are discarded, and every `restore` job of
that pull request downloads the same difference itself, in parallel. That is acceptable for a small difference
and is the safe default for the quota; it is not enough for a repository whose pull requests are mostly
dependency updates. The q4j pilot therefore uses `always` and measures the quota.

`actions/cache` saves only after a successful job and only when the exact key was not restored. So a warm-up that
fails saves nothing, and a warm-up on an already warm key costs a restore and a no-op resolution.

### Resolving everything: a shipped init script

`actions/setup-java-gradle/resolve-dependencies.init.gradle` registers one task on the root project,
`ciKitResolveDependencies`, which resolves, in every project of the build:

- the buildscript classpath;
- every resolvable configuration.

Requirements:

- A download failure must fail the task, so the job fails and nothing is saved (anti-goal 1).
- A configuration that cannot be resolved for reasons unrelated to downloading (for example an ambiguous
  variant selection on a configuration that no task consumes) must not fail the task. It is reported by name.
  The classification fails closed: a failure is skipped only when it matches a known non-download cause;
  anything else fails the task. Both cases are covered by tests.
- Its output must not disturb `gradle-retry`, which classifies failures by scanning Gradle's output: the report
  of skipped configurations names them and never repeats Gradle's error text, and a real download failure is
  rethrown unchanged so that `gradle-retry` still recognises it. A test runs both outputs through
  `gradle-retry`'s classifier.
- Scope: the script resolves declared configurations. Tools that a plugin downloads only while a task runs are
  outside it. The local completeness check on q4j (offline build and tests after the task) decides whether that
  matters; its result and any gap are recorded in the PR. A consumer closes a gap by appending tasks to the
  command or by running its own.
- It works with the configuration cache off and does not require consumers to change their build.

In `warm` mode the action exposes output `resolve-dependencies-command`: the existing `gradle-project-command`
plus `--init-script <absolute path of the shipped script> ciKitResolveDependencies`, shell-escaped the same way.
Consumers pass it to `gradle-retry`. A consumer with a better command for its build can run that instead; the
mode does not depend on the script.

No new composite action: the script and the output belong to the setup recipe.

### Consumer shape (documentation and example)

```yaml
jobs:
  warm-gradle-cache:
    runs-on: ubuntu-latest
    steps:
      - uses: quokkify/ci-kit/actions/checkout@<sha> # vX.Y.Z
      - id: setup
        uses: quokkify/ci-kit/actions/setup-java-gradle@<sha> # vX.Y.Z
        with:
          dependency-cache-mode: warm
      - uses: quokkify/ci-kit/actions/gradle-retry@<sha> # vX.Y.Z
        with:
          command: ${{ steps.setup.outputs.resolve-dependencies-command }}

  build:
    needs: warm-gradle-cache
    strategy:
      matrix: { module: [...] }
    steps:
      - uses: quokkify/ci-kit/actions/checkout@<sha> # vX.Y.Z
      - uses: quokkify/ci-kit/actions/setup-java-gradle@<sha> # vX.Y.Z
        with:
          dependency-cache-mode: restore
```

`examples/setup-actions.yml`, `actions/README.md` and `docs/usage.md` describe the modes, the save policy, the
generation input and the fact that matrix jobs should `need` the warm-up job.

### Tests

- Static tests in `tests/test_composite_actions.py`, in the style of the existing ones: defaults (`shared`,
  `default-branch`, generation `"1"`), validation of the two enumerated inputs (first step, fails closed,
  hostile values escaped as in `tests/test_workflow_command_escaping.py`), `shared` leaves the `actions/setup-java`
  `with:` block as it is today, the cache steps' conditions, key and restore key, pins of `actions/cache` and
  `actions/cache/restore` equal to the repository's existing pin.
- A functional test of the init script against a small multi-project Gradle fixture: after the task, an offline
  build of the fixture succeeds; an unreachable repository fails the task; a deliberately unresolvable,
  unconsumed configuration is reported and does not fail it. If the validation suite cannot reach a Maven
  repository, the fixture uses a local file repository.
- `python scripts/validate.py`, `actionlint`, and `git diff --check` as `CONTRIBUTING.md` requires.

### Pilot on q4j (after the ci-kit release; a separate PR in q4j)

1. Add a warm-up job to `.github/workflows/test.yml` and `build.yml` with `dependency-cache-save: always`,
   switch the matrix jobs in `reusable-module-pipeline.yml` and `test.yml` to `restore`, make them `need` the
   warm-up. The pilot PR itself has no ci-kit-managed cache on `main` yet, so its own warm-up job downloads
   everything once.
2. Acceptance, read from logs of a run on `main` and of a following Renovate Gradle PR:
   - the warm-up job saves one cache whose size is several times the current 46–75 MB;
   - with a warm key, matrix jobs log no request to `repo.maven.apache.org` (checked with Gradle `--info` in one
     job, or by an offline run of one module);
   - on the Renovate PR, the warm-up job restores through the fallback key, downloads the difference and saves;
     the matrix jobs get an exact hit and no job fails with `429`.
3. Before the pilot, locally in q4j: run the shipped task, then `./gradlew build -x test --offline` and one
   module's tests offline. This is the completeness check the design rests on.
4. If the pilot holds, close #596 with the measurements and open the `java-ci.yml` follow-up.

## Risks and open points

- **Growth.** With a fallback key the cache keeps artifacts of old versions. Gradle removes cache entries unused
  for 30 days, but whether that works on a cache restored in CI was not verified. `dependency-cache-generation`
  is the manual reset. To measure on the pilot: cache size after two weeks.
- **Quota.** A complete q4j cache is expected to be several hundred MB. With `default-branch` saving, one entry
  per key lives on `main`; GitHub evicts least recently used entries above 10 GB.
- **Pull requests download their difference in every job.** Accepted: one bumped dependency is a few requests
  per job. A pull request that adds many dependencies behaves like today for those dependencies only.
- **First run after adoption** has no ci-kit-managed cache: the warm-up job downloads everything once, through
  `gradle-retry`.
- **Root cause of Central's `429` for a single job is not established.** If warm matrix jobs make no requests,
  it stops mattering for them; the warm-up job itself remains exposed on a cold cache.

## Settled during review

- `actions/setup-java` v6.3.0 caches the JDK independently of `cache` when `cache-jdk` is passed explicitly
  (`src/util.ts`, `isJdkCacheEnabled`: the explicit input wins). ci-kit always passes it.
- Composite post-save through nested `actions/cache`, `~` paths, `hashFiles` and
  `github.event.repository.default_branch` behave as the design assumes (builder check).
- q4j builds with a Java 21 toolchain; the runner's JDK comes from `actions/setup-java`, not from
  `~/.gradle`, so toolchain downloads are not part of the dependency cache.

## Left to the builder

- Step names, the exact shell for composing `resolve-dependencies-command`, and how the save condition is
  expressed (`github.event.repository.default_branch` or an equivalent that also works for `workflow_dispatch`
  and `schedule`).
- The init script's implementation and its fixture.
- Wording of the documentation.

## Delivery

- Branch `feat/gradle-dependency-cache-warmup` in ci-kit, one PR, title `feat(setup-java-gradle): …` with a
  `## Release note` and a `## Usage example`. No release tag from this work; the release is the owner's.
- The q4j pilot PR follows the ci-kit release.
