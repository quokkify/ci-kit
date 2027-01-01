# Gate B · Directory walks in pure Node.js

**Pure Node keeps the [JUnit Action guarantee](../../actions/README.md) on both Linux and macOS.** The walk changes the working directory one level at a time and checks `dev:ino` after every descent and every ascent. Two independent probes could not make it read a file outside the root. Controls that drop either check did read it.

The [Python collector](../../actions/junit-step-summary/junit_step_summary.py) holds directory descriptors and opens each child relative to its parent with `dir_fd`. The [Node 24 filesystem API](https://nodejs.org/docs/latest-v24.x/api/fs.html) has no `openat` equivalent. The kernel, however, holds the working directory as a reference to the directory itself, not as a path string. Node passes relative paths to the kernel unchanged. The working directory can therefore act as the held descriptor, provided every `chdir` is checked.

## Method

1. Open the root with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW`, `chdir` into it, and require `stat(".")` to match the descriptor's `dev:ino`.
2. List with `readdirSync(".")`. Entry types are hints only; open flags and `fstat` decide.
3. To descend, open the child with `O_DIRECTORY | O_NOFOLLOW`, `fstat` it and `chdir(name)`, then require `stat(".")` to match. Keep the descriptor open while inside, so its inode number cannot be reused.
4. To read, open the file relative to the working directory with `O_NOFOLLOW | O_NONBLOCK`, require a regular file from `fstat`, and read through the descriptor up to the byte limit.
5. To ascend, `chdir("..")`, then require `stat(".")` to match the held parent. Any mismatch aborts the walk.

Both checks are required. `chdir` follows a symlink swapped in after the open. `..` resolves to the directory's current parent, which is outside the root if the directory was moved. The check reads `stat(".")`, not the name, so reverting a swap before the check cannot hide it.

## Evidence

The two probes were written independently and ran on 16 December 2026, with 10,000 walks per stress run.

| Probe                                                    | Platform                            | Candidate                                                                                                                             | Positive controls                                                                                                                                                 | Python collector                   |
| -------------------------------------------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| 1 · [harness](../../tests/research/node-dirfd/README.md) | macOS arm64 · Node 26.11.1          | 0 decoy reads. Stress aborts 4,746 (A1), 5,626 (A2), 1,594 (A3). 0 of 50 injected cases                                               | Path walk 9,310 (A1). Without the checks 1,674 (A1), 299 (A2). Path walk with checks before and after each open 0 (A1). File open without `O_NOFOLLOW` 1,864 (A3) | 0 decoy reads                      |
| 1 · harness                                              | Linux arm64 · Node 24.24.0 · Docker | 0 decoy reads. Stress aborts 199 (A1), 116 (A2), 110 (A3). 0 of 50 injected cases. Procfs walk: 0 decoy reads, 0 of 32 injected cases | Path walk 348 (A1). Without the checks 45 (A1), 47 (A2). Path walk with checks before and after each open 12 (A1). File open without `O_NOFOLLOW` 138 (A3)        | 0 decoy reads                      |
| 2 · separate implementation                              | macOS arm64 · Node 26.11.1          | 0 decoy reads against 62,288 file swaps and 40,341 directory swaps                                                                    | Unprotected walks read the decoy in 2,375 of 5,000 and 2,000 of 2,000 attempts                                                                                    | 0 decoy reads in 500 runs per race |
| 2 · separate implementation                              | Linux arm64 · Node 24.24.0 · Docker | 0 decoy reads against 55,263 file swaps and 45,953 directory swaps                                                                    | Unprotected walks read the decoy in 4,737 of 5,000 and 1,980 of 2,000 attempts                                                                                    | 0 decoy reads in 500 runs per race |

The attacks:

- **A1:** swaps an intermediate directory with a symlink to a decoy directory outside the root.
- **A2:** moves the directory, possibly the working directory, under a decoy parent.
- **A3:** swaps a report file with a symlink to a decoy file.
- **A5 (injection only):** deletes the directory.

The harness injects each attack synchronously at every point of every walker, and also runs A1–A3 against it in a tight loop in a second process. It judges the run with [fixed criteria](../../tests/research/node-dirfd/criteria.md). Probe 2 walked once to discover files, then re-checked the whole descent from the root before each read, as Python does. Probe 1 read during a single walk. Both designs passed.

Rejected alternatives:

- **Linux procfs:** opening through `/proc/self/fd/<n>/<name>` also passed, including with `hidepid=invisible`. It fails closed when `/proc` is missing. macOS has no traversable descriptor path, so it cannot serve both platforms.
- **`node:wasi` preopens:** these fail without any race. An intermediate symlink to a directory outside the preopen was followed, and a final symlink was followed even with `lookupflags` set to 0. Only a literal `..` was refused.
- **Path strings with `lstat` checks:** checking ancestors before and after each open fails when a swap lands after the first check and is reverted before the second.
- **A native `openat` addon:** it is unnecessary.

## Caveats

- **Main thread only.** `process.chdir` throws `ERR_WORKER_UNSUPPORTED_OPERATION` in worker threads, and the working directory is shared by the whole process. A dedicated process, such as a CLI run, needs no child process. Asynchronous filesystem calls with relative paths must not run during the walk.
- **No `process.cwd()` inside the walk.** Once the working directory is removed, it throws `ENOENT`. Record the starting directory before the walk and return to it by absolute path. The harness exits with a failure if a walker calls `process.cwd()`.
- **Hard links.** Both Python and Node read a hard link to a file outside the root on the same filesystem. The published guarantee does not cover hard links, so a port keeps parity.
- **Parity with Python.** Python re-walks from the root for every read. It therefore aborts in some states where a single-pass walk reads the real, already-checked directory after that directory moved. Neither reads a decoy. Probe 2 shows the two-phase design also works.
- **Inode identity.** The checks rely on `dev:ino` staying unique while a descriptor is open. That holds on APFS, overlayfs and tmpfs. Filesystems with unstable inode numbers would cause false aborts, which fail closed.
- **Platforms tested.** All evidence comes from arm64, on Apple Silicon and in Docker's arm64 Linux VM. The x64 gap stays open until the [CI job](../../.github/workflows/node-dirfd.yml) runs on hosted x64 runners. Node 24 was not run on macOS.
- **Future Node versions.** Node 26 adds virtual filesystem hooks to `openSync`, `readdirSync` and `statSync`. They stay inactive unless a module registers a virtual filesystem. Rerun the harness when the Node version changes.
- **README wording.** The Action README says the walk goes "through directory fds". That phrase would need rewording only if the Action itself moved to Node, because this walk goes through the checked working directory and uses descriptors only as identity anchors.

## Reproduce

Run from the repository root with Node 24 or newer and Python 3.9 or newer. The [harness README](../../tests/research/node-dirfd/README.md) shows the Linux run in Docker from a macOS host.

```sh
base=$(mktemp -d)
python3 -I tests/research/node-dirfd/driver.py --base "$base/run" \
  --collector actions/junit-step-summary/junit_step_summary.py --out "$base/results.jsonl"
python3 -I tests/research/node-dirfd/summarize.py "$base/results.jsonl"
```
