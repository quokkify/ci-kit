# Plan v1 and the CodeQL comparison

This experiment adds a file output to the existing Python CLI. It can be reviewed and reverted independently of the JUnit draft. Existing workflows still call the original planner and [CodeQL selection step](../.github/workflows/codeql-analysis.yml#L168). No workflow uses the TypeScript result to choose jobs.

## Export

```sh
ci-kit plan --repo . --no-drift --snapshot plan.json
```

Choose a new private path outside the checkout for automation. The example uses a local file for inspection. Keep it out of logs and version control. The file includes caller-provided matrix values such as build commands. They are data and must never be executed by a reader. The planner refuses to overwrite a file or share the output path with `--github-output`.

The [schema](../tools/ci_kit/schemas/plan.v1.json) describes a single repository observation. The producer emits deterministic JSON. A successful plan returns 0. Findings return 1 and still produce a snapshot. Failure to create the requested snapshot returns 2. Consume only a newly created file after exit 0 or exit 1 with finding codes. A nonzero process failure alone is insufficient evidence of findings.

| Field | Meaning |
| --- | --- |
| schema_version | Integer 1 |
| modules | Loaded declarations |
| discovered_modules | Union of answer and declaration names, including invalid or unpaired entries |
| matrices | Existing Java, Python, Node and Docker component arrays, including empty arrays |
| codes | Unique diagnostic codes in first-seen order |
| codeql | Actions followed by the languages of discovered Python, Node and Java modules, in that order |

The snapshot carries no authorization decisions, release policy, job results or trusted base identity. Those belong to separate inputs. No command, package install or checkout is needed to read the exported data.

## Replay

[Python](../tools/ci_kit/codeql.py) and [TypeScript](../scripts/codeql-shadow.mts) consume the same selection request. The latter reads one JSON object on stdin with Node 24, emits one array on stdout and exits 2 without a decision on invalid selection input. Both validate the projection they consume. The producer contract is checked separately against the full JSON Schema.

| Input | Meaning |
| --- | --- |
| override | Explicit language list. A nonempty override bypasses both plans, preserving order |
| head | Snapshot of the proposed tree, required without override |
| base_required | Boolean supplied by the caller, true for pull requests |
| base | Snapshot of the trusted base, required when base_required is true without override |
| absent | Language names for which the caller has confirmed source removal in the proposed tree |

Without override, take the head languages first. Append base-only languages in base order unless absence has been confirmed. An empty absence list conservatively keeps all base-only languages. Absence can never remove a head language. Never derive the base requirement or absence from a PR-controlled declaration.

[The comparison suite](../tests/test_plan_snapshot.py) supplies labelled source evidence for controlled Git fixtures. The existing workflow step independently inspects their actual index, including extensionless scripts. The experiment isolates the decision function. It neither replaces Git inspection nor installs a second live scanner. CI already discovers this suite and provides Node 24 in its Python test shards. Compare old output bytes, error status, codes, language order, invalid declarations, module deletion with and without sources, override, missing base and unsupported versions. Any mismatch blocks adoption. Equal results alone do not justify switching languages.

## Scope after review

Keep PR #680 in draft. Its first gate still needs an external JUnit reporter against a frozen contract. Independent filesystem guarantees apply to replacing the existing Action. They do not block this data-only experiment.

Use schema-validated YAML or JSON for future configuration. Exclude executable TypeScript configuration. Defer scripts, parallel groups and lifecycle hooks until two concrete cases justify them. Before P6 compare projen with Copier on clean upgrades, non-overlapping edits, conflicting changes, scaffold deletion and rollback. Preserve automatic merging where required. The existing release, fleet, Copier and permission boundaries stay unchanged.
