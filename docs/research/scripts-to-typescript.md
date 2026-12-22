# Which helper scripts should move to TypeScript?

**Port none of them as a separate T3 task.** Two scripts should move, both inside [T4 `release`](../superpowers/plans/2026-12-16-cli-next-steps-roadmap.md#t4--release). Three can be deleted, two of them after an owner decision. The rest stay for now: they work through Copier or the fleet, they are not Python, or a port would not make them simpler.

Checked on 22 December 2026 against `dev` at `7d89795`, under the [migration rules](../decisions/cli-platform.md#how-the-migration-works).

## Scripts

"Consumers" means that a consumer repository runs the file, or the code made from it, in its own workflows. All other scripts run only in ci-kit or from a ci-kit checkout. "PyYAML" and "git" are needed besides Python.

| Script                                                                     | Lines | What it does                                              | Who runs it                                                                                              | Consumers       | Writes                                              | Tests                                                                  | Needs                                                              | Verdict                    |
| -------------------------------------------------------------------------- | ----: | --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- | --------------- | --------------------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------ | -------------------------- |
| [`enrich_release_notes.py`](../../scripts/enrich_release_notes.py)         |   917 | Renders release notes                                     | `release-branch.yml`, `release-guard.yml`, `release-tag.yml` through `CI_KIT_RENDERER`; `ci-kit release` | **Yes**         | `CHANGELOG.md`, notes file                          | `test_enrich_release_notes`, `test_release_render`, release flow tests | `gh`                                                               | **Move later** (T4)        |
| [`reconcile_ruleset.py`](../../scripts/reconcile_ruleset.py)               |   504 | Creates or updates one ruleset                            | By hand; imported by the two migration scripts                                                           | No              | GitHub rulesets                                     | `test_reconcile_ruleset` (also a CI step), `test_release_doctor`       | `ci_kit.release`, API token                                        | **Move later** (T4)        |
| [`migrate_release_flow.py`](../../scripts/migrate_release_flow.py)         |   915 | Moves a repository to the `dev` release flow              | By hand                                                                                                  | No              | Branches, settings, rulesets, PR bases; report file | `test_migrate_release_flow`                                            | PyYAML, `ci_kit.release`, `reconcile_ruleset`, token               | **Delete** (owner decides) |
| [`migration_checks.py`](../../scripts/migration_checks.py)                 |   329 | Switches required checks after the old validate migration | By hand                                                                                                  | No              | GitHub rulesets                                     | `test_migration_checks`                                                | PyYAML, `ci_kit`, `fleet_health`, `reconcile_ruleset`, `gh`, token | **Delete**                 |
| [`capture_release_fixtures.py`](../../scripts/capture_release_fixtures.py) |   278 | Records release history as test data                      | By hand                                                                                                  | No              | Files in `tests/fixtures/`                          | `test_release_replay`                                                  | `ci_kit.release`, the renderer, `git`, `gh`                        | **Delete** (at T4)         |
| [`validate.py`](../../scripts/validate.py)                                 |  2714 | Checks the repository's policies and templates            | `validate-toolkit.yml` lint job; by hand                                                                 | No              | Temporary files                                     | Several suites import or run it                                        | PyYAML, Copier, actionlint, `git`, `npx`                           | Keep                       |
| [`validate_helpers.py`](../../scripts/validate_helpers.py)                 |    95 | Shared checks, including the generated `pr-contract.yml`  | Imported by `validate.py`                                                                                | No              | Nothing                                             | `test_validate_helpers`, `test_pr_contract`                            | PyYAML                                                             | Keep                       |
| [`run_test_suites.py`](../../scripts/run_test_suites.py)                   |   180 | Runs the Python suites in shards                          | `validate-toolkit.yml` unit jobs; `validate.py`                                                          | No              | Nothing                                             | `test_validation_entrypoints`                                          | `git`                                                              | Keep                       |
| [`verify_ci_gate.py`](../../scripts/verify_ci_gate.py)                     |   389 | Waits for green CI on a release merge or a fleet pilot    | `release.yml` `verify-release`; imported by the rollout                                                  | No              | Nothing                                             | `test_ci_rollout`, `test_own_release`                                  | `ci_kit`, `gh`; PyYAML and the fleet updater for pilots            | Keep (until T5)            |
| [`check_action_shells.py`](../../scripts/check_action_shells.py)           |    42 | ShellCheck for Bash inside composite actions              | `validate-toolkit.yml` lint job                                                                          | No              | Nothing                                             | None                                                                   | PyYAML, ShellCheck                                                 | Keep                       |
| [`validate_python_fixture.py`](../../scripts/validate_python_fixture.py)   |    45 | Builds and tests the Python fixture                       | `validate-toolkit.yml`; `validate.py`                                                                    | No              | Temporary files                                     | It is a test                                                           | Standard library                                                   | Keep                       |
| [`validate_node_fixture.mjs`](../../scripts/validate_node_fixture.mjs)     |    31 | Builds and tests the Node fixture                         | `validate-toolkit.yml`; `validate.py`                                                                    | No              | Temporary files                                     | It is a test                                                           | Node, npm                                                          | Keep (already JavaScript)  |
| [`validate_java_fixture.sh`](../../scripts/validate_java_fixture.sh)       |   175 | Tests the Java fixture and the Gradle resolve script      | `validate-toolkit.yml`; `validate.py`                                                                    | No              | Temporary files                                     | It is a test                                                           | Bash, JDK, Maven, Gradle, `python3`                                | Keep (not Python code)     |
| [`validate_modules_fixture.py`](../../scripts/validate_modules_fixture.py) |   126 | Renders modules and runs `ci-kit doctor`                  | `validate-toolkit.yml` modules job                                                                       | No              | Temporary files                                     | It is a test                                                           | PyYAML, Copier, `ci_kit`, actionlint, `git`                        | Keep (Copier)              |
| [`render_codeql_workflows.py`](../../scripts/render_codeql_workflows.py)   |    59 | Renders template workflows for CodeQL                     | `codeql.yml`                                                                                             | No              | `.github/workflows/codeql-generated-*`              | `test_validation_entrypoints`                                          | PyYAML, Copier                                                     | Keep (Copier)              |
| [`update_copier_fleet.py`](../../scripts/update_copier_fleet.py)           |  2350 | Opens and merges template update PRs                      | The rollout; by hand                                                                                     | No              | Branches and PRs in consumers; reports              | `test_update_copier_fleet`, `test_v5_upgrade`, `test_deletion_only`    | PyYAML, Copier, `ci_kit`, `git`, `gh`                              | Keep (fleet)               |
| [`rollout_copier_fleet.py`](../../scripts/rollout_copier_fleet.py)         |   172 | Runs the updater in stages behind pilot checks            | `copier-fleet-auto-update.yml`                                                                           | No              | Same, through the updater                           | `test_ci_rollout`                                                      | The updater, `verify_ci_gate`                                      | Keep (fleet)               |
| [`fleet_health.py`](../../scripts/fleet_health.py)                         |   289 | Collects adoption and CI evidence                         | The updater with `--include-health`; `migration_checks.py`                                               | No              | Nothing                                             | `test_fleet_health`                                                    | PyYAML, `ci_kit.release`                                           | Keep (fleet)               |
| [`render-pr-contract.mjs`](../../scripts/render-pr-contract.mjs)           |    64 | Generates `pr-contract.yml` from TypeScript               | By hand; `cli-pilot.yml` with `--check`                                                                  | Its output only | `pr-contract.yml`                                   | `test_pr_contract` checks the output                                   | Node, esbuild                                                      | Keep (already JavaScript)  |
| [`pr_contract.yml.in`](../../scripts/pr_contract.yml.in)                   |    29 | Workflow template for that generator                      | The generator; `validate.py`                                                                             | Its output only | Nothing                                             | `test_pr_contract`                                                     | —                                                                  | Keep (YAML)                |

## What should move

### Release notes renderer

- **Simpler:** the engine imports the renderer from a file path at run time and first [copies it outside the checkout](../../tools/ci_kit/release/prepare.py), so that a release branch cannot replace it. One bundled file removes `CI_KIT_RENDERER`, the dynamic import and the copy. The PR contract and the renderer read the same PR sections; today [an equivalence script](../../tests/cli/pr_contract_equivalence.py) compares the two parsers across two languages.
- **Size:** 917 lines and two dedicated test files of about 940 lines. `tools/ci_kit/release/` has another 2,615 lines. The roadmap's "about 2,600 lines" for T4 therefore leaves the renderer out: the real size is about 3,500.
- **Main risk:** one changed byte. `refresh` renders the notes again, so any difference between the two versions pushes an extra commit to the release branch and restarts its checks. The release check itself does not compare the text. The regular expressions and line splitting need Python's behavior.
- **Depends on:** T4, the first CLI release and its tag ruleset (ADR 04). It cannot move first: the Python engine calls it in-process, so an early port needs a bridge or a second copy.

This is the only script that consumers run. The reusable release workflows would download the pinned CLI file in place of `pip install`; no consumer needs a `package.json`. On 22 December, 13 public consumers had release module answers.

### Ruleset reconciler

- **Simpler:** `release doctor` and the reconciler can share one definition of the flow rulesets. Today `test_release_doctor` loads the Python script to check that the doctor accepts what it writes.
- **Size:** 504 lines and 625 lines of tests.
- **Main risk:** it writes rulesets. A wrong field can weaken branch protection. Compare the request bodies of both versions before the switch.
- **Depends on:** T4, and on the two migration scripts. Both import it, so porting it while they remain means two implementations. Delete them first, or port `migrate_release_flow.py` in the same step (915 more lines and 1,303 lines of tests).

## What should stay

Copier and fleet scripts are out of scope until [T5](../superpowers/plans/2026-12-16-cli-next-steps-roadmap.md#t5--decide-on-copier):

- `update_copier_fleet.py` runs Copier itself and through `ci-kit update` and `ci-kit add`; `rollout_copier_fleet.py` wraps it.
- `render_codeql_workflows.py` calls `copier.run_copy`, and `validate_modules_fixture.py` runs `copier copy`.
- `fleet_health.py` does not import Copier, but the updater is its only collector caller. Porting it needs a bridge from Python to Node.

The others, one reason each:

- **`validate.py`:** a port now would be large and simplify nothing. It is one policy file of 2,714 lines that runs on plain Python with PyYAML and no build. It also checks `pyproject.toml`, the Python locks and runs the Python suites. About 190 lines drive Copier renders. A TypeScript version needs installed packages for YAML, and several tests load its functions from the Python source. It changed in 17 of 246 commits since 1 November. **Instead:** when a command moves, move its checks into that package's tests and delete them here. Reassess after T5.
- **`validate_helpers.py`:** it is part of `validate.py`.
- **`run_test_suites.py`:** it exists for the Python suites. Delete it with the last one.
- **`verify_ci_gate.py`:** its release half is not Copier work, but it shares API and waiting code with the pilot half that the rollout imports, so porting one half makes two copies. It also gates our release with a checkout and no install.
- **`check_action_shells.py`:** 42 lines that call ShellCheck; a port only adds a YAML package.
- **`validate_python_fixture.py`:** it runs Python commands against a Python fixture.
- **The `.mjs`, `.sh` and `.yml.in` files:** none is Python code, and rewriting them removes no runtime.

## What can be deleted

### `migration_checks.py`

- It reads a `ci-kit-migrate` marker from a PR body. Nothing in the current tree writes that marker; `migrate-legacy` left with the [legacy template](https://github.com/quokkify/ci-kit/pull/505).
- [The module guide](../modules.md#what-migration_checkspy-changes) says its only use today is to roll a recorded validate migration back.
- No active public repository of the organization has a root `.copier-answers.yml`. A search found no open PR with the marker.
- Delete with it: its tests, the guide section, and the marker-reading functions in `migration_marker.py` that nothing else uses. Keep `CHECKS_AFTER` and `security_contexts`: the pilot gate uses them.

**Verdict: delete.** Git history keeps the file.

### `migrate_release_flow.py`

The migration looks finished: all 13 public consumers with the release module have `dev` as their default branch, and ci-kit [moved too](https://github.com/quokkify/ci-kit/pull/648). Release Please repositories are told to use a [v4.6.x checkout](../errors/CIK-REL-016.md).

But it is not unused. The [consumer guide](../../modules/core/template/docs/ci-kit.md.jinja) says maintainers run it before a repository adds the release module.

**If no repository is waiting:** delete it and document the steps: create `dev`, set the merge settings, run `reconcile_ruleset.py --profile` for each ruleset, make `dev` the default, retarget PRs, then check with `ci-kit release doctor`. This loses its refusal checks around an older hand-made ruleset.

The deletion also touches its tests, the consumer guide and the test that pins it, `docs/security.md`, `docs/modules.md`, `docs/fleet-health.md`, the `CIK-REL-016` page and a message in `update_copier_fleet.py`. The last file is a fleet script, so that one-line edit needs approval.

### `capture_release_fixtures.py`

It has one commit, from [#626](https://github.com/quokkify/ci-kit/pull/626). The [fixtures](../../tests/fixtures/README.md) were captured on 7 December from the Release Please history, and that flow is [gone](https://github.com/quokkify/ci-kit/pull/663). No workflow runs the script. `test_release_replay` imports it to test the script's own functions; the replay checks themselves do not call it.

**Verdict:** keep the fixtures and their replay checks. At T4, delete the script and the tests of its functions, not port them.

## Recommended order

1. Now: delete `migration_checks.py`; decide on `migrate_release_flow.py`.
2. Publish the first CLI release with its tag ruleset.
3. T4: move the renderer with the release engine; delete the fixture capture.
4. T4, after `doctor`: move the reconciler.
5. After T5: reassess the pilot gate, fleet health and `validate.py`.

## Questions for the owner

| Question                                                                                      | Recommendation                                                                                                                                     |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| Delete `migration_checks.py`, including its rollback use?                                     | Yes.                                                                                                                                               |
| Will any repository, public or private, still adopt the release module with existing history? | If none is planned, delete `migrate_release_flow.py` and allow the message edit in the updater. Otherwise keep it and port it with the reconciler. |
| Does T4 include the renderer?                                                                 | Yes. Change its size to about 3,500 lines.                                                                                                         |
| Delete the fixture capture instead of porting it?                                             | Yes, at T4.                                                                                                                                        |
| Does "everything except Copier" include the Bash script and plain `.mjs` files?               | No. The goal is to remove Python.                                                                                                                  |
