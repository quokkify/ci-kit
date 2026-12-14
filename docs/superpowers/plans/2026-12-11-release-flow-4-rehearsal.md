# Release Flow Phase 4 — Rehearsal Log

Phase 4 of the [rollout roadmap](2026-12-07-release-flow-4-rollout-roadmap.md): ship 4.5.0 and rehearse the `dev → release/X.Y.Z → main` flow in `quokkify/ci-kit-sandbox-release`. This file records what was run and what it showed, so a scenario can be repeated after a fix.

## Entry gate (2026-12-11)

| Item | Evidence |
|---|---|
| Plans 1–3 merged | #626, #630, #632 |
| Validation green on `main` | run on `d9681a0` |
| Dry run reads all 12 repositories (ci-kit and its eleven consumers) | `python scripts/migrate_release_flow.py --repo quokkify/<name>` for each: no API error; every repository refuses at `branch-filters` until its template update lands |
| Plan 1 probe criterion | recorded as met in plan 1 |

## Releases

| Version | Why | Result |
|---|---|---|
| 4.5.0 | plans 1–3 | Published. The fleet update stopped at its third pilot: `Lint (Prettier)` failed on `docs/ci-kit.md`. |
| 4.5.1 | #633 | Published. The three pilots and the other eight repositories merged their template update; `main` of the pilots stayed green. The updater could not push to one repository outside the release fleet (no write access for its token); that repository is not part of this migration. |
| 4.5.2 | #635, #644, #645 | Published. The three pilots merged their template update first and their `main` stayed green; the other eight followed. The updater again could not push to the one repository outside the release fleet, so its own merge step was skipped and the pull requests were merged by hand. |

A release pull request opened by the bot has its required checks waiting for approval. Closing and reopening it from a maintainer's account starts them.

## Defects found

| # | Found by | Defect | Fix |
|---|---|---|---|
| 1 | fleet update of 4.5.0, third pilot | The recovery table of the Releasing chapter fails `prettier --check` | #633: the table is exempt |
| 2 | Prettier over a branch-flow render | `.ci/modules/release.yml` in flow style fails `prettier --check` | #633: block style |
| 3 | first pull request of the sandbox | `ci / plan` reports `CIK-CORE-010` on a fresh branch-flow render with version files: key order differs between the first copy and the render from the answers file | #633: explicit keys, sorted scopes |
| 4 | first `--apply` of the migration | The `settings` step refuses with "readback differs" although the settings were applied: `GET /repos/{repo}` returns the old merge settings for 3 to 4 seconds after the `PATCH` | #635: bounded readback |
| 5 | restoring the sandbox's settings by hand | GitHub rejects `squash_merge_commit_title: COMMIT_OR_PR_TITLE` without `squash_merge_commit_message`, so a rollback could not restore GitHub's defaults | #635: the report records the message; title and message travel together |
| 6 | scenario 10 | A back-merge pull request merges before its own checks have run: its head is the release commit, which already carries the green checks of the push to `main` | #644: the branch starts with a marker commit `chore(release): back-merge X.Y.Z` |
| 7 | `doctor` on the sandbox with the App installed | `release app` is `unknown` and `doctor` exits 1 for every repository of a selected-repositories installation: GitHub refuses the installation's repository list to a personal login | #645: a pull request opened by the App stands in (`ok`, marked as not verified); none yet is a `warn` |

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

The dry run refuses until the named check is published for the given commit; right after a merge that takes a few minutes. With #635 the apply ends with every step `done` or `changed`. The doctor then reports `ok` for the default branch, the settings, the four rulesets, the required checks, the release answers and the ancestry, and `fail` for the release App, which did not exist at that time.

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

**Runbook step 1, the project's own branch filters.** A dry run of the migration refused five repositories at `branch-filters` because workflows they own ran for pull requests into `main` only. Nine repositories got one `ci(workflows)` pull request each (the five, and four more that needed `dev` in a push filter or an exception in a title check), merged after its checks: skills #196, q4j #960, compose-health-check-action #149, car-service-platform #307, marketdesk #546, allure-report-action #210, renovate-presets #88, java-test-automation-template #82, path-of-exile-starter #1206. Verification workflows now also run on pushes to `dev`. The four title checks (`pr-title.yml` in skills, q4j, car-service-platform and marketdesk) skip pull requests whose head is `release/*` or `back-merge/*` in the same repository, since the automation titles those `Release X.Y.Z` and `Back-merge release X.Y.Z`. After the merges the dry run reads `branch-filters: done` in all eleven consumers; what it still refuses is the required check that a fresh commit on `main` has not published yet (`--checks-revision` with the head of a recent pull request).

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
| `user/installations/{id}/repositories` for the operator's login | Refused with 403 for a `gh` login, for reading and for adding a repository. Repositories are added to the installation in the organization's settings. The doctor reported `release app` as `unknown` and exited 1 (defect 7). |

