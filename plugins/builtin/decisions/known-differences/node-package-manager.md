# Known differences of `node-package-manager`

The Python command is deleted, so no comparison checks this list any more. It records how the TypeScript
command differs from the Python command it was ported from.

The workflow reads the project with Node.js `require()` and then hands it to
Corepack 0.37.0, which uses the `semver` library. The TypeScript command lets
Node.js resolve the manifest, parses it with `JSON.parse` and compares versions
with `semver`, where the Python command emulates both. It never loads a file of
the project as a module. In each case below,
except in the section on the path of a repository, the TypeScript result is the
one the workflow's tools give, checked with Corepack 0.37.0 on Node.js 22.

## A packageManager object or array beside devEngines

`{"packageManager":{},"devEngines":{"packageManager":{"name":"yarn","version":"1.22.19"}}}`
with a classic Yarn lockfile. An empty object or array is false in Python, so
Python ignores the field and answers. TypeScript fails, as Corepack does:
`"packageManager" field is set to {} which does not match the
"devEngines.packageManager" field set to "yarn"`.

## Numbers in devEngines.packageManager

A message quotes a value as `JSON.stringify` writes it. For `"version": 9.0`
Python writes `9.0`; Corepack and TypeScript write `9`. In a quoted object
`JSON.stringify` also puts integer-like keys first: `{"b":1,"1":2}` becomes
`{"1":2,"b":1}`.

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

## Broken JSON

For a manifest that starts and ends like an object but is not JSON, such as one
with a nested trailing comma, text before the last brace or `-Infinity`, Node.js
writes `SyntaxError: <path>: ...` with the reason from `JSON.parse`. Python
writes `Invalid package config <path>.` or its own version of the excerpt. Both
exit with 1.

## Fields that Node.js validates

Unless the project uses classic Yarn, its own `package.json` must load with
`require()`. Node.js refuses a `name` or `type` that is not a string with
`Invalid package config`. It also refuses an empty `name` together with
`exports`: `Package subpath ... is not defined by "exports"`. Python does not
check any of these and answers, where the workflow fails.

## A very long number

An integer of more than 4300 digits is over the limit of Python's JSON reader,
so Python calls the manifest invalid. Node.js reads it.

Python also calls a manifest invalid when it is nested too deeply, for example
200,000 levels, and TypeScript reads it. No fixture covers this: the limit
depends on the machine and the Python version. A `devEngines` value that a
message quotes, nested about that deep, ends as `Command execution failed` on
Node.js 22 and 24.

## The path of a repository that cannot be resolved as written

When `--repo`, or the target of a link on the way, goes through a missing
directory and then `..`, or through a file, Python follows the links that come
after and TypeScript leaves them in the path. Messages then name different
paths for the same files. The one exception to "only the path differs": if such
a link lies directly in `node_modules`, TypeScript skips its manifest in the
search for the package manager and can answer with another version.

For a loop of links, Python 3.12 stops with a traceback, later versions and
TypeScript report a manifest they cannot find, and the paths can differ. No
fixture covers this: the result of Python depends on its version.

On a case-insensitive file system TypeScript writes the letter case stored on
disk and Python the case typed. No fixture covers this either.

## An unreadable package.json

The message is the one of Node.js, `Cannot read package config ...:
permission denied.`, where Python writes `Invalid package config ...`. Both
exit with 1. No fixture covers this: the root user can read every file.
