# Fleet adoption and health

The updater's optional `--include-health` adds read-only GitHub observations to
its existing console-independent JSON and Markdown reports:

```console
python scripts/update_copier_fleet.py --org quokkify --dry-run --include-health \
  --markdown-report /tmp/fleet.md --json-report /tmp/fleet.json
```

This flag does not change updates, branch protection, PR creation or exit-code
policy. The default invocation makes no additional health API calls. Health
is reporting evidence, not rollout approval. JSON schema version 5 preserves
all previous inventory and summary keys, adds `repositories[].health` when
requested, and adds `repositories[].template.modules` (module names from the
repository's `.copier-answers.<module>.yml` files) and `.state` (`modules`, or
`legacy` for a repository refused with `CIK-CORE-030`). Version 6 adds a top-level `run`
object: `mode` (`write` or `dry-run`), `template_ref` (resolved),
`requested_template_ref` (the `--template-ref` input), `trigger`
(`GITHUB_EVENT_NAME`), `run_url` (built from `GITHUB_SERVER_URL`,
`GITHUB_REPOSITORY` and `GITHUB_RUN_ID`) and `generated_at`; unset values are
`null`. A full rollout also records `rollout.stopped`, the reason the gate
stopped, or `null`. Repositories whose module answers are untrusted get
the statuses `foreign-module-template`, `unknown-module` or
`unsafe-answers-file` and are not processed. The recorded `template.commit` remains the updater's inventory;
`health.applied_template_version` comes from the actual default-branch answers
file read at `health.default_sha`. PR creation or a successful PR check does not
mean a template version has been adopted.

Each health snapshot records observation time, the actual default branch and
commit, applied and target versions, and default-commit CI. The automation PR
includes URL, state, age in whole days, head/base/merge revisions and CI evidence.
The newest matching automation PR is included even when closed or merged;
absence and inability to read PRs are separate states. `current` adoption means
the observed answers version equals the target; `different` deliberately makes
no claim about version ordering. Head, base and default identities are rechecked
before reporting. A concurrent change makes the affected observations unknown.

Required checks are read from GitHub's [effective branch rules endpoint](https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch),
which includes active repository and organization rules and excludes evaluate
and disabled rules. Classic required-status-check protection is read separately.
Discovered ruleset contexts and their integration IDs remain visible if classic
protection cannot be read. In that case complete policy coverage stays unknown.
A denied, missing or malformed protection response is not proof that protection
is absent. No active required checks yields `unprotected`, with unknown CI health.

CI observations use check runs and commit statuses requested for the exact SHA,
retain run/status IDs and app or creator provenance, and select the newest
matching check. Required integration IDs must match. PR check runs must also
identify that PR and its exact head/base pair; commit statuses alone cannot prove
PR-base association. Missing external security checks, skipped or neutral checks,
unbound check runs, stale revisions and unavailable API evidence remain unknown.
Known checks may individually pass while complete policy coverage is unknown.
No missing permission or missing evidence becomes a green aggregate.

The maintainer-owned `.github/fleet-health-exceptions.json` is empty by default.
To document an exception, add a repository with a non-empty `reason` and an
`expires_on` date in `YYYY-MM-DD` form. The date is inclusive and interpreted in
UTC. `--health-exceptions` selects another maintainer-controlled file; consumer
repositories are not consulted for exception policy. Expired exceptions are
flagged. Exceptions never change adoption, checks, branch rules or exit codes.
Invalid exception configuration fails before any update begins. Reports escape
untrusted Markdown text, and API errors use generic reasons rather than copying
raw CLI errors or credentials.

## Markdown report

The Markdown report (the job summary) opens with one verdict:
`❌ action required` for failures, configuration gaps (including expired
health exceptions), automation PRs with failed CI, failing required checks on
the default branch, release-flow problems, unrecognized statuses
or a stopped rollout; `🟡 drift in N` for
dry-run drift only; `🔀 N PRs open` when PRs are only in flight; otherwise
`✅ nothing to do`. A full rollout renders it once from the merged pilot and
fanout results. The context line shows mode, time, job log and target only
from the `run` block, never guessed, plus excluded repositories and the PRs
waiting on CI or ready to merge, and the PRs auto-merging or merged by
`--auto-merge`. Those PRs are not attention rows. An open pilot PR whose head
matches a successful pilot gate shows `CI ✅ · pilot gate`; this is render-only,
the JSON keeps the raw PR evidence and the gate result in `rollout.pilots`.

`Needs your attention` has one row per repository, ordered conflict, failure,
PR with failed CI, auto-merge failed, failing CI on the default branch, release-flow problem,
configuration gap, drift, unrecognized status; any status the report does not know is shown with
its raw value. Re-run commands (for failed repositories and, in dry runs, the
write-mode command for drift, repeating an explicit template ref) and raw errors follow in a collapsed block. `not-managed`,
`not-applicable` and `foreign-template` repositories appear only in the fleet
table and do not count as managed. The collapsed fleet table lists Template,
CI on default branch (passed/required checks, with `?` for checks without exact-revision
evidence) and the last automation PR; inventory columns stay in the JSON report.
Untrusted text is neutralized with HTML entities in prose and table cells and
with `<pre>` blocks for raw errors, so no backslash escapes show.

