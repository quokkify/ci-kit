# CIK-REL-002

The `create-release-branch` job refused to cut a release because another release branch is open, or because the branch it was about to create already exists.

## Cause

One release is in flight at a time. While any `release/*` branch exists, a new cut stops and names the branch and its pull request. There is one exception for re-runs: when the only branch is exactly the computed `release/X.Y.Z`, it already carries the commit `chore(release): X.Y.Z`, and it has no pull request, a re-run resumes at the pull request step instead of refusing.

The resumed branch must also be this run's own: its release commit sits on the commit the run was started from. A branch cut from another commit (its pull request was closed without deleting it, or `dev` gained commits that keep the version) is reported as `release/X.Y.Z was cut from <sha>, not from <sha>: delete the branch to cut again`.

A `release/X.Y.Z` branch whose tag `vX.Y.Z` exists was released and merely not deleted (the repository does not delete merged branches); it is named as `release/X.Y.Z (released as vX.Y.Z: delete the branch)`.

The branch is created with create-only semantics, so a branch that appears between the check and the push (two runs at once) is never overwritten; the second run reports this code. A push that the remote refuses for another reason (a ruleset, a missing App permission) is not this code: its message names the refusal and what the remote said.

## Fix

Finish or cancel the open release, then cut again:

- Finish: merge the release pull request with a merge commit. The tag, the GitHub Release and the back-merge into `dev` follow.
- Cancel: close the pull request and delete `release/X.Y.Z`; the next cut computes the same version.
- A cut that failed after the push and before the pull request: re-run the job; it resumes at the pull request step. If `dev` has moved on since, delete the old branch first and cut again.
- A released branch: delete it, then cut again.

```bash
gh pr close 7 --delete-branch
```

## Example

`release/1.3.0` has its pull request #7 open; a new cut reports `CIK-REL-002 finish or cancel the open release first: release/1.3.0 (https://github.com/acme/widget/pull/7)`.
