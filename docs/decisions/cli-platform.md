# CI Kit CLI decisions

**Paused · 16 December 2026.** Continue moving workflow logic from YAML into the Python CLI. Keep the existing JUnit Action and its filesystem guarantees. The [pilot specification](../superpowers/specs/2026-12-16-cli-platform-design.md) remains a record of the experiment.

## When to resume

Revisit the TypeScript track when any one of these conditions holds.

- The owner explicitly accepts limiting the JUnit guarantee to Linux runners.
- A real consumer can drop a delivery step by using TypeScript, for example a JavaScript Action that removes a release job's pip installation.
- Node provides a documented way to open a child relative to a held directory descriptor on both target platforms.

Reopening the track does not authorize an Action replacement, a release change or publication.

## Current decisions

- **ADR 01 · Evolve in place.** Preserve existing workflow paths, Python CLI, release process, fleet and permissions. Evaluate TypeScript per operation. Keep CodeQL selection in Python. [Snapshot export](https://github.com/quokkify/ci-kit/pull/681) demonstrated a reusable data boundary. The [closed comparison](https://github.com/quokkify/ci-kit/pull/682) found no delivery or reuse advantage for TypeScript. The [merged Python command](https://github.com/quokkify/ci-kit/pull/684) runs in shadow mode alongside the authoritative inline Python selection.
- **ADR 02 · Compose commands and reporters.** Keep typed capabilities. Defer named scripts, parallel groups and lifecycle hooks until two real use cases demonstrate the need. Synthetic fixtures do not qualify.
- **ADR 03 · Use data-only configuration.** Accept schema-validated YAML or JSON. Exclude executable TypeScript configuration. Allow local discovery and require explicit reproducible inputs in strict CI.
- **ADR 04 · Keep packages private.** Retain pnpm workspaces and Turborepo. If packages ship, version the platform and built-ins together and optional plugins and presets independently. No installer or public SDK commitment.
- **ADR 05 · Preserve file ownership.** Keep Copier. Before any P6 handoff, require a three-way merge for editable `managed` files that preserves independent changes automatically and reports overlapping edits. In [the S2a comparison](https://github.com/quokkify/ci-kit/pull/683), Copier kept the local rename and applied the upstream changes. A digest check alone raised a false conflict. The tested projen workflow blocked direct writes and silently overwrote edits made by replacing the file. See the [scaffold deletion caveat](../roadmap/cli-fleet-migration.md#assign-one-writer-per-path).

## ADR 06 · Decide each experiment separately

**Gate A passed for composition.** The [external reporter](../roadmap/cli-pilot-evidence.md#external-reporter-evidence) passed the [acceptance checks](../superpowers/specs/2026-12-16-cli-platform-design.md#gate-a) against the frozen contract without Core or Plugin API changes. Passing it cannot select a language.

**P5 favors a single ESM file for Java consumers.** If the TypeScript CLI ships, use the [tested bundle](https://github.com/quokkify/ci-kit/pull/685). It needs fewer installation steps and fewer bytes than the npm archives. Consumers can run it without npm. Both TypeScript delivery paths still require Python for JUnit.

**Gate B is blocked for pure Node.** The [directory descriptor study](../research/node-dirfd.md) found a Linux procfs route. On macOS, descriptor paths cannot serve as parent directories and the public Node 24 API offers no equivalent operation. A drop-in replacement cannot meet the [published contract](../../actions/README.md) on both systems with those primitives.

[P3–P8](../roadmap/cli-platform.md) are paused. Each direction requires separate justification and approval.
