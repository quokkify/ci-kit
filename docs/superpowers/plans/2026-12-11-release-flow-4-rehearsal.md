# Release Flow Phase 4 — Rehearsal Log

Phase 4 of the [rollout roadmap](2026-12-07-release-flow-4-rollout-roadmap.md): ship 4.5.0 and rehearse the `dev → release/X.Y.Z → main` flow in `quokkify/ci-kit-sandbox-release`. This file records what was run and what it showed, so a scenario can be repeated after a fix.

## Entry gate (2026-12-11)

| Item | Evidence |
|---|---|
| Plans 1–3 merged | #626, #630, #632 |
| Validation green on `main` | run on `d9681a0` |
| Dry run reads all 12 repositories | `python scripts/migrate_release_flow.py --repo quokkify/<name>` for each: no API error; every repository refuses at `branch-filters` until its template update lands |
| Plan 1 probe criterion | recorded as met in plan 1 |

## Releases

| Version | Why | Result |
|---|---|---|
| 4.5.0 | plans 1–3 | Published. The fleet update stopped at its third pilot: `Lint (Prettier)` failed on `docs/ci-kit.md`. |
| 4.5.1 | #633 | Published. The three pilots and the other eight repositories merged their template update; `main` of the pilots stayed green. The updater could not push to one repository outside the release fleet (no write access for its token); that repository is not part of this migration. |

A release pull request opened by the bot has its required checks waiting for approval. Closing and reopening it from a maintainer's account starts them.

## Defects found

| # | Found by | Defect | Fix |
|---|---|---|---|
| 1 | fleet update of 4.5.0, third pilot | The recovery table of the Releasing chapter fails `prettier --check` | #633: the table is exempt |
| 2 | Prettier over a branch-flow render | `.ci/modules/release.yml` in flow style fails `prettier --check` | #633: block style |
| 3 | first pull request of the sandbox | `ci / plan` reports `CIK-CORE-010` on a fresh branch-flow render with version files: key order differs between the first copy and the render from the answers file | #633: explicit keys, sorted scopes |
| 4 | first `--apply` of the migration | The `settings` step refuses with "readback differs" although the settings were applied: `GET /repos/{repo}` returns the old merge settings for 3 to 4 seconds after the `PATCH` | #635: bounded readback |
| 5 | restoring the sandbox's settings by hand | GitHub rejects `squash_merge_commit_title: COMMIT_OR_PR_TITLE` without `squash_merge_commit_message`, so a rollback could not restore GitHub's defaults | #635: the report records the message; title and message travel together |

## Sandbox

`quokkify/ci-kit-sandbox-release`, public, rendered from `v4.5.1`: `core` and `release` with `release_flow: branch` and one plain version file, `version.txt`.

```bash
export GH_TOKEN=...   # an administrator's token
python scripts/migrate_release_flow.py --repo quokkify/ci-kit-sandbox-release \
  --check "ci / gate" --checks-revision <sha of main>            # plan
python scripts/migrate_release_flow.py --repo quokkify/ci-kit-sandbox-release \
  --check "ci / gate" --checks-revision <sha of main> --apply --report sandbox.json
ci-kit release doctor --repository quokkify/ci-kit-sandbox-release
```

The dry run refuses until the named check is published for the given commit; right after a merge that takes a few minutes. With #635 the apply ends with every step `done` or `changed`. The doctor then reports `ok` for the default branch, the settings, the four rulesets, the required checks, the release answers and the ancestry, and `fail` for the release App, which does not exist yet.

## Rollback and second forward run

A fleet repository has a hand-made ruleset on its default branch; the sandbox had none, so the rollback refused: "no ruleset to re-enable: main would be left with no pull-request rule". A disabled copy of a fleet ruleset (target `~DEFAULT_BRANCH`, required check `ci / gate`) stood in for it.

```bash
python scripts/migrate_release_flow.py --repo quokkify/ci-kit-sandbox-release --rollback \
  --legacy-ruleset <id> --settings-from sandbox.json            # plan, then the same with --apply
```

| Step | Outcome |
|---|---|
| `legacy-ruleset` | re-enabled before anything else |
| `default-branch` | back to `main` |
| `flow-rulesets` | `dev`, `main` and `release` disabled through an enforcement-only update; `tags` stays active |
| `merge-dev` | opened the `dev → main` pull request and stayed `pending` until it was merged with a merge commit; the next run read `done` |
| `settings` | restored from the report, squash title and message together |
| `manual` | stays `pending` by design (exit status 3) |

The second forward run needs no `--check`: it reads the required checks from the hand-made ruleset and disables that ruleset in its `legacy-ruleset` step. It refuses while a `dev` branch left over from the rollback lacks commits of `main`; deleting that branch lets the run create it again. The doctor's result is the same as after the first run.

## The engine against GitHub, without the App

The four commands were run on a maintainer's machine with a maintainer's token, in the order the workflow runs them. This checks the engine against the real API; it does not replace scenarios 1 to 6, which need the App's identity and the workflow's own jobs.

