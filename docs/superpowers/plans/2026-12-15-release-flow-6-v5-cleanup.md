# Release Flow, Phase 8: v5.0.0 Removes the Release Please Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ci-kit 5.0.0 ships only the branch release flow, and every consumer's update to it is a deletion-only pull request that changes no behaviour.

**Architecture:** One pull request into ci-kit `dev` with a breaking title removes the Release Please template path, the `release_flow`/`release_mode` answers, the consumer copy of the notes renderer, ci-kit's reusable `release-please.yml`, the renderer's Release Please code, the Node harnesses, and the migration script's Release Please and rollback paths; it adds a template guard that refuses an update for a repository that still answers `release-please`, and a dry-run-first mode of `scripts/migrate_release_flow.py` that deletes the disabled legacy ruleset. A test upgrades the real fleet answer shapes from the last v4 tag to the branch head and checks the diff with the same deletion-only checker the operator runs on every fleet pull request. The operator runbook then cuts 5.0.0, checks and merges the fleet pull requests, and deletes the legacy rulesets of the twelve repositories that have one.

**Tech Stack:** Python 3.12, `unittest`, PyYAML, Copier 9.19.1 (`tests/module_test_support.py`), `ci_kit.update.run_update`, GitHub Actions reusable workflows, `gh` CLI, GitHub REST API `2022-11-28`.

**Spec:** `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md` (5.1 "The module no longer renders…", 5.7, 5.8 Phasing and Rollback, 5.10, section 6 rows "Engine runs from the pinned toolkit checkout" and "Additive 4.5.0 … v5.0.0 is deletion-only"). Roadmap: `docs/superpowers/plans/2026-12-07-release-flow-4-rollout-roadmap.md`, "Rules for every phase" and "Phase 8".

**Entry gate:** phase 7 exit gate recorded; at least one further routine release in ci-kit and in one publisher after it; every public repository with `.copier-answers.release.yml` answers `release_flow: branch` at the same last v4 tag (runbook step 0). On 2026-12-15 every one of the twelve consumers answers `release_flow: branch` at `v4.6.1`: the eleven older consumers took the 4.6.1 template update that day (one repository's pull request was still waiting on a flaky test; step 0 confirms it), and `allure-plugin-gh-pages` moved from Release Please to the branch flow at `v4.6.1` (its flow pull request #8).

## Global Constraints

- "v5.0.0: only after all 12 run `release_flow: branch`. Removes `release-please.yml`, the Release Please templates, `release_mode`/`release_flow`, the shipped enrichment script, the Release Please code paths of the renderer and `tests/release_please_17_*.cjs`. Its fleet update is a deletion-only PR per consumer; no behaviour changes on the breaking release." (5.8)
- "from v5 it also stops shipping `.github/scripts/enrich_release_notes.py`" (5.1); "`copier-update.yml.jinja` (drop the enrichment-helper refresh from `FETCH_HEAD` in v5)" (5.7).
- Roadmap: delete the disabled legacy rulesets in all 12 repositories; "From this phase on, rollback to Release Please is no longer available."
- Roadmap rules: settings and rulesets change only through `scripts/migrate_release_flow.py` and `scripts/reconcile_ruleset.py`, dry run first, output read before the real run; a refusal is never worked around; a failed gate stops the rollout.
- Deletion-only, as this plan checks it: a consumer's update diff may contain only (a) deletion of `.github/scripts/enrich_release_notes.py`; (b) in `.copier-answers.*.yml`, changed `_commit` and `toolkit_version` lines and the removed `release_flow:` line; (c) lines that differ only by the last v4 tag becoming `v5.0.0`, including a ci-kit digest pin in a project-owned workflow (`quokkify/ci-kit/<.github/workflows|actions>/…@<sha> # v4.6.1` becoming `@<commit of v5.0.0> # v5.0.0`, which the fleet's `bump_project_owned_toolkit_refs` writes; the comment tag and the SHA change together, and with `--to-sha` the new SHA must be the commit of `v5.0.0`); (d) removed lines, and no added lines, in `.github/workflows/copier-update.yml` and `docs/ci-kit.md`. Every other rendered file stays byte-identical.
- `FLEET_BASE = "v4.6.1"`: the last v4 tag, which every consumer's answers name at the entry gate. 4.6.1 shipped on 2026-12-15, after this plan was drafted against 4.6.0. If a later v4 tag ships before the cut, every `v4.6.1` in this plan becomes that tag.
- An absent `release_flow` answer means the branch flow. A present `release_flow` other than `branch`, or a `release_mode` answer without `release_flow`, is the Release Please flow and is refused with `CIK-REL-016`. No code path for Release Please remains.
- The engine's Release Please semantics stay: `commits.py` (generated-subject recognition, override parsing), `version.py`, `files.py` (`x-release-please-*` markers), `config.py`, the schema `release.v1.json`. They are the branch flow's semantics, not the Release Please flow (design section 6).
- Public repository: no machine paths, personal names, tokens or internal URLs. The commit override block of a pull request body is never written into a PR body of this phase.
- Branch `refactor/remove-release-please` from `dev`. Each commit passes `python scripts/validate.py --static --skip-suites`; tests run as `python -m unittest tests.<module>` in a Python 3.12 virtualenv after `python -m pip install -e .`. Before the PR: `python scripts/validate.py`, `git diff --check`. Conventional Commits. No skipped, focused or assertion-free tests; no TODO placeholders.

## Review Focus

1. **A file other than the helper changes in a consumer.** Task 3: `test_fleet_shapes_upgrade_deletion_only` upgrades the twelve real answer shapes from `v4.6.1` to the branch head through `ci_kit.update.run_update` and runs `deletion_only_violations` on the diff; `test_other_modules_upgrade_deletion_only` does the same for every module.
2. **A repository that still answers `release-please` is switched to the branch flow without a word**, because Copier keeps rendering with an answer whose question is gone. Task 3: `test_release_please_answers_are_refused` and `test_pre_flow_answers_are_refused` expect `CIK-REL-016` and an untouched tree; Task 2: `test_release_please_answers_refused_before_any_change`.
3. **Tooling reads the missing answer as `release-please`.** Task 6: `test_release_answers_without_release_flow_read_the_declaration`, `test_v5_consumer_is_healthy`, `test_answers_without_the_flow_key_mean_branch`; Task 2: `test_flow_pr_done_without_release_flow_answer`. Each is paired with a test for a consumer that still says `release_flow: branch`.
4. **The ruleset deletion removes the wrong ruleset, an active one, or one while the flow is incomplete.** Task 7: `test_delete_refuses_an_active_legacy_ruleset`, `test_delete_refuses_without_four_active_flow_rulesets`, `test_delete_refuses_when_default_branch_is_not_dev`, `test_delete_never_touches_a_flow_ruleset`, `test_delete_reads_the_ruleset_back_as_gone`.
5. **The renderer cleanup changes branch-flow notes.** Task 5 keeps `tests/test_release_render.py`, `tests/test_release_replay.py` and the `tests/fixtures/release-notes-replay/` goldens byte-unchanged and green; `test_cli_accepts_only_render_release` pins the CLI.

---

## File structure

