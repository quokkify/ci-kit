# TypeScript CLI toolchain for the JUnit pilot

Research and recommendations, 2026-12-16. The pilot can run privately alongside
the [Python action](../../actions/junit-step-summary/junit_step_summary.py).
Keep its [action contract](../../actions/junit-step-summary/action.yml) and the
existing Python `ci-kit` executable intact while comparing results.

## Tool choices

| Evidence | Recommendation |
| --- | --- |
| [Commander](https://github.com/tj/commander.js) supports nested commands, help, option parsing and async handlers. [oclif](https://oclif.io/docs/plugins/) supports plugin commands, hooks and user-installed extensions. | Use Commander with explicit command registration. Keep parsing at the CLI boundary so tests can call the aggregator directly. Revisit oclif if the later installer would duplicate its plugin lifecycle. |
| [pnpm workspaces](https://pnpm.io/workspaces) enforce local resolution with `workspace:` and rewrite those references when packing. [Node CI](../../.github/workflows/node-ci.yml) already supports frozen pnpm installs. | Pin pnpm in the root `packageManager`, commit one lockfile and use `workspace:*` for internal imports. Inspect the packed manifest for dependencies on unpublished packages before distribution. |
| [Turborepo](https://turborepo.com/docs/crafting-your-repository/configuring-tasks) orders package scripts through `dependsOn` and caches declared outputs. [Nx](https://nx.dev/docs/features/run-tasks) also schedules tasks across projects and supports plugin-inferred tasks. | Use Turborepo with explicit scripts. Build dependencies first via `^build`, declare `dist/**`, then test the local build. Disable caching for parity checks using external fixtures and tasks writing GitHub files. Nx inference adds little to this small, uniform graph. |
| [Node 24 and 26 are LTS lines](https://nodejs.org/en/about/previous-releases). [TypeScript NodeNext](https://www.typescriptlang.org/tsconfig/module.html) follows Node module semantics and evolves with the compiler. | Target Node 24, check 26 as well, and explicitly override Node CI's default of 22 in pilot jobs. Pin TypeScript, use strict ESM with NodeNext and an explicit ES2022 target. Run emitted JavaScript. |

## Minimum dependency budget and acceptance criteria

- **Runtime** — Commander for the bridge. Only the independent collector needs a parser. Evaluate [sax](https://github.com/isaacs/sax-js)
  with strict parsing, strict entities and immediate rejection of DOCTYPE.
  Its authors document limited validation. Treat malformed XML acceptance as
  a blocking discrepancy. [saxes](https://github.com/lddubeau/saxes) was archived
  in 2025. Neither parser has been validated against this repository here.
- **Development** — TypeScript, Node types matching the minimum runtime,
  Turbo and parser types if needed. Use [node:test](https://nodejs.org/api/test.html)
  with strict assertions and child processes for CLI checks. No extra test runner,
  TypeScript loader, publishing tool or remote cache is needed for comparison.
- **Parity** — Run both executables in separate temporary workspaces with the
  same fixture tree. Compare exit status, all eight outputs, Markdown and escaped
  diagnostics against [existing action tests](../../tests/test_composite_actions.py)
  and [escaping tests](../../tests/test_workflow_command_escaping.py). Include
  nested suites, decimal durations, duplicate paths, legacy inputs, missing files,
  symlinks, scan and byte limits, malformed reports and encoded DTDs. Preserve
  bounded traversal and decimal precision. Keep Python active until parity holds.

## Release ownership

The [current flow](../versioning.md) cuts a release branch from `dev`, checks
the merge SHA on `main`, then creates an immutable `vX.Y.Z` release before fleet
updates and back-merge. It has no package publish step. A second version PR
could bypass release preparation, and a second changelog writer could overwrite
the notes shared by the PR, root changelog and GitHub Release.

Keep the existing workflow as sole owner of toolkit versions, tags and notes.
Run the pilot from its build path to avoid shadowing the [Python entry
point](../../pyproject.toml). Defer Changesets while packages stay private (the canary ships one release asset, not a package).

For the chosen grouped release cadence, use a [Changesets fixed
group](https://changesets.dev/guide/config#fixed) for packages that must ship
together at one version. A [linked group](https://changesets.dev/guide/config#linked)
aligns versions for packages being released but allows unchanged members to
skip a release. Neither setting synchronizes with the toolkit tag. Prepare
package versions in a reviewed PR into dev before cutting the release branch, restrict changelogs to package paths,
and publish once from the verified tagged SHA with a package manifest tied to the existing tag.
On retry, verify published versions and integrity before skipping existing
artifacts. If versions must equal the toolkit tag, derive them from that
release instead of running a separate bump calculation.
