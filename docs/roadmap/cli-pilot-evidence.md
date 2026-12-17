# CLI pilot evidence

[Plan](../superpowers/plans/2026-12-16-cli-junit-pilot.md) · [Baseline source](../../actions/junit-step-summary/junit_step_summary.py)

## P0 feasibility

_Historical P0 finding, superseded by [the Gate B walk](https://github.com/quokkify/ci-kit/pull/688) and [the Node collector](https://github.com/quokkify/ci-kit/pull/689)._ **Proceed with the private bridge only. Hold the independent collector.** Source review at 7e7d9fa shows that the Python collector opens each workspace-relative component via a held parent directory descriptor, rejects links and rechecks the opened file type before a bounded read. Passing a prechecked string to a later open would allow an ancestor to change between operations. The [Node 24 public file API](https://nodejs.org/docs/latest-v24.x/api/fs.html) documents path-based open without a parent descriptor argument. No equivalent pure JavaScript technique has been demonstrated here on both target platforms. A successful fixture comparison alone cannot close that gap.

Use the Python implementation unchanged for XML handling. The preview independently parses the eight output records and renders the Markdown from those values. This can establish host and reporter behavior only. Keep the existing Action authoritative. Any narrower design using externally staged immutable inputs requires separate review.

## Reproduction and review

The read-only [pilot workflow](../../.github/workflows/cli-pilot.yml) runs the Python reference against fresh paired workspaces, including mutations that must fail comparison. Check that the corpus count is positive and mismatch count zero. The [driver](../../tests/cli/compare_junit.py) never prints raw XML or captured process diagnostics on mismatch.

No consumer upgrade, replacement Action, package release or command-name handover follows from a green comparison. Record the PR revision, exact job URL and platform, versions, mismatch counts and measurements before deciding Gate A. At 34335b0 all 48 original comparison cases matched on [Linux 24](https://github.com/quokkify/ci-kit/actions/runs/49808150239/job/153457925900), [Linux 26](https://github.com/quokkify/ci-kit/actions/runs/49808150239/job/153457925871) and [macOS 24](https://github.com/quokkify/ci-kit/actions/runs/49808150239/job/153468368229). Those jobs predate the external reporter. See the [decision record](../decisions/cli-platform.md) for the remaining evidence.

## Private preview

The workspace is intentionally private. Build in a dedicated checkout with Node 24 and pnpm 10.32.1. The CLI runs the Node JUnit collector and needs no Python. Keep this checkout separate from the Python static-validation tree because its scans include installed dependencies.

```sh
pnpm install --frozen-lockfile --ignore-scripts
pnpm build
node packages/cli/dist/main.js junit summary --paths 'test-results/**/*.xml' --format json
```

The example scans the current workspace, honoring GITHUB_WORKSPACE when set. Select console for human output. Only explicit GitHub mode appends to GITHUB_OUTPUT and GITHUB_STEP_SUMMARY. Exit 0 reports successful aggregation even for failed test cases, 2 rejects inputs and 1 signals a runtime failure. Use `--fail-on-missing` to reject empty matches. No global command is installed.

For each CI matrix entry retain the installed size, install time and process timings from the job log. The timing comparison alternates the order of the Python and bridge processes on fresh trees containing 100 reports with 100 passing cases each. First and median of five subsequent measurements exclude fixture creation. The first run of this corpus follows the compatibility suite, so it does not measure a completely cold machine. Peak memory remains a separate measurement before promotion.

## External reporter evidence

The [consumer](../../tests/cli/reporter/failure-share.mts) compiles in a fresh directory outside the workspace against [two locally packed packages](../../tests/cli/pack-reporter.sh). Strict compilation succeeded with API major 1 and the unchanged JUnit types from 34335b0. The public types describe the result, but the reporter still needs its own runtime decoder because the payload arrives as unknown.

The [host check](../../packages/cli/acceptance/external-reporter.mjs) requests JSON and the external report together. It checks a single collection per request, frozen results, exact counts, empty denominators, untouched runner files and rejection of incompatible data.

**Gate A closed for composition at [bf27b39](https://github.com/quokkify/ci-kit/commit/bf27b39ba59290e4851e76eeb0bfc4595c1872e0).** Core, Plugin API and the built-in JUnit package are unchanged from 34335b0. Each job compiled the external consumer against packed public types with pnpm 10.32.1, passed both host checks against the real command and negative controls, and reported zero mismatches against the [reference](https://github.com/quokkify/ci-kit/actions/runs/49825607934/job/153519597944).

| Job | Node | Python | Cases matched | Python median | Bridge median |
| --- | --- | --- | --- | --- | --- |
| [Ubuntu](https://github.com/quokkify/ci-kit/actions/runs/49825607934/job/153519816475) | 24.22.3 | 3.12.16 | 48/48 | 77.2 ms | 132.2 ms |
| [Ubuntu](https://github.com/quokkify/ci-kit/actions/runs/49825607934/job/153519816515) | 26.13.1 | 3.12.16 | 48/48 | 69.6 ms | 121.8 ms |
| [macOS 15](https://github.com/quokkify/ci-kit/actions/runs/49825607934/job/153519816427) | 24.23.0 | 3.12.10 | 48/48 | 54.6 ms | 102.8 ms |

The bridge still runs Python and took longer in every job. Gate B remains open. This result authorizes no change to the shipped Action or distribution model.
