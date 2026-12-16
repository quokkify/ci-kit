# Plugin boundaries for a TypeScript CI CLI

## Evidence

| Source | Observed behavior | Implication for ci-kit |
| --- | --- | --- |
| [Allure 3 plugin interface](https://github.com/allure-framework/allure3/blob/a5346221ff67abe161820cebc036ff8bc49b4a49/packages/plugin-api/src/plugin.ts#L193-L244) and [store](https://github.com/allure-framework/allure3/blob/a5346221ff67abe161820cebc036ff8bc49b4a49/packages/plugin-api/src/store.ts) | Plugins can subscribe to batches of result IDs and query results with retries. All plugins finish preparation before final output so a fatal preparation error can appear in reports. | Keep progress events separate from authoritative results. Finish policy checks before rendering. |
| [ESLint flat config migration](https://eslint.org/docs/latest/extend/plugin-migration-flat-config#adding-plugin-meta-information) | An imported plugin object loses its implicit package identity. ESLint recommends explicit name and version metadata. | Record plugin identity separately from a user-selected alias. |
| [Vite plugin API](https://vite.dev/guide/api-plugin#universal-hooks) | Dev mode omits most output hooks. Shutdown triggers buildEnd and closeBundle. | Give cleanup its own guaranteed path even when a command produces no output. |
| [Vitest reporter API](https://vitest.dev/advanced/api/reporters#ontestrunstart) | An empty discovery still triggers start and end. The end hook receives unhandled errors separately from modules. | Represent an empty plan and a discovery failure distinctly. A count of failed tasks cannot determine the verdict alone. |

The existing [gate](../../tools/ci_kit/gate.py) already distinguishes skipped and cancelled jobs and records the failing step and diagnostic code. [Annotation escaping](../../tools/ci_kit/annotations.py) depends on the output destination. The [Allure action](../../actions/allure-report/action.yml) delegates to a pinned publisher that takes a token. These are three separate responsibilities.

## Proposed contract

1. **Register and validate.** Start with an explicit registry of trusted, bundled plugins. Each declares an ID, package version, compatible API major and named capabilities. Resolve each requested capability to one provider. Reject duplicate IDs, missing or ambiguous providers and incompatible versions before starting work. TypeScript interfaces alone cannot constrain runtime access to credentials.
2. **Plan and execute.** The host creates one store per invocation. The host assigns stable step IDs and validates the ordered sequence and explicit parallel groups before execution. The scheduler alone records transitions, keyed by run, task and attempt. Retain prior attempts and raw conclusions. Expose read-only queries for the latest result and full history. Emit sequenced progress events after recording each transition.
3. **Finalize once.** Await active tasks and policy hooks before sealing the snapshot. Include run-level errors, skipped work and cancellation. Apply explicit policy to an empty plan. On cancellation stop scheduling and bound the wait for running tasks. Run cleanup in reverse initialization order through a finally block, including after partial startup. A forced process kill can still prevent cleanup.
4. **Report and publish.** Render JSON, terminal summaries and escaped GitHub annotations from the same sealed snapshot. Reserve stdout for the selected machine format and send progress to stderr. Isolate reporter failures so remaining reporters run. The host tracks required output failures separately and returns nonzero while preserving the original task verdict. Keep credentialed publication an explicit workflow step.

**Review cases.** A retry that passes should show both attempts and one final task result. A policy error after the last task should appear in every summary. A broken terminal reporter should leave JSON intact. A cancelled run should release initialized resources even if no task started.
