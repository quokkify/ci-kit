# Known differences of all commands

The Python commands are the reference. For the same input the TypeScript
commands write the same stdout and stderr bytes and exit with the same code,
apart from the cases below and those in `<command>.md`.
[The comparison](../../../../tests/cli/compare_commands.py) checks this for
every fixture. For a fixture that names one of these headings it checks that
stdout, stderr or the exit code still differ and that TypeScript did not crash,
and also the exit code and the files that the fixture names.

## Usage errors

Python prints the argparse usage and error lines. TypeScript prints
`Invalid arguments. See --help`. Both exit with 2. The `--help` text differs
too.

## Option abbreviations

argparse accepts any unambiguous prefix of a long option, such as `--rep` for
`--repo`. TypeScript accepts only the full name.

## Option values that start with a hyphen

argparse refuses `--repo -x` as a missing value. TypeScript reads `-x` as the
value and runs the command. `--repo=-x` means the same in both.

## The end-of-options marker

argparse refuses a trailing `--`, as in `--repo . --`, and exits
with 2. TypeScript ignores it and runs the command.

## The --format option

Every TypeScript decision command, which `gate` is not, has `--format` with the
single choice `json`. The Python `codeql-languages` command has no such option
and refuses it.
