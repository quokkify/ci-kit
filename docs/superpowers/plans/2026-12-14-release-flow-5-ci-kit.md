# Release Flow, Phase 5: ci-kit Moves Itself to the Branch Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ci-kit releases itself through `dev → release/X.Y.Z → main → tag → back-merge`, with the same engine it ships, and its first such release reaches the three pilots through a real fleet update.

**Architecture:** Part A is one trunk pull request into `main`, merged under the old flow. It swaps ci-kit's own `.github/workflows/release.yml` for the consumer template's branch-flow shape with local `uses: ./.github/workflows/release-*.yml`, plus ci-kit's own `verify-release` gate and `fleet-update` job; it narrows `scripts/verify_ci_gate.py` to one release-merge mode, rewrites the `release_workflow_errors` contract, and adds ci-kit's declaration `.ci/modules/release.yml`. Part B runs `scripts/migrate_release_flow.py` against ci-kit (dry run, read, apply) and removes `.github/release-please/` in the flow pull request into `dev`. Part C cuts and merges the first new-flow release and checks the exit gate.

**Tech Stack:** Python 3.12, `unittest`, PyYAML, Copier render helpers in `tests/module_test_support.py`, GitHub Actions reusable workflows, `gh` CLI, GitHub REST API `2022-11-28`.

**Spec:** `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md` (5.2 is the core; 5.1, 5.4–5.8, 5.9, 8 and both amendment tables). Roadmap: `docs/superpowers/plans/2026-12-07-release-flow-4-rollout-roadmap.md`, "Phase 5".

**Entry gate:** phase 4 exit gate recorded; ci-kit 4.5.2 released through Release Please (tag `v4.5.2`, GitHub Release, its Release Please pull request merged). 4.5.2 carries the back-merge marker commit: `back-merge/vX.Y.Z` starts with `chore(release): back-merge X.Y.Z` on top of the release commit, so the back-merge pull request has a head of its own and waits for its own checks. 4.5.2 also lets `doctor` accept a pull request opened by the release App as proof of installation when the operator's token cannot list the installation's repositories. The release App is installed on ci-kit: checked on 2026-12-14 on the installation's settings page, where ci-kit is one of the thirteen selected repositories. This matters from the trunk merge on, because `tag-release` mints an App token on every push to `main` before it decides "not a release merge".

## Global Constraints

Copied from the design where they bind this phase:

- "`.github/workflows/release.yml` in ci-kit uses the same engine through local references (`uses: ./.github/workflows/release-*.yml`), which resolves the bootstrap: the workflow that releases ci-kit is the one at the merge commit on `main`." (5.2)
- "`verify-release` keeps its role and its 35-minute bound: for a release merge it waits for successful `validate-toolkit.yml` and `codeql.yml` **push runs on `main` for the merge SHA** (`verify_ci_gate.py --release-merge --sha`); for any other push it exits 0 at once. The Release Please preflight (`autorelease: pending` scan, "main advanced" stop) is deleted." (5.2)
- "`verify-tag` is removed." (5.2)
- "`fleet-update` is unchanged in substance: `needs: [tag-release]`, gated on `released == 'true'`, `template-ref` = the tag output, secrets exactly `FLEET_UPDATE_TOKEN`." (5.2) ci-kit's `fleet-update` does not gate its back-merge (section 6).
- "`release_workflow_errors` enforces: triggers exactly as in 5.1; top-level `permissions` `contents: read` + `actions: read`; the concurrency group; the job set `{create-release-branch, refresh-release-branch, release-guard, verify-release, tag-release, fleet-update, back-merge}`; `tag-release` needs `verify-release` and has no bypassing `if`; the gate is read-only with `timeout-minutes: 35` and checks out `github.sha`; `fleet-update` shape as above; no `secrets: inherit`." (5.2)
- "`validate-toolkit.yml` and `codeql.yml`: `push: branches: [dev, main]`." (5.2) Already true on `main` since 4.5.0; this phase pins it in a test.
- "ci-kit declaration: `release_types` = feat, fix, deps, perf, refactor, revert, chore; `bump_minor_pre_major: true`; no version files; no `publish_workflow`." (5.2)
- "ci-kit has no Copier answers for the release module: the migration and `doctor` accept the declaration `.ci/modules/release.yml` in their place, so for ci-kit the flow PR step is only `git rm -r .github/release-please/`." (5.8)
- "Every job that calls a reusable workflow carries the job-level `permissions` that workflow requests." "`secrets: inherit` appears only on the call to the repository's own `publish.yml`, never on a call into ci-kit." (5.1)
- "No bypass actor on `main` or `dev`. The App never pushes to a protected branch." (2, anti-goals)
- Workflows pass `client-id: ${{ vars.RELEASE_APP_CLIENT_ID }}` and `RELEASE_APP_PRIVATE_KEY: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}` explicitly.
- Roadmap rules: settings and rulesets change only through `scripts/migrate_release_flow.py`, dry run first, output read before the real run; `main` is protected by `ci-kit/flow/main` before the default branch moves, and a refusal is never worked around; a failed gate stops the rollout; rollback stays possible until v5.0.0.
- Release Please templates, `release-please.yml`, the `release_mode`/`release_flow` answers and the renderer's Release Please paths stay: they serve consumers until v5.0.0 (roadmap phase 8). Only ci-kit's own Release Please state goes.
- Part A works on branch `ci/release-flow-own-release` from `main`. Each commit passes `python scripts/validate.py --static --skip-suites`. Tests run as `python -m unittest tests.<module>` in a Python 3.12 virtualenv after `python -m pip install -e .`. Before the pull request: `python scripts/validate.py`, `git diff --check`.
- Conventional Commits. Public repository: no machine paths, personal names, tokens or internal URLs in committed files. No skipped, focused or assertion-free tests; no TODO placeholders.

## Decisions where the design leaves a choice

