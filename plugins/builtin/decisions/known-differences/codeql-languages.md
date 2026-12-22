# Known differences of `codeql-languages`

The differences of all commands are in [common.md](common.md).

## Index entry without its object

The index names a blob for an extension-less file that the object database does
not have. Python reads `<oid> missing` as a size, stops with an `IndexError`
traceback and exits with 1. TypeScript reports the usual failure and exits
with 2.

## Arguments that are not UTF-8

Node replaces each byte of an argument that is not UTF-8 with U+FFFD before the
command reads it. An `--override` string with such a byte is printed back by
both: Python writes `\udcXX`, TypeScript `\ufffd`. A `--repo` path with such a
byte, which Linux allows, works in Python. TypeScript does not find the
directory and exits with 2 and the usual failure.

## Deeply nested override

For an `--override` of many thousands of `[`, Python stops with a
`RecursionError` traceback and exits with 1. TypeScript reports the usual
failure and exits with 2.