## Scenarios

| # | Scenario | Status | Evidence |
|---|---|---|---|
| 2 | Guard required before any commit published it | Passed | A ruleset requiring a context that was never published is created without an error; `ci-kit/flow/main` requires `Release guard / verify` and `ci / gate`. |
| 7 | Feature PR aimed at `main` | Passed | The guard fails with `CIK-REL-006`; with the rulesets active GitHub refuses the merge, as a merge commit and as a squash. |
| — | Feature PR into `dev` | Passed | Squash merge works once `ci / gate` is green; a rebase merge is refused ("Rebase merges are not allowed on this repository"). |
| 8 | Squash on a release pull request | Passed | With every required check green GitHub refuses the squash with "Squash merges are not allowed on this repository": the repository's settings allow squash, the `main` ruleset does not. The merge commit goes through. |
| 13 | `evaluate` enforcement on a flow ruleset | Differs from the expectation | GitHub accepted `evaluate` on this public repository of a free organization. The profiles do not use it; nothing in the tooling depends on a refusal. |
| 14 | Merge and squash commit titles through the API | Passed | Both read back as `PR_TITLE`. |
| 12 | Secret and variable readable from the public sandbox; Client ID passed to `client-id` | Passed | A cut with `dry-run: true` mints the App token and reports version 0.2.0; every later job mints its own. |
| 1 | Normal release | Passed | Release 0.2.0: the App opens `Release 0.2.0`; after the merge the tag `v0.2.0` and the GitHub Release (authored by the App) sit on the merge commit; `Back-merge release 0.2.0` is opened and merged by the App 21 seconds later with no human action; `Validate` starts on `dev` for the back-merge push (R1, R5). |
| 11 | Re-run of every job; double dispatch of the cut | Passed | The second of two cuts dispatched together fails with `CIK-REL-002` and the link of the open release. A re-run of the release run on `main` succeeds and creates nothing. A re-run of the cut after the release fails with "nothing to release since v0.2.0". Tags, releases, pull requests and commits are not duplicated. |
| 3 | Fix before release | Passed | A fix merged into `dev` and cherry-picked with `-x` onto `release/0.2.0`: the guard fails on the pushed commit with `CIK-REL-008`, the refresh job commits `chore(release): refresh 0.2.0` and updates the notes in the pull request, the guard passes on that commit. |
| 4 | Cancel and cut again | Passed | Pull request closed, branch deleted, next cut computes 0.2.0 again and lists the fix. |
| 5 | Hotfix from `main` that touches a workflow file | Passed | `release/0.2.1` made by hand from `main` with a new workflow file: the refresh job writes the notes and opens `Release 0.2.1`; after the merge the App merges the back-merge, workflow file included (R3: with the Workflows permission the merge works; the rehearsal did not try without it). |
| 10 | Back-merge with a red check | Passed on the repeat with 4.5.2 | First run, on 4.5.1: failed. `Back-merge release 0.2.1` merged 4 seconds after it was opened; its own `ci / gate` failed 48 seconds later and `dev` was left red (defect 6). Repeat on 4.5.2 with release 0.4.1: the pull request stays open with a red `ci / gate` and auto-merge armed, `dev` stays green, and the job fails after 45 minutes with `CIK-REL-014`. A fix pushed to `back-merge/v0.4.1` turns the check green and the App merges the pull request 3 seconds later. |
| 9 | Back-merge with a conflict | Passed | Hotfix 0.2.2 changes a line that `dev` changed too: the job fails with `CIK-REL-013`, the pull request carries the resolution steps, auto-merge stays armed. After the resolution is pushed the pull request merges itself, 2 seconds after its own `ci / gate` turned green. |
| 6 | Hotfix while a release is open | Passed | With `Release 0.3.0` open and 0.2.2 released, a re-run of the guard fails with `CIK-REL-007`. After `main` is merged into `release/0.3.0` (the hotfix section placed on top by hand) the refresh job renders the notes against `v0.2.2` and puts the 0.3.0 section back on top. |

