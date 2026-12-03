# Composite actions

This toolkit now ships reusable composite actions for common setup and runtime patterns.

Executable examples use full commit SHA pins with release comments (`@<40-character SHA> # vX.Y.Z`). Renovate manages these through its native GitHub Actions manager, including `examples/`. Documentation and Copier version answers continue to use release tags. Examples demonstrate the API available in their pinned release; tests exercise new outputs against the current source before release.

- `actions/checkout/action.yml`
  - centrally pinned checkout with upstream inputs and `ref`/`commit` outputs; see [checkout migration and delivery](../docs/checkout.md)
- `actions/setup-python/action.yml`
  - setup-python with dependency cache and install handling
- `actions/setup-node/action.yml`
  - setup-node with package-manager detection and cache
- `actions/setup-java-gradle/action.yml`
  - setup-java with dependency/JDK caching and Gradle wrapper validation; opt-in `dependency-cache-mode: warm`/`restore` lets one job save a complete Gradle dependency cache that matrix jobs restore, see [Warming one Gradle cache for a matrix](#warming-one-gradle-cache-for-a-matrix)
- `actions/gradle-retry/action.yml`
  - runs a trusted Gradle command with bounded backoff for repository HTTP 403/429, Gradle plugin artifact resolution failures (`UnknownPluginException` with `could not resolve plugin artifact`), and dependency not-found failures whose `Searched in the following locations` list includes Maven Central (`repo.maven.apache.org`, `repo1.maven.org`) or the Gradle Plugin Portal (`plugins.gradle.org`): a throttled Central answers in a way Gradle reports as `Could not find` without the HTTP status. A dependency not-found adds `--refresh-dependencies` to exactly one attempt; later attempts run the original command, so a retry does not re-download everything from a repository that is already throttling. A not-found that lists only other repositories gets that single refresh attempt immediately and no backoff. Unrelated `Forbidden`, HTTP 500, and ordinary build, compilation, or test failures are not retried. A run that reports failing tests, a compilation failure, or rule violations is not retried even when it also reports a repository failure, as can happen with `--continue`, so a retry cannot re-run tests and hide a flaky one
  - defaults: `max-attempts: "4"`, `initial-delay-seconds: "20"`. Each delay is three times the previous one plus up to one third jitter, so the waits are 20–26 s, 60–80 s, and 180–240 s: 260–346 s in total, which outlasts the three-to-four-minute Central throttling windows observed in large build matrices. A dependency or plugin version that truly does not exist prints the same diagnostic as a throttled repository, so it fails only after that budget, with the last attempt's original Gradle error in the log. This budget applies per step. All `gradle-retry` steps of one job share one wait budget equal to a single step's longest schedule (346 s with the defaults), tracked in `RUNNER_TEMP`. Several retrying steps under one job timeout, such as lint, test, and build in `java-ci.yml`, therefore wait at most 346 s in total rather than three times that. When the budget is spent, a later transient failure fails at once with its Gradle error. Lower `max-attempts` or `initial-delay-seconds` to fail faster
- `actions/compose-up/action.yml`
  - validates safe Compose/profile/hook inputs, delegates one startup lifecycle to the standalone health action, and optionally waits for HTTP readiness
- `actions/deploy-gh-pages-subdir/action.yml`
  - compatibility wrapper in toolkit `v2.6.0` that forwards the unchanged input contract once to immutable standalone `gh-pages-subdir-action` `v0.1.3` (`816d85aa756f480457befb42168633cb6ccf09c7`) and remains input-compatible for migration.
- `actions/gradle-problems-summary/action.yml`
  - summarizes workspace-contained Gradle Problems Reports as an escaped, bounded job-summary table with problem counts as outputs
- `actions/junit-step-summary/action.yml`
  - safely aggregates bounded, workspace-contained JUnit XML globs into a GitHub job-summary table and numeric outputs
- `actions/allure-report/action.yml`
  - compatibility wrapper that forwards the Allure 3 HTML/badge/PR-comment contract once to standalone `allure-report-action` `v0.5.5` (`00a2788fd72dce6727a3232104f770f659aeaccb`), including provenance-aware merging, provenance-scoped module environments, and the compact status summary comment

Consumers call these from their own jobs when they need the setup/runtime sequence without delegating the complete job to a reusable workflow. Run the shared checkout action before these setup actions; in particular, `setup-java-gradle` must see the checked-out caller repository so its default wrapper validation can scan repository-contained `gradle-wrapper.jar` files. The toolkit reusable workflows keep equivalent setup steps inline because their checkout is the caller repository, not this toolkit repository. Contract tests keep their setup behavior and defaults aligned with these actions.

`allure-report` delegates unchanged inputs to [`quokkify/allure-report-action`](https://github.com/quokkify/allure-report-action). Its default `source-artifacts-directory: auto` uses provenance-aware merge and attribution when complete `ci-env-fragment.properties` sidecars are present, and otherwise preserves compatible already-merged results. By default, a `module` result label creates separate Allure environments and scopes matching variables to those environments; set `module-environment-label` to an empty value to disable this behavior. Tests without an `epic` label remain in overall totals: Playwright is classified as `E2E`, while otherwise unclassified results appear under `No epic assigned`. The wrapper preserves `docs/testing/test-pyramid.md` as the default policy link; callers can provide another path or leave it empty. Pass `github-token: ${{ secrets.GITHUB_TOKEN }}` and grant `pull-requests: write` in both public and private repositories. GitHub Pages is optional and disabled by default; enable it only with `contents: write` and a destination directory. The hidden comment marker is configurable so repositories do not overwrite one another's report comments.

The Python and Node actions install dependencies by default. Set `install-dependencies: "false"` for runtime-only setup. The Java/Gradle action uses setup-java v6 for dependency and JDK caching, includes Gradle properties in cache inputs, and validates repository-contained Gradle Wrapper JAR files by default; set `cache-dependencies: "false"` or `cache-jdk: "false"` to disable either cache independently. It deliberately leaves dependency and build commands to the caller. Inputs such as `install-command` are trusted workflow configuration; never construct them from pull-request titles, branch names, or other untrusted event data.

pnpm and modern Yarn projects must pin the package-manager version in `package.json` with `packageManager` (for example, `pnpm@10.0.0` or `yarn@4.0.0`). Yarn Classic lockfiles use the action's pinned Yarn 1 compatibility version. This avoids Corepack selecting an environment-dependent known-good release.

These setup actions are project setup recipes, not drop-in replacements for every upstream input/output. Use upstream actions directly when you need their full interface. The setup/cache/install sequences support Linux and macOS runners; other operating systems are not covered by the toolkit's validation. Runtime-only setup with no package-manager preparation requires both `install-dependencies: "false"` and `cache-dependencies: "false"`.

Node and Python cache only the selected package manager's actual cache directories. Keys include the runner OS/architecture, resolved runtime version, package-manager name/version, and dependency manifest hashes. Node explicitly disables setup-node's automatic npm cache so `cache-dependencies` controls the only cache mechanism. Poetry caches downloaded artifacts and repository metadata, not virtual environments. Existing cache entries receive a cold miss on the first run after this change.

For pnpm and Yarn, setup installs the exact `corepack-version` into a temporary directory and enables its shims before restoring caches or installing dependencies. This also works with Node versions that no longer bundle Corepack. The default Corepack 0.34.0 requires Node 20.10+, 22.11+, or 24+; older Node projects must choose a compatible Corepack version. npm projects do not install Corepack. Yarn Classic uses the pinned 1.22.22 fallback when the project does not specify a package-manager version.

Python's built-in uv and Poetry installers use the interpreter selected by setup-python and expose the resulting virtual environment through `GITHUB_PATH` and `VIRTUAL_ENV` for later steps. Plain `python`, `pytest`, and the reusable workflow's default test command therefore use the installed project environment. uv honors its project environment location; Poetry honors its environment configuration and must have virtualenv creation enabled. A custom `install-command` owns tool installation and environment activation; it bypasses built-in project-tool preparation and uses only the base pip/npm cache. Export custom environment changes through GitHub's environment files when subsequent steps need them.

`setup-java-gradle` returns a shell-escaped `gradle-project-command` containing the absolute wrapper path (or `gradle`) and `--project-dir`. Pass it through an environment variable to Bash, for example `bash -euo pipefail -c "$GRADLE_COMMAND test"`, where `GRADLE_COMMAND` is `${{ steps.java.outputs.gradle-project-command }}`. It works from any directory, including for nested projects and paths containing spaces. The existing `gradle-command` output retains its workspace-relative executable path for compatibility; it does not select the project directory. Prefer the new output for nested projects and treat it as a Bash command. `gradle-retry` also accepts `working-directory`; callers using relative commands for nested projects must pass it explicitly.

`junit-step-summary` is self-contained and framework-neutral. Call it with `if: always()` after the test command, because GitHub otherwise skips a later step when an earlier test step fails. `junit-paths` accepts newline-delimited paths or `*`, `?`, and `**` globs relative to `working-directory`; `**` must be a complete path segment, consecutive `**` segments are collapsed, and at most four remain. Literal path prefixes prune unrelated trees before a linear directory-fd walk. The action deduplicates files, does not follow symlinks, and bounds directory depth, scanned entries, matched files, per-file bytes, and aggregate bytes. It rejects traversal, DTD/entity declarations, malformed counts/durations, and unsafe file replacements, then exposes canonical suite totals through outputs without changing the underlying test command's result. Missing reports warn by default; set `fail-on-missing: "true"` when the report is mandatory. The action requires Python 3.9 or newer on a POSIX runner and no repository write permissions or secrets.

For a staged migration from the original CSP-local action, deprecated `cwd` plus `variant` inputs remain accepted together and map `frontend-single`, `backend-pytest`, and `e2e-playwright` to their historical report paths. New consumers must use `working-directory` plus `junit-paths`; do not mix the two contracts. CSP should use `fail-on-missing: "true"` while migrating so a wrong path cannot silently produce zero totals.

`gradle-problems-summary` surfaces the [Gradle Problems Report](https://docs.gradle.org/current/userguide/reporting_problems.html) in the job summary. Gradle writes one incubating HTML report per build invocation, in the root project's `build/reports/problems/problems-report.html`, and only when the build reports problems such as deprecations or compiler warnings; a missing report therefore usually means a clean build and is not an error by default. Call the action with `if: always()` after the Gradle step:

```yaml
- name: Summarize Gradle problems
  if: ${{ always() }}
  uses: quokkify/ci-kit/actions/gradle-problems-summary@<40-character SHA> # vX.Y.Z
  with:
    report-paths: |
      build/reports/problems/problems-report.html
      tools/*/build/reports/problems/problems-report.html
```

`report-paths` uses the same workspace-contained `*`, `?`, and complete-segment `**` globs and the same scan, file-count, per-file, and aggregate byte bounds as `junit-step-summary`; symlinks and traversal are rejected. Each matched report gets its own section, appended after any earlier summary content, with one row per problem id and severity: severity, problem, group, first message, first location (workspace-relative when possible, otherwise the task path), and the occurrence count including occurrences Gradle summarized without listing them. Rows across all reports are capped by `max-rows` and the appended Markdown by `max-summary-bytes`. Set `fail-on-missing: "true"` when the build must produce a report. Outputs are `reports`, `invalid-reports`, `problems`, and `has-problems`; the action never changes the Gradle step's result.

Report content is untrusted in pull-request builds. The action reads only the JSON between the `// begin-report-data` and `// end-report-data` lines that Gradle embeds in the report, parses it with the Python standard library as data, and never executes or renders the report's HTML, scripts, or links. Every field is stripped of control and formatting characters, collapsed to one line, truncated, HTML-escaped, and Markdown-escaped before it reaches the summary, and URL schemes, `www.` prefixes, and `@` get a zero-width space so GitHub does not autolink URLs or email addresses; workflow-command output escapes paths as well. The format was verified against reports generated by Gradle 9.5.1 and 9.8.2; it is incubating and may change between releases, so a report without that data block or without a `problemsReport` section (for example a configuration-cache report) is reported as unsupported with a warning instead of failing the job. Python 3.9 or newer must be available on a POSIX runner; the action needs no repository write permissions or secrets.

`compose-up` v2 is intentionally a thin wrapper. `compose-files`, `before-compose-hook`, and `after-health-hook` are relative to `working-directory`; paths are validated and prefixed before delegation so Compose derives its project directory from the first normalized file and hooks remain workspace-contained. `profiles` is normalized and forwarded to both Compose and the lifecycle hooks. The before hook can export Compose interpolation values; the after hook can run project-specific readiness/bootstrap checks. When `services` is explicit, `completed-services` is appended as a stable, unique union; when `services` is empty, the standalone action retains its default coverage of all configured services, including successful one-shots. `additional-compose-args` is forwarded to the standalone startup command and defaults to empty; callers can explicitly pass options such as `--quiet-pull`. `build` appends `--build`, and `timeout-seconds` maps to the standalone timeout. `wait-for-health: "false"` and `show-logs-on-failure: "false"` fail closed because the pinned standalone release owns those semantics. HTTP readiness is checked after the standalone action succeeds. With `down-on-timeout: "true"`, a failure after confirmed Compose startup runs a scoped `docker compose down` command with the same files and profiles, without `-v`; normal cleanup remains caller-owned.

## Warming one Gradle cache for a matrix

In a wide matrix every `setup-java-gradle` job shares one `actions/setup-java` dependency cache that the first job to finish saves, complete or not, and a changed build file starts every job from an empty cache. The other jobs then download the missing dependencies in parallel, which is how Maven Central ends up answering `429 Too Many Requests`. `dependency-cache-mode` lets one job resolve every dependency and save one complete cache that the other jobs only restore:

| `dependency-cache-mode` | Dependency cache | Saves |
|---|---|---|
| `shared` (default) | `actions/setup-java` `cache: gradle`, unchanged | the first job to finish, once per key |
| `warm` | managed by `setup-java-gradle`, restored with a fallback key | at the end of a successful job, as `dependency-cache-save` allows |
| `restore` | managed by `setup-java-gradle`, restored with a fallback key | never |

In `warm` and `restore` the action caches `~/.gradle/caches` and `~/.gradle/wrapper` as one entry under `gradle-deps-v<generation>-<os>-<arch>-<hash of the Gradle build files>` and passes `cache: ''` to `actions/setup-java`; `cache-jdk` keeps working. The restore key drops the hash, so a changed build file restores the latest complete cache and downloads only the difference. `dependency-cache-hit` is `true` when the exact key was restored. `cache-dependencies: "false"` turns dependency caching off in every mode. When no Gradle build file exists under `working-directory`, `warm` and `restore` fail with exit code 2 before any cache step, because an empty hash would make the key equal to the restore prefix.

`dependency-cache-save` decides where a `warm` job saves:

- `default-branch` (default): only when the workflow runs on the repository's default branch, and never for a `pull_request_target` event, which also runs on that branch's ref. A run whose event payload has no repository, such as `schedule`, cannot match the default branch either: a scheduled warm-up restores but does not save unless `dependency-cache-save: always`. Pull requests restore the default branch's cache and save nothing, so no full-size entries pile up on pull request refs; the cost is that every job of a pull request that changes build files downloads that difference itself.
- `always`: on any ref, except for `pull_request_target` events. A pull request that changes build files saves its own complete cache and its `restore` jobs get an exact hit; the cost is one full-size entry per such pull request until GitHub evicts it from the repository's 10 GB cache quota.

A cache that was saved incomplete or has grown too large is reset by changing `dependency-cache-generation` (default `"1"`), which starts a fresh key prefix.

The warm-up job runs `resolve-dependencies-command` through `gradle-retry`. The command is `gradle-project-command` plus `--no-daemon` and the shipped `resolve-dependencies.init.gradle` with its `ciKitResolveDependencies` task, which resolves the buildscript classpath and every resolvable configuration of every project. `--no-daemon` makes Gradle release its user home when the command ends, so no live daemon holds lock files and Gradle's own cache cleanup can run before the `actions/cache` post step archives `~/.gradle`; Gradle commands that the same job starts later should not leave a daemon running either. A download failure fails the task, so the job fails and `actions/cache` saves nothing, and Gradle's own error text stays in the log for `gradle-retry` to classify. That includes a dependency that does not exist (`Could not find`): it fails the warm-up by design, and `gradle-retry` retries it once with `--refresh-dependencies`, so a dead coordinate, even in a configuration no task uses, must be fixed, or the consumer runs a command of its own. A configuration is skipped only when every one of its failures has a known reason unrelated to downloading, such as a variant selection that no task consumes or a configuration without repositories; it is listed by name in one `ci-kit: <project> skipped configurations that are not meant to be resolved: ...` line. That line never repeats error text, but Gradle may still print its own problems report for a skipped configuration. The task covers declared configurations of the projects of the build only: included builds (`includeBuild`) are not traversed, and tools that a plugin downloads while one of its tasks runs are outside it. Close such a gap by appending the tasks that download them to the command, for example `command: ${{ steps.setup.outputs.resolve-dependencies-command }} spotbugsMain`, or run a command of your own; the modes do not depend on the script.

Matrix jobs `need` the warm-up job, so they start after its cache is saved:

```yaml
jobs:
  warm-gradle-cache:
    runs-on: ubuntu-latest
    steps:
      - uses: quokkify/ci-kit/actions/checkout@<40-character SHA> # vX.Y.Z
      - id: setup
        uses: quokkify/ci-kit/actions/setup-java-gradle@<40-character SHA> # vX.Y.Z
        with:
          dependency-cache-mode: warm
      - uses: quokkify/ci-kit/actions/gradle-retry@<40-character SHA> # vX.Y.Z
        with:
          command: ${{ steps.setup.outputs.resolve-dependencies-command }}

  build:
    needs: warm-gradle-cache
    runs-on: ubuntu-latest
    strategy:
      matrix:
        java-version: ["17", "21"]
    steps:
      - uses: quokkify/ci-kit/actions/checkout@<40-character SHA> # vX.Y.Z
      - id: setup
        uses: quokkify/ci-kit/actions/setup-java-gradle@<40-character SHA> # vX.Y.Z
        with:
          java-version: ${{ matrix.java-version }}
          dependency-cache-mode: restore
      - uses: quokkify/ci-kit/actions/gradle-retry@<40-character SHA> # vX.Y.Z
        with:
          command: ${{ steps.setup.outputs.gradle-project-command }} build
```
