# CLI pilot evidence

[Plan](../superpowers/plans/2026-12-16-cli-junit-pilot.md) · [Baseline source](../../actions/junit-step-summary/junit_step_summary.py)

## P0 decision

**Proceed with the private bridge only. Hold the independent collector.** Source review at 7e7d9fa shows that the Python collector opens each workspace-relative component via a held parent directory descriptor, rejects links and rechecks the opened file type before a bounded read. Passing a prechecked string to a later open would allow an ancestor to change between operations. The [Node 24 public file API](https://nodejs.org/docs/latest-v24.x/api/fs.html) documents path-based open without a parent descriptor argument. No equivalent pure JavaScript technique has been demonstrated here on both target platforms. A successful fixture comparison alone cannot close that gap.

Use the Python implementation unchanged for XML handling. The preview independently parses the eight output records and renders the Markdown from those values. This can establish host and reporter behavior only. Keep the existing Action authoritative. Any narrower design using externally staged immutable inputs requires separate review.

## Reproduction and review

The read-only [pilot workflow](../../.github/workflows/cli-pilot.yml) runs the Python reference against fresh paired workspaces, including mutations that must fail comparison. Check that the corpus count is positive and mismatch count zero. The [driver](../../tests/cli/compare_junit.py) never prints raw XML or captured process diagnostics on mismatch.

No consumer upgrade, replacement Action, package release or command-name handover follows from a green comparison. Record the PR revision, exact job URL and platform, versions, mismatch counts and measurements before deciding Gate A. Runtime evidence is pending.
