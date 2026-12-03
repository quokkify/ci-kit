# Gradle Dependency Cache Warm-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let one job per workflow run resolve every Gradle dependency and save one complete cache that the other jobs restore without saving, with a fallback key so that a changed build file downloads only the difference.

**Architecture:** `actions/setup-java-gradle` gains an opt-in `dependency-cache-mode` (`shared` default, `warm`, `restore`). In the new modes it stops delegating dependency caching to `actions/setup-java` and manages `~/.gradle/caches` and `~/.gradle/wrapper` itself with `actions/cache` / `actions/cache/restore`. A shipped Gradle init script provides the "resolve everything" task, exposed through a new output.

**Tech Stack:** GitHub composite actions (YAML, Bash), `actions/cache` v6.1.0, Gradle init script (Groovy DSL), Python `unittest` + PyYAML tests, Bash fixture validation.

**Spec:** `docs/superpowers/specs/2026-12-03-gradle-dependency-cache-warmup-design.md`

## Global Constraints

- Branch `feat/gradle-dependency-cache-warmup`. Never commit to `main`. No release tags. No push, PR, or GitHub write from the implementer: hand back with commits only.
- Defaults must keep today's behaviour byte-for-byte for the `actions/setup-java` step in `shared` mode: `dependency-cache-mode: shared`, `dependency-cache-save: default-branch`, `dependency-cache-generation: "1"`.
- Pins, exact: `actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0` and `actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0`. No other new third-party action. No new composite action.
- Key: `gradle-deps-v<generation>-<runner.os>-<runner.arch>-<hash>`; restore key: the same without `<hash>` (ends with `-`). `<hash>` = `hashFiles` over `**/gradle-wrapper.properties`, `**/*.gradle*`, `**/gradle.properties`, `**/*.versions.toml` under `working-directory`, built with `format('{0}/...', inputs.working-directory)` like `actions/setup-python/action.yml` does.
- Cache paths, one entry: `~/.gradle/caches` and `~/.gradle/wrapper`.
- Task name `ciKitResolveDependencies`; script file `actions/setup-java-gradle/resolve-dependencies.init.gradle`.
- Enumerated inputs are validated in the existing first step "Validate inputs", fail closed with exit 2, and print the offending value through the existing `command_text` escaping.
- A download failure fails the resolve task. A failure is skipped only when it matches a known non-download cause. The skip report names configurations and never repeats Gradle's error text.
- Conventional Commits; each commit passes `python scripts/validate.py --static`. Before hand-back: `python scripts/validate.py`, `bash scripts/validate_java_fixture.sh`, `actionlint .github/workflows/*.yml examples/*.yml` (if installed; say so if not), `git diff --check`.
- Repositories may become public: no machine paths, internal URLs, or tokens in committed files.
- No skipped, focused, or assertion-free tests; no TODO placeholders.

## Review Focus

1. `dependency-cache-mode: warm` on a pull request with the default save policy: restores with fallback, saves nothing (Task 1 test `test_warm_mode_saves_only_when_policy_allows`).
2. `cache-dependencies: "false"` combined with `warm` or `restore`: no cache step runs and `actions/setup-java` gets `cache: ''` (Task 1 test `test_cache_dependencies_false_disables_every_mode`).
3. A repository that answers "connection refused": the resolve task fails and the output still contains Gradle's own `Could not GET`/`Could not resolve` text so `gradle-retry` can classify it (Task 2 fixture stage "unreachable repository").
4. A project whose configuration has dependencies but no repositories (seen on the q4j root project: `checkstyle`, `spotbugs`): skipped, reported by name, task succeeds, and the report line does not trigger `gradle-retry`'s transient or not-found classification (Task 2 fixture stage "unresolvable configuration" and test `test_skip_report_is_not_a_retryable_failure`).
5. `working-directory` other than `.`: key hashes that directory's build files and `resolve-dependencies-command` carries its absolute `--project-dir` (Task 1 test `test_key_and_command_follow_working_directory`).

---

### Task 1: `dependency-cache-mode`, save policy, generation, outputs

