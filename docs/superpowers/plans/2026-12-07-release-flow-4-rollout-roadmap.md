# Release Flow Rollout Roadmap (phases 4–8)

**Goal:** Take the release flow from "merged in ci-kit" to "all 12 repositories release through `dev → release/X.Y.Z → main → back-merge`", with a rollback available until the last step.

**Spec:** `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md` (sections 5.2, 5.3, 5.8, 5.9 item 6, 5.10, 8)

**Depends on:** plans 1–3 merged into ci-kit `main`:

- `docs/superpowers/plans/2026-12-07-release-flow-1-engine-core.md`
- `docs/superpowers/plans/2026-12-07-release-flow-2-flow.md`
- `docs/superpowers/plans/2026-12-07-release-flow-3-branch-model-tooling.md`

Plan 1 is executed and merged first. Plans 2 and 3 follow in either order, one after the other: both extend `tools/ci_kit/cli.py` and the core docs template, and whichever lands second adds its subcommands to the existing `ci-kit release` group.

This document is a roadmap, not a task-by-task plan. Phases 4–8 change live repositories and depend on what the rehearsal finds, so each phase gets its own detailed plan when its entry gate is met. What is fixed here: the order, the gate between phases, what each phase must prove, and who acts.

## Rules for every phase

- Nothing in a phase starts before the previous phase's exit gate is met and recorded in the phase's PR or issue.
- Every change to a repository goes through a branch and a PR. Settings and rulesets change only through `scripts/migrate_release_flow.py` and `scripts/reconcile_ruleset.py`, first with their dry run, and the dry-run output is read before the real run.
- `main` is protected by `ci-kit/flow/main` before a repository's default branch moves (runbook step 3 before step 4). The script refuses otherwise; do not work around a refusal.
- One repository at a time. The next one starts after the previous one finished a real release and its back-merge merged by itself.
- A failed gate stops the rollout. The fix ships as a 4.5.x patch through the old flow (before phase 5) or through the new flow (after it).
- Rollback stays possible for every repository until v5.0.0: `scripts/migrate_release_flow.py --repo <owner>/<repo> --rollback`.

## Owner prerequisites

Needed before phase 4. Only the organization owner can do them.

