# CI Kit CLI decisions

**Start here.** This is the decision record for the private pilot. The [specification](../superpowers/specs/2026-12-16-cli-platform-design.md) explains implementation boundaries. [Evidence](../roadmap/cli-pilot-evidence.md) records measured results. Neither changes the [shipped contracts](../architecture.md).

## Current decisions

- **ADR 01 · Evolve in place.** Preserve existing workflow paths, Python CLI, release process, fleet and permissions. Evaluate TypeScript per operation. Keep CodeQL selection in Python. [Snapshot export](https://github.com/quokkify/ci-kit/pull/681) demonstrated a reusable data boundary. The [selector comparison](https://github.com/quokkify/ci-kit/pull/682) found no simpler delivery or reuse from adding Node.
- **ADR 02 · Compose commands and reporters.** Keep typed capabilities. Defer named scripts, parallel groups and lifecycle hooks until two real use cases demonstrate the need. Synthetic fixtures do not qualify.
- **ADR 03 · Use data-only configuration.** Accept schema-validated YAML or JSON. Exclude executable TypeScript configuration. Allow local discovery and require explicit reproducible inputs in strict CI.
- **ADR 04 · Keep packages private.** Retain pnpm workspaces and Turborepo. If packages ship, version the platform and built-ins together and optional plugins and presets independently. No installer or public SDK commitment.
- **ADR 05 · Preserve file ownership.** Keep Copier. Before any P6 handoff, require a three-way merge for editable `managed` files that preserves independent changes automatically and reports overlapping edits. In [S2a](https://github.com/quokkify/ci-kit/blob/efbc8cdc944c3aa1add0c15adb4a96ae5e2c947d/docs/research/projen-vs-copier.md#observations), Copier kept the local rename and applied the upstream changes. A digest check alone raised a false conflict. The tested projen workflow blocked direct writes and silently overwrote edits made by replacing the file. See the [scaffold deletion caveat](../roadmap/cli-fleet-migration.md#assign-one-writer-per-path).

## ADR 06 · Decide each experiment separately

**Gate A measures composition only.** The [external reporter](../roadmap/cli-pilot-evidence.md#external-reporter-evidence) passed the [acceptance checks](../superpowers/specs/2026-12-16-cli-platform-design.md#gate-a) against the frozen contract without Core or Plugin API changes. Passing it cannot select a language.

**Gate B applies only to a drop-in replacement of the shipped JUnit Action.** Preserve output and filesystem guarantees. Hold that replacement pending proof. Other work can proceed independently.

[P3–P8](../roadmap/cli-platform.md) are possible directions. Each needs its own justification and approval.
