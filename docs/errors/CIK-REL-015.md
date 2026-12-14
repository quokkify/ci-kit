# CIK-REL-015

The `back-merge` job failed because the back-merge pull request into `dev` was merged, but not with a merge commit: the released commit is still not in `dev`.

## Cause

Only a merge commit makes the release merge on `main` an ancestor of `dev`, which `cut` and `guard` check. A squash or rebase merge copies the changes onto `dev` as new commits, so `dev` holds the content but not the release commit. This happens when someone merged the pull request by hand with *Squash and merge* or *Rebase and merge*, or when auto-merge was armed with one of those methods before the job re-armed it. Until it is fixed, the next `cut` refuses with CIK-REL-003.

## Fix

Re-run the back-merge job. It finds the release missing from `dev`, keeps or recreates `back-merge/vX.Y.Z` on top of the release, opens a new pull request and arms auto-merge with a merge commit. Let that pull request merge itself, or merge it with *Create a merge commit*:

```bash
gh pr merge <number> --merge
```

To prevent a repeat, allow only merge commits into `dev` or leave back-merge pull requests to auto-merge.

## Example

Someone squash-merged back-merge pull request #41 while the job waited; the job reports `CIK-REL-015 https://github.com/acme/widget/pull/41 was merged without a merge commit: <sha> is not in dev; re-run the back-merge job to open a new pull request and let it merge with a merge commit`.
