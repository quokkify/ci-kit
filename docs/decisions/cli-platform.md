# CI Kit CLI decisions

**Resumed · 16 December 2026; canary approved the same day.** The JUnit collector now runs on Node inside the pilot, so a single ESM file runs without Python. The owner approved a canary: publish that file as a GitHub Release asset together with its SHA-256 digest, and run it in shadow mode in one consumer next to the JUnit Action. The shipped JUnit Action and its README stay unchanged. No other package is published. The [next steps roadmap](https://github.com/quokkify/ci-kit/pull/690) orders this work. Continue moving other workflow logic from YAML into the Python CLI. The [pilot specification](../superpowers/specs/2026-12-16-cli-platform-design.md) remains a record of the experiment.

## When to resume

Revisit the TypeScript track when any one of these conditions holds.

- The owner explicitly accepts limiting the JUnit guarantee to Linux runners.
- A real consumer can drop a delivery step by using TypeScript, for example a JavaScript Action that removes a release job's pip installation.
- Node can walk a directory tree with the published containment on both target platforms. The [`chdir` method with `dev:ino` checks](../research/node-dirfd.md) meets this condition.

Reopening the track does not authorize an Action replacement. The canary above is the only publication it authorizes. The canary design decides the release channel. The owner approves that design before anything is published, whether it changes the release flow or cuts a separate pre-release.

## Current decisions

- **ADR 01 · Evolve in place.** Preserve existing workflow paths, Python CLI, release process, fleet and permissions. Evaluate TypeScript per operation. Keep CodeQL selection in Python. [Snapshot export](https://github.com/quokkify/ci-kit/pull/681) demonstrated a reusable data boundary. The [closed comparison](https://github.com/quokkify/ci-kit/pull/682) found no delivery or reuse advantage for TypeScript. The [merged Python command](https://github.com/quokkify/ci-kit/pull/684) runs in shadow mode alongside the authoritative inline Python selection.
- **ADR 02 · Compose commands and reporters.** Keep typed capabilities. Defer named scripts, parallel groups and lifecycle hooks until two real use cases demonstrate the need. Synthetic fixtures do not qualify.
- **ADR 03 · Use data-only configuration.** Accept schema-validated YAML or JSON. Exclude executable TypeScript configuration. Allow local discovery and require explicit reproducible inputs in strict CI.
- **ADR 04 · Keep packages private.** Retain pnpm workspaces and Turborepo. If packages ship, version the platform and built-ins together and optional plugins and presets independently. No installer or public SDK commitment. The canary's single ESM file is a release asset for one shadow consumer, not a published package.
- **ADR 05 · Preserve file ownership.** Keep Copier. Before any P6 handoff, require a three-way merge for editable `managed` files that preserves independent changes automatically and reports overlapping edits. In [the S2a comparison](https://github.com/quokkify/ci-kit/pull/683), Copier kept the local rename and applied the upstream changes. A digest check alone raised a false conflict. The tested projen workflow blocked direct writes and silently overwrote edits made by replacing the file. See the [scaffold deletion caveat](../roadmap/cli-fleet-migration.md#assign-one-writer-per-path).

## ADR 06 · Decide each experiment separately

**Gate A passed for composition.** The [external reporter](../roadmap/cli-pilot-evidence.md#external-reporter-evidence) passed the [acceptance checks](../superpowers/specs/2026-12-16-cli-platform-design.md#gate-a) against the frozen contract without Core or Plugin API changes. Passing it cannot select a language.

**P5 favors a single ESM file for Java consumers.** If the TypeScript CLI ships, use the [tested bundle](https://github.com/quokkify/ci-kit/pull/685). It needs fewer installation steps and fewer bytes than the npm archives. Consumers can run it without npm. Since [the Node collector](https://github.com/quokkify/ci-kit/pull/689), the bundle no longer needs Python for JUnit.

**Gate B containment is achievable in pure Node.** The [directory walk study](../research/node-dirfd.md) corrects an earlier finding that only a descriptor-relative open could meet the [published contract](../../actions/README.md). A walk that changes the working directory one level at a time, checking `dev:ino` after every descent and ascent, meets it on Linux and macOS. Two independent probes read no decoy file outside the root, while controls without the checks did. The remaining Gate B comparisons still apply to any proposed replacement.

[P3–P8](../roadmap/cli-platform.md) remain paused, except the P5 canary. Each direction requires separate justification and approval.
