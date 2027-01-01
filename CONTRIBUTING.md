# Contributing

Use Conventional Commits, create one focused branch/PR, and keep workflows atomic. Before opening a PR run:

```console
python scripts/validate.py --static
python scripts/validate_python_fixture.py
node scripts/validate_node_fixture.mjs
bash scripts/validate_java_fixture.sh
# Or run the complete canonical suite:
python scripts/validate.py
actionlint -ignore 'property "workflow_(repository|sha)" is not defined' -ignore 'unexpected key "queue" for "concurrency" section' .github/workflows/*.yml examples/*.yml
git diff --check
```

The `actionlint` line matches CI, which pins actionlint 1.7.12. That version does not know the properties
`job.workflow_repository` and `job.workflow_sha` and the key `concurrency.queue`, so the command ignores only those three.

## Branch and PR title rules

Never commit to `main` or `dev`; open a PR into `dev` from a dedicated branch named
`<type>/<short-kebab-slug>`, for example `feat/gradle-problems-summary`,
`fix/allure-component-defaults` or `chore/bump-pinned-actions`. Pull requests into `dev`
are squash-merged. Bots use their own prefixes: `renovate/`, `release/`, `back-merge/`
(the release App), `automation/` and `ci-kit/`.

PR titles must match `type(scope): summary`, with a required scope and `!` before the colon
for a breaking change (plus a `## Migration` section; a `BREAKING CHANGE:` footer is optional). Allowed types: `feat`, `fix`,
`perf`, `refactor`, `docs`, `test`, `ci`, `chore`, `build`, `style`, `revert`, and `deps`
(dependency updates). Branch types use the same list. Repositories with a PR-title check
enforce this format; the title becomes the changelog entry either way.

New third-party Actions must be pinned to a full commit SHA and covered by Renovate. Add a composite action only with evidence of repeated step-level logic. Do not create or move release tags: only the release automation creates tags.

## Pull request titles and release notes

Release notes are rendered from merged pull requests by `scripts/enrich_release_notes.py`
(the same helper every consumer gets through the `release` module). Only the title, the
labels and the `## Release note`, `## Usage example` and `## Migration` sections are
published; everything else in the body is for reviewers.

- `feat`, `fix`, `perf` and `revert` are shown to users; every other type is listed under a
  collapsed "Internal changes". The label `release-notes: internal` moves a `feat` or `fix`
  that only maintainers notice there too.
- The title is the headline: what the user notices, at most 72 characters, without file or
  function names.
- `## Release note`: one paragraph, at most 300 characters, for users. Required for `feat`,
  `perf` and breaking PRs, encouraged for `fix`. The label `release-notes: title-only`
  waives it when the title says everything.
- A `!` title needs `## Migration` with numbered upgrade steps (`## Breaking change` is
  accepted as an alias).
- A merged pull request's title and body stay release inputs until its release merges. After
  an edit, run the `Release` workflow on the open `release/X.Y.Z` branch to refresh the notes.

The core module's `PR contract` check (`.github/workflows/pr-contract.yml`) enforces these
rules from the PR event alone. Pull requests opened by bots (GitHub Apps such as Renovate,
Dependabot and the release App's bot) are exempt; a branch name never is.

The script of its step is generated; edit the rest of the workflow by hand. The same holds for
the step `Select languages with TypeScript` of `codeql-analysis.yml`. The PR contract rules are in
`plugins/builtin/decisions/src/pr-contract.ts` and the script in `pr-contract-workflow.ts` next to
it. After editing a source, run `pnpm install` and `node scripts/render-workflow-steps.mjs` and
commit the workflow. `scripts/validate.py` fails on a stale or hand-edited script without Node.js;
`--check` of the generator, which the `lint` job runs, also compares the exact bytes.
`scripts/workflow-steps.json` lists the generated steps.
The `lint` job also runs the tests of the TypeScript packages, all but the JUnit plugin, whose tests
compare with Expat, the XML library of `python3`, and newer versions accept other names. The
`CLI pilot` workflow runs them.

The canonical validator automatically runs every root `tests/test_*.py` suite in
filename order through `scripts/run_test_suites.py`. Add new suites there without
editing a list in the validator. Intentional exclusions belong in the runner's
`EXCLUDED_SUITES` with a reason. Child suites inherit
`PROJECT_TOOLKIT_NESTED_VALIDATION=1` so validators launched by tests do not recurse.
Each file is loaded through unittest in an isolated process, including files without
a `unittest.main()` entrypoint. You can run the runner directly for focused
verification. Missing suites and files without test cases fail closed.

The `CLI pilot` workflow also compares the TypeScript `java-build-tool` and `node-package-manager`
commands with the workflow logic: `tests/java_build_tool_shadow.py` and
`tests/node_package_manager_shadow.py` replay fixtures against the built bundle, and a
difference or a failed comparison fails that run. The CodeQL workflow compares its language
selection with a script generated from the TypeScript rules in its own runs, where a difference
is only a `CodeQL shadow` warning. Treat either as a real finding: the two implementations
disagree, so find the changed decision, fix one of them, and add or adjust the fixture that
covers the case.

CI runs the suites as four parallel `unit-tests` matrix shards, each invoked as
`python scripts/run_test_suites.py --shard I/4`; `--list-shards 4` prints the layout.
Shards are balanced by the `SUITE_WEIGHTS` table in the runner (approximate seconds
per suite); update it when suite durations shift noticeably. New suites need no edit
and land in exactly one shard at the default weight. `validate.py` fails when the
shards do not cover every suite once or when a weight names a missing suite, and
`python scripts/validate.py --skip-suites` skips the runner for jobs that shard it.

CodeQL scans toolkit scripts, tests, shipped actions, and executable workflows.
The Actions analysis also renders all `tests/scenarios/modules/*.yml` from the current
working tree before initialization. Generated YAML is temporarily placed under
`.github/workflows/codeql-generated-*` for extraction; raw Jinja files are not
workflow evidence. This rendering does not execute template tasks or extensions.
Run it only in a disposable checkout: generated files are for analysis, not commits.
