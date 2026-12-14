# CIK-REL-012

The `back-merge` job refused to use the branch `back-merge/vX.Y.Z` because it does not contain the released commit.

## Cause

The back-merge job creates `back-merge/vX.Y.Z` with one empty commit `chore(release): back-merge X.Y.Z` on top of the release merge on `main`, and merges it into `dev`, so that `main` becomes an ancestor of `dev` again. The empty commit gives the pull request a head that `main` has no checks for. A re-run keeps the branch when it already holds the release, including a conflict resolution pushed on top. A branch of that name without the release commit was created by someone else or reset by hand; merging it would leave `dev` without the release, so nothing was written.

## Fix

Look at what the branch holds. When it carries nothing worth keeping, delete it and re-run the back-merge job, which recreates it with its empty commit on top of the release commit:

```bash
git fetch origin
git log --oneline origin/dev..origin/back-merge/vX.Y.Z
git push origin --delete back-merge/vX.Y.Z
```

When its commits matter, move them to another branch first, then delete it and re-run the job.

## Example

Someone pushed `dev` to `back-merge/v1.3.0` by mistake; the back-merge job reports `CIK-REL-012 back-merge/v1.3.0 exists but does not contain <sha>`.