**Files:**
- Modify: `actions/setup-java-gradle/action.yml`
- Modify: `tests/test_composite_actions.py`
- Modify: `tests/test_workflow_command_escaping.py` (add the two enumerated inputs to the hostile-value cases for `setup-java-gradle`)
- Modify, only if a check there enumerates inputs, outputs or allowed actions and fails: `scripts/validate.py`

**Interfaces:**
- Produces inputs: `dependency-cache-mode` (`shared`|`warm`|`restore`, default `shared`), `dependency-cache-save` (`default-branch`|`always`, default `default-branch`), `dependency-cache-generation` (default `"1"`; must match `^[0-9A-Za-z._-]{1,32}$`, else exit 2).
- Produces outputs: `dependency-cache-hit` (`true`/`false`; empty in `shared`), `resolve-dependencies-command` (set in every mode; consumed by Task 2 and the docs).
- Produces step ids/names used by tests: "Restore and save Gradle dependency cache" (`actions/cache`), "Restore Gradle dependency cache" (`actions/cache/restore`).

- [ ] **Step 1: Failing tests.** Add to `tests/test_composite_actions.py`, following the file's existing style (load `action.yml` with `yaml`, run the validation step's shell with env where the file already does so):
  - `test_dependency_cache_defaults_keep_shared_behaviour`: the three input defaults; the "Set up Java" step's `cache` expression evaluates to `'gradle'` only when `cache-dependencies == 'true'` and mode is `shared`; `cache-dependency-path` block unchanged.
  - `test_dependency_cache_mode_and_save_are_validated_first`: `maybe` for each enumerated input and `a b` for the generation exit with status 2 from the first step and name the input.
  - `test_warm_mode_saves_only_when_policy_allows`: the `actions/cache` step's `if` requires mode `warm`, `cache-dependencies == 'true'`, and (`dependency-cache-save == 'always'` or the ref is the default branch); the `actions/cache/restore` step's `if` covers `restore` and the complementary `warm` case; exactly one of the two can be true for any input combination (enumerate the 3 x 2 x 2 x {default branch, other ref} combinations by evaluating a small Python model of the two conditions that the test derives from named sub-expressions, or by asserting the exact expected strings).
  - `test_cache_dependencies_false_disables_every_mode`.
  - `test_dependency_cache_key_paths_and_pins`: `key`, `restore-keys`, `path` and both `uses` pins equal the Global Constraints.
  - `test_key_and_command_follow_working_directory`: run the "Resolve Gradle wrapper command" shell in a temp project with and without a `gradlew`, with `GITHUB_ACTION_PATH` pointing at the action directory, and assert `resolve-dependencies-command` = `gradle-project-command` + ` --init-script <abs path>/resolve-dependencies.init.gradle ciKitResolveDependencies`, shell-escaped (a path containing a space survives `bash -c`).
- [ ] **Step 2:** Run `python -m unittest tests.test_composite_actions -v`. Expected: the new tests fail (missing inputs/steps), existing ones pass.
- [ ] **Step 3: Implement in `action.yml`.** Inputs and outputs as in Interfaces. Extend "Validate inputs". Change the "Set up Java" `cache` expression to `${{ inputs.cache-dependencies == 'true' && inputs.dependency-cache-mode == 'shared' && 'gradle' || '' }}`. Add the two cache steps after "Set up Java" with the conditions from Step 1; give them one shared `id` is not possible, so set `dependency-cache-hit` in a small following Bash step from whichever ran (`steps.<id>.outputs.cache-hit`), defaulting to `false` in `warm`/`restore`. In "Resolve Gradle wrapper command" add the `resolve-dependencies-command` output using `printf -v ... '%q'` for the script path taken from `$GITHUB_ACTION_PATH`.
  The default-branch test: `github.ref == format('refs/heads/{0}', github.event.repository.default_branch)`.
- [ ] **Step 4:** Run `python -m unittest tests.test_composite_actions tests.test_workflow_command_escaping -v` and `python scripts/validate.py --static`. Expected: all pass. The init script file does not exist yet: create it in this task as an empty-bodied valid script only if a static check requires the path to exist; otherwise leave it to Task 2.
- [ ] **Step 5: Commit.** `feat(setup-java-gradle): add warm and restore dependency cache modes`

