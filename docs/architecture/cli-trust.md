# CLI trust boundaries

Proposed design. The caller chooses the execution policy **before** reading the
checkout. Repository configuration may narrow that policy. Only the workflow
controls triggers, runner selection, credentials and job permissions. Preserve
the [existing security rules](../security.md) and [Allure split](../architecture.md).

## Execution matrix

| Context | Permitted input and execution | Boundary to enforce |
| --- | --- | --- |
| Local inspection of an unfamiliar checkout | Read bounded YAML as data, validate a closed schema and inspect file names. Identify TS configuration without importing it. | No installs, hooks, wrappers, plugin imports or network. Report unresolved steps explicitly. |
| Adaptive local run | After explicit user trust, execute repository TS and selected installed plugins. Detect available tools and explain any fallback. | Show the effective plan. Mark omitted optional work as skipped. Fail missing required work. Never publish by inference. |
| Strict PR validation | Run builds and tests on disposable runners. Treat TS, plugins, Maven and Gradle wrappers, build files and test processes as arbitrary code. | Read-only checkout without persisted credentials. No secrets, write grants, OIDC or shared privileged caches. Enforce required checks outside PR control. |
| Trusted report generation | Run pinned tooling with trusted configuration and validated result data in a separate read-only job. | Never check out the PR, import its configuration or restore its dependency cache. |
| Comment, Pages or package publication | Separate clean jobs consume only the verified artifact for that operation. | Grant only that job's required write permission or publishing identity. No project build, plugin loading or PR commands. |

Strict mode fixes versions, required tasks and allowed providers in reviewed
policy. A PR changing its own YAML, TS or workflow cannot establish that policy.
Use a protected workflow or external required check for enforcement. Reject
unknown keys, conflicting configuration sources, missing pins and attempts to
switch to adaptive mode before executing tasks. Validate TS output against the
same schema as YAML. Importing TS already runs code, so validation cannot make
it safe for a privileged job.

## Build and runtime

- Build the CLI and Action from reviewed sources with a pinned toolchain and
  committed lockfile. Use the project's selected manager, for example
  [npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci/) or
  [pnpm install --frozen-lockfile](https://pnpm.io/cli/install).
  Disable install scripts by default and review any
  [dependency build exceptions](https://pnpm.io/settings/build).
  A frozen install still executes code when a module is imported.
- Ship compiled JavaScript with runtime dependencies available at the pinned
  release. Keep compilers and bundlers in the build. If TS configuration needs
  a loader, ship and pin it as a runtime dependency of that execution path.
  Keep [Actions Toolkit](https://github.com/actions/toolkit) input, output,
  masking and failure handling in the GitHub adapter. Pass validated arguments
  directly to processes and keep secrets out of plans, logs and artifacts.
- Optional and community plugins require explicit selection, exact package
  identity, locked integrity and a compatible API version. Resolve from the
  approved installation only. Never search the workspace or fetch a missing
  plugin on demand. A plugin runs with the host's authority, even in a child
  process. Capability declarations document intent and provide no isolation.
  Privileged jobs use only reviewed, pinned first-party entry points.

## Publication checks

Keep [Java CI](../../.github/workflows/java-ci.yml) a producer of untrusted
results. Preserve the [publisher core](../../.github/workflows/allure-publisher-core.yml)
checks for source workflow name and path, repository, fork and Dependabot
eligibility, current PR head, latest run and attempt, and artifact identity,
count, expiry and size. Bound extraction and reject traversal and links.
Use the called workflow SHA for extraction code and the trusted caller SHA for
report settings. Recheck freshness before commenting. Keep
[Pages](../../.github/workflows/allure-pages.yml) opt-in and independently
verify provenance, report identity and freshness before deployment.
[GitHub's security guidance](https://docs.github.com/en/actions/reference/security/secure-use)
applies even when a privileged workflow receives only artifacts.

For npm releases, bind [trusted publishing](https://docs.npmjs.com/trusted-publishers/)
to the approved repository, workflow and protected environment. Build and
inspect the tarball without publish rights. Verify its digest against the
trusted build record and its name and version against the approved release.
Only the dedicated GitHub-hosted publish job gets `id-token: write`. Publish
the verified tarball with lifecycle scripts disabled and no fallback token.

## Acceptance fixtures

| Injected condition | Required observation |
| --- | --- |
| TS or a plugin writes a marker on import | Inspection and publication leave the marker absent. |
| Optional local tool absent, then the same tool required in CI | Local plan records a skip. CI exits nonzero without downloading it. |
| PR requests adaptive mode or substitutes a plugin with different integrity | Trusted gate rejects the plan before plugin import. |
| PR artifact contains a traversal entry or a newer run supersedes it | No extraction outside staging, comment or deployment. |
| Tarball digest differs or OIDC is unavailable | No release and no retry with a stored credential. |
