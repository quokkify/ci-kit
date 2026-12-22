# Known differences

The pilot compares the Node collector with the Python Action using [the
differential suite](../../../tests/cli/compare_junit.py). Exit codes,
numeric outputs, output bytes, Markdown and warnings must agree, apart from
the existing routing of the missing-file warning to CLI stderr. Rejections
must produce no reports. On success the Action also prints a one-line total
(`Aggregated 1 JUnit file(s): tests=...`) to the job log. The CLI with
`--format github` prints nothing. The comparison keeps the source path and
error category for malformed XML and checks other diagnostics byte for byte.

## XML

The compatibility target is the runner's default `python3` used by the
Action on `ubuntu-latest`. The current tables were generated with CPython
3.14.4 and Expat 2.6.3. The Ubuntu runner produced identical data with
Expat 2.7.4. Codec aliases, byte mappings and exception types can change
even between Python patch releases. Run the comparisons with CPython
3.14.4. Ubuntu uses the runner interpreter for both drift detection and
comparison. Only the macOS job uses `setup-python` to match that version.

- Saxes and Expat can describe malformed markup differently. Saxes may report
  the end of a token where Expat points to its start. A byte-order mark can
  shift the column. A decoding failure reports an invalid byte sequence
  without an exact byte position.

## Filesystem

Node accepts only strings for process.chdir. On Linux, entering a directory
whose name is invalid UTF-8 requires /proc/self/fd. The collector opens the
raw name, enters the pinned directory through its descriptor and verifies
device and inode. If this path is unavailable, collection fails closed.

A deleted or inaccessible starting directory can leave the process without
a usable return path. In that case the collector returns to / after the walk.
If a previously usable return path changes during collection, restoration
fails, the process falls back to / and no result is published.
If the starting directory contains invalid UTF-8 bytes, `process.cwd()` can lose them and the collector falls back to `/` after the walk.
