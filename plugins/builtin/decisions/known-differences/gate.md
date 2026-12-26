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
In a C, POSIX or C.UTF-8 locale Python writes U+DC80 to U+DCFF to stdout as raw
bytes, so without `--summary` a passing gate exits with 0. With `--summary`, and
for every other lone surrogate, it stops with a traceback. TypeScript prints
only `ci-kit gate: the output is not valid Unicode`, writes no summary and exits
with 1.

## Arguments that are not valid UTF-8

Node.js replaces each invalid byte of an argument with U+FFFD while Python keeps
it, so two different names can become one. A missing job can then count as
successful, and a failed job can disappear: with `--enabled '[]'` and a failed job
followed by a successful one whose name differs only in such a byte, Python exits
with 1 and TypeScript with 0. The workflow cannot do this. `validate.yml` fixes the job
names in `needs` to six ASCII words, so a damaged name in `--enabled` matches
none of them and counts as `skipped`, and a damaged result never equals
`success`.

## An option that takes the next one as its value

In `--ref --needs=<json>` or `--summary --needs=<json>` argparse refuses the
option without a value and exits with 2. TypeScript takes `--needs=<json>` as
that value, so an earlier `--needs` decides and the exit code can be 0.
`validate.yml` passes every value in quotes, so each option has its own.

## Output that cannot be written

When stdout is closed by its reader or is full, Python exits with 120, or with 1
for a large table, and TypeScript exits with 1. A passing gate outside GitHub
Actions whose stderr is full, or on macOS has no reader, exits with 0 in Python
and with 1 in TypeScript. A table of about 1 MB into a non-blocking pipe makes
Python exit with 120 and cut the output, while TypeScript writes all of it and
exits by the job results. No fixture shows these: the comparison reads stdout and stderr through blocking pipes until they
close, so it cannot make them fail.

## Job names that are integers

Rows of jobs that are not enabled follow `Object.keys`, which puts an integer
name such as `10` before the others, while Python keeps the order of `--needs`;
a GitHub job ID starts with a letter or `_`, so only made-up input has one.

## Unicode versions

A step name in a finding is quoted as Python quotes it, which asks which
characters are printable. A character that only the newer Unicode version of
Python and Node.js knows can be escaped by one and not by the other. Python 3.15
and Node.js 24, which the comparison uses, both have Unicode 17.

## The step of `validate.yml`

The step `Evaluate gate` runs the same rules as a script that is generated into
the workflow. It takes no arguments, so the cases above about options, argument
bytes and the path of the jobs file cannot occur there.
[`tests/test_gate_step.py`](../../../../tests/test_gate_step.py) runs it. It
differs from the step that called the Python command only here:

- A job in `NEEDS` without a result as text exits with 1 and the error
  `no result for: <jobs>`. The command reads it as `skipped`, which passes for a
  job that is not enabled. GitHub gives every job a result.
- An empty `ENABLED` with no row, because `plan` succeeded and every other job
  passed or was skipped, exits with 1 and the error
  `plan succeeded but named no modules`: the output `modules` of `plan` got
  lost. The command passes with an empty table. `[]` passes in both.
- In the table in the log, a carriage return is a space and `##[` is `## [`, so
  a step name or a template commit cannot start a workflow command. The summary
  and the annotations are unchanged.
- An error is one line, `ci-kit gate: <reason of Node.js>`. A summary that
  cannot be written has no `cannot write --summary <path>:` before the reason,
  and an empty `GITHUB_STEP_SUMMARY` exits with 1.
