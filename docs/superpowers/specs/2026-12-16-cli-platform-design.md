# Private CLI pilot specification

The [decision record](../../decisions/cli-platform.md) governs scope, including the deferred features and the pre-P6 comparison. This document describes the interfaces and acceptance evidence.

## Component boundaries

| Owner | Contract |
| --- | --- |
| CLI | Select the command and renderers, map validated arguments, propagate exit status |
| Core | Check registrations and output kind, execute once, create a frozen snapshot and isolate renderer failures |
| Command | Return a typed success or failure. The JUnit bridge delegates XML handling to the unchanged Python implementation |
| Reporter | Read the snapshot and return text. The provider alone writes GitHub files |
| Workflow | Retain permissions, runner selection, credentials, required checks and publication |

Use separate immutable inputs for observed repository facts, trusted policy and execution results. No reader should run a command embedded in a snapshot. Future YAML and JSON configuration must normalize to the same schema. Reject duplicate keys, unknown fields, ambiguous sources and executable configuration. Apply [trust boundaries](../../architecture/cli-trust.md) before reading project data.

## Gate A

Freeze API major 1 and the `junit.summary/v1` success contract from revision 34335b0. A reporter may import the public Plugin interface and the public JUnitSummary type. It must not import Core internals, cast an unknown payload to JUnitSummary or depend on workspace source paths.

Build the fixture as a separate consumer outside the workspace against packed public artifacts. Require the exact v1 discriminator, title, six nonnegative integer strings (files, tests, passed, failures, errors, skipped), decimal duration string and boolean hasFailures. Validate the totals and flag before rendering. Count errors and assertion failures together, exclude skipped cases from the denominator, and report an explicit empty result when no tests ran. Retain exact counts beyond the safe integer range.

Register this reporter alongside the actual JUnit command. Verify a report with failed, errored and skipped tests, an empty denominator and a count above 2^53. Reject an unknown kind and inconsistent data. Check that the selected host invokes the command once, returns the frozen outcome and writes no runner destinations during the external rendering test. Compare the source and public type surface against the frozen baseline. Keep the existing 48-case comparison on Linux and macOS.

A successful aggregation of failed tests remains successful. Input errors exit 2 and required rendering errors exit 1. Preserve the command verdict when an independent optional renderer fails. Keep the existing Action authoritative.

## Gate B

For a proposed direct replacement only, reproduce all eight outputs, Markdown, diagnostics, input bounds, decimal precision and descriptor-relative containment on Linux x64 and macOS arm64. Require an independent Node-only run and examine cold and warm cost, install size and memory against Python. The bridge cannot prove this. The [implementation plan](../plans/2026-12-16-cli-junit-pilot.md) contains the detailed comparisons.

## Operational limits

Keep the preview entry point local to the checkout to avoid shadowing the [Python console script](../../../pyproject.toml). The [Copier updater](../../../modules/core/template/.github/workflows/copier-update.yml.jinja) still calls that script. Keep Node installs separate from [legacy recursive validation](../../../scripts/validate.py) (no longer needed since 22 December 2026: the validation skips them). Retain the Python gate and all callers until a separately reviewed migration. No implicit publication, fleet adoption or changes to workflow privileges follow from either gate.
