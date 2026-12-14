# CIK-REL-003

The `create-release-branch` job refused to cut a release because `main` holds commits that `dev` lacks: the back-merge of the last release has not landed.

## Cause

Every release ends with a back-merge pull request `back-merge/vX.Y.Z` from `main` into `dev`, merged with a merge commit. Until it merges, `dev` lacks the last release commit (and any hotfix), so a release cut from `dev` would leave them out of `main`'s next release and compute its notes against the wrong base.

## Fix

Merge the pending back-merge pull request that the message links to. When there is none (the back-merge job failed or its pull request was closed), first re-run the back-merge job of the last Release run: it is safe to re-run and opens the pull request again.

When that run cannot be re-run, create the back-merge branch at `origin/main` by hand, add an empty commit, and open the pull request from the branch, never from `main` itself, so that a conflict can be resolved by pushing to the branch. A branch at the release commit would inherit the green checks of the push to `main`, so its pull request would merge before its own checks ran. Merge it with a merge commit:

```bash
git fetch origin
git switch -c back-merge/v1.2.1 origin/main
git commit --allow-empty -m "chore(release): back-merge 1.2.1"
git push origin back-merge/v1.2.1
gh pr create --base dev --head back-merge/v1.2.1 --title "Back-merge release 1.2.1" --body "Back-merge after v1.2.1."
gh pr merge --merge <number>
```

Then run the Release workflow on `dev` again.

## Example

Hotfix `1.2.1` was released and its back-merge pull request #40 is still open; a cut reports `CIK-REL-003 back-merge pending: main is not an ancestor of dev; merge https://github.com/acme/widget/pull/40`.
