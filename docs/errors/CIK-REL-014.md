# CIK-REL-014

The `back-merge` job stopped because the back-merge pull request into `dev` did not merge: it was still open when the wait ended, or it was closed without merging.

## Cause

The job waits for the back-merge pull request for `timeout-minutes` (default 45, at most 50, so the wait ends before the job's App token expires after 60 minutes). The generated `Release` caller does not pass `timeout-minutes`, so the wait is 45 minutes unless the repository edits its caller, a toolkit-owned file that `ci-kit update` rewrites. Required checks that are still running, red or waiting for a review keep it open past the wait; the failed run is only the notification. The end of the message says what happens next:

- `auto-merge stays armed`: the pull request still merges itself once its checks pass.
- `auto-merge is not armed (<reason>), re-run the back-merge job`: the repository refused auto-merge, so the job merges the pull request itself while it runs. The reason is the last refusal: why auto-merge could not be armed, or why GitHub refused the direct merge, for example `Merge commits are not allowed on this repository`.
- `; the last poll failed: <error>` at the end: the last reading of the pull request failed, and the job could not see its last state.

A pull request closed without merging leaves `dev` without the release, and `cut` refuses the next release until `main` is an ancestor of `dev` again.

## Fix

Open the pull request from the message. When it is still open, fix its red checks by pushing to `back-merge/vX.Y.Z`, or wait for the running ones; it merges itself. When auto-merge is not armed, remove the cause the message names (for example allow merge commits into `dev`), then re-run the back-merge job once the checks are green; it merges the pull request itself.

When it was closed, reopen it, or re-run the back-merge job, which opens a new pull request from the same branch:

```bash
gh pr reopen <number>
```

Never squash-merge it; only a merge commit makes `main` an ancestor of `dev`.

## Example

The checks on the back-merge pull request take 70 minutes; the job reports `CIK-REL-014 https://github.com/acme/widget/pull/41 was not merged within 45 minutes; auto-merge stays armed`, and the pull request merges itself 25 minutes later.
