# Known differences of `codeql-languages`

The differences of all commands are in [common.md](common.md).

## Index entry without its object

The index names a blob for an extension-less file that the object database does
not have. Python reads `<oid> missing` as a size, stops with an `IndexError`
traceback and exits with 1. TypeScript reports the usual failure and exits with
2.

## Module directory that cannot be read

The checkout or its `.ci/modules` cannot be read, for example without
permission or through a link that leads to itself. Python finds no modules
there and gives a decision without their languages. TypeScript reports the usual
failure and exits with 2. A directory that does not exist, or a file in its
place, holds no modules in both.

## Object that a partial clone lacks

In a partial clone git downloads a missing object when a command reads it.
Python lets it. TypeScript runs git with `GIT_NO_LAZY_FETCH=1`, so it downloads
nothing, reports the usual failure and exits with 2.

## Arguments that are not UTF-8

Node replaces each byte of an argument or environment variable that is not
UTF-8 with U+FFFD before the command reads it. An `--override` string with such
a byte is printed back by both: Python writes `\udcXX`, TypeScript `\ufffd`. A
`--repo` path with such a byte, which Linux allows, works in Python. TypeScript
does not find the directory and exits with 2 and the usual failure.

Git would receive a `GIT_*` variable in the changed form, and takes a
`GIT_INDEX_FILE` that names no file for an empty index. So when the command is
about to run git and a `GIT_*` value contains U+FFFD, it exits with 2 and the
usual failure. Python passes the bytes on and gives a decision. A value that
really contains U+FFFD is refused too.

## Deeply nested override

For an `--override` of many thousands of `[`, Python stops with a
`RecursionError` traceback and exits with 1. TypeScript reports the usual
failure and exits with 2. Whether Python raises it depends on its version and
the platform: where it does not, both report the usual failure. There is
therefore no case for this difference.
