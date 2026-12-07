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
