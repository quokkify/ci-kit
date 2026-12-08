# CIK-REL-006

The `Release guard` check failed on a pull request into `main` that is not a release pull request.

## Cause

Only release pull requests merge into `main`: the head must be a branch `release/X.Y.Z` of the same repository (three dot-separated numbers, no `v` prefix, no leading zeros). Feature work, `dev`, back-merge branches and branches from forks go to `dev` and reach `main` through the next release.

## Fix

Change the pull request's base branch to `dev` (Edit next to the title), or close it and open it again against `dev`:

```bash
gh pr edit <number> --base dev
```

A hotfix is released from a branch `release/X.Y.Z` of this repository, cut from `main` by hand.

## Example

A pull request from `feature/search` into `main` reports ``CIK-REL-006 only `release/X.Y.Z` merges into `main`; retarget this PR to `dev` ``.
