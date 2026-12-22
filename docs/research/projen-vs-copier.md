# Updating a workflow with local edits

**Keep Copier for shared files.** Only Copier preserved a consumer's workflow rename while also applying an unrelated upstream change without manual intervention (S2a). A replacement for editable managed files needs a three-way merge using the previous render, the consumer's file and the proposed render. A digest alone can detect a change but cannot say whether the edits overlap.

## What we compared

On 16 December 2026 we compared Copier 9.19.1, projen 0.105.37 and a [Python digest model](../../tests/research/projen-vs-copier/bin/hmode.py). Each scenario starts in a separate Git repository. The v2 fixture changes a synthetic workflow reference, adds a lint job, changes a Renovate preset and inserts a README paragraph. The references are inert fixture data. No workflow runs in a consumer repository.

The main Copier template uses the README and Renovate entries from [ci-kit's skip list](../../copier.yml). The control removes both entries. The projen project and digest model manage Renovate directly, so their preset changes reflect different ownership policies. All three generate the workflow. Only the README models a scaffold across all three.

## Observations

| Scenario | Copier with skip rules and reject files | projen | Digest model |
| --- | --- | --- | --- |
| S1 · Clean update | Workflow and answers changed. Existing README and Renovate stayed at v1. | Workflow and Renovate updated. README stayed at v1. | Same three output files as projen. State changed too. |
| S2a · Rename workflow away from upstream edits | Kept `CI (consumer)`, updated the reference and added lint. No rejects. | Synthesis restored `name: ci` without warning after the file was replaced. Exit 0. | Kept the rename and wrote the proposed workflow to `.rej`. Exit 1. |
| S2b · Append a job at the same end of the file as lint and edit README | The v2 workflow landed. The consumer job went to `.rej`. README kept the local line. | A direct append failed with permission denied. The README edit survived. | Kept the local job and README edit. Wrote the proposed workflow to `.rej`. Exit 1. |
| S3 · Change the same reference | The v2 reference landed. The local pin went to `.rej`. | Synthesis silently replaced the local pin after file replacement. Exit 0. | Kept the local pin and rejected the proposed render. Exit 1. |
| S4 · Delete README | Recreated README with v2 text. | Recreated the missing sample with v2 text. | Recreated the missing scaffold with v2 text. |
| S5 · Return to v1 after S2b | Refused the downgrade on a clean committed tree. Exit 1. Use version control for rollback. | Synthesizing v1 restored the original workflow and preset. The README edit survived. | After a manual merge and `accept`, applying v1 removed the accepted consumer job. The README edit survived. |
| S6 · Apply v2 twice | Clean Git status on repeat. | Clean Git status on repeat. | Clean Git status on repeat. |

**Conflict handling.** Copier returned 0 for S2b and S3 with both conflict modes. Reject mode produced one workflow reject each. Inline mode left conflict markers in the workflow. The [ci-kit updater](../../tools/ci_kit/update.py) checks for reject files and reports `CIK-UPDATE-001`. Review the direction of a reject before resolving it. Copier saved the local patch, while the digest model saved the proposed file. S2a merged cleanly in both Copier modes.

**Deletion and ownership.** Without skip rules, Copier updated README and Renovate in S1, preserved the workflow rename in S2a, produced a second reject for README in S2b and respected README deletion in S4. With skip rules an existing file is protected only while present. A promise that a scaffold stays deleted requires additional state or an equivalent policy. S4 directly tested README. Renovate shares the skip rule, but the experiment did not delete it.

## Limits

- The bare projen project had an empty default task. The harness executes the TypeScript definition directly with tsx 4.23.16. Generated headers, permissions, step IDs and extra project files can overstate migration noise for an established projen project. Initial adoption and recurring update costs differ.
- In this fixture the generated workflow was read-only (0444). S2a and S3 replaced it via rename in a writable directory. S2b tested direct append as a regular user. These outcomes describe different styles of editing. The writable README uses `SampleFile`.
- The digest model stores SHA-256 values in `.cikit/state.json`, recreates absent scaffolds and has no `disabled` mode. It models a proposed check in isolation. An edited managed file with a different digest requires manual reconciliation even for disjoint edits. S2a demonstrates that cost. S5 shows why accepting a digest cannot preserve a local patch on rollback.
- The fixtures measure file contents, Git changes and exit status. They provide no estimate of conflict frequency or engineering hours across the fleet.

## Reproduce

From the repository root, use Bash, Git, Python 3, uvx, Node.js and npm as a regular user with registry access.

```sh
bash tests/research/projen-vs-copier/run.sh
```

The [runner](../../tests/research/projen-vs-copier/run.sh) prints a fresh temporary directory. It builds local template tags from the two sets of fixture inputs and the [core answers template](../../modules/core/template/), then runs the three approaches and independent exit probes. Top-level tool versions are pinned. Transitive npm dependencies can vary. The harness runs separately from the unit shards.

Inspect `logs/copier/exit-probes.log` for exit codes, rejects and markers. Compare `logs/copier/s2a-disjoint-rej.log` with `logs/projen/s2a-disjoint.log` and `logs/hash/s2a-disjoint.log`. Compare the two Copier S4 logs with and without the `noskip-` prefix. The corresponding repositories under `runs/` retain local commits and working tree changes for inspection. Expected conflicts are recorded in the logs. Completing the script alone does not establish parity.
