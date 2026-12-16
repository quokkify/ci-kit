# P5 · Delivering a pinned CLI to a Java project

**Choose B for a Java project that needs the TypeScript CLI. Keep the existing Python Action for JUnit alone.** All three routes passed the four mandatory checks on both runners. The ESM bundle saved 91,249 installed bytes (34.7%) and one consumer installation command compared with npm. Both TypeScript routes still invoke Python for JUnit. The direct collector finished fastest on both hosts. There is no evidence here to justify requiring npm for this consumer or publishing the CLI.

## Decision rule recorded before measurement

Can a Java consumer install a pinned TypeScript CLI through npm conveniently and reliably? Require all four checks on **both** macOS arm64 and Linux x64 for any recommendation. The consumer must keep its root unchanged without global installation, repeat both commands offline, reject a modified artifact before executing its contents and restore the previous build by changing one pin. A failed or missing check blocks a recommendation for that method.

Recommend A for consumers only if it passes those checks and needs no more preparation steps, commands or installed bytes than B on either host. Recommend B for a TypeScript consumer if it passes, uses no additional runtime over A and dominates A on those costs with at least one strict improvement on each host. Otherwise defer the choice. Report elapsed time separately because shared runners vary. Keep C for JUnit alone while a TypeScript route still needs Python and provides no additional requested capability. P5 cannot replace the JUnit Action or close Gate B.

## Results on both hosts

The [decision rule](https://github.com/quokkify/ci-kit/commit/52913da8080a40b44965731e477d4f3f3bf59dd7) preceded the runs. The [measured revision](https://github.com/quokkify/ci-kit/commit/40ff9806f765dda6fbef0d1221e0f217f911229b) corrected the build adapter after an [initial preparation failure](https://github.com/quokkify/ci-kit/actions/runs/49843183255/job/153581999575). The original adapter expected an async declaration in the compiled bridge. The change corrected the match and left the criteria intact.

| Delivery | 1 · Root / global | 2 · Preparation steps / commands through help | 3 · Offline | 4 · Tamper | 5 · Rollback | 6 · Consumer runtimes |
| --- | --- | --- | --- | --- | --- | --- |
| A · local npm tarballs | Unchanged / local | 2 / 3 · verify and stage, npm ci, help | Pass | Refused | Pass | npm to install, Node to launch, Python for JUnit |
| B · single ESM file | Unchanged / local | 1 / 2 · verify and copy, help | Pass | Refused | Pass | Node to launch, Python for JUnit |
| C · pinned Python toolkit | Unchanged / local | 5 / 6 · verify and stage, venv, three pip installs, help | Pass | Refused | Pass | Python and pip |

The step counts follow the procedure in the harness, including one shared verification and staging operation. Executing JUnit adds one command in each case. The deployed B file runs with `node ci-kit.mjs`. Its aggregation path extracts the embedded Python script temporarily.

### Measurements

One observation per cell on [Linux x64](https://github.com/quokkify/ci-kit/actions/runs/49843907956/job/153584577740) and [macOS arm64](https://github.com/quokkify/ci-kit/actions/runs/49843907956/job/153584578288). Both used Python 3.15.2, pnpm 10.32.1 and esbuild 0.25.12. Linux used Node 24.22.3 and npm 11.19.1. macOS used Node 24.23.0 and npm 11.21.3.

| Host | Method | Cold install ms | Warm install ms | Installed bytes | Help ms | JUnit ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Linux x64 | A | 334.92 | 321.14 | 263,299 | 50.38 | 180.36 |
| Linux x64 | B | 0.55 | 0.66 | 172,050 | 37.68 | 111.07 |
| Linux x64 | C | 10,551.64 | 10,271.98 | 77,837,978 | 176.75 | 67.81 |
| macOS arm64 | A | 558.80 | 611.24 | 263,299 | 107.08 | 301.09 |
| macOS arm64 | B | 0.72 | 2.33 | 172,050 | 68.27 | 211.57 |
| macOS arm64 | C | 11,826.14 | 8,998.60 | 75,157,728 | 167.43 | 63.85 |

These measurements cover local installation after receipt of artifacts. B installs by verifying and copying a file. Its warm run repeats that copy. Neither the network cost of downloading a release nor cache speedups can be inferred from these samples. C includes the entire Python toolkit and a venv for installation, but its JUnit timing covers the standalone Action collector. Runtime requirements and the recommendation follow from the execution paths and recorded rule. A host without Python was not tested.

### Measurement convention

Count preparation actions after receipt of the release and trusted digest, then one command to launch help and one more to collect JUnit. Count the integrity check and staging as one common operation. Exclude producer builds and downloads of release files. Measure a fresh install with an empty package cache and a second fresh install with that cache, then count regular file bytes including manifests and virtual environments, excluding caches and input archives. These are package-cache conditions, not OS cache controls. Use the same small JUnit XML and temporary Java project. Record install, help and aggregation timings separately.

## Boundaries

The [preview bridge](../../plugins/builtin/junit/src/bridge.ts) refers to a collector outside the npm package. A requires staging that collector inside the package. B must carry it in the ESM file. Both still execute Python for aggregation. Neither needs Python for help. The [shipped Action](../../actions/junit-step-summary/action.yml) runs the collector directly. C measures toolkit installation and CLI help, then runs that same collector from the pinned source. It is not a Python CLI JUnit subcommand. A direct Action user does not pay for installing the full toolkit.

Use two pinned private builds from 34335b0 and 4ba5fb1. Their runtime sources are equivalent. Check the installed revision and exercise the older build after rollback. This measures artifact selection only. It cannot establish compatibility across released versions. The trusted pin is supplied independently of the files under test. Origin authentication, publication and registry availability are outside the experiment.

## Reproduction and interpretation

The read-only [delivery workflow](../../.github/workflows/cli-delivery.yml) runs the [harness](../../tests/research/cli-delivery/run.py) on both architectures. With both commits in local Git history, Python 3.15, Node 24, npm, pnpm 10.32.1 and esbuild 0.25.12 on PATH, run from the repository root on either host.

```sh
python3.15 tests/research/cli-delivery/run.py
```

- The [producer](../../tests/research/cli-delivery/build.py) stages copies only. A packs five workspace packages plus Commander into local tarballs and locks all six with npm integrity values. B bundles the same CLI and writes its embedded collector to the existing private temporary directory during aggregation. C uses the [release workflow](../../.github/workflows/release-tag.yml) installation sequence in a fresh venv. The Action collector travels alongside the Python source.
- Downloads happen during preparation. npm installs from local tarballs with lifecycle scripts disabled. pip uses a local wheel directory and the two pinned hash lists. Cold and warm refer to the installer cache on this host. Warm also starts from an empty tool directory. Installed bytes count regular file lengths after staging inputs are removed. Java compilation and JDK provisioning are outside the measurement.
- The harness keeps per-build SHA-256 manifests outside the artifact directories. It changes the CLI tarball, ESM file or Python collector and requires rejection before staging. This tests the shared verifier. It does not independently test npm or pip rejection, signing or a compromised producer.
- The [offline launcher](../../tests/research/cli-delivery/offline.py) denies networking with the macOS sandbox or IPv4 and IPv6 socket creation with Linux libseccomp. A loopback probe must fail with a permission error before each offline command. Both help and JUnit run again after a one-pin rollback. The harness checks the revision marker, all eight JUnit fields and the Java fixture contents.
- Python orchestrates the experiment. The ESM bundle has no external JavaScript package dependency. Its embedded collector still needs the Python interpreter. Neither producer tooling nor the network policy launcher forms part of the CLI.
