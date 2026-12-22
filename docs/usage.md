# Usage

Examples pin an exact immutable ci-kit release. All toolkit references in this page are managed by Renovate and move together when a new release is published.

Copy a small caller workflow from [`examples/`](../examples/) and replace commands/paths. Production callers use an exact released tag:

```yaml
jobs:
  backend:
    uses: quokkify/ci-kit/.github/workflows/python-ci.yml@v4.6.1
    with:
      working-directory: backend
      install-command: python -m pip install -e .[test]
      lint-command: ruff check .
      test-command: pytest
```

A polyglot repository calls Python, Node.js, and Java workflows as separate jobs. See [`examples/polyglot-ci.yml`](../examples/polyglot-ci.yml) for path filtering and an integration job that treats unrelated skipped checks as acceptable but requires every selected component check to succeed.

## Reusable composite actions

Toolkit consumers can call composite actions directly for repeated setup and compose orchestration:

- `actions/setup-python/action.yml`
- `actions/setup-node/action.yml`
- `actions/setup-java-gradle/action.yml`
- `actions/compose-up/action.yml`
- `actions/deploy-gh-pages-subdir/action.yml`
- `actions/gradle-problems-summary/action.yml`
- `actions/junit-step-summary/action.yml`
- `actions/allure-report/action.yml`

Use examples in [`examples/setup-actions.yml`](../examples/setup-actions.yml). The action inputs are versioned and can be called with their defaults where repository conventions already match the toolkit assumptions. Custom install commands are trusted caller configuration and must never interpolate untrusted pull-request data.

The Python and Node actions install dependencies by default; set `install-dependencies: "false"` when only the language runtime and cache are needed. The Java/Gradle action uses setup-java v6 for dependency and JDK caching, includes Gradle properties in cache inputs, and prepares a workspace-relative wrapper command; set `cache-dependencies: "false"` or `cache-jdk: "false"` to disable either cache independently. Callers run their own Gradle dependency/build command. `compose-up` is Linux-only, delegates exactly once to the immutable standalone health action, accepts newline-separated `compose-files` and `wait-urls`, normalizes `profiles`, and validates and prefixes `working-directory`-relative Compose and lifecycle-hook paths. `before-compose-hook` is sourced before startup so it can export Compose interpolation values; `after-health-hook` runs project-owned readiness checks after container health succeeds. With explicit `services`, the wrapper passes a normalized union with `completed-services`; without explicit services, standalone default coverage remains active and includes successful one-shot containers. `additional-compose-args` is forwarded to the standalone startup command and defaults to empty; callers can explicitly pass options such as `--quiet-pull`. `build` appends `--build`. `wait-for-health: "false"` and `show-logs-on-failure: "false"` fail closed; migrate to the standalone-owned defaults instead. It requires no write permissions by itself. Callers remain responsible for granting only the permissions required by their surrounding job and for running normal `docker compose down` cleanup when needed. `down-on-timeout: "true"` enables only failure cleanup scoped to the validated Compose files, without `-v`.

