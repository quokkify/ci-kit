# CI Kit CLI migration roadmap

**Start here.** Keep the current ci-kit release train and repository name. Fund a small TypeScript comparison first. The first useful deliverable is one command that can render JUnit results in a terminal and a GitHub job from the same data. The first decision is whether this is easier to extend without losing today's safeguards.

Status on 16 December 2026: proposal for review. No runtime, package or consumer changes. Milestones describe evidence, not release dates. [Design](../superpowers/specs/2026-12-16-cli-platform-design.md) · [Decisions](../decisions/cli-platform.md) · [First four PRs](../superpowers/plans/2026-12-16-cli-junit-pilot.md)

## Why invest, and where to stop

The plugin model pays for itself if a second integration can use stable results and diagnostics without adding special cases to the engine. TypeScript adds value when the same implementation can be consumed locally and by a GitHub adapter without a second runtime. npm earns its place only when an empty Java consumer can restore the reviewed set of tools and run offline after installation. These are three separate experiments.

| Result | Next decision |
| --- | --- |
| A second reporter needs engine changes | Revise the smallest contract once, repeat with a fresh reporter. If it still leaks domain knowledge, keep Python and extract narrower interfaces |
| Typed host works, Node filesystem parity fails | Keep the current Action. Limit TS to reporting on validated data. Require a separate design review before extending to another subsystem |
| Node works, independent package restore fails | Keep a private build or bundled distribution. Defer third-party loading and fleet adoption |
| Consumer cannot roll back cleanly | Stop expansion and restore the old writer. Resolve ownership before the next batch |

## First review window

Time-box the first investment to four focused changes. Start with the filesystem feasibility note and reference harness. The second change has only synthetic plugins. The third adds JUnit, without adjusting the engine to fit it. Review Gate A before starting the fourth change. If the safety argument is missing, end the experiment with the bridge findings. No migration of Java, release logic or Copier belongs in these PRs.

For a concrete example, a Java maintainer with existing XML files runs the private build from the toolkit checkout during the pilot. Point the input workspace at those files. In the future product the equivalent invocation is `ci-kit junit summary --format json`. A GitHub caller selects the GitHub renderer for the same input. A red test suite should produce matching failure counts in both. The test job retains responsibility for the failing verdict. The CLI must never require the Java project to become a Node workspace.

## Delivery sequence

Each row requires the preceding evidence. One row can take several focused PRs. Record the responsible maintainer, base and candidate SHAs, immutable artifact digest where applicable, command, run URL, observed result and rollback revision in each promotion PR. A red or missing check blocks that promotion. Existing required checks stay in force.

| Stage | Deliverable and boundaries | Evidence to advance |
| --- | --- | --- |
| P0 · Reference | Capture Python contract, negative controls and platform feasibility. No production edits | A deliberately corrupted result fails comparison. Document Linux descriptor handling before committing to the XML port |
| P1 · Host | Private CLI, typed command, typed reporter, Python bridge. Compare both paths in isolated jobs | Gate A in the [pilot plan](../superpowers/plans/2026-12-16-cli-junit-pilot.md). Add a reporter without editing Core |
| P2 · Independent implementation | Replace the bridge in the experiment only | Gate B. No Python on the candidate runtime path. Publish the evidence in the PR, keep the old Action |
| P3 · Configuration and execution | Add config normalization, strict plan, discovery, scripts, then hooks in separate PRs | Equivalent YAML and trusted TS yield identical normalized plans. Missing pins, ambiguous discovery, privilege escalation and invalid groups fail before execution. Verify cancellation, error and cleanup cases below |
| P4 · Java and Allure | Start with one Gradle fixture, then Maven. Run Java tests and collect JUnit and Allure artifacts. Use existing trusted publication jobs | Same commands, component IDs, counts, exit status and artifact names for local strict and GitHub runs. A failed test still produces a report. A stale report cannot publish |
| P5 · Distribution | Build local tarballs first. Exercise grouped versions, plugin compatibility, isolated install and rollback. Only then propose a separate npm preview release | Clean project without root package.json, no global CLI, exact transitive restoration, successful offline run, tamper rejection and independent optional-plugin bump |
| P6 · Ownership | Implement presets, doctor, migration preview and sync for one low-risk module. Then transfer one consenting consumer | Two renders with zero second diff, no clobbered local edits and observed rollback. Follow the [fleet playbook](cli-fleet-migration.md) |
| P7 · Expansion | Port Node, Python and Docker independently when a consumer needs them. Migrate labels, Renovate and security with one owner each. Keep release orchestration last | Per-module compatibility matrix and old/new fixture evidence. Release needs a sandbox rehearsal of prepare, guard, tag, retry and back-merge with no real publication |
| P8 · Retirement | Close old writer routes and decide command-name handover. Review 1.0 separately | No unresolved owners, all supported projects accounted for, plugin compatibility policy and upgrade guide published, two successive routine update cycles with no manual repair, rollback exercised |

