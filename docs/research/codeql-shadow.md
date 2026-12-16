# CodeQL language selection experiment

**Verdict: keep language selection in Python.** The TypeScript implementation simplified neither delivery nor reuse. The reusable part is the versioned data contract. Keep the shadow comparison as optional experimental evidence. Do not route a production matrix through it.

## Evidence at the original comparison revision

[PR 681 at f740c7a](https://github.com/quokkify/ci-kit/commit/f740c7aae883a29ac257e5a590ca6e38ee3822e7) passed 20 checks. [The third shard](https://github.com/quokkify/ci-kit/actions/runs/49816419601/job/153486853662) ran five tests in 1.121 seconds, including the two export tests. That time covers the whole suite. It cannot isolate either implementation's speed or authoring cost.

| Question | Python | TypeScript |
| --- | --- | --- |
| Source and dependencies | 45 lines including the shared language mapping, standard library only | 63 lines including stdin and JSON decoding, built-in Node modules only |
| CI | Existing Python interpreter and installed planner | The [unit shards](../../.github/workflows/validate-toolkit.yml#L142-L153) already provision Node 24.23.0. No extra setup step there. Replaying this script adds a Node requirement to the individual suite |
| Consumer delivery | Existing automatic planning already installs Python and the toolkit. The workflow retains its inline decision | The shadow script is absent from the installed Python package. Adoption would require shipping the reader, providing a compatible runtime and wiring JSON transport. Python planning and Git inspection would remain |
| Reuse | Import a pure selector and call it in process | This version exposes a stdin program. No existing consumer imports it. It repeats module mapping, validation and decision rules |
| Tests | Same fixture inputs and assertions, direct function calls | Also exercises subprocess setup, stdin encoding, stdout parsing, status codes and a second implementation of invalid-input handling |

The original suite used six valid selections, one missing-base rejection and eight invalid-input subcases. That is 15 Node invocations alongside Python calls. No engineer-hours were recorded. Line counts include different responsibilities. Neither metric alone decides the outcome.

The [override path](../../.github/workflows/codeql-analysis.yml#L21-L78) currently skips checkout and toolkit installation. Loading new code there would add work. On automatic selection the [workflow](../../.github/workflows/codeql-analysis.yml#L168-L268) independently inspects the Git index. Both candidates consume labelled absence evidence. Equality on fixtures does not replace that inspection or establish independent trust in the input.

## Revisit condition

Reopen the language decision only if a real second consumer can eliminate a delivery step or share an implementation through a supported runtime. Snapshot export has independent value for inspection and replay even if this evidence branch is never merged.

## Replay

[Python](../../tests/codeql_reference.py) and [TypeScript](../../scripts/codeql-shadow.mts) consume the same selection request. The latter reads one JSON object on stdin with Node 24, emits one array on stdout and exits 2 without a decision on invalid selection input. Both validate the projection they consume. For independence from the export change, the suite builds the v1 input from existing planner outputs and module discovery. It never requires the new CLI flag.

| Input | Meaning |
| --- | --- |
| override | Explicit language list. A nonempty override bypasses both plans, preserving order |
| head | Snapshot of the proposed tree, required without override |
| base_required | Boolean supplied by the caller, true for pull requests |
| base | Snapshot of the trusted base, required when base_required is true without override |
| absent | Language names for which the caller has confirmed source removal in the proposed tree |

Without override, take the head languages first. Append base-only languages in base order unless absence has been confirmed. An empty absence list conservatively keeps all base-only languages. Absence can never remove a head language. Never derive the base requirement or absence from a PR-controlled declaration.

[The comparison suite](../../tests/test_codeql_shadow.py) supplies labelled source evidence for controlled Git fixtures. The existing workflow step independently inspects their actual index, including extensionless scripts. The experiment isolates the decision function. It neither replaces Git inspection nor installs a second live scanner. CI already discovers this suite and provides Node 24 in its Python test shards. Compare error status, language order, invalid declarations, module deletion with and without sources, override, missing base and unsupported versions. Any mismatch blocks adoption. Equal results alone do not justify switching languages.