For wide matrices, `dependency-cache-mode: warm` in one job and `restore` in the matrix jobs that `need` it make one job resolve every dependency through the shipped `resolve-dependencies-command` and save one complete cache that the others only restore, with a fallback key so a changed build file downloads only the difference; `dependency-cache-save` and `dependency-cache-generation` control where it is saved and how it is reset. See [Warming one Gradle cache for a matrix](../actions/README.md#warming-one-gradle-cache-for-a-matrix).

`deploy-gh-pages-subdir` in toolkit `v2.6.0` delegates exactly once to the immutable standalone [`quokkify/gh-pages-subdir-action`](https://github.com/quokkify/gh-pages-subdir-action) `v0.1.4` release (commit `816d85aa756f480457befb42168633cb6ccf09c7`) with unchanged inputs; this keeps existing input consumers stable. The standalone action validates workspace and destination paths, preserves sibling directories, keeps the token out of the remote URL and command arguments, and uses `--force-with-lease` with one concurrent-update retry. The caller must grant `contents: write`; normal branch protection and deployment policy remain the caller's responsibility. Use it for isolated paths such as `allure/pr-42`, not for replacing an entire Pages branch. New consumers can call the standalone root action directly.

`allure-report` delegates exactly once to the immutable standalone [`quokkify/allure-report-action`](https://github.com/quokkify/allure-report-action) `v0.5.6` release (commit `00a2788fd72dce6727a3232104f770f659aeaccb`) while preserving the caller input contract. The wrapper defaults `source-artifacts-directory` to `auto`: complete colocated `ci-env-fragment.properties` provenance activates atomic per-job result merging and module attribution, while repositories without that contract keep their already-merged results. The standalone implementation creates module-scoped environments from the configurable `module-environment-label`, scopes each environment's variables to its authoritative provenance, writes badges and the PR summary, optionally exports the existing epic-based test-pyramid files, optionally publishes the HTML report, and creates or updates one marked PR comment when `pr-number` is set. Tests without `epic` metadata remain in overall totals: Playwright is classified as `E2E`, while otherwise unclassified results appear under `No epic assigned`. Public and private repositories use the same explicit `github-token` input and repository context; callers grant `pull-requests: write`, plus `contents: write` only when Pages publishing is enabled. Pages publishing is off by default so private repositories can still generate and comment the summary without a public Pages dependency.

Call `junit-step-summary` with `if: always()` after a test step. It accepts one or more workspace-relative JUnit XML paths or `*`, `?`, and `**` globs (`**` must be a complete path segment), aggregates standard `testsuite`/`testsuites` documents, appends a Markdown table to `GITHUB_STEP_SUMMARY`, and exposes counts and duration as action outputs. It warns when no files match unless `fail-on-missing: "true"`. Literal prefixes prevent unrelated repository trees from being scanned. Directory depth, scanned entries, matched files, per-file bytes, and aggregate bytes are bounded; symlinks, traversal, DTD/entity declarations, malformed numbers, and unsafe file replacements are rejected. Python 3.9 or newer must be available on a POSIX runner. Deprecated CSP `cwd`/`variant` inputs are supported only as a migration bridge and cannot be mixed with the generic inputs.

Call `gradle-problems-summary` with `if: always()` after a Gradle step. It reads the Gradle Problems Report (default `build/reports/problems/problems-report.html`, or newline-delimited `report-paths` globs), appends one escaped, bounded Markdown section per report to `GITHUB_STEP_SUMMARY`, and exposes report and problem counts as outputs. Gradle writes the report only when problems are reported, so a missing report passes unless `fail-on-missing: "true"`; malformed or unsupported reports produce a warning. Report content is parsed as data only. See [`actions/README.md`](../actions/README.md) for the supported Gradle versions and report format.

## Docker secrets

Docker push is off by default. When `push: true`, pass both declared secrets explicitly:

```yaml
secrets:
  registry-username: ${{ github.actor }}
  registry-password: ${{ secrets.GITHUB_TOKEN }}
```

The caller must grant `packages: write` when its registry requires it. Never pass secrets via `build-args`; use BuildKit secret mounts in a project-specific workflow if secret material is genuinely needed during a build.

## Copier

```console
copier copy https://github.com/quokkify/ci-kit.git my-project --vcs-ref v4.6.1 -d module=core
copier copy https://github.com/quokkify/ci-kit.git my-project --vcs-ref v4.6.1 -d module=python
cd my-project
python -m pip install "git+https://github.com/quokkify/ci-kit@<release>"
ci-kit update --repo . --to <release>
```

`module` defaults to `core`, and each module writes its answers to `.copier-answers.<module>.yml`. A new repository is the `core` module, any of the `security`, `release`, `allure` and `renovate` modules, and one language module per stack (see [modules](modules.md)). `ci-kit update` updates every installed module, one commit per answers file; a hand-run `copier update` needs `-a .copier-answers.<module>.yml`. Since v4.0.0 there is no legacy template: `module: legacy`, `template/` and the root `.copier-answers.yml` are gone (see [leaving the legacy template](modules.md#leaving-the-legacy-template)). The shared baseline workflows are:

- `validate.yml`, owned by the `core` module, runs the Python, Node.js, Java, and Docker jobs declared by the language modules;
- `codeql.yml` analyzes GitHub Actions plus the languages of the installed language modules (or `codeql_languages`) when the `security` module is installed with `codeql`;
- `gitleaks.yml` scans both Git history and the current tree with a checksum-verified binary when the `security` module is installed with `gitleaks`;
- `labels.yml` (present when the `labels` module is installed with `ci-kit add --module labels`) syncs the organization label manifest and an optional project `.github/labels.yml` on label edits, weekly, and on demand, without deleting unlisted labels (aliases still merge old labels into their target); a project `.github/labels.yml` must be a non-empty list and must not reuse a manifest name or alias;
- `release.yml` is the caller of the branch release flow (`dev` → `release/X.Y.Z` → `main`) when the `release` module is installed;
- `allure-report.yml` securely consumes source-run `allure-results-*` artifacts and comments an Allure 3 report when the `allure` module is installed;
- `.github/renovate.json` extends the selected organization presets when the `renovate` module is installed.

The `Auto-update Copier-managed repositories` workflow runs in read-only mode on its daily audit schedule and can also be started by a CODEOWNER from the Actions UI or with `gh workflow run copier-fleet-auto-update.yml --repo quokkify/ci-kit -f dry-run=true`; the API call is authenticated by the caller's current `gh` session. A separate audit workflow used to hold this role and was removed: the same script, arguments, and reports are reached through this workflow's `dry-run` mode, so one file now covers both fronts. Full-fleet runs share one concurrency lock, while explicit `repository` dispatches use repository-specific locks; targeted updates can therefore run in parallel without GitHub silently replacing older pending runs. Because the hosted job intentionally uses only the repository-scoped `GITHUB_TOKEN`, its supported scheduled fleet is explicitly limited to public Quokkify repositories; private consumers require an explicit CODEOWNER-run local audit and are never silently claimed as covered by the badge. The workflow discovers non-archived, non-fork public organization repositories containing `.copier-answers.<module>.yml` files, accepts only answers whose `_src_path` resolves to `quokkify/ci-kit`, and performs a `ci-kit update` preview against the latest released template tag. The organization profile repository `quokkify/.github` and template source repository `quokkify/ci-kit` are explicitly excluded before Copier metadata is inspected because neither is a generated consumer project. The audit fails with a distinct drift status when any supported repository would change, making the README badge red; a green badge means the most recent audit completed and found no drift in that public fleet. An explicitly requested repository that cannot be accessed fails the run. Console output includes the recorded template version, components (inferred from the workflows), baseline coverage, and Docker, CodeQL, Allure, release, and Renovate states for each managed repository. Custom Allure and release paths are reported as `custom`, not `missing`. Drift status and configuration-gap counts are reported independently in console, Markdown, and JSON. The Actions job summary opens with one verdict and lists only the repositories that need attention, with the full fleet collapsed below (see [fleet health](fleet-health.md#markdown-report)), and the workflow uploads a versioned `copier-fleet-audit.json` artifact for automation. JSON schema version 3 moves `codeql` out of the baseline set and reports it as a feature state; version 2 added `allure_report`. The baseline is therefore `validate.yml` and `gitleaks.yml`, and a repository that opted out of CodeQL no longer counts as missing a baseline file. Module features are reported as enabled or disabled from the installed modules. A repository that still has legacy answers which render files is refused with [CIK-CORE-030](errors/CIK-CORE-030.md).

### Applying updates

Template updates reach a consumer through one of two paths, chosen by the consumer's visibility. Public consumers are served by scheduled automation in this repository; private consumers are not served by it at all and are updated by a maintainer instead.

**Public repositories, automatic.** The `Auto-update Copier-managed repositories` workflow runs immediately after the release flow tags a new toolkit version, weekly on Monday as a safety net, and on manual dispatch. The release path is a `workflow_call` from the `Release` workflow rather than a `release` or `push: tags` trigger, because the tag is created inside the `Release` run with the release App's token, and chaining keeps the fleet on the tag verified there; the `fleet-update` job needs `tag-release` and is gated on its `released` output, so an ordinary push to `main` does not run the write-capable updater, and it passes the `tag` output as `template-ref`. It passes `--public-only --write` and creates or refreshes `chore(template): update shared project template` pull requests on the deterministic `automation/copier-template-update` branch. `--public-only` is an invariant of this front rather than a discovery detail: it filters organization discovery and additionally rejects an explicitly dispatched `repository` input that is not public, failing the run with an explicit message instead of silently updating it. Write mode requires the `FLEET_UPDATE_TOKEN` secret and fails fast when it is absent; dry-run mode never writes and uses the repository-scoped Actions token. The credential behind `FLEET_UPDATE_TOKEN` must be installed on public Quokkify repositories only, so the absence of private access is structural rather than a flag in a script. It needs `Contents`, `Pull requests`, and `Workflows` read and write, plus the mandatory `Metadata` read; `Workflows` is required because the template consists of workflow files, and without it the push is rejected. Reruns are idempotent per consumer: the `automation/copier-template-update` branch is rebuilt from the consumer's default branch and force-pushed with `--force-with-lease`, so it always carries exactly one commit for the current template version, and an already-open pull request for that branch is reused rather than closed and recreated. Anything committed onto that branch by hand is therefore discarded by the next run.

**Any repository, from a maintainer's machine.** GitHub does not transfer the dispatching user's credential into a hosted workflow, so a CODEOWNER's short-lived local session remains the general-purpose path and is the only supported way to update a private consumer from here:

```console
GH_TOKEN="$(gh auth token)" python scripts/update_copier_fleet.py --org quokkify --write
gh workflow run copier-fleet-auto-update.yml --repo quokkify/ci-kit -f dry-run=true
```

The first command creates or refreshes pull requests using the caller's token without copying it into repository or organization secrets. The second command starts the read-only audit and refreshes the badge. Use `--repo owner/repository` to target one consumer and `--template-ref REF` to test an explicit released template tag such as `v4.6.1`; arbitrary branches and commit SHAs are rejected by the generated self-service workflow. Omit `--public-only` locally when a private consumer is the target.

**Install a new module across the fleet.** `--add-module MODULE` (for example `labels`) adds a module to every managed repository instead of running a template update. Each repository must already be on the target release (`--template-ref`, default the latest tag); a repository whose `core` answers are at another ref is reported as `needs-update-first`. The updater runs `ci-kit add` in a clone and opens a pull request from the `ci-kit/add-MODULE` branch titled `chore(ci-kit): add MODULE module`; an open pull request on that branch is reused and its branch refreshed. Statuses: `up-to-date` (already installed), `needs-update-first`, `would-add` (`--dry-run`), `add-rejected` (detail lists the `CIK-ADD-*` codes) and `pull-request`. The flag cannot be combined with `--auto-merge` or `--merge-ready`; `rollout_copier_fleet.py --add-module MODULE` forwards it to the pilot and fanout stages.

```console
python scripts/update_copier_fleet.py --org quokkify --public-only --add-module labels --dry-run
```

Across both paths, existing project changes are preserved by Copier's update algorithm; `.rej` conflicts fail that repository loudly instead of opening a partial pull request. The deterministic `automation/copier-template-update` branch is automation-owned and may be force-updated with an exact lease, so maintainers should not add manual commits to it. Normal updates follow the latest release tag rather than unreleased `main`.

### Self-service template update

Generated projects ship an `Update project template` workflow with a single `workflow_dispatch` trigger and no schedule. It runs `ci-kit update` against the latest released template tag (or an explicit `template-ref` input) and pushes the deterministic `automation/copier-template-update` branch. GitHub rejects a push by the project's own `GITHUB_TOKEN` that creates or changes a file under `.github/workflows/`, and most template updates change one, so a separate `push` job pushes with the optional `TEMPLATE_UPDATE_TOKEN` repository secret when it is set: a fine-grained personal access token with an expiry date, for that one repository, with `Contents` and `Workflows` read and write. The `update` job that runs the template has only `contents: read` and never sees a secret; it hands its commits to the `push` job as a Git bundle artifact kept for one day (see [security](security.md)). Setting the token has a trade-off. Unlike a `GITHUB_TOKEN` push, a push made with it starts `on: push` workflows on the update branch before review ([GitHub docs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow)), so a compromised release could run a new push-triggered workflow with the repository's secrets. Keep secret-bearing workflows behind `branches: [<default branch>]` filters or protected environments, or leave the token unset and take workflow-changing updates by hand. Without the secret it falls back to `GITHUB_TOKEN`; an update that changes no workflow file is pushed as before, and one that does stops before the push with [CIK-CORE-031](errors/CIK-CORE-031.md), listing the files and the two ways out. No cross-repository credential is needed. Before Copier runs, the supplied ref must match an exact published, non-draft, non-prerelease GitHub Release tag; this prevents a branch, SHA, or unreleased tag from selecting code while the job has `contents: write`.

It deliberately stops at pushing the branch and prints a compare link instead of opening the pull request. A pull request opened with `GITHUB_TOKEN` does not trigger `pull_request` workflows, so `Validate`, `Gitleaks`, and `CodeQL` would never run on it, and a repository with a required-status-check ruleset could never merge it. Opening it by hand costs one click and keeps every check honest.

`.rej` conflicts fail the run and nothing is pushed, so the branch never holds a half-applied template. A run that finds no changes exits cleanly without pushing.

This is the supported in-repository path for private consumers, which the public fleet automation does not serve at all and which therefore need `TEMPLATE_UPDATE_TOKEN`, and an escape hatch for public ones that do not want to wait for the weekly schedule. Both fronts write the same branch, so on a public repository a self-service run can collide with the scheduled one; the push uses an exact lease and fails rather than discarding an unseen commit. Treat it on a public repository as the exceptional path.

### Ownership of pinned tool versions

Versions inside template-owned workflow files belong to this repository, not to Renovate in the generated project. Renovate here bumps the pinned `uses:` digests and the `PyYAML`, `copier` and `jsonschema` pins inside `modules/*/template` workflows, and those bumps reach consumers through `ci-kit update`. `ACTIONLINT_VERSION` is bumped only in this repository's `validate-toolkit.yml`.

The rule that stops a consumer's Renovate from editing those same files lives in the shared preset, `quokkify/renovate-presets//presets/base`, and reaches projects through `extends`. It disables Renovate for exactly the workflow paths this template owns. Without it the same pin is proposed twice — once here and once in every consumer — and a later `copier update` lands on top of a locally moved pin, producing a `.rej` conflict in a file the project never edited.

The generated `.github/renovate.json` deliberately does **not** carry that rule, and is written only when a project is first generated. Projects extend that file with their own custom managers and package rules, so an update that rewrote it would destroy their configuration; `_skip_if_exists` keeps it owned by the project.

The split is by file, not by manager: Renovate in the generated project keeps full ownership of everything else, including project-owned workflows such as `ci.yml` and all language and runtime dependencies.

`scripts/validate.py` fails when the shared preset and the set of template workflows disagree, so a new template workflow cannot ship without extending that rule. A project pointing at a different preset repository through `renovate_config_repository` does not receive the rule and must carry its own equivalent.

### Optional Q4J test automation

Java/q4j test automation is a separate template, [quokkify/java-test-automation-template](https://github.com/quokkify/java-test-automation-template). Generate it into its own folder, for example `copier copy gh:quokkify/java-test-automation-template test-automation`. Add `java` to `renovate_presets` if Renovate should maintain it.

### Preview CI decisions locally

The `ci-kit` command installs from an exact released tag and previews, without running any build, what the toolkit workflows will decide: the Java build tool, the Node.js package manager and install strategy, and the CodeQL languages are previewed from a checkout, and the PR contract verdict from a saved pull request event. The workflows stay authoritative: ci-kit's own validation compares their decisions with the CLI on fixtures, the automatic CodeQL selection is also compared in its runs with a TypeScript copy of the same rules, and a difference is reported as a warning that never changes a job result.

The command names come from `ci-kit --help`; the purposes come from this documentation and the code.

| Command                | Purpose                                                             | Described                                                                  |
| ---------------------- | ------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| `plan`                 | Render the module declarations of a repository and report findings. | [modules](modules.md)                                                      |
| `java-build-tool`      | Preview which build tool Java CI selects.                           | [Preview Java build-tool detection](#preview-java-build-tool-detection)    |
| `node-package-manager` | Preview the Node.js package manager and install strategy.           | [Preview the Node.js package manager](#preview-the-nodejs-package-manager) |
| `pr-contract`          | Preview PR contract findings from a local event.                    | [Preview a PR contract locally](#preview-a-pr-contract-locally)            |
| `codeql-languages`     | Print the CodeQL language array for a checkout.                     | [CodeQL languages](#codeql-languages)                                      |
| `doctor`               | Check a generated repository against its template.                  | the generated `docs/ci-kit.md`                                             |
| `update`               | Update every installed module of a repository.                      | [Copier](#copier)                                                          |
| `add`                  | Install one module into a repository.                               | [modules](modules.md#adding-a-module)                                      |
| `gate`                 | Verify the `Validate` gate from CI inputs.                          | see `ci-kit gate --help`                                                   |
| `release`              | Cut, guard, tag and back-merge dev/main releases.                   | [versioning](versioning.md)                                                |

Every preview command prints its decision as one line of JSON; `--format json` is the only format and the default:

```text
{"tool":"maven"}
["actions"]
{"verdict":"pass","skipped":null,"findings":[{"severity":"warning","title":"Release note missing"}]}
```

### CodeQL languages

The generated CodeQL workflow scans `actions` plus the languages of the installed language modules. A repository that builds real source without a language module therefore gets `actions` only, and its application code is silently not scanned. Set `codeql_languages` to an explicit list to say what CodeQL should analyze:

```yaml
codeql_languages: [actions, java-kotlin]
```

Supported names are `actions`, `c-cpp`, `csharp`, `go`, `java-kotlin`, `javascript-typescript`, `python`, `ruby`, `rust`, and `swift`; unknown names, duplicates, and non-list values are rejected. Leave it empty to keep deriving the list from the installed language modules.

On pull requests the derived list is the union of the modules declared by the pull request and by its base commit, so deleting a module's `.copier-answers.<module>.yml` in a pull request does not stop CodeQL from analyzing that language. The base commit's module files are read with git and planned by the pinned ci-kit; if the base commit cannot be read, the `plan` job fails instead of planning from the pull request alone. A language that only the base commit declares is skipped, with a notice, only when the pull request leaves no file that CodeQL would read for it: any file type its extractor accepts (for example `.cjs`, `.mts`, `.pyw` or `.jsp`) or an extension-less `node`/`python` script counts as source. The skip exists only so that removing a module together with all of its code stays mergeable, since CodeQL fails a language without source; when in doubt the language is analyzed. The planning scripts run with Python's isolated mode outside the checkout, so modules committed in the pull request cannot replace the ones they import. Pushes, schedules and manual runs plan from the checked-out commit only. An explicit `codeql_languages` list is used as is.

With ci-kit installed, preview the ordered JSON array from a checkout.

```sh
ci-kit codeql-languages --repo .
```

For a pull request append `--base FULL_BASE_SHA` using the exact base commit available locally. The command inspects module filenames and the current Git index. It does not fetch the base. An invalid or missing requested commit returns 2 without a decision. For local replay of an explicit list, use `--override '["actions","go"]'`.

The reusable workflow still selects the matrix inline. Automatic runs also select the languages with a script generated from the TypeScript rules of this command, which runs on the Node.js of the runner image. A difference, a failure or a timeout of the script produces a `CodeQL shadow` warning. The script never supplies the matrix and cannot fail the job. Explicit overrides skip the comparison, checkout and installation.

### Preview a PR contract locally

Save a GitHub pull request event as `event.json`. The command expects a GitHub pull request event object, so wrap the API response in a `pull_request` key; the minimal example below produces a missing release note warning.

```json
{ "pull_request": { "title": "feat(core): add a preview", "body": "" } }
```

For a real pull request, fetch it with `gh api` and wrap it in the `pull_request` key:

```sh
gh api "repos/quokkify/ci-kit/pulls/701" --jq '{pull_request: .}' > event.json
```

```sh
ci-kit pr-contract --event event.json
ci-kit pr-contract --event event.json --format json --enforce
```

The command reads the file offline. JSON includes `verdict` (`pass`, `fail` or `skip`), `skipped` (`bot` or null) and ordered `findings` with severity and title. Include `pull_request.user` and `pull_request.labels` to replay author exemptions and waivers. Warning mode exits 0. With `--enforce`, contract errors exit 1. An unreadable file, invalid JSON or a missing PR title exits 2.

Only ci-kit validation compares the installed CLI with the [reusable workflow](../.github/workflows/pr-contract.yml). It replays fixtures and the toolkit's own PR event in both modes. Differences or unavailable comparisons produce a warning. The workflow retains its verdict and summary. Adoption requires a matching PR replay, no unexplained fixture differences and a separate delivery decision for consumers.

### Preview Java build-tool detection

Run `ci-kit java-build-tool --repo . --format json` in a Java component to preview
`build-tool: auto` without executing a wrapper. An executable `gradlew`, a
`build.gradle` file or a `build.gradle.kts` file selects `{"tool":"gradle"}`,
even alongside `pom.xml`. Otherwise `pom.xml` selects `{"tool":"maven"}`.
With no matching marker (including `mvnw` alone), the command prints
`Could not detect Gradle or Maven` to stderr and exits 2.

For compatibility with [#551](https://github.com/quokkify/ci-kit/pull/551),
the Allure component upload path still defaults to `build/allure-results`
when detection fails. This path does not select a build tool. The Java workflow
remains authoritative. Toolkit validation warns if the preview differs on fixtures.

### Preview the Node.js package manager

Run `ci-kit node-package-manager --repo . --format json` in a Node.js component to preview the manager, Yarn generation and install strategy that [`node-ci.yml`](../.github/workflows/node-ci.yml) and [`actions/setup-node`](../actions/setup-node/action.yml) select, without running Corepack, a package manager or any project script. After input validation, a nonempty `--install-command` overrides even an explicit manager and selects npm with the `custom` strategy. Otherwise `--package-manager auto` selects pnpm for `pnpm-lock.yaml`, then Yarn for `yarn.lock`, then npm. npm uses `ci` with a package lock or shrinkwrap and `install` otherwise.

```sh
ci-kit node-package-manager --repo .
ci-kit node-package-manager --repo . --package-manager pnpm --corepack-version 0.37.0
```

A v1 header anywhere in `yarn.lock` sets `classic` and selects `yarn install --frozen-lockfile`. A project pin such as `yarn@4.5.0` still determines `version` even with that lockfile. Without a pin or a Yarn version constraint, classic Yarn uses the activated default. Other Yarn projects and pnpm require a matching `packageManager` pin in `package.json`.

`--install-dependencies false` models the composite action and leaves `strategy` null. Add `--cache-dependencies false` to skip preparation too. The npm version and enabled cache path are null because they depend on the runner. Input validation errors exit 2. Manifest and pin errors exit 1.

For classic Yarn, the preview searches from `--repo` up through parent directories for a `packageManager` pin. It checks `devEngines.packageManager` in the selected manifest, including version constraints and `onFail`. An exact Yarn version there can supply a missing pin. If only a range such as `^4` is available, `version` is `null` because Corepack selects a release from the registry in CI. The preview still reports the manager and install strategy.

Toolkit validation compares both YAML definitions with the preview using real Corepack and an isolated local registry. It reports differences as warnings.

### Repository options

These answers belong to the owning module (`security` or `allure`). Their defaults render the workflows exactly as before they existed.

- `gitleaks_job_name` (default `gitleaks`): display name of the Gitleaks scan job, which is its status check context.
- `gitleaks_scan` (default `history`): `history` scans Git history and the current tree; `tree` scans only the current tree.
- `gitleaks_aggregate` (default `false`): adds a `complete` job named `Gitleaks` that passes only when the scan passes.
- `codeql_aggregate` (default `false`): adds a `complete` job named `CodeQL` that passes only when every CodeQL analysis passes.
- `allure_group_by` (default `[epic, feature, story]`): the `groupBy` labels of the Allure awesome report.

Language jobs come from the language modules' declarations (`.ci/modules/<language>.yml`, see [modules](modules.md)); every component has a stable `id` (a GitHub Actions job identifier) and a display `name`. Leave out the language modules when the repository owns custom language-specific validation; Gitleaks still remains present, and CodeQL Actions analysis does too unless it is switched off. The `renovate` module uses presets from `quokkify/renovate-presets` by default. Set `renovate_config_repository` to another GitHub `owner/repo` slug when a project should consume a different shared preset repository; it names the preset repository, not the generated consumer repository. Set `renovate_presets` to a non-empty YAML list of selected preset names, preserving the desired extends order. Supported names map to paths as follows: `default` -> `presets/base`, `python` -> `presets/python/default`, `javascript` -> `presets/npm/default`, `java` -> `presets/gradle/default`, `docker` -> `presets/docker/default`, and `github-actions` -> `presets/github-actions/default`. The default is `default`, `github-actions`, `python`. The generated extends entries follow that preset repository's default branch intentionally; pin them manually later if a stricter stability policy requires it. Set `codeql: false` in the `security` module when a repository cannot run code scanning: GitHub Advanced Security is required for private repositories, and without it the generated job fails on every pull request. Commit every `.copier-answers.<module>.yml`; they are the update contract. Review generated pull requests before merging them.

## Copier Allure reporting

For consumers that own their test workflow, call the trusted publisher at job level from a thin `workflow_run` trigger. Use the report core for a caller that does not publish Pages. Pass the exact source workflow name/path, a dedicated artifact prefix, and caller-owned Allure config. Replace `RELEASE_TAG` with a toolkit release that contains the core/Pages split before migrating an existing caller:

```yaml
jobs:
  allure:
    uses: quokkify/ci-kit/.github/workflows/allure-publisher-core.yml@RELEASE_TAG
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      source-workflow: Run tests
      source-workflow-path: .github/workflows/test.yml
      artifact-prefix: allure-results-
      minimum-artifacts: 1
      config-file: tools/allure/allurerc.mjs
      categories-file: tools/allure/categories.json
      history-path: allure-history/history.jsonl
      publish-pages: false
```

The report core keeps resolve, bounded download, read-only generation, and PR-comment write in separate jobs. Optional Pages publication is a separate `allure-pages.yml` reusable workflow with `contents: write`, called only by Pages-enabled generated workflows. A caller with Pages disabled requests no contents-write permission anywhere in its called graph. Zero matching artifacts warn and skip when `minimum-artifacts: 0`; a partial/expired/oversized contract fails closed. It resolves exactly one current open PR, suppresses stale source runs, and never publishes Pages for fork or Dependabot PRs. The workflow pins every action by full commit SHA and delegates report generation to the standalone `quokkify/allure-report-action`; callers remain responsible for project-specific config, categories, URLs, and the source artifact upload.

The caller permissions above are the maximum needed by the report core. Each child job uses its own scoped `github.token`: the generator receives only `actions: read` and `contents: read`, and the commenter receives `pull-requests: write`. New generated callers pass no token secret. The optional legacy `github-token` secret remains supported for existing callers, but a custom credential can retain broader permissions in every job; job permissions cannot attenuate that credential.

The original `allure-publisher.yml` API remains available as a wrapper around the same-commit core and Pages workflows, with its existing input names and optional token override. Its optional Pages path still requires a maximum `contents: write` grant because GitHub checks nested workflow permissions statically. Prefer the core for custom report-only callers. Keep legacy `pages-url` as a full report URL and `pages-destination-directory` as the HTML-root destination: `managed-pages-layout` defaults to false, preserving that layout. Generated callers opt into the managed layout and derive the `/allure/pr-N/allure-report/` link and destination from the validated PR number.

Both `allure-publisher.yml` and `allure-pages.yml` accept `publisher: action|plugin` (an optional string, default `action`; any other value fails the Pages job before the report is downloaded). A direct or wrapper caller opts in with `publisher: plugin` on its Pages call, and the `plugin` differences listed under `allure_pages_publisher` below apply, in particular the destination segment charset for a custom `pages-destination-directory`.

Install the `allure` module to generate `.github/allure/allurerc.mjs`, `.github/allure/safe_extract.py`, and `.github/workflows/allure-report.yml`. In component mode the report reads one uniquely named `allure-results-<id>` artifact per component from the `Validate` workflow, where `<id>` is the component's stable job identifier. A Java component with `test_modules` instead uploads one `allure-results-<id>-<module id>` artifact per module that sets `results` (see [modules](modules.md#build-modules-test_modules)). A component that does not set `upload_test_artifacts` in its module declaration (`.ci/modules/<language>.yml`) uploads `allure-results-<id>` by default from `allure-results` (`python`, `node`), Gradle's `build/allure-results` or Maven's `target/allure-results` (see [default Allure upload](modules.md#default-allure-upload-in-component-mode)). To use another directory, set `test_artifact_path`; to skip a component, set `upload_test_artifacts: false`. Configure the project's test adapter to write there—for example `pytest --alluredir=allure-results`, an Allure-enabled Java test task, or the selected Node test framework's Allure reporter. The template deliberately does not modify dependency manifests or replace project-specific test commands.

`allure_source` selects where report results come from: `external` (the default) or `component`. Use `component` when the language modules upload the results from `Validate`. Use `external` when a repository's real tests run in a project-owned workflow; the report then uses the external workflow contract below, and module declarations need no Allure upload. No placeholder artifacts or hand-written report jobs are needed.

Repositories without language modules can still use the managed report workflow while retaining project-owned test orchestration. Configure the exact `allure_external_workflow_name` and `.github/workflows/...` path, a dedicated artifact-name prefix, and a minimum/maximum artifact count from 1 through 50. The source workflow must upload only Allure result bundles under that prefix; keep broader JUnit, logs, and build reports in separately named artifacts. Every selected bundle is subject to the same aggregate compressed/expanded limits and collision checks. Use `allure_categories_file` when the project owns an optional categories JSON file; the generated workflow verifies that the configured source workflow and categories file exist. External artifacts are many separate per-job bundles rather than one merged result set, so the extractor materializes each one into its own `.allure-input/source-artifacts/<artifact-name>/` subdirectory, adding an `allure-results/` level when the bundle was uploaded flat. Every job can therefore ship its own colocated `ci-env-fragment.properties`. The extractor rejects colliding paths only within one artifact, but the report action still flattens all jobs into one results directory and rejects same-named files whose content differs between jobs, such as `executor.json`, `environment.properties`, or `categories.json`; keep those identical or ship them from one job. The extractor also fails early, naming the artifact, when a bundle has no `allure-results` directory the report action would scan, keeps `*-result.json` or `*-container.json` outside it, or nests files below it, because the action reads only regular files directly under each `allure-results` directory. Because the report action reads that directory explicitly rather than through `auto`, every external bundle must carry the fragment at its results root with exactly one `Module` (or `<Prefix>.Module`) value; a bundle without one fails report generation. Artifact names `allure-results`, `allure-report`, `dist`, `node_modules`, and `venv` are rejected because the report action does not scan them as per-job sources; the same skipped names, plus `.git`, `.gradle`, `.idea`, and `.venv`, hide any `allure-results` directory below them. The report action receives that path as `source-artifacts-directory` alongside `results-directory: .allure-input/results`. The two directories must stay distinct: with both pointed at `results-directory`, nothing flattens the per-job trees and Allure reads zero tests from a directory that does hold results. Component mode keeps the single already-merged directory, because each component uploads exactly one bundle.

The follow-up resolves the current open PR through GitHub's API, requires its repository and head SHA to match the exact source run, validates either the versioned component artifact naming contract or the configured external prefix/count contract, rejects expired artifacts, and suppresses stale runs and superseded attempts of the same run. Component artifact identities come from the source run, allowing reports during a component-ID migration without consulting the current template component inventory. Artifact download, collision-safe bounded merging, and Allure generation happen in a read-only job. Compressed bytes are streamed into `runner.temp`; central-directory, path, type, count, per-file, and aggregate expanded-size limits are verified before any archive member is extracted. Extraction also stays under `runner.temp`; only fully validated regular files are then copied into a symlink-checked isolated workspace directory. The Pages job applies the same bounded pre-extraction gate to the generated report artifact before publication. A separate narrowly privileged job forwards the compact comment generated by the trusted report builder, requires exactly one final marker, and updates only the trusted bot comment. It rechecks the current head and newest source run before posting; input artifact files are never executed as comment-generation scripts. Fork and Dependabot PRs receive that safe comment but never Pages publication.

Set `allure_publish_pages: true` only when the repository intentionally publishes reports, and provide the real `allure_pages_url` served by the repository. Only the separate Pages call receives `contents: write`; it independently rechecks the source workflow identity, current same-repository PR, newest source run and attempt, and the exact generated report artifact. It repeats freshness checks after bounded extraction immediately before publishing below `allure/pr-N` on `gh-pages`. Configure GitHub Pages to serve that branch/root and ensure repository Actions policy permits write tokens. Pages remains disabled by default.

`allure_pages_publisher` chooses how the Pages job publishes and is asked only when `allure_publish_pages` is true. The default `action` keeps the pinned `quokkify/gh-pages-subdir-action` step; the generated workflow is byte-for-byte what earlier versions rendered, and for a repository whose answers file has no such key, an update leaves the generated workflow unchanged and adds the line `allure_pages_publisher: action` to `.copier-answers.allure.yml`. `plugin` is opt-in: the Pages job publishes with the `allure-gh-pages publish` command from `@quokkify/allure-plugin-gh-pages`, whose version is pinned with its integrity hash in the toolkit and installed with `npm ci --ignore-scripts` from the toolkit lock file in a step that receives no token. With both publishers the report is still built without write access and published by a separate job after the same two freshness checks, and the job permissions are the same. In `plugin` mode the code that runs with the write token is `actions/setup-node` and the pinned npm package, instead of the action. To switch, run `copier update --defaults -a .copier-answers.allure.yml --vcs-ref <release> --data toolkit_version=<release> --data allure_pages_publisher=plugin`, where `<release>` is the first toolkit release that includes this option (check the changelog and release notes); on an older pinned template the answer is ignored, and with a `toolkit_version` that predates the option the called Pages workflow does not define the `publisher` input; GitHub treats an input passed to a reusable workflow that does not specify it as an error, so the generated workflow fails. Run the same command with `allure_pages_publisher=action` to roll back. The only difference in the generated workflow is one `publisher: plugin` input on the `pages` job.

What stays the same with `plugin`: the commit author (`github-actions[bot]`) and message (`docs(pages): deploy <destination>`), sibling directories on the Pages branch are preserved, no retention pruning happens, and the branch is `gh-pages`. What differs from `action`:

- The destination below the Pages branch may only contain the characters `A-Z a-z 0-9 . _ -` in each path segment (the action accepted others, such as spaces). The generated `allure/pr-N` destination is unaffected.
- A report directory that contains no files: the action publishes the empty directory, which deletes what was at the destination; the plugin command refuses and fails the job. A report directory that holds a symbolic link, another special file or a `.git` entry fails the job as well.
- A `.nojekyll` at the root of the Pages branch that is a symbolic link or a directory is replaced with an empty regular file; the action fails the job in the symbolic link case.
- Files are added to the commit with force, so a `.gitignore` on the Pages branch no longer excludes report files (the action honours it).
- The Pages job installs the pinned package with `npm ci`, so it needs access to the npm registry.
- A rejected push is retried with three lease-protected attempts instead of two.

Allure decides which tests are new, flaky, regressed, or fixed only from the history it reads through its `historyPath`; with no history, Allure lists every test as new in each report and PR summary. Hosted runners start empty, so the report core carries that file between runs when a caller sets `history-path` to a workspace-relative `<directory>/<file>.jsonl` equal to the config's `historyPath`. Allure resolves `historyPath` against the working directory, which is the workspace root, not the config file's directory. Before generation, the read-only generator selects the newest artifact named `allure-history-<source workflow id>-pr-<N>` produced by a completed, successful earlier run of the same calling workflow, passes it through the bounded extractor outside the workspace, requires exactly one file containing JSON objects, and copies only that file to `history-path`. It never deletes checked-out files, and it fails rather than overwrite an existing file at that path. Allure then reads, updates, and trims the history itself, and the updated file is uploaded as a new artifact with the same name, retained for 30 days; no run replaces an earlier artifact. Missing or expired history starts a new history with a notice. API errors, an oversized artifact, unexpected files, or a corrupted line fail the job. Cancelled and failed runs are never selected, and neither are runs skipped as stale before generation. The per-PR stream never includes another pull request, a run ID, or a head SHA. The first report of a pull request therefore lists every test as new, and later reports compare with that pull request's previous accepted report, not with the default branch. Each source workflow keeps its own history stream; enable history for at most one report-core call per source workflow in a calling workflow. When Allure writes no file, for example with `appendHistory: false` and no earlier history, nothing is persisted and the job warns. When restored history comes back unchanged, it is persisted again and the job warns as well. Generated repositories set `historyPath: "./allure-history/history.jsonl"` and `historyLimit: 20` in `.github/allure/allurerc.mjs`, and their caller passes the same path; edit both together. Pages publication is unchanged, and history is not published to Pages. Leave `history-path` empty when the config uses an Allure Service or another history store you already operate.

Report runs are serialized per triggering source workflow, head repository, and branch: a newer commit cancels the older in-progress report of the same source, so the single marked PR comment is updated for every new head. Report runs triggered by different source workflows, and report-core calls for different sources in one caller, never cancel each other. A caller that listens to several source workflows therefore cannot lose the report of the workflow that owns the results.

Both source modes use thin generated callers. These core/Pages endpoints must exist in the published toolkit release selected by `toolkit_version`. Fresh copies of a released template derive that default from the exact selected tag; non-release local sources retain the documented fallback. Updates preserve existing answers; `ci-kit update` and the fleet update set `toolkit_version` to the target release. A hand-run update needs `copier update --defaults -a .copier-answers.allure.yml --vcs-ref <new-release> --data toolkit_version=<new-release>`. Do not point a new thin caller at an earlier tag that lacks these endpoints. Copier owns their source bindings, permissions, triggers, config, and local extractor copy; the consumer owns its source test workflow and dedicated uploads. The reusable downloader and Pages job obtain the bounded extractor from `job.workflow_repository` at `job.workflow_sha`, the exact called toolkit workflow commit, and check out caller report configuration at `github.sha`. A caller therefore does not need a local extractor to use the reusable API, and no PR checkout supplies executable extraction code.

### Test-pyramid advisory output

`allure-publisher.yml` and `allure-publisher-core.yml` forward the standalone `allure-report-action` test-pyramid inputs under the same names: `pyramid-enabled`, `pyramid-markdown-file`, `pyramid-json-file`, `pyramid-gates-json-file`, `pyramid-source-run-id`, `pyramid-head-sha`, `pyramid-policy-path`, `pyramid-artifact-name`, and `pyramid-retention-days`. The feature is opt-in: `pyramid-enabled` defaults to `false` and the other inputs default to the action's own defaults, so callers that omit them behave exactly as before.

When enabled, the action (v0.5.3) writes the pyramid snapshot and advisory gate files, emits a `Test pyramid (advisory)` warning annotation per tripped gate, appends the gate table to the job summary, and uploads the files as the `pyramid-snapshot` artifact. The gate check always exits zero, so it never fails the job. `pyramid-source-run-id` and `pyramid-head-sha` are derived from the verified source workflow run when left empty; set them only to override. `pyramid-policy-path` links a caller-repository policy file. No permissions beyond the existing report contract are added. See `examples/allure-pyramid.yml`.

## Releases

Use [`examples/release-branch.yml`](../examples/release-branch.yml) for the branch release flow; it relies on Conventional Commits. A manual `Release` run on `dev` cuts `release/X.Y.Z` and opens the pull request `Release X.Y.Z` into `main` with the notes; merging it with a merge commit tags the release, creates the GitHub Release and back-merges the release into `dev`. The generated `docs/ci-kit.md` describes each step.

## Renovate

New Copier-generated projects extend selected presets from `quokkify/renovate-presets` by default. The repository slug comes from the `renovate_config_repository` Copier answer, so project teams can point new projects at their own shared Renovate preset repository while keeping the selected preset paths. The `renovate_presets` answer uses user-facing names: `default` maps to `//presets/base`, `python` to `//presets/python/default`, `javascript` to `//presets/npm/default`, `java` to `//presets/gradle/default`, `docker` to `//presets/docker/default`, and `github-actions` to `//presets/github-actions/default`.

The bundled `github>quokkify/ci-kit//renovate/default.json` preset remains available for toolkit-specific workflow reference updates. New generated projects intentionally follow the shared preset repository's default branch unless the generated `.github/renovate.json` is manually pinned to a tag or commit later.

The repository also manages versions that are easy to miss with Renovate's built-in managers:

- `_min_copier_version` in the root `copier.yml` uses the PyPI `copier` datasource.
- Every `copier==`/`PyYAML==` pin under `.github/workflows/` and in the project template's
  workflow templates uses the same PyPI datasource, so a Copier bump lands in all of them at
  once. `scripts/validate.py` rejects any fleet pin below `_min_copier_version`, so a partial
  bump would block its own update PR; `tests/test_composite_actions.py` guards the coverage.
- The fleet workflow holds the write-capable `FLEET_UPDATE_TOKEN`, so it installs nothing by
  name: it skips the `setup-python` wrapper's unhashed pip bootstrap and runs
  `pip install --require-hashes --no-deps` from `requirements/fleet-build.lock` (pip itself and
  the tools that build PyYAML's sdist) and then `requirements/fleet.lock`. Both are generated by the
  `uv pip compile` command recorded in their headers from `requirements/*.in`. Renovate's
  `pip-compile` manager bumps the `.in` pins together with `pyproject.toml` in one grouped PR,
  regenerates the locks, and refreshes transitive pins in its weekly lock file maintenance. Updates
  to `requirements/fleet*` and `requirements/release*` never automerge and wait seven days after a
  release.
- The reusable release-flow workflows (`release-branch.yml`, `release-tag.yml`,
  `release-back-merge.yml` and `release-guard.yml`) install `requirements/fleet-build.lock` and then
  `requirements/release.lock`, read from the toolkit checkout, and then the toolkit itself with
  `--no-deps --no-build-isolation`, so no release job runs an unpinned package. The release lock
  holds the runtime dependencies of `pyproject.toml` without Copier, and their dependencies.
  `scripts/validate.py` fails when `requirements/release.in` pins anything else, or when a
  requirement of `requirements/release.lock` is not in `requirements/fleet.lock` with the same
  version, marker and hashes. `tests/test_release_install.py` installs as the release jobs do,
  fails when the installed packages are not exactly what `release.in` needs, and runs the release
  suites there, so an import of something else fails on the paths that the suites run.
- Toolkit release tags in Markdown and example YAML use the GitHub tags datasource.
- The documented Compose health action release follows the same GitHub tag as the pinned action implementation.

This keeps the version shown to readers consistent with the version executed by CI. Review the generated PR as usual; Renovate never automerges these changes.

## Action pins and project updates

Executable examples use `uses: owner/repo/path@<full commit SHA> # vX.Y.Z`. The SHA must be the commit of the release in the comment; a feature-branch commit must not be labeled as an already published version. Renovate's native GitHub Actions manager updates the digest and release comment together, including files in `examples/`. Behavior tests check the action contract and pin format without hard-coding a particular dependency release.

Existing consumers do not need a bulk migration: exact toolkit release tags remain supported, and generated validation already accepts full SHA pins with a matching release comment. A same-release digest pin does not require changing project commands or Copier answers. For a toolkit version upgrade, use the Copier/fleet update so `_commit`, `toolkit_version`, generated workflows, and project-owned workflow references move together. The fleet updater already resolves the release commit and updates both the SHA and its comment. A separate version bump that leaves Copier answers behind is still rejected intentionally; pinning alone cannot repair an incomplete template upgrade.

The new `gradle-project-command` output is optional. Released examples use the existing `gradle-command` output until their pinned release exposes the new API. Existing commands and the legacy output continue to work; adopt the new output when updating a project that needs explicit nested-project selection.