### Task 2: the resolve-everything init script

**Files:**
- Create: `actions/setup-java-gradle/resolve-dependencies.init.gradle`
- Create: `tests/fixtures/gradle-resolve/` (multi-project fixture, no binaries committed: the artifact jar and POM are generated by the validation script)
- Modify: `scripts/validate_java_fixture.sh` (new Gradle stage)
- Modify: `.github/workflows/validate-toolkit.yml` (`REQUIRE_GRADLE: "1"` next to `REQUIRE_MAVEN`), and `scripts/validate.py` if it pins that step's `env`
- Modify: `tests/test_gradle_retry.py` (classifier test)

**Interfaces:**
- Consumes: output `resolve-dependencies-command` and the script path from Task 1.
- Produces: task `ciKitResolveDependencies` registered in every project; skip report line, exact format:
  `ci-kit: <project path> skipped configurations that are not meant to be resolved: <owner>:<name>, ...` where `<owner>` is `buildscript` or `project`.

Starting point, validated on quokkify/q4j on 2026-12-03 (Gradle 9.9.3, 47 projects): an empty Gradle home, the task, then `./gradlew build -x test --offline` (434 tasks executed) and three modules' tests `--offline` all succeeded; `~/.gradle/caches` was 308 MB. Keep its behaviour; improve structure, naming and comments as the repository's style asks:

```groovy
// Spike: resolves the buildscript classpath and every resolvable configuration of every project.
def nonDownloadFailure = { Throwable failure ->
  def messages = []
  for (Throwable cause = failure; cause != null && messages.size() < 30; cause = cause.cause) {
    messages << "${cause.class.name}: ${cause.message}".toString()
  }
  def text = messages.join('\n')
  def download = text =~ /(?i)Could not (GET|HEAD|download|find|get resource)|Received status code|Read timed out|Connect(ion)? (timed out|refused|reset)|UnknownHost|No cached version|offline mode/
  def selection = text =~ /(?i)No matching variant|Cannot choose between|no variants? (of|exist)|Unable to find a (matching )?variant|is not allowed|has been deprecated for resolution|cannot be resolved|Resolving dependency configuration|no repositories are defined/
  return !download.find() && selection.find()
}
gradle.allprojects { project ->
  project.tasks.register('ciKitResolveDependencies') { task ->
    task.group = 'ci-kit'
    task.description = 'Resolves the buildscript classpath and every resolvable configuration of this project.'
    task.doLast {
      def skipped = []
      def resolve = { String owner, configuration ->
        if (!configuration.canBeResolved) {
          return
        }
        try {
          configuration.resolvedConfiguration.resolvedArtifacts.each { it.file }
        } catch (Exception failure) {
          if (nonDownloadFailure(failure)) {
            skipped << "${owner}:${configuration.name}".toString()
          } else {
            throw failure
          }
        }
      }
      project.buildscript.configurations.each { resolve('buildscript', it) }
      project.configurations.each { resolve('project', it) }
      if (!skipped.isEmpty()) {
        logger.lifecycle("ci-kit: ${project.path} skipped configurations that are not meant to be resolved: ${skipped.join(', ')}")
      }
    }
  }
}
```

