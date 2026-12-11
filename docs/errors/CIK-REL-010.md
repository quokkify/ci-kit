# CIK-REL-010

The `tag-release` job refused to tag a release merge because `CHANGELOG.md` at the merge commit does not start with the section of the release version.

## Cause

The GitHub Release body is the top `CHANGELOG.md` section of the merged version. A release branch merged without its release commit, or whose `CHANGELOG.md` was edited after the last refresh, leaves no such section. The guard rejects these pull requests, so this means the pull request merged without a passing guard.

## Fix

Nothing was tagged. Release the merged changes as the next patch version through a hotfix branch from `main`:

```bash
git switch -c release/1.3.1 origin/main
git push origin release/1.3.1
```

The hotfix branch starts at the untagged release merge, and the notes leave a release merge out as generated, so the refresh job writes a `1.3.1` heading with no entries. Describe what `1.3.1` releases in the release pull request's description for its reviewers. Once `v1.3.1` is tagged, write the same text into its GitHub Release (`gh release edit v1.3.1 --notes-file notes.md`); `CHANGELOG.md` keeps the empty section, and a re-run of `tag-release` for `v1.3.1` would restore the empty notes. A conventional commit added to the hotfix branch (for example a `fix:` the release needs anyway) is listed as usual.

Then make `Release guard / verify` a required check on `main`.

## Example

`release/1.3.0` was merged as cut from `dev` without its release commit; the push to `main` reports `CIK-REL-010 CHANGELOG.md at <merge> has no 1.3.0 section on top`.