| Path | Change | Responsibility |
|---|---|---|
| `copier.yml` | modify | drop `release_flow`, `release_mode`, the `.github/release-please` `_exclude` and `_skip_if_exists` entries; `when: "{{ module == 'release' }}"`; add the `CIK-REL-016` guard to `_exclude` |
| `modules/release/template/.github/release-please/` | delete | Release Please config and manifest templates |
| `modules/release/template/.github/scripts/enrich_release_notes.py.jinja` | delete | consumer copy of the renderer |
| `modules/release/template/.github/workflows/release.yml.jinja` | modify | the branch caller only |
| `modules/release/template/.ci/modules/release.yml.jinja` | modify | the branch declaration only |
| `modules/core/template/.github/workflows/copier-update.yml.jinja` | modify | helper refresh removed |
| `modules/core/template/docs/ci-kit.md.jinja` | modify | the "This chapter applies when…" paragraph removed |
| `tools/ci_kit/codes.py`, `docs/errors/CIK-REL-016.md` | modify, create | the refusal code and its runbook |
| `tools/ci_kit/drift.py` | modify | `STARTER_PATHS` without the two Release Please files |
| `.github/workflows/release-please.yml` | delete | ci-kit's reusable Release Please workflow |
| `examples/release-single.yml`, `examples/release-components.yml`, `examples/release-please-components-config.json` | delete | Release Please examples |
| `scripts/enrich_release_notes.py` | modify | only the `--render-release` path and what it reaches |
| `scripts/validate.py` | modify | Release Please workflow contract and invalid answer cases removed |
| `scripts/migrate_release_flow.py` | modify | Release Please forward steps, derivation and rollback removed; `--rollback` refused; `--delete-legacy-ruleset` added |
| `tools/ci_kit/release/doctor.py` | modify | `release answers` reads an absent answer as the declaration |
| `scripts/fleet_health.py` | modify | absent answer means `branch`; other values give `release-flow-unsupported` |
| `scripts/run_test_suites.py` | modify | suite weights |
| `tests/deletion_only.py` | create | the deletion-only checker, importable and runnable on a diff from stdin (Task 1) |
| `tests/test_deletion_only.py`, `tests/test_v5_upgrade.py`, `tests/test_v5_cleanup.py` | create | checker tests (Task 1); upgrade proof (Task 3); no reference to removed paths (Task 2, extended by Tasks 3, 4, 5, 8) |
| `tests/fixtures/fleet-release-answers.json` | create | the twelve consumers' release answers at `FLEET_BASE` |
| `tests/fixtures/release-parity/release-please-17.6.0.json` | create | frozen output of the Node versioning harness |
| `tests/release_please_17_contract.cjs`, `…_notes.cjs`, `…_versioning.cjs` | delete | Node harnesses against npm `release-please` |
| `tests/fixtures/release-module/release-please-release.yml`, `tests/fixtures/release-notes/` | delete | goldens of the removed paths |
| `tests/module_test_support.py` | modify | `upgrade_template_repo(base)` |
| `tests/test_modules_render.py`, `test_copier_update_workflow.py`, `test_enrich_release_notes.py`, `test_release_notes_config.py`, `test_privileged_workflow_hardening.py`, `test_own_release.py`, `test_release_parity.py`, `test_migrate_release_flow.py`, `test_release_doctor.py`, `test_fleet_health.py`, `test_update_copier_fleet.py`, `tests/scenarios/modules/core-release-branch.yml`, `tests/fixtures/README.md` | modify | tests of removed paths deleted, survivors ported |
| `README.md`, `docs/architecture.md`, `docs/usage.md`, `docs/versioning.md`, `docs/modules.md`, `docs/security.md`, `docs/fleet-health.md`, `docs/human-guide.md`, `docs/assets/project-toolkit-architecture.svg` | modify | describe one flow |
| `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md` | modify | amendment rows |

---

### Task 1: The deletion-only checker

**Files:**
- Create: `tests/deletion_only.py`, `tests/test_deletion_only.py`

