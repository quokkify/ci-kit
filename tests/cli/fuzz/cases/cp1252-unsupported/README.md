# cp1252 declared encoding is rejected by the Node collector

Differential fuzz case, seed 20261216, family `encoding-*` (60 of 63 mismatches
on both platforms; sample generated case `encoding-172`).

## Input

`junit.xml` — XML declaring `encoding="cp1252"` with body byte `0x92` (a
Windows-1252 smart quote), which is only decodable through that codec.

## Expected (Python reference, `actions/junit-step-summary/junit_step_summary.py`)

Exit 0. Expat accepts the `cp1252` declaration (any Python codec name Expat
knows is honored) and decodes the file:

```
files=1
tests=1
passed=1
failures=0
errors=0
skipped=0
duration=0
has-failures=false
```

## Actual (Node candidate)

Exit 2, no output written:

```
junit-step-summary: test-results/junit.xml: invalid XML: unsupported encoding
```

`plugins/builtin/junit/src/xml.ts` only allowlists UTF-8, UTF-16 family,
ISO-8859-1 aliases and US-ASCII aliases; everything else is rejected. Saxes
itself accepts these names — the rejection comes from the collector's
allowlist.

## Classification

**(c) Covered by `known-differences.md`.** Lines 19–21:

> The collector recognizes UTF-8, UTF-16, UTF-16LE, UTF-16BE, ISO-8859-1
> (also latin-1 and latin1) and US-ASCII (also ascii). The utf8 alias follows
> pyexpat's ASCII-only fallback. Other Python codec names such as cp437 are
> rejected explicitly, even when Python could decode them.

The rejection is intentional (`plugins/builtin/junit/src/xml.ts:140`): every
declared encoding outside the collector's allowlist is rejected, while the
Python reference honors any Expat-supported codec name. Minimal repro verified
on macOS and Linux (node:24 Docker, `--network none`). If the owner decides to
make this difference strict, this fixture becomes a regression test.
