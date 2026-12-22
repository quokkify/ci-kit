# Known differences of all commands

The Python commands are the reference. For the same input the TypeScript
commands write the same stdout and stderr bytes and exit with the same code,
apart from the cases below and those in `<command>.md`.
[The comparison](../../../../tests/cli/compare_commands.py) checks this.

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

## The --format option

Every TypeScript command has `--format` with the single choice `json`. The
Python `codeql-languages` command has no such option and refuses it.
