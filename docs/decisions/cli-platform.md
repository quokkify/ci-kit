# CI Kit CLI decisions

**Migration started · 22 December 2026.** The owner decided to move everything except Copier from Python to TypeScript, one command at a time, inside ci-kit and next to the Python code. This replaces the pause on P3–P8 and the earlier rule that release operations stay in Python. The [roadmap](../superpowers/plans/2026-12-16-cli-next-steps-roadmap.md#track-t--move-the-cli-to-typescript) sets the order. The [pilot specification](../superpowers/specs/2026-12-16-cli-platform-design.md) remains a record of the experiment.

The JUnit canary approved on 16 December keeps running in the background: one ESM file, published as a GitHub Release asset with its SHA-256, compared in shadow mode with the JUnit Action in one consumer. Its target of 30 runs and 14 days no longer holds the migration back. The shipped JUnit Action and its README stay unchanged. Replacing that Action is a separate decision.

## How the migration works

- **One command at a time.** The existing Python tests and fixtures are the reference. A port must match their output, error output and exit codes, or list each difference. The owner accepts that list by merging the switch.
- **Shadow, then switch.** A new command first runs in ci-kit's own CI next to the Python one. The switch is a separate pull request, and the owner merges it.
- **No lasting duplicates.** The Python version is deleted after its command switches, not before.
- **Stop when it does not pay.** If TypeScript simplifies nothing, or parity does not hold, the pull request says so and proposes what to do instead.
- **Release moves after the other CLI commands, except `plan`**, and after a rehearsal in `ci-kit-sandbox-release`.
- **Copier stays for now.** `add`, `update`, `drift` and the fleet scripts that work through Copier are not ported. Copier's future is decided separately at the end. `plan` and `doctor` wait for that decision, because they check drift through Copier.
- **Consumers see no new requirement.** They need no `package.json`. The `ci-kit` name and the Action paths do not change.

## Current decisions

- **ADR 01 · Evolve in place.** Preserve existing workflow paths, the release process, the fleet and permissions while commands move to TypeScript one by one. On 22 December this replaced the earlier choice to keep CodeQL selection in Python. The evidence behind that choice still stands: [snapshot export](https://github.com/quokkify/ci-kit/pull/681) demonstrated a reusable data boundary. The [closed comparison](https://github.com/quokkify/ci-kit/pull/682) found no delivery or reuse advantage for TypeScript. The [merged Python command](https://github.com/quokkify/ci-kit/pull/684) runs in shadow mode alongside the authoritative inline selection.
- **ADR 02 · Compose commands and reporters.** Keep typed capabilities. Defer named scripts, parallel groups and lifecycle hooks until two real use cases demonstrate the need. Synthetic fixtures do not qualify.
- **ADR 03 · Use data-only configuration.** Accept schema-validated YAML or JSON. Exclude executable TypeScript configuration. Allow local discovery and require explicit reproducible inputs in strict CI.
- **ADR 04 · Keep packages private.** Retain pnpm workspaces and Turborepo. If packages ship, version the platform and built-ins together and optional plugins and presets independently. No installer or public SDK commitment. Delivery is one ESM file with its SHA-256 in a GitHub Release of its own, tagged `cli-vX.Y.Z`. ci-kit releases are immutable, so the file cannot be added to `vX.Y.Z` after it is published. A file in the repository pins the version and SHA-256 that the workflows use. The first such release needs a ruleset that protects these tags. Nothing is published to npm. Exception: a rule that one workflow step needs is generated into that step, as for `pr-contract`, `gate` and the CodeQL selection. It needs no download, pin or CLI release.
- **ADR 05 · Preserve file ownership.** Keep Copier. Before any P6 handoff, require a three-way merge for editable `managed` files that preserves independent changes automatically and reports overlapping edits. In [the S2a comparison](https://github.com/quokkify/ci-kit/pull/683), Copier kept the local rename and applied the upstream changes. A digest check alone raised a false conflict. The tested projen workflow blocked direct writes and silently overwrote edits made by replacing the file. See the [scaffold deletion caveat](../roadmap/cli-fleet-migration.md#assign-one-writer-per-path).

## ADR 06 · Decide each experiment separately

**Gate A passed for composition.** The [external reporter](../roadmap/cli-pilot-evidence.md#external-reporter-evidence) passed the [acceptance checks](../superpowers/specs/2026-12-16-cli-platform-design.md#gate-a) against the frozen contract without Core or Plugin API changes. Passing it cannot select a language.

**P5 favors a single ESM file for Java consumers.** The TypeScript CLI ships as the [tested bundle](https://github.com/quokkify/ci-kit/pull/685). It needs fewer installation steps and fewer bytes than the npm archives. Consumers can run it without npm. Since [the Node collector](https://github.com/quokkify/ci-kit/pull/689), the bundle no longer needs Python for JUnit.

**Gate B containment is achievable in pure Node.** The [directory walk study](../research/node-dirfd.md) corrects an earlier finding that only a descriptor-relative open could meet the [published contract](../../actions/README.md). A walk that changes the working directory one level at a time, checking `dev:ino` after every descent and ascent, meets it on Linux and macOS. Two independent probes read no decoy file outside the root, while controls without the checks did. The remaining Gate B comparisons still apply to any proposed replacement.

The [remaining directions](../roadmap/cli-platform.md) follow the migration rules above.
