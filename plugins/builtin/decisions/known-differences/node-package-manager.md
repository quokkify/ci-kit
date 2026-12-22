# Known differences of `node-package-manager`

The workflow reads the project with Node.js `require()` and then hands it to
Corepack 0.37.0, which uses the `semver` library. The TypeScript command calls
both libraries, where the Python command emulates them. In each case below the
TypeScript result is the one the workflow's tools give, checked with Corepack
0.37.0 on Node.js 22.

## A packageManager object or array beside devEngines

`{"packageManager":{},"devEngines":{"packageManager":{"name":"yarn","version":"1.22.19"}}}`
with a classic Yarn lockfile. An empty object or array is false in Python, so
Python ignores the field and answers. TypeScript fails, as Corepack does:
`"packageManager" field is set to {} which does not match the
"devEngines.packageManager" field set to "yarn"`.

## Numbers in devEngines.packageManager

A message quotes a number as `JSON.stringify` writes it. For `"version": 9.0`
Python writes `9.0`; Corepack and TypeScript write `9`.

## Build text inside a range

`"version": "^9 +b"` is a valid range to `semver`, and Corepack goes on to
download the package manager. Python says it is not a valid semver range.

## Whitespace around a version

`semver` trims what JavaScript calls whitespace, Python what Python calls
whitespace. `pnpm@9.1.2` followed by U+FEFF is accepted by Corepack and
TypeScript and refused by Python. Followed by U+0085 or U+001C it is the other
way round.

## A lone surrogate in a message

For `"packageManager": "pnpm@\ud800"` Python writes the escape `\ud800` in the
message. Corepack and TypeScript write U+FFFD.

## Fields that Node.js validates

Unless the project uses classic Yarn, its own `package.json` must load with
`require()`. Node.js refuses a `name` or `type` that is not a string with
`Invalid package config`. Python does not check them and answers.

## A very long number

An integer of more than 4300 digits is over the limit of Python's JSON reader,
so Python calls the manifest invalid. Node.js reads it.

## A package.json link to a file that is not .json

`require()` follows the link and picks the loader by the name of the target, so
a JSON object in `manifest.txt` is a `SyntaxError`. Python reads the link as
JSON and answers.

## An unreadable package.json

The message is the one of Node.js, `Cannot read package config ...:
permission denied.`, where Python writes `Invalid package config ...`. Both
exit with 1. No fixture covers this: the root user can read every file.
