# CIK-REL-001

The `create-release-branch` job refused to cut a release because the Release workflow ran on a ref other than `dev`.

## Cause

A release branch `release/X.Y.Z` is always cut from the head of `dev`: its notes and version come from the commits `dev` holds since the last release tag on `main`. Run from any other ref, the job cannot tell which commits the release would carry, so it stops before computing a version or touching the repository.

## Fix

Run the Release workflow again and pick `dev` as the branch to run it from:

```bash
gh workflow run release.yml --ref dev
```

To release a fix on top of the last release instead, make a hotfix branch by hand: create `release/X.Y.(Z+1)` from `main`, push the fix to it, and let the refresh job write the notes and open the pull request.

## Example

The workflow is started from `main`; the job reports `CIK-REL-001 create-release-branch runs on dev, not refs/heads/main: run the Release workflow from the dev branch`.