1. **GitHub App.** Create an organization-owned App named `quokkify-release`, no webhook. Repository permissions: Contents read and write, Pull requests read and write, Workflows read and write, Metadata read. Install it on the 12 releasing repositories and on the sandbox repository only.
2. **Credentials.** Organization variable `RELEASE_APP_CLIENT_ID` (the App's Client ID) and organization secret `RELEASE_APP_PRIVATE_KEY`, both limited to the same repositories.
3. **Sandbox.** A throwaway public repository `quokkify/ci-kit-sandbox-release`.
4. **Maven Central snapshots.** Enable snapshot publishing for the `dev.quokkify` and `dev.quokkify.archgate` namespaces. Needed before q4j's pilot (phase 6), not before the rehearsal.

## Phase 4 — Ship 4.5.0 and rehearse

**Entry gate:** plans 1–3 merged; ci-kit's own validation green on `main`; `migrate_release_flow.py` dry run reads all 12 repositories without an error; the exit criterion of plan 1 on unexplained version-probe misses is met.

**Work:**

1. Release ci-kit 4.5.0 through the existing Release Please flow. It is additive: `release_flow` defaults to `release-please`, so the fleet update it triggers changes no behaviour. Confirm that on the pilots' fleet PRs before merging them.
2. Prepare the sandbox on `@v4.5.0`: render the template with `release_flow: branch`, run the migration script against it, run `ci-kit release doctor`.
3. Run the rehearsal scenarios below. Each is scripted so it can be repeated after a fix.

| # | Scenario | Passes when | Risk closed |
|---|---|---|---|
| 1 | Normal release: cut, merge the release PR, tag, back-merge | Tag and GitHub Release exist at the merge commit; the back-merge PR merges with no human action; a workflow run starts on `dev` for the back-merge push | R1, R5 |
| 2 | Guard required before any commit published it | `ci-kit/flow/main` accepts the `Release guard` context on creation | R2 |
| 3 | Fix before release: cherry-pick onto `release/X.Y.Z`, push | Notes refresh by themselves; the guard is red while they are stale and green after | — |
| 4 | Cancel and cut again | Same version is computed | — |
| 5 | Hotfix from `main`, including one that touches a workflow file | Notes and PR appear without a manual cut; the back-merge of a workflow change merges | R3 |
| 6 | Hotfix while a release is open | The guard demands `main` merged into the open release branch; notes re-render against the new tag | — |
| 7 | Feature PR aimed at `main` | Blocked by the guard | — |
| 8 | Squash attempt on a release PR | The squash button is unavailable | — |
| 9 | Back-merge with a conflict | The job fails red with the resolution comment; after the fix is pushed the PR merges by itself | — |
| 10 | Back-merge with a red check | The job fails red at the timeout; after the fix the PR merges by itself | — |
| 11 | Re-run of every job; double dispatch of the cut | No duplicate tag, release, PR or commit | — |
| 12 | Organization secret and variable readable from the public sandbox; the value of `RELEASE_APP_CLIENT_ID`, the App's Client ID, passed by the workflows to the token action's `client-id` input | The App token is minted. If it is not, check that the variable holds the Client ID, not the numeric App ID, and repeat | R4 |
| 13 | `evaluate` enforcement on a flow ruleset | Accepted on a public repository (the rehearsal measured it; this row first expected a refusal); the profiles do not use it and go from dry run to active | — |
| 14 | `merge_commit_title` and `squash_merge_commit_title` set through the API | Read back as `PR_TITLE` | R8 |

R6 (Maven Central accepts `dev-SNAPSHOT`) and R7 (hosted Renovate follows the default-branch switch and adopts retargeted PRs) cannot be shown in the sandbox. They are gates of phase 6.

**Known defect of the old flow:** the current enrichment path mis-attributes a Release Please bullet that ends with ", closes #N": the authored note lands under Internal changes and the raw bullet stays in New (seen in ci-kit 4.4.0). Releases through the old flow, 4.5.0 and every 4.5.x included, keep the defect until they move to the new renderer.

**Exit gate:** every scenario passes, or its fallback from section 8 of the spec is implemented, released as 4.5.x and the scenario repeated. The outcome of each risk R1–R5 and R8 is written into section 8 of the spec.

**Detailed plan:** written when the entry gate is met; it is mostly the rehearsal script.

## Phase 5 — ci-kit migrates itself

**Entry gate:** phase 4 exit gate.

**Work:**

1. One PR into ci-kit `main` (old flow): swap `.github/workflows/release.yml` for the shape in section 5.2 (local `uses: ./.github/workflows/release-*.yml`, `verify-release` kept, `verify-tag` removed, `fleet-update` unchanged in substance and not gating the back-merge); `scripts/verify_ci_gate.py` (`--release-merge --sha`, branch as a parameter); the `release_workflow_errors` contract in `scripts/validate.py` with its fixtures replaced one for one plus `invalid-secret-inherit.yml`; ci-kit's own declaration (`release_types` feat, fix, deps, perf, refactor, revert, chore; `bump_minor_pre_major: true`; no version files; no publish workflow); `docs/versioning.md`, `docs/modules.md`, `CONTRIBUTING.md`, `examples/release-*.yml`.
2. Runbook steps 2–9 for ci-kit itself.
3. The first new-flow ci-kit release, including a real fleet update.

**Exit gate:** the release is tagged at the merge commit; the fleet update reaches the pilots; the back-merge merges by itself; `doctor` is green for ci-kit.

**Rollback:** the script's `--rollback` plus a revert of the trunk PR.

**Detailed plan:** a full task-by-task plan (it is code with tests), written after phase 4 because the rehearsal can change the workflow shape.

## Phase 6 — Pilots

**Entry gate:** phase 5 exit gate.

Order: `gh-pages-subdir-action`, `skills`, `q4j`.

| Repository | Project-owned work in the flow PR | Proves |
|---|---|---|
| gh-pages-subdir-action | `version.txt` as a plain version file; `bump_minor_pre_major: false`; `ci.yml` branch filter | The flow on a repository with a version file and no publish; R7 |
| skills | `bump_minor_pre_major: false`; `pr-title.yml` and `renovate-config.yml` filters and the skip for `release/*` and `back-merge/*` heads; `docs.yml` stays on `main` | A title check next to App-authored PRs |
| q4j | `publish-maven-central.yml` rewritten to the publish contract; `build.gradle` default version `dev-SNAPSHOT`; filters in `test.yml`, `build.yml`, `lint.yml`, `pr-title.yml`, `project-contract.yml`; `release_types` adds `docs`, drops `chore` and `revert` | First publisher and first snapshot; R6; a back-merge that waits out a 34-minute check run |

**Exit gate:** one real release per pilot with a self-merged back-merge; q4j's release is on Maven Central and `dev.quokkify:*:dev-SNAPSHOT` resolves from the snapshot repository; Renovate opened or adopted a PR against `dev` in the first pilot.

**Detailed plans:** one short plan per pilot, written in that repository when its turn comes. q4j's is the only one with real design content (the publish workflow).

## Phase 7 — The rest of the fleet

**Entry gate:** phase 6 exit gate.

Order: `archgate`; then `allure-report-action`, `compose-health-check-action`, `renovate-presets`, `java-test-automation-template`, `car-service-platform`; then `path-of-exile-starter`; `marketdesk` last.

Repositories with work beyond branch filters:

- **archgate** — `publish.yml` to the contract (Maven Central and Plugin Portal; snapshots to Maven Central only); build logic publishes `dev-SNAPSHOT`; `version_files`: `version.txt` plain, `README.md` and `docs/configuration.md` annotated; `docs/releasing.md` and the release rule in `AGENTS.md` rewritten.
- **allure-report-action** — `publish.yml` resolves the PR base from the run instead of assuming the default branch.
- **car-service-platform** — confirm whether `main.yml` publishes anything; the nightly `test-pyramid-snapshot.yml` now runs on `dev`.
- **path-of-exile-starter** — `images.yml` to the contract; `:dev` image after `Tests` passes on `dev`.
- **marketdesk** — collapse three component versions into one `vX.Y.Z`; one `CHANGELOG.md`; `container-images.yml` to the contract with `vX.Y.Z` and `:dev` on all three images, promoted as a set; retire or adapt `changelog.yml`; baseline tag `v0.21.1` on the commit of `assets-v0.21.1`; the first dry-run cut is compared by hand with the three component changelogs; whatever deploys from the old tags changes in the same PR.

**Exit gate:** `ci-kit release doctor` green for all 12; each has made one real release; `fleet_health.py` shows no repository with `main` outside `dev`.

**Detailed plans:** one per repository that appears in the list above; the five filter-only repositories share one checklist.

## Phase 8 — v5.0.0 cleanup

**Entry gate:** phase 7 exit gate, and at least one further routine release in ci-kit and in one publisher after it. From this phase on, rollback to Release Please is no longer available.

**Work:** remove `release-please.yml`, the Release Please templates, the `release_mode` and `release_flow` answers, the shipped enrichment script, the Release Please code paths of the renderer and `tests/release_please_17_*.cjs`; drop the helper refresh from `copier-update.yml.jinja`; delete the disabled legacy rulesets in all 12 repositories.

**Exit gate:** the v5.0.0 fleet PR in every consumer is deletion-only; no behaviour changes on the breaking release.

**Detailed plan:** task-by-task, written at the entry gate.

## What can run in parallel

- The Renovate automerge change (its own plan in `renovate-presets`) is independent and can ship at any time. Its `automergeStrategy: squash` should be released before the first pilot, so dependency updates stay one commit on a `dev` that also accepts merge commits.
- Per-repository filter edits (runbook step 1) can be prepared for several repositories ahead of their turn: a branch filter naming `dev` is inert until `dev` exists.
- Everything else is sequential by design.
