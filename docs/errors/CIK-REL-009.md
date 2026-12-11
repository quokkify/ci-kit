# CIK-REL-009

The `tag-release` job refused to tag a release merge because the tag `vX.Y.Z` already exists on another commit.

## Cause

A release tag names one commit forever and is never moved. The tag was created by hand, or by an earlier release of the same version, before the release pull request merged; the guard checks that the tag is absent, so it appeared after the last guard run.

## Fix

Do not move the tag. Find out which commit it names and whether that commit was published. Then release the merged changes as the next patch version through a hotfix branch from `main`:

```bash
git ls-remote --tags origin v1.3.0
git switch -c release/1.3.1 origin/main
git push origin release/1.3.1
```

The hotfix branch starts at the untagged release merge, and the notes leave a release merge out as generated, so the refresh job writes a `1.3.1` heading with no entries. Describe what `1.3.1` releases in the release pull request's description for its reviewers. Once `v1.3.1` is tagged, write the same text into its GitHub Release (`gh release edit v1.3.1 --notes-file notes.md`); `CHANGELOG.md` keeps the empty section, and a re-run of `tag-release` for `v1.3.1` would restore the empty notes. A conventional commit added to the hotfix branch (for example a `fix:` the release needs anyway) is listed as usual.

## Example

`v1.3.0` was pushed by hand on `main`'s previous commit; the merge of the release pull request reports `CIK-REL-009 tag v1.3.0 points at <other>, not <merge>; a release tag is never moved`.