### P3 acceptance cases

- Normalize first. Snapshot a local discovery decision and the same project in strict mode with declared values. Compare redacted plans. Two config files require a selector. A conflicting preset and project value must show its origin.
- Start with a synthetic sequential script. A failed build skips ordinary tests and runs cleanup once. A failed cleanup cannot erase the original error. A standalone valid summary of failed tests remains successful.
- Add a parallel group with controlled completion barriers. Two siblings may overlap. The next step waits for both. Invert completion order and require identical result order. Timeout terminates descendants. Cancellation schedules no new ordinary work.
- Add hooks only after these results are stable. Test partial initialization and reverse cleanup, retry history, an empty script rejected at validation, a failing required reporter and a second working reporter. Keep publication outside hooks.

### P4 to P6 adoption contract

Keep the first external trial additive and read-only. Run a candidate at a reviewed commit in a disposable sandbox before asking a consumer to opt in. Keep old results authoritative and compare the same source revision. Do not select an existing required rollout pilot for the first handoff. Preserve old job names and gate semantics until the operator changes them through review. No changes to repository settings are part of this proposal.

The second plugin should contribute a typed Allure result reference without importing the Java implementation. A report-only consumer should be able to request just the reporter. Source results moving across jobs still pass through the existing provenance checks. See [trust boundaries](../architecture/cli-trust.md).

### Release rehearsal

1. Keep all packages private during P0–P4. Do a disposable registry or local tarball rehearsal first. Confirm the npm scope, identity, publisher permissions and available package names before a public preview.
2. In an ordinary reviewed preparation PR into dev, version only the fixed platform group, genuinely changed independent packages and affected dependents. Restrict changes to package manifests, package changelogs, lockfile and version intent records. Retain the current [toolkit release process](../versioning.md) as the sole writer of the root changelog and GitHub releases.
3. Dry-run three changes. A platform fix bumps every fixed member. An optional reporter fix leaves platform versions unchanged unless dependency ranges require it. An incompatible API major blocks older plugins before import. Check no manifest references an unpublished dependency.
4. Only after explicit publication approval, publish reviewed tarballs built at a verified immutable toolkit tag from an isolated job. Keep npm versions independent of the toolkit tag. Do not create additional GitHub Releases. Record the tag-to-package manifest and digests. If a partial retry finds the same version with different bytes, stop. Roll consumers back by pinning the previous known-good set. Never replace immutable artifacts.

## Evidence behind the plan

[Plugin lifecycle research](../research/cli-plugins.md) · [Toolchain research](../research/cli-toolchain.md) · [Current architecture](../architecture.md) · [Current versioning](../versioning.md)

The local sample found 71 workflow files with direct ci-kit uses across 11 other checkouts. This is a snapshot of local copies, not a current fleet inventory. Refresh from the fleet audit before planning a rollout. GitHub [does not redirect Action or reusable workflow calls](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations) after a repository rename.
