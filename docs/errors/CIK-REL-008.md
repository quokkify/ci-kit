# CIK-REL-008

The `Release guard` check failed because the release branch is not what the refresh job leaves: its notes or version files are out of date.

## Cause

The guard checks offline that the top section of `CHANGELOG.md` is this release's version, that its source marker names the newest commit of the branch that a release did not generate, and that every declared version file holds the version. A push after which the refresh job did not run or failed (a cherry-pick, a hand edit of a version file) leaves the branch unprepared. A `plain` version file that is not a single `X.Y.Z` line cannot be checked at all.

## Fix

Run the `Release` workflow on the release branch named in the message. On a release branch the run refreshes the branch tip, whether the last refresh failed, was skipped or was superseded by a later push; the guard runs again on the new head. When the message names a version file that cannot be read, fix that file on the branch first, then push.

```bash
gh workflow run release.yml --ref release/1.3.0
```

## Example

A fix was cherry-picked onto `release/1.3.0` and the refresh job failed; the pull request reports `CIK-REL-008 release/1.3.0 is not prepared: CHANGELOG.md top section was rendered from <old>, the branch head is <new>; run the `Release` workflow on release/1.3.0`.
