# CIK-REL-007

The `Release guard` check failed because `main` holds commits that the release branch lacks.

## Cause

A release pull request must contain all of `main`, so that its merge commit has exactly the tree that was reviewed and that `refresh` rendered the notes for. This happens when a hotfix was released while this release was open.

## Fix

Merge `main` into the release branch and push. Resolve a `CHANGELOG.md` conflict by keeping both sections; the refresh job that the push starts puts this release's section back on top and renders it against the new last release.

```bash
git switch release/1.3.0
git merge origin/main
git push origin release/1.3.0
```

## Example

Hotfix `1.2.1` merged into `main` after `release/1.3.0` was cut; its pull request reports `CIK-REL-007 release/1.3.0 does not contain main: merge origin/main into it and push`.
