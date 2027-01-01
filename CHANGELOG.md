# Changelog

## [5.3.0](https://github.com/quokkify/ci-kit/compare/v5.2.0...v5.3.0) (2027-01-01)

<!-- project-toolkit:release-notes v2 source=cf7665ba578f744c54af925dfed8e7427948b3aa -->
**At a glance:** 1 new · 3 fixed · 29 internal

### ✨ New

- **allure:** keep only the newest reports on Pages — The allure module can remove old reports from GitHub Pages. Set `allure_pages_keep` to the number of pull request reports to keep; the default 0 keeps all of them. Direct callers of the Pages workflow pass the same number as `keep`. ([#748](https://github.com/quokkify/ci-kit/pull/748))
  ```console
  copier update --defaults -a .copier-answers.allure.yml --vcs-ref <release> --data toolkit_version=<release> --data allure_pages_keep=30
  ```

### 🐛 Fixed

- **allure:** merged pull requests get their report — The Allure report and its comment now also appear when a pull request was merged right after its checks. Before, auto-merge usually left it without both. Repositories that publish to GitHub Pages will publish more reports. ([#747](https://github.com/quokkify/ci-kit/pull/747))
- pnpm 10.32.1 → 10.34.5 ([#717](https://github.com/quokkify/ci-kit/pull/717))
- turbo 2.8.20 → 2.9.14 ([#718](https://github.com/quokkify/ci-kit/pull/718))

<details><summary>Internal changes (29 PRs)</summary>

**Dependencies**

- python 3.12 → 3.15 ([#742](https://github.com/quokkify/ci-kit/pull/742))
- pyyaml 6.0.4 → 6.0.5 ([#674](https://github.com/quokkify/ci-kit/pull/674))
- renovate 45.38.0 → 45.50.2 ([#743](https://github.com/quokkify/ci-kit/pull/743))
- uv 0.13.16 → 0.14.0 ([#744](https://github.com/quokkify/ci-kit/pull/744))

**Maintenance**

- **cli:** add the private TypeScript CLI workspace ([#680](https://github.com/quokkify/ci-kit/pull/680))
- **cli:** assess the helper scripts for the TypeScript move ([#725](https://github.com/quokkify/ci-kit/pull/725))
- **cli:** host decision commands and port the Java build tool preview ([#716](https://github.com/quokkify/ci-kit/pull/716))
- **cli:** list every command and how to get started ([#714](https://github.com/quokkify/ci-kit/pull/714))
- **cli:** move the plan command next to the Copier decision ([#724](https://github.com/quokkify/ci-kit/pull/724))
- **cli:** plan the first wave of TypeScript ports ([#715](https://github.com/quokkify/ci-kit/pull/715))
- **cli:** plan the switches from Python to TypeScript ([#728](https://github.com/quokkify/ci-kit/pull/728))
- **cli:** plan the TypeScript port of the release commands ([#727](https://github.com/quokkify/ci-kit/pull/727))
- **cli:** plan the TypeScript port of the validate gate ([#723](https://github.com/quokkify/ci-kit/pull/723))
- **cli:** port the CodeQL language selection ([#719](https://github.com/quokkify/ci-kit/pull/719))
- **cli:** port the Node package manager preview ([#721](https://github.com/quokkify/ci-kit/pull/721))
- **cli:** port the pull request contract preview ([#720](https://github.com/quokkify/ci-kit/pull/720))
- **cli:** port the validate gate ([#726](https://github.com/quokkify/ci-kit/pull/726))
- **codeql:** compare with the generated language selection ([#731](https://github.com/quokkify/ci-kit/pull/731))
- **contributing:** explain the shadow comparison warnings ([#707](https://github.com/quokkify/ci-kit/pull/707))
- **pr-contract:** generate the check from the TypeScript rules ([#722](https://github.com/quokkify/ci-kit/pull/722))
- **pr-contract:** prove every rule of the shipped check ([#737](https://github.com/quokkify/ci-kit/pull/737))
- **release:** install only locked release packages ([#730](https://github.com/quokkify/ci-kit/pull/730))
- **release:** read the locked versions from the files ([#735](https://github.com/quokkify/ci-kit/pull/735))
- **scripts:** delete the finished release flow migration ([#733](https://github.com/quokkify/ci-kit/pull/733))
- **scripts:** delete the finished validate migration ([#732](https://github.com/quokkify/ci-kit/pull/732))
- update quokkify/ci-kit to v5 ([#745](https://github.com/quokkify/ci-kit/pull/745))
- **usage:** introduce the local preview sections ([#712](https://github.com/quokkify/ci-kit/pull/712))
- **workflows:** generate TypeScript rules into single steps ([#729](https://github.com/quokkify/ci-kit/pull/729))
- **cli:** delete the Python preview commands — The preview commands `ci-kit java-build-tool`, `ci-kit node-package-manager` and `ci-kit pr-contract` are removed. No workflow called them, and the Java, Node.js and PR contract workflows decide as before. ([#734](https://github.com/quokkify/ci-kit/pull/734))

</details>

## [5.2.0](https://github.com/quokkify/ci-kit/compare/v5.1.0...v5.2.0) (2026-12-17)

<!-- project-toolkit:release-notes v2 source=ac7075d5fa835589e79c6bf1b1f53e797a3bb097 -->
**At a glance:** 1 new · 2 fixed · 4 internal

### ✨ New

- **cli:** preview the Node.js package manager and install strategy — Run `ci-kit node-package-manager --repo .` to preview the Node.js package manager and install strategy from your lockfiles, project settings and CI inputs without executing project scripts. ([#697](https://github.com/quokkify/ci-kit/pull/697))

### 🐛 Fixed

- **cli:** handle Node version ranges in package manager previews — `ci-kit node-package-manager` now accepts ranges such as `^=9` and `~=9.1`. When classic Yarn has only a version range, the preview shows `version: null` until CI resolves the release. The install strategy is still shown. ([#700](https://github.com/quokkify/ci-kit/pull/700))
- **cli:** parse Node version ranges the way Corepack does — The `ci-kit node-package-manager` preview now accepts and rejects the same `devEngines.packageManager.version` ranges as Corepack in CI. For example, it accepts `^ = 9` and rejects `9.x.1` as invalid. ([#703](https://github.com/quokkify/ci-kit/pull/703))

<details><summary>Internal changes (4 PRs)</summary>

**Maintenance**

- **architecture:** record the preview CLI shadow decision ([#706](https://github.com/quokkify/ci-kit/pull/706))
- **fleet:** isolate Copier mirrors across concurrent render tests ([#705](https://github.com/quokkify/ci-kit/pull/705))
- **guide:** point human guide at the ci-kit preview CLI ([#704](https://github.com/quokkify/ci-kit/pull/704))
- **readme:** describe the local ci-kit preview CLI ([#701](https://github.com/quokkify/ci-kit/pull/701))

</details>

## [5.1.0](https://github.com/quokkify/ci-kit/compare/v5.0.0...v5.1.0) (2026-12-17)

<!-- project-toolkit:release-notes v2 source=f414afb782108bfb57f7da90451b194bfff24b07 -->
**At a glance:** 3 new · 11 internal

### ✨ New

- **cli:** preview PR contract findings from a local event — Run `ci-kit pr-contract --event event.json` to preview ordered PR findings offline. Add `--enforce` to exit with code 1 on contract errors. ([#687](https://github.com/quokkify/ci-kit/pull/687))
- **cli:** preview which build tool Java CI will use — Run `ci-kit java-build-tool --repo . --format json` to see which build tool Java CI would select. The preview checks local files without running a wrapper and exits 2 if it cannot detect Gradle or Maven. ([#693](https://github.com/quokkify/ci-kit/pull/693))
- **codeql:** compare Python CLI language selection with the automatic workflow — Preview the CodeQL language matrix locally with `ci-kit codeql-languages --repo .`. Append `--base FULL_BASE_SHA` to compare against a locally available pull request base. The command prints an ordered JSON array and does not fetch commits. ([#684](https://github.com/quokkify/ci-kit/pull/684))

<details><summary>Internal changes (11 PRs)</summary>

**Dependencies**

- @quokkify/allure-plugin-gh-pages 0.2.0 → 0.2.1 ([#672](https://github.com/quokkify/ci-kit/pull/672))
- allure 3.33.0 → 3.34.1 ([#676](https://github.com/quokkify/ci-kit/pull/676))
- renovate 45.35.2 → 45.38.0 ([#677](https://github.com/quokkify/ci-kit/pull/677))
- uv 0.13.13 → 0.13.16 ([#675](https://github.com/quokkify/ci-kit/pull/675))

**Maintenance**

- **cli:** plan P4 as generating the pr-contract check ([#695](https://github.com/quokkify/ci-kit/pull/695))
- **cli:** plan the Python CLI track and the JUnit ESM canary ([#690](https://github.com/quokkify/ci-kit/pull/690))
- **contributing:** match the actionlint command CI runs ([#694](https://github.com/quokkify/ci-kit/pull/694))
- **release:** say which fleet answers the upgrade tests read ([#679](https://github.com/quokkify/ci-kit/pull/679))
- **release:** stop naming the removed release answer in the docs ([#678](https://github.com/quokkify/ci-kit/pull/678))
- **research:** rank YAML logic for local Python CLI previews ([#686](https://github.com/quokkify/ci-kit/pull/686))
- **research:** compare projen and Copier on consumer edits — Documents the behavior of Copier, projen and a digest model on local workflow edits. No consumer action is required. ([#683](https://github.com/quokkify/ci-kit/pull/683))

</details>

## [5.0.0](https://github.com/quokkify/ci-kit/compare/v4.6.1...v5.0.0) (2026-12-16)

<!-- project-toolkit:release-notes v2 source=8ced6d23b44a2cfa02677e94c271965740f5c2da -->
**At a glance:** ⚠️ 1 breaking · 7 internal

### ⚠️ Breaking changes

> [!WARNING]
> **release:** remove the Release Please release flow — ci-kit 5 supports only the branch release flow (dev → release/X.Y.Z → main). The Release Please workflow, the release_flow and release_mode answers and the copied notes helper are gone; a repository on the branch flow changes no behaviour. ([#663](https://github.com/quokkify/ci-kit/pull/663))
>
> 1. Merge the template update pull request; it deletes `.github/scripts/enrich_release_notes.py`, drops `release_flow` from `.copier-answers.release.yml` and moves the pins to `v5.0.0`.
> 2. Do not reach 5.0.0 with the repository's own "Update project template" workflow from 4.x: it refuses once the helper is gone; use the template update pull request or `ci-kit update --repo . --to v5.0.0`.
> 3. A repository that still answers `release_flow: release-please` stops with `CIK-REL-016`; move it to the branch flow with ci-kit 4.6.x first.

<details><summary>Internal changes (7 PRs)</summary>

**Dependencies**

- poetry 2.5.2 → 2.5.3 ([#666](https://github.com/quokkify/ci-kit/pull/666))
- quokkify/allure-report-action v0.5.5 → v0.5.6 ([#660](https://github.com/quokkify/ci-kit/pull/660))
- renovate 45.32.5 → 45.35.2 ([#661](https://github.com/quokkify/ci-kit/pull/661), [#664](https://github.com/quokkify/ci-kit/pull/664), [#667](https://github.com/quokkify/ci-kit/pull/667), [#668](https://github.com/quokkify/ci-kit/pull/668))

**Maintenance**

- update quokkify/ci-kit to v4.6.1 ([#665](https://github.com/quokkify/ci-kit/pull/665))

</details>

## [4.6.1](https://github.com/quokkify/ci-kit/compare/v4.6.0...v4.6.1) (2026-12-15)

<!-- project-toolkit:release-notes v2 source=978d3dda3d17cb0f2d9646d0536320ab03ee2593 -->
**At a glance:** 3 internal

<details><summary>Internal changes (3 PRs)</summary>

**Dependencies**

- quokkify/gh-pages-subdir-action v0.1.3 → v0.1.4 ([#654](https://github.com/quokkify/ci-kit/pull/654))
- renovate 45.32.2 → 45.32.5 ([#657](https://github.com/quokkify/ci-kit/pull/657))

**Maintenance**

- update quokkify/ci-kit to v4.6.0 ([#658](https://github.com/quokkify/ci-kit/pull/658))

</details>

## [4.6.0](https://github.com/quokkify/ci-kit/compare/v4.5.3...v4.6.0) (2026-12-14)

<!-- project-toolkit:release-notes v2 source=75ff3ae03f1c21e127acd6c22d88dbe8504b5974 -->
**At a glance:** 1 new · 1 internal

### ✨ New

- **allure:** publish Pages with the plugin command on request — The `allure` module can publish reports to GitHub Pages with the `allure-gh-pages publish` command instead of the action. Set `allure_pages_publisher: plugin` (or the `publisher: plugin` input when calling the Pages workflow directly). The default, `action`, behaves exactly as before. ([#652](https://github.com/quokkify/ci-kit/pull/652))
  ```yaml
  # .copier-answers.allure.yml
  allure_pages_publisher: plugin
  ```

<details><summary>Internal changes (1 PR)</summary>

**Maintenance**

- update quokkify/ci-kit to v4.5.3 ([#653](https://github.com/quokkify/ci-kit/pull/653))

</details>

## [4.5.3](https://github.com/quokkify/ci-kit/compare/v4.5.2...v4.5.3) (2026-12-14)

<!-- project-toolkit:release-notes v2 source=37d64df9b38eda47f90fb11039782fea66c40aa5 -->
**At a glance:** 6 internal

<details><summary>Internal changes (6 PRs)</summary>

**Dependencies**

- renovate 45.28.5 → 45.32.2 ([#641](https://github.com/quokkify/ci-kit/pull/641))

**Maintenance**

- **release:** add the rehearsal log of the release flow ([#636](https://github.com/quokkify/ci-kit/pull/636))
- **release:** plan ci-kit's own move to the branch flow ([#643](https://github.com/quokkify/ci-kit/pull/643))
- **release:** release ci-kit through the dev to main branch flow ([#648](https://github.com/quokkify/ci-kit/pull/648))
- **release:** remove ci-kit's own Release Please configuration ([#649](https://github.com/quokkify/ci-kit/pull/649))
- update quokkify/ci-kit to v4.5.2 ([#646](https://github.com/quokkify/ci-kit/pull/646))

</details>

## [4.5.2](https://github.com/quokkify/ci-kit/compare/v4.5.1...v4.5.2) (2026-12-14)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 3 fixed · 6 internal

### 🐛 Fixed

- **doctor:** pass when the release App is on selected repositories — `ci-kit release doctor` exited 1 for every repository when the release App is installed on selected repositories: GitHub refuses the installation's repository list to a personal login. The `release app` check now accepts a pull request opened by the App, and warns until the first one exists. ([#645](https://github.com/quokkify/ci-kit/pull/645))
- **migration:** stop the settings step from refusing applied settings — `scripts/migrate_release_flow.py --apply` stopped at the `settings` step with "readback differs" although GitHub had applied the settings, and `--rollback` could not restore GitHub's default squash title. The script now waits out the read lag and restores the squash title with its message. ([#635](https://github.com/quokkify/ci-kit/pull/635))
- **release:** make a back-merge wait for its own checks — A back-merge pull request could merge seconds after it opened, before its own checks ran: its head was the release commit, which `main` had already checked. The branch now starts with a commit of its own, so a failing check keeps the pull request open instead of turning `dev` red. ([#644](https://github.com/quokkify/ci-kit/pull/644))

<details><summary>Internal changes (6 PRs)</summary>

**Dependencies**

- actions/setup-node v7.1.0 → v7.2.0 ([#642](https://github.com/quokkify/ci-kit/pull/642))
- corepack 0.36.0 → 0.37.0 ([#640](https://github.com/quokkify/ci-kit/pull/640))
- node 24.22.3 → 24.23.0 ([#642](https://github.com/quokkify/ci-kit/pull/642))
- renovate 45.17.1 → 45.28.5 ([#631](https://github.com/quokkify/ci-kit/pull/631))
- uv 0.13.10 → 0.13.13 ([#628](https://github.com/quokkify/ci-kit/pull/628))

**Maintenance**

- **renovate:** update the shared presets to v0.7.0 ([#638](https://github.com/quokkify/ci-kit/pull/638))
- update quokkify/ci-kit to v4.5.1 ([#639](https://github.com/quokkify/ci-kit/pull/639))

</details>

## [4.5.1](https://github.com/quokkify/ci-kit/compare/v4.5.0...v4.5.1) (2026-12-11)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed

### 🐛 Fixed

- **templates:** stop updates from failing Prettier and drift checks — The 4.5.0 template update failed `prettier --check` on `docs/ci-kit.md` in projects that format their whole tree. In the branch flow, `ci / plan` reported drift on a fresh render with version files declared. Both are fixed; the release declaration now renders in block style. ([#633](https://github.com/quokkify/ci-kit/pull/633))

## [4.5.0](https://github.com/quokkify/ci-kit/compare/v4.4.0...v4.5.0) (2026-12-11)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 3 new · 2 internal

### ✨ New

- **release:** add an opt-in release-branch flow from dev to main — The `release` module can now render a release-branch flow instead of Release Please. Answer `release_flow: branch` to get a `Release` workflow that cuts `release/X.Y.Z` from `dev`, tags the merge into `main`, publishes and back-merges into `dev`. The default stays `release-please`. ([#630](https://github.com/quokkify/ci-kit/pull/630))
  ```bash
  gh workflow run release.yml --ref dev -f bump=auto -f dry-run=true
  ```
- **release:** add migration and doctor tools for the branch flow — Maintainers can move a repository to the `dev → release/X.Y.Z → main` flow with `scripts/migrate_release_flow.py` (dry-run by default, `--rollback` returns it to trunk) and check the result with `ci-kit release doctor`. Push workflows now also run on `dev`. ([#632](https://github.com/quokkify/ci-kit/pull/632))
  ```bash
  export GH_TOKEN=...   # an administrator's token; never passed as an argument
  python scripts/migrate_release_flow.py --repo OWNER/REPO                                   # plan only
  python scripts/migrate_release_flow.py --repo OWNER/REPO --apply --report migration.json
  ci-kit release doctor --repository OWNER/REPO
  python scripts/migrate_release_flow.py --repo OWNER/REPO --rollback --apply --settings-from migration.json
  ```
- **release:** add the engine core for the dev-to-main release flow — No behaviour changes yet. This adds the core of the release engine that will replace Release Please in the `feature → dev → main` flow: version calculation, version-file updates and release-notes rendering. Nothing calls it until the flow commands and workflows arrive in later releases. ([#626](https://github.com/quokkify/ci-kit/pull/626))

<details><summary>Internal changes (2 PRs)</summary>

**Dependencies**

- renovate 44.256.1 → 45.17.1 · major ([#624](https://github.com/quokkify/ci-kit/pull/624))

**Maintenance**

- update quokkify/ci-kit to v4.4.0 ([#629](https://github.com/quokkify/ci-kit/pull/629))

</details>

## [4.4.0](https://github.com/quokkify/ci-kit/compare/v4.3.7...v4.4.0) (2026-12-03)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 new · 7 internal

### ✨ New

- **setup-java-gradle:** warm one Gradle cache for a whole matrix ([#625](https://github.com/quokkify/ci-kit/issues/625)) ([a1faa3f](https://github.com/quokkify/ci-kit/commit/a1faa3fe1278fa217e16b132a2740bb1b47a9c4a)), closes [#596](https://github.com/quokkify/ci-kit/issues/596)

<details><summary>Internal changes (7 PRs)</summary>

**Dependencies**

- cython → v3.3.2 ([#621](https://github.com/quokkify/ci-kit/pull/621))
- github/codeql-action 1bd86f2 → 915412f ([#620](https://github.com/quokkify/ci-kit/pull/620))
- poetry 2.5.1 → 2.5.2 ([#622](https://github.com/quokkify/ci-kit/pull/622))
- uv 0.13.9 → 0.13.10 ([#623](https://github.com/quokkify/ci-kit/pull/623))

**Maintenance**

- **pip-compile:** refresh pip-compile outputs ([#618](https://github.com/quokkify/ci-kit/pull/618))
- update quokkify/ci-kit to v4.3.7 ([#616](https://github.com/quokkify/ci-kit/pull/616))
- **setup-java-gradle:** warm one Gradle cache for a whole matrix — `setup-java-gradle` can now warm one complete Gradle dependency cache per run: a `warm` job resolves every dependency and saves it, `restore` jobs read it without saving, and a changed build file downloads only the difference. Opt in with `dependency-cache-mode`; the default is unchanged. ([#625](https://github.com/quokkify/ci-kit/pull/625))
  ```yaml
  jobs:
    warm-gradle-cache:
      runs-on: ubuntu-latest
      steps:
        - uses: quokkify/ci-kit/actions/checkout@<sha> # vX.Y.Z
        - id: setup
          uses: quokkify/ci-kit/actions/setup-java-gradle@<sha> # vX.Y.Z
          with:
            dependency-cache-mode: warm
        - uses: quokkify/ci-kit/actions/gradle-retry@<sha> # vX.Y.Z
          with:
            command: ${{ steps.setup.outputs.resolve-dependencies-command }}

    build:
      needs: warm-gradle-cache
      runs-on: ubuntu-latest
      steps:
        - uses: quokkify/ci-kit/actions/checkout@<sha> # vX.Y.Z
        - uses: quokkify/ci-kit/actions/setup-java-gradle@<sha> # vX.Y.Z
          with:
            dependency-cache-mode: restore
  ```

</details>

## [4.3.7](https://github.com/quokkify/ci-kit/compare/v4.3.6...v4.3.7) (2026-11-21)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 8 fixed · 11 internal

### 🐛 Fixed

- **core:** let template updates push workflow changes via a secret — The `Update project template` workflow can now push updates that change workflow files: set a `TEMPLATE_UPDATE_TOKEN` repository secret. Without it, such an update stops before the push with `CIK-CORE-031`, naming the files and the fix, instead of GitHub's push rejection. ([#601](https://github.com/quokkify/ci-kit/pull/601))

  > **Migration**
  >
  > Only repositories that run `Update project template` themselves (private repositories; public ones are also served by the fleet automation) need to act:
  >
  > 1. Create a fine-grained personal access token with an expiry date, for that one repository only, with `Contents: Read and write` and `Workflows: Read and write`. (A GitHub App installation token expires after an hour and cannot be stored as a secret.)
  > 2. Store it as the repository secret `TEMPLATE_UPDATE_TOKEN` (`gh secret set TEMPLATE_UPDATE_TOKEN --repo <owner>/<repo>`).
  > 3. The current consumer workflow cannot push its own update, so take this release once by hand (`ci-kit update --repo . --to <release>`, then open the PR) or rerun the workflow after adding the secret once this version is installed.
  >
  > Repositories that skip this keep working; updates that change workflow files fail with `CIK-CORE-031` and a pointer to these steps.
- **fleet:** merge only verified template PRs, never via auto-merge — The daily fleet merge pass now merges a template-update PR only when its head is exactly the commit the updater produced, and merges it itself instead of arming GitHub auto-merge. PRs whose branch carries other commits or files are skipped; maintainers merge those by hand. ([#604](https://github.com/quokkify/ci-kit/pull/604))
- **fleet:** merge template PRs held back by a replaced cancelled check — The daily fleet merge pass no longer skips a template-update PR because of a check run that was cancelled and then replaced by a newer, successful run. Such PRs were reported as having failed CI and were never merged. ([#599](https://github.com/quokkify/ci-kit/pull/599))
- **gradle-retry:** ride out Maven Central throttling — `gradle-retry` now rides out Maven Central throttling. `--refresh-dependencies` is used on only one retry, and a `Could not find` from Central or the Plugin Portal is retried with backoff. Defaults change to 4 attempts with a 20 s initial delay, about 4.5–6 minutes of waiting. ([#597](https://github.com/quokkify/ci-kit/pull/597))
- **release:** publish legacy Release notes PR sections — A PR section titled `## Release notes` (the heading of pre-v4.3.0 pull request templates) is now published in the release notes instead of being dropped silently. ([#600](https://github.com/quokkify/ci-kit/pull/600))
- **security:** keep scanning languages a PR's base branch declares — On pull requests, CodeQL now also analyzes the languages whose modules the base branch declares, so removing a module's Copier answers file in a pull request no longer removes that language from analysis. If the base commit cannot be read, the CodeQL plan job fails. ([#602](https://github.com/quokkify/ci-kit/pull/602))
- **security:** lock fleet installs and narrow release token permissions — The reusable Release Please workflow now gives each job only the token permissions it uses and no longer leaves the job token in the checkout's Git config. Callers keep granting `contents: write` and `pull-requests: write`; nothing changes for them. ([#603](https://github.com/quokkify/ci-kit/pull/603))
- **validate:** keep pull request modules out of Validate's plan job — Validate's `plan` job now installs and runs ci-kit with Python's isolated mode outside the pull request checkout, so modules committed to a pull request can no longer change which components Validate runs or what `ci / gate` requires. ([#608](https://github.com/quokkify/ci-kit/pull/608))

<details><summary>Internal changes (11 PRs)</summary>

**Dependencies**

- github/codeql-action 33d7b85 → 1bd86f2 ([#610](https://github.com/quokkify/ci-kit/pull/610))
- pyyaml 6.0.3 → 6.0.4 ([#611](https://github.com/quokkify/ci-kit/pull/611))
- quokkify/allure-report-action v0.5.4 → v0.5.5 ([#613](https://github.com/quokkify/ci-kit/pull/613))
- quokkify/compose-health-check-action v2.4.0 → v2.4.1 ([#615](https://github.com/quokkify/ci-kit/pull/615))
- quokkify/gh-pages-subdir-action v0.1.2 → v0.1.3 ([#614](https://github.com/quokkify/ci-kit/pull/614), [#615](https://github.com/quokkify/ci-kit/pull/615))
- renovate 44.252.8 → 44.256.1 ([#593](https://github.com/quokkify/ci-kit/pull/593), [#607](https://github.com/quokkify/ci-kit/pull/607), [#609](https://github.com/quokkify/ci-kit/pull/609))

**Maintenance**

- **renovate:** adopt the supply-chain hardening and stack grouping presets ([#612](https://github.com/quokkify/ci-kit/pull/612))
- **suites:** stop unit tests failing when Git repacks a fixture mid-clone ([#598](https://github.com/quokkify/ci-kit/pull/598))
- update quokkify/ci-kit to v4.3.6 ([#592](https://github.com/quokkify/ci-kit/pull/592))

</details>

## [4.3.6](https://github.com/quokkify/ci-kit/compare/v4.3.5...v4.3.6) (2026-11-19)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed · 14 internal

### 🐛 Fixed

- **renovate:** stop pip updates failing on two-part releases like 26.3 — Renovate could not update pip to releases without a patch number (for example 26.3): the update showed up as "Errored" on the Dependency Dashboard and was retried forever. The pip version pin in generated Renovate configs now accepts both `26.3` and `26.2.2`. ([#588](https://github.com/quokkify/ci-kit/pull/588))

<details><summary>Internal changes (14 PRs)</summary>

**Dependencies**

- actions/setup-java v6.2.0 → v6.3.0 ([#585](https://github.com/quokkify/ci-kit/pull/585))
- node 24.22.2 → 24.22.3 ([#585](https://github.com/quokkify/ci-kit/pull/585))
- pip 26.2.2 → 26.3 ([#589](https://github.com/quokkify/ci-kit/pull/589))
- renovate 44.222.1 → 44.252.8 (9 PRs, [#576](https://github.com/quokkify/ci-kit/pull/576)–[#591](https://github.com/quokkify/ci-kit/pull/591))
- uv 0.13.7 → 0.13.9 ([#584](https://github.com/quokkify/ci-kit/pull/584), [#590](https://github.com/quokkify/ci-kit/pull/590))

**Maintenance**

- update quokkify/ci-kit to v4.3.5 ([#577](https://github.com/quokkify/ci-kit/pull/577))

</details>

## [4.3.5](https://github.com/quokkify/ci-kit/compare/v4.3.4...v4.3.5) (2026-11-08)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed · 2 internal

### 🐛 Fixed

- **gradle-retry:** retry transient plugin resolution failures — `gradle-retry` now retries a transient Gradle plugin portal outage (`UnknownPluginException` … `could not resolve plugin artifact`) with the same bounded backoff as repository HTTP 429/403. ([#575](https://github.com/quokkify/ci-kit/pull/575))

<details><summary>Internal changes (2 PRs)</summary>

**Dependencies**

- renovate 44.222.0 → 44.222.1 ([#571](https://github.com/quokkify/ci-kit/pull/571))

**Maintenance**

- update quokkify/ci-kit to v4.3.4 ([#572](https://github.com/quokkify/ci-kit/pull/572))

</details>

## [4.3.4](https://github.com/quokkify/ci-kit/compare/v4.3.3...v4.3.4) (2026-11-08)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed

### 🐛 Fixed

- **actions:** retry Gradle repository 429/403 as Gradle prints them — `gradle-retry` now actually retries transient Maven repository HTTP 429/403 failures. Gradle prints the failed request and its status on two lines, which the previous pattern never matched, so those retries were silently skipped. ([#570](https://github.com/quokkify/ci-kit/pull/570))

## [4.3.3](https://github.com/quokkify/ci-kit/compare/v4.3.2...v4.3.3) (2026-11-08)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed · 6 internal

### 🐛 Fixed

- **ci:** retry transient GitHub download and API failures — CI no longer fails on short GitHub outages: actionlint and gitleaks downloads retry transient errors (such as HTTP 504), and `github-script` steps in the Allure and runner-detection workflows retry 429/5xx API responses. Consumers get the gitleaks fix through a Copier update; reusable workflows pick it up on the next version bump. ([#569](https://github.com/quokkify/ci-kit/pull/569))

<details><summary>Internal changes (6 PRs)</summary>

**Dependencies**

- quokkify/allure-report-action v0.5.3 → v0.5.4 ([#561](https://github.com/quokkify/ci-kit/pull/561))
- quokkify/gh-pages-subdir-action v0.1.1 → v0.1.2 ([#563](https://github.com/quokkify/ci-kit/pull/563), [#564](https://github.com/quokkify/ci-kit/pull/564))
- renovate 44.221.5 → 44.222.0 ([#566](https://github.com/quokkify/ci-kit/pull/566), [#568](https://github.com/quokkify/ci-kit/pull/568))

**Maintenance**

- update quokkify/ci-kit to v4.3.2 ([#559](https://github.com/quokkify/ci-kit/pull/559))

</details>

## [4.3.2](https://github.com/quokkify/ci-kit/compare/v4.3.1...v4.3.2) (2026-11-07)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed · 1 internal

### 🐛 Fixed

- **allure:** let trusted Pages publish the generated report again — Trusted Allure Pages publication works again: since 4.3.0 the Pages job failed on every fresh same-repository PR with "component artifacts contain no *-result.json at the artifact root". Repositories on 4.3.0/4.3.1 recover after updating to the release that carries this fix; no input changes are needed. ([#560](https://github.com/quokkify/ci-kit/pull/560))

<details><summary>Internal changes (1 PR)</summary>

**Dependencies**

- renovate 44.221.4 → 44.221.5 ([#556](https://github.com/quokkify/ci-kit/pull/556))

</details>

## [4.3.1](https://github.com/quokkify/ci-kit/compare/v4.3.0...v4.3.1) (2026-11-07)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 1 fixed

### 🐛 Fixed

- **core:** keep Prettier checks green after the PR contract update — Repositories that run `prettier --check` no longer fail after the ci-kit update: the generated `.github/workflows/pr-contract.yml` now lists its trigger types one per line, which is already Prettier style. ([#557](https://github.com/quokkify/ci-kit/pull/557))

## [4.3.0](https://github.com/quokkify/ci-kit/compare/v4.2.0...v4.3.0) (2026-11-07)

<!-- project-toolkit:release-notes v2 -->
**At a glance:** 5 new · 3 fixed · 14 internal

### ✨ New

- **actions:** publish Gradle Problems Report in job summary ([#552](https://github.com/quokkify/ci-kit/pull/552))
- **allure:** expose opt-in pyramid advisory gates in reusable publisher ([#549](https://github.com/quokkify/ci-kit/pull/549))
- **core:** add PR title checklist and document branch naming rules ([#550](https://github.com/quokkify/ci-kit/pull/550))
- **modules:** upload allure results by default in allure component mode ([#551](https://github.com/quokkify/ci-kit/pull/551))
- **release:** compact release notes with collapsed internal changes — Release notes are now short: an "At a glance" line, breaking changes with their migration steps in a warning box, one line per user-facing PR, and dependency, CI and chore changes in one collapsed "Internal changes" list with real `from → to` versions. ([#555](https://github.com/quokkify/ci-kit/pull/555))

### 🐛 Fixed

- **actions:** escape workflow commands in action error output ([#553](https://github.com/quokkify/ci-kit/pull/553))
- **allure:** fail component mode when results are not at the artifact root ([#546](https://github.com/quokkify/ci-kit/pull/546))
- **rollout:** retry transient GitHub reads in the fleet CI gate ([#545](https://github.com/quokkify/ci-kit/pull/545))

<details><summary>Internal changes (14 PRs)</summary>

**Dependencies**

- actions/setup-java v6.1.0 → v6.2.0 ([#544](https://github.com/quokkify/ci-kit/pull/544))
- allure 3.22.1 → 3.33.0 ([#543](https://github.com/quokkify/ci-kit/pull/543))
- docker/login-action v4.7.0 → v4.8.0 ([#544](https://github.com/quokkify/ci-kit/pull/544))
- github/codeql-action 9b32540 → 33d7b85 ([#544](https://github.com/quokkify/ci-kit/pull/544))
- renovate 44.190.2 → 44.221.4 (9 PRs, [#532](https://github.com/quokkify/ci-kit/pull/532)–[#554](https://github.com/quokkify/ci-kit/pull/554))
- uv 0.13.6 → 0.13.7 ([#542](https://github.com/quokkify/ci-kit/pull/542))

**Maintenance**

- **actions:** cover gradle-retry 429 exhaustion and malformed inputs ([#548](https://github.com/quokkify/ci-kit/pull/548))
- update quokkify/ci-kit to v4.2.0 ([#533](https://github.com/quokkify/ci-kit/pull/533))

</details>

## [4.2.0](https://github.com/quokkify/ci-kit/compare/v4.1.0...v4.2.0) (2026-10-29)


### ✨ Features

* **java:** run tests as one job per build module ([#531](https://github.com/quokkify/ci-kit/issues/531)) ([b9f9844](https://github.com/quokkify/ci-kit/commit/b9f984422345cc17de60178badc4c79ab0091eb6))


### 🐛 Bug Fixes

* **fleet:** gate add-module pilots on their branch again ([#522](https://github.com/quokkify/ci-kit/issues/522)) ([503ce55](https://github.com/quokkify/ci-kit/commit/503ce55db33cd449e37a254ee65f845c18c71d7d))


### 📦 Dependencies

* **github-actions:** update github actions non-major updates ([#526](https://github.com/quokkify/ci-kit/issues/526)) ([9d37b0e](https://github.com/quokkify/ci-kit/commit/9d37b0e547a9bdb407b1fa38122b90f9016868ce))
* **renovate:** update renovate to v44.190.1 ([#525](https://github.com/quokkify/ci-kit/issues/525)) ([a79eb59](https://github.com/quokkify/ci-kit/commit/a79eb5993e441cf63af46d0a9773b4357c9ab9a4))
* **renovate:** update renovate to v44.190.2 ([#528](https://github.com/quokkify/ci-kit/issues/528)) ([954cf88](https://github.com/quokkify/ci-kit/commit/954cf8857eb6a9e6a8709a20b321d9a46a4d820e))
* **uv:** update uv to v0.13.6 ([#527](https://github.com/quokkify/ci-kit/issues/527)) ([dea4752](https://github.com/quokkify/ci-kit/commit/dea475284f78f9e2b14b52b1b51803956f0fdfd5))

## [4.1.0](https://github.com/quokkify/ci-kit/compare/v4.0.1...v4.1.0) (2026-10-28)


### ✨ Features

* **labels:** sync org labels through the labels module ([#467](https://github.com/quokkify/ci-kit/issues/467)) ([035f140](https://github.com/quokkify/ci-kit/commit/035f140b0b718d3c2b97f9bdd2dd2ea332f796a9))


### 📦 Dependencies

* **allure:** update allure to v3.22.0 ([#514](https://github.com/quokkify/ci-kit/issues/514)) ([230a2b0](https://github.com/quokkify/ci-kit/commit/230a2b079caced629c2c23282974eb56ea4dabc4))
* **allure:** update allure to v3.22.1 ([#517](https://github.com/quokkify/ci-kit/issues/517)) ([1e96770](https://github.com/quokkify/ci-kit/commit/1e967705f170fee97392830af2ac6f78222d4173))
* **github-actions:** update actions/setup-python action to v7.1.0 ([#515](https://github.com/quokkify/ci-kit/issues/515)) ([7e4ffa2](https://github.com/quokkify/ci-kit/commit/7e4ffa2763958cb7bea423638f8de4bfa6702938))
* **github-actions:** update docker/login-action action to v4.7.0 ([#520](https://github.com/quokkify/ci-kit/issues/520)) ([7414b18](https://github.com/quokkify/ci-kit/commit/7414b189f2c297620aed4181700f0272b88ed951))
* **pip:** update pip to v26.2.2 ([#521](https://github.com/quokkify/ci-kit/issues/521)) ([2f9cb30](https://github.com/quokkify/ci-kit/commit/2f9cb3076beaf1a21a4fbdae11fe0917742da186))
* **renovate:** update renovate to v44.181.0 ([#506](https://github.com/quokkify/ci-kit/issues/506)) ([5d48201](https://github.com/quokkify/ci-kit/commit/5d48201bfe3b92154e14453750487d6a708d2ca0))
* **renovate:** update renovate to v44.181.1 ([#512](https://github.com/quokkify/ci-kit/issues/512)) ([bd48eb2](https://github.com/quokkify/ci-kit/commit/bd48eb2df041d85cbebd9b1f2ea41d3131d0ab62))
* **renovate:** update renovate to v44.181.5 ([#516](https://github.com/quokkify/ci-kit/issues/516)) ([c0d2082](https://github.com/quokkify/ci-kit/commit/c0d2082215cac02a6a229681232e69d1aeafe944))
* **renovate:** update renovate to v44.182.2 ([#518](https://github.com/quokkify/ci-kit/issues/518)) ([9944772](https://github.com/quokkify/ci-kit/commit/9944772edde1aa8f6f8836cc580242fd8b9135ca))
* **renovate:** update renovate to v44.190.0 ([#519](https://github.com/quokkify/ci-kit/issues/519)) ([cad68e4](https://github.com/quokkify/ci-kit/commit/cad68e4fc112899fe3b9c390f43d2359ee37b427))
* **uv:** update uv to v0.13.5 ([#513](https://github.com/quokkify/ci-kit/issues/513)) ([27a63bd](https://github.com/quokkify/ci-kit/commit/27a63bde47e8e8e87c1eae4634e61ad91e61e6cc))

## [4.0.1](https://github.com/quokkify/ci-kit/compare/v4.0.0...v4.0.1) (2026-10-24)


### 🐛 Bug Fixes

* **fleet:** move project-owned toolkit references with the module update ([#508](https://github.com/quokkify/ci-kit/issues/508)) ([3dc9756](https://github.com/quokkify/ci-kit/commit/3dc97560a53231e38dcac1f6a6c6c1cc035e8143))

## [4.0.0](https://github.com/quokkify/ci-kit/compare/v3.11.2...v4.0.0) (2026-10-24)


### ⚠ BREAKING CHANGES

* module: legacy, template/ and .copier-answers.yml are gone; migrate with ci-kit v3.11.x (docs/errors/CIK-CORE-030.md).

### ✨ Features

* remove the legacy template ([#505](https://github.com/quokkify/ci-kit/issues/505)) ([95bbd52](https://github.com/quokkify/ci-kit/commit/95bbd52e8bdabf2d214377a8af3b53e5a50cde6b))


### 📦 Dependencies

* **renovate:** update renovate to v44.178.5 ([#496](https://github.com/quokkify/ci-kit/issues/496)) ([a0561d6](https://github.com/quokkify/ci-kit/commit/a0561d6b3e8f1990e876da1a76598924d95e1eb0))

## [3.11.2](https://github.com/quokkify/ci-kit/compare/v3.11.1...v3.11.2) (2026-10-23)


### 🐛 Bug Fixes

* **fleet:** verify pilot CodeQL by workflow, not the code-scanning check ([#502](https://github.com/quokkify/ci-kit/issues/502)) ([84fbaf6](https://github.com/quokkify/ci-kit/commit/84fbaf6dec36b5d367366b86a64a3998fd424323))

## [3.11.1](https://github.com/quokkify/ci-kit/compare/v3.11.0...v3.11.1) (2026-10-23)


### 🐛 Bug Fixes

* **security:** render a non-empty CodeQL override the way Prettier formats it ([#500](https://github.com/quokkify/ci-kit/issues/500)) ([f623b50](https://github.com/quokkify/ci-kit/commit/f623b50f65a6a9ade3afcf98747bd7b2e7e98914))

## [3.11.0](https://github.com/quokkify/ci-kit/compare/v3.10.0...v3.11.0) (2026-10-23)


### ✨ Features

* **modules:** add gitleaks, codeql and allure repository options ([#497](https://github.com/quokkify/ci-kit/issues/497)) ([577923c](https://github.com/quokkify/ci-kit/commit/577923c92cff167254b1a13541811ce49614a4ea))

## [3.10.0](https://github.com/quokkify/ci-kit/compare/v3.9.0...v3.10.0) (2026-10-23)


### ✨ Features

* **modules:** hand every legacy area to modules and add migrate-legacy ([#495](https://github.com/quokkify/ci-kit/issues/495)) ([5acfb7e](https://github.com/quokkify/ci-kit/commit/5acfb7ed493ff51df7b235ba3d4e102e04941843))


### 📦 Dependencies

* **renovate:** update renovate to v44.176.2 ([#479](https://github.com/quokkify/ci-kit/issues/479)) ([a970466](https://github.com/quokkify/ci-kit/commit/a9704667997086182c5bffcea4b5109726c7ce8d))
* **renovate:** update renovate to v44.176.3 ([#494](https://github.com/quokkify/ci-kit/issues/494)) ([b1b182a](https://github.com/quokkify/ci-kit/commit/b1b182a2f4854d0063b881924ffef40dac159747))

## [3.9.0](https://github.com/quokkify/ci-kit/compare/v3.8.0...v3.9.0) (2026-10-22)


### ✨ Features

* **template:** remove legacy validate and refuse repositories that still use it ([#485](https://github.com/quokkify/ci-kit/issues/485)) ([b55de3a](https://github.com/quokkify/ci-kit/commit/b55de3a9170e48a3079168efc647a5e0896fcea5))

## [3.8.0](https://github.com/quokkify/ci-kit/compare/v3.7.0...v3.8.0) (2026-10-22)


### ✨ Features

* **ci:** manual merge-ready input for the fleet workflow ([#474](https://github.com/quokkify/ci-kit/issues/474)) ([e689482](https://github.com/quokkify/ci-kit/commit/e689482dde1ac63276010a8a84825b44b2770e0c))


### 🐛 Bug Fixes

* **migrate:** roll back ignored files the migration created ([#482](https://github.com/quokkify/ci-kit/issues/482)) ([0e27e4e](https://github.com/quokkify/ci-kit/commit/0e27e4e35268e04854a30e16408881cdf8e7e3d0))
* **migration:** revert re-adds only the checks the switch removed ([#478](https://github.com/quokkify/ci-kit/issues/478)) ([8b2e08a](https://github.com/quokkify/ci-kit/commit/8b2e08af6eb950689b3c986fc73b95fc6ff2e85e))
* **modules:** reject an empty component *_version at copy time ([#481](https://github.com/quokkify/ci-kit/issues/481)) ([d76cc4c](https://github.com/quokkify/ci-kit/commit/d76cc4c7723ad4ecda0e461fdf4bff5648c4153c))
* **tests:** report a failed subprocess's captured output ([#477](https://github.com/quokkify/ci-kit/issues/477)) ([af26474](https://github.com/quokkify/ci-kit/commit/af2647457a0fbb2348edfe9f2049e28bf38b5c1c))


### ♻️ Refactoring

* **ci-kit:** take module inputs from their single sources ([#484](https://github.com/quokkify/ci-kit/issues/484)) ([b778ddd](https://github.com/quokkify/ci-kit/commit/b778ddd4541c7dcceed5b15e5e722715ada69afc))
* **rollout:** derive pilot template checks from the pilot revision ([#480](https://github.com/quokkify/ci-kit/issues/480)) ([caafd25](https://github.com/quokkify/ci-kit/commit/caafd25a589a524e28b6d6180d3fa661a421add7))


### 🧹 Chores

* stop tracking oh-my-claudecode runtime state ([#476](https://github.com/quokkify/ci-kit/issues/476)) ([79370ec](https://github.com/quokkify/ci-kit/commit/79370ecb17ceff6ee3ad940b1edbe282fd8c730e))

## [3.7.0](https://github.com/quokkify/ci-kit/compare/v3.6.1...v3.7.0) (2026-10-22)


### ✨ Features

* **fleet:** merge ready template-update PRs directly ([#471](https://github.com/quokkify/ci-kit/issues/471)) ([f862c9b](https://github.com/quokkify/ci-kit/commit/f862c9bbe80fe3112d4b1f5146fb4241fb358c17))


### 📦 Dependencies

* **renovate:** update renovate to v44.175.0 ([#469](https://github.com/quokkify/ci-kit/issues/469)) ([ae19d14](https://github.com/quokkify/ci-kit/commit/ae19d141f4f7ef7aae11c0b627297678a3d0ff20))

## [3.6.1](https://github.com/quokkify/ci-kit/compare/v3.6.0...v3.6.1) (2026-10-22)


### 🐛 Bug Fixes

* **rollout:** map handed-off component checks to ci / gate for pilots ([#465](https://github.com/quokkify/ci-kit/issues/465)) ([71897f9](https://github.com/quokkify/ci-kit/commit/71897f902f8db4d04b87b22a44450f0b6e29ccd2))


### 📦 Dependencies

* **analyze:** update github/codeql-action/analyze digest to 9b32540 ([#461](https://github.com/quokkify/ci-kit/issues/461)) ([3e88c86](https://github.com/quokkify/ci-kit/commit/3e88c86cdeb199f8fedd2dfd13a46fa85c1d1945))
* **github-actions:** update github actions non-major updates ([#462](https://github.com/quokkify/ci-kit/issues/462)) ([9344e06](https://github.com/quokkify/ci-kit/commit/9344e06b1f4661518cb4fa1a9b3dc112b04cf71f))
* **init:** update github/codeql-action/init digest to 9b32540 ([#463](https://github.com/quokkify/ci-kit/issues/463)) ([caa43c4](https://github.com/quokkify/ci-kit/commit/caa43c4051965891a0f37345305b9acb1a2c3991))
* **renovate:** update renovate to v44.172.1 ([#447](https://github.com/quokkify/ci-kit/issues/447)) ([6bf45eb](https://github.com/quokkify/ci-kit/commit/6bf45eb294cfb63d75f459d1c8c6505509bcaca9))

## [3.6.0](https://github.com/quokkify/ci-kit/compare/v3.5.0...v3.6.0) (2026-10-21)


### ✨ Features

* **fleet:** opt-in auto-merge for Copier update pull requests ([#455](https://github.com/quokkify/ci-kit/issues/455)) ([165cdb3](https://github.com/quokkify/ci-kit/commit/165cdb37ec72126a41399c8a3c993cd42b8c6b14))


### 🐛 Bug Fixes

* **allure:** materialize external artifacts per artifact ([#460](https://github.com/quokkify/ci-kit/issues/460)) ([513d212](https://github.com/quokkify/ci-kit/commit/513d21226e3e5ddbbf1cac9bbd9c358ecadf83c6))
* **fleet:** report each rollout repository once and credit the pilot gate ([#457](https://github.com/quokkify/ci-kit/issues/457)) ([ece129d](https://github.com/quokkify/ci-kit/commit/ece129d7696a44a1f2d65e983a158913681e5b66))

## [3.5.0](https://github.com/quokkify/ci-kit/compare/v3.4.0...v3.5.0) (2026-10-21)


### ✨ Features

* **migration:** migrate repositories with language components ([#454](https://github.com/quokkify/ci-kit/issues/454)) ([0f29424](https://github.com/quokkify/ci-kit/commit/0f29424af81a22aae8febb75821f0b666b65348d))

## [3.4.0](https://github.com/quokkify/ci-kit/compare/v3.3.0...v3.4.0) (2026-10-21)


### ✨ Features

* **fleet:** verdict-first fleet update report ([#453](https://github.com/quokkify/ci-kit/issues/453)) ([8865f65](https://github.com/quokkify/ci-kit/commit/8865f659298a53f47375e192b2c2a5add972b8b6))
* **modules:** add python, node and docker modules ([#452](https://github.com/quokkify/ci-kit/issues/452)) ([a48c11b](https://github.com/quokkify/ci-kit/commit/a48c11bbb6c7ba0a1c96e1461a625da5d6180fbf))


### 🐛 Bug Fixes

* **release:** fail when the release config drops deps commits ([#445](https://github.com/quokkify/ci-kit/issues/445)) ([ecaac35](https://github.com/quokkify/ci-kit/commit/ecaac358c9d2219eec94a0c5897268863c9f29c3))

## [3.3.0](https://github.com/quokkify/ci-kit/compare/v3.2.3...v3.3.0) (2026-10-21)


### ✨ Features

* **migration:** switch required checks in an unmanaged repository ruleset ([#446](https://github.com/quokkify/ci-kit/issues/446)) ([66863d6](https://github.com/quokkify/ci-kit/commit/66863d606cdba703726a05b37ceaea8eabbc261f))

## [3.2.3](https://github.com/quokkify/ci-kit/compare/v3.2.2...v3.2.3) (2026-10-21)


### 🐛 Bug Fixes

* **rollout:** wait for the skills gitleaks check ([#439](https://github.com/quokkify/ci-kit/issues/439)) ([c64c70e](https://github.com/quokkify/ci-kit/commit/c64c70e3f65ff09f5fceba2f14ad3f231102cdb0))


### 📦 Dependencies

* **analyze:** update github/codeql-action/analyze digest to 6f2ac81 ([#436](https://github.com/quokkify/ci-kit/issues/436)) ([69dedd7](https://github.com/quokkify/ci-kit/commit/69dedd7188841ebb5e228837fbbf9de9e53a1012))
* **init:** update github/codeql-action/init digest to 6f2ac81 ([#437](https://github.com/quokkify/ci-kit/issues/437)) ([f862347](https://github.com/quokkify/ci-kit/commit/f8623470c4d1a4b69b9c5c21eaa0d37a5380fccf))
* **uv:** update uv to v0.13.4 [security] ([#443](https://github.com/quokkify/ci-kit/issues/443)) ([af30549](https://github.com/quokkify/ci-kit/commit/af30549621c24ecf903c353035a419707cee0f1d))


### 🚀 Performance

* **ci:** recalibrate suite weights from CI timings ([#442](https://github.com/quokkify/ci-kit/issues/442)) ([bb86e25](https://github.com/quokkify/ci-kit/commit/bb86e25af991fddc0df304a3b2b8df27d3072458))
* **ci:** run unit suites in parallel shards and gate releases only on tagged revisions ([#438](https://github.com/quokkify/ci-kit/issues/438)) ([3baef95](https://github.com/quokkify/ci-kit/commit/3baef95cdcfdfa46b2df681c231b45702f5695b2))

## [3.2.2](https://github.com/quokkify/ci-kit/compare/v3.2.1...v3.2.2) (2026-10-21)


### 🐛 Bug Fixes

* **ci-kit:** show plan failure codes in the gate summary ([#415](https://github.com/quokkify/ci-kit/issues/415)) ([a2193cf](https://github.com/quokkify/ci-kit/commit/a2193cfb87c08038c18a241ec98541a8225f9c5c))
* **ci:** install CodeQL render dependencies from pyproject ([#418](https://github.com/quokkify/ci-kit/issues/418)) ([07c9e2e](https://github.com/quokkify/ci-kit/commit/07c9e2e9790538eb15a4348b11444b8cfde85930))


### 📦 Dependencies

* **allure:** update allure to v3.21.0 ([#434](https://github.com/quokkify/ci-kit/issues/434)) ([0c2bc29](https://github.com/quokkify/ci-kit/commit/0c2bc2923ad9590bb1af382ed78628db1391b49c))
* **copier:** update copier to v9.19.0 ([#420](https://github.com/quokkify/ci-kit/issues/420)) ([ce236ad](https://github.com/quokkify/ci-kit/commit/ce236adeccb1bb59ff5146f79de26de2fc379309))
* **copier:** update copier to v9.19.1 ([#429](https://github.com/quokkify/ci-kit/issues/429)) ([75c0c1d](https://github.com/quokkify/ci-kit/commit/75c0c1df1c231812a552a7b087ae1cb10f279553))
* **github-actions:** update github actions non-major updates ([#433](https://github.com/quokkify/ci-kit/issues/433)) ([826c3ac](https://github.com/quokkify/ci-kit/commit/826c3ac33fc0c8bc9e6fdd208456effc89c3a55e))
* **github-actions:** update github/codeql-action digest to 24c5418 ([#419](https://github.com/quokkify/ci-kit/issues/419)) ([e47427e](https://github.com/quokkify/ci-kit/commit/e47427e16485feeead7b25510563ec6cbde4eb37))
* **github-actions:** update python to 3.15 ([#423](https://github.com/quokkify/ci-kit/issues/423)) ([5b7371e](https://github.com/quokkify/ci-kit/commit/5b7371e222b9459412137dd2e7d5088ef240627b))
* **renovate:** update renovate to v44.150.1 ([#413](https://github.com/quokkify/ci-kit/issues/413)) ([b0b7c78](https://github.com/quokkify/ci-kit/commit/b0b7c78b566bb28ac39225f61d118c359bb22887))
* **renovate:** update renovate to v44.155.1 ([#424](https://github.com/quokkify/ci-kit/issues/424)) ([4fc3715](https://github.com/quokkify/ci-kit/commit/4fc3715335fc4bb34b322039a09305ca764490b1))
* **renovate:** update renovate to v44.155.2 ([#426](https://github.com/quokkify/ci-kit/issues/426)) ([74f518d](https://github.com/quokkify/ci-kit/commit/74f518d9f02f1419d157ba80ffac63af4c700fba))
* **renovate:** update renovate to v44.155.8 ([#427](https://github.com/quokkify/ci-kit/issues/427)) ([918d8b9](https://github.com/quokkify/ci-kit/commit/918d8b9a28d61de362e90a1425ed064289b9fa8a))
* **renovate:** update renovate to v44.164.7 ([#428](https://github.com/quokkify/ci-kit/issues/428)) ([89a0f59](https://github.com/quokkify/ci-kit/commit/89a0f596b2bcf91faaa09693e8e4a848dee396ea))
* **renovate:** update renovate to v44.165.1 ([#431](https://github.com/quokkify/ci-kit/issues/431)) ([5ae0c6f](https://github.com/quokkify/ci-kit/commit/5ae0c6fcf7725d72c935f2ae1752e030584e0c38))
* **renovate:** update renovate to v44.166.0 ([#432](https://github.com/quokkify/ci-kit/issues/432)) ([188120c](https://github.com/quokkify/ci-kit/commit/188120c15a2719323f65be0db7e656de2ff6997d))
* **renovate:** update renovate to v44.171.1 ([#435](https://github.com/quokkify/ci-kit/issues/435)) ([2288260](https://github.com/quokkify/ci-kit/commit/2288260e0e5891515c53f04724c86ed0c1642945))
* **uv:** update uv to v0.13.1 ([#430](https://github.com/quokkify/ci-kit/issues/430)) ([5970b6a](https://github.com/quokkify/ci-kit/commit/5970b6ad8c4d172b842a2b7dbada137d0553063d))

## [3.2.1](https://github.com/quokkify/ci-kit/compare/v3.2.0...v3.2.1) (2026-10-12)


### 🐛 Bug Fixes

* **fleet:** install ci_kit runtime dependencies for fleet updates ([#410](https://github.com/quokkify/ci-kit/issues/410)) ([edaa569](https://github.com/quokkify/ci-kit/commit/edaa56943af6c19ae90ca24b28b5c1f88fcb7746))


### 📦 Dependencies

* **renovate:** update renovate to v44.150.0 ([#411](https://github.com/quokkify/ci-kit/issues/411)) ([2a90527](https://github.com/quokkify/ci-kit/commit/2a905275e3a0708b2faff82979aed2a5ea5bc73c))

## [3.2.0](https://github.com/quokkify/ci-kit/compare/v3.1.1...v3.2.0) (2026-10-12)


### ✨ Features

* migrate consumers from legacy validate to modules (spec [#2](https://github.com/quokkify/ci-kit/issues/2), wave 1) ([#408](https://github.com/quokkify/ci-kit/issues/408)) ([f19b552](https://github.com/quokkify/ci-kit/commit/f19b5527b4d7c8c17ac31e51e97d48e07ba58971))
* modular CI prototype (core + java) ([#407](https://github.com/quokkify/ci-kit/issues/407)) ([f034d59](https://github.com/quokkify/ci-kit/commit/f034d5992aefbb8e7eca9a37d21e750ea869da31))


### 🐛 Bug Fixes

* **tests:** drop git-history baseline from legacy compat test ([#409](https://github.com/quokkify/ci-kit/issues/409)) ([33cdd8f](https://github.com/quokkify/ci-kit/commit/33cdd8f404b35664fca45ffe88a228cd883eb226))


### 📦 Dependencies

* **github-actions:** update python to 3.15 ([#404](https://github.com/quokkify/ci-kit/issues/404)) ([d4bd93d](https://github.com/quokkify/ci-kit/commit/d4bd93d1fa7e4d8478d7ea4ee18d444c81c6e02c))
* **renovate:** update renovate to v44.145.1 ([#394](https://github.com/quokkify/ci-kit/issues/394)) ([d775833](https://github.com/quokkify/ci-kit/commit/d775833b5b7f70268c7c265778d998fd69db5347))
* **renovate:** update renovate to v44.148.3 ([#397](https://github.com/quokkify/ci-kit/issues/397)) ([ead540a](https://github.com/quokkify/ci-kit/commit/ead540a9054c4c27aac20963f0a8d29d5b5ccc6e))
* **renovate:** update renovate to v44.148.4 ([#398](https://github.com/quokkify/ci-kit/issues/398)) ([c6182cf](https://github.com/quokkify/ci-kit/commit/c6182cf294153eb7c124f53a36d3170bf1b2590c))
* **renovate:** update renovate to v44.149.0 ([#399](https://github.com/quokkify/ci-kit/issues/399)) ([f49d78d](https://github.com/quokkify/ci-kit/commit/f49d78dbdaf127f93f26404a62b0c19bcb5e6682))
* **renovate:** update renovate to v44.149.1 ([#400](https://github.com/quokkify/ci-kit/issues/400)) ([904d9d8](https://github.com/quokkify/ci-kit/commit/904d9d89f718064a134fe297a5f6d61859355f61))
* **renovate:** update renovate to v44.149.2 ([#401](https://github.com/quokkify/ci-kit/issues/401)) ([2d773c4](https://github.com/quokkify/ci-kit/commit/2d773c47448140733f97f2e2d4938d11c418faeb))
* **renovate:** update renovate to v44.149.3 ([#403](https://github.com/quokkify/ci-kit/issues/403)) ([ab599ac](https://github.com/quokkify/ci-kit/commit/ab599ac1cbc858485e20dbe8891c0ece947e752c))
* **uv:** update uv to v0.12.24 ([#402](https://github.com/quokkify/ci-kit/issues/402)) ([783822d](https://github.com/quokkify/ci-kit/commit/783822dd8e596829dc673e2d5dd25686c3825dab))
* **uv:** update uv to v0.13.0 ([#405](https://github.com/quokkify/ci-kit/issues/405)) ([02b62a6](https://github.com/quokkify/ci-kit/commit/02b62a693c60c3982e9b1fa62a93c25dce5c6b2a))

## [3.1.1](https://github.com/quokkify/ci-kit/compare/v3.1.0...v3.1.1) (2026-10-08)


### 📦 Dependencies

* **allure-report-action:** update quokkify/allure-report-action to v0.5.3 ([#388](https://github.com/quokkify/ci-kit/issues/388)) ([e582be5](https://github.com/quokkify/ci-kit/commit/e582be5dc781c48c70ddeb11c3a8a90fa9061bed))
* **allure:** update allure to v3.20.1 ([#389](https://github.com/quokkify/ci-kit/issues/389)) ([da1f050](https://github.com/quokkify/ci-kit/commit/da1f05000a26802564529e27690b9c65f5ee6293))
* **analyze:** update github/codeql-action/analyze digest to 24c5418 ([#390](https://github.com/quokkify/ci-kit/issues/390)) ([9d48c84](https://github.com/quokkify/ci-kit/commit/9d48c84b01574d3e58dc21789ec03e6a6cfd8907))
* **github-actions:** update actions/setup-node action to v7.1.0 ([#382](https://github.com/quokkify/ci-kit/issues/382)) ([e8e0a3c](https://github.com/quokkify/ci-kit/commit/e8e0a3c532308a81983a03ad9717103e1b3ddb01))
* **init:** update github/codeql-action/init digest to 24c5418 ([#391](https://github.com/quokkify/ci-kit/issues/391)) ([3886a1b](https://github.com/quokkify/ci-kit/commit/3886a1bc4a1360b35a7bcb4e56c832a11ed953aa))
* **renovate:** update renovate to v44.143.0 ([#386](https://github.com/quokkify/ci-kit/issues/386)) ([23fb659](https://github.com/quokkify/ci-kit/commit/23fb6591f34ad1f9969b3167eed31eb76eb12314))

## [3.1.0](https://github.com/quokkify/ci-kit/compare/v3.0.3...v3.1.0) (2026-10-08)

<!-- project-toolkit:rich-block:start -->
### ✨ Highlights
<!-- project-toolkit:rich-release-notes pr=383 -->
**Dependency updates now appear in their own 📦 Dependencies section as `deps(scope)` instead of `chore(deps)`.** Renovate titles look like `deps(npm): update dependency react`, so the manager shows up in bold in the changelog. If your repository checks PR titles, allow the `deps` type.
<!-- project-toolkit:rich-block:end -->

### ✨ Features

* **release:** group dependency updates in a Dependencies section ([#383](https://github.com/quokkify/ci-kit/issues/383)) ([3bc6bfe](https://github.com/quokkify/ci-kit/commit/3bc6bfe6654b21180ae38aaf091b0b4fa9532a27))


### 📦 Dependencies

* **renovate:** update renovate to v44.140.0 ([#384](https://github.com/quokkify/ci-kit/issues/384)) ([ed4e899](https://github.com/quokkify/ci-kit/commit/ed4e899912a225f0de1c88a7d8a88188f32cb340))


### 🧹 Chores

* **deps:** update github actions non-major updates ([#379](https://github.com/quokkify/ci-kit/issues/379)) ([6d5d1a3](https://github.com/quokkify/ci-kit/commit/6d5d1a3c0632963e6cbfaa298459904811ada2aa))
* **deps:** update renovate to v44.133.0 ([#380](https://github.com/quokkify/ci-kit/issues/380)) ([cbb4f75](https://github.com/quokkify/ci-kit/commit/cbb4f75669709e6437d5f91dd95dd19250ef9324))

## [3.0.3](https://github.com/quokkify/ci-kit/compare/v3.0.2...v3.0.3) (2026-10-06)


### 🐛 Bug Fixes

* **fleet:** verify the q4j pilot with checks it can produce ([#377](https://github.com/quokkify/ci-kit/issues/377)) ([ab89287](https://github.com/quokkify/ci-kit/commit/ab892877a8232b3156fc87a3d32b985956edcb71))
* **release:** drop trailing whitespace from rich release-note sections ([#376](https://github.com/quokkify/ci-kit/issues/376)) ([4a60e4c](https://github.com/quokkify/ci-kit/commit/4a60e4c3a9d26940fd9077b82b31d3dee1aeb2b0))

## [3.0.2](https://github.com/quokkify/ci-kit/compare/v3.0.1...v3.0.2) (2026-10-05)


### 🐛 Bug Fixes

* **fleet:** drop Copier rejects the project already carries ([#371](https://github.com/quokkify/ci-kit/issues/371)) ([807516f](https://github.com/quokkify/ci-kit/commit/807516f4be921f158ef74fe1c86f1264fa0e32cf))
* **fleet:** keep the pilot head when a rerun renders the same change ([#373](https://github.com/quokkify/ci-kit/issues/373)) ([b53456d](https://github.com/quokkify/ci-kit/commit/b53456d088f4d0f4ee637f567512ce75aaf1d700))
* **release:** group rich release notes by section ([#374](https://github.com/quokkify/ci-kit/issues/374)) ([45131f8](https://github.com/quokkify/ci-kit/commit/45131f80e3d7f2a71793a52ea5536a3fda6185dc))


### 🧹 Chores

* **deps:** update renovate to v44.132.5 ([#369](https://github.com/quokkify/ci-kit/issues/369)) ([75859fa](https://github.com/quokkify/ci-kit/commit/75859fa9538fe3b249bc416840a3258068fb6054))

## [3.0.1](https://github.com/quokkify/ci-kit/compare/v3.0.0...v3.0.1) (2026-10-03)


### 🐛 Bug Fixes

* **template:** keep v3 generated files lint-clean and follow the rename ([#368](https://github.com/quokkify/ci-kit/issues/368)) ([f395512](https://github.com/quokkify/ci-kit/commit/f395512952fba0381ee8beff476d7b62a08800d8))


### 🧹 Chores

* **deps:** update renovate to v44.132.4 ([#360](https://github.com/quokkify/ci-kit/issues/360)) ([a0fe427](https://github.com/quokkify/ci-kit/commit/a0fe42734dc18f50d58873bce17401394e5614a4))
* **deps:** update uv to v0.12.23 ([#359](https://github.com/quokkify/ci-kit/issues/359)) ([0f9d4b2](https://github.com/quokkify/ci-kit/commit/0f9d4b26bf38bfbff23da99446a02d6e74b4db10))

## [3.0.0](https://github.com/quokkify/ci-kit/compare/v2.25.0...v3.0.0) (2026-10-03)

<!-- project-toolkit:rich-block:start -->
<!-- project-toolkit:rich-release-notes pr=364 -->
### 🔄 Migration
For q4j, after the release that contains this change:
1. Set `allure_source: external` in `.copier-answers.yml` (update with `--data allure_source=external`).
2. Remove the hand-written `external-report` and `external-pages` jobs from `allure-report.yml`. The generated `report` job then publishes `Run tests` with history.
3. Remove the `placeholder.txt` commands from the component jobs in `validate.yml`.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
<!-- project-toolkit:rich-block:end -->

### ⚠ BREAKING CHANGES

* the repository is now quokkify/ci-kit. GitHub redirects the old name, but consumers should run copier update to rewrite uses: references and _src_path.
* **template:** the q4j_tests and q4j_tests_path questions are removed; use the quokkify/java-test-automation-template template instead.

### ✨ Features

* **template:** select the Allure result source explicitly ([#364](https://github.com/quokkify/ci-kit/issues/364)) ([c587190](https://github.com/quokkify/ci-kit/commit/c5871906ea8e46a9020ed35a6ee3c55b099b18b6))


### 🐛 Bug Fixes

* **release:** keep rich release blocks idempotent across reruns ([#363](https://github.com/quokkify/ci-kit/issues/363)) ([cff74ae](https://github.com/quokkify/ci-kit/commit/cff74ae9ea254dd0efb09ad34dbfe6a9f088d43f))
* **template:** include SpotBugs in Q4J starter ([#355](https://github.com/quokkify/ci-kit/issues/355)) ([d0c7630](https://github.com/quokkify/ci-kit/commit/d0c7630d7eb24af466e60e4a43dcbcecdd8f4003))
* **template:** write Prettier-compatible Copier answers ([#362](https://github.com/quokkify/ci-kit/issues/362)) ([725103e](https://github.com/quokkify/ci-kit/commit/725103e679c17c45afd34991bbfa187b36488c7b))


### 🧹 Chores

* **deps:** update com.github.spotbugs to v6.5.12 ([#358](https://github.com/quokkify/ci-kit/issues/358)) ([183c7a2](https://github.com/quokkify/ci-kit/commit/183c7a217ae76971cd9bb48a6dee5cf2ea3366c3))
* **deps:** update quokkify/project-toolkit to v2.25.0 ([#365](https://github.com/quokkify/ci-kit/issues/365)) ([96bdaf3](https://github.com/quokkify/ci-kit/commit/96bdaf351f114d4bbd1bc02adbaee29d15d1884f))


### ♻️ Refactoring

* rename repository to quokkify/ci-kit ([#366](https://github.com/quokkify/ci-kit/issues/366)) ([d13eaf2](https://github.com/quokkify/ci-kit/commit/d13eaf2854d27fd1dcf300d6078b791870b5e912))
* **template:** extract q4j starter to quokkify/java-test-automation-template ([#361](https://github.com/quokkify/ci-kit/issues/361)) ([55f3bdb](https://github.com/quokkify/ci-kit/commit/55f3bdbee3ec803b358c70de9287a1a61186f644))
* **template:** flatten template to template/ and add generated onboarding guide ([#357](https://github.com/quokkify/ci-kit/issues/357)) ([8e18be7](https://github.com/quokkify/ci-kit/commit/8e18be7791f2af870164a2c226e66ab189ac98d5))

## [2.25.0](https://github.com/quokkify/project-toolkit/compare/v2.24.0...v2.25.0) (2026-10-03)

<!-- project-toolkit:rich-block:start -->
<!-- project-toolkit:rich-release-notes pr=351 -->
### 🔄 Migration
Generated repositories pick up both changes through the normal template update. Custom callers can add `history-path` together with a matching `historyPath` in their own Allure config.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
<!-- project-toolkit:rich-block:end -->

### ✨ Features

* **template:** add minimal Q4J test automation starter ([#352](https://github.com/quokkify/project-toolkit/issues/352)) ([d14f202](https://github.com/quokkify/project-toolkit/commit/d14f202d7ea7feb95238e5ab37a622d693b3e0d2))


### 🐛 Bug Fixes

* **allure:** carry Allure history between report runs ([#351](https://github.com/quokkify/project-toolkit/issues/351)) ([13fbf2d](https://github.com/quokkify/project-toolkit/commit/13fbf2d019e66c93401459500d7e77e911f236ef))
* **release:** enrich only active manifest components ([#350](https://github.com/quokkify/project-toolkit/issues/350)) ([658cdba](https://github.com/quokkify/project-toolkit/commit/658cdbacac74c35d97760278db321bd16ae34df4))
* **template:** isolate Gitleaks concurrency by event ([#348](https://github.com/quokkify/project-toolkit/issues/348)) ([6b1515d](https://github.com/quokkify/project-toolkit/commit/6b1515d19313202b5d95947b8a06abd2278758fd))


### 🧹 Chores

* **deps:** update allure to v3.20.0 ([#344](https://github.com/quokkify/project-toolkit/issues/344)) ([e920453](https://github.com/quokkify/project-toolkit/commit/e920453f5be347b469da15b9e49ac1c1b032c503))
* **deps:** update quokkify/project-toolkit to v2.24.0 ([#341](https://github.com/quokkify/project-toolkit/issues/341)) ([5ad585a](https://github.com/quokkify/project-toolkit/commit/5ad585abfa935fed8e8566664d83fc0e6547b4ca))
* **deps:** update uv to v0.12.22 ([#343](https://github.com/quokkify/project-toolkit/issues/343)) ([6cf0d7d](https://github.com/quokkify/project-toolkit/commit/6cf0d7d4b0ba22d5c817fd24577d52c3b86d69db))

## [2.24.0](https://github.com/quokkify/project-toolkit/compare/v2.23.5...v2.24.0) (2026-10-01)


### ✨ Features

* **fleet:** report actual adoption and revision-bound health ([#338](https://github.com/quokkify/project-toolkit/issues/338)) ([baaa063](https://github.com/quokkify/project-toolkit/commit/baaa063bb5a3db3615f66154af74d73c4690a18f))


### 🐛 Bug Fixes

* **ci:** execute all suites and scan distributed workflows ([#336](https://github.com/quokkify/project-toolkit/issues/336)) ([bdb3f86](https://github.com/quokkify/project-toolkit/commit/bdb3f86521bec7fa2aa5b4d040d2c175e54cda8c))
* **release:** gate exact revisions and verify fleet pilots ([#337](https://github.com/quokkify/project-toolkit/issues/337)) ([f85a1e8](https://github.com/quokkify/project-toolkit/commit/f85a1e829ee6db254744cc33746590875c51a3e6))


### 🧹 Chores

* **deps:** update allure to v3.19.1 ([#333](https://github.com/quokkify/project-toolkit/issues/333)) ([e11983d](https://github.com/quokkify/project-toolkit/commit/e11983dfb024fefcc843825ba8e8e3dbdfc7c05c))
* **deps:** update quokkify/project-toolkit to v2.23.5 ([#331](https://github.com/quokkify/project-toolkit/issues/331)) ([25e366a](https://github.com/quokkify/project-toolkit/commit/25e366ab58b065fdc5bce4f798f6e93e289a6073))
* **deps:** update renovate to v44.121.4 ([#335](https://github.com/quokkify/project-toolkit/issues/335)) ([831bcb3](https://github.com/quokkify/project-toolkit/commit/831bcb387641ada1210c9d33fbe93ce4da09e52b))
* **deps:** update uv to v0.12.21 ([#334](https://github.com/quokkify/project-toolkit/issues/334)) ([3fd7d43](https://github.com/quokkify/project-toolkit/commit/3fd7d43b252112c74d2843be131b41abddfb807a))


### ♻️ Refactoring

* **allure:** reuse scoped report and Pages workflows ([#339](https://github.com/quokkify/project-toolkit/issues/339)) ([b08d360](https://github.com/quokkify/project-toolkit/commit/b08d360040ab8a1986d5eacf2ec7424922f2effd))

## [2.23.5](https://github.com/quokkify/project-toolkit/compare/v2.23.4...v2.23.5) (2026-09-29)


### 🐛 Bug Fixes

* place enriched highlights before release notes ([#327](https://github.com/quokkify/project-toolkit/issues/327)) ([8ff467e](https://github.com/quokkify/project-toolkit/commit/8ff467ed6d07410cbb3d5566a4e17c963b4a21f3))
* **renovate:** automerge toolkit docs updates ([#329](https://github.com/quokkify/project-toolkit/issues/329)) ([5c55515](https://github.com/quokkify/project-toolkit/commit/5c555154b3077fa5f17952ed1fc2a286f6a89239))


### 🧹 Chores

* **deps:** update renovate to v44.119.0 ([#328](https://github.com/quokkify/project-toolkit/issues/328)) ([0ba5bb7](https://github.com/quokkify/project-toolkit/commit/0ba5bb76827824eab7f8e3b6b5401ca916e3ff5c))

## [2.23.4](https://github.com/quokkify/project-toolkit/compare/v2.23.3...v2.23.4) (2026-09-29)


### 🐛 Bug Fixes

* **fleet:** reduce false Copier update conflicts ([#325](https://github.com/quokkify/project-toolkit/issues/325)) ([d4d16ef](https://github.com/quokkify/project-toolkit/commit/d4d16ef67385f8ee4087ad326a106eee5bcaa791))

## [2.23.3](https://github.com/quokkify/project-toolkit/compare/v2.23.2...v2.23.3) (2026-09-29)


### 🐛 Bug Fixes

* **release:** place rich notes before generated sections ([#322](https://github.com/quokkify/project-toolkit/issues/322)) ([fa44e17](https://github.com/quokkify/project-toolkit/commit/fa44e174fd8626d40258361e2571439aa5a80c39))


### 🧹 Chores

* **deps:** update renovate to v44.118.2 ([#323](https://github.com/quokkify/project-toolkit/issues/323)) ([6e58443](https://github.com/quokkify/project-toolkit/commit/6e58443badfaad342d90c92b66861cd0da69d036))

## [2.23.2](https://github.com/quokkify/project-toolkit/compare/v2.23.1...v2.23.2) (2026-09-29)


### 🐛 Bug Fixes

* **release:** keep Release Please as section owner ([#321](https://github.com/quokkify/project-toolkit/issues/321)) ([7a26210](https://github.com/quokkify/project-toolkit/commit/7a262107f5c000bb68d256cc5270a8552b288c31))
* **release:** normalize dependency chore entries ([#317](https://github.com/quokkify/project-toolkit/issues/317)) ([4ac4f3f](https://github.com/quokkify/project-toolkit/commit/4ac4f3f05ecff035b9631c896c4196aeb73fb4f0))
* **release:** normalize generated release PR body ([#318](https://github.com/quokkify/project-toolkit/issues/318)) ([e59d6ed](https://github.com/quokkify/project-toolkit/commit/e59d6ed69a4bb481285377622fa9254b79856a05))
* **release:** trigger releases for dependency updates ([#315](https://github.com/quokkify/project-toolkit/issues/315)) ([7b71157](https://github.com/quokkify/project-toolkit/commit/7b7115781d6ead2690db7c11bcce9a19490191b1))
* **template:** preserve release helper regex during rendering ([#311](https://github.com/quokkify/project-toolkit/issues/311)) ([544bd89](https://github.com/quokkify/project-toolkit/commit/544bd892f2094cc8f60570467f3b7e42fb3b29a3))


### 🧹 Chores

* **deps:** update gradle/actions action to v6.4.0 ([#314](https://github.com/quokkify/project-toolkit/issues/314)) ([af58859](https://github.com/quokkify/project-toolkit/commit/af58859259732d70156a6253593e2b763881ff35))
* **deps:** update quokkify/project-toolkit to v2.23.1 ([#313](https://github.com/quokkify/project-toolkit/issues/313)) ([1094327](https://github.com/quokkify/project-toolkit/commit/1094327cf5dde1c92f814671b7f70c2e24d87189))
* **deps:** update renovate to v44.117.2 ([#320](https://github.com/quokkify/project-toolkit/issues/320)) ([93cbca6](https://github.com/quokkify/project-toolkit/commit/93cbca66ba3eaa75fb787bfb8271e0e5f73fbb1b))
* **deps:** update uv to v0.12.20 ([#319](https://github.com/quokkify/project-toolkit/issues/319)) ([d936c9f](https://github.com/quokkify/project-toolkit/commit/d936c9faa2212d7487396272b699790f1b8fb387))

## [2.23.1](https://github.com/quokkify/project-toolkit/compare/v2.23.0...v2.23.1) (2026-09-28)


### 🐛 Bug Fixes

* detect stale release helpers on template updates ([#306](https://github.com/quokkify/project-toolkit/issues/306)) ([4ec80cc](https://github.com/quokkify/project-toolkit/commit/4ec80ccd1a07037fdee5defcfcdd0b090f669a48))

## [2.23.0](https://github.com/quokkify/project-toolkit/compare/v2.22.0...v2.23.0) (2026-09-28)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
- update quokkify/project-toolkit to v2.22.0 ([#286](https://github.com/quokkify/project-toolkit/pull/286) ([152728a](https://github.com/quokkify/project-toolkit/commit/152728a19f202daf14dea2027b3bb7536bcc7dde))) <!-- project-toolkit:rich-release-notes pr=286 -->
- update corepack to v0.36.0 ([#294](https://github.com/quokkify/project-toolkit/pull/294) ([7a7d1f6](https://github.com/quokkify/project-toolkit/commit/7a7d1f645b7ed01c1edab6abd8b9ad8dc44f4a49))) <!-- project-toolkit:rich-release-notes pr=294 -->
- update github/codeql-action/analyze digest to 2892aa5 ([#297](https://github.com/quokkify/project-toolkit/pull/297)) ([fabb7a8](https://github.com/quokkify/project-toolkit/commit/fabb7a8e4493d3a38831696d18fcf034c0940b71)) <!-- project-toolkit:rich-release-notes pr=297 -->
- update github/codeql-action/init digest to 2892aa5 ([#298](https://github.com/quokkify/project-toolkit/pull/298)) ([5b6ecb5](https://github.com/quokkify/project-toolkit/commit/5b6ecb5d6bdf6b1298df4764d9ae1cd71a7a2f73)) <!-- project-toolkit:rich-release-notes pr=298 -->
- update renovate to v44.115.13 ([#285](https://github.com/quokkify/project-toolkit/pull/285) ([d97449c](https://github.com/quokkify/project-toolkit/commit/d97449cd05f58fc014e2f4e8328ac1fc8d266d60)), [#287](https://github.com/quokkify/project-toolkit/pull/287) ([10fa8ba](https://github.com/quokkify/project-toolkit/commit/10fa8ba1be9bed7a61cd8dd573965d7c49e6a549)), [#288](https://github.com/quokkify/project-toolkit/pull/288) ([8a8f472](https://github.com/quokkify/project-toolkit/commit/8a8f472808bc51bfa47abbe959346c8c423e8644)), [#290](https://github.com/quokkify/project-toolkit/pull/290) ([ee3c0a5](https://github.com/quokkify/project-toolkit/commit/ee3c0a55ca49237d245bfa0552ab5db12d2ef3f5)), [#291](https://github.com/quokkify/project-toolkit/pull/291) ([64da766](https://github.com/quokkify/project-toolkit/commit/64da766cdf372a1a2ea7c17d3f69eefde05a9bdc)), [#299](https://github.com/quokkify/project-toolkit/pull/299) ([2fa2c32](https://github.com/quokkify/project-toolkit/commit/2fa2c32b911b01928c8a049c7d63c24c475b37ed))) <!-- project-toolkit:rich-release-notes pr=285 --> <!-- project-toolkit:rich-release-notes pr=287 --> <!-- project-toolkit:rich-release-notes pr=288 --> <!-- project-toolkit:rich-release-notes pr=290 --> <!-- project-toolkit:rich-release-notes pr=291 --> <!-- project-toolkit:rich-release-notes pr=299 -->
- update poetry to v2.5.1 ([#295](https://github.com/quokkify/project-toolkit/pull/295) ([386ea47](https://github.com/quokkify/project-toolkit/commit/386ea4751e1e94f1c24176b4f37bb82cd9fcd18a)), [#300](https://github.com/quokkify/project-toolkit/pull/300) ([10851f7](https://github.com/quokkify/project-toolkit/commit/10851f7fa6fc063dd2a540f02cc37be4a378424a))) [security] <!-- project-toolkit:rich-release-notes pr=295 --> <!-- project-toolkit:rich-release-notes pr=300 -->
- update uv to v0.12.19 ([#296](https://github.com/quokkify/project-toolkit/pull/296) ([e31d31f](https://github.com/quokkify/project-toolkit/commit/e31d31facee33e6a407af416e21c8b12ea343fba)), [#301](https://github.com/quokkify/project-toolkit/pull/301) ([b8c53e9](https://github.com/quokkify/project-toolkit/commit/b8c53e9088cbcf6b45967345c4f3e455fb327d15))) [security] <!-- project-toolkit:rich-release-notes pr=296 --> <!-- project-toolkit:rich-release-notes pr=301 -->
- update allure to v3.19.0 ([#304](https://github.com/quokkify/project-toolkit/pull/304) ([9ea7148](https://github.com/quokkify/project-toolkit/commit/9ea7148e51e68d886527cfcc5f2b56b80c7dee02))) <!-- project-toolkit:rich-release-notes pr=304 -->
<!-- project-toolkit:rich-release-notes pr=293 -->
#### feat(ci): centralize checkout in a shared Copier action
### Migration
Use the first released project-toolkit version containing `actions/checkout` (planned for v2.23.0). Wait until that release is published; v2.22.0 does not contain the wrapper.

1. Run the existing Copier fleet update to the new release. Generated workflows switch to the shared checkout automatically, and `.copier-answers.yml` records the matching `toolkit_version`.
2. In project-owned workflows such as `.github/workflows/docs.yml`, replace the upstream `uses` reference once. Preserve existing `with`, `id`, `if`, and permissions.

Before:

```yaml
- name: Checkout
  id: source
  uses: actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd # v6
  with:
    fetch-depth: 0
    persist-credentials: false
```

After, once v2.23.0 is published and recorded as `toolkit_version`:

```yaml
- name: Checkout
  id: source
  uses: quokkify/project-toolkit/actions/checkout@v2.23.0
  with:
    fetch-depth: 0
    persist-credentials: false
```

If the release version changes, use the actual published tag recorded in `.copier-answers.yml` instead. Existing `steps.source.outputs.ref` and `steps.source.outputs.commit` remain available. The wrapper preserves upstream defaults, including `persist-credentials: true` when omitted; keep an explicit `false` for read-only checkouts.

3. Run the project's CI and merge its migration PR. Start with `path-of-exile-starter`, then repeat for other projects. Review upstream v7 compatibility when migrating from v6, including runner requirements and privileged-event checkout restrictions.
4. Subsequent upstream checkout updates are handled by Renovate in project-toolkit, released with the toolkit, and delivered by the fleet updater in template-update PRs. It also updates shared-action references in project-owned workflows. Plain `copier update` only renders template-owned files. No local Renovate override is needed to discover the upstream checkout pin.
<!-- project-toolkit:rich-block:end -->

### ✨ Features

* **ci:** centralize checkout in a shared Copier action ([#293](https://github.com/quokkify/project-toolkit/issues/293)) ([097c920](https://github.com/quokkify/project-toolkit/commit/097c920d8bbf65343fa85f0e8a69687fe0d9c8ff))
* **python:** pin pip and default runtime to 3.14 ([#302](https://github.com/quokkify/project-toolkit/issues/302)) ([885db26](https://github.com/quokkify/project-toolkit/commit/885db261abb8aa76e9c77085eed3f8b1a2aed565))
* **security:** add templates and ruleset reconciler ([#280](https://github.com/quokkify/project-toolkit/issues/280)) ([5345d7e](https://github.com/quokkify/project-toolkit/commit/5345d7ed55fa08f4089ae37f40c03e4a9f545a3f))


### 🐛 Bug Fixes

* **ci:** align setup actions, caches, and project environments ([#292](https://github.com/quokkify/project-toolkit/issues/292)) ([74fd4b3](https://github.com/quokkify/project-toolkit/commit/74fd4b38573d6f7485b3733333d79ebb56397b81))
* honor config-backed single release inputs ([#305](https://github.com/quokkify/project-toolkit/issues/305)) ([c70c14a](https://github.com/quokkify/project-toolkit/commit/c70c14a8526ba1a24b3e58c9947901ad705283f5))
* **release:** compact repeated dependency updates ([#303](https://github.com/quokkify/project-toolkit/issues/303)) ([7763124](https://github.com/quokkify/project-toolkit/commit/7763124a70344838bf6c55efbfd9ddb893643b7e))

## [2.22.0](https://github.com/quokkify/project-toolkit/compare/v2.21.6...v2.22.0) (2026-09-25)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
- update quokkify/project-toolkit to v2.21.6 ([#277](https://github.com/quokkify/project-toolkit/pull/277)) ([a015a50](https://github.com/quokkify/project-toolkit/commit/a015a50e09c85f55fec6e8872a0583e5f77a192b)) <!-- project-toolkit:rich-release-notes pr=277 -->
- update renovate to v44.106.0 ([#278](https://github.com/quokkify/project-toolkit/pull/278)) ([1390405](https://github.com/quokkify/project-toolkit/commit/1390405c6184381cffcfdd8da72a82276050098c)) <!-- project-toolkit:rich-release-notes pr=278 -->
<!-- project-toolkit:rich-block:end -->

### ✨ Features

* require named Copier component jobs ([#283](https://github.com/quokkify/project-toolkit/issues/283)) ([285f9f4](https://github.com/quokkify/project-toolkit/commit/285f9f45b2e4fef8a0a82a5f703669b3deee218d))


### 🐛 Bug Fixes

* **fleet:** isolate targeted update concurrency ([#281](https://github.com/quokkify/project-toolkit/issues/281)) ([9e6e762](https://github.com/quokkify/project-toolkit/commit/9e6e76253f9495305b315e2e22970cd0e926a584))

## [2.21.6](https://github.com/quokkify/project-toolkit/compare/v2.21.5...v2.21.6) (2026-09-21)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
- update quokkify/project-toolkit to v2.21.5 ([#267](https://github.com/quokkify/project-toolkit/pull/267)) ([6041f09](https://github.com/quokkify/project-toolkit/commit/6041f09ea08ecef76d1d4c67e920cc097e6bafe8)) <!-- project-toolkit:rich-release-notes pr=267 -->
- update allure to v3.18.0 ([#268](https://github.com/quokkify/project-toolkit/pull/268)) ([1934caf](https://github.com/quokkify/project-toolkit/commit/1934cafdbb34c64c14a1ef7d6d73cbc354c56bc5)) <!-- project-toolkit:rich-release-notes pr=268 -->
- update renovate to v44.103.2 ([#270](https://github.com/quokkify/project-toolkit/pull/270)) ([3fdf97b](https://github.com/quokkify/project-toolkit/commit/3fdf97bf7bd8e4b1eefc366b57699eb60bd3d912)) <!-- project-toolkit:rich-release-notes pr=270 -->
<!-- project-toolkit:rich-block:end -->

### 🐛 Bug Fixes

* **actions:** retry transient Gradle HTTP 403 ([#276](https://github.com/quokkify/project-toolkit/issues/276)) ([d9f2f1c](https://github.com/quokkify/project-toolkit/commit/d9f2f1c7fb4bf5ce5229dc6a7ef6a3faf7112843))
* **fleet:** improve audit inventory coverage ([#246](https://github.com/quokkify/project-toolkit/issues/246)) ([8f89def](https://github.com/quokkify/project-toolkit/commit/8f89def8e60cb076a2135ad1695fc5b5038bb24e))
* **renovate:** deduplicate Allure action updates ([#272](https://github.com/quokkify/project-toolkit/issues/272)) ([e005c43](https://github.com/quokkify/project-toolkit/commit/e005c43afcf38c9481c16355ba08a9f08cbdfd01))
* **template:** harden Copier update workflow ([#273](https://github.com/quokkify/project-toolkit/issues/273)) ([c2c64ab](https://github.com/quokkify/project-toolkit/commit/c2c64ab4ad9ed69a80b62774abd0f56c3826cbd8))

## [2.21.5](https://github.com/quokkify/project-toolkit/compare/v2.21.4...v2.21.5) (2026-09-16)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
- update renovate to v44.82.1 ([#251](https://github.com/quokkify/project-toolkit/pull/251)) ([33ee3ec](https://github.com/quokkify/project-toolkit/commit/33ee3ec3b442653b6771c7e6d44eabee50cdbbf7)) <!-- project-toolkit:rich-release-notes pr=251 -->
- update quokkify/project-toolkit to v2.21.4 ([#252](https://github.com/quokkify/project-toolkit/pull/252)) ([cc20190](https://github.com/quokkify/project-toolkit/commit/cc201907ca7efe5155ff6c7d3672dafc707116c4)) <!-- project-toolkit:rich-release-notes pr=252 -->
- update renovate to v44.82.4 ([#253](https://github.com/quokkify/project-toolkit/pull/253)) ([3f8ecf7](https://github.com/quokkify/project-toolkit/commit/3f8ecf73fbdc733a939ecb14009e5484d763c170)) <!-- project-toolkit:rich-release-notes pr=253 -->
- update java-jdk to v25 ([#254](https://github.com/quokkify/project-toolkit/pull/254)) ([5e5cab2](https://github.com/quokkify/project-toolkit/commit/5e5cab25a18383a91386907ccb5b83c80f1ae01a)) <!-- project-toolkit:rich-release-notes pr=254 -->
- update renovate to v44.82.5 ([#255](https://github.com/quokkify/project-toolkit/pull/255)) ([ba5e350](https://github.com/quokkify/project-toolkit/commit/ba5e3508f8dbe5547c84ffe5770921f0c08e498b)) <!-- project-toolkit:rich-release-notes pr=255 -->
- update github actions non-major updates ([#256](https://github.com/quokkify/project-toolkit/pull/256)) ([4d475f2](https://github.com/quokkify/project-toolkit/commit/4d475f21b6b892c718b26426f67a7fa2f6175b68)) <!-- project-toolkit:rich-release-notes pr=256 -->
- update renovate to v44.83.0 ([#261](https://github.com/quokkify/project-toolkit/pull/261)) ([4791e2b](https://github.com/quokkify/project-toolkit/commit/4791e2bb75d2cfb14a90ee9b7de637371f63d76c)) <!-- project-toolkit:rich-release-notes pr=261 -->
- update docker/setup-buildx-action action to v4.4.1 ([#262](https://github.com/quokkify/project-toolkit/pull/262)) ([e44b0a9](https://github.com/quokkify/project-toolkit/commit/e44b0a9e056b29bd8e3f3b09eff41d20df1a1df1)) <!-- project-toolkit:rich-release-notes pr=262 -->
- update renovate to v44.94.0 ([#263](https://github.com/quokkify/project-toolkit/pull/263)) ([e8cf624](https://github.com/quokkify/project-toolkit/commit/e8cf62475271d295654517ba0ec514eb8b668665)) <!-- project-toolkit:rich-release-notes pr=263 -->
<!-- project-toolkit:rich-block:end -->

### 🐛 Bug Fixes

* default toolkit Java to 17 ([#257](https://github.com/quokkify/project-toolkit/issues/257)) ([fcd3a7a](https://github.com/quokkify/project-toolkit/commit/fcd3a7ac959c398868fbb2e893c9ba86961f2a2f))
* keep Java examples on default 17 ([#260](https://github.com/quokkify/project-toolkit/issues/260)) ([33580c5](https://github.com/quokkify/project-toolkit/commit/33580c5e14b78bd6a6f87c703c5c93bc7f86aa1d))
* keep public Java examples on Java 17 ([#259](https://github.com/quokkify/project-toolkit/issues/259)) ([00df9c7](https://github.com/quokkify/project-toolkit/commit/00df9c7e7c9656af0f609d57ed75f7793369719b))

## [2.21.4](https://github.com/quokkify/project-toolkit/compare/v2.21.3...v2.21.4) (2026-09-14)


### 🐛 Bug Fixes

* **allure:** keep Copier workflow contract mode-neutral ([#247](https://github.com/quokkify/project-toolkit/issues/247)) ([4e6dedc](https://github.com/quokkify/project-toolkit/commit/4e6dedce79e151519d286e1d35c307afc9978862))

## [2.21.3](https://github.com/quokkify/project-toolkit/compare/v2.21.2...v2.21.3) (2026-09-11)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
- update quokkify/project-toolkit to v2.21.2 ([#241](https://github.com/quokkify/project-toolkit/pull/241)) ([4e42096](https://github.com/quokkify/project-toolkit/commit/4e4209671fa40b6e2545f3a9581ff9f88e0232a4)) <!-- project-toolkit:rich-release-notes pr=241 -->
- update renovate to v44.80.0 ([#242](https://github.com/quokkify/project-toolkit/pull/242)) ([1437a02](https://github.com/quokkify/project-toolkit/commit/1437a028b72c7b59d2eaa200aaf12bbb616f1be7)) <!-- project-toolkit:rich-release-notes pr=242 -->
<!-- project-toolkit:rich-block:end -->

### 🐛 Bug Fixes

* **ci:** invalidate Gradle catalogs and bound recovery ([#243](https://github.com/quokkify/project-toolkit/issues/243)) ([1e44ad1](https://github.com/quokkify/project-toolkit/commit/1e44ad17b7e10a2a7ac76a5a15c41a3a8b6a04a5))

## [2.21.2](https://github.com/quokkify/project-toolkit/compare/v2.21.1...v2.21.2) (2026-09-10)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
- update github actions non-major updates ([#233](https://github.com/quokkify/project-toolkit/pull/233)) ([a8425f2](https://github.com/quokkify/project-toolkit/commit/a8425f283c90396381c4e1b356f0c799a0752c8d)) <!-- project-toolkit:rich-release-notes pr=233 -->
- update allure to v3.17.0 ([#234](https://github.com/quokkify/project-toolkit/pull/234)) ([83e7163](https://github.com/quokkify/project-toolkit/commit/83e71639a5ecbf5ab13e2b1e97ba9c8056f64a93)) <!-- project-toolkit:rich-release-notes pr=234 -->
- update renovate to v44.79.1 ([#235](https://github.com/quokkify/project-toolkit/pull/235)) ([35260a2](https://github.com/quokkify/project-toolkit/commit/35260a2a3a9c64fc7faa8515a56558d9df761f7a)) <!-- project-toolkit:rich-release-notes pr=235 -->
- update github/codeql-action/analyze digest to b96794f ([#236](https://github.com/quokkify/project-toolkit/pull/236)) ([fb77ec8](https://github.com/quokkify/project-toolkit/commit/fb77ec8441277ea27893f68a110be24969eef137)) <!-- project-toolkit:rich-release-notes pr=236 -->
- update github/codeql-action/init digest to b96794f ([#237](https://github.com/quokkify/project-toolkit/pull/237)) ([7706723](https://github.com/quokkify/project-toolkit/commit/7706723be734c20e6a3eb68d13399d1cc14b0dca)) <!-- project-toolkit:rich-release-notes pr=237 -->
<!-- project-toolkit:rich-block:end -->

### 🐛 Bug Fixes

* **release:** defer mixed dependency sections ([1bd7d26](https://github.com/quokkify/project-toolkit/commit/1bd7d269096cd3c338530a0df4b5de039ab1a501))
* **release:** render dependency notes as bullets ([#231](https://github.com/quokkify/project-toolkit/issues/231)) ([04a05ed](https://github.com/quokkify/project-toolkit/commit/04a05eda4e38d1ecdc5a6a00ba359b40814d9b59))

## [2.21.1](https://github.com/quokkify/project-toolkit/compare/v2.21.0...v2.21.1) (2026-09-09)

<!-- project-toolkit:rich-block:start -->
### 📦 Dependencies
<!-- project-toolkit:rich-release-notes pr=219 -->
chore(deps): update allure to v3.16.1
<!-- project-toolkit:rich-release-notes pr=220 -->
chore(deps): update copier to v9.18.2
<!-- project-toolkit:rich-release-notes pr=221 -->
chore(deps): update quokkify/project-toolkit to v2.21.0
<!-- project-toolkit:rich-release-notes pr=222 -->
chore(deps): update renovate to v44.69.13
<!-- project-toolkit:rich-release-notes pr=223 -->
chore(deps): update actions/checkout action to v7
<!-- project-toolkit:rich-release-notes pr=224 -->
chore(deps): update node to v24.21.0
<!-- project-toolkit:rich-block:end -->

### 🐛 Bug Fixes

* **fleet:** seed release manifest after copier update ([3219caa](https://github.com/quokkify/project-toolkit/commit/3219caae5280f9705b9867a115b25edfc34dd577))
* **release:** group dependency enrichment headings ([#230](https://github.com/quokkify/project-toolkit/issues/230)) ([511fff3](https://github.com/quokkify/project-toolkit/commit/511fff32c58529294e4d29467424bca0eefc3468))
* **release:** keep dependency notes visible in template ([#225](https://github.com/quokkify/project-toolkit/issues/225)) ([ab0714a](https://github.com/quokkify/project-toolkit/commit/ab0714a537b9480e8754ddbba38201128e339d28))
* **release:** migrate legacy dependency notes ([#227](https://github.com/quokkify/project-toolkit/issues/227)) ([94973f7](https://github.com/quokkify/project-toolkit/commit/94973f76667b4a5e4c3be88a50b43486c11a2758))
* **release:** preserve legacy dependency discovery ([#228](https://github.com/quokkify/project-toolkit/issues/228)) ([597983d](https://github.com/quokkify/project-toolkit/commit/597983ddd1575da39a6fb7917d15ecdd489e089a))

## [2.21.0](https://github.com/quokkify/project-toolkit/compare/v2.20.1...v2.21.0) (2026-09-09)


### ✨ Features

* **release:** enrich release notes from PR bodies ([dd35650](https://github.com/quokkify/project-toolkit/commit/dd35650cce5f5d9e4aa74d620996a9bb33eab2e0))

## [2.20.1](https://github.com/quokkify/project-toolkit/compare/v2.20.0...v2.20.1) (2026-09-02)


### 🐛 Bug Fixes

* **allure:** merge external results from a separate source directory ([#206](https://github.com/quokkify/project-toolkit/issues/206)) ([8082629](https://github.com/quokkify/project-toolkit/commit/8082629d8ccbfc16ac31cae8f3ddb8a35d83f883))

## [2.20.0](https://github.com/quokkify/project-toolkit/compare/v2.19.2...v2.20.0) (2026-09-02)


### ✨ Features

* **ci:** propagate template releases to consumers automatically ([#202](https://github.com/quokkify/project-toolkit/issues/202)) ([a8b7156](https://github.com/quokkify/project-toolkit/commit/a8b71566ff701f7df149dd3a060e61aee015bef3))


### 🐛 Bug Fixes

* **fleet:** bump digest-pinned toolkit refs with the template version ([#204](https://github.com/quokkify/project-toolkit/issues/204)) ([95c4bbd](https://github.com/quokkify/project-toolkit/commit/95c4bbd87cc7b8bcd80b47c1ad688cbb11180cec))

## [2.19.2](https://github.com/quokkify/project-toolkit/compare/v2.19.1...v2.19.2) (2026-09-02)


### 🐛 Bug Fixes

* **allure:** propagate current CLI and track Renovate updates ([#201](https://github.com/quokkify/project-toolkit/issues/201)) ([c33d542](https://github.com/quokkify/project-toolkit/commit/c33d54217b283c13fad4394e6befdf4e52da83d9))
* **renovate:** manage every executable Copier pin ([#200](https://github.com/quokkify/project-toolkit/issues/200)) ([da44951](https://github.com/quokkify/project-toolkit/commit/da44951ed110c467b011435da6e90d6160e6d94a))


### 📚 Documentation

* use centralized architecture diagram ([#198](https://github.com/quokkify/project-toolkit/issues/198)) ([2d98168](https://github.com/quokkify/project-toolkit/commit/2d9816882af46068e5bd9b9e1b6191e6b4c4c1c1))


### 🧹 Chores

* **deps:** update copier to v9.18.1 ([#195](https://github.com/quokkify/project-toolkit/issues/195)) ([f6ec162](https://github.com/quokkify/project-toolkit/commit/f6ec162ecbc5be3239395a903afbb13d11a5ce70))
* **deps:** update quokkify/project-toolkit to v2.19.1 ([#196](https://github.com/quokkify/project-toolkit/issues/196)) ([c735d8e](https://github.com/quokkify/project-toolkit/commit/c735d8eb2a3e6583f25204a55e359bc3d1e5d9ed))
* **deps:** update renovate to v44.56.1 ([#197](https://github.com/quokkify/project-toolkit/issues/197)) ([9fe83cf](https://github.com/quokkify/project-toolkit/commit/9fe83cfbd658b1fa303059af24cb8407d72c8d7a))

## [2.19.1](https://github.com/quokkify/project-toolkit/compare/v2.19.0...v2.19.1) (2026-09-01)


### 🐛 Bug Fixes

* **allure:** link the PR comment to the published report ([#194](https://github.com/quokkify/project-toolkit/issues/194)) ([bf3913b](https://github.com/quokkify/project-toolkit/commit/bf3913b605e20e0672530f75286a8b7911e0da7e))
* **fleet:** bump toolkit references in project-owned workflows ([#191](https://github.com/quokkify/project-toolkit/issues/191)) ([aa4d4e1](https://github.com/quokkify/project-toolkit/commit/aa4d4e19d6e84bfb1542c26bf84e861caf3d9039))

## [2.19.0](https://github.com/quokkify/project-toolkit/compare/v2.18.1...v2.19.0) (2026-09-01)


### ✨ Features

* **copier:** support manifest release mode ([#190](https://github.com/quokkify/project-toolkit/issues/190)) ([e5e8257](https://github.com/quokkify/project-toolkit/commit/e5e825736c71f08257a7c749821ebff7c6f7bcc2))


### 🐛 Bug Fixes

* **fleet:** let git use the token the workflow already provides ([#187](https://github.com/quokkify/project-toolkit/issues/187)) ([a00b4fa](https://github.com/quokkify/project-toolkit/commit/a00b4fad2ca34f768aaf7abc6c3fb6a5355adacb))


### 📚 Documentation

* state the permissions the fleet token actually needs ([#189](https://github.com/quokkify/project-toolkit/issues/189)) ([a7570b4](https://github.com/quokkify/project-toolkit/commit/a7570b4606e60cb971853d81c9f9c2ed569309aa))

## [2.18.1](https://github.com/quokkify/project-toolkit/compare/v2.18.0...v2.18.1) (2026-09-01)


### 🐛 Bug Fixes

* **copier:** return the Renovate config to the project that owns it ([#185](https://github.com/quokkify/project-toolkit/issues/185)) ([c070151](https://github.com/quokkify/project-toolkit/commit/c070151789d7305ca0e79b0902d0b9185fe56163))

## [2.18.0](https://github.com/quokkify/project-toolkit/compare/v2.17.0...v2.18.0) (2026-09-01)


### ✨ Features

* **copier:** let a project declare what CodeQL scans ([#182](https://github.com/quokkify/project-toolkit/issues/182)) ([72340c7](https://github.com/quokkify/project-toolkit/commit/72340c75e4e40d8e7d3ae29a835c3349421dc194))


### 🐛 Bug Fixes

* **copier:** emit a Renovate config that matches a formatter ([#183](https://github.com/quokkify/project-toolkit/issues/183)) ([c294840](https://github.com/quokkify/project-toolkit/commit/c294840c878aa87d628f28e7211abcf1f05f86aa))
* **copier:** stop template updates from overwriting a project's README ([#181](https://github.com/quokkify/project-toolkit/issues/181)) ([b4d8aec](https://github.com/quokkify/project-toolkit/commit/b4d8aec4a1aacf521ee1656a2f3a7595ce162058))

## [2.17.0](https://github.com/quokkify/project-toolkit/compare/v2.16.0...v2.17.0) (2026-09-01)


### ✨ Features

* **copier:** add a self-service template update workflow ([#179](https://github.com/quokkify/project-toolkit/issues/179)) ([7c81411](https://github.com/quokkify/project-toolkit/commit/7c814118849320dd458babb0e0935fd375c28504))
* **copier:** give project-toolkit sole ownership of template-owned pins ([#173](https://github.com/quokkify/project-toolkit/issues/173)) ([82a18e4](https://github.com/quokkify/project-toolkit/commit/82a18e43bb8e0bb4547c640f355e213e07c889e8))
* **workflows:** add the public-only Copier fleet auto-update workflow ([#162](https://github.com/quokkify/project-toolkit/issues/162)) ([44bf820](https://github.com/quokkify/project-toolkit/commit/44bf820dc0b74e97524be4c88c70842024e1a963))


### 🐛 Bug Fixes

* match Allure resolve step by action name, not pinned SHA ([#178](https://github.com/quokkify/project-toolkit/issues/178)) ([259c5a8](https://github.com/quokkify/project-toolkit/commit/259c5a8306356e402b6370c049e6b251f4208958))
* match the Allure report action by name, not by its pinned SHA ([#180](https://github.com/quokkify/project-toolkit/issues/180)) ([dee812c](https://github.com/quokkify/project-toolkit/commit/dee812c9a3ed4305332d96f2931adf700754bb5b))


### 🧹 Chores

* **deps:** update actions/github-script action to v9 ([#176](https://github.com/quokkify/project-toolkit/issues/176)) ([fab8049](https://github.com/quokkify/project-toolkit/commit/fab8049d052ca7395de8087bc7681f3117ea47b5))
* **deps:** update quokkify/allure-report-action action to v0.4.1 ([#174](https://github.com/quokkify/project-toolkit/issues/174)) ([56a5ce2](https://github.com/quokkify/project-toolkit/commit/56a5ce2634b67bc2d16cee90e7a8122d79af4074))
* **deps:** update renovate to v44.54.0 ([#175](https://github.com/quokkify/project-toolkit/issues/175)) ([de5bff6](https://github.com/quokkify/project-toolkit/commit/de5bff6e33ffe4f10fd725f90aad05895cd93250))

## [2.16.0](https://github.com/quokkify/project-toolkit/compare/v2.15.0...v2.16.0) (2026-09-01)


### ✨ Features

* **copier:** make the CodeQL workflow opt-out ([#172](https://github.com/quokkify/project-toolkit/issues/172)) ([cf34077](https://github.com/quokkify/project-toolkit/commit/cf34077bed1d76e024459600ab9f054a3945bdfe))


### 🐛 Bug Fixes

* **gitleaks:** stop fetching a ref the checkout already has ([#170](https://github.com/quokkify/project-toolkit/issues/170)) ([92b4ce6](https://github.com/quokkify/project-toolkit/commit/92b4ce6f19f7319ea90348b803399f76b9ea5262))

## [2.15.0](https://github.com/quokkify/project-toolkit/compare/v2.14.0...v2.15.0) (2026-09-01)


### ✨ Features

* **workflows:** add trusted reusable Allure publisher ([b5ecec8](https://github.com/quokkify/project-toolkit/commit/b5ecec8724d6dc86064c2741bd1292fda273e09d))


### 🧹 Chores

* **deps:** update quokkify/project-toolkit to v2.12.3 ([#163](https://github.com/quokkify/project-toolkit/issues/163)) ([a64f31d](https://github.com/quokkify/project-toolkit/commit/a64f31d1458ece4685c71a229902ee053c3dfe4f))
* **deps:** update quokkify/project-toolkit to v2.12.4 ([#166](https://github.com/quokkify/project-toolkit/issues/166)) ([7c7f2eb](https://github.com/quokkify/project-toolkit/commit/7c7f2eb6db6856d9069d696faf4738651b5af1b4))
* **deps:** update quokkify/project-toolkit to v2.14.0 ([#167](https://github.com/quokkify/project-toolkit/issues/167)) ([7bdc88c](https://github.com/quokkify/project-toolkit/commit/7bdc88c77feb91ed86b6ed97321132b65a97d960))
* **deps:** update renovate to v44.50.3 ([#168](https://github.com/quokkify/project-toolkit/issues/168)) ([be1ab05](https://github.com/quokkify/project-toolkit/commit/be1ab05837e71a5e633620860af207e864fff9b0))

## [2.14.0](https://github.com/quokkify/project-toolkit/compare/v2.13.0...v2.14.0) (2026-08-28)


### ✨ Features

* **deps:** update actions/setup-java action to v6 ([#160](https://github.com/quokkify/project-toolkit/issues/160)) ([e15bbed](https://github.com/quokkify/project-toolkit/commit/e15bbed541f0ede907009fa4e3dd886eccb8aa34))


### ⚙️ CI

* add emoji changelog sections ([#158](https://github.com/quokkify/project-toolkit/issues/158)) ([2f24d16](https://github.com/quokkify/project-toolkit/commit/2f24d1618b36fa6734b3f120f72c6c1002928f9b))


### 🧹 Chores

* **deps:** update actions/download-artifact to v8 ([#157](https://github.com/quokkify/project-toolkit/issues/157)) ([575ec41](https://github.com/quokkify/project-toolkit/commit/575ec41bacf7f499d719ebb1b6a0ad5a87640a5e))
* **deps:** update copier to v9.17.2 ([#137](https://github.com/quokkify/project-toolkit/issues/137)) ([789159a](https://github.com/quokkify/project-toolkit/commit/789159af62f9ff737f2e0d7db97bbdaed54ee1a6))
* **deps:** update github actions non-major updates ([#155](https://github.com/quokkify/project-toolkit/issues/155)) ([60aa749](https://github.com/quokkify/project-toolkit/commit/60aa74968fecc586ef6442b6e0872a2902d4be3b))
* **deps:** update renovate to v44.42.0 ([#153](https://github.com/quokkify/project-toolkit/issues/153)) ([f0b3d79](https://github.com/quokkify/project-toolkit/commit/f0b3d795ca479e3e3da2c949b2fab22f8cdae5e7))
* **deps:** update renovate to v44.42.1 ([#154](https://github.com/quokkify/project-toolkit/issues/154)) ([c0828a5](https://github.com/quokkify/project-toolkit/commit/c0828a57a517b13eb96cbd4f6e351f238c9fe1f4))
* **deps:** update renovate to v44.49.1 ([#156](https://github.com/quokkify/project-toolkit/issues/156)) ([42d7c09](https://github.com/quokkify/project-toolkit/commit/42d7c0972b198f1144aed91eac7e2718c00f80cc))

## [2.13.0](https://github.com/quokkify/project-toolkit/compare/v2.12.4...v2.13.0) (2026-08-28)


### Features

* **compose-up:** support quiet compose pulls ([#152](https://github.com/quokkify/project-toolkit/issues/152)) ([685f139](https://github.com/quokkify/project-toolkit/commit/685f139130e857513dcf3b42baa810f33010c1e2))


### Bug Fixes

* recognize custom Allure audit layouts ([#150](https://github.com/quokkify/project-toolkit/issues/150)) ([cc2cadf](https://github.com/quokkify/project-toolkit/commit/cc2cadfcb033f3ccaa2957f0f498676aba50bc25))

## [2.12.4](https://github.com/quokkify/project-toolkit/compare/v2.12.3...v2.12.4) (2026-08-27)


### Bug Fixes

* update Allure action to v0.4.1 ([#148](https://github.com/quokkify/project-toolkit/issues/148)) ([9a3c32e](https://github.com/quokkify/project-toolkit/commit/9a3c32e7e3eea9481fb0595392a108465a606025))

## [2.12.3](https://github.com/quokkify/project-toolkit/compare/v2.12.2...v2.12.3) (2026-08-25)


### Bug Fixes

* preserve trusted Allure compact comment content ([e138033](https://github.com/quokkify/project-toolkit/commit/e13803375369b08f395c43f9dd453702de8107f6))

## [2.12.2](https://github.com/quokkify/project-toolkit/compare/v2.12.1...v2.12.2) (2026-08-25)


### Bug Fixes

* **actions:** propagate Allure report v0.3.0 ([#143](https://github.com/quokkify/project-toolkit/issues/143)) ([308a02c](https://github.com/quokkify/project-toolkit/commit/308a02cd35c2f61728368643264b9b478b9e1b77))
* **ci:** add install-command for python components with allure_report ([#140](https://github.com/quokkify/project-toolkit/issues/140)) ([f6eb9ef](https://github.com/quokkify/project-toolkit/commit/f6eb9ef739255ee5bf7f66d61a9700c6496ca8af))
* pin copier fleet audit workflow ([#121](https://github.com/quokkify/project-toolkit/issues/121)) ([1f6c137](https://github.com/quokkify/project-toolkit/commit/1f6c1378f2dd7cadf32d398e4f4de5c82bf015f7))
* **validate:** handle unreadable copier.yml ([#123](https://github.com/quokkify/project-toolkit/issues/123)) ([baf0aab](https://github.com/quokkify/project-toolkit/commit/baf0aab9b5ce68a5e277df5efb56086b5e0b054a))

## [2.12.1](https://github.com/quokkify/project-toolkit/compare/v2.12.0...v2.12.1) (2026-08-11)


### Bug Fixes

* **actions:** update Allure report action ([#114](https://github.com/quokkify/project-toolkit/issues/114)) ([18d4ec6](https://github.com/quokkify/project-toolkit/commit/18d4ec65143bda06cd6629683fc806b6b824c721))

## [2.12.0](https://github.com/quokkify/project-toolkit/compare/v2.11.1...v2.12.0) (2026-08-09)


### Features

* **actions:** forward compose lifecycle hooks ([#106](https://github.com/quokkify/project-toolkit/issues/106)) ([cb0391a](https://github.com/quokkify/project-toolkit/commit/cb0391aa5546172dca8ba10c0a7a66ef9ee510e9))

## [2.11.1](https://github.com/quokkify/project-toolkit/compare/v2.11.0...v2.11.1) (2026-08-08)


### Bug Fixes

* **allure:** harden generated workflow inputs ([#99](https://github.com/quokkify/project-toolkit/issues/99)) ([0e8adfb](https://github.com/quokkify/project-toolkit/commit/0e8adfbb5cced488e281cbfe180e2a1a04f755b1))

## [2.11.0](https://github.com/quokkify/project-toolkit/compare/v2.10.1...v2.11.0) (2026-08-08)


### Features

* **allure:** support external workflow artifacts ([#98](https://github.com/quokkify/project-toolkit/issues/98)) ([cb1357e](https://github.com/quokkify/project-toolkit/commit/cb1357e29a77075d2168e2a1cbd375f0a45a1aff))


### Bug Fixes

* **fleet:** align Copier release answers ([#94](https://github.com/quokkify/project-toolkit/issues/94)) ([6b171ce](https://github.com/quokkify/project-toolkit/commit/6b171cea17b7e2d4e4798380b4a75fe36aaabb52))

## [2.10.1](https://github.com/quokkify/project-toolkit/compare/v2.10.0...v2.10.1) (2026-08-06)


### Bug Fixes

* **allure:** update report action to v0.2.1 ([#91](https://github.com/quokkify/project-toolkit/issues/91)) ([9e0c1a6](https://github.com/quokkify/project-toolkit/commit/9e0c1a62551b22b8a8b161a17d9174f7d801b3d2))

## [2.10.0](https://github.com/quokkify/project-toolkit/compare/v2.9.1...v2.10.0) (2026-08-06)


### Features

* add Copier Allure reporting to project template ([#84](https://github.com/quokkify/project-toolkit/issues/84)) ([e3e384d](https://github.com/quokkify/project-toolkit/commit/e3e384db947cbead8b79c4219d95f25bbac81a5c))

## [2.9.1](https://github.com/quokkify/project-toolkit/compare/v2.9.0...v2.9.1) (2026-08-06)


### Bug Fixes

* **allure:** update report action to v0.2.0 ([#85](https://github.com/quokkify/project-toolkit/issues/85)) ([2abc6f9](https://github.com/quokkify/project-toolkit/commit/2abc6f9b8dcdc8c5d513702c15e78ef47b6831b5))

## [2.9.0](https://github.com/quokkify/project-toolkit/compare/v2.8.2...v2.9.0) (2026-08-06)


### Features

* report Copier template inventory ([#79](https://github.com/quokkify/project-toolkit/issues/79)) ([7f874b2](https://github.com/quokkify/project-toolkit/commit/7f874b24f59aad334613223cc4b6f979770328ef))


### Bug Fixes

* canonicalize Copier template source URLs ([#71](https://github.com/quokkify/project-toolkit/issues/71)) ([388e35f](https://github.com/quokkify/project-toolkit/commit/388e35f7b7fefbe408beb8ed97dc5a4f1df9ce5d))
* preserve Copier answers formatting during audit ([#73](https://github.com/quokkify/project-toolkit/issues/73)) ([be4e244](https://github.com/quokkify/project-toolkit/commit/be4e2445139d5798b6fc677e21664aa55d728a40))

## [2.8.2](https://github.com/quokkify/project-toolkit/compare/v2.8.1...v2.8.2) (2026-08-03)


### Bug Fixes

* harden generated project automation workflows ([#69](https://github.com/quokkify/project-toolkit/issues/69)) ([10000c3](https://github.com/quokkify/project-toolkit/commit/10000c3057166ca7be5b47348acb5fe34d3fb354))

## [2.8.1](https://github.com/quokkify/project-toolkit/compare/v2.8.0...v2.8.1) (2026-08-03)


### Bug Fixes

* exclude non-consumer repositories from Copier audit ([#66](https://github.com/quokkify/project-toolkit/issues/66)) ([123167f](https://github.com/quokkify/project-toolkit/commit/123167fede66543fe4ca91d206e60a8bf3aa34ca))

## [2.8.0](https://github.com/quokkify/project-toolkit/compare/v2.7.2...v2.8.0) (2026-08-03)


### Features

* automate Copier fleet updates ([#64](https://github.com/quokkify/project-toolkit/issues/64)) ([784b675](https://github.com/quokkify/project-toolkit/commit/784b67579e9fae07ffbaf3b0eec1f557fe2aa4c1))

## [2.7.2](https://github.com/quokkify/project-toolkit/compare/v2.7.1...v2.7.2) (2026-08-02)


### Bug Fixes

* **actions:** support Allure installation tokens ([#61](https://github.com/quokkify/project-toolkit/issues/61)) ([7b7b82c](https://github.com/quokkify/project-toolkit/commit/7b7b82c1c39513b4523d61e3a186c12175cf2e20))

## [2.7.1](https://github.com/quokkify/project-toolkit/compare/v2.7.0...v2.7.1) (2026-08-02)


### Bug Fixes

* **actions:** update secure Allure reporter ([#59](https://github.com/quokkify/project-toolkit/issues/59)) ([b61eb85](https://github.com/quokkify/project-toolkit/commit/b61eb8506769dbe1e2787a0d93fcbbad8800b688))

## [2.7.0](https://github.com/quokkify/project-toolkit/compare/v2.6.0...v2.7.0) (2026-08-02)


### Features

* **actions:** add Allure report action ([#57](https://github.com/quokkify/project-toolkit/issues/57)) ([e09af98](https://github.com/quokkify/project-toolkit/commit/e09af98bff6783e81f92dc526f20290de674c266))

## [2.6.0](https://github.com/quokkify/project-toolkit/compare/v2.5.3...v2.6.0) (2026-08-02)


### Features

* **ci:** split validation jobs and add CodeQL ([#49](https://github.com/quokkify/project-toolkit/issues/49)) ([cedeea9](https://github.com/quokkify/project-toolkit/commit/cedeea98dd085ce8496202fd0eec141e28938640))
* wire gh-pages subdirectory compatibility wrapper to immutable standalone action ([#55](https://github.com/quokkify/project-toolkit/issues/55)) ([5bd0355](https://github.com/quokkify/project-toolkit/commit/5bd03558151e7d8159b94d3a3cff12642760f000))


### Bug Fixes

* **security:** resolve CodeQL validation alerts ([#51](https://github.com/quokkify/project-toolkit/issues/51)) ([a3a6978](https://github.com/quokkify/project-toolkit/commit/a3a697891447e09fc5e778a0e72c271a6a1cc8b8))

## [2.5.3](https://github.com/quokkify/project-toolkit/compare/v2.5.2...v2.5.3) (2026-08-01)


### Bug Fixes

* **actions:** authenticate gh-pages git with askpass ([#46](https://github.com/quokkify/project-toolkit/issues/46)) ([117229a](https://github.com/quokkify/project-toolkit/commit/117229addda82d2dd1a16a2d200e9aa19d0d79a7))

## [2.5.2](https://github.com/quokkify/project-toolkit/compare/v2.5.1...v2.5.2) (2026-08-01)


### Bug Fixes

* **actions:** use real token for gh-pages auth ([#44](https://github.com/quokkify/project-toolkit/issues/44)) ([c7cba31](https://github.com/quokkify/project-toolkit/commit/c7cba315692f61a4e17bd07536531a3d407c109b))

## [2.5.1](https://github.com/quokkify/project-toolkit/compare/v2.5.0...v2.5.1) (2026-08-01)


### Bug Fixes

* **actions:** pass token to gh-pages git auth ([#42](https://github.com/quokkify/project-toolkit/issues/42)) ([41b2e36](https://github.com/quokkify/project-toolkit/commit/41b2e3697f3d41905bf95e7b6b0f2a03e50ef2b6))

## [2.5.0](https://github.com/quokkify/project-toolkit/compare/v2.4.0...v2.5.0) (2026-08-01)


### Features

* **actions:** add gh-pages report retention ([#40](https://github.com/quokkify/project-toolkit/issues/40)) ([7f797ab](https://github.com/quokkify/project-toolkit/commit/7f797abd4a2efa95989fe341eba8392f76e636b3))

## [2.4.0](https://github.com/quokkify/project-toolkit/compare/v2.3.0...v2.4.0) (2026-08-01)


### Features

* **actions:** add gh-pages subdirectory deploy action ([#38](https://github.com/quokkify/project-toolkit/issues/38)) ([5aaca14](https://github.com/quokkify/project-toolkit/commit/5aaca142a43b998e0756b2995d13f4bec1bf2990))

## [2.3.0](https://github.com/quokkify/project-toolkit/compare/v2.2.0...v2.3.0) (2026-08-01)


### Features

* **renovate:** track validation dependencies ([#30](https://github.com/quokkify/project-toolkit/issues/30)) ([8707332](https://github.com/quokkify/project-toolkit/commit/870733296b04f650249b96f80f70dc11e3aa9525))


### Bug Fixes

* **renovate:** use quokkify shared preset ([#28](https://github.com/quokkify/project-toolkit/issues/28)) ([583d403](https://github.com/quokkify/project-toolkit/commit/583d40315cd5587b1570635f51a8866215d44d20))

## [2.2.0](https://github.com/quokkify/project-toolkit/compare/v2.1.0...v2.2.0) (2026-08-01)


### Features

* **copier:** support config-only projects ([#24](https://github.com/quokkify/project-toolkit/issues/24)) ([d932533](https://github.com/quokkify/project-toolkit/commit/d932533b27c3d2d1b7117cab994fce7eb6ce0379))

## [2.1.0](https://github.com/quokkify/project-toolkit/compare/v2.0.1...v2.1.0) (2026-08-01)


### Features

* **actions:** add JUnit step summary ([#13](https://github.com/quokkify/project-toolkit/issues/13)) ([b3dfca7](https://github.com/quokkify/project-toolkit/commit/b3dfca76183b306e57624885c67d8069f3e15d21))

## [2.0.1](https://github.com/quokkify/project-toolkit/compare/v2.0.0...v2.0.1) (2026-08-01)


### Bug Fixes

* **actions:** use quokkify repositories ([#11](https://github.com/quokkify/project-toolkit/issues/11)) ([63b504d](https://github.com/quokkify/project-toolkit/commit/63b504dc5f63ba3cce5a9e15837bae61155eb3cc))

## [2.0.0](https://github.com/ylazakovich/project-toolkit/compare/v1.1.1...v2.0.0) (2026-07-31)


### ⚠ BREAKING CHANGES

* Compose startup and container-health ownership moves to the pinned standalone v2.3.0 action. Legacy wait-for-health=false and show-logs-on-failure=false modes now fail closed before startup.

### Features

* delegate Compose startup to standalone health action ([68e51e0](https://github.com/ylazakovich/project-toolkit/commit/68e51e07bd48d804d6e9b7543ad830126b3a096b))

## [1.1.1](https://github.com/ylazakovich/project-toolkit/compare/v1.1.0...v1.1.1) (2026-07-31)


### Bug Fixes

* **actions:** validate Gradle wrappers ([#7](https://github.com/ylazakovich/project-toolkit/issues/7)) ([d933683](https://github.com/ylazakovich/project-toolkit/commit/d933683e8143db428888a3a0707903580c600f1a))

## [1.1.0](https://github.com/ylazakovich/project-toolkit/compare/v1.0.0...v1.1.0) (2026-07-31)


### Features

* **copier:** add shared Renovate presets ([#5](https://github.com/ylazakovich/project-toolkit/issues/5)) ([3e1f7fc](https://github.com/ylazakovich/project-toolkit/commit/3e1f7fc9a48b13ab36d79667536920d3bc618667))

## 1.0.0 (2026-07-31)


### Features

* **actions:** add reusable setup and compose primitives ([#2](https://github.com/ylazakovich/project-toolkit/issues/2)) ([6fa4b48](https://github.com/ylazakovich/project-toolkit/commit/6fa4b481e1271111b82939ca538c6554104a8e0f))
* initialize reusable project toolkit ([#1](https://github.com/ylazakovich/project-toolkit/issues/1)) ([d3798b5](https://github.com/ylazakovich/project-toolkit/commit/d3798b5b656d61e6f2e0fde4e8a62e67be9227f3))
* **release:** add Release Please driver ([#3](https://github.com/ylazakovich/project-toolkit/issues/3)) ([56590cb](https://github.com/ylazakovich/project-toolkit/commit/56590cb91bfdd92856235949c9364485593342f2))

## Changelog

Release Please maintains this file from Conventional Commits.
