# Known differences of `pr-contract`

The Python command is deleted, so no comparison checks this list any more. It records how the TypeScript
command differs from the Python command it was ported from.

## NaN and Infinity

GitHub writes no such event. Python's `json` reads `NaN`, `Infinity` and
`-Infinity`. `JSON.parse` refuses them, so TypeScript exits with 2.

## Very long integers

GitHub writes no such event. Python refuses an integer of more than 4300
digits and exits with 2. TypeScript reads it.

## Very deep nesting

GitHub writes no such event. Python raises `RecursionError` for deeply nested
arrays or objects and exits with 2. `JSON.parse` reads them. No fixture shows
this: the depth at which Python gives up depends on its version and stack size,
so no depth fails on every machine.

## A trailing slash on the event path

Python's `pathlib` drops a trailing `/` or `/.` and reads the file. Node.js
keeps it, cannot open the file and exits with 2.

## A surrogate pair split by a comment

Two escapes such as `\ud83d` and `\ude80` with an HTML comment between them
stay two characters in Python once the comment is removed. JavaScript joins
them into one, so a release note of such pairs can miss the "Long release
note" warning. GitHub writes no such body.

## Unicode versions

The text rules ask Python and Node.js which characters are letters, numbers or
printable. A character that only the newer of the two Unicode versions knows
can change the technical-title warning, or a title quoted in a message of
`check`. Python 3.15 and Node.js 24, which the comparison uses, both have
Unicode 17 and agree on every character.