| Command | Outcome |
|---|---|
| `release cut --dry-run` on `dev` | version `0.1.0` and the notes, nothing written |
| `release cut` | `release/0.1.0` with one commit `chore(release): 0.1.0` (`CHANGELOG.md`, `version.txt`); pull request `Release 0.1.0` into `main` with the checklist and the notes |
| checks of the release pull request | `Release guard / verify`, `ci / gate` and `PR contract` green; merge state clean |
| `release tag --sha <merge commit>` | tag `v0.1.0` on the merge commit; GitHub Release `v0.1.0` with the notes, marked latest |
| `release back-merge` | pull request `Back-merge release 0.1.0` into `dev`, merged by the command with a merge commit once its checks passed; `back-merge/v0.1.0` and `release/0.1.0` are gone; `main` is an ancestor of `dev` |
| `release cut --dry-run` again | "nothing to release since v0.1.0", exit status 3 |

Three things worth knowing came out of it:

- **A rollback hides `dev`'s commits from the next forward run.** The rollback had merged `dev` into `main` with a merge commit. The first dry-run cut after the second forward run listed that pull request as one `chore` entry and left the feature out. With a commit override in that pull request's body the cut listed the feature under "New". The rollback section of the design (5.8, step 6) now says so.
- **A release note runs to the next level-2 heading.** A pull request whose `## Release note` is its last section publishes everything below it, a signature included. Put a reviewer section between the note and anything that must stay out of the release.
- **The GitHub Release reports the default branch as its target.** The release is created for an existing tag without a target, so `target_commitish` reads `dev`. The tag itself points at the merge commit on `main`; nothing reads the field.

## Prepared ahead of the phases

The roadmap lets two things run beside the phases; both are done.

**Runbook step 1, the project's own branch filters.** A dry run of the migration refused five repositories at `branch-filters` because workflows they own ran for pull requests into `main` only. Nine repositories got one `ci(workflows)` pull request each, merged after its checks: skills #196, q4j #960, compose-health-check-action #149, car-service-platform #307, marketdesk #546, allure-report-action #210, renovate-presets #88, java-test-automation-template #82, path-of-exile-starter #1206. Verification workflows now also run on pushes to `dev`. The four title checks (`pr-title.yml` in skills, q4j, car-service-platform and marketdesk) skip pull requests whose head is `release/*` or `back-merge/*` in the same repository, since the automation titles those `Release X.Y.Z` and `Back-merge release X.Y.Z`. After the merges the dry run reads `branch-filters: done` in all eleven repositories; what it still refuses is the required check that a fresh commit on `main` has not published yet (`--checks-revision` with the head of a recent pull request).

Left for each repository's own flow pull request, as the roadmap lists them:

| Repository | Workflow | Why it waits |
|---|---|---|
| gh-pages-subdir-action | `ci.yml` | Its lint job validates the Release Please configuration against the target branch; those steps go with `.github/release-please/`. |
| allure-report-action | `publish.yml` | Looks up pull requests by the default branch as base, rejects any other base and checks out the default branch as trusted code. |
| car-service-platform | `test-pyramid-snapshot.yml` | Checks out `main` and opens its pull request against `main`. `main.yml` publishes nothing: it builds and verifies, and now runs on `dev` too. |
| path-of-exile-starter | `images.yml` | `workflow_run` on `main`; becomes the publish contract. |
| marketdesk | `container-images.yml` (push side), `changelog.yml` | Tags and promotion per component; one version comes with the flow pull request. |
| q4j | `publish-maven-central.yml` | Rewritten to the publish contract. |

**ci-kit's own Renovate pins.** #638 moves the three shared presets to v0.7.0. Renovate does not track these pins in this repository, so the update had to be made by hand.

## Assumptions settled

| Assumption | Outcome |
|---|---|
| Readback shape of the tags ruleset's `update` rule | `{"type": "update"}` with no parameters. The doctor's comparison by flag accepts it. |
| Name of the guard's check | `Release guard / verify`, as the `main` profile requires. |
| A ruleset update with an enforcement-only body | Accepted: `PUT` with only `enforcement` changes the mode and keeps conditions and rules. |
| A required check nobody has published yet | Accepted on creation of a ruleset. |
| `user/installations/{id}/repositories` for the operator's login | Open: needs the release App. |

## Scenarios

| # | Scenario | Status | Evidence |
|---|---|---|---|
| 2 | Guard required before any commit published it | Passed | A ruleset requiring a context that was never published is created without an error; `ci-kit/flow/main` requires `Release guard / verify` and `ci / gate`. |
| 7 | Feature PR aimed at `main` | Passed | The guard fails with `CIK-REL-006`; with the rulesets active GitHub refuses the merge, as a merge commit and as a squash. |
| — | Feature PR into `dev` | Passed | Squash merge works once `ci / gate` is green; a rebase merge is refused ("Rebase merges are not allowed on this repository"). |
| 8 | Squash on a release pull request | Passed | With every required check green GitHub refuses the squash ("Squash merges are not allowed on this repository"; the repository itself allows squash, the `main` ruleset does not); the merge commit goes through. |
| 13 | `evaluate` enforcement on a flow ruleset | Differs from the expectation | GitHub accepted `evaluate` on this public repository of a free organization. The profiles do not use it; nothing in the tooling depends on a refusal. |
| 14 | Merge and squash commit titles through the API | Passed | Both read back as `PR_TITLE`. |

Scenarios 1, 3–6 and 9–12 need the release App: every job of the flow that writes mints its token first, a cut with `dry-run: true` included. On the sandbox the `tag-release` job fails at `Mint release token` with "The 'client-id' input must be set to a non-empty string", the failure the recovery table of the Releasing chapter describes.
