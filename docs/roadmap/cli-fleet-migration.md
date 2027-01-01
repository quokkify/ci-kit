# Moving the fleet from Copier to the TypeScript CLI

Proposed operator playbook. It applies only if the owner decides to replace Copier, which is [still open](../superpowers/plans/2026-12-16-cli-next-steps-roadmap.md#t5--decide-on-copier-and-plan). The commands in [fleet health](../fleet-health.md) describe today's updater. The CLI migration, ownership checks and new presets below are future work. Keep the existing Python runtime and reusable workflow contracts available throughout the transition.

## Inventory before writing

1. Run the existing fleet dry run with `--include-health` and save both reports. For each repository record the default SHA, active automation PRs, required checks and their providers, module sources and individual revisions. Record declaration-only installations separately. For example, ci-kit carries a release declaration without release answers.
2. Compare [module answers](../modules.md), tracked files, `.ci/modules/*.yml` and the old template rendered at each recorded revision. Include project-owned callers. The [fleet updater](../../scripts/update_copier_fleet.py) also rewrites toolkit references outside module templates. Record local differences and the owner of every proposed change.
3. Block import on unsafe, unknown or foreign answers, unresolved legacy ownership (`CIK-CORE-030`), unsupported release answers (`CIK-REL-016`) or missing baseline revisions. Resolve these separately. Never execute consumer tasks during inventory.

## Assign one writer per path

A repository can mix the following modes. Keep Copier responsible for untouched modules until their handoff. Retain the mode, preset revision and a reproducible copy of the previous render for each transferred path. A digest can verify the baseline. The merge needs its contents. See [ADR 05](../decisions/cli-platform.md#current-decisions).

| Mode | First adoption | Next update |
| --- | --- | --- |
| `managed` | Create a missing output or explicitly adopt a reviewed match. | Three-way merge the previous render, current file and proposed render. Preserve independent edits. Report overlapping edits or unexpected removal. |
| `scaffold` | Seed an absent file once. Preserve an existing file. | The repository owns it, including later deletion. |
| `disabled` | Leave all paths untouched. | Never create, rewrite or prune. |

**Scaffold deletion differs today.** The proposed mode above honors later deletion. In S4, Copier recreated a deleted README on update because [`_skip_if_exists`](../../copier.yml) protects an existing file only. The control without that rule kept it deleted. The same skip list includes `.github/renovate.json` and the PR template. S4 tested README deletion only.

Start with repository-owned component declarations for Java, Python, Node and Docker. Preserve component IDs, build commands and artifact paths. Scaffold README and PR text. Consider managing thin core callers and labels first. Review security check names, Allure assets and release permissions separately before transferring those modules. Preserve custom workflows as repository-owned. A mode change alone never authorizes deletion.

**Conflict procedure.** Compare the old render, current file and proposed render. For example, if a local validation job is absent from the preset, extract it into a project workflow with equivalent gating or keep the caller repository-owned. Show the three revisions and affected paths in the report. Stop that repository before applying any files or opening a PR. Treat [Copier rejects](https://copier.readthedocs.io/en/stable/updating/), competing writers and changed base SHAs the same way. Resolve through review, then plan again from the new base.

## Separate rendering from dependency updates

The [Renovate template](../../modules/renovate/template/.github/renovate.json.jinja) extends presets from `quokkify/renovate-presets` by default and adds Python and pip matchers. Inventory those alongside any local rules. The [ci-kit default preset](../../renovate/default.json) also matches workflow references.

- Introduce a separate opt-in preset for each new update policy. Leave shared defaults unchanged. List affected repositories in the draft infrastructure PR. Use a [tagged preset reference](https://docs.renovatebot.com/config-presets/) such as `github>owner/repo//path/name#1.2.3` after verifying that release exists.
- Let Renovate propose version changes to repository-owned inputs. Let the pinned CLI render managed outputs from those inputs in the same reviewed change. Exclude managed outputs from competing managers. Preserve local rules and verify with a Renovate dry run that each intended dependency yields one proposal and unrelated files yield none.
- Prove a single version bump can regenerate the expected diff and pass a second render with no changes. Keep automatic merging off during migration.

## Pilot and expand

1. **Shadow.** Render both paths from the same commit in isolated directories. Compare triggers, permissions, secret forwarding, workflow pins, required job names, component matrix, reporting and release behavior. Keep the diff, input revisions and explanations for every intentional change. Exercise edited, missing and disabled paths as well as a clean second run.
2. **Canary.** Select one consenting, low-risk repository outside the existing pilot set. Pause outstanding update PRs and exclude it from Copier writes, including manual dispatch. For mixed ownership, require both the central updater and the consumer's `copier-update.yml` to respect the path boundary before resuming either. Until then keep Copier writes paused for that repository. Transfer one module per reviewed PR. Remove its answers only when no remaining reader requires them and the new inventory tracks adoption.
3. **Representative pilots.** Cover a multi-component build, custom security checks and a release consumer. The [current rollout](../../scripts/rollout_copier_fleet.py) refuses to exclude a [required pilot](../../scripts/verify_ci_gate.py). Before transferring one, establish equivalent coverage in the old lane or pause full rollout. A targeted `--repo` run bypasses the pilot sequence.
4. **Promotion.** Attach the reviewed diff, ownership map, no-op rerun and exact PR head/base check evidence. Recheck revisions before expansion. Verify adoption and applicable checks on the merged default SHA separately. Missing, stale or failed evidence stops expansion. Expand in named batches with a recorded owner and rollback SHA for each repository.
5. **Retirement.** Reconcile both inventories, including exclusions and repositories with no answers. Retire Copier automation only after every consumer has migrated or has an explicit independent maintenance path, no updater PRs remain and a rollback drill has passed.

## Roll back one repository

Freeze both writers and stop the batch. Close unmerged migration PRs. For merged changes, revert the handoff through a PR, restoring the prior pins, declarations, answers, generated files and updater routing together. Preserve subsequent repository edits through review. Compare a Copier dry run against the saved baseline, verify the restored default-branch checks and resume only the former writer. Record the failed revision and evidence before retrying. Reverting files cannot undo a published release or external settings change. Reconcile those separately before resuming publication.
