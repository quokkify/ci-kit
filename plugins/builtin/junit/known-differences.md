# Known differences

The pilot compares the Node collector with the Python Action using
[the differential suite](../../../tests/cli/compare_junit.py). Exit codes,
numeric outputs, output bytes, Markdown and warnings must agree, apart from
the existing routing of the missing-file warning to CLI stderr. Rejections
must produce no reports. The comparison keeps the source path and error
category for malformed XML and checks other diagnostics byte for byte.

## XML

- Saxes and Expat can describe malformed markup differently. Saxes may report
  the end of a token where Expat points to its start. A byte-order mark can
  shift the column. A decoding failure reports an invalid byte sequence
  without an exact byte position.
- Saxes uses the XML 1.0 fifth-edition name ranges. Expat's older name tables
  can reject names accepted by Saxes, including some supplementary characters.
- The collector recognizes UTF-8, UTF-16, UTF-16LE, UTF-16BE, ISO-8859-1
  (also latin-1 and latin1) and US-ASCII (also ascii). The utf8 alias follows
  pyexpat's ASCII-only fallback. Other Python codec names such as cp437 are
  rejected explicitly, even when Python could decode them.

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
