# CI Kit as a programmable CLI

Design proposal · 16 December 2026 · baseline [dev at 7e7d9fa](https://github.com/quokkify/ci-kit/tree/7e7d9fa7b6baaf1a5720e112f6500b5376c93fc5)

**Decision to make after the pilot:** Can the same typed extension run locally and in a GitHub job, reproduce an existing result and accept a second independently developed reporter without changing the engine? Only expand the port if the answer is yes. A second gate requires a Node-only path before distribution. No consumer moves as part of this proposal.

[Delivery map](../../roadmap/cli-platform.md) · [First implementation plan](../plans/2026-12-16-cli-junit-pilot.md) · [Decision record](../../decisions/cli-platform.md) · [Trust boundaries](../../architecture/cli-trust.md)

## Product and constraints

A Java maintainer should be able to reproduce the failing part of a CI job locally. A workflow author should be able to invoke one operation or a named sequence. A plugin author should be able to add a reporter against a public contract, with fixtures and no access to private engine types. A repository maintainer should be able to upgrade by reviewing a bounded diff and revert by restoring the previous pins.

The agreed direction is an incremental migration inside ci-kit. The CLI composes typed capabilities. Independent commands, lifecycle hooks and named scripts coexist. Scripts support ordered steps and explicit parallel groups. Users can choose YAML or TypeScript, local discovery or strict reproducibility, built-in or separately installed plugins. Projects share presets. Generated paths have explicit ownership. The workspace uses pnpm and Turborepo with grouped versions from the first package release. Copier retires in stages.

The recommended implementation is TypeScript on Node, keeping the repository name and existing GitHub paths. npm package names, a 0.x preview line, tool choices beyond the workspace, mode defaults and pilot order are proposals. Verify namespace ownership before promising package names. No rename, publication, global binary installation, consumer edit or automatic plugin installation is implied.

## Approaches

| Approach | Gain | Cost and decision |
| --- | --- | --- |
| Python registry on existing modules | Cheapest route to extensibility and Copier reuse | Keep as fallback if local/Action reuse or TS authoring benefits fail to materialize |
| TypeScript host beside Python | Same command and reporter contract for terminal and GitHub, with optional npm delivery | Selected direction. Pay for a bounded overlap, certify one operation at a time |
| Replace all workflows with a pipeline engine | Centralized scheduling | Reject. Jobs, runners, permissions, dependencies and approval environments already belong to the caller |

The [existing architecture](../../architecture.md) remains authoritative for shipped versions. The current [plan](../../../tools/ci_kit/plan.py) checks Allure artifact counts and the [gate](../../../tools/ci_kit/gate.py) knows step labels. Move these policies into producers and consumers of typed results only after parity. Keep cross-module uniqueness checks and required-job aggregation shared. Retain the current Python gate until its replacement rejects every currently rejected incomplete run.

## Pilot boundary

Start with the JUnit summary operation. Gate A proves the host by wrapping the unchanged Python collector and independently rendering results. Gate B requires an independent Node implementation before expanding the port. Require Linux x64 and macOS arm64 for the pilot, Node 24 on both and 26 as an additional Linux check. Windows support is deferred. Here Node-only means emitted JavaScript and reviewed JavaScript dependencies without Python, a native addon, a separate helper executable or an install-time build. If the file safety requirement cannot be met, retain Python for that boundary and reconsider the scope explicitly.

## Ownership of execution

```mermaid
flowchart LR
  Terminal --> CLI
  GitHubJob --> CLI
  CLI --> Loader[Trusted composition and config]
  Loader --> Registry
  Registry --> Engine
  Engine --> Run[Run result]
  Run --> Console
  Run --> Summary[GitHub summary]
  Plugins --> API[Public capability contracts]
  Registry --> API
  Engine --> API
```

The CLI owns argument parsing, configuration selection and wiring. Core imports the API only among workspace packages. It validates registrations, schedules work and preserves results. Plugin code imports public contracts and its own dependencies. Providers translate environment and output conventions. Check the import graph in CI, including deep imports. A fixture plugin built outside the workspace must compile against packed public artifacts. A capability restricts the interface presented to a plugin. It cannot restrict arbitrary code in the host process.

| Capability | Input and output | Rule |
| --- | --- | --- |
| command | Validated options, bounded context → command outcome and typed artifacts | Unique namespaced command, explicit invocation |
| reporter | Immutable completed result → text or structured output | Provider alone writes runner files. Never retry a command to rerender |
| detect / doctor | Workspace metadata → evidence or findings | No subprocesses from repository scripts during discovery |
| hook | Immutable event → diagnostic or declared contribution | Register before execution, preserve stable ordering |
| generator | Resolved data + ownership manifest → proposed path changes | No writes during planning |
| provider | Host-selected environment → supported I/O | No inferred permission elevation |

Start with command and reporter only. The first result is in memory and scoped to one process. A script shares typed artifact descriptors across steps. A separate process needs a validated manifest with schema version, run ID and workspace-relative paths. Crossing jobs requires explicit artifact transfer and trust checks. Persistent history, replay, notifications and automatic retries of failed commands are outside the pilot.

## Execution semantics to test before adopting scripts

```yaml
scripts:
  verify:
    - run: java build
    - parallel:
        - run: java test
        - run: security scan
    - run: junit summary
      when: always
```

This is a target configuration fragment. A strict job also needs the pinned providers, commands and input configuration. It assumes independent branches with disjoint writable paths.

1. Validate the whole script before spawning anything. Reject cycles, unknown commands, empty groups, duplicate IDs and nested parallel groups in v1. The first scheduler has a maximum of two concurrent children by default. Allow explicit lower limits.
2. Emit start once. For each started step emit before, then exactly one terminal event, then after. Emit skipped for steps whose condition is false. Within a hook phase use registration order, except resource cleanup which unwinds in reverse. Preserve declaration order in summaries even when completion order differs. An initialization error prevents command execution. Finalize initialized hooks once.
3. Default condition is success so far. Failure means a prior required step failed or timed out. Always permits reporting or cleanup after failure. Drain sibling branches before evaluating the next group. Record allowed failures separately. They do not clear a required failure. Disable retry by default. Permit bounded explicit retry only on commands declaring repeat safety.
4. On cancellation stop scheduling ordinary work, signal child process groups and bound cleanup. A forced kill cannot guarantee hooks. Reject publication from cleanup. Required provider/report failures fail an otherwise successful run. Preserve the earliest required failure in declaration order and list secondary diagnostics.
5. Proposed exit codes are 0 for successful work, 1 for runtime failure, 2 for invalid input or contract and 130 for interruption. Pass through the legacy collector's input error as 2. A failed test command followed by a successful summary still exits 1. A standalone report containing test failures exits 0 when aggregation succeeds.
6. Dry run prints the ordered plan, resolved inputs with secrets redacted and branch limits. It never runs project commands, installs packages or writes files. Evaluating TypeScript itself executes code. An untrusted dry run accepts data only.

## Configuration and distribution

Resolve one project root and one explicitly selected config. With both `ci-kit.yml` and `ci-kit.config.ts` present, require an explicit choice. Validate both into one versioned data model. Limit YAML to data, reject duplicate keys and unknown fields. TypeScript exports data in a trusted process. Never embed callbacks in the normalized plan. Keep plugin activation in a separate trusted registry.

Proposed precedence from low to high is defaults, local detection, ordered presets, project values, declared environment inputs, CLI flags. Merge maps recursively, replace arrays atomically, treat absence as inheritance and reject undeclared nulls. Reject recursive extends and incompatible schemas. Show the origin of each value in `config explain`. Redact secrets. Ambiguous local builds require a selector. Strict CI and local strict mode use only explicit inputs and immutable resolutions. Discovery can report drift. It cannot modify the plan. Trust policy overrides all config sources.

Bundle selected official plugins. Resolve optional and community packages only during an explicit install or update. Keep a project lock including transitive resolution and integrity, platform and API versions, preset identities and generated schema version. Reuse an existing installer in an isolated tool directory. A Java consumer should need no root Node manifest. Prove a cold, frozen install and rejection of a mismatched lock before exposing installation in CI. Read [the trust policy](../../architecture/cli-trust.md) before introducing executable configuration.

## Migration boundaries

Use the repository-local preview entry point only. The Python [console script](../../../pyproject.toml) and the [generated updater](../../../modules/core/template/.github/workflows/copier-update.yml.jinja) both rely on `ci-kit`. Reserve the short name for a deliberate handover. Never let a change to PATH switch an existing updater.

GitHub jobs retain triggers, permissions, tokens, matrix and artifact trust. The initial workflow stays unchanged. Use separate workspaces for legacy validation and Node builds because [the static validator](../../../scripts/validate.py) recursively reads JSON, YAML and Markdown, including installed dependency directories when present. Keep the existing security checks intact.

[Migration playbook](../../roadmap/cli-fleet-migration.md) covers path ownership and rollback. Adopt one writer per path. Preserve old immutable tags and all callers until explicit migration. A green local plugin alone authorizes no fleet rollout.
