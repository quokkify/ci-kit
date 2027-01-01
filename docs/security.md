# Security

## Action pinning

Every third-party Action used by the toolkit is pinned to a full commit SHA with a nearby human-readable release comment. Renovate tracks and updates those pins. Consumer examples pin this toolkit to exact immutable SemVer release tags; `@main` is mutable and unsafe for production because an unrelated push changes executed code.

An exact release tag is immutable by project policy but Git itself permits tag deletion/recreation; a full commit SHA is cryptographically stronger. A mutable major alias such as `v1` intentionally moves and trades stronger immutability for easier updates.

## Permissions and secrets

Language and Docker workflows request only `contents: read`. The release flow's callers grant only `contents: read` too: its jobs write with a GitHub App installation token minted from the `RELEASE_APP_PRIVATE_KEY` secret, and the optional publish job gets the permissions named in `release_publish_permissions`. Docker login is skipped unless `push: true`; a caller pushing to GitHub Packages must explicitly grant `packages: write`, because the called workflow cannot elevate the caller token.

Only Docker push accepts secrets (`registry-username` and `registry-password`). They are passed directly to the pinned login Action and are never echoed. Build arguments are not secret-safe. Reusable workflows cannot elevate permissions granted by their caller, and secrets are not automatically forwarded through nested workflows unless explicitly passed or inherited.

## Cross-repository fleet automation

Full-fleet writes go through `scripts/rollout_copier_fleet.py`; direct use of the updater is reserved for targeted/manual maintenance. The coordinator verifies the target release commit, then checks an explicit public pilot policy before wider PR creation. Checks are read from exact commit endpoints and required check names must come from GitHub Actions/Advanced Security apps; a legacy commit status with a matching display name cannot satisfy them. Failed or pending additional statuses also block rollout. CodeQL workflow identity is verified separately because GitHub's external code-scanning rules are not consistently exposed as ordinary checks on default-branch commits.

The pilot policy is an explicit CI floor, not a claim to discover all effective organization rulesets: public-scoped credentials may lack administration access. Changes to a pilot's own required workflows/check names must update `PILOT_CHECKS` in `scripts/verify_ci_gate.py`. The template's check names are derived at the pilot revision (`template_contexts`): `ci / gate` from `core` plus the Gitleaks contexts of its `security` module answers; CodeQL is verified by its `codeql.yml` workflow run. API failures and missing evidence stop rollout. The fleet token therefore additionally needs read access to Actions/checks/statuses on the public pilot repositories; no administration write or rule changes are required. Release gates use repository-scoped `GITHUB_TOKEN` with read-only Actions/contents permissions (the release gate also reads pull requests, to recognise a release merge).

The scheduled `Auto-update Copier-managed repositories` workflow writes to other repositories, which the repository-scoped `GITHUB_TOKEN` cannot do. It therefore uses a stored `FLEET_UPDATE_TOKEN` secret, a deliberate reversal of the earlier position that cross-repository writes never happen inside Actions. The reversal is bounded by three properties. The credential must be a GitHub App installation token or fine-grained token installed on public Quokkify repositories only, so it structurally cannot reach a private repository even if the script is misused. The script enforces the same boundary independently: `--public-only` filters organization discovery and rejects an explicitly requested non-public repository. Write mode fails fast when the secret is absent instead of silently falling back to a read-only token and failing deep inside the run.

The credential needs `Contents` read and write to clone and push the branch, `Pull requests` read and write to open and refresh the pull request, `Workflows` read and write because the template consists of workflow files and GitHub refuses a push that touches `.github/workflows` without it, and mandatory `Metadata` read. Pilot gates additionally require `Actions`, `Checks`, and `Commit statuses` read. Omitting `Workflows` fails late and confusingly, at the push, with `refusing to allow a Personal Access Token to create or update workflow ... without workflow scope`.

