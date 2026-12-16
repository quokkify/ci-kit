# U+FFFD inside an attribute name is accepted by the Node collector

Differential fuzz case, seed 20261216, family `malformed-*` (3 of 63
mismatches on both platforms; sample generated cases `malformed-1786`,
`malformed-7206`, `malformed-8896`).

## Input

`junit.xml` — `<testcase>` whose attribute name contains U+FFFD
(UTF-8 `ef bf bd`), e.g. `t\ufffdme="2"`. U+FFFD is not a valid XML 1.0
name character.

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

**(a) Node collector defect** — an accept/reject divergence. Saxes accepts
U+FFFD as a name character even though it is outside the XML 1.0 fifth-edition
name ranges; the collector does not re-validate name characters. The existing
`known-differences.md` entry about name ranges concerns *supplementary
characters Expat rejects*, the opposite direction; this is not covered.
Minimal repro verified on macOS and Linux (node:24 Docker, `--network none`).