- `verify_ci_gate.py` recognises a release merge exactly as `tag` does (`_release_pull`, `tools/ci_kit/release/flow.py:324-357`): among the merged same-repository pull requests into `main` whose merge commit is the SHA, one with a `release/X.Y.Z` head makes it a release merge; when such pull requests exist but none has a release head, it is not one. Only when no listed pull request has this merge commit at all does the gate read the merge's second parent, and a generated release subject there makes it a release merge (where `tag` fails instead). This closes the race where GitHub's list lags behind the merge, the gate exits 0, and `tag-release` then finds the pull request and tags unverified CI.
- `--preflight`, `preflight_ready` and `--ref` are deleted: their only callers were the old `verify-release` and `verify-tag` jobs (`grep -rn verify_ci_gate .github scripts`: `release.yml` lines 37 and 67, and the contract in `validate.py`; `scripts/rollout_copier_fleet.py` imports `release_ready` and never runs the CLI). With them gone, `--release-merge` is required (Task 3). The branch is a keyword parameter of `workflows_ready` and `release_ready` (default `main`), not a CLI flag.
- `tag-release` carries no `if`: it runs when `verify-release` ran and succeeded, and is skipped with it for every other event.
- `fleet-update` gets `permissions: {contents: read}`, the most the fleet workflow's own top-level `contents: read` lets through.
- The fixtures are replaced one for one, plus `invalid-secret-inherit.yml`. `invalid-mode.yml` is deleted (there is no `mode` any more). Three fixtures are added, `invalid-job-set.yml`, `invalid-gate-shape.yml` and `invalid-secret-target.yml`, so that every contract rule has a fixture.
- `release.yml` may name `RELEASE_APP_PRIVATE_KEY` only as the `secrets:` entry of a local call to one of the three token workflows (`release-branch.yml`, `release-tag.yml`, `release-back-merge.yml`). The repository-wide rule in `validate.py` that today allows the secret only in those three files skips `release.yml` and leaves it to contract rule 8. `validate.py` checks that each fixture fails **with its own message**, not only that it fails.
- Every reader of ci-kit's own `.github/release-please/` moves off it in the trunk pull request (the own-manifest and own-config checks in `validate.py`, the `CONFIG_PATH` cases in `tests/test_release_notes_config.py`). The directory itself stays on `main` until the flow pull request, as 5.8 says, so the flow pull request really is only `git rm -r .github/release-please/`.
- ci-kit gets `.ci/modules/release.yml` and no `.copier-answers.release.yml`. ci-kit is the template, not a Copier consumer of itself: an answers file would claim a `_commit`/`_src_path` and invite `ci-kit update` and the fleet to treat ci-kit as a consumer. The declaration is the one file every reader takes: the engine reads only it (`ci_kit.release.config.load_config`, path `branch_model.DECLARATION`); the migration accepts it in place of the answers (`_release_module_installed` at `main`, or `dev` once it exists, and `_flow_pr`); `doctor`'s `release answers` check accepts it when no answers exist. It must be on `main` before Part B: a dry run against ci-kit on 2026-12-14 printed `branch-filters: done — 21 workflows run on dev` and then refused at `ruleset-main` with `the release module is not installed: neither .copier-answers.release.yml nor .ci/modules/release.yml at main` (exit 2). Task 2 adds it in the trunk pull request for that reason.
- `.ci/modules/release.yml` is byte-identical to what the release module renders with `release_flow: branch` and default answers, so a test proves ci-kit runs the same declaration a default consumer gets.
- The rollback's `manual` step also reads the declaration: it stays `pending` while `main`'s `.ci/modules/release.yml` says `flow: branch`. Without this, a rollback of ci-kit (declaration, no answers) reads `done` while ci-kit still releases through the branch flow.
- Trunk pull request title: `ci(release): release ci-kit through the dev to main branch flow`. `ci` is not a release type, so the trunk change alone does not cause a release; the flow pull request (`chore: …`) does.
- `examples/release-single.yml` and `examples/release-components.yml` stay (consumers on Release Please use them until v5.0.0) and get a one-line header saying so; `examples/release-branch.yml` is added.
- The forward migration report (it holds `settings_before`, which the rollback needs) is pasted into the phase-5 pull request as a comment.
- The pilots' update pull requests of the first new-flow release are merged in this phase once their checks pass, as phase 4 did for 4.5.0: the update changes no behaviour (`release_flow: release-please` stays), and phase 6 then starts from the current template.

## Review Focus

1. **A push to `main` that is not a release merge** (the trunk pull request itself, merged under the old flow; a Renovate merge before the switch): `verify-release` prints "not a release merge" and exits 0 at once, `tag-release` reports `released=false`, and no fleet update or back-merge starts (Task 1, `test_release_merge_gate_skips_an_ordinary_push`; Task 3, `test_followers_run_only_after_a_release`).
2. **GitHub's closed pull request list lags behind the release merge:** the gate still waits for CI, because the merge's second parent is `chore(release): X.Y.Z` (Task 1, `test_release_merge_found_by_its_second_parent_when_the_list_lags`).
3. **`main` moves while `verify-release` waits** (a hotfix merged right after the release): the gate verifies the run's own SHA and never reads `commits/main` (Task 1, `test_release_merge_gate_never_reads_the_main_head`). It cannot keep the release merge's own CI alive: `validate-toolkit.yml` and `codeql.yml` cancel an in-progress push run on the same ref, so the gate then fails red on `cancelled`. The recovery, written in Task 5, is to re-run the cancelled CI run for that SHA and then the Release run.
4. **The back-merge pull request merges before its own checks ran** (the defect 4.5.2 fixed): the `Validate toolkit` pull request run on the marker commit completed before the merge (Part C, exit gate item 5; it cannot be shown offline).
5. **A rollback of ci-kit reads `done` while ci-kit still releases through the branch flow:** `manual` stays `pending` until the trunk pull request is reverted (Task 4, `test_manual_stays_pending_while_main_declares_the_branch_flow`).

---

# Part A — The trunk pull request

### Task 1: `verify_ci_gate.py` release-merge mode

**Files:**
- Modify: `scripts/verify_ci_gate.py` (`workflows_ready`, `release_ready`, delete `preflight_ready`, new `is_release_merge`, `main`)
- Modify: `tests/test_ci_rollout.py` (`ReleaseGateTests`)

**Interfaces:**
- Consumes: `ci_kit.release.branch_model.MAIN`, `RELEASE_PREFIX`; `ci_kit.release.commits.is_generated(subject: str) -> bool`, `VERSION_PATTERN`. Both modules import only the standard library, so the gate still runs on the runner's bare `python`.
- Produces:
  - `workflows_ready(repository, sha, workflows, release=False, pr=None, snapshot=None, *, branch: str = MAIN) -> bool`: with `release=True` it reads `…/runs?head_sha={sha}&event=push&branch={branch}` and matches `head_branch == branch`.
  - `release_ready(repository: str, sha: str, *, branch: str = MAIN) -> bool`: unchanged meaning; `scripts/rollout_copier_fleet.py` keeps calling it with two arguments.
  - `is_release_merge(repository: str, sha: str) -> bool`, mirroring `tag`'s `_release_pull`: one read of `repos/{repository}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100`. A pull request is *accepted* when it has `merged_at`, `merge_commit_sha == sha`, `base.ref == "main"` and `head.repo.full_name` equal to `repository` (case-insensitive). With at least one accepted pull request the answer is whether one of them has `head.ref` matching `release/` + `VERSION_PATTERN`, and nothing else is read. With none, read `repos/{repository}/commits/{sha}`; with two or more parents, read the second parent and return `is_generated(first line of commit.message)`; with one parent return `False`. A malformed answer raises `GateError`.
  - CLI: a new flag, `verify_ci_gate.py --repository O/R --sha <40 hex> --release-merge [--timeout N]`. With no release merge it prints `Not a release merge: {repository}@{sha}; nothing to verify` and exits 0; `--release-merge` with `--ref` or `--preflight` is a usage error (exit 2). `--preflight`, `preflight_ready` and `--ref` stay until Task 3 removes their last caller, so every commit keeps the static validation green.

