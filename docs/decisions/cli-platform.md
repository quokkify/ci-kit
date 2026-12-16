# CI Kit CLI decision record

16 December 2026 · [Design](../superpowers/specs/2026-12-16-cli-platform-design.md) · [Delivery gates](../roadmap/cli-platform.md)

“Chosen” records the product direction. “Proposed” identifies implementation choices that need evidence before adoption. None of these records changes the current supported interfaces.

## ADR 01 · Keep the repository and evolve in place

**Chosen:** Incrementally add a CLI platform beside the existing Python code. Preserve the current callers and GitHub Actions as the first integration. **Proposed:** Keep the name ci-kit and stage releases as private builds followed by npm previews. A second repository would duplicate maintenance and migrating GitHub paths would break old callers. A long-running rewrite branch delays consumer evidence. Accept short-term runtime overlap with an explicit retirement gate.

## ADR 02 · Make the CLI a composition root

**Chosen:** A plugin can contribute several typed capabilities. Independent commands, lifecycle hooks and named scripts coexist. The scheduler supports sequential execution and explicit parallel groups. Leave general DAGs to CI. Separate consumer process results from reporter and publication errors. **Proposed:** Start with command and reporter contracts. Add other capabilities when a real second use case proves the boundary. Allure's shared result store is the useful precedent. See [research](../research/cli-plugins.md).

## ADR 03 · Separate reproducibility from trust

**Chosen:** Local discovery with strict CI, YAML and TypeScript feeding one model. **Proposed:** YAML by default, typed data exports for trusted contexts, immutable policies for privileged jobs. Explicit strict mode must reproduce CI locally. TypeScript configuration and plugins execute with host authority. Refuse untrusted imports in privileged jobs even when the dependency is locked. See [trust boundaries](../architecture/cli-trust.md).

## ADR 04 · Group releases and keep installation explicit

**Chosen:** pnpm workspaces and Turborepo. Bundle core official plugins. Support independent optional and community plugins. Share a version across the CLI, Core, API, provider shipped with the CLI and built-ins. Let optional plugins and presets version independently from the first package release. **Proposed:** Use Changesets fixed groups, an isolated installation and frozen transitive resolution. Avoid a second release bot during comparison. The trade-off is an explicit compatibility matrix. Verify it by installing packed artifacts outside the workspace.

## ADR 05 · Transfer ownership one path at a time

**Chosen:** Phase out Copier. Managed files update after a clean comparison, scaffold files transfer to the project and disabled paths remain untouched. Reuse shared presets. **Proposed:** Start with a read-only comparison. Preserve every legacy reader and writer until a reviewed handoff. Two competing update paths invalidate the pilot. See [migration and rollback](../roadmap/cli-fleet-migration.md).

## ADR 06 · Treat TypeScript as an investment hypothesis

**Proposed:** Start on Node with JUnit. The existing [Action](../../actions/junit-step-summary/action.yml) has a narrower contract than the [release flow](../../tools/ci_kit/release/flow.py) and needs no write token. Prove a second extension, then measure independent collection. A bridge does not prove a safe Node port. Keep Python when its filesystem guarantees cannot be matched. Revisit a Python registry if the capability design fails to remove coupling. Avoid building a new template engine, package resolver or CI scheduler to justify a language change.
