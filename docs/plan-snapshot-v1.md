# Plan snapshot v1

Export one observation of a repository without changing the existing plan outputs or the CodeQL workflow. See the [CLI decision record](https://github.com/quokkify/ci-kit/blob/feat/cli-junit-pilot/docs/decisions/cli-platform.md) in draft PR #680.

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
