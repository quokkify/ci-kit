# Known differences of `pr-contract`

## NaN and Infinity

GitHub writes no such event. Python's `json` reads `NaN`, `Infinity` and
`-Infinity`. `JSON.parse` refuses them, so TypeScript exits with 2.

## Very long integers

GitHub writes no such event. Python refuses an integer of more than 4300
digits and exits with 2. TypeScript reads it.

## Very deep nesting

GitHub writes no such event. Python raises `RecursionError` for deeply nested
arrays or objects and exits with 2. `JSON.parse` reads them. The depth at
which Python gives up depends on its version and stack: thousands of levels in
3.12, far more in 3.15.

## A trailing slash on the event path

Python's `pathlib` drops it and reads the file. Node.js keeps it, cannot open
the file and exits with 2.

## Unicode versions

The text rules ask Python and Node.js which characters are letters, numbers or
printable. A character that only the newer of the two Unicode versions knows
can change the technical-title warning, or a title quoted in a message of
`check`. Python 3.15 and Node.js 24, which the comparison uses, both have
Unicode 17 and agree on every character.
