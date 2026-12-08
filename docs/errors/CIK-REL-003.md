# CIK-REL-003

The `create-release-branch` job refused to cut a release because `main` holds commits that `dev` lacks: the back-merge of the last release has not landed.

## Cause

Every release ends with a back-merge pull request `back-merge/vX.Y.Z` from `main` into `dev`, merged with a merge commit. Until it merges, `dev` lacks the last release commit (and any hotfix), so a release cut from `dev` would leave them out of `main`'s next release and compute its notes against the wrong base.

## Fix

Merge the pending back-merge pull request that the message links to. When there is none (the back-merge job failed or its pull request was closed), re-run the back-merge job of the last Release run, or open the pull request by hand and merge it with a merge commit:

```bash
gh pr create --base dev --head main --title "Back-merge release 1.2.1" --body "Back-merge after v1.2.1."
gh pr merge --merge <number>
```

Then run the Release workflow on `dev` again.

## Example

Hotfix `1.2.1` was released and its back-merge pull request #40 is still open; a cut reports `CIK-REL-003 back-merge pending: main is not an ancestor of dev; merge https://github.com/acme/widget/pull/40`.
