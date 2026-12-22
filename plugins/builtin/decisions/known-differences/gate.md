# Known differences of `gate`

`gate` has no `--format` option. Apart from that, the usage cases of
[`common.md`](common.md) apply. Every case below keeps the decision of the job
results, except where it says otherwise. The workflow produces none of them: the
results come from `toJSON(needs)`, the other values from `plan` and the jobs
file from the GitHub API.

## The reason for invalid JSON

The text after `is not valid JSON:` is the reason of `JSON.parse`, on one line.
Python gives its own reason. Both exit with 1.

## A jobs file of another shape

TypeScript reads a jobs file only when it is a list of objects, or an object
with such a list under `jobs`, and in every job `name` is a string, `steps` is
absent, null or a list of objects, and in every step `name` is a string and
`number` is absent or a number. Otherwise every category is `unknown`. Python
reads some of these files and stops with a traceback on others. The results,
and with them the exit code of a failed gate, stay the same.

## NaN and Infinity

Python's `json` reads `NaN`, `Infinity` and `-Infinity`. `JSON.parse` refuses
them: in an argument TypeScript exits with 1, and a jobs file makes every
category `unknown`.

## Very long integers

Python refuses an integer of more than 4300 digits. In an argument it exits with
1, and it ignores such a jobs file. TypeScript reads the integer, so it decides
by the job results: with all jobs successful it exits with 0 where Python exits
with 1.

## Very deep nesting

Python raises `RecursionError` for deeply nested arrays or objects and stops
with a traceback. `JSON.parse` reads them, so TypeScript decides by the job
results. No fixture shows this: the depth at which Python gives up depends on its
version and stack size.

## Large step numbers

JavaScript cannot tell apart two step numbers above 2^53 that Python can, so the
two can name different failed steps. Both exit with 1.

## A trailing slash on the jobs file path

Python's `pathlib` drops a trailing `/` or `/.` and reads the file. Node.js
keeps it and cannot open the file, so every category is `unknown`.

## Reason a summary cannot be written

The text after `cannot write --summary <path>:` is the reason of Node.js. Both
print the table, print no findings and exit with 1.

## Lone surrogates

A JSON escape such as `\ud800` can put half of a surrogate pair into the table.
Python stops with a traceback, or writes the raw byte for some of them in a C
locale. TypeScript prints only `ci-kit gate: the output is not valid Unicode`,
writes no summary and exits with 1.

## Arguments that are not valid UTF-8

Node.js replaces each invalid byte of an argument with U+FFFD while Python keeps
it, so two different names can become one and TypeScript can pass where Python
fails. GitHub never sends such bytes: `toJSON` and `plan` write valid UTF-8, and
a job ID is ASCII.

## Job names that are integers

Rows of jobs that are not enabled follow `Object.keys`, which puts an integer
name such as `10` before the others, while Python keeps the order of `--needs`;
a GitHub job ID starts with a letter or `_`, so only made-up input has one.

## Unicode versions

A step name in a finding is quoted as Python quotes it, which asks which
characters are printable. A character that only the newer Unicode version of
Python and Node.js knows can be escaped by one and not by the other. Python 3.15
and Node.js 24, which the comparison uses, both have Unicode 17.
