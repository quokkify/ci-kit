# CIK-REL-013

The `back-merge` job stopped because the back-merge pull request from `back-merge/vX.Y.Z` into `dev` has a merge conflict.

## Cause

`dev` changed the same lines as the release since the release branch was cut, typically a version file or `CHANGELOG.md` edited by a feature pull request. GitHub cannot merge the pull request until the conflict is resolved on the back-merge branch. The job fails so that the owner is notified, and the pull request carries the resolution steps in a comment. When auto-merge is armed, it stays armed; when the repository refused it, the message ends in `auto-merge is not armed, re-run the back-merge job after resolving the conflict`.

## Fix

Merge `dev` into the back-merge branch, resolve the conflicts, commit the merge and push:

```bash
git fetch origin
git switch back-merge/vX.Y.Z
git merge origin/dev
git push origin back-merge/vX.Y.Z
```

Auto-merge then merges the pull request with a merge commit once its checks pass. Do not squash or rebase it, so that `main` stays an ancestor of `dev`. When the message says `auto-merge is not armed`, re-run the back-merge job after the push; it merges the pull request itself with a merge commit once the checks pass.

## Example

A feature pull request edited the version line in `README.md` after `release/1.3.0` was cut; the back-merge job reports `CIK-REL-013 back-merge/v1.3.0 conflicts with dev: resolution steps are on https://github.com/acme/widget/pull/41; auto-merge stays armed`.
