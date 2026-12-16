# Potential CLI work

See the [decision record](../decisions/cli-platform.md) for priorities. These are independent options, without a delivery sequence or release commitment.

| Direction | Question to resolve before adoption |
| --- | --- |
| P3 · Configuration | Can YAML and JSON produce the same validated plan and explain local discovery in strict mode? |
| P4 · Java and Allure | Can local and CI callers reproduce the same command outcome, test counts and artifact identity without moving publication rights? |
| P5 · Distribution | Can a clean project restore reviewed packages and run offline without adding a root Node manifest? |
| P6 · Ownership | Does the separately commissioned comparison demonstrate safe automation of independent edits, conflicts and rollback? See the [fleet playbook](cli-fleet-migration.md) |
| P7 · Additional operations | Which operation has a real second consumer and a measurable delivery benefit? Keep release and fleet on Python pending separate evidence |
| P8 · Retirement | Does every remaining consumer have a clear owner, a tested rollback and a supported update path? |

Supporting research covers [plugin lifecycles](../research/cli-plugins.md) and [tooling](../research/cli-toolchain.md).
