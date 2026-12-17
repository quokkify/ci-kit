# U+FFFD inside an attribute name is accepted by the Node collector

Differential fuzz case, seed 20261216, family `malformed-*` (3 of 63
mismatches on both platforms; sample generated cases `malformed-1786`,
`malformed-7206`, `malformed-8896`).

## Input

`junit.xml` — `<testcase>` whose attribute name contains U+FFFD
(UTF-8 `ef bf bd`), e.g. `t\ufffdme="2"`. U+FFFD is a valid name-start
character in the XML 1.0 fifth edition (`NameStartChar` includes
`[#xFDF0-#xFFFD]`), but Expat's older name tables reject it.

## Expected (Python reference)

Exit 2, no output written:

```
junit-step-summary: test-results/junit.xml: invalid XML: not well-formed (invalid token): line 1, column 28
```

(column varies with position; the category `invalid XML` and the source path are
the parity-relevant parts)

## Actual (Node candidate)

Exit 0. Saxes 6.0.0 accepts U+FFFD in element and attribute names (verified
directly: `p.write(...)` fires no `error` event) and the report is published:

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

## Classification

**(c) Covered by `known-differences.md`.** Lines 16–17:

> Saxes uses the XML 1.0 fifth-edition name ranges. Expat's older name tables
> can reject names accepted by Saxes, including some supplementary characters.

This is exactly the direction the fuzzing found: XML 1.0 fifth edition defines
`NameStartChar` to include `[#xFDF0-#xFFFD]`, so U+FFFD is a valid name-start
character there and Saxes accepts it, while Expat's older name tables reject
the document. Minimal repro verified on macOS and Linux (node:24 Docker,
`--network none`). If the owner decides to make this difference strict, this
fixture becomes a regression test.
