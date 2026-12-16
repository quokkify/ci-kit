# Gate B · Directory-relative opens in Node.js

**The macOS limitation blocks a cross-platform replacement in pure Node.** The [JUnit Action contract](../../actions/README.md) requires a directory-descriptor walk on POSIX runners, refusal of symlinks and protection against unsafe replacements. The [Python collector](../../actions/junit-step-summary/junit_step_summary.py) opens each child relative to its held parent with `dir_fd`, uses `O_NOFOLLOW` and checks the opened file with `fstat` before reading.

The [Node 24 filesystem API](https://nodejs.org/docs/latest-v24.x/api/fs.html) has no public `openat` equivalent. Its open functions take a path without a parent directory descriptor. `O_NOFOLLOW` protects the final component of an open. Reopening an absolute path still resolves its ancestors. Checking the resulting file identity can detect some replacements only after the open.

## Observations

The 16 December 2026 probe held a directory open, renamed it and created a replacement under the old name. Reading `original` through the descriptor path shows that lookup stayed bound to the held directory. This was a deterministic rename check. It did not exercise a concurrent race, Linux x64 or Node 24 on macOS.

| Check                                                 | macOS arm64 · Node 26.11                                  | Linux arm64 · Node 24.24 in Docker |
| ----------------------------------------------------- | --------------------------------------------------------- | ---------------------------------- |
| Public directory-relative open in `fs`                | None found                                                | None found                         |
| Descriptor exposed by `fs.Dir`                        | No                                                        | Not checked                        |
| Read via `/proc/self/fd/<n>/r.xml`                    | `ENOENT`                                                  | `original`                         |
| Read via `/dev/fd/<n>/r.xml`                          | `ENOENT`. Listing the descriptor path returned `ENOTDIR`. | `original` via procfs              |
| Open a symlink child with `O_DIRECTORY \| O_NOFOLLOW` | Not checked                                               | Refused with `ENOTDIR`             |

On Linux, [procfs descriptor links](https://man7.org/linux/man-pages/man5/proc_pid_fd.5.html) provide the required lookup behavior when the process can traverse them. A collector would need to open one component at a time with `O_NOFOLLOW` and add `O_DIRECTORY` for directories. A missing or restricted procfs prevents this approach. The probe establishes a lookup primitive only.

On macOS, the descriptor path could not serve as a parent directory. With the documented Node 24 API and these paths, a pure Node collector cannot preserve the published guarantee across both platforms. A native addon falls outside the single-file experiment. Keep Python for the shipped Action. Any Linux-only scope requires an explicit [owner decision](../decisions/cli-platform.md#when-to-resume).

## Reproduce the rename check

Use an arm64 macOS host with Node and Docker. The first command runs locally in a temporary directory. The second runs the same probe in the Linux container with networking disabled. The image tag floats, so record the actual Node version on each run. These commands reproduce the two file reads. The export, directory listing and symlink checks above were separate observations.

```sh
probe='
const fs = require("node:fs");
const { O_RDONLY, O_DIRECTORY, O_NOFOLLOW } = fs.constants;
console.log(process.platform, process.arch, process.version);
fs.mkdirSync("a");
fs.writeFileSync("a/r.xml", "original");
const fd = fs.openSync("a", O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
fs.renameSync("a", "moved");
fs.mkdirSync("a");
fs.writeFileSync("a/r.xml", "replacement");
for (const base of ["/dev/fd/", "/proc/self/fd/"]) {
  try {
    const file = fs.openSync(base + fd + "/r.xml", O_RDONLY | O_NOFOLLOW);
    console.log(base, fs.readFileSync(file, "utf8"));
    fs.closeSync(file);
  } catch (error) {
    console.log(base, error.code);
  }
}
fs.closeSync(fd);
'
(cd "$(mktemp -d)" && node -e "$probe")
docker run --rm --network none node:24-slim node -e "$probe"
```