- [ ] **Step 1: Write the failing tests** in `ReleaseGateTests` (patch `gate.api` and `gate.pages` as the existing tests do):
  - `test_release_merge_found_by_its_pull_request`: `api` returns `[{"merged_at": "2026-12-14T00:00:00Z", "merge_commit_sha": SHA, "base": {"ref": "main"}, "head": {"ref": "release/4.5.3", "repo": {"full_name": "Quokkify/CI-Kit"}}}]` for `REPO = "quokkify/ci-kit"`; `assertTrue(gate.is_release_merge(REPO, SHA))`; exactly one `api` call, whose endpoint contains `pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100`.
  - `test_accepted_pull_request_without_a_release_head_is_not_a_release`: subtests for an accepted pull request with head `feature/x`, `release/4.5`, `release/04.5.3`; each is `False` after exactly one `api` call (no commit read), even when the fake would answer a generated second parent.
  - `test_unaccepted_pull_requests_fall_back_to_the_commit`: subtests for a fork head repository, `merged_at: None`, `merge_commit_sha: OTHER`; the commit read returns one parent; each is `False`, with two `api` calls and no second-parent read.
  - `test_release_merge_found_by_its_second_parent_when_the_list_lags`: pulls `[]`, commit `{"parents": [{"sha": OTHER}, {"sha": "c" * 40}]}`, second parent `{"commit": {"message": "chore(release): 4.5.3\n\nbody"}}` → `True`; the same with `chore(release): refresh 4.5.3` → `True`.
  - `test_human_second_parent_is_not_a_release`: second parent message `fix: x` → `False`.
  - `test_malformed_answers_fail_closed`: pulls answer `{}` → `GateError`; commit answer without `parents` → `GateError`.
  - `test_release_merge_gate_skips_an_ordinary_push`: `sys.argv = ["gate", "--repository", REPO, "--sha", SHA, "--release-merge"]`, `is_release_merge` patched to `False`, `release_ready` patched; `main()` returns 0, `release_ready` not called, stdout contains `Not a release merge`.
  - `test_release_merge_gate_waits_for_both_push_runs`: `is_release_merge` → `True`, `release_ready` → `True`; `main()` returns 0 and `release_ready` was called with `(REPO, SHA)`.
  - `test_release_merge_gate_never_reads_the_main_head`: run `main()` with `--release-merge` against a fake `api` that records endpoints (one release pull request) and `pages` returning a successful push run; no recorded endpoint ends with `commits/main`.
  - `test_branch_is_a_parameter`: `workflows_ready(REPO, SHA, ("validate-toolkit.yml",), release=True, branch="dev")` reads an endpoint containing `&event=push&branch=dev`; a run with `head_branch: "main"` does not match, so the result is `False`.
  - `test_release_merge_refuses_ref_and_preflight`: `main()` with `--release-merge --preflight` and with `--ref v1.2.3 --release-merge` each raise `SystemExit` with code 2.
  - `test_gate_runs_without_site_packages` (a guard: it passes today and keeps the gate runnable on the runner's bare `python` after the new imports): `subprocess.run([sys.executable, "-S", "scripts/verify_ci_gate.py", "--help"], cwd=ROOT)` returns 0.
- [ ] **Step 2: Run** `python -m unittest tests.test_ci_rollout -v`. Expected: every new test except the guard fails (`AttributeError: … has no attribute 'is_release_merge'`, unknown `--release-merge`).
- [ ] **Step 3: Implement** the interfaces above in `scripts/verify_ci_gate.py`. Import `MAIN`, `RELEASE_PREFIX`, `is_generated`, `VERSION_PATTERN` at module level after the existing `sys.path` insert. Update the module docstring's first line to "Read-only, bounded GitHub CI gates for release merges and public fleet pilots."
- [ ] **Step 4: Run** `python -m unittest tests.test_ci_rollout -v` and `python scripts/validate.py --static --skip-suites`. Expected: both pass.
- [ ] **Step 5: Commit** `refactor(release): gate ci-kit's release merge on its own CI`

### Task 2: ci-kit's declaration; nothing reads ci-kit's own Release Please files

**Files:**
- Create: `.ci/modules/release.yml`
- Create: `tests/test_own_release.py`
- Modify: `scripts/validate.py:498-506` (delete `release_manifest_errors`) and `:1779-1811` (delete the own-manifest check, its probes and the own-config check)
- Modify: `tests/test_release_notes_config.py` (`CONFIG_PATH` cases at lines 100, 110, 138, 187, 209 use `TEMPLATE_CONFIG_PATH`; delete `test_root_and_template_have_matching_section_semantics` and the `CONFIG_PATH` constant)

**Interfaces:**
- Consumes: `ci_kit.release.config.load_config(repo_root: Path) -> ReleaseConfig`; `render_tree(repo, scenario, data) -> dict[str, bytes]` and `shared_template_repo()` from `tests/module_test_support.py`; `migrate_release_flow.derive_release_answers(config, has_version_txt) -> dict`.
- Produces: `.ci/modules/release.yml` with exactly the default branch render:
  ```yaml
  schema_version: 1
  flow: branch
  bump_minor_pre_major: true
  release_types:
    - "feat"
    …
  version_files: []
  publish_workflow: null
  publish_permissions:
    contents: "read"
  ```
  (write it by rendering, not by hand; the block shows the shape only). Task 3 adds more tests to `tests/test_own_release.py`.

- [ ] **Step 1: Write the failing tests** in `tests/test_own_release.py` (class `OwnDeclarationTests`):
  - `test_declaration_is_the_default_branch_render`: `render_tree(shared_template_repo(), None, {"module": "release", "toolkit_version": "v99.0.0", "release_flow": "branch"})[".ci/modules/release.yml"] == (ROOT / ".ci/modules/release.yml").read_bytes()`.
  - `test_declaration_holds_the_phase_values`: `load_config(ROOT)` gives `flow == "branch"`, `bump_minor_pre_major is True`, `release_types == ("feat", "fix", "deps", "perf", "refactor", "revert", "chore")`, `version_files == ()`, `publish_workflow is None`.
  - `test_declaration_keeps_todays_release_please_behaviour`: `derive_release_answers(json.loads(TEMPLATE_CONFIG.read_text()), False)` gives `release_types` equal to the declaration's list and `release_bump_minor_pre_major is True`, where `TEMPLATE_CONFIG = ROOT / "modules/release/template/.github/release-please/config.json.jinja"` (ci-kit's own config has the same sections; the old test that proved it is deleted in Step 3).
  - `test_nothing_reads_ci_kit_own_release_please_files`: no file under `scripts/` or `tests/` (`*.py`, `*.cjs`) contains `ROOT / ".github/release-please` or `ROOT / '.github/release-please`.
