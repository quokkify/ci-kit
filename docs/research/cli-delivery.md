# P5 · Delivering a pinned CLI to a Java project

## Decision rule recorded before measurement

Can a Java consumer install a pinned TypeScript CLI through npm conveniently and reliably? Require all four checks on **both** macOS arm64 and Linux x64 for any recommendation. The consumer must keep its root unchanged without global installation, repeat both commands offline, reject a modified artifact before executing its contents and restore the previous build by changing one pin. A failed or missing check blocks a recommendation for that method.

Recommend A for consumers only if it passes those checks and needs no more preparation steps, commands or installed bytes than B on either host. Recommend B for a TypeScript consumer if it passes, uses no additional runtime over A and dominates A on those costs with at least one strict improvement on each host. Otherwise defer the choice. Report elapsed time separately because shared runners vary. Keep C for JUnit alone while a TypeScript route still needs Python and provides no additional requested capability. P5 cannot replace the JUnit Action or close Gate B.

| Delivery | 1 · Root / global | 2 · Preparation + invocation | 3 · Offline | 4 · Tamper | 5 · Rollback | 6 · Consumer runtimes |
| --- | --- | --- | --- | --- | --- | --- |
| A · local npm tarballs | Pending | Verify and stage, npm ci, run | Pending | Pending | Pending | npm for install, Node and Python for JUnit |
| B · single ESM file | Pending | Verify and copy, run | Pending | Pending | Pending | Node and Python for JUnit |
| C · pinned Python toolkit | Pending | Verify and stage, venv, three pip installs, run | Pending | Pending | Pending | Python and pip |

Count preparation actions after receipt of the release and trusted digest, then one command to launch help and one more to collect JUnit. Count the integrity check and staging as one common operation. Exclude producer builds and downloads of release files. Measure a fresh install with an empty package cache and a second fresh install with that cache, then count regular file bytes including manifests and virtual environments, excluding caches and input archives. These are package-cache conditions, not OS cache controls. Use the same small JUnit XML and temporary Java project. Record install, help and aggregation timings separately.

## Boundaries

The [preview bridge](../../plugins/builtin/junit/src/bridge.ts) refers to a collector outside the npm package. A requires staging that collector inside the package. B must carry it in the ESM file. Both still execute Python for aggregation. Neither needs Python for help. The [shipped Action](../../actions/junit-step-summary/action.yml) runs the collector directly. C measures toolkit installation and CLI help, then runs that same collector from the pinned source. It is not a Python CLI JUnit subcommand. A direct Action user does not pay for installing the full toolkit.

Use two pinned private builds from 34335b0 and 4ba5fb1. Their runtime sources are equivalent. Check the installed revision and exercise the older build after rollback. This measures artifact selection only. It cannot establish compatibility across released versions. The trusted pin is supplied independently of the files under test. Origin authentication, publication and registry availability are outside the experiment.
