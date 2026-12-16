# Potential CLI work

**P3–P8 are paused, except the P5 canary.** See the [decision and conditions for resuming](../decisions/cli-platform.md#when-to-resume). Continue moving YAML logic into the Python CLI.

| Direction                  | Question to resolve before adoption                                                                                                                                                                 |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| P3 · Configuration         | Can YAML and JSON produce the same validated plan and explain local discovery in strict mode?                                                                                                       |
| P4 · Java and Allure       | Can local and CI callers reproduce the same command outcome, test counts and artifact identity without moving publication rights?                                                                   |
| P5 · Distribution          | The [delivery experiment](https://github.com/quokkify/ci-kit/pull/685) favors a single ESM file, which no longer needs Python. Canary: does it match the JUnit Action in one consumer's shadow run? |
| P6 · Ownership             | Does the separately commissioned comparison demonstrate safe automation of independent edits, conflicts and rollback? See the [fleet playbook](cli-fleet-migration.md)                              |
| P7 · Additional operations | Which operation has a real second consumer and a measurable delivery benefit? Keep release and fleet on Python pending separate evidence                                                            |
| P8 · Retirement            | Does every remaining consumer have a clear owner, a tested rollback and a supported update path?                                                                                                    |

Supporting research covers [plugin lifecycles](../research/cli-plugins.md) and [tooling](../research/cli-toolchain.md).