The workflow itself needs no elevated rights on this repository, so it requests `contents: read`; every write travels through the separate token. A repository guard keeps the schedule from running on forks. Private consumers are outside this automation entirely and are updated by a maintainer from a short-lived local `gh` session, so no credential with private access is stored in this public repository.

A consumer's own `Update project template` workflow can push workflow-file changes only with the optional `TEMPLATE_UPDATE_TOKEN` secret stored in that consumer repository. It should be a fine-grained personal access token with an expiry date, scoped to that one repository with `Contents` and `Workflows` read and write; a GitHub App installation token expires after one hour and cannot be stored. The workflow runs two jobs on separate runners. The `update` job runs Copier, ci-kit and their unpinned dependencies with `contents: read`, a checkout that persists no credential, and no reference to any secret; it hands its new commits to the next job as a Git bundle artifact. The `push` job runs no template code: it checks out the repository afresh, accepts the bundle only if it builds exactly on the commit it checked out, applies the [CIK-CORE-031](errors/CIK-CORE-031.md) check, and only then passes the token to its own `git ls-remote` and `git push` through process-scoped Git configuration with repository hooks disabled. Nothing the `update` job writes to its runner, workspace, `.git/config`, `$GITHUB_PATH` or `$GITHUB_ENV` reaches that job. What remains trusted is the content of the pushed commits, which comes from the selected ci-kit release. Review in the pull request does not fully cover it when the token is set. Unlike `GITHUB_TOKEN`, a push made with a personal access token starts `on: push` workflows on the pushed branch at once ([GitHub docs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow)). A compromised ci-kit release or dependency could therefore add a push-triggered workflow that runs with the repository's secrets before anyone reviews the branch. That is the trade-off of configuring `TEMPLATE_UPDATE_TOKEN`. Consumers limit it by keeping secret-bearing workflows behind `branches: [<default branch>]` filters or protected environments, or by leaving the token unset and taking workflow-changing updates by hand.

## Fork pull requests

GitHub normally withholds repository secrets from workflows triggered by untrusted fork pull requests. Keep PR validation read-only, do not use `pull_request_target` to execute fork code with write tokens, and keep push/release paths on trusted branch events.

## Security templates and repository rulesets