- [ ] **Step 1: Fixture.** `tests/fixtures/gradle-resolve/`: `settings.gradle` with root + `app` + `tools`; `app` applies `java`, declares a Maven repository whose URL comes from a Gradle property (`-PfixtureRepo=<url>`, `allowInsecureProtocol = true`) and `implementation 'org.example.fixture:lib:1.0'`; `tools` declares a custom resolvable configuration with a dependency and no repositories (the "not meant to be resolved" case); the root has a buildscript-free build file. No wrapper.
- [ ] **Step 2: Failing validation stage.** In `scripts/validate_java_fixture.sh` add a Gradle stage that runs when `gradle` (or `$GRADLE`) is available, fails when it is absent and `REQUIRE_GRADLE=1`, and otherwise prints that it is skipped (same pattern as the Maven stage). The stage, in the temporary copy:
  1. builds `lib-1.0.jar` and `lib-1.0.pom` into a temp Maven layout and serves it with `python3 -m http.server` on `127.0.0.1` and a free port (kill it in the trap);
  2. **resolves**: `GRADLE_USER_HOME=<temp>` `gradle --init-script <script> ciKitResolveDependencies -PfixtureRepo=http://127.0.0.1:<port>/` exits 0, prints the exact skip line for `:tools` naming its configuration, and prints no `Could not` text;
  3. **offline build**: stops the server, then `gradle :app:compileJava --offline` with the same Gradle home exits 0;
  4. **unreachable repository**: with a fresh Gradle home and the server stopped, the resolve command exits non-zero and its output contains `Could not`;
  5. prints `gradle fixture: OK`.
  Run it before the script exists. Expected: stage 2 fails because the init script is missing.
- [ ] **Step 3: Implement the init script** from the starting point. Requirements beyond it: no `allprojects` cross-project resolution from another project's task; configuration-cache off is fine; the script must not print Gradle's failure text for skipped configurations.
- [ ] **Step 4:** Run `GRADLE=<a local gradle binary> bash scripts/validate_java_fixture.sh`. Expected: `java fixture: OK` and `gradle fixture: OK`. Locally a Gradle distribution is available under the user's Gradle wrapper directory; in CI `gradle` is on the runner's PATH (confirm from the runner image notes, and if it is not, install nothing: report it).
- [ ] **Step 5: Classifier test.** In `tests/test_gradle_retry.py`, in the style of the existing fake-Gradle cases: `test_skip_report_is_not_a_retryable_failure` (a successful run that prints the skip line is not retried and exits 0) and `test_resolve_download_failure_is_retried` (a run that prints Gradle's `Could not GET ... 429` text under the task `:app:ciKitResolveDependencies` is retried like any other).
- [ ] **Step 6:** Run `python -m unittest tests.test_gradle_retry -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 7: Commit.** `feat(setup-java-gradle): ship a task that resolves every dependency`

### Task 3: documentation and example

**Files:**
- Modify: `actions/README.md`, `docs/usage.md`, `examples/setup-actions.yml`
- Modify: tests that assert on the example file, if they pin its shape

- [ ] **Step 1:** `actions/README.md`: extend the `setup-java-gradle` entry and add a short section "Warming one Gradle cache for a matrix": the three modes, the save policy with its trade-off (default-branch: pull requests download their difference in every job; always: one full-size entry per pull request that changes build files), `dependency-cache-generation` as the reset, matrix jobs `needs` the warm-up job, the resolve command through `gradle-retry`, the scope of the shipped task (declared configurations; tools a plugin downloads while a task runs are outside it; append tasks to close a gap), and the consumer YAML from the spec.
- [ ] **Step 2:** `docs/usage.md`: one paragraph and a link to that section.
- [ ] **Step 3:** `examples/setup-actions.yml`: examples pin released revisions, and the new inputs are not released, so do not add them to an executable example that pins an older SHA. Add the warm-up example to the README only, and say in the hand-back that the executable example needs a follow-up after the release.
- [ ] **Step 4:** `python scripts/validate.py --static`; `git diff --check`. Expected: pass.
- [ ] **Step 5: Commit.** `docs(setup-java-gradle): describe the warm-up cache modes`

### Task 4: full validation and hand-back

- [ ] **Step 1:** `python scripts/validate.py`; `GRADLE=<local gradle> bash scripts/validate_java_fixture.sh`; `actionlint .github/workflows/*.yml examples/*.yml`; `git diff --check origin/main...HEAD`. Record each command and its result.
- [ ] **Step 2:** Scan `git diff origin/main...HEAD` for TODO, skipped tests, machine paths.
- [ ] **Step 3:** Hand back: commits, commands run with results, anything not verified (for example behaviour that only a real GitHub Actions run can show: post-save, `hashFiles`, cache scoping), and deviations from this plan with the reason.
