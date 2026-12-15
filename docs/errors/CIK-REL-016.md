# CIK-REL-016

ci-kit refused to work on a repository whose release answers still describe the Release Please flow.

## Cause

The release module's answers (`.copier-answers.release.yml`) say `release_flow: release-please`, or carry `release_mode` without `release_flow`, which is how a repository last updated before the branch flow existed answers. ci-kit 5.0.0 has no Release Please flow: it renders, checks and migrates only the branch release flow (`dev` → `release/X.Y.Z` → `main`). Rather than switch such a repository to the branch flow without a word, the template update, `ci-kit add`, the migration (`scripts/migrate_release_flow.py`) and `doctor` stop before they change anything.

## Fix

1. Stay on ci-kit v4.6.x for now: keep the repository's pins and answers at the last v4 tag.
2. From a v4.6.x checkout of ci-kit, migrate the repository with `scripts/migrate_release_flow.py` (dry run first, then `--apply`).
3. Merge the flow pull request, whose release answers say `release_flow: branch`.
4. Then update to ci-kit 5.0.0.

## Example

`CIK-REL-016: the Release Please flow is not supported since ci-kit 5.0.0; move to release_flow: branch with ci-kit v4.6.x first, see docs/errors/CIK-REL-016.md`