## The flow through the App (2026-12-14)

The App `quokkify-release` exists since 2026-12-14 with the four permissions of the roadmap and no webhook. It is installed on the twelve releasing repositories (ci-kit and its eleven consumers) and the sandbox; the organization variable and secret are limited to the same thirteen. The sandbox released 0.2.0, 0.2.1, 0.2.2 and 0.3.0 through its own `Release` workflow at `@v4.5.1`.

**Defect 6 in detail.** Required status checks belong to a commit, not to a pull request. `back-merge/vX.Y.Z` is created at the release commit, and the push to `main` has already run the same workflows on it. For 0.2.1 the push run published `ci / gate` as green at 11:14:38; the back-merge pull request opened at 11:14:40, auto-merge was armed at 11:14:41 and GitHub merged at 11:14:44. The pull request's own run, on the merge with `dev`, started at 11:14:46 and failed at 11:15:32. The same order of events shows on 0.2.0, where the result happened to be green. The red check came from a change that is valid on each branch and invalid together: the hotfix added a caller of a reusable workflow that `dev` had removed. The back-merge of 0.2.2, whose head was a resolution commit of its own, waited for its checks as designed.

Two more observations, neither a defect:

- **A hand edit of `release.yml` is refused.** A hotfix that changed the rendered workflow (to shorten the back-merge wait) failed `ci / plan` with `CIK-CORE-010`. The wait stays at the template's default in every repository.
- **After a hotfix that conflicts with an open release, the next back-merge needs the conflict steps once.** `dev` (through the back-merge of the hotfix) and the release branch (through the merge of `main`) each resolve the same conflict, which leaves two merge bases. `git merge` joins them without a conflict, but GitHub reports the pull request as conflicting, so the job fails with `CIK-REL-013`. Running the four commands from the comment, with nothing to resolve, lets the pull request merge itself. Seen on `Back-merge release 0.3.0`.

## The repeat with 4.5.2 (2026-12-14)

4.5.2 carries the fixes of defects 6 and 7 (#644, #645). The sandbox took the template update by hand: its own update workflow refuses to push workflow-file changes with the Actions token (`CIK-CORE-031`), as designed. It then released 0.4.0 and 0.4.1 at `@v4.5.2`.

| Observation | Evidence |
|---|---|
| A normal back-merge waits for its own checks | `Back-merge release 0.4.0`: the push run on `main` published `ci / gate` at 12:48:08; the pull request opened at 12:48:12 with the head `chore(release): back-merge 0.4.0`, a commit signed for the App whose only parent is the release merge; its own `ci / gate` finished at 12:49:41 and the App merged at 12:49:44. |
| A red back-merge is held (scenario 10) | `Back-merge release 0.4.1`: opened at 12:54:09, `ci / gate` failed on its head, state blocked with auto-merge armed; the job ended at 13:39:14 with `CIK-REL-014 … was not merged within 45 minutes; auto-merge stays armed`. The fix was pushed at 13:39:57, `ci / gate` passed at 13:41:23, the App merged at 13:41:26. |
| The marker stays out of the next release | A dry-run cut after both releases computes 0.4.2 from one commit, the pull request merged into `dev` after 0.4.0. No marker, back-merge, release or hotfix commit is listed. |
| The tag job's check of the merge commit (R5) | `tag-release` succeeded for 0.2.0, 0.2.1, 0.2.2, 0.3.0, 0.4.0 and 0.4.1. The command compares the merge commit's second parent and tree with the release pull request's head and refuses with `CIK-REL-011` otherwise. |
| `doctor` is green for the operator | Exit 0, every check `ok`; `release app` reads "selected repositories, not verified: this token cannot list them; quokkify-release opened pull request #20 here". |

**Phase 4 exit gate.** Scenarios 1 to 12 and 14 passed; scenario 10 on its repeat, after the fix was released as 4.5.2. Scenario 13 behaved differently from the roadmap's first expectation, with no effect on the profiles; the roadmap row is corrected. The outcomes of R1 to R5 and R8 are in section 8 of the design; R3 is recorded as open by choice (the App keeps the Workflows permission, and the rehearsal did not try without it). The gate is met.
