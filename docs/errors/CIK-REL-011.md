# CIK-REL-011

The `tag-release` job refused to tag a release merge because the merge commit's tree differs from the release branch it merged.

## Cause

The guard requires `main` to be an ancestor of the release branch, so the merge commit should carry exactly the release branch's tree: what was reviewed and what the notes describe. A different tree or parent means the merge added changes of its own (a merge made by hand, a merge method other than a merge commit, or a platform that merges differently), its second parent is not the pull request head that `Release guard` passed (a commit beyond the reviewed head was merged), or the commit has no second parent at all. Tagging it would release an unreviewed tree.

## Fix

Nothing was tagged. Compare the merge commit with the release branch to see what differs, then release the merged state as the next patch version through a hotfix branch from `main`:

```bash
git diff <merge>^2 <merge>
git switch -c release/1.3.1 origin/main
git push origin release/1.3.1
```

## Example

A release pull request was merged by hand with an extra file; the push to `main` reports `CIK-REL-011 merge commit <merge> does not have the tree of release/1.3.0`.
