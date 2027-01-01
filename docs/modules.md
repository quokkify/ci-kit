# Modules

ci-kit is a set of Copier modules. Each module is a Copier template under `modules/<module>/template` selected with `-d module=<module>` (default `core`), and each records its answers in `.copier-answers.<module>.yml`. Since v4.0.0 there is no legacy template: `module: legacy`, `template/` and the root `.copier-answers.yml` are gone. A repository that still has legacy answers leaves them as described in [leaving the legacy template](#leaving-the-legacy-template).

## Available modules

| Module | Declaration | Copier question |
|---|---|---|
| `core` | none | `project_name`, `toolkit_version` |
| `java` | `.ci/modules/java.yml` | `java_components` |
| `python` | `.ci/modules/python.yml` | `python_components` |
| `node` | `.ci/modules/node.yml` | `node_components` |
| `docker` | `.ci/modules/docker.yml` | `docker_images` |
| `security` | `.ci/modules/security.yml` | `codeql`, `gitleaks`, `codeql_languages`, `codeql_aggregate`, `gitleaks_job_name`, `gitleaks_scan`, `gitleaks_aggregate` |
| `release` | `.ci/modules/release.yml` | `release_bump_minor_pre_major`, `release_types`, `release_version_files`, `release_publish_workflow`, `release_publish_permissions`; answers that name `release-please` are refused with [CIK-REL-016](errors/CIK-REL-016.md) |
| `allure` | `.ci/modules/allure.yml` | `allure_*` |
| `renovate` | `.ci/modules/renovate.yml` | `renovate_config_repository`, `renovate_presets` |
| `labels` | `.ci/modules/labels.yml` | `toolkit_version` |

The repository options `gitleaks_job_name`, `gitleaks_scan`, `gitleaks_aggregate`, `codeql_aggregate` and `allure_group_by` (an `allure_*` answer) are described in [usage](usage.md#repository-options).

ci-kit itself carries only `.ci/modules/release.yml` for the `release` module and no `.copier-answers.release.yml`. `ci-kit release doctor` accepts the declaration on `dev` in place of the answers.

The `allure` module also asks `allure_pages_publisher` (`action`, the default, or `plugin`) when `allure_publish_pages` is true; see the Pages paragraph of [usage](usage.md) for what `plugin` changes. There it also asks `allure_pages_keep`: how many of the newest reports stay on the Pages branch, `0` (the default) for all of them.

A new repository is `core` plus any of `security`, `release`, `allure` and `renovate` plus one language module per stack.

A language declaration is `schema_version: 1` plus `components`, one mapping per component. Required fields: `id` (stable job identifier), `name` (display name), `path` (component directory, no `..` segment or glob characters), and the language version (`java_version` for `java`). Every other field is optional and mirrors an input of the module's reusable workflow in snake_case (for example `run_lint`, `test_command`, `timeout_minutes`); every `*_version` is a string such as `"3.12"`, and unknown keys are rejected. `docker` components need only `id`; `name`, `context`, `dockerfile` and `target` are optional.

The language version is optional in a declaration, but new projects pin it: the default answers of `python` and `node` set `python_version` and `node_version` to the workflow default. If a declaration omits it, the workflow default applies and can change with a ci-kit release. A docker `dockerfile` is resolved from the repository root, not from `context`.

`test_artifact_name` defaults to a fixed per-language name, so set a unique `test_artifact_name` per component when more than one component uploads test artifacts. For an Allure report in component mode, every component must upload its results as `allure-results-<id>`: set `upload_test_artifacts: true`, `test_artifact_name: allure-results-<id>` and `test_artifact_path` to the Allure results directory. In component mode, `ci-kit plan` adds this upload by default to a component that does not set `upload_test_artifacts` (see [default Allure upload in component mode](#default-allure-upload-in-component-mode)). `test_artifact_path` must point at one results directory: the report reads only files directly at the artifact root, so the report job fails when any component artifact holds a `*-result.json` below the root (for example when a glob such as `**/build/allure-results` uploads nested module directories) or when the artifacts hold no `*-result.json` at all.

```yaml
schema_version: 1
components:
  - {"id": "backend-python", "name": "Backend Python", "path": "backend", "python_version": "3.12", "run_lint": false}
```

### Default Allure upload in component mode

When the `allure` module is installed with `allure_source: component`, `ci-kit plan` turns the Allure upload on for every `java`, `python` and `node` component that does not set `upload_test_artifacts`. Such a component uploads `allure-results-<id>`, and its `test_artifact_path` defaults to `allure-results` for `python` and `node`, `build/allure-results` for Gradle and `target/allure-results` for Maven (with `build_tool: auto`, the tool is detected the way `java-ci` detects it). A `test_artifact_name` or `test_artifact_path` set in the declaration is kept. No default upload is added to a component that sets `upload_test_artifacts` (true or false), sets a `test_artifact_name` that does not start with `allure-results-`, has `test_modules`, or sets `run_tests: false`; set `upload_test_artifacts: false` for a component that writes no Allure results, because the upload fails when the directory is missing. Repositories without the `allure` module and repositories in external mode keep the workflow defaults. The defaults are applied at plan time, so the rendered declarations do not change.

### Build modules (`test_modules`)

A `java` component can run its tests as one job per build module instead of one job for the whole build. Add `test_modules` to the component:

```yaml
schema_version: 1
components:
  - id: archgate-java
    name: ArchGate Java
    path: .
    java_version: "21"
    test_modules:
      - id: core
        module: ":core"
        results: engine/core/build/allure-results
      - id: testing
        module: ":testing"
        test_command: ./gradlew :testing:check --console=plain
        results: testing/build/allure-results
```

For Maven, `module` is the `-pl` selector, for example `module: engine/core` or `module: ":artifactId"`.

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Matches `^[A-Za-z_][A-Za-z0-9_-]*$`; names the job and the artifact suffix. Unique within the component. |
| `module` | yes | Gradle project path (`:core`) or Maven `-pl` selector. No whitespace. |
| `test_command` | no | Trusted single-line command (no line breaks) that replaces the default test command. |
| `results` | no | Allure results directory relative to the component `path` (single line, no `..`, no glob). When set, the module's results are uploaded. |

Next to `test_modules`, the component-level `test_command`, `upload_test_artifacts`, `test_artifact_name` and `test_artifact_path` are rejected (`CIK-CORE-004`). `run_tests: false` disables all module jobs.

A component with `test_modules` runs a `checks` job (setup, lint and build, no tests) and one `test (<id>)` job per module, shown in GitHub as `java (<component name>) / test (<id>)`. A failing module job fails the component, so the `Validate` gate stays red. The default build in `checks` is `build -x test` for Gradle and `package -DskipTests` for Maven. Components without `test_modules` keep the single `ci` job.

Default module commands:

- Gradle: `<runner> <module>:test --console=<mode>`, with bounded recovery.
- Maven, two steps: `<runner> --batch-mode --no-transfer-progress -pl <module> -am install -DskipTests` installs the upstream modules, then `<runner> --batch-mode --no-transfer-progress -pl <module> test` runs only that module's tests.
- A module `test_command` replaces these commands, and the Maven prepare step is skipped.

Each module job exports `MODULE_PATH=<module>`. The Allure label for the module is not set by the template; read `MODULE_PATH` in the project's own test listener if you need one.

When `results` is set, the job uploads `allure-results-<component id>-<module id>` (`if-no-files-found: warn`). In the `merged` layout of the Allure report the per-module bundles are flattened into one directory, so three files that every module could write would collide: a preflight step fails the job if `environment.properties`, `executor.json` or `categories.json` is found under `results`. Set categories with `allure_categories_file` of the `allure` module instead. `ci-kit plan` reports a duplicate module `id` or a duplicate uploaded artifact name across components (`CIK-CORE-005`), and an artifact name longer than 128 characters or more than 50 `allure-results-*` artifacts when the `allure` module is installed (`CIK-CORE-013`, see [the error page](errors/CIK-CORE-013.md)).

## States

The fleet inventory classifies every repository by its answers files:

| State | Meaning |
|---|---|
| `modules` | Module answers (`.copier-answers.<module>.yml`) only. |
| `legacy` | A root `.copier-answers.yml` whose `handed_off` does not list every area; the fleet refuses the repository with `CIK-CORE-030`. |

## Leaving the legacy template

ci-kit v4.0.0 cannot update a repository whose legacy `.copier-answers.yml` still renders files, and it has no `migrate-legacy` command. The legacy answers name the areas already owned by modules in `handed_off`; there are six areas: `validate`, `base`, `security`, `release`, `allure` and `renovate`.

- **Every area handed off.** The legacy answers render nothing. Consumers leave them through the fleet update, which deletes `.copier-answers.yml` in one `chore(ci-kit): drop empty legacy answers` commit and updates the modules in the same run, on the same branch; a squash merge combines the drop commit and the module-update commit into one commit on `main`. A consumer's own `copier-update.yml` is still the v3.11.x one until this update lands, and that workflow does not drop them. To do it by hand, delete the file in its own commit (`git rm .copier-answers.yml`), then run `ci-kit update --repo . --to <v4 release>`. A bare `copier update` on the legacy answers is refused with `CIK-CORE-030` before anything is written. `ci-kit update` leaves such a file alone; it does not hold the module update back.
- **Any area left.** `ci-kit plan`, `ci-kit update`, the fleet update and `copier-update.yml` refuse the repository with [CIK-CORE-030](errors/CIK-CORE-030.md) and change nothing. Migrate it with ci-kit v3.11.x first: `ci-kit migrate-legacy` from that release hands the remaining areas to modules in one pull request. Merge it, delete the now empty `.copier-answers.yml` as above, then update to v4.

Required checks do not change when the legacy answers are dropped, so no ruleset switch is needed. The fleet never merges these PRs and never edits rulesets.

## The `Validate` name

The `core` caller keeps `name: Validate`. Allure external-mode `workflow_run` triggers subscribe to that workflow name, and a test in the module suite pins it. Do not rename it.

## Updating modules

`ci-kit update` refuses a repository with legacy answers that still render files (`CIK-CORE-030`) before it changes anything, then updates `core` first and the other modules in a fixed order, with one commit per answers file. The fleet `update` mode and the consumer's `copier-update.yml` first drop empty legacy answers (see above), then run `ci-kit update --repo . --to <ref>`. A `.rej` file or Copier failure stops the run with `CIK-UPDATE-001` ([runbook](errors/CIK-UPDATE-001.md)).

## Adding a module

`ci-kit add --module <m> --repo <path> --to <ref> [--template-src <src>] [--json <file>]` installs one module into a repository that already runs `core` at `<ref>`:

```bash
ci-kit add --module labels --repo . --to v4.1.0
```

It refuses to start on a dirty tree (`CIK-ADD-001`), an unknown module (`CIK-ADD-002`), a required module that is missing, at another ref, or from an untrusted source (`CIK-ADD-003`), or a file the module would render that already exists (`CIK-ADD-004`). A module whose answers file is already present is reported as installed and left alone (exit 0). Otherwise it runs `copier copy` with the module's answers file and commits `chore(ci-kit): add <m> module`. When Copier fails or the plan check reports findings, it resets to the starting `HEAD`, removes only the files it created, and reports `CIK-ADD-005`. The template source is `_src_path` from `.copier-answers.core.yml` unless `--template-src` is given. `--json` writes `module`, `ref`, `installed`, `commits`, and `findings` (each `{code, module, message, path}`); the command exits 1 when there are findings.
