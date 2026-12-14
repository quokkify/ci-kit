# Versioning

- The toolkit publishes SemVer releases.
- Production examples and generated callers use exact immutable tags such as `@v4.5.1`; release tags are never rewritten.
- Breaking workflow/input/template changes require a new major release.
- ci-kit releases through the flow it ships: `dev → release/X.Y.Z → main`. Its declaration is `.ci/modules/release.yml`; it has no version file and no publish workflow.
- Running `Release` on `dev` cuts `release/X.Y.Z` and opens the pull request into `main`; a push to a `release/**` branch refreshes the notes. `Release guard / verify` is a required check on `main`; merge the pull request with a merge commit.
- The push to `main` runs `verify-release`, which waits up to 30 minutes (the job is bounded at 35) for successful `Validate toolkit` and `CodeQL` push runs on `main` for the release merge's SHA. Any other push to `main` passes at once. `tag-release` then tags that SHA and creates the GitHub Release. `fleet-update` and `back-merge` run side by side after it; a failed fleet update never holds the back-merge.
- Recovery follows the runbooks in `docs/errors/CIK-REL-*.md` and the failure table of the Releasing chapter that consumers get in their `docs/ci-kit.md` (its source is `modules/core/template/docs/ci-kit.md.jinja`; ci-kit has no root `docs/ci-kit.md`). ci-kit adds one row: a red or cancelled CI run under `verify-release` is fixed by re-running that CI run on `main` for the release merge's SHA, then re-running the `Release` run.
- Full write-mode fleet runs first create/update PRs for `gh-pages-subdir-action`, `skills`, and `q4j`. Each pilot must contain the target version in `.copier-answers.core.yml`, pass its configured test/security checks and its exact-head CodeQL workflow, and retain the same head, base, and merge revision throughout the wait and immediately before remaining PRs are created. Its PR base must also equal the current target-branch commit, read independently from GitHub. PR checks and CodeQL runs must explicitly identify the current PR number/head/base combination. Missing merge identity or stale-base evidence stops rollout with instructions to update or rerun the PR. A pilot with no changes is checked on its exact default-branch SHA. Each pilot wait is limited to 15 minutes. A failure leaves pilot PRs available for inspection and prevents further fanout; nothing merges automatically.
- Nightly dry-run audits stay read-only and bypass pilot rollout. Explicit `repository` requests update only that repository. Weekly and release-triggered full writes use the same pilot gates; all use one resolved release tag throughout. After a pilot failure, inspect the run's partial report, repair the failure, and rerun the full workflow. These cross-repository CI paths require publication and a correctly scoped token to exercise; local mocked tests do not prove that live consumers pass.
- Renovate proposes toolkit upgrades through reviewable PRs.
- Before `1.0.0`, breaking changes are called out prominently in release notes even when SemVer permits a minor bump.
- Mutable major aliases such as `v1` may be convenient but are weaker supply-chain pins; this toolkit's production examples prefer exact release tags, while a full commit SHA is the strongest immutable reference.

- Template versioning and reusable workflow versioning are related but separate: `copier update` changes physical generated files, while Renovate changes referenced workflow tags.

Release notes

ci-kit's notes come from `enrich_release_notes.py --render-release`, which builds the
section of the new version from the commits since the last tag, the merged PRs' titles,
labels and `## Release note` / `## Usage example` / `## Migration` sections. The `Release`
workflow writes the same text to the release pull request body, the top section of
`CHANGELOG.md` and the GitHub Release. The description of Release Please enrichment below
applies to consumers still on `release_flow: release-please` until v5.0.0.

For consumers on `release_flow: release-please`, the rendered notes are: the Release
Please version heading, a marker comment, an `At a glance` count line, `⚠️ Breaking changes` (each in a warning box with its
migration steps, never repeated below), `✨ New`, `🐛 Fixed`, `🚀 Faster`, `⬆️ Updated`
(dependency updates in a user-facing type) and `↩️ Reverted`, then a collapsed
`Internal changes (N PRs)` list with one line per dependency (`from → to`, `· major` on a
major bump; packages with a shared prefix and the same change share a line) and one line
per maintenance subject. PR runs are compressed as `#535–#541`; more than five references
become a count and the first and last PR, such as `(15 PRs, #772–#799)`.
Commit hashes are not shown; the heading's compare link covers the range. Types that
the config hides (`docs`, `ci`, `test`, ...) are recovered from `git log` between the
previous tag and the release PR's base commit and listed only inside the collapsed list,
so they still never cause a release. A PR without the new sections renders from its
title. A version marker makes reruns a no-op; lines the helper cannot attribute are kept
visible.

Release Please updates an open release PR only when its own generated body differs from
the PR's current body. A rendered body always differs, so every push to the default
branch, including one with only hidden-type commits, regenerates and re-renders the PR
through the normal path. The fallback matters only for an open release PR that was never
rendered (for example right after a toolkit update): when Release Please reports no PR,
the workflow renders the single open `autorelease: pending` PR anyway. In a
multi-component repository Release Please flattens the nested list in each component's
GitHub release; the manifest job resets every new component release to its `CHANGELOG.md`
section afterwards.

Renovate dependency updates use `deps(<manager>)` Conventional Commits (for example `deps(github-actions)`); Release Please
lists them in the `📦 Dependencies` section and the helper groups them per package inside
the collapsed list.
The reusable Release Please workflow fails before releasing when a config-backed
package has no visible `deps` changelog section: without one, Release Please
falls back to its default sections and silently drops every `deps(...)` commit.
The check reads only the config, so a release without dependency updates passes.
The config is project-owned, so the fleet update repairs it after `copier update`:
a package without sections gets the template sections, and a missing or hidden
`deps` section is added or unhidden.