Copier answers `gitleaks: true` (the safe default) and `codeql: true` generate the
checksum-verified Gitleaks workflow and the SHA-pinned CodeQL workflow. Set either
answer to `false` to omit that workflow; `codeql_languages` is an optional validated
list, and otherwise languages are derived from the installed language modules; on pull
requests the base commit's modules are added, so deleting a module's files does not drop its
language from analysis (see [CodeQL languages](usage.md#codeql-languages)). A pull request that
edits `.github/workflows/codeql.yml` itself still runs its own version; review workflow changes
as code. Gitleaks publishes the
stable `gitleaks` check context. CodeQL's native code-scanning rule is preferred over
requiring a matrix job name.

Rulesets are external policy and are never applied by Copier. Use
`python scripts/reconcile_ruleset.py --repo OWNER/REPOSITORY --branch main
--check gitleaks --check CodeQL --revision SHA` with `GH_TOKEN` or `GITHUB_TOKEN`.
The default `evaluate` mode performs context preflight, writes an evaluate ruleset,
and verifies readback; `--dry-run` guarantees no POST/PUT. Only an explicit `--active` promotes the
managed ruleset. The fine-grained token or GitHub App needs `Administration: write` to create or
update rulesets, `Checks: read` to inspect check runs, `Commit statuses: read`
to inspect legacy status contexts, and `Metadata: read`; do not put it in
arguments, files, workflow logs, or Copier answers.

The command manages one namespaced ruleset, preserves unrelated rulesets and unknown
rules in the managed ruleset, and refuses duplicate managed identities. It requires
exact published check contexts for the target revision, blocks deletion and
non-fast-forward updates, and requires pull requests rather than direct commits.
After an active mutation it fetches the exact ruleset and compares normalized state;
a mismatch is a non-zero failure, not a success report. To recover a wrong check name,
run evaluate against a revision containing the real check, then rerun with the exact
context. Rollback is an explicit operator update to `--mode evaluate` or removal of
the managed ruleset through a separately reviewed GitHub administration action.

A ruleset only requires checks that already exist; it does not create workflows or
publish Gitleaks/CodeQL checks. Roll out with evaluate/readback first, then active
only after confirming the generated workflows are present on the target branch.

### Release-flow rulesets

The `dev` → `release/X.Y.Z` → `main` release flow uses four rulesets, one per
`--profile`. None has bypass actors:

| Profile | Ruleset | Target | Rules |
| --- | --- | --- | --- |
| `dev` | `ci-kit/flow/dev` | `refs/heads/dev` | deletion, non-fast-forward, pull request (squash or merge), required checks (not strict) |
| `main` | `ci-kit/flow/main` | `refs/heads/main` | deletion, non-fast-forward, pull request (merge only), required checks plus `Release guard / verify` (strict: the branch must be up to date) |
| `release` | `ci-kit/flow/release` | `refs/heads/release/**` | non-fast-forward |
| `tags` | `ci-kit/flow/tags` | `refs/tags/v*` | deletion, update (tags are immutable once created) |

`release` and `tags` take no `--check`; `main` refuses a check list without
`Release guard / verify`. `--approvals N` sets the required approving reviews
(default `1`); with `0` the last-push approval is also turned off, since it would
otherwise still demand a second person. `--allowed-merge-method` overrides a
profile's merge methods. `--allow-unpublished CONTEXT` exempts a required check from
the published-context preflight; use it for the guard, which first runs on a
release pull request. Every exempted context must be one of the `--check` values.

`evaluate` enforcement is an Enterprise feature, so profiles skip it: a profile
requires `--dry-run` or `--active`, refuses `--branch`, and a dry run previews the
active ruleset. `--revision` is needed only when a required check must be
preflighted. Step 3 below shows the `main` command.

### Move a repository to the release flow

Run the steps in order from a ci-kit checkout, with `gh` and `GH_TOKEN` set to a
repository administrator's token. A repository whose release answers still name
the Release Please flow follows [CIK-REL-016](errors/CIK-REL-016.md) instead; only
the deletion of the old ruleset (step 9) remains for it, because the v4.6.x script
cannot do that. There is no rollback: fix a release problem forward with a hotfix.

1. Check the workflows on `main`. A `pull_request` or `pull_request_target` filter
   that names `main` must name `dev` too, unless the workflow is meant for `main`
   only (as `release.yml` may be). The `push` filters of `validate.yml`,
   `codeql.yml`, `gitleaks.yml` and `labels.yml` must include `dev`: merge the
   ci-kit template update first.
2. Read the hand-made rulesets on `main`
   (`gh api repos/OWNER/REPOSITORY/rulesets`, then `.../rulesets/ID`). Their
   required checks are your `--check` values, one flag each; with no such ruleset,
   or one that requires no checks, use checks that every pull request publishes.
   Stop and change a ruleset by hand first if it requires approvals, code-owner review, last-push approval,
   review thread resolution or checks bound to an App, or has rules other than
   deletion, non-fast-forward, pull request and required checks: the flow rulesets
   would weaken it. If it also protects other branches, protect those first, then
   narrow it to `main`. With several rulesets, do this and step 9 for each.
3. Protect `main`. Run every `reconcile_ruleset.py` command here with `--dry-run`,
   read the plan, then run it again with `--active` in place of `--dry-run`. `SHA`
   is a commit that published the checks: the head of `main`, or the head of a
   recent pull request.

   ```sh
   python scripts/reconcile_ruleset.py --repo OWNER/REPOSITORY --profile main --approvals 0 \
     --check <today's check> --check "Release guard / verify" \
     --allow-unpublished "Release guard / verify" --revision SHA --dry-run
   ```

4. Create `dev` from `main`. If `dev` exists, do not create it:
   `gh api repos/OWNER/REPOSITORY/compare/dev...main --jq .status` must print
   `behind` or `identical`.

   ```sh
   gh api -X POST repos/OWNER/REPOSITORY/git/refs -f ref=refs/heads/dev \
     -f sha="$(gh api repos/OWNER/REPOSITORY/commits/main --jq .sha)"
   ```

5. Protect `dev`. Leave the guard out.

   ```sh
   python scripts/reconcile_ruleset.py --repo OWNER/REPOSITORY --profile dev --approvals 0 \
     --check <today's check> --revision SHA --dry-run
   ```

6. Set the merge settings. First read the present messages with
   `gh api repos/OWNER/REPOSITORY --jq '.merge_commit_message, .squash_merge_commit_message'`.
   `MERGE_BODY` is the first printed value if it is `PR_BODY` or `BLANK`,
   otherwise `PR_BODY`. `SQUASH_BODY` is the second one if it is `PR_BODY`,
   `BLANK` or `COMMIT_MESSAGES`, otherwise `COMMIT_MESSAGES`.

   ```sh
   gh api -X PATCH repos/OWNER/REPOSITORY \
     -F allow_merge_commit=true -F allow_squash_merge=true -F allow_rebase_merge=false \
     -F allow_auto_merge=true -F delete_branch_on_merge=true \
     -f merge_commit_title=PR_TITLE -f merge_commit_message=MERGE_BODY \
     -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=SQUASH_BODY
   ```

7. Make `dev` the default branch, only after `ci-kit/flow/main` is active:
   `gh api -X PATCH repos/OWNER/REPOSITORY -f default_branch=dev`.
8. Create the other two rulesets.

   ```sh
   python scripts/reconcile_ruleset.py --repo OWNER/REPOSITORY --profile release --dry-run
   python scripts/reconcile_ruleset.py --repo OWNER/REPOSITORY --profile tags --dry-run
   ```

9. Only when all four `ci-kit/flow/*` rulesets are listed as `active`, disable
   the hand-made ruleset:
   `gh api -X PUT repos/OWNER/REPOSITORY/rulesets/ID -f enforcement=disabled`.
   Check that its rules did not change. Delete it later, when `dev` is the default
   branch and the four rulesets are still active.
10. Retarget the open pull requests on `main`, except those from `release/*`, with
    `gh pr edit NUMBER --repo OWNER/REPOSITORY --base dev`. Close the repository's
    own `dev` → `main` pull request instead; one from the `dev` of a fork is
    retargeted.
11. In a pull request into `dev`, install the release module if it is missing and
    remove `.github/release-please/` if it exists (`git rm -r`), then merge it.
    Without the module nothing reports `Release guard / verify`, and nobody can
    merge into `main`. Install it in a checkout of that repository, on a clean
    branch from `dev`: `ci-kit add --module release --repo . --to TAG`. `TAG` is
    the `_commit` of `.copier-answers.core.yml` and must be `v5.0.0` or later. If
    it is older, first run `ci-kit update --repo . --to NEW_TAG`, where `NEW_TAG`
    is such a release and becomes `TAG`.
12. If the last release has no `vX.Y.Z` tag, create one on its commit. Never move
    an existing tag.
13. Run `ci-kit release doctor --repository OWNER/REPOSITORY`, then the `Release`
    workflow on `dev` with `dry-run: true`. Even a dry run needs the release GitHub
    App: see "One-time setup" in the repository's `docs/ci-kit.md`.

## Private workflow repositories

A private reusable workflow works only when the owner/organization grants the caller repository Actions access. The caller receives a scoped token to download workflow code, and outside collaborators may indirectly view logs containing workflow output. Cross-owner and organization policy restrictions apply; public toolkit workflows avoid most access-policy friction but remain supply-chain code and must be pinned.
