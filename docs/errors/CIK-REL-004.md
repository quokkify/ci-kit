# CIK-REL-004

A release job or the `Release guard` check refused to go on because the tag `vX.Y.Z` of the version it would release already exists.

## Cause

Tags are never moved or reused: `vX.Y.Z` names one released commit forever. `create-release-branch` reports this when the computed version, or the version given in the `version` input, is already tagged. `refresh-release-branch` reports it when the branch `release/X.Y.Z` names a released version, and the `Release guard` check reports it for a release pull request whose branch names one.

## Fix

- On a cut: run the Release workflow again with the `version` input set to a version that is not tagged yet and is greater than the last release.
- On a refresh or a release pull request: the branch cannot be released. Close its pull request, delete the branch, and release its changes under an unreleased version (cut again from `dev`, or make a new hotfix branch from `main`).

```bash
git ls-remote --tags origin 'v*'
gh workflow run release.yml --ref dev -f version=1.3.1
```

## Example

`v1.3.0` was created by hand on another commit; a cut that computes `1.3.0` reports `CIK-REL-004 tag v1.3.0 already exists; set the version input to an unreleased version`. An open pull request from `release/1.3.0` reports `CIK-REL-004 tag v1.3.0 already exists; release/1.3.0 names a released version: close this pull request, delete the branch and release from an unreleased version`.
