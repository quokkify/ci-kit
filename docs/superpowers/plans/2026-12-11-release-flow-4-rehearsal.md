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
| 4.5.0 | plans 1–3 | Published. The fleet update stopped at its third pilot: `Lint (Prettier)` failed on `docs/ci-kit.md` (#633). |
| 4.5.1 | #633 | See below. |

## Defects found

| # | Found by | Defect | Fix |
|---|---|---|---|
| 1 | fleet update of 4.5.0, third pilot | The recovery table of the Releasing chapter fails `prettier --check` | #633: the table is exempt |
| 2 | Prettier over a branch-flow render | `.ci/modules/release.yml` in flow style fails `prettier --check` | #633: block style |
| 3 | first pull request of the sandbox | `ci / plan` reports `CIK-CORE-010` on a fresh branch-flow render with version files: key order differs between the first copy and the render from the answers file | #633: explicit keys, sorted scopes |

## Scenarios

| # | Scenario | Status | Evidence |
|---|---|---|---|
| 7 | Feature PR aimed at `main` | Passed before the rulesets exist: the guard job fails with `CIK-REL-006` | sandbox pull request 1, check `Release guard / verify` |

The check is published under the name `Release guard / verify`, the name the `main` profile requires.
