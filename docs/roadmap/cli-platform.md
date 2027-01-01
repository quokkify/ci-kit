# Potential CLI work

**No longer paused since 22 December 2026.** The [migration rules](../decisions/cli-platform.md#how-the-migration-works) apply, and the [roadmap](../superpowers/plans/2026-12-16-cli-next-steps-roadmap.md#track-t--move-the-cli-to-typescript) sets the order.

| Direction                  | Question to resolve before adoption                                                                                                                                                                 |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| P3 · Configuration         | Can YAML and JSON produce the same validated plan and explain local discovery in strict mode?                                                                                                       |
| P4 · Java and Allure       | Can local and CI callers reproduce the same command outcome, test counts and artifact identity without moving publication rights?                                                                   |
| P5 · Distribution          | The [delivery experiment](https://github.com/quokkify/ci-kit/pull/685) favors a single ESM file, which no longer needs Python. Canary: does it match the JUnit Action in one consumer's shadow run? |
| P6 · Ownership             | Does the separately commissioned comparison demonstrate safe automation of independent edits, conflicts and rollback? See the [fleet playbook](cli-fleet-migration.md)                              |
| P7 · Additional operations | Does each ported command match its Python version? Release moves after `gate`. Fleet scripts that use Copier stay on Python                                                                                 |
| P8 · Retirement            | Does every remaining consumer have a clear owner, a tested rollback and a supported update path?                                                                                                    |

Supporting research covers [plugin lifecycles](../research/cli-plugins.md) and [tooling](../research/cli-toolchain.md).