- [ ] **Step 2: Run** `python -m unittest tests.test_own_release -v`. Expected: the first three fail on the missing file; the last fails naming `scripts/validate.py` and `tests/test_release_notes_config.py`.
- [ ] **Step 3: Write `.ci/modules/release.yml`** from the render in the first test; make the `validate.py` and `tests/test_release_notes_config.py` edits listed under Files.
- [ ] **Step 4: Run** `python -m unittest tests.test_own_release tests.test_release_notes_config tests.test_release_config -v` and `python scripts/validate.py --static --skip-suites`. Expected: all pass.
- [ ] **Step 5: Commit** `chore(release): declare ci-kit's own release settings`
- [ ] **Step 6: Prove the flow pull request will break nothing**, on the commit just made: `git worktree add --detach <scratch dir> HEAD`, remove `.github/release-please/` there with `git -C <scratch dir> rm` (recursive, quiet), then inside it run `python scripts/validate.py --static --skip-suites` and the full suite `python -m unittest discover -s tests` (the grep test only catches the `ROOT / ".github/release-please` spelling), then `git worktree remove --force <scratch dir>`. Expected: all pass. A failure names a reader to move off the directory in a follow-up commit of this task.

### Task 3: ci-kit's own `release.yml` and its contract

**Files:**
- Modify: `.github/workflows/release.yml` (whole file)
- Modify: `scripts/validate.py:56-204` (`release_fleet_follow_up_errors`, `release_workflow_errors`), `:1829-1833` (fixture loop) and `:1840-1845` (the repository-wide `RELEASE_APP_PRIVATE_KEY` rule: skip `release.yml`, whose use of the secret contract rule 8b checks)
- Modify: `scripts/verify_ci_gate.py` (delete `preflight_ready`, `--preflight`, `--ref`; `--sha` and `--release-merge` become required, so the plain unconditional wait is no longer reachable from the CLI) and `tests/test_ci_rollout.py` (delete `test_preflight_verifies_merged_pending_candidate`, `test_bad_candidate_and_advanced_main_stop`, `test_candidate_ci_failure_and_late_main_advance_stop`, `test_ordinary_push_without_candidates_does_not_wait`, `test_release_merge_trigger_without_candidates_is_waited`, `test_unmerged_release_pull_on_trigger_does_not_wait`, `test_trigger_that_is_the_candidate_is_waited_once`, `test_post_tag_checks_the_resolved_commit`; replace `test_release_merge_refuses_ref_and_preflight` with `test_preflight_and_ref_are_gone`: `main()` with `--preflight` and with `--ref v1.2.3` each raise `SystemExit` with code 2; add `test_release_merge_is_required`: `main()` with only `--repository` and `--sha` raises `SystemExit` with code 2)
- Delete: `tests/fixtures/release-workflows/invalid-mode.yml`
- Replace: the seven other files in `tests/fixtures/release-workflows/`; Create: `invalid-secret-inherit.yml`, `invalid-job-set.yml`, `invalid-gate-shape.yml`, `invalid-secret-target.yml`
- Modify: `tests/fixtures/README.md` (the release-workflows sentence, if it names files)
- Modify: `tests/test_privileged_workflow_hardening.py` (`test_callers_grant_everything_the_jobs_request`: drop the last assertion on ci-kit's own `release.yml`)
- Modify: `tests/test_own_release.py` (class `OwnReleaseWorkflowTests`)

**Interfaces:**
- Consumes: the gate CLI of Task 1; the declaration of Task 2; the four reusable workflows as they are on `main`.
- Produces: `.github/workflows/release.yml`, `name: Release`, with this shape (values not shown here are the rendered branch template's, byte for byte):
  - `on`: the template's `workflow_dispatch` inputs (`bump`, `version`, `dry-run`), `push: {branches: [main, "release/**"]}`, `pull_request: {branches: [main]}`.
  - `permissions: {actions: read, contents: read}`.
  - `concurrency: {group: "release-${{ github.repository }}-${{ github.event_name }}-${{ github.ref }}", cancel-in-progress: false}`.
  - `create-release-branch`, `refresh-release-branch`, `release-guard` (`name: Release guard`): the template's jobs with `uses: ./.github/workflows/release-branch.yml` / `release-guard.yml`.
  - `verify-release`: `name: Verify CI for the release merge`; `if: github.event_name == 'push' && github.ref == 'refs/heads/main'`; `runs-on: ubuntu-latest`; `timeout-minutes: 35`; `permissions: {actions: read, contents: read, pull-requests: read}`; steps: the pinned `actions/checkout` with `ref: ${{ github.sha }}`, `persist-credentials: false`; then `Wait for validation and CodeQL on the release merge` with env `GH_TOKEN: ${{ github.token }}`, `RELEASE_REPOSITORY: ${{ github.repository }}`, `RELEASE_SHA: ${{ github.sha }}` and run `python scripts/verify_ci_gate.py --repository "$RELEASE_REPOSITORY" --sha "$RELEASE_SHA" --release-merge --timeout 1800`.
  - `tag-release`: the template's job with `uses: ./.github/workflows/release-tag.yml`, plus `needs: verify-release`, and no `if`.
  - `fleet-update`: `name: Propagate the new template version to consumers`; `needs: [tag-release]`; `if: needs.tag-release.outputs.released == 'true'`; `permissions: {contents: read}`; `uses: ./.github/workflows/copier-fleet-auto-update.yml`; `with: {template-ref: "${{ needs.tag-release.outputs.tag }}"}`; `secrets: {FLEET_UPDATE_TOKEN: "${{ secrets.FLEET_UPDATE_TOKEN }}"}`. Keep the existing comment, reworded: the tag is created inside this run, and chaining keeps the fleet on the verified tag.
  - `back-merge`: the template's no-publish job (`needs: tag-release`, `if: needs.tag-release.outputs.released == 'true'`) with `uses: ./.github/workflows/release-back-merge.yml`; it does not need `fleet-update`.
- Produces in `scripts/validate.py`: `release_workflow_errors(path: Path) -> list[str]` (same signature), and `RELEASE_WORKFLOW_FIXTURES: dict[str, str]` mapping each of the eleven fixture names to a fragment its error list must contain.

Contract rules, each proved by its fixture (a copy of the new `release.yml` with exactly one change):

| # | Rule | Error fragment | Fixture and its one change |
|---|---|---|---|
| 1 | Triggers are exactly `workflow_dispatch`, `push`, `pull_request` | `must define only workflow_dispatch, push and pull_request` | `invalid-extra-trigger.yml`: adds `schedule: [{cron: "0 0 * * 1"}]` |
| 2 | `push.branches == ["main", "release/**"]`, `pull_request.branches == ["main"]`, dispatch inputs as the template | `push trigger must be branches: [main, "release/**"]` | `invalid-trigger.yml`: `push.branches: [main, dev]` |
| 3 | Top-level permissions are exactly `actions: read`, `contents: read` | `permissions must be exactly actions: read and contents: read` | `invalid-permissions.yml`: `contents: write` |
| 4 | The concurrency group above, `cancel-in-progress: false` | `concurrency must use the release group` | `invalid-concurrency.yml`: the old group `release-${{ github.workflow }}-${{ github.repository }}` |
| 5 | The job set is exactly the seven names | `jobs must be exactly` | `invalid-job-set.yml`: adds back a `verify-tag` job |
| 6 | `tag-release` needs `verify-release` and has no `if` | `tag-release must depend on verify-release without an if` | `invalid-gate-bypass.yml`: `tag-release` gains `if: ${{ always() }}` |
| 7 | The gate: the `if` above, read-only permissions, `timeout-minutes: 35`, checkout of `github.sha`, a run step with `scripts/verify_ci_gate.py` and `--release-merge`, `RELEASE_SHA: ${{ github.sha }}` | `release gate must verify the release merge` | `invalid-gate-shape.yml`: `--release-merge` removed from the run line |
| 8 | The five engine jobs call `./.github/workflows/release-{branch,guard,tag,back-merge}.yml`, have no `steps`/`runs-on`, `permissions: {contents: read}`, the `client-id` and secret above where the called workflow takes them; `back-merge` needs only `tag-release` | `must call ./.github/workflows/` | `invalid-call-shape.yml`: `create-release-branch` uses `quokkify/ci-kit/.github/workflows/release-branch.yml@v4.5.2` |
| 8b | `RELEASE_APP_PRIVATE_KEY` appears only as `secrets: {RELEASE_APP_PRIVATE_KEY: "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"}` on a job whose `uses` is `./.github/workflows/release-{branch,tag,back-merge}.yml` (the keys of `RELEASE_FLOW_TOKEN_PERMISSIONS`) | `may pass RELEASE_APP_PRIVATE_KEY only to a local token workflow` | `invalid-secret-target.yml`: `release-guard` gains `secrets: {RELEASE_APP_PRIVATE_KEY: "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"}` |
| 9 | `fleet-update` as in Interfaces | `fleet-update job must pass the tag output as template-ref` | `invalid-fleet-follow-up.yml`: `template-ref: ${{ github.sha }}` |
| 10 | No job uses `secrets: inherit` | `must not use secrets: inherit` | `invalid-secret-inherit.yml`: `tag-release` has `secrets: inherit` |

- [ ] **Step 1: Write the failing tests** in `tests/test_own_release.py`, class `OwnReleaseWorkflowTests` (load YAML and read `on` through the `triggers()` helper style of `tests/test_privileged_workflow_hardening.py:50`):
  - `test_own_release_mirrors_the_branch_template`: render the branch template without a publish workflow (`toolkit_version: v99.0.0`). `name`, `on` and `concurrency` are equal. For `create-release-branch`, `refresh-release-branch`, `release-guard` and `back-merge`, ci-kit's job equals the template's job after replacing `quokkify/ci-kit/.github/workflows/<file>@v99.0.0` with `./.github/workflows/<file>`. `tag-release` equals the template's job plus `needs: verify-release` and minus `if`. Top-level permissions: template `{contents: read}`, ci-kit `{actions: read, contents: read}`.
  - `test_own_release_grants_what_each_local_job_requests`: for each job with a local `uses`, every scope of every job in the called workflow is granted by the caller job's `permissions` (`none < read < write`), as `test_branch_callers_grant_what_each_called_job_requests` does for the template.
  - `test_followers_run_only_after_a_release`: `fleet-update.if` and `back-merge.if` both equal `needs.tag-release.outputs.released == 'true'`; `back-merge.needs == "tag-release"`; `fleet-update.needs == ["tag-release"]`.
  - `test_gate_waits_on_the_release_merge`: the `verify-release` job equals the Interfaces block (permissions, timeout, `if`, checkout ref, run line with `--release-merge`).
  - `test_ci_runs_on_dev_and_main` (a guard: it passes today and pins the filter 5.2 requires): `.github/workflows/validate-toolkit.yml` and `codeql.yml` have `push: {branches: [dev, main]}`.
  - `test_every_contract_rule_has_its_fixture`: the fixture directory holds exactly the eleven `invalid-*.yml` names of the table. (`scripts/validate.py` runs its checks at import, so the test does not import it; Step 4 makes `validate.py` itself refuse a fixture that is missing from `RELEASE_WORKFLOW_FIXTURES` or fails with another message.)
- [ ] **Step 2: Run** `python -m unittest tests.test_own_release -v`. Expected: every new test except the guard `test_ci_runs_on_dev_and_main` fails against the Release Please `release.yml`.
- [ ] **Step 3: Write `.github/workflows/release.yml`** to the Interfaces shape. Pin `actions/checkout` to the SHA the file uses today.
- [ ] **Step 4: Rewrite `release_workflow_errors`** to the table's rules (one `require` per row, with the row's fragment in the message) and `release_fleet_follow_up_errors` to rule 9; make the repository-wide `RELEASE_APP_PRIVATE_KEY` loop skip `.github/workflows/release.yml`. Replace the fixture loop with: for each `name, fragment` in `RELEASE_WORKFLOW_FIXTURES`, `errors = release_workflow_errors(dir / name)`; `check(any(fragment in error for error in errors), f"{name} must fail release driver validation with '{fragment}'")`; and `check` that the directory holds no other `invalid-*.yml`.
- [ ] **Step 5: Write the eleven fixtures** by copying the new `release.yml` and making the table's one change in each; delete `invalid-mode.yml`. Make the `verify_ci_gate.py` and `tests/test_ci_rollout.py` deletions listed under Files.
- [ ] **Step 6: Run** `python -m unittest tests.test_own_release tests.test_privileged_workflow_hardening tests.test_ci_rollout -v`, `python scripts/validate.py --static --skip-suites` and `actionlint .github/workflows/release.yml`. Expected: all pass; the static run reports no `release.yml` error (neither from the contract nor from the `RELEASE_APP_PRIVATE_KEY` rule) and every fixture fails with its own fragment.
- [ ] **Step 7: Commit** `ci(release): release ci-kit through its own branch-flow workflows`

### Task 4: rollback's `manual` step reads the declaration

**Files:**
- Modify: `scripts/migrate_release_flow.py` (`_manual`, near line 1055)
- Modify: `tests/test_migrate_release_flow.py`

**Interfaces:**
- Consumes: `branch_model.DECLARATION`, `_Run.file(path, ref) -> str | None`.
- Produces: `_manual` is `done` only when `merge-dev` is done and neither `main`'s `.copier-answers.release.yml` says `release_flow: branch` nor `main`'s `.ci/modules/release.yml` says `flow: branch`. An unreadable declaration (not YAML, not a mapping) is `pending` with its reason. The `pending` detail for the declaration names it: `.ci/modules/release.yml on main still says flow: branch: revert the trunk pull request` followed by `_MANUAL_ROLLBACK`.

- [ ] **Step 1: Write the failing tests** with the file's existing rollback fake:
  - `test_manual_stays_pending_while_main_declares_the_branch_flow`: no answers on `main`, `.ci/modules/release.yml` with `flow: branch`, `merge-dev` done → `manual` is `pending` and its detail contains `.ci/modules/release.yml`.
  - `test_manual_is_done_once_the_declaration_is_reverted`: the same with `flow: release-please`, and with no declaration → `done`.
  - `test_manual_with_an_unreadable_declaration_is_pending`: declaration text `: [` → `pending`.
- [ ] **Step 2: Run** `python -m unittest tests.test_migrate_release_flow -v`. Expected: the first test fails (`done` today).
- [ ] **Step 3: Implement** the rule in `_manual`.
- [ ] **Step 4: Run** `python -m unittest tests.test_migrate_release_flow tests.test_release_doctor -v`. Expected: all pass.
- [ ] **Step 5: Commit** `fix(release): keep ci-kit's rollback pending until its trunk change is reverted`

### Task 5: documentation

**Files:**
- Modify: `docs/versioning.md` (lines 3 and 6-8, and the "Release notes" section)
- Modify: `docs/modules.md` (the `release` row, line 15, and one paragraph after the table)
- Modify: `CONTRIBUTING.md` (lines 20, 29, 31-52)
- Modify: `docs/security.md:19`, `docs/architecture.md:5`, `docs/usage.md:85` (the fleet chain "gated on `releases-created`"), `docs/checkout.md:48` ("Release Please publishes the next toolkit version")
- Create: `examples/release-branch.yml`; Modify: `examples/release-single.yml`, `examples/release-components.yml` (header line only)

**Interfaces:** none; the content below is the decision, the prose is the implementer's.

- [ ] **Step 1: `docs/versioning.md`.** Replace the manifest bullet (line 3) and the three Release Please bullets (lines 6-8, line 8 being the post-tag gate) with: ci-kit releases through the flow it ships (`dev → release/X.Y.Z → main`); its declaration is `.ci/modules/release.yml` (no version file, no publish workflow); `Release` on `dev` cuts, a push to `release/**` refreshes, the guard is required on `main`; `verify-release` waits up to 35 minutes for `Validate toolkit` and `CodeQL` push runs on `main` for the release merge's SHA, any other push to `main` passes at once; `tag-release` tags that SHA and creates the GitHub Release; `fleet-update` and `back-merge` then run side by side, and a failed fleet update never holds the back-merge; recovery follows the runbooks in `docs/errors/CIK-REL-*.md` and the failure table of the Releasing chapter that consumers get in their `docs/ci-kit.md` (name its source `modules/core/template/docs/ci-kit.md.jinja` in code format, not as a link: there is no root `docs/ci-kit.md`), with one ci-kit row: a red or cancelled CI run under `verify-release` is fixed by re-running that CI run on `main` for the release merge's SHA, then re-running the Release run. Keep the pilot bullet and the rest. In "Release notes", say that ci-kit's notes come from `enrich_release_notes.py --render-release` and that the Release Please enrichment paragraph applies to consumers still on `release_flow: release-please` until v5.0.0.
- [ ] **Step 2: `docs/modules.md`.** One paragraph: ci-kit itself carries only `.ci/modules/release.yml`, no `.copier-answers.release.yml`; the migration script and `ci-kit release doctor` accept the declaration in place of the answers.
- [ ] **Step 3: `CONTRIBUTING.md`.** Pull requests target `dev` and are squash-merged; bot branch prefixes are `renovate/`, `release/` and `back-merge/` (the release App) instead of `release-please--`; only the release automation creates tags. In the release-notes section: a merged pull request's title and body stay release inputs until its release merges; after an edit, run `Release` on the open `release/X.Y.Z` branch to refresh the notes. Replace `github-actions[bot] for Release Please` with the release App's bot.
- [ ] **Step 4: `docs/security.md:19`, `docs/architecture.md:5`, `docs/usage.md:85`, `docs/checkout.md:48`.** The release gate reads pull requests to recognise a release merge (instead of "preflight also reads pull requests"); the release flow, not Release Please, publishes ci-kit's tags; the fleet follow-up is gated on `tag-release`'s `released` output, passes its `tag` output, and is chained in the run because the tag is created there.
- [ ] **Step 5: Examples.** `examples/release-branch.yml` is the branch-flow caller the template renders without a publish workflow, each `uses` pinned as the other examples are (`@<full SHA of v4.5.2> # v4.5.2`, from `git rev-parse 'v4.5.2^{commit}'`). Add to the two Release Please examples, after `name:`, the line `# Release Please flow (release_flow: release-please); removed in v5.0.0.`
- [ ] **Step 6: Run** `python scripts/validate.py --static --skip-suites`, `actionlint examples/*.yml` and `grep -rn "Release Please\|releases-created" docs/versioning.md docs/usage.md docs/checkout.md CONTRIBUTING.md`. Expected: validation and actionlint pass; every remaining "Release Please" line is about consumers on the old flow.
- [ ] **Step 7: Commit** `docs(release): describe ci-kit's own branch-flow release`

### Task 6: design amendment rows

**Files:**
- Modify: `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md` (append at the end)

**Interfaces:** none.

- [ ] **Step 1: Append** a section `## Amendments after planning phase 5 (2026-12-14)` after the last table of the design (a new heading, so it does not conflict with another branch that adds "Amendments after the rehearsal"), with a `| What changed | Section | Why |` table in the existing amendment style and these rows:
  - The release-merge gate recognises a release merge as `tag` does, and, when no listed pull request has the merge commit, by a generated subject on the second parent, where it waits instead of failing | 5.2 | a list that lags behind the merge must not let `tag-release` tag unverified CI
  - `verify_ci_gate.py` drops `--preflight` and `--ref`; `--release-merge` is required; the branch is a function parameter | 5.2; 5.7 | their only callers were the Release Please jobs
  - `release_workflow_errors` checks each fixture's own message; `invalid-mode.yml` is gone; `invalid-job-set.yml`, `invalid-gate-shape.yml` and `invalid-secret-target.yml` are added; `release.yml` names the App secret only on local calls to the three token workflows | 5.1 Validator changes; 5.2 | every rule has a fixture, and a fixture cannot pass by failing for another reason
  - ci-kit's declaration is the default branch render of the release module | 5.2 | ci-kit runs the declaration a default consumer gets
  - The rollback's `manual` step stays pending while `main`'s declaration says `flow: branch` | 5.8 Rollback | ci-kit has a declaration and no answers, so its rollback read done before its trunk change was reverted
- [ ] **Step 2: Run** `python scripts/validate.py --static --skip-suites`. Expected: pass.
- [ ] **Step 3: Commit** `docs(release): record phase 5 amendments in the design`

### Task 7: whole-branch verification and the trunk pull request

- [ ] **Step 1: Run** `python scripts/validate.py` and `git diff --check origin/main...HEAD`. Expected: exit 0, no output from the second.
- [ ] **Step 2: Inspect the diff** for `skip`, `only`, `TODO` and machine paths: `git diff origin/main...HEAD | grep -nE '^\+.*(skipTest|@unittest\.skip|TODO)'`. Expected: no output. Machine paths are refused by the static validation of Step 1.
- [ ] **Step 3: Push and open the pull request into `main`** with the title `ci(release): release ci-kit through the dev to main branch flow`. The body names this plan, says that merging changes nothing until Part B runs (the next push to `main` runs `verify-release`, which passes at once, and `tag-release`, which reports "not a release merge"), and carries a test plan. It also says: the new `release.yml` runs on `pull_request` into `main` from the pull request's merge ref, so this pull request, and from its merge until `ci-kit/flow/main` exists every pull request into `main` (Renovate, docs, the Release Please pull request on its next sync), shows a red `Release guard / verify` with `CIK-REL-006 only release/X.Y.Z merges into main` (`tools/ci_kit/release/flow.py:245-248`). The hand-made ruleset does not require that check (it requires `CodeQL`, `Gitleaks`, `Validation pipeline complete`), so such pull requests merge on those three.
- [ ] **Step 4: Merge** (squash, the old flow) after review, once `CodeQL`, `Gitleaks` and `Validation pipeline complete` are green (the red `Release guard / verify` is expected, Step 3), and only while no Release run is in progress on `main` (`gh run list --repo quokkify/ci-kit --workflow Release --branch main --status in_progress` prints nothing): the old preflight's "main advanced" stop would kill a release still in flight. Then read the Release run of the merge: `verify-release` printed `Not a release merge`; in `tag-release` the `Mint release token` step succeeded and the release command printed `not a release merge, nothing to do`; `fleet-update` and `back-merge` were skipped. If `Mint release token` fails, the remedy is the App installation on ci-kit (its selected repositories, the shared `RELEASE_APP_CLIENT_ID` and `RELEASE_APP_PRIVATE_KEY`) and a re-run of the job, not a pull request. Any other deviation: stop and fix forward through a pull request into `main`.

---

# Part B — Operator runbook for ci-kit

The owner runs these steps right after the trunk merge, to keep short the window in which every pull request into `main` shows a red, non-required `Release guard / verify` (Task 7 Step 3). Admin credentials: `export GH_TOKEN="$(gh auth token)"`, in a clean checkout of `main` at the trunk merge. Marks: **[settings]** changes GitHub settings or rulesets; **[not undone]** is not reversed by `--rollback`. The script itself enforces the order constraint "`main` is protected by `ci-kit/flow/main` before the default branch moves" (`ruleset-main` before `default-branch`; `default-branch` refuses otherwise). Never reorder the steps or work around a refusal.

1. **Preconditions (read only).**
   - `gh api repos/quokkify/ci-kit --jq .default_branch` prints `main`.
   - `gh api repos/quokkify/ci-kit/rulesets --jq '.[] | [.id, .name, .enforcement] | @tsv'` lists one ruleset, `main`, `active` (id 20110266 when this plan was written). Stop if a second hand-made ruleset covers `main`; pass `--legacy-ruleset ID` only after deciding which one.
   - `gh api "repos/quokkify/ci-kit/contents/.ci/modules/release.yml?ref=main" --jq .path` prints the path: the trunk pull request is merged. Without it the dry run refuses at `ruleset-main` (`the release module is not installed`).
   - `gh release view v4.5.2 --repo quokkify/ci-kit` exists. `gh pr list --repo quokkify/ci-kit --state open --json number,headRefName --jq '.[] | select(.headRefName | startswith("release-please--branches--main"))'`: an open pull request here is closed by `--close-release-please` in step 4; its commits ship in the first new-flow release. Do not merge it between the trunk merge and the migration: its push to `main` would bump `CHANGELOG.md` with no tag, because `tag-release` calls it "not a release merge".
   - `gh run list --repo quokkify/ci-kit --branch main --status in_progress` and `--status queued` print nothing. A fleet update chained to a release can run up to 90 minutes: wait for it.
2. **Pick the checks revision.** The required checks are read from the hand-made ruleset (`CodeQL`, `Gitleaks`, `Validation pipeline complete`). `CodeQL` is published on pull request heads, not on pushes to `main`, so take the head SHA of the trunk pull request: `gh pr view <trunk PR> --repo quokkify/ci-kit --json headRefOid --jq .headRefOid`. Confirm: `gh api "repos/quokkify/ci-kit/commits/<sha>/check-runs?per_page=100" --jq '[.check_runs[].name] | unique'` contains all three. Stop otherwise.
3. **Dry run.** `python scripts/migrate_release_flow.py --repo quokkify/ci-kit --checks-revision <sha> --close-release-please --report ../ci-kit-migration.json` (the report outside the checkout). It must exit 3 and print these steps in this order (the read-only part of `ruleset-main` runs first but prints no step of its own): `branch-filters` done (`21 workflows run on dev` when this plan was written; the count follows the files on `main`); `release-please` done, or would-change naming the pull request and branches it will close and delete; `ruleset-main` would-change `ci-kit/flow/main: create`; `dev-branch` would-change `create dev at <main sha>`; `ruleset-dev` would-change `ci-kit/flow/dev: create`; `settings` would-change `set allow_auto_merge, allow_merge_commit, merge_commit_message, merge_commit_title` (ci-kit is squash-only today, and its `merge_commit_message` `PR_TITLE` becomes `PR_BODY`); `default-branch` would-change; `ruleset-release` and `ruleset-tags` would-change; `legacy-ruleset` would-change `disable ruleset 20110266 (main)`; `retarget` done or would-change listing only open feature, Renovate and template-update pull requests; `flow-pr` pending `main carries .ci/modules/release.yml (no Copier answers) and still has .github/release-please/: git rm -r .github/release-please/`; `next` pending. Stop on exit 2, on a different step order, or on a retarget list that names a `release/*` or `back-merge/*` head. The dry run does not print the check lists; step 4 reads them back.
4. **Apply. [settings]** The same command with `--apply`. Expected: exit 3; every step `changed` or `done` except `flow-pr` and `next` (pending). What each step leaves:

   | Step | Changes | Undone by `--rollback` |
   |---|---|---|
   | `release-please` | closes the Release Please pull request, deletes its branches | **[not undone]** |
   | `ruleset-main`, `ruleset-dev`, `ruleset-release` | create three active flow rulesets | disabled, not deleted |
   | `dev-branch` | creates `dev` at `main` | **[not undone]**: `dev` stays |
   | `settings` | merge settings of 5.4 | restored with `--settings-from` |
   | `default-branch` | `dev` | back to `main` |
   | `ruleset-tags` | creates `ci-kit/flow/tags` | **[not undone]**: it stays, right under either flow |
   | `legacy-ruleset` | disables ruleset `main` | re-enabled |
   | `retarget` | open pull requests into `main` → `dev` | moved back to `main` |

   Paste `../ci-kit-migration.json` into the phase-5 pull request as a comment: its `settings_before` is the only record of the old merge settings. Read back: the default branch is `dev`; the rulesets list shows four `ci-kit/flow/*` rulesets `active` and `main` `disabled`; `gh api repos/quokkify/ci-kit/rulesets/<id of ci-kit/flow/main> --jq '.rules[] | select(.type == "required_status_checks") | .parameters'` lists exactly `CodeQL`, `Gitleaks`, `Validation pipeline complete` and `Release guard / verify` with `strict_required_status_checks_policy: true`, and the same read for `ci-kit/flow/dev` lists the three without the guard and with `false`. Stop and roll back (Part C) on any difference.
5. **Flow pull request into `dev`.** From `dev`: branch `chore/drop-own-release-please`, `git rm -r .github/release-please/`, commit and open a pull request into `dev` titled `chore: remove ci-kit's own Release Please configuration`. Its body says it is runbook step 7 of design 5.8. Squash-merge it after the required checks pass. Stop if any check fails: Task 2 promised that nothing reads these files.
6. **Re-run the dry run.** The command of step 3 without `--close-release-please`. Expected: exit 0; every step `done`; `flow-pr` reads `dev carries .ci/modules/release.yml (no Copier answers)`; `next` done.
7. **Doctor.** `PYTHONPATH=tools python -m ci_kit.cli release doctor --repository quokkify/ci-kit`. Expected: exit 0; every check `ok`, except two `warn` lines that last until the first release pull request: `release app` (the token cannot list the installation's repositories and the App has opened no pull request here yet) and `published contexts` (the guard). Stop on any `fail` or `unknown`.
8. **Dry-run cut.** `gh workflow run Release --repo quokkify/ci-kit --ref dev -f dry-run=true`, then `gh run watch` on it. The job summary shows a version above 4.5.2 (patch unless a `feat` or breaking commit is listed), a commit list that starts after `v4.5.2` and includes the flow pull request, and rendered notes. Stop if the list holds a commit that 4.5.2 released or the version is not above 4.5.2.

# Part C — The first new-flow release and the exit gate

1. **Cut.** `gh workflow run Release --repo quokkify/ci-kit --ref dev`. Expected: branch `release/X.Y.Z` whose tip is `chore(release): X.Y.Z` by the release App; pull request `Release X.Y.Z` into `main` with the notes block; checks `Release guard / verify`, `CodeQL`, `Gitleaks` and `Validation pipeline complete` green.
2. **Review and merge.** Read the notes in the pull request. Merge with a merge commit (the only method `ci-kit/flow/main` allows).
3. **Watch the Release run on `main`.** `verify-release` logs that it waited for `validate-toolkit.yml` and `codeql.yml` push runs for the merge SHA, then succeeds; `tag-release` reports `released=true`; `fleet-update` and `back-merge` start side by side.
4. **Back-merge.** `back-merge/vX.Y.Z` holds the release commit plus `chore(release): back-merge X.Y.Z`; pull request `Back-merge release X.Y.Z` into `dev` with auto-merge armed (method merge); it merges after its checks, without a person.
5. **Fleet.** The fleet job opens or updates `automation/copier-template-update` pull requests in `gh-pages-subdir-action`, `skills` and `q4j`. The job may end red on the two repositories its token cannot reach; that is not this gate. Merging the pilots' pull requests follows once their checks pass; it is not part of the gate.

**Exit gate.** Every item is an observable fact; record each with its evidence (a command and its output, or a link) in the phase-5 pull request.

- [ ] 1. The tag is at the release merge: `git ls-remote origin refs/tags/vX.Y.Z` equals `gh pr view <release PR> --repo quokkify/ci-kit --json mergeCommit --jq .mergeCommit.oid`.
- [ ] 2. `gh api repos/quokkify/ci-kit/releases/latest --jq .tag_name` prints `vX.Y.Z`, and the body from `gh release view vX.Y.Z --repo quokkify/ci-kit --json body --jq .body` equals the `X.Y.Z` section of `CHANGELOG.md` at the tag.
- [ ] 3. The Release run's `verify-release` succeeded after waiting, not with `Not a release merge`.
- [ ] 4. In each pilot, `gh pr list --repo quokkify/<pilot> --head automation/copier-template-update --json number,url` names an open pull request, and `gh api "repos/quokkify/<pilot>/contents/.copier-answers.core.yml?ref=automation/copier-template-update" --jq .content | base64 -d` contains `_commit: vX.Y.Z`.
- [ ] 5. The back-merge merged by itself, after its own checks: `gh pr view <back-merge PR> --json mergedBy,mergedAt,headRefOid,commits` shows the release App's bot as `mergedBy`; the head is the `chore(release): back-merge X.Y.Z` commit; the `Validate toolkit` pull request run for that head completed with success before `mergedAt` (`gh run list --repo quokkify/ci-kit --commit <headRefOid> --json name,event,conclusion,updatedAt`).
- [ ] 6. `git fetch origin && git merge-base --is-ancestor vX.Y.Z origin/dev` exits 0, and a `Validate toolkit` push run exists on `dev` for the back-merge's merge commit.
- [ ] 7. `doctor` as in Part B step 7 exits 0 with every check `ok`: `published contexts` names the release pull request, and `release app` names a pull request the App opened.
- [ ] 8. A dry-run cut on `dev` after the back-merge lists none of `chore(release): X.Y.Z`, `chore(release): back-merge X.Y.Z`, `Release X.Y.Z (#N)`, `Back-merge release X.Y.Z (#N)`, or it ends with `nothing to release`.

**Rollback.** Use it when the flow cannot release ci-kit. A defect in a release is rolled forward through a hotfix instead (5.6).

The merge settings are restored in a second pass on purpose. The rollback does not stop at a `pending` step (`_run_steps` stops only on a refusal), so a first pass with `--settings-from` would restore `allow_merge_commit: false` right after `merge-dev` opens its pull request, and the `dev → main` pull request could then only be squashed. Without `--settings-from`, `settings` reports `pending` ("pass --settings-from <forward report> to restore them") and refuses nothing.

1. Dry run, without `--settings-from`: `python scripts/migrate_release_flow.py --repo quokkify/ci-kit --rollback --report ../ci-kit-rollback.json`. It exits 3 and reads: `legacy-ruleset` re-enables ruleset `20110266 (main)`; `default-branch` → `main`; `flow-rulesets` disables `dev`, `main`, `release`; `retarget`; `merge-dev` would-change; `settings` pending; `manual` pending.
2. **[settings]** The same with `--apply`. `merge-dev` opens `dev → main`; merge it with a merge commit (still allowed: the settings are untouched). Then run `--apply --settings-from ../ci-kit-migration.json`: `merge-dev` done, `settings` changed (restores `allow_merge_commit: false` and the rest of `settings_before`), `manual` pending (Task 4).
3. Open one pull request into `main` that reverts the trunk pull request and the flow pull request (`git revert` of both squash commits). If a new-flow release happened, set `.github/release-please/manifest.json` to `{".": "X.Y.Z"}` of the latest tag in the same pull request, so Release Please continues from it. Merge it.
4. Run the rollback once more with `--apply --settings-from ../ci-kit-migration.json`: exit 0, `settings` done, `manual` done. Left behind by design: `dev`, three disabled flow rulesets, `ci-kit/flow/tags`, the closed Release Please pull request and its deleted branches, and every new-flow tag.
