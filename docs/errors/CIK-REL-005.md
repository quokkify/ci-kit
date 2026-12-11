# CIK-REL-005

The `refresh-release-branch` job refused to refresh a branch whose name is not `release/X.Y.Z`, or whose version is not greater than the last release; the `Release guard` check reports the second case for a release pull request.

## Cause

The version of a release is its branch name, and it never changes on refresh. The name must be exactly `release/` followed by three dot-separated numbers without leading zeros or a `v` prefix, and the version must be greater than the last release tag on `main`, or the release could not be tagged.

## Fix

When the last release on `main` already has this version or a later one (it was released while this pull request was open), close the pull request and delete the branch. Otherwise move the work to a correctly named branch with an unreleased version, then delete the wrong branch. For a hotfix, branch from `main` and use the next patch version:

```bash
git switch -c release/1.2.1 origin/main
git cherry-pick -x <fix>
git push origin release/1.2.1
```

## Example

A hotfix pushed to `release/v1.2.1` reports `CIK-REL-005 release/v1.2.1 is not release/X.Y.Z`; a branch `release/1.2.0` after `v1.2.0` reports `CIK-REL-005 1.2.0 is not greater than the last release 1.2.0`.