Repositories with a `.copier-answers.release.yml` run the `dev → release/X.Y.Z → main`
flow. Since ci-kit 5.0.0 the answers have no `release_flow` key, and a missing key
means `branch`. Answers that still say another `release_flow`, or carry
`release_mode` without `release_flow`, describe the removed Release Please flow and
get one signal, `release-flow-unsupported` ([CIK-REL-016](errors/CIK-REL-016.md)).
Branch-flow repositories get four release-flow signals, read at the default revision and recorded under
`release_flow` in the JSON report: `default-branch-not-dev` (the default
branch is not `dev`; see
[Move a repository to the release flow](security.md#move-a-repository-to-the-release-flow)),
`main-not-ancestor-of-dev` (`main` is ahead of or diverged from `dev`, so a
back-merge is pending), `stale-release-pull-request` (an open `release/*` PR
into `main` older than 168 hours, one week) and
`stale-back-merge-pull-request` (an open `back-merge/*` PR into `dev` older
than 24 hours). Only pull requests from the repository itself count. Each
signal is one fact in a `⚠️` release-flow row. Unreadable evidence makes the
observation unknown, never a signal; a health object without `release_flow`
(an older collector) renders as before.

Reading checks on private repositories may require Checks/Contents read access;
reading classic protection may require additional administration read access.
The reporter never asks for write permissions or changes protection to obtain
evidence. A narrower token simply produces an unknown observation.

## Auto-merge

```console
python scripts/update_copier_fleet.py --write --repo quokkify/skills --auto-merge
```

`--auto-merge` (off by default; rejected with `--dry-run`) allows the fleet to
merge template-update PRs itself; the name is kept for compatibility, but the
updater never arms GitHub auto-merge. Write-mode workflow runs
(release-triggered and the Monday run) pass it, but they always pin
`--template-ref`, and a PR from a run with an explicit template ref is never
merged ("target is not a release tag resolved by the run"). So write runs
create or refresh PRs and report; only the daily `--merge-ready` pass merges,
and a merge can lag the PR by up to a day.

The fleet merges the PR itself with `gh pr merge <number> --squash
--match-head-commit <sha>`, whatever the repository's `allow_auto_merge`
setting, and only when the PR is ready (D2):
every `statusCheckRollup` entry on the current head is completed with
`SUCCESS`, `NEUTRAL` or `SKIPPED`, except a `CANCELLED` check run replaced
by a later-started run of the same workflow and job that is still running or
finished with `SUCCESS` (concurrency cancels the older run when a PR receives
two events at once). The replacement is then judged on its own; a `SKIPPED`,
`NEUTRAL` or failed replacement leaves the cancellation blocking. The rollup
carries no triggering event, so a cancelled `pull_request` run and a later
`push` run of the same workflow and job cannot be told apart, and matrix legs
that share one unexpanded job name count as one job; at least one check exists; the last one
finished at least 10 minutes ago (late-registering workflows get time to
appear); and `mergeable` is `MERGEABLE`. If check times are missing, the PR
waits too. Otherwise the PR waits (`waiting`, merged by a later run, for
example `mergeability not yet computed`, running checks or
`check times unavailable`) or is skipped with a reason such as
`failed checks: ...`, which is reported as a PR with failed CI. A PR whose
review decision is `REVIEW_REQUIRED` or `CHANGES_REQUESTED` waits with
`needs maintainer approval; …`: once a maintainer approves, a later pass
merges it (or the maintainer merges it). GitHub still enforces rulesets on a
direct merge; a merge that a ruleset rejects is reported as `failed` with
GitHub's message and does not fail the run.

Why never auto-merge: `--match-head-commit` is only verified when auto-merge
is enabled, and GitHub documents disabling auto-merge on a later push only
when the pusher lacks write permissions
([Automatically merging a pull request](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/automatically-merging-a-pull-request)).
It does not state what happens after a push by someone with write access, so
the fleet does not rely on an armed request staying bound to the verified
head: such a push could otherwise be merged under the fleet's authority once
checks pass. Never run `gh pr merge
--auto` at all: canary testing also showed that where `allow_auto_merge` is
off, it merges immediately and ignores checks.

The updater only reuses an open PR whose head branch lives in the repository
itself, never a fork's.

A PR is eligible only when all of these hold; otherwise it is skipped with
the reason in `repositories[].auto_merge.reason`:

1. the branch is the automation update branch, and
   the PR's head is that branch in the repository itself;
2. the target is the release tag the run resolved, not an explicit `--template-ref`;
3. the applied version (`_commit` before the update) and every updated
   module's previous version are release tags with the same SemVer major as
   the target (for `v0`, the same minor), and the target is not older than the
   applied version; major bumps stay manual, while repair-only PRs on the same
   version (such as configuration-gap fixes) are eligible;
4. the repository's merge settings are readable and allow squash merge; a
   token that cannot read them makes the result `failed`, not `skipped`;
5. the PR is open, targets the default branch, is not `CONFLICTING`, and its
   head already shows the pushed commit (re-read up to three times).

Auto-merge armed on a fleet PR by an earlier version of the updater is
disabled (`--disable-auto`) as the first action for that repository in
`--merge-ready`, before anything else can return or fail, and the reason ends
with `existing auto-merge disabled`. A disable that fails, or an auto-merge
state that cannot be read, makes the result `failed` and nothing else is
evaluated. A write run disables it on the existing PR whether or not it pushed
a new head.

### `--merge-ready`

```console
python scripts/update_copier_fleet.py --write --auto-merge --merge-ready --org quokkify --public-only
```

`--merge-ready` requires `--write --auto-merge` and is rejected with
`--dry-run` and `--template-ref`. Nothing is pushed: it resolves the latest
release tag, and for each repository it takes the open PR from the automation
branch, checks that the template source is trusted, that the module versions
satisfy the same rules as above and that the PR targets exactly that release
(`target vX is not the latest release vY` otherwise; the next write run
refreshes it), verifies that the PR head is the updater's own commit, and
then merges it when it is ready.
`rollout_copier_fleet.py` accepts `--auto-merge` (forwarded to every stage)
and passes `--merge-ready` straight to the updater without the pilot gate.

The head is the updater's own commit only when both hold:

1. **Shape.** The write path clones the default branch tip and pushes the
   update as exactly one commit on it. So the head must be exactly one
   single-parent commit ahead of its merge base with the default branch, and
   that parent must be the merge base (GitHub compare `<default>...<head>`:
   ahead 1). The default branch may have moved on since (behind N is
   allowed). The empty-legacy-answers drop is a second commit, but merge-ready
   already skips any repository whose default branch still has
   `.copier-answers.yml`, so no other shape is accepted.
2. **Content.** The head tree equals a fresh render of the target release on
   that parent: merge-ready clones the default branch, fetches and checks out
   the parent commit when the branch has moved, runs the same render as the
   write path (`ci-kit update` plus the project-owned toolkit reference bump),
   and compares `git write-tree` with the head's tree. This costs one shallow
   clone and one render per open update PR, after the cheaper checks pass;
   the clone and fetch time out after 5 minutes and the render after the
   `ci-kit update` limit, and either is a skip.

Whether a verified update still applies to a moved default branch is decided
by the existing gates: GitHub's mergeability (`CONFLICTING` is skipped) and the
checks on the PR head. Squash-merging it applies only the updater's own diff
against its parent, the same merge GitHub would perform for a maintainer.

The commit author is shown in the reason but never trusted, because anyone who
can push to the branch can set it. Otherwise the PR is `skipped`:

- `head not produced by updater: …`: extra commits, a parent that is not the
  merge base, or a tree that differs from the render (for example an added
  file).
- `could not compare the head with <default>: …` or
  `could not render <tag> to verify the head: …`: the check could not run,
  including when the parent cannot be checked out; merge-ready fails closed and
  never merges an unverified head.

A head that changes while it is checked is not merged either: the merge is
bound to the verified commit with `--match-head-commit`.

Do not push fixes onto the automation branch. A maintainer who does so (for
example to resolve a conflict) now owns that PR: the fleet stops merging it,
and the maintainer reviews and merges it by hand.

### Daily schedule

The daily run (`17 4 * * 0,2-6`) first does the read-only drift audit, then a
second step, `Merge ready template updates`, runs `--write --auto-merge
--merge-ready` with `FLEET_UPDATE_TOKEN`. The step runs even if the audit
step failed, because merging ready PRs does not depend on other repositories
being up to date. A PR that was not ready on one day is merged on a later one.

To run the merge pass by hand, dispatch the workflow with `merge-ready: true`
and `dry-run: true`. The first step then stays a read-only audit, and the
second step merges whatever is ready.

To stop one PR, close it or push a commit of your own to its branch (the fleet
then no longer merges it). A repository is excluded from fleet runs with
`--exclude`.

The JSON report adds `run.auto_merge` (`true`/`false`) and, for PRs evaluated
with the flag or disarmed after a push, `repositories[].auto_merge` with
`state` (`merged`, `waiting`, `skipped` or `failed`; `enabled` appears only in
reports from older versions that armed auto-merge) and `reason`.
These fields are additive and the schema version is unchanged. A `failed`
state is an attention row but does not change the exit code; `merged` and
`waiting` are counted in the context line; `skipped` stays quiet.