**Interfaces:**
- Produces `tests/deletion_only.py`:
  - `ALLOWED_DELETED_FILES = frozenset({".github/scripts/enrich_release_notes.py"})`
  - `REMOVAL_ONLY_FILES = frozenset({".github/workflows/copier-update.yml", "docs/ci-kit.md"})`
  - `deletion_only_violations(diff: str, *, from_ref: str, to_ref: str) -> list[str]` over a unified `git diff` text. Per file: a deleted file is allowed only when in `ALLOWED_DELETED_FILES`; an added, copied or renamed file is a violation. In a modified file each `+`/`-` line is normalised by replacing `from_ref` and `to_ref` with one placeholder, and removed and added lines with equal normalised text cancel as a multiset. In `.copier-answers.*.yml`, lines starting `_commit:` or `toolkit_version:` are ignored on both sides and a leftover removed line is allowed only when it starts `release_flow:`. In `REMOVAL_ONLY_FILES` leftover removed lines are allowed. *Amended after review:* the diff is split on `\n` only and a `\ No newline at end of file` marker stays with its line; each hunk is compared in order (its new side must equal its old side, and in `REMOVAL_ONLY_FILES` be an in-order subsequence of it); the refs are replaced only as whole tags; the only removable answers line is `release_flow: branch`; empty or non-diff input is a violation. *Amended after the final review:* a ci-kit digest pin (the fleet's `TOOLKIT_REFERENCE_PREFIX` grammar, mirrored and guarded by a test) normalises its SHA together with its comment tag only when a removed line names `from_ref` and an added line names `to_ref`; `to_sha` (CLI `--to-sha`) requires every such new pin to name that commit. Every other leftover line is a violation, `"<path>: added <line>"` or `"<path>: removed <line>"`, in diff order.
  - Tests import it the way they import `module_test_support` (the `tests` directory is on `sys.path`; it is not a package).
  - `__main__`: `python tests/deletion_only.py --from v4.6.1 --to v5.0.0 < diff` prints one violation per line and exits 1 when there is any; otherwise prints nothing and exits 0.

- [ ] **Step 1: Write the failing tests** in `tests/test_deletion_only.py` (class `DeletionOnlyTests`; produce each diff with `git diff` in a temporary repository, not by hand):
  - `test_pin_changes_cancel`: `uses: quokkify/ci-kit/.github/workflows/release-tag.yml@v4.6.1` → `…@v5.0.0` gives `[]`.
  - `test_answers_bookkeeping_is_allowed`: `_commit: v4.6.1` → `_commit: v4.6.1-3-gabc1234`, `toolkit_version: v4.6.1` → `v5.0.0`, and `release_flow: branch` removed give `[]`.
  - `test_other_removed_answer_is_a_violation`: removing `release_bump_minor_pre_major: true` gives `[".copier-answers.release.yml: removed release_bump_minor_pre_major: true"]`.
  - `test_helper_deletion_is_allowed_and_another_deletion_is_not`: deleting `.github/scripts/enrich_release_notes.py` gives `[]`; deleting `.ci/modules/release.yml` gives one violation naming it.
  - `test_added_file_is_a_violation`: a new `.github/scripts/enrich_release_notes.py.rej` gives one violation naming it.
  - `test_removal_only_files`: a removed line in `docs/ci-kit.md` gives `[]`; an added line there gives `["docs/ci-kit.md: added <line>"]`; a removed line in `.github/workflows/release.yml` gives one violation.
  - `test_cli_exit_codes`: `tests/deletion_only.py --from v4.6.1 --to v5.0.0` with a clean diff on stdin exits 0 and prints nothing; with a violating diff exits 1 and prints the violation.
- [ ] **Step 2: Run** `python -m unittest tests.test_deletion_only -v`. Expected: every test fails with `ModuleNotFoundError` (or the script is missing).
- [ ] **Step 3: Implement** `tests/deletion_only.py`. Standard library only, so the operator runs it without the test environment.
- [ ] **Step 4: Run** the same command. Expected: pass.
- [ ] **Step 5: Commit** `test(release): add the deletion-only checker for template updates`

### Task 2: The migration drops its Release Please and rollback paths

**Files:**
- Modify: `scripts/migrate_release_flow.py`; `tests/test_migrate_release_flow.py`; `tools/ci_kit/codes.py`
- Create: `docs/errors/CIK-REL-016.md`; `tests/test_v5_cleanup.py`

**Interfaces:**
- `CODES["CIK-REL-016"] = "Release Please flow is not supported"`. `docs/errors/CIK-REL-016.md`: `## Cause` (the release answers say `release_flow: release-please`, or carry `release_mode` without `release_flow`; 5.0.0 has no Release Please flow; the template update, `ci-kit add`, the migration and `doctor` stop), `## Fix` (stay on v4.6.x, migrate with `scripts/migrate_release_flow.py` from a v4.6.x checkout, merge the flow pull request that answers `release_flow: branch`, then update to 5.0.0), `## Example` (the error line).
- Produces `tests/test_v5_cleanup.py`: `FORBIDDEN: dict[str, str]` (text → reason), `EXEMPT = ("docs/superpowers/", "CHANGELOG.md", "tests/fixtures/release-history/", "tests/fixtures/release-notes-replay/", "tests/fixtures/release-version-files/", "tests/test_v5_cleanup.py")`, and `test_no_reference_to_removed_release_please_paths`, which reads `git ls-files` and fails listing `path:line` for every forbidden text outside `EXEMPT`. Tasks 3, 4, 5 and 8 add entries.
- Deleted from `scripts/migrate_release_flow.py`: the step `release-please` with `_release_please`, `_RELEASE_PLEASE_HEAD`, `_is_release_please_head`, `_release_please_refs`; `--close-release-please` and `Options.close_release_please`; `derive_release_answers` with the helpers nothing else uses (`_version_file_path`, `_release_types`, `_DEFAULT_RELEASE_TYPES`, `_VERSION_TXT`, `_STRUCTURED_SUFFIXES`, `_RELEASE_TYPE`), `_derive_from` and `Report.derived_answers`; the `release-please--` head exception in `_retarget`; the rollback: `rollback()`, `_rollback_settings_file`, `_rollback_legacy`, `_rollback_default_branch`, `_main_kept_protected`, `_rollback_flow_rulesets`, `_rollback_retarget`, `_merge_dev_detail`, `_merge_dev`, `_rollback_settings`, `_manual`, `_MERGE_DEV_TITLE`, `_ROLLBACK_PROFILES`, `_MANUAL_ROLLBACK`, `--settings-from`, `Options.settings_from`, `Options.rollback`, and `_FORWARD_ONLY`/`_flag_error` in their rollback form. `_read_settings_file` stays for the `--report` carry-over; its `flag` default becomes `"--report"` and its docstring loses the rollback text.
- `--rollback` stays only to refuse: `command.error("--rollback was removed in ci-kit 5.0.0: the Release Please flow no longer exists; fix a release forward with a hotfix (docs/ci-kit.md, Releasing)")`.
- `_release_module_installed(run, ref)` also refuses, in the read-only phase before any change, answers that say `release_flow` other than `branch` or carry `release_mode` without `release_flow`: `Refusal("release_flow: <value> is not supported since ci-kit 5.0.0 (CIK-REL-016); migrate with ci-kit v4.6.x")`, `<value>` being `release-please` when only `release_mode` is present.
- `_flow_pr`: no answers → unchanged (the declaration branch). Answers without `release_flow` or with `branch`: `.github/release-please/` present → `pending`, `` `git rm -r .github/release-please/` ``; absent → `done`, `<ref> runs the branch flow`.
- Module docstring: drop "settle the open Release Please PR", "derive the Copier answers of the flow PR from the Release Please config" and the `--rollback` sentence.

- [ ] **Step 1: Write the failing tests.** `FakeGitHub`'s default becomes `flow="branch"`; `flow=None` gives answers without `release_flow`.
  - `test_step_order_without_release_please`: the step names of a forward dry run are `["branch-filters", "ruleset-main", "dev-branch", "ruleset-dev", "settings", "default-branch", "ruleset-release", "ruleset-tags", "legacy-ruleset", "retarget", "flow-pr", "next"]`.
  - `test_flow_pr_done_without_release_flow_answer` and `test_flow_pr_done_with_release_flow_branch`: `flow-pr` is `done`.
  - `test_flow_pr_pending_while_release_please_dir_present`: `pending`, detail contains `git rm -r .github/release-please/`.
  - `test_release_please_answers_refused_before_any_change`: subtests `release_flow: release-please` and `release_mode: single` without `release_flow`: the last step is `ruleset-main` `refused` with `CIK-REL-016`, and the fake recorded no `PUT`, `POST`, `PATCH` or `DELETE`.
  - `test_rollback_is_refused_with_the_reason`: `main(["--repo", "o/r", "--rollback"])` raises `SystemExit(2)` and stderr contains `removed in ci-kit 5.0.0`; `--close-release-please` and `--settings-from x` each raise `SystemExit(2)`.
  - `tests/test_v5_cleanup.py` with `FORBIDDEN = {"derive_release_answers": "migration derivation removed in 5.0.0", "close_release_please": "flag removed in 5.0.0", "settings_from": "rollback removed in 5.0.0", "_merge_dev": "rollback removed in 5.0.0"}`.
- [ ] **Step 2: Run** `python -m unittest tests.test_migrate_release_flow tests.test_v5_cleanup tests.test_ci_kit_codes -v`. Expected: the new tests fail (the `release-please` step is present, no answers refusal, `--rollback` runs, the cleanup test lists the migration script and its tests).
- [ ] **Step 3: Delete the tests of removed paths:** `DeriveReleaseAnswersTest`, the `TEMPLATE_CONFIG` constant (it reads the template that Task 3 deletes), `RollbackTest`, the `rollback` helper, `main_is_protected` and `repo_patches` if no survivor uses them, and every test that asserts on the `release-please` step, `--close-release-please` or `derived_answers`. `ReadbackLagTest` and `SquashSettingsTest` keep their forward cases.
- [ ] **Step 4: Implement** the deletions and the behaviours above; add the code and its runbook.
- [ ] **Step 5: Run** `python -m unittest tests.test_migrate_release_flow tests.test_release_doctor tests.test_v5_cleanup tests.test_ci_kit_codes -v` and `python scripts/validate.py --static --skip-suites`. Expected: pass.
- [ ] **Step 6: Commit** `refactor(release)!: drop the Release Please and rollback paths of the migration`

### Task 3: The template ships one flow, proven on the real fleet shapes

**Files:**
- Modify: `copier.yml`; `modules/release/template/.github/workflows/release.yml.jinja`; `modules/release/template/.ci/modules/release.yml.jinja`; `modules/core/template/.github/workflows/copier-update.yml.jinja`; `modules/core/template/docs/ci-kit.md.jinja`; `tools/ci_kit/drift.py`; `scripts/validate.py` (invalid answer cases); `tests/scenarios/modules/core-release-branch.yml` (drop `release_flow`); `tests/module_test_support.py` (add `upgrade_template_repo`); `scripts/run_test_suites.py` (`SUITE_WEIGHTS["test_v5_upgrade.py"]`, from a measured run)
- Delete: `modules/release/template/.github/release-please/`; `modules/release/template/.github/scripts/enrich_release_notes.py.jinja`; `tests/fixtures/release-module/release-please-release.yml`
- Create: `tests/test_v5_upgrade.py`; `tests/fixtures/fleet-release-answers.json`
- Modify tests: `tests/test_modules_render.py`, `tests/test_copier_update_workflow.py`, `tests/test_enrich_release_notes.py` (`WorkflowAndCopyTests`), `tests/test_release_notes_config.py`, `tests/test_own_release.py`, `tests/test_v5_cleanup.py`

**Interfaces:**
- `copier.yml` `_exclude` gains, after the legacy-answers entry:
  `{% if module == 'release' and ((release_flow is defined and release_flow != 'branch') or (release_flow is not defined and release_mode is defined)) %}{{ _copier_conf['__release_please_refused__'] | mandatory('CIK-REL-016: the Release Please flow is not supported since ci-kit 5.0.0; move to release_flow: branch with ci-kit v4.6.x first, see docs/errors/CIK-REL-016.md') }}{% endif %}`. Copier gives the template a removed question's last answer, so this is where `copier update` sees it (checked with a trial of this guard on 2026-12-15).
- `tests/module_test_support.py`: `upgrade_template_repo(base: str) -> Path` — a temporary git repository whose first commit is `git archive <base>` of this checkout, tagged `<base>`, and whose second commit is the current tree as `make_template_repo` copies it, tagged `v5.0.0`. A missing `<base>` tag raises `AssertionError("tag <base> is missing: fetch tags")` (CI checks out with `fetch-depth: 0`).
- `tests/fixtures/fleet-release-answers.json`: `{"<repository>": {every answer of its .copier-answers.release.yml except _commit, _src_path, module and toolkit_version}}` for the twelve consumers, read at `FLEET_BASE` with `gh api "repos/quokkify/<repository>/contents/.copier-answers.release.yml?ref=dev" --jq .content | base64 -d`.
- `tests/test_v5_upgrade.py`, class `UpgradeFromLastV4Tests`, `FLEET_BASE = "v4.6.1"`, one `upgrade_template_repo(FLEET_BASE)` per class. Helpers: `consumer(modules: dict[str, dict]) -> Path` runs `copier copy --trust --defaults --vcs-ref FLEET_BASE -a .copier-answers.<m>.yml -d module=<m> -d toolkit_version=FLEET_BASE` plus the module's data, for each module in `ci_kit.update.update_order`, then commits once; `upgrade(repo) -> tuple[list[ModuleUpdate], list[Finding], str]` runs `ci_kit.update.run_update(repo, "v5.0.0", src_override=<template path>)` and returns the updates, the findings and `git diff <first commit>..HEAD`.

- [ ] **Step 1: Write the failing tests.**
  - `test_fleet_shapes_upgrade_deletion_only`: per fixture entry (subTest per repository), a consumer with `core` (`project_name: fixture`) and `release` (the entry): `findings == []`; `deletion_only_violations(diff, from_ref="v4.6.1", to_ref="v5.0.0") == []`; `.github/scripts/enrich_release_notes.py` is gone; the answers file has no `release_flow` key.
  - `test_other_modules_upgrade_deletion_only`: per scenario in `tests/scenarios/modules/*.yml`, a consumer with every module of the scenario (a `release` entry gets `release_flow: branch` for the `FLEET_BASE` copy), plus one consumer with `core` and `labels` at their defaults (no scenario has `labels`): `findings == []`, no violations; the updated modules together cover every name in `ci_kit.modules.MODULES` (assert on the set).
  - `test_modified_helper_stops_the_update`: the `skills` entry, then `# local\n` appended to the helper and committed: one finding, code `CIK-UPDATE-001`, message contains `.github/scripts/enrich_release_notes.py.rej`.
  - `test_release_please_answers_are_refused`: a release consumer copied at `FLEET_BASE` with `release_flow: release-please`: `findings[0].code == "CIK-UPDATE-001"`, its message contains `CIK-REL-016`, `git status --porcelain` is empty and HEAD is unchanged.
  - `test_pre_flow_answers_are_refused`: the same consumer with its `release_flow` line removed from the answers and committed (the shape of a repository last updated before 4.5, which still has `release_mode`): same expectations.
  - `tests/test_modules_render.py`: replace `test_release_please_flow_renders_todays_workflow`, `test_existing_answers_without_release_flow_do_not_drift` and the `RELEASE_GOLDEN` reader with `test_release_answers_have_no_flow_question` (rendering `{"module": "release"}` gives answers without `release_flow` and `release_mode`), `test_default_release_render_is_the_branch_flow` (the files are exactly `.ci/modules/release.yml`, `.github/workflows/release.yml`, `.copier-answers.release.yml`, and the declaration says `flow: branch`) and `test_release_please_answers_refuse_to_render` (`copier copy` with `-d release_flow=release-please` fails, stderr contains `CIK-REL-016`). The `test_branch_flow_*` tests drop `release_flow` from their data and keep their assertions.
  - `tests/test_copier_update_workflow.py`: delete `test_release_module_requires_helper`, `test_generated_workflow_checks_helper_drift_even_for_same_ref`, `test_same_ref_stale_helper_fails_before_noop_but_healthy_helper_is_noop`; add `test_generated_workflow_has_no_helper_refresh` (the rendered `copier-update.yml` contains neither `enrich_release_notes` nor `FETCH_HEAD`) and `test_release_module_updates_without_a_helper` (the existing harness with the release module installed and no helper reaches the commit step).
  - `tests/test_own_release.py`: delete `test_declaration_keeps_todays_release_please_behaviour`; `test_declaration_is_the_default_branch_render` renders without `release_flow`.
  - `FORBIDDEN` gains `".github/scripts/enrich_release_notes.py": "consumer helper removed in 5.0.0"` and `"enrichment-script": "Release Please input"`; `EXEMPT` gains `tests/deletion_only.py`, `tests/test_deletion_only.py`, `tests/test_v5_upgrade.py`.
- [ ] **Step 2: Run** `python -m unittest tests.test_v5_upgrade tests.test_v5_cleanup tests.test_modules_render tests.test_copier_update_workflow tests.test_own_release -v`. Expected failures: the helper survives the update and `release_flow` stays answered; the modified helper merges without a `.rej`; the Release Please consumer updates with no finding; the answers still hold `release_flow`; the helper refresh is still rendered; the cleanup test lists the template and tests.
- [ ] **Step 3: Change the template.** `release.yml.jinja`: delete the first line `{% if release_flow == 'branch' -%}` and everything from `{% else -%}` through the final `{% endif -%}`. Declaration template: delete the `{%- if release_flow == 'branch' %}` line and its closing `{%- endif %}`; the file ends in one newline. Rendered `release.yml` and declaration must stay byte-identical for a branch-flow answer set (the upgrade tests prove it). `copier-update.yml.jinja`: delete from the comment `# Copier deliberately preserves files with local edits` through the `fi` before `# Stage before checking for changes`. `docs/ci-kit.md.jinja`: delete the paragraph that starts `This chapter applies when the` and its following blank line, nothing else. `copier.yml`: delete both questions, the `.github/release-please` `_exclude` line and its comment, the two `_skip_if_exists` entries and the sentence "The release module renders the release-please starter files."; the four `when`s become `"{{ module == 'release' }}"` (`release_publish_permissions`: `"{{ module == 'release' and release_publish_workflow }}"`); add the guard. Delete the template paths and the golden. `drift.py`: drop the two Release Please paths from `STARTER_PATHS`.
- [ ] **Step 4: Remove the other readers of deleted files.** `tests/test_release_notes_config.py`: delete every test that reads `TEMPLATE_CONFIG_PATH` or `.github/workflows/release-please.yml`, including `test_release_please_17_stages_chore_dependencies_for_enrichment`, and the constant; keep `test_renovate_produces_deps_dependency_type`. `tests/test_enrich_release_notes.py`: delete `WorkflowAndCopyTests`. `scripts/validate.py`: delete the invalid cases `release_mode components` and `release_flow trunk`, add `("release", "release_flow release-please", {"release_flow": "release-please"})`, and drop `release_flow` from the `release_types empty` case.
- [ ] **Step 5: Run** `python -m unittest tests.test_v5_upgrade tests.test_v5_cleanup tests.test_modules_render tests.test_copier_update_workflow tests.test_own_release tests.test_release_notes_config tests.test_ci_kit_drift tests.test_ci_kit_update -v` and `python scripts/validate.py --static --skip-suites`. Expected: pass.
- [ ] **Step 6: Commit** `refactor(release)!: render only the branch release flow`

### Task 4: ci-kit's own Release Please artefacts

**Files:**
- Delete: `.github/workflows/release-please.yml`; `examples/release-single.yml`, `examples/release-components.yml`, `examples/release-please-components-config.json`; `tests/release_please_17_contract.cjs`, `tests/release_please_17_notes.cjs`, `tests/release_please_17_versioning.cjs`
- Create: `tests/fixtures/release-parity/release-please-17.6.0.json`
- Modify: `scripts/validate.py` (the block from `release = yaml.safe_load((ROOT / ".github/workflows/release-please.yml")…` through its `persist-credentials` check); `tests/test_privileged_workflow_hardening.py` (`ReleasePleaseLeastPrivilegeTests`, `RELEASE_PLEASE_WORKFLOW`); `tests/test_release_parity.py`; `scripts/run_test_suites.py` (drop the `test_release_parity.py` weight); `README.md` (the "Release Please" workflow row and the `release-please/` tree line); `docs/usage.md` (the two example links point to `examples/release-branch.yml`); `tests/test_v5_cleanup.py`

**Interfaces:**
- `tests/fixtures/release-parity/release-please-17.6.0.json`: `[{"id": <case id>, "version": <string or null>}]`, exactly the rows the versioning harness prints today for `parity_cases()`, sorted by `id`.
- `tests/test_release_parity.py` keeps `parity_cases()` and `ours(case)` and no longer runs Node or npm.

- [ ] **Step 1: Freeze the parity oracle before deleting it.** Before this task's edits, run the harness once (Node, npm and network needed once): `npm install --prefix <scratch> --no-package-lock --ignore-scripts release-please@17.6.0`; write `parity_cases()` to `<scratch>/cases.json`; `node tests/release_please_17_versioning.cjs <scratch>/node_modules/release-please <scratch>/cases.json`; save its rows sorted by `id` as the fixture. Check: 1112 rows, and `python -m unittest tests.test_release_parity` still passes on the same tree.
- [ ] **Step 2: Write the failing tests.** In `tests/test_release_parity.py` replace the live test with `test_version_py_matches_frozen_release_please_17_6_0`: the fixture's ids equal the ids of `parity_cases()`, and `[(id, expected, ours(case)) for … if expected != ours(case)][:20] == []`. Keep `test_generator_size` (1112). `FORBIDDEN` gains `"release-please.yml": "reusable workflow removed in 5.0.0"`, `"release_please_17_": "Node harnesses removed in 5.0.0"`, `"release-single.yml": "example removed"`, `"release-components.yml": "example removed"`, `"release-please-components-config": "example removed"`.
- [ ] **Step 3: Run** `python -m unittest tests.test_release_parity tests.test_v5_cleanup -v`. Expected: the parity test passes against the frozen file; the cleanup test fails listing the workflow, the examples, `scripts/validate.py`, `README.md`, `docs/usage.md`, the hardening test and the harnesses.
- [ ] **Step 4: Delete** the files and the readers listed under Files.
- [ ] **Step 5: Run** `python -m unittest tests.test_release_parity tests.test_v5_cleanup tests.test_privileged_workflow_hardening tests.test_validate_helpers -v` and `python scripts/validate.py --static --skip-suites`. Expected: pass.
- [ ] **Step 6: Commit** `refactor(release)!: remove ci-kit's reusable Release Please workflow and Node harnesses`

### Task 5: The renderer keeps only the branch-flow path

**Files:**
- Modify: `scripts/enrich_release_notes.py`; `tests/test_enrich_release_notes.py`; `tests/fixtures/README.md`; `tests/test_v5_cleanup.py`; `scripts/capture_release_fixtures.py` only if it calls a deleted name
- Delete: `tests/fixtures/release-notes/`

**Interfaces:**
- Kept: every module-level name reachable from `_render_release_command`, `render_release`, `write_release_section`, `top_section`, `top_section_info`, `extract_rich_sections`, `renovate_rows`, `_cell_text`, `_source_prs`, `load_release_commits`, `EnrichmentError`, and `cli`/`main` reduced to `--render-release`. `tools/ci_kit/release/prepare.py` and `scripts/capture_release_fixtures.py` use only these.
- Deleted (a reachability pass on 2026-12-15 found exactly these unreachable from the kept names): `BLOCK_START`, `BLOCK_END`, `LEGACY_MARKER_PATTERN`, `LEGACY_RICH_HEADINGS`, `SAFE_PATH_PATTERN`, `RELEASE_COMMIT`, `PENDING_LABEL`, `RELEASE_BRANCH_PREFIX`, `DEFAULT_SECTION_TYPES`, `_section_types`, `_section_key`, `ReleasePleaseNotes`, `_strip_legacy`, `parse_release_please_notes`, `build_entries`, `rendered_notes_of`, `write_top_section`, `render_changelog`, `_heading_line`, `replace_body_notes`, `component_blocks`, `release_body_components`, `replace_component_notes`, `_safe_relative_path`, `_load_json_object`, `ReleaseTarget`, `discover_targets`, `discover_release_targets`, `discover_changelog_paths`, `source_pr_numbers`, `_run_git`, `hidden_commits`, `_validated_pull_request`, `_pending_release_pr`, `_write_outputs`, `prepare_release_enrichment`, `sync_component_releases`. A listed name the implementer finds still reachable stays; a further unreachable name goes.
- CLI arguments: `--render-release`, `--repository`, `--version`, `--previous-tag`, `--date`, `--commits`, `--changelog`, `--notes-out`, `--source-sha`. Without `--render-release` the parser errors (exit 2). Module docstring: "Render compact, deterministic release notes from the release engine's commits and merged PRs."
- Test helpers in `tests/test_enrich_release_notes.py`: `row(pr: int | None, subject: str, *, type: str | None = None, scope: str | None = None, breaking: bool = False, notes: tuple[str, ...] = ()) -> dict` in the engine's commit shape (`sha`, `subject`, `type`, `scope`, `breaking`, `breaking_notes`, `pr`), and `render(rows: list[dict], sources: dict[int, dict]) -> str` = `notes.render_release(repository=REPO, version="1.2.0", previous_tag="v1.1.0", date="2026-12-15", commits=rows, sources=sources, source_sha="a" * 40)[1]`.

- [ ] **Step 1: Write the failing tests.**
  - `test_module_has_no_release_please_path`: for each deleted name, `assertFalse(hasattr(notes, name), name)`.
  - `test_cli_accepts_only_render_release`: `subprocess.run([sys.executable, "scripts/enrich_release_notes.py", "--prepare", "--repository", "o/r"])`, the same with `--sync-releases`, and with `--changelog CHANGELOG.md --pull-requests p.json --repository o/r`, each exit 2.
  - `FORBIDDEN` gains `"prepare_release_enrichment": "renderer mode removed"`, `"sync_component_releases": "renderer mode removed"`, `"parse_release_please_notes": "renderer path removed"`.
- [ ] **Step 2: Run** `python -m unittest tests.test_enrich_release_notes tests.test_v5_cleanup -v`. Expected: the new tests fail (names present; `--prepare` accepted).
- [ ] **Step 3: Port and delete tests.** `SectionTests` and `RenovateTests` stay as they are. In `RenderTests` and `RegressionTests` every test whose assertion is about the rendered notes (escaping, HTML, glance line, internal list, breaking box, migration text, dependency lines, fixed point) builds its input with `row`/`render` and keeps its asserted text; a test whose input exists only in a Release Please changelog (`rp_line`, compare links, v1 rich blocks, hidden-commit anchoring, `test_regression_migration_survives_on_every_golden_sample`) is deleted. `GoldenTests`, `BodyTests`, `DiscoveryTests`, `HiddenCommitTests`, `PrepareTests` and `ComponentReleaseSyncTests` are deleted, with `tests/fixtures/release-notes/` (its other reader went in Task 3); `tests/fixtures/README.md` drops that paragraph.
- [ ] **Step 4: Delete** the names and CLI branches listed above.
- [ ] **Step 5: Run** `python -m unittest tests.test_enrich_release_notes tests.test_release_render tests.test_release_replay tests.test_release_prepare tests.test_release_flow_cut_refresh tests.test_release_flow_chain tests.test_pr_contract tests.test_v5_cleanup -v` and `python scripts/validate.py --static --skip-suites`. Expected: pass, and `git diff --stat HEAD -- tests/test_release_render.py tests/test_release_replay.py tests/fixtures/release-notes-replay` is empty.
- [ ] **Step 6: Commit** `refactor(release)!: keep only the branch-flow path of the notes renderer`

### Task 6: Readers of the answer: `doctor` and fleet health

**Files:**
- Modify: `tools/ci_kit/release/doctor.py` (`_release_answers`); `scripts/fleet_health.py` (`release_flow_signals`); `tests/test_release_doctor.py`; `tests/test_fleet_health.py`; `tests/test_update_copier_fleet.py`

**Interfaces:**
- `doctor`, check `release answers` on `dev`:
  - answers with `release_flow: branch` → `ok`, `release_flow: branch` (unchanged: a consumer before its v5 pull request merged);
  - answers with another `release_flow`, or with `release_mode` and no `release_flow` → `fail`, `release_flow: <value> is not supported since ci-kit 5.0.0 (CIK-REL-016): move to the branch flow with ci-kit v4.6.x first`;
  - answers with neither key → read `.ci/modules/release.yml` on `dev`: a mapping with `flow: branch` → `ok`, `no release_flow answer; .ci/modules/release.yml says flow: branch`; absent, unreadable or another value → `fail`, `.copier-answers.release.yml has no release_flow answer and .ci/modules/release.yml on dev does not say flow: branch`;
  - answers that are not a mapping → `fail`, `.copier-answers.release.yml on dev is not a mapping`;
  - no answers: unchanged (declaration present → `ok`). The check `release-please directory` stays.
- `fleet_health.release_flow_signals`: `flow = answers.get("release_flow", "branch")`. When `flow != "branch"`, or `release_flow` is absent and `release_mode` present, the result is `{"status": "observed", "flow": <the value, or "release-please">, "signals": [{"signal": "release-flow-unsupported", "detail": "release_flow: <value> is not supported since ci-kit 5.0.0 (CIK-REL-016)"}]}` with no further read; `branch` computes the four signals as today.
- `scripts/update_copier_fleet.py` does not change: `release_flow_facts` already turns an unknown signal into a fact that carries its detail.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_release_doctor.py`: `test_release_answers_without_release_flow_read_the_declaration` (answers `_commit: v5.0.0\nmodule: release\n`, declaration `schema_version: 1\nflow: branch\n` → `ok`, detail names the declaration); `test_release_answers_without_release_flow_and_no_branch_declaration_fail` (declaration 404 → `fail`; declaration `schema_version: 1\n` → `fail`); `test_release_please_answers_are_unsupported` (subtests `release_flow: release-please\n` and `release_mode: single\n` → `fail`, detail contains `CIK-REL-016`); `test_release_answers_branch_still_ok` (today's `healthy()` → `ok`); `test_v5_consumer_is_healthy` (`healthy()` with the answers `_commit: v5.0.0\nmodule: release\n` and the declaration present → exit 0).
  - `tests/test_fleet_health.py`: replace `test_answers_without_the_flow_key_mean_release_please` with `test_answers_without_the_flow_key_mean_branch` (`_commit: v5.0.0\n`, default `dev`, comparison `identical`, no open release or back-merge pull requests → `{"status": "observed", "flow": "branch", "signals": []}`); add `test_release_please_answer_is_unsupported` (`release_flow: release-please\n` → one `release-flow-unsupported` signal and no `/compare/` call) and `test_release_mode_without_flow_is_unsupported`.
  - `tests/test_update_copier_fleet.py`: `test_unsupported_release_flow_fact` — `release_flow_facts({"release_flow": {"status": "observed", "signals": [{"signal": "release-flow-unsupported", "detail": "release_flow: release-please is not supported since ci-kit 5.0.0 (CIK-REL-016)"}]}})` returns one fact whose text contains `CIK-REL-016` (it pins existing behaviour and passes at once).
- [ ] **Step 2: Run** `python -m unittest tests.test_release_doctor tests.test_fleet_health tests.test_update_copier_fleet -v`. Expected: the doctor and fleet-health tests fail (a v5 consumer reads `fail`; `flow` reads `release-please`).
- [ ] **Step 3: Implement** both functions as specified.
- [ ] **Step 4: Run** the same command and `python scripts/validate.py --static --skip-suites`. Expected: pass.
- [ ] **Step 5: Commit** `fix(release): read a missing release_flow answer as the branch flow`

### Task 7: Delete the disabled legacy ruleset

**Files:**
- Modify: `scripts/migrate_release_flow.py`; `tests/test_migrate_release_flow.py`

**Interfaces:**
- CLI: `--delete-legacy-ruleset`; dry run unless `--apply`; accepts `--legacy-ruleset ID` and `--report`; together with `--check`, `--checks-revision`, `--keep-main`, `--baseline-tag` or `--baseline-from` it is a usage error (exit 2) naming the flag.
- `delete_legacy_ruleset(client: GitHubClient, repo: str, options: Options, *, apply: bool, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> Report`, with `Options.delete_legacy: bool = False`. Steps in order; the first refusal ends the run:
  1. `flow-rulesets` (read): for each profile of `branch_model.PROFILES` (`dev`, `main`, `release`, `tags`), `run.flow_ruleset(profile)` exists with `enforcement == "active"` → `done`, `ci-kit/flow/dev, ci-kit/flow/main, ci-kit/flow/release, ci-kit/flow/tags are active`; otherwise refuse naming each missing or inactive ruleset.
  2. `default-branch` (read): `default_branch == "dev"` → `done`; otherwise refuse `default branch is <x>, not dev`.
  3. `legacy-ruleset`: the candidates of `_legacy_candidates(run)` (repository branch rulesets outside `ci-kit/flow/` that cover `main` or `~DEFAULT_BRANCH`, or exactly `--legacy-ruleset ID`, which `_covers_main` must accept). None → `done`, `no legacy ruleset covers main`. More than one → refuse naming them and `pass --legacy-ruleset ID`. The one candidate must have `enforcement == "disabled"` (else refuse `ruleset <id> (<name>) is <enforcement>: only a disabled legacy ruleset is deleted`) and pass `_guard_legacy`, the check the forward run made before it disabled the ruleset (a failure refuses with its message). Dry run → `would-change`, `delete ruleset <id> (<name>)`. Apply → `DELETE /repos/{repo}/rulesets/{id}`, then `GET` of the same ruleset must answer 404, polled like the other readbacks up to `READBACK_WAIT_SECONDS` → `changed`; any other answer refuses `ruleset <id> (<name>) is still present after DELETE`.
- Exit status from `exit_code` as today (0 for done or a dry-run plan, 2 for a refusal). The report goes to `--report` like the other modes.

- [ ] **Step 1: Write the failing tests** in a class `DeleteLegacyRulesetTest`, starting from `converged()` (legacy ruleset disabled, four flow rulesets active, default `dev`); `FakeGitHub` gains `DELETE /rulesets/{id}`, which removes the ruleset and answers no content:
  - `test_delete_dry_run_names_the_ruleset`: `flow-rulesets` `done`, `default-branch` `done`, `legacy-ruleset` `would-change` with `delete ruleset <id> (main)`; no `DELETE`; exit code 0.
  - `test_delete_reads_the_ruleset_back_as_gone`: `apply=True` sends one `DELETE` and then a `GET` of that ruleset that answers 404; status `changed`; a second run reports `legacy-ruleset` `done`, `no legacy ruleset covers main`.
  - `test_delete_refuses_when_the_ruleset_survives`: the fake ignores the `DELETE` → `refused`, `still present after DELETE`.
  - `test_delete_refuses_an_active_legacy_ruleset`: legacy `enforcement: active` → `refused`, no `DELETE`.
  - `test_delete_refuses_without_four_active_flow_rulesets`: subtests `ci-kit/flow/tags` missing and `ci-kit/flow/main` disabled → `flow-rulesets` `refused` naming it; no later step runs.
  - `test_delete_refuses_when_default_branch_is_not_dev`: default `main` → `default-branch` `refused`.
  - `test_delete_refuses_several_candidates_and_accepts_an_id`: two disabled candidates → `refused` naming `--legacy-ruleset`; with `legacy_ruleset=<one id>` → `would-change` for that id.
  - `test_delete_never_touches_a_flow_ruleset`: `legacy_ruleset=<id of ci-kit/flow/main>` → `refused` (`does not cover main`), no `DELETE`.
  - `test_delete_refuses_a_ruleset_the_migration_would_not_have_disabled`: the disabled legacy ruleset requires 2 approvals → `refused` with `_guard_legacy`'s message.
  - `test_delete_cli_flags`: `main(["--repo", "o/r", "--delete-legacy-ruleset", "--check", "x"])` raises `SystemExit(2)`; with `GH_TOKEN` set and the client patched, `main(["--repo", "o/r", "--delete-legacy-ruleset", "--report", <tmp>])` writes a report whose step names are the three above.
- [ ] **Step 2: Run** `python -m unittest tests.test_migrate_release_flow -v`. Expected: the new tests fail (`AttributeError: … delete_legacy_ruleset`, unknown flag).
- [ ] **Step 3: Implement** the interface above.
- [ ] **Step 4: Run** `python -m unittest tests.test_migrate_release_flow -v` and `python scripts/validate.py --static --skip-suites`. Expected: pass.
- [ ] **Step 5: Commit** `feat(release): delete the disabled legacy ruleset with migrate_release_flow.py`

### Task 8: Documentation and design amendments

**Files:**
- Modify: `README.md`, `docs/architecture.md`, `docs/usage.md`, `docs/versioning.md`, `docs/modules.md`, `docs/security.md`, `docs/fleet-health.md`, `docs/human-guide.md`, `docs/assets/project-toolkit-architecture.svg`, `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md`, `tests/test_v5_cleanup.py`

**Interfaces:** none; the content is the decision, the prose is the implementer's.

- [ ] **Step 1: Failing guard.** `FORBIDDEN` gains `"--close-release-please": "flag removed in 5.0.0"`, `"--settings-from": "flag removed in 5.0.0"`, `"autorelease: pending": "Release Please label"`. Run `python -m unittest tests.test_v5_cleanup -v`. Expected: fails on `docs/security.md` and `docs/versioning.md`.
- [ ] **Step 2: Write.** `docs/modules.md`: the `release` row lists `release_bump_minor_pre_major`, `release_types`, `release_version_files`, `release_publish_workflow`, `release_publish_permissions`, and says answers that name `release-please` are refused with `CIK-REL-016`. `docs/usage.md`: `release.yml` is the branch-flow caller; the Release Please paragraph goes. `docs/versioning.md`: the paragraphs on Release Please enrichment "until v5.0.0" go. `docs/security.md`: the migration paragraph loses `--rollback`, `--settings-from` and `--close-release-please`, keeps the `--report` and refusal text, and gains one paragraph on `--delete-legacy-ruleset` (its conditions, dry run first, the readback). `docs/fleet-health.md`: a missing `release_flow` key means `branch`; the `release-flow-unsupported` signal. `docs/architecture.md`, `docs/human-guide.md` and the SVG text: "Release Please publishes immutable releases" becomes "the release flow publishes immutable releases". `README.md`: one flow.
- [ ] **Step 3: Amend the design.** Append `## Amendments after planning phase 8 (2026-12-15)`, a `| What changed | Section | Why |` table with these rows:
  - The template refuses an update for answers that say `release-please` or carry `release_mode` without `release_flow` (`CIK-REL-016`) | 5.1; 5.8 | Copier renders with a removed question's answer, so such a repository would be switched to the branch flow without a decision
  - An absent `release_flow` answer means the branch flow in `doctor`, fleet health and the migration | 5.7; 5.8 | the answer no longer exists
  - `--rollback` is refused and its code removed; `--delete-legacy-ruleset` deletes a disabled legacy ruleset while the four flow rulesets are active and `dev` is the default branch | 5.8 Rollback | the roadmap ends rollback at v5.0.0
  - The parity test compares with a frozen output of `release-please@17.6.0` | 5.9 | the Node harnesses go, the parity layer stays
  - Deletion-only means the helper deleted, answers bookkeeping, tag pins, and removed lines only in `copier-update.yml` and `docs/ci-kit.md` | 5.8 Phasing | dropping the helper refresh removes lines inside a rendered file
- [ ] **Step 4: Run** `python -m unittest tests.test_v5_cleanup -v`, `python scripts/validate.py --static --skip-suites` and `git grep -n -i "release.please\|release_mode\|release_flow" -- docs README.md CONTRIBUTING.md ':!docs/superpowers'`. Expected: pass, pass, and each remaining hit is about the engine's Release Please semantics, the `x-release-please-*` markers, `CIK-REL-016`, or the answer rule in `fleet-health.md`.
- [ ] **Step 5: Commit** `docs(release): describe ci-kit 5 with one release flow`

### Task 9: Whole-branch verification and the pull request

- [ ] **Step 1: Run** `python scripts/validate.py` and `git diff --check origin/dev...HEAD`. Expected: exit 0, no output.
- [ ] **Step 2: Inspect** `git diff origin/dev...HEAD | grep -nE '^\+.*(skipTest|@unittest\.skip|TODO)'`. Expected: no output.
- [ ] **Step 3: Open the pull request into `dev`** (runbook step 1).

---

## Operator runbook

Run from the operator checkout (a clean ci-kit clone with tags, in the project's Python 3.12 virtualenv, `python -m pip install -e . copier==9.19.1`). `R` stands for each of the twelve consumers: `q4j skills gh-pages-subdir-action archgate allure-report-action compose-health-check-action renovate-presets java-test-automation-template car-service-platform path-of-exile-starter marketdesk allure-plugin-gh-pages`; "the thirteen" adds `ci-kit`. **[settings]** marks a GitHub settings change.

0. **Entry gate (read only).**
   - The phase-7 exit gate and the extra routine releases are recorded in their pull requests.
   - `for r in $(gh repo list quokkify --visibility public --limit 200 --json name --jq '.[].name'); do a=$(gh api "repos/quokkify/$r/contents/.copier-answers.release.yml" --jq .content 2>/dev/null | base64 -d | grep -E '^(_commit|release_flow|release_mode):' | tr '\n' ' '); [ -n "$a" ] && echo "$r $a"; done` prints, for every one of the twelve consumers, `_commit: v4.6.1 release_flow: branch`. Any other line is settled first (on 2026-12-15: `ci-kit-sandbox-release _commit: v4.5.2 release_flow: branch`, a sandbox outside the gate: Open question 2).
   - `git diff v4.6.1 origin/dev -- modules copier.yml | grep -Ev '^(---|\+\+\+) ' | grep '^[-+]'` prints only the `default:` and `validator:` lines of the `toolkit_version` question, where Renovate moved the example tag (on 2026-12-15, `v4.6.0` → `v4.6.1`), or nothing: no other template change is waiting on `dev` that would make the fleet pull request more than deletion-only. Those two lines do not reach a consumer's update: the default applies only to a fresh copy without a tag in `_commit`, and `ci-kit update` passes `-d toolkit_version=<target>` to every `copier update` (`tools/ci_kit/update.py`, `copier_update_command`), as the step-4 loop does; the validator's text shows only for an invalid answer. Any other changed line: stop.
1. **Implementation pull request.** Branch `refactor/remove-release-please` from `dev`, Tasks 1–9. Title `refactor(release)!: remove the Release Please release flow`. Body: what changes (the list in the Architecture paragraph), the test plan (Task 9 commands; the upgrade proof), a pointer to this plan, and the sections the PR contract requires for a `!` title:
   - `## Release note`: "ci-kit 5 supports only the branch release flow (dev → release/X.Y.Z → main). The Release Please workflow, the release_flow and release_mode answers and the copied notes helper are gone; a repository on the branch flow changes no behaviour."
   - `## Migration`: 1. Merge the template update pull request; it deletes `.github/scripts/enrich_release_notes.py`, drops `release_flow` from `.copier-answers.release.yml` and moves the pins to `v5.0.0`. 2. Do not reach 5.0.0 with the repository's own "Update project template" workflow from 4.x: it refuses once the helper is gone; use the template update pull request or `ci-kit update --repo . --to v5.0.0`. 3. A repository that still answers `release_flow: release-please` stops with `CIK-REL-016`; move it to the branch flow with ci-kit 4.6.x first.
   Squash-merge once the required checks pass. The squash subject is the title, which the engine reads as breaking.
2. **Dry-run cut.** `gh workflow run Release --repo quokkify/ci-kit --ref dev -f dry-run=true`, then `gh run watch` on it. Expected summary: version `5.0.0` (`_auto_level`: a breaking commit after `v4.6.1` with major 4 is `major`; no `version` input is needed), the commit list starts after `v4.6.1` and shows the step-1 pull request as breaking. Any other version: stop; do not pass `-f version=5.0.0` until the reason is known.
3. **Cut.** `gh workflow run Release --repo quokkify/ci-kit --ref dev`. Expected: branch `release/5.0.0`, pull request `Release 5.0.0` into `main` with the notes; required checks green.
4. **Rehearse every consumer against the release branch (local, writes nothing remote).** In a scratch directory, for each `R`:
   ```
   git clone -q --branch dev https://github.com/quokkify/R c-R && cd c-R
   for m in core security release allure renovate labels java python node docker; do
     [ -f .copier-answers.$m.yml ] || continue
     copier update --defaults --conflict=rej --skip-tasks -a .copier-answers.$m.yml \
       --vcs-ref release/5.0.0 -d toolkit_version=v5.0.0 -- . && git add -A && git commit -qm "$m" --no-verify
   done
   find . -name '*.rej' -not -path './.git/*'
   S=$(git -C <operator checkout> rev-parse 'origin/release/5.0.0^{commit}')
   PYTHONPATH=<operator checkout>/scripts:<operator checkout>/tools python -c 'import sys; from pathlib import Path; import update_copier_fleet as f; f.bump_project_owned_toolkit_refs(Path("."), "v5.0.0", resolve_commit=lambda: sys.argv[1])' "$S"
   git add -A && { git diff --cached --quiet || git commit -qm "project-owned refs" --no-verify; }
   git diff origin/dev..HEAD | python <operator checkout>/tests/deletion_only.py --from v4.6.1 --to v5.0.0 --to-sha "$S"
   ```
   (The `bump_project_owned_toolkit_refs` call is what the fleet runs after `ci-kit update` in `render_update`: it moves the ci-kit tag and digest pins of project-owned workflows. `v5.0.0` does not exist yet, so the head of `release/5.0.0` stands in for its commit.)
   (The module order is `ci_kit.update.update_order`. On macOS set `TMPDIR` to a resolved path, as `ci-kit update` does.) Expected per repository: every `copier update` exits 0, `find` prints nothing, the checker prints nothing and exits 0, and `git diff --name-status origin/dev..HEAD` shows `D .github/scripts/enrich_release_notes.py`. Any output: stop; do not merge the release pull request; fix through a pull request into `release/5.0.0` ("Fix before release" in the Releasing chapter) and repeat this step.
5. **Release.** Merge `Release 5.0.0` with a merge commit. Watch the `Release` run on `main`: `verify-release` waits and succeeds; `tag-release` reports `released=true` and tag `v5.0.0`; `fleet-update` and `back-merge` start. The fleet update first updates the three pilots one after another and waits for their checks; a pilot that fails stops the run before any other repository gets a pull request. It then opens or refreshes one `automation/copier-template-update` pull request per remaining public consumer. It never arms GitHub auto-merge, and it does not merge a 5.0.0 pull request itself: `v4.6.1` → `v5.0.0` is a major bump, which its merge step skips as "needs a human", in the release run and in the daily merge pass alike, so every 5.0.0 pull request stays open for steps 6 and 7. A repository the fleet cannot process, a refused one or one its token cannot reach, is reported `failed` with the reason and gets no pull request; the fleet carries on with the others and the job ends red. Read the fleet report: a red job is expected only for those repositories, and each of the twelve must show a pull request. A repository that still answers `release-please` reads `ci-kit update failed: CIK-UPDATE-001: … CIK-REL-016 …`. Public consumers outside the twelve that sit on an older tag get a pull request that is not part of this gate.
6. **Check each consumer's pull request.** For each `R`: `n=$(gh pr list --repo quokkify/R --head automation/copier-template-update --state all --json number,createdAt --jq 'max_by(.createdAt).number')`; confirm it is the 5.0.0 update: `gh pr diff "$n" --repo quokkify/R | grep -c '^+_commit: v5.0.0'` is at least 1 (otherwise the fleet opened none for this repository: read the fleet report and stop). Then, in the operator checkout after `git fetch --tags`, `gh pr diff "$n" --repo quokkify/R | python tests/deletion_only.py --from v4.6.1 --to v5.0.0 --to-sha "$(git rev-parse 'v5.0.0^{commit}')"` prints nothing and exits 0, and `gh pr view "$n" --repo quokkify/R --json state,files --jq '.state, [.files[].path]'` names the helper among the files. A violation on an open pull request: `gh pr merge "$n" --repo quokkify/R --disable-auto` if armed, stop, and ship the fix as 5.0.1; on a merged one: record it and ship the fix as 5.0.1.
7. **Merge the pull requests.** The fleet does not merge a major update (step 5). Merge each pull request that step 6 passed, once its checks are green, with `gh pr merge "$n" --repo quokkify/R --squash --match-head-commit "$(gh pr view "$n" --repo quokkify/R --json headRefOid --jq .headRefOid)"`. A red check: fix it in that repository first.
8. **Delete the legacy rulesets [settings].** For each of the thirteen (`O=quokkify/<repository>`); twelve of them, ci-kit and the eleven older consumers, have a disabled legacy ruleset, and `allure-plugin-gh-pages` never had one:
   - Read: `gh api repos/$O/rulesets --jq '.[] | [.id, .name, .enforcement] | @tsv'` lists the four `ci-kit/flow/*` `active` and one `main` `disabled` (in `allure-plugin-gh-pages` only the four).
   - Dry run: `python scripts/migrate_release_flow.py --repo $O --delete-legacy-ruleset --report ../<repository>-legacy.json`, with `GH_TOKEN="$(gh auth token)"` exported. Expected: exit 0; `flow-rulesets` done; `default-branch` done; `legacy-ruleset` would-change `delete ruleset <id> (main)`, the id from the read above. Stop on exit 2 or another id. In `allure-plugin-gh-pages`: exit 0 and `legacy-ruleset` done `no legacy ruleset covers main`; nothing to apply there.
   - Apply: the same command with `--apply`. Expected: exit 0, `legacy-ruleset` changed.
   - Read back: the rulesets list shows only the four `ci-kit/flow/*`, all `active`.
9. **Doctor and fleet health.** For each of the thirteen: `PYTHONPATH=tools python -m ci_kit.cli release doctor --repository quokkify/<repository>` exits 0 (`release answers` reads `no release_flow answer; .ci/modules/release.yml says flow: branch` for consumers and the declaration line for ci-kit). Then `python scripts/update_copier_fleet.py --org quokkify --public-only --dry-run --include-health --exclude quokkify/.github --exclude quokkify/ci-kit --json-report ../fleet.json` and `jq '.repositories[] | select(.health.release_flow.signals != []) | .repository' ../fleet.json` prints none of the twelve.
10. **Exit gate.** Record in the step-1 pull request, with the command and its output for each: (1) the tag `v5.0.0` is at the release merge; (2) step 6 clean for all twelve; (3) step 8 read-back for all thirteen; (4) step 9 green for all thirteen; (5) the back-merge of 5.0.0 merged by itself. Then open the follow-up pull request listed under Out of scope.

## Out of scope

- Rewording the two remaining sentences of `docs/ci-kit.md.jinja` that name `release_flow: branch` ("To change a published note…" and "Before the release answers say…"): an in-line edit adds a line, so it ships in the first release after 5.0.0, in the same pull request that deletes `test_fleet_shapes_upgrade_deletion_only` and `test_other_modules_upgrade_deletion_only` (they compare `v4.6.1` with the branch head and stop holding once a rendered file changes on purpose).
- Renaming `scripts/enrich_release_notes.py`, the fleet inventory key `release_please`, or `ReleaseConfig.flow`; narrowing `release.v1.json`'s `flow` enum. Taste, or a schema change with no consumer gain.
- The engine's Release Please semantics (`commits.py`, `version.py`, `files.py`) and `scripts/capture_release_fixtures.py`, which reads historical Release Please configs.
- The `doctor` check `release-please directory`: still true and cheap.
- Follow-ups listed in the design after Plan 3 (`scan_filters` globs, `waiting` runs, `doctor` App permissions and a `dev` ruleset without checks, reconciler flags for `release`/`tags`, a grace period for `main-not-ancestor-of-dev`, splitting `migrate_release_flow.py`): none is tied to this cleanup.

## Deviations from the brief

- **Allowed consumer diff.** The brief allows only file deletions, answers bookkeeping and pins. The roadmap requires dropping the helper refresh from `copier-update.yml.jinja`, which removes lines inside a rendered core file. This plan follows the roadmap and widens the rule to "removed lines only" in `.github/workflows/copier-update.yml` and `docs/ci-kit.md`; in `docs/ci-kit.md` it removes one paragraph that becomes false ("With `release-please` (the default)…"). Everything else stays byte-identical, and the checker enforces exactly this.
- **A template guard.** Ruling 3 asks tooling to report a Release Please consumer as unsupported. The trial showed `copier update` would otherwise convert such a repository to the branch flow without error, because Copier renders with the removed question's last answer. The plan adds a refusal to `copier.yml` (`CIK-REL-016`), which is code for the unsupported case rather than for Release Please.
- **The parity test is frozen, not dropped.** The roadmap deletes `tests/release_please_17_*.cjs`; `tests/test_release_parity.py` is the design's bump-parity layer (section 8, design risks) and needs the versioning harness. The plan records the harness's output once and keeps the comparison.
- **Entry gate.** The brief says every consumer answers `release_flow: branch`. When this plan was drafted, a further public consumer, `allure-plugin-gh-pages`, answered `release-please` at v4.5.2; it moved to the branch flow before the cut (Open question 1), so the runbook counts twelve consumers.

## Open questions for the owner

1. **`allure-plugin-gh-pages` released with Release Please (v4.5.2).** Resolved: the owner chose (a). It moved to the branch flow on 2026-12-15 at v4.6.1 (its flow pull request #8) and is the twelfth consumer of the runbook. It never had a hand-made ruleset on `main`, so step 8 changes nothing there.
2. **Sandboxes on old tags** (`ci-kit-sandbox-release` at v4.5.2, and a core-only sandbox at v4.3.7) receive 5.0.0 pull requests that carry everything since their tag. **Recommended:** leave them outside the gate and let the fleet update them; archive `ci-kit-sandbox-release` if the rehearsal record is all that is needed from it.
