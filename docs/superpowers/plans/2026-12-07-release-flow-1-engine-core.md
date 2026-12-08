# Release Flow Engine Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the offline core of the branch release flow: the `ci_kit.release` package (`errors`, `gh`, `config`, `commits`, `version`, `files`), the extended `release.v1.json` schema, the renderer's `--render-release` mode, and the three parity test layers that prove the version calculation keeps today's Release Please outcome.

**Architecture:** A new subpackage `tools/ci_kit/release/` holds pure or near-pure modules; all GitHub access goes through one `Gh` class that shells out to `gh api`, and every test replaces it with `FakeGh`. Git access is plain `git` subprocesses against a local checkout. The renderer stays a standalone stdlib script (`scripts/enrich_release_notes.py`, byte-identical copy in the `release` module template); the new mode reuses `_source_prs`, `make_entry`, `classify` and `render_notes` and adds only commit-to-entry mapping and section writing.

**Tech Stack:** Python 3.12+ (`unittest`, `subprocess`, `importlib.resources`), PyYAML 6.0.4, jsonschema 4.26.0 (Draft 2020-12), git, GitHub CLI `gh`, Node.js + `release-please@17.6.0` (test-only, installed by the test like `tests/test_release_notes_config.py` does).

**Spec:** `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md`

## Deviations from the contract

Rulings made during execution changed the contract in these places; the task texts below describe what was built, and the execution ledger records each ruling with its cost:

- Back-merge recognised by content (its second parent adds no non-merge commit beyond its first parent and the last tag), not by ancestry of `MAIN_REF` (Task 4). `release_range` no longer uses `MAIN_REF`.
- Dedupe against everything the last tag released beyond the range's start, not against `previous_tag..last` (Task 4, changed in the final wave: an intervening hotfix release made a cherry-pick release twice).
- Releasable rule as release-please 17.6.0 measures it: a parsed commit with a `Release-As` footer releases whatever its type, and `feature` is not an alias of `feat` for releasing (Tasks 5 and 6). The differential has 1112 cases instead of 1024 (Tasks 6 and 9a).
- A breaking note ends at a blank line or at the next footer line (Task 3).
- `BEGIN_COMMIT_OVERRIDE` is ported one level (added Task 9a): bound to the pull request that merged the commit, read only from marker lines, announced by a notice; `release_range` makes one `GET pulls/N` per distinct pull request number.
- Version file goldens carry a `.golden` suffix; `update_version_files` computes every new content before it writes; a `plain` file must hold one version line; a final `**` segment matches every file below (Task 7 and the final wave).
- marketdesk is replayed on its root-package tag series (Task 9); four notes releases with 4.4.0 as a recorded divergence (Task 10).
- Versions and tags are matched with ASCII digits only; the `version` input and `Release-As` refuse leading zeros. Failures of `git`, `gh` and reading the declaration are `ReleaseError` (final wave).

Clarifications of points the contract leaves open (all additive):

- `Gh.api` replaces the literal token `{repository}` in `path` with the instance's repository; a path that already names the repository passes unchanged. `ReleaseError` gains a keyword-only `status: int | None = None`.
- `release_range` returns commits **newest first** (git order), the order Release Please uses for `Release-As`.
- `next_version` is pure, so "tag must not exist" is not checked there; the caller (Plan 2) checks it. `version=""` is treated as no override (the workflow input default).
- Extra public helpers Plan 2 may use: `commits.is_generated(subject) -> bool`, `commits.to_render_json(commits) -> list[dict]`, `commits.MAIN_REF = "origin/main"` (the default `ref` of `last_tag`; `release_range` does not use it), and from Task 9a `commits.commit_override`, `commits.apply_override`, `commits.merged_shas`, `commits.pull_request_override`, `commits.resolve_commit`; renderer helpers `release_marker`, `release_heading`, `write_release_section`, `render_release`.
- Test support for Plans 2 and 3: `tests/release_test_support.py` (`FakeGh`, `GitRepo`).

## Global Constraints

- Branch `feat/release-engine-core`, based on the docs branch that carries the design and these plans (ruling at the start of execution), not on bare `origin/main`. Conventional Commits with a scope (`feat(release): …`, `test(release): …`). No push, PR, tag or GitHub write from the implementer.
- Python floor is `requires-python = ">=3.12"`: no 3.13-only API (`PurePath.full_match`, etc.). No new runtime dependency: `requirements/fleet.in` must keep matching `[project].dependencies` (checked by `scripts/validate.py`).
- `scripts/enrich_release_notes.py` stays stdlib-only and never imports `ci_kit` (it runs as `python -I .toolkit/scripts/enrich_release_notes.py`). It must contain no `{{`, `{%` or `{#` (the template copy is rendered through Jinja by `WorkflowAndCopyTests.test_generated_helper_is_byte_identical_and_renders_through_jinja`). After every change: `cp scripts/enrich_release_notes.py modules/release/template/.github/scripts/enrich_release_notes.py.jinja`.
- Fixed values: `TAG_PATTERN = r"^v\d+\.\d+\.\d+$"` (compiled with `re.ASCII` wherever it is matched); `GENERATED_SUBJECT_PREFIX = "chore(release):"`; marker `<!-- project-toolkit:release-notes v2 source=<40-hex sha> -->`; first release `0.1.0`; declaration defaults `flow: release-please`, `bump_minor_pre_major: true`, `release_types: [feat, fix, deps, perf, refactor, revert, chore]`, `version_files: []`, `publish_workflow: null`, `publish_permissions: {contents: read}`; `schema_version` stays `1`, `additionalProperties: false` stays.
- Heading forms (Release Please's): `## [X.Y.Z](https://github.com/O/R/compare/vA.B.C...vX.Y.Z) (YYYY-MM-DD)`, and `## X.Y.Z (YYYY-MM-DD)` without a previous tag.
- Not ported, on purpose: several conventional messages in one commit body outside an override block (footers that look like commits), nested commits (`BEGIN_NESTED_COMMIT` inside an override stops the run), override markers written inside a line or in prose, `bump-patch-for-minor-pre-major`, Release Please's `initial-version`/`1.0.0` first release, `x-release-please-{major,minor,patch,date,version-date}` markers (refused with an error, none is used in the fleet today).
- Tests are offline except the differential test's `npm install release-please@17.6.0` (same pattern as `ReleaseNotesConfigTests.test_release_please_17_stages_chore_dependencies_for_enrichment`). `Gh` is always faked in tests.
- The repository is public: fixtures carry no e-mail addresses (`Co-authored-by:`/`Signed-off-by:` lines and any line with an address are stripped at capture), no tokens, no machine paths.
- No workflow, no template other than the byte-identical renderer copy, no `ci-kit release` CLI command, no `docs/errors` codes in this plan (Plan 2 owns the CLI and maps `ReleaseError.exit_code`).
- Every commit passes: the task's focused tests, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Before hand-back: `python scripts/validate.py` (complete canonical suite) and `git diff --check`.
- No skipped, focused or assertion-free tests, no TODO placeholders. The two Node-dependent tests skip only outside CI (`GITHUB_ACTIONS != "true"`); in CI a missing `node`/`npm` fails them.

## Review Focus

1. A release tag that sits on a merge commit (every new-flow tag does): `previous_tag` must walk `tag^1`, not the release branch (Task 4 `test_previous_tag_of_a_release_merge_walks_the_first_parent`).
2. A `CHANGELOG.md` whose preamble has a fenced block containing `## 9.9.9`: the section must go above the first real version heading (Task 8 `test_fenced_heading_in_the_preamble_is_not_a_version`).
3. A `version_files` glob that also matches an untracked file or a tracked symlink: untracked is never touched, a symlink is refused (Task 7 `test_untracked_files_are_ignored_and_symlinks_refused`).
4. Hostile commit text without a PR (`fix: x <!-- y`, U+2028): it must not open an HTML comment or forge a heading in the notes (Task 8 `test_unattributed_commit_text_is_neutralized`).
5. A refresh on a later day for the same version: the top section is replaced (new date) and never duplicated (Task 8 `test_same_version_on_a_later_date_replaces_the_section`).

---

## File Structure

| Path | Responsibility |
|---|---|
| `tools/ci_kit/release/__init__.py` | package marker, no re-exports |
| `tools/ci_kit/release/errors.py` | `ReleaseError`, `NothingToRelease` |
| `tools/ci_kit/release/gh.py` | `Gh`: the only `gh` subprocess |
| `tools/ci_kit/release/config.py` | `VersionFile`, `ReleaseConfig`, `load_config` |
| `tools/ci_kit/release/commits.py` | tags, commit parsing, release range, dedupe, render JSON |
| `tools/ci_kit/release/version.py` | `next_version` (pure) |
| `tools/ci_kit/release/files.py` | `plain` / `annotated` updaters and checks |
| `tools/ci_kit/schemas/release.v1.json` | new optional keys |
| `pyproject.toml` | `packages = ["ci_kit", "ci_kit.release"]` |
| `scripts/enrich_release_notes.py` (+ `.jinja` copy) | `--render-release`, `top_section_info`, marker with `source=` |
| `scripts/capture_release_fixtures.py` | read-only fixture capture (`history`, `notes`) |
| `scripts/run_test_suites.py` | `SUITE_WEIGHTS` entry for the parity suite |
| `tests/release_test_support.py` | `FakeGh`, `GitRepo` (shared with Plans 2 and 3) |
| `tests/test_release_gh.py`, `test_release_config.py`, `test_release_commits.py`, `test_release_version.py`, `test_release_files.py`, `test_release_render.py`, `test_release_parity.py`, `test_release_replay.py` | one suite per unit |
| `tests/release_please_17_versioning.cjs` | Node harness for the differential test |
| `tests/fixtures/release-version-files/`, `tests/fixtures/release-history/`, `tests/fixtures/release-notes-replay/` | goldens; provenance appended to `tests/fixtures/README.md` |

Test files follow `tests/test_ci_kit_gate.py`: `sys.path.insert(0, str(ROOT / "tools"))`, `unittest.TestCase`. The renderer is loaded the way `tests/test_enrich_release_notes.py` lines 23-26 do (`importlib.util.spec_from_file_location`).

---

### Task 1: Package, errors, `Gh`, packaging, test support

**Files:**
- Create: `tools/ci_kit/release/__init__.py`, `tools/ci_kit/release/errors.py`, `tools/ci_kit/release/gh.py`
- Create: `tests/release_test_support.py`, `tests/test_release_gh.py`
- Modify: `pyproject.toml` (`[tool.setuptools] packages`, line `packages = ["ci_kit"]`)

**Interfaces:**
- Produces:
  - `class ReleaseError(Exception)`: `exit_code: int = 1`; `__init__(self, message: str, *, status: int | None = None)`; attribute `status`.
  - `class NothingToRelease(ReleaseError)`: `exit_code = 3`.
  - `class Gh`: `__init__(self, repository: str, *, token_env: str = "GH_TOKEN")`; `api(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any`; attribute `repository`. A payload is always sent as the JSON request body (`gh api --method M PATH --input -`, JSON on stdin), for REST and for `POST graphql` with `{"query": ..., "variables": ...}` alike (Plan 2 arms auto-merge that way). Every failure raises `ReleaseError` whose `.status` is the HTTP status (`404`, `403`, `422`, ...) when `gh` reports one, else `None`; a GraphQL answer with a non-empty `errors` list raises `ReleaseError(status=None)` with the first error's message.
  - `tests/release_test_support.py`:
    - `class FakeGh`: `__init__(self, repository: str = "acme/widget", responses: Mapping[tuple[str, str], Any] | None = None, *, missing_pulls: bool = False)`; `api(...)` same signature as `Gh.api`; `calls: list[tuple[str, str, Any]]`; a response that is a `ReleaseError` instance is raised; with `missing_pulls=True` an unlisted `GET repos/{repository}/pulls/N` raises `ReleaseError(status=404)` (added in Task 9a); any other unlisted `(method, path)` raises `AssertionError("unexpected gh call METHOD PATH")`.
    - `class GitRepo`: `__init__(self, root: Path)` (runs `git init -b main`, sets `user.name`/`user.email` to `test`/`test@example.invalid` locally, `commit.gpgsign=false`); `git(self, *args: str) -> str`; `commit(self, subject: str, body: str = "", files: Mapping[str, str] | None = None) -> str` (writes files, `git add -A`, `--allow-empty`, returns SHA); `tag(self, name: str, ref: str = "HEAD") -> None` (lightweight); `switch(self, branch: str, start: str | None = None) -> None` (`git switch -c` when `start` is given); `merge(self, branch: str, subject: str) -> str` (`--no-ff -m`); `cherry_pick(self, sha: str) -> str` (`-x`); `set_origin_main(self, ref: str = "main") -> None` (`git update-ref refs/remotes/origin/main <ref>`).

- [x] **Step 1: Write the failing tests** in `tests/test_release_gh.py` (`mock.patch("ci_kit.release.gh.subprocess.run")` returning `subprocess.CompletedProcess`):

```python
def test_get_substitutes_the_repository_and_parses_json(self):
    run.return_value = completed(stdout='{"a": 1}')
    self.assertEqual(Gh("acme/widget").api("GET", "repos/{repository}/pulls"), {"a": 1})
    self.assertEqual(run.call_args.args[0], ["gh", "api", "--method", "GET", "repos/acme/widget/pulls"])

def test_payload_is_sent_as_json_on_stdin(self):
    Gh("acme/widget").api("POST", "repos/acme/widget/git/refs", {"ref": "refs/heads/release/1.5.0", "sha": "a" * 40})
    self.assertEqual(run.call_args.args[0], ["gh", "api", "--method", "POST", "repos/acme/widget/git/refs", "--input", "-"])
    self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"ref": "refs/heads/release/1.5.0", "sha": "a" * 40})

def test_graphql_payload_is_the_request_body(self):
    run.return_value = completed(stdout='{"data": {"enablePullRequestAutoMerge": {"clientMutationId": null}}}')
    payload = {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: MERGE}) { clientMutationId } }",
               "variables": {"id": "PR_kwDO"}}
    result = Gh("acme/widget").api("POST", "graphql", payload)
    self.assertEqual(run.call_args.args[0], ["gh", "api", "--method", "POST", "graphql", "--input", "-"])
    self.assertEqual(json.loads(run.call_args.kwargs["input"]), payload)
    self.assertEqual(result, {"data": {"enablePullRequestAutoMerge": {"clientMutationId": None}}})

def test_graphql_errors_are_a_release_error(self):
    run.return_value = completed(stdout='{"data": null, "errors": [{"message": "Pull request is in clean status"}]}')
    with self.assertRaisesRegex(ReleaseError, "POST graphql failed: Pull request is in clean status") as caught:
        Gh("acme/widget").api("POST", "graphql", {"query": "mutation { x }", "variables": {}})
    self.assertIsNone(caught.exception.status)

def test_custom_token_env_becomes_gh_token(self):
    with mock.patch.dict(os.environ, {"RELEASE_TOKEN": "app-token"}):
        Gh("acme/widget", token_env="RELEASE_TOKEN").api("GET", "repos/acme/widget")
    self.assertEqual(run.call_args.kwargs["env"]["GH_TOKEN"], "app-token")

def test_unset_custom_token_env_is_refused(self):
    with mock.patch.dict(os.environ, {}, clear=True):
        with self.assertRaisesRegex(ReleaseError, "RELEASE_TOKEN is not set"):
            Gh("acme/widget", token_env="RELEASE_TOKEN").api("GET", "repos/acme/widget")
    run.assert_not_called()

def test_http_failure_carries_the_status(self):
    for stderr, status in (("gh: Not Found (HTTP 404)\n", 404),
                           ("gh: Resource not accessible by integration (HTTP 403)\n", 403),
                           ("gh: Validation Failed (HTTP 422)\n", 422)):
        with self.subTest(status=status):
            run.return_value = completed(returncode=1, stdout='{"message": "x"}', stderr=stderr)
            with self.assertRaises(ReleaseError) as caught:
                Gh("acme/widget").api("GET", "repos/{repository}/pulls/9")
            self.assertEqual(caught.exception.status, status)
            self.assertEqual(caught.exception.exit_code, 1)
            self.assertIn(f"GET repos/acme/widget/pulls/9 failed: HTTP {status}", str(caught.exception))

def test_failure_without_http_status_has_none(self):
    run.return_value = completed(returncode=1, stderr="connection reset\n")
    with self.assertRaisesRegex(ReleaseError, "failed: connection reset") as caught:
        Gh("acme/widget").api("GET", "repos/acme/widget")
    self.assertIsNone(caught.exception.status)

def test_timeout_is_a_release_error(self):
    run.side_effect = subprocess.TimeoutExpired(["gh"], 60)
    with self.assertRaisesRegex(ReleaseError, "GET repos/acme/widget timed out"):
        Gh("acme/widget").api("GET", "repos/acme/widget")

def test_empty_response_returns_none(self):
    run.return_value = completed(stdout="")
    self.assertIsNone(Gh("acme/widget").api("DELETE", "repos/acme/widget/git/refs/heads/x"))

def test_invalid_repository_method_and_path_are_refused(self):
    with self.assertRaises(ReleaseError):
        Gh("acme")
    for method, path, payload in (("get", "repos/acme/widget", None), ("GET", "/repos/x", None),
                                  ("GET", "https://api.github.com/x", None), ("GET", "repos/acme/widget", {"a": 1})):
        with self.subTest(method=method, path=path), self.assertRaises(ReleaseError):
            Gh("acme/widget").api(method, path, payload)
    run.assert_not_called()

def test_exit_codes(self):
    self.assertEqual((ReleaseError.exit_code, NothingToRelease.exit_code), (1, 3))
    self.assertTrue(issubclass(NothingToRelease, ReleaseError))
    self.assertIsNone(ReleaseError("x").status)

def test_every_subpackage_is_listed_in_pyproject(self):
    packages = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["packages"]
    found = {".".join(p.parent.relative_to(ROOT / "tools").parts) for p in (ROOT / "tools/ci_kit").rglob("__init__.py")}
    self.assertEqual(set(packages), found)
    self.assertIn("ci_kit.release", packages)

def test_fake_gh_records_calls_and_rejects_unexpected_ones(self):
    gh = FakeGh(responses={("GET", "repos/acme/widget/pulls"): [], ("POST", "graphql"): ReleaseError("boom", status=422)})
    self.assertEqual(gh.api("GET", "repos/{repository}/pulls"), [])
    with self.assertRaises(ReleaseError):
        gh.api("POST", "graphql", {"query": "q", "variables": {}})
    with self.assertRaisesRegex(AssertionError, "unexpected gh call GET repos/acme/widget/tags"):
        gh.api("GET", "repos/acme/widget/tags")
    self.assertEqual(gh.calls[:2], [("GET", "repos/acme/widget/pulls", None), ("POST", "graphql", {"query": "q", "variables": {}})])

def test_git_repo_helper_builds_history(self):
    repo = GitRepo(Path(self.tmp))
    first = repo.commit("feat: a (#1)", files={"a.txt": "a"})
    repo.tag("v0.1.0")
    repo.switch("dev", start="main")
    fix = repo.commit("fix: b (#2)")
    repo.switch("main")
    picked = repo.cherry_pick(fix)
    merge = repo.merge("dev", "Merge dev")
    repo.set_origin_main()
    self.assertEqual(repo.git("rev-parse", "v0.1.0").strip(), first)
    self.assertIn(f"(cherry picked from commit {fix})", repo.git("log", "-1", "--format=%B", picked))
    self.assertEqual(repo.git("rev-parse", "refs/remotes/origin/main").strip(), merge)
```

- [x] **Step 2: Run** `python -m unittest tests.test_release_gh -v`. Expected: FAIL, `ModuleNotFoundError: No module named 'ci_kit.release'`.
- [x] **Step 3: Implement** `errors.py` and `gh.py` (allowed methods `GET POST PATCH PUT DELETE`; repository must match `[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+`; path must not start with `/` or contain `://`; `GET` with a payload is refused; `subprocess.run(argv, input=..., text=True, capture_output=True, timeout=60, env=...)`; status from `\(HTTP (\d{3})\)` in stderr (`gh api` prints e.g. `gh: Not Found (HTTP 404)`); the error message is one line: `gh api METHOD PATH failed: HTTP N` or the last stderr line, at most 200 characters; for path `graphql` a parsed answer with a non-empty `errors` list raises `gh api POST graphql failed: <first errors[].message>`; `--input -` is `gh api`'s documented "file to use as body for the HTTP request", so the GraphQL payload reaches the endpoint as the request body unchanged). With the default `token_env` and `GH_TOKEN` unset, the environment passes unchanged so local `gh auth` works. Change `pyproject.toml` to `packages = ["ci_kit", "ci_kit.release"]`. Write `tests/release_test_support.py`.
- [x] **Step 4: Run** `python -m unittest tests.test_release_gh -v`; build a wheel with `python -m pip wheel . --no-deps -w <scratch dir>` and confirm `unzip -l <wheel>` lists `ci_kit/release/gh.py`; then `python scripts/validate.py --static --skip-suites` and `git diff --check`. Expected: all pass.
- [x] **Step 5: Commit** `feat(release): add the release package with errors and the gh wrapper`

### Task 2: Declaration schema and `load_config`

**Files:**
- Modify: `tools/ci_kit/schemas/release.v1.json` (whole file, 9 lines today)
- Create: `tools/ci_kit/release/config.py`, `tests/test_release_config.py`

**Interfaces:**
- Consumes: `ReleaseError` (Task 1).
- Produces: `VersionFile(path: str, kind: Literal["plain", "annotated"])`, `ReleaseConfig(flow, bump_minor_pre_major, release_types: tuple[str, ...], version_files: tuple[VersionFile, ...], publish_workflow: str | None, publish_permissions: Mapping[str, str])` (frozen dataclasses; `publish_permissions` is a `types.MappingProxyType`), `DEFAULT_RELEASE_TYPES = ("feat", "fix", "deps", "perf", "refactor", "revert", "chore")`, `load_config(repo_root: Path) -> ReleaseConfig`.

Schema decisions (all keys optional, `required` stays `["schema_version"]`):
- `flow`: `enum ["release-please", "branch"]`. `bump_minor_pre_major`: boolean.
- `release_types`: array, `minItems 1`, `uniqueItems`, items `^[a-z][a-z0-9-]*$`.
- `version_files`: array of `{path, kind}` objects, `additionalProperties: false`, both required; `kind` `enum ["plain", "annotated"]`; `path` `minLength 1`, pattern `^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[^\\]+$` (relative, no `..`, no backslash).
- `publish_workflow`: `null` or string `^\.github/workflows/[A-Za-z0-9._-]+\.ya?ml$`.
- `publish_permissions`: object, `required ["contents"]` (the publish job checks out the repository), `propertyNames` enum `actions attestations checks contents deployments discussions id-token issues models packages pages pull-requests repository-projects security-events statuses`, values `enum ["read", "write", "none"]`.

- [x] **Step 1: Write the failing tests** (`tempfile.TemporaryDirectory`, write `.ci/modules/release.yml`):

```python
DECLARATION = """schema_version: 1
flow: branch
bump_minor_pre_major: true
release_types: [feat, fix, deps, perf, refactor, revert, chore]
version_files:
  - {path: version.txt, kind: plain}
  - {path: "common-utils/**/README.md", kind: annotated}
publish_workflow: .github/workflows/publish.yml
publish_permissions: {contents: read, packages: write}
"""

def declare(self, text: str) -> Path:   # helper: writes <tmp>/.ci/modules/release.yml, returns <tmp>
    path = Path(self.tmp) / ".ci/modules/release.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return Path(self.tmp)

def test_absent_keys_take_the_defaults(self):
    self.assertEqual(load_config(self.declare("schema_version: 1\n")), ReleaseConfig(
        "release-please", True, ("feat", "fix", "deps", "perf", "refactor", "revert", "chore"), (), None,
        MappingProxyType({"contents": "read"})))

def test_design_example_declaration(self):
    config = load_config(self.declare(DECLARATION))
    self.assertEqual(config.flow, "branch")
    self.assertEqual(config.version_files, (VersionFile("version.txt", "plain"), VersionFile("common-utils/**/README.md", "annotated")))
    self.assertEqual(config.publish_workflow, ".github/workflows/publish.yml")
    self.assertEqual(dict(config.publish_permissions), {"contents": "read", "packages": "write"})

def test_missing_declaration(self):
    with self.assertRaisesRegex(ReleaseError, r"\.ci/modules/release\.yml not found: install the release module"):
        load_config(Path(self.tmp))

def test_unparseable_or_non_mapping_declaration(self):
    for text in ("a: [", "- 1\n"):
        with self.subTest(text=text), self.assertRaisesRegex(ReleaseError, r"^\.ci/modules/release\.yml: "):
            load_config(self.declare(text))

def test_schema_violations_name_the_key(self):
    for yaml_text, where in (
        ("schema_version: 1\nextra: 1\n", "<root>"), ("schema_version: 1\nflow: trunk\n", "flow"),
        ("schema_version: 1\nrelease_types: []\n", "release_types"),
        ("schema_version: 1\nversion_files: [{path: ../x, kind: plain}]\n", "version_files/0/path"),
        ("schema_version: 1\nversion_files: [{path: /x, kind: plain}]\n", "version_files/0/path"),
        ("schema_version: 1\nversion_files: [{path: x, kind: json}]\n", "version_files/0/kind"),
        ("schema_version: 1\npublish_workflow: publish.yml\n", "publish_workflow"),
        ("schema_version: 1\npublish_permissions: {packages: write}\n", "publish_permissions"),
        ("schema_version: 1\npublish_permissions: {contents: admin}\n", "publish_permissions/contents"),
        ("schema_version: 2\n", "schema_version"),
    ):
        with self.subTest(where=where), self.assertRaisesRegex(ReleaseError, f"schema violation at {re.escape(where)}:"):
            load_config(self.declare(yaml_text))

def test_config_is_immutable(self):
    config = load_config(self.declare("schema_version: 1\n"))
    with self.assertRaises(dataclasses.FrozenInstanceError):
        config.flow = "branch"
    with self.assertRaises(TypeError):
        config.publish_permissions["packages"] = "write"
```

- [x] **Step 2: Run** `python -m unittest tests.test_release_config -v`. Expected: FAIL (`No module named 'ci_kit.release.config'`).
- [x] **Step 3: Implement** the schema and `load_config`. Load the schema with `importlib.resources.files("ci_kit").joinpath("schemas", "release.v1.json")` (as `tools/ci_kit/plan.py:_schema` does), validate with `jsonschema.Draft202012Validator`, report the first error sorted by path in the form `.ci/modules/release.yml: schema violation at <path or <root>>: <message>`.
- [x] **Step 4: Run** `python -m unittest tests.test_release_config tests.test_modules_render -v` (the latter's `test_declarations_match_schemas` and `test_schemas_reject_unknown_fields` must stay green), then `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS.
- [x] **Step 5: Commit** `feat(release): declare the branch flow keys in the release schema`

### Task 3: Commit parsing and the render JSON

**Files:**
- Create: `tools/ci_kit/release/commits.py` (pure part), `tests/test_release_commits.py`

**Interfaces:**
- Produces: `TAG_PATTERN`, `GENERATED_SUBJECT_PREFIX`, `MAIN_REF = "origin/main"`, `Commit` (fields exactly as the contract), `parse_commit(sha: str, subject: str, body: str) -> Commit`, `is_generated(subject: str) -> bool`, `to_render_json(commits: Sequence[Commit]) -> list[dict[str, Any]]` (keys `sha, subject, type, scope, breaking, breaking_notes, pr`; `breaking_notes` a list). Task 9a adds the override helpers `commit_override`, `apply_override`, `merged_shas`, `pull_request_override` and `resolve_commit` to this module.

Parsing rules (Release Please 17.6.0 semantics, verified against `build/src/commit.js` and a probe):
- Subject: `^(?P<type>[A-Za-z][\w-]*)(?:\((?P<scope>[^()\r\n]*)\))?(?P<bang>!)?: (?P<summary>\S.*)$`. `type` keeps its case (Release Please compares `feat` case-sensitively for the bump but section types case-insensitively, see Task 5). No match: `type = scope = None`, `breaking = False`.
- `pr`: trailing `\(#(\d+)\)$` of the subject, also on non-conventional subjects.
- Breaking footer: a body line `^BREAKING[ -]CHANGE:\s*(.*)$`; its note is that line's text joined with the following non-blank lines by single spaces, up to the first blank line or the next footer line (`^(?:BREAKING[ -]CHANGE|[A-Za-z][A-Za-z0-9-]*)(?::\s| #)`; ruling of Task 3, so a note never carries the text of a following `Release-As:` or second breaking footer). Only counted when the subject is conventional.
- `release_as`: footer `^release-as:\s*(\S+)\s*$`, case-insensitive, last occurrence in the body; value kept raw (validated in Task 5).
- `is_generated`: true for subjects starting with `GENERATED_SUBJECT_PREFIX`, and for Release Please's own release commits `^chore(?:\([^)]*\))?: release(?: \S+)? v?\d+\.\d+\.\d+(?: \(#\d+\))?$` (needed for history replay and the first range after migration). Every subject that starts with `chore(release):` counts as generated, so the prefix is reserved for the commands' own commits; narrowing it to the exact subjects the commands write is an open item of Plan 2.

- [x] **Step 1: Write the failing tests:**

```python
S = "a" * 40
def test_conventional_subject_with_scope_bang_and_pr(self):
    self.assertEqual(parse_commit(S, "feat(api)!: drop v1 (#12)", ""),
                     Commit(S, "feat(api)!: drop v1 (#12)", "", "feat", "api", True, (), 12, None))
def test_breaking_footers_and_release_as(self):
    c = parse_commit(S, "fix: x (#3)", "BREAKING CHANGE: the API\nmoved\n\nRelease-As: 2.0.0")
    self.assertEqual((c.breaking, c.breaking_notes, c.release_as), (True, ("the API moved",), "2.0.0"))
    self.assertTrue(parse_commit(S, "fix: x", "BREAKING-CHANGE: y").breaking)
    self.assertEqual(parse_commit(S, "fix: x", "release-as: 1.2.3").release_as, "1.2.3")
def test_types_and_scopes(self):
    for subject, expected in (("deps(github-actions): update x (#7)", ("deps", "github-actions", 7)),
                              ("chore(deps): y", ("chore", "deps", None)), ("Feat: a", ("Feat", None, None))):
        c = parse_commit(S, subject, "")
        self.assertEqual((c.type, c.scope, c.pr), expected, subject)
def test_non_conventional_subjects(self):
    merge = parse_commit(S, "Merge branch 'x'", "BREAKING CHANGE: ignored")
    self.assertEqual((merge.type, merge.scope, merge.pr, merge.breaking, merge.breaking_notes), (None, None, None, False, ()))
    revert = parse_commit(S, 'Revert "feat: x" (#9)', "")
    self.assertEqual((revert.type, revert.pr), (None, 9))
    self.assertIsNone(parse_commit(S, "fix: see (#12) later", "").pr)
def test_generated_subjects(self):
    for subject in ("chore(release): 1.4.0", "chore(release): refresh 1.4.0", "chore(main): release 4.4.0 (#619)",
                    "chore: release 0.2.0", "chore(main): release ci-kit 4.4.0"):
        self.assertTrue(is_generated(subject), subject)
    for subject in ("chore(deps): release-please action", "feat: release notes v2 (#1)", "chore(main): release notes"):
        self.assertFalse(is_generated(subject), subject)
def test_render_json_shape(self):
    self.assertEqual(to_render_json([parse_commit(S, "feat(api)!: drop v1 (#12)", "BREAKING CHANGE: gone")]),
        [{"sha": S, "subject": "feat(api)!: drop v1 (#12)", "type": "feat", "scope": "api",
          "breaking": True, "breaking_notes": ["gone"], "pr": 12}])
```

- [x] **Step 2: Run** `python -m unittest tests.test_release_commits -v`. Expected: FAIL (module missing).
- [x] **Step 3: Implement** the pure part of `commits.py`.
- [x] **Step 4: Run** the suite, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS.
- [x] **Step 5: Commit** `feat(release): parse conventional commits for the release engine`

### Task 4: Last tag, previous tag, release range

**Files:**
- Modify: `tools/ci_kit/release/commits.py`, `tests/test_release_commits.py`

**Interfaces:**
- Consumes: `Gh`/`FakeGh`, `GitRepo` (Task 1), `parse_commit`, `is_generated` (Task 3); from Task 9a, `resolve_commit` and the override helpers.
- Produces: `last_tag(repo: Path, ref: str = "origin/main") -> str | None`, `previous_tag(repo: Path, tag: str) -> str | None`, `release_range(repo: Path, last: str | None, head: str, gh: Gh) -> list[Commit]` (newest first).

Algorithms (decided here):
- `last_tag`: walk `git log --first-parent --decorate-refs=refs/tags/ --format=%H%x00%D <ref>`; the first commit carrying a tag that matches `TAG_PATTERN` (ASCII digits) wins; several strict tags on that commit → the highest version. This is the design's rule; unlike `git describe --tags --abbrev=0 --first-parent` re-filtered by the strict pattern, it does not stop at a nearer non-matching tag (`assets-v0.21.1`, `v1.0.0-rc.1`).
- `previous_tag(repo, tag)`: `last_tag(repo, f"{tag}^1")`, `None` when `tag` has no parent.
- `release_range` (as built, after the rulings of Tasks 4 and 9a and the final wave): `git log -z --first-parent --format=%H%x00%P%x00%s%x00%b` over `last..head` (whole history of `head` when `last is None`); every field and every record ends in NUL, which a commit message cannot hold, and any other framing raises `ReleaseError`. A commit M with two or more parents is a back-merge, and is dropped, when its second parent adds no non-merge commit beyond its first parent and `last` (`git rev-list --no-merges --max-count=1 M^2 --not M^1 last` prints nothing); the earlier rule "second parent is an ancestor of `MAIN_REF`" also dropped every merge-committed PR that already reached `main`, and was replaced. Any other merge: `gh.api("GET", f"repos/{gh.repository}/commits/{sha}/pulls")` and the PR whose `merge_commit_sha == sha` becomes the entry: subject `f"{title} (#{number})"`, body `""` (the branch's commits are not read; `!` in the title signals breaking); an answer that is not a list of objects, or a matching PR without an integer `number` and a string `title`, raises `ReleaseError`. No such PR → the merge commit's own subject and body are parsed as is, and a `::warning::` line is printed to stderr. Every entry then goes through the commit override of Task 9a (one `GET repos/{repository}/pulls/N` per distinct PR number, the merge's own answer reused). Then drop `is_generated` subjects. Then, when `last` is not `None` and the range is not empty, dedupe against what `last` released beyond the range's start: collect over every commit of `git log last --not P`, where P is the first parent of the oldest range commit (all of `last`'s history when that commit is a root), their `(#N)` numbers, their SHAs, and the SHAs named by `(cherry picked from commit <40-hex sha>)` lines; drop a range commit whose `pr` is in the numbers, whose SHA is in the set, or whose own trailer names a SHA of the set. The first version of this task collected over `previous_tag(repo, last)..last`; a hotfix released between a cherry-pick and the next cut moved the pick out of that span, and the final wave replaced it.

- [x] **Step 1: Write the failing tests** (each builds a `GitRepo` in a temp directory and calls `set_origin_main`; since Task 9a a range asks `GET pulls/N` for every distinct `(#N)`, so the squash-only ranges use `FakeGh(missing_pulls=True)`, which answers those lookups with 404 and fails on any other call):

```python
def test_last_tag_follows_the_first_parent_and_the_strict_pattern(self):
    self.repo.commit("feat: a"); self.repo.tag("v0.1.0")
    self.repo.commit("fix: b"); self.repo.tag("v0.2.0")
    self.repo.switch("side", start="main"); self.repo.commit("fix: side"); self.repo.tag("v1.1.1")
    self.repo.switch("main"); self.repo.merge("side", "Merge side")
    self.repo.tag("assets-v0.3.0"); self.repo.tag("v0.3.0-rc.1"); self.repo.set_origin_main()
    self.assertEqual(last_tag(self.repo.root), "v0.2.0")

def test_last_tag_none_without_tags(self):
    self.repo.commit("feat: a"); self.repo.set_origin_main()
    self.assertIsNone(last_tag(self.repo.root))

def test_two_strict_tags_on_one_commit_pick_the_highest(self):
    self.repo.commit("feat: a"); self.repo.tag("v0.2.0"); self.repo.tag("v0.10.0"); self.repo.set_origin_main()
    self.assertEqual(last_tag(self.repo.root), "v0.10.0")

def test_previous_tag_of_a_release_merge_walks_the_first_parent(self):
    self.repo.commit("feat: a (#1)"); self.repo.tag("v1.4.0")
    self.repo.switch("release/1.5.0", start="main"); self.repo.commit("feat: b (#2)"); self.repo.commit("chore(release): 1.5.0")
    self.repo.switch("main"); self.repo.merge("release/1.5.0", "Release 1.5.0 (#3)"); self.repo.tag("v1.5.0")
    self.assertEqual(previous_tag(self.repo.root, "v1.5.0"), "v1.4.0")
    self.assertIsNone(previous_tag(self.repo.root, "v1.4.0"))

def test_range_drops_generated_commits_and_is_newest_first(self):
    self.repo.commit("feat: init"); self.repo.tag("v0.1.0")
    self.repo.commit("fix: a (#2)"); self.repo.commit("chore(release): 0.2.0"); self.repo.commit("feat: b (#3)")
    self.repo.set_origin_main()
    self.assertEqual([c.subject for c in release_range(self.repo.root, "v0.1.0", "HEAD", FakeGh(missing_pulls=True))], ["feat: b (#3)", "fix: a (#2)"])

def test_back_merge_is_dropped(self):
    self.repo.commit("feat: init"); self.repo.tag("v1.0.0")
    self.repo.switch("dev", start="main"); self.repo.commit("feat: d (#5)")
    self.repo.switch("main"); self.repo.commit("fix: hotfix (#6)"); self.repo.tag("v1.0.1"); self.repo.set_origin_main()
    self.repo.switch("dev"); self.repo.merge("main", "Back-merge release 1.0.1 (#7)"); self.repo.commit("feat: e (#8)")
    self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.0.1", "dev", FakeGh(missing_pulls=True))], ["feat: e (#8)", "feat: d (#5)"])

def test_merge_committed_pr_is_one_entry_under_its_title(self):
    self.repo.commit("feat: init"); self.repo.tag("v0.1.0"); self.repo.set_origin_main()
    self.repo.switch("feature", start="main"); self.repo.commit("wip one"); self.repo.commit("wip two")
    self.repo.switch("main"); merge = self.repo.merge("feature", "Merge pull request #21 from acme/feature")
    gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"):
        [{"number": 20, "title": "docs: other", "merge_commit_sha": "f" * 40},
         {"number": 21, "title": "feat(ui): add dark mode", "merge_commit_sha": merge}]})
    commits = release_range(self.repo.root, "v0.1.0", "HEAD", gh)
    self.assertEqual([(c.subject, c.type, c.pr, c.body) for c in commits], [("feat(ui): add dark mode (#21)", "feat", 21, "")])

def test_merge_without_a_pull_request_falls_back_to_its_subject(self):
    self.repo.commit("feat: init"); self.repo.tag("v0.1.0"); self.repo.set_origin_main()
    self.repo.switch("x", start="main"); self.repo.commit("wip")
    self.repo.switch("main"); merge = self.repo.merge("x", "Merge branch 'x'")
    gh = FakeGh(responses={("GET", f"repos/acme/widget/commits/{merge}/pulls"): []})
    with contextlib.redirect_stderr(io.StringIO()) as err:
        commits = release_range(self.repo.root, "v0.1.0", "HEAD", gh)
    self.assertEqual([(c.subject, c.type) for c in commits], [("Merge branch 'x'", None)])
    self.assertIn("::warning::", err.getvalue())

def build_cherry_pick_history(self, fix_subject: str) -> None:   # design 5.1 scenario
    self.repo.commit("feat: init"); self.repo.tag("v1.4.0")
    self.repo.switch("dev", start="main"); self.repo.commit("feat: a (#10)")
    self.repo.switch("release/1.5.0", start="dev")
    self.repo.switch("dev"); fix = self.repo.commit(fix_subject)
    self.repo.switch("release/1.5.0"); self.repo.cherry_pick(fix); self.repo.commit("chore(release): 1.5.0")
    self.repo.switch("main"); self.repo.merge("release/1.5.0", "Release 1.5.0 (#44)"); self.repo.tag("v1.5.0"); self.repo.set_origin_main()
    self.repo.switch("dev"); self.repo.merge("main", "Back-merge release 1.5.0 (#45)"); self.repo.commit("feat: b (#43)")

def test_cherry_pick_is_not_released_twice(self):
    self.build_cherry_pick_history("fix: x (#42)")
    self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.5.0", "dev", FakeGh(missing_pulls=True))], ["feat: b (#43)"])

def test_cherry_pick_without_pr_number_is_caught_by_its_trailer(self):
    self.build_cherry_pick_history("fix: x")
    self.assertEqual([c.subject for c in release_range(self.repo.root, "v1.5.0", "dev", FakeGh(missing_pulls=True))], ["feat: b (#43)"])

def test_first_release_range_is_the_whole_history(self):
    self.repo.commit("feat: a (#1)"); self.repo.commit("fix: b (#2)"); self.repo.set_origin_main()
    self.assertEqual([c.subject for c in release_range(self.repo.root, None, "HEAD", FakeGh(missing_pulls=True))], ["fix: b (#2)", "feat: a (#1)"])
```

`setUp` creates `self.repo = GitRepo(Path(<temp dir>))`. `FakeGh(missing_pulls=True)` fails on any call other than a pull request lookup, so every squash-only range above also proves that no other API call happened. As built, the suite adds `test_merge_committed_pr_already_on_origin_main_is_kept` and `test_back_merge_whose_branch_carries_a_conflict_resolution_merge_is_dropped` (back-merge ruling), and the final wave adds `test_regression_guard_a_cherry_pick_stays_released_after_a_hotfix_release` (release 1.5.0 with a pick, hotfix 1.5.1, back-merge, cut), `test_regression_guard_a_hotfix_picked_back_to_dev_is_not_released_again`, and guards for a record separator in a body, a non-UTF-8 body, a missing `git` and a malformed `commits/{sha}/pulls` answer.

- [x] **Step 2: Run** `python -m unittest tests.test_release_commits -v`. Expected: the new tests FAIL (`last_tag` not defined), Task 3 tests pass.
- [x] **Step 3: Implement** the three functions as decided above. All git calls go through one private `_git(repo: Path, *args: str) -> str` that raises `ReleaseError("git <args> failed: <last stderr line>")`; output is decoded as UTF-8 with replacement, and an `OSError` (no `git`) becomes `ReleaseError("cannot run git in <repo>: ...")`.
- [x] **Step 4: Run** the suite, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS.
- [x] **Step 5: Commit** `feat(release): compute the release range with back-merge and cherry-pick dedupe`

### Task 5: Version calculation

**Files:**
- Create: `tools/ci_kit/release/version.py`, `tests/test_release_version.py`

**Interfaces:**
- Consumes: `Commit`, `parse_commit` (Task 3), `ReleaseConfig` (Task 2), `ReleaseError`, `NothingToRelease` (Task 1).
- Produces: `Bump = Literal["auto", "patch", "minor", "major"]`, `next_version(last: str | None, commits: Sequence[Commit], config: ReleaseConfig, *, bump: Bump = "auto", version: str | None = None) -> str` returning `X.Y.Z` (no `v`).

Rules (design 5.1 "Version calculation", checked against `build/src/versioning-strategies/default.js`, `build/src/strategies/base.js:buildNewVersion` and `DefaultChangelogNotes` of 17.6.0):
- `last` is `vX.Y.Z` or `X.Y.Z`; anything else → `ReleaseError`.
- Releasable: any commit with `breaking`, or with `type.casefold()` in `config.release_types` (Release Please lists breaking commits of any type, and matches section types case-insensitively), or a parsed commit (`type` not `None`) with `release_as`, whatever its type (measured in Task 6: Release Please keeps a commit with a `Release-As` footer in the changelog). `feature` releases only when it is itself in `release_types`; it is not an alias of `feat` here.
- Auto bump (once the set is releasable): any breaking → major, or minor when major is 0 and `bump_minor_pre_major`; else any commit with `type in ("feat", "feature")` (case-sensitive, as Release Please) → minor; else patch. Lower parts reset.
- `Release-As`: the newest parsed commit (first in the sequence) carrying `release_as` wins; such a commit makes the set releasable by itself. The value must match `(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}` (ASCII digits, no leading zeros; ruling of Task 5) and be greater than `last`, else `ReleaseError`.
- Precedence: `version` (non-empty) > forced `bump` > `Release-As` > auto. A forced bump releases even when nothing is releasable. `version` follows the same pattern as `Release-As` and must be greater than `last`. An existing last tag with leading zeros is still read.
- No `last`: `"0.1.0"` for auto (when releasable) and for any forced bump; `version` and `Release-As` still apply.
- Nothing releasable with `bump="auto"` and no `version`: `NothingToRelease(f"nothing to release since {last}: no breaking commit and no commit of type {', '.join(config.release_types)}")` (`"since the beginning"` when `last is None`).

- [x] **Step 1: Write the failing tests.** Helper `cfg(types=DEFAULT_RELEASE_TYPES, pre_major=True)` builds a `ReleaseConfig("branch", pre_major, types, (), None, MappingProxyType({"contents": "read"}))`; `c(subject, body="")` = `parse_commit("a" * 40, subject, body)`. `Q4J = ("feat", "fix", "deps", "docs", "perf", "refactor")`.

```python
CASES = [  # (name, last, subjects (newest first), config, expected)
    ("fix bumps patch", "v1.2.3", ["fix: a"], cfg(), "1.2.4"),
    ("feat beats fix", "v1.2.3", ["fix: a", "feat: b"], cfg(), "1.3.0"),
    ("breaking bumps major", "v1.2.3", ["feat!: a"], cfg(), "2.0.0"),
    ("pre-major breaking bumps minor", "v0.4.2", ["feat!: a"], cfg(), "0.5.0"),
    ("pre-major breaking without the flag", "v0.4.2", ["feat!: a"], cfg(pre_major=False), "1.0.0"),
    ("pre-major feat stays minor", "v0.4.2", ["feat: a"], cfg(), "0.5.0"),
    ("deps bumps patch", "v1.2.3", ["deps(gradle): a"], cfg(), "1.2.4"),
    ("hidden breaking releases", "v1.2.3", ["docs!: a"], cfg(), "2.0.0"),
    ("footer breaking", "v1.2.3", [("fix: a", "BREAKING CHANGE: b")], cfg(), "2.0.0"),
    ("docs visible in q4j", "v1.2.3", ["docs: a"], cfg(Q4J), "1.2.4"),
    ("feature releases when configured as a type", "v1.2.3", ["feature: a"], cfg((*DEFAULT_RELEASE_TYPES, "feature")), "1.3.0"),
    ("capitalised Feat releases but bumps patch", "v1.2.3", ["Feat: a"], cfg(), "1.2.4"),
    ("release-as", "v1.2.3", [("fix: a", "Release-As: 3.0.0")], cfg(), "3.0.0"),
    ("newest release-as wins", "v1.2.3", [("fix: a", "Release-As: 3.0.0"), ("fix: b", "Release-As: 2.5.0")], cfg(), "3.0.0"),
    ("release-as on a hidden type releases", "v1.2.3", [("docs: a", "Release-As: 3.0.0")], cfg(), "3.0.0"),
    ("first release", None, ["fix: a"], cfg(), "0.1.0"),
    ("first release with breaking", None, ["feat!: a"], cfg(), "0.1.0"),
]
NOTHING = [("v1.2.3", ["docs: a"], cfg()), ("v1.2.3", ["chore: a"], cfg(Q4J)), ("v1.2.3", ["Merge branch 'x'"], cfg()),
           ("v1.2.3", [], cfg()), (None, [], cfg()),
           ("v1.2.3", ["feature: a"], cfg()),  # regression guard: "feature" is not an alias of "feat" (Task 6 differential)
           ("v1.2.3", [("Merge branch 'x'", "Release-As: 3.0.0")], cfg())]  # an unparsed commit cannot carry Release-As

def test_table(self):
    for name, last, subjects, config, expected in CASES:
        with self.subTest(name):
            commits = [c(*s) if isinstance(s, tuple) else c(s) for s in subjects]
            self.assertEqual(next_version(last, commits, config), expected)
def test_nothing_to_release(self):
    for last, subjects, config in NOTHING:
        with self.subTest(last=last, subjects=subjects):
            commits = [c(*s) if isinstance(s, tuple) else c(s) for s in subjects]
            with self.assertRaises(NothingToRelease) as caught:
                next_version(last, commits, config)
            self.assertEqual(caught.exception.exit_code, 3)
            self.assertIn(f"nothing to release since {last or 'the beginning'}", str(caught.exception))
def test_forced_bumps(self):
    self.assertEqual(next_version("v1.2.3", [c("feat: a")], cfg(), bump="patch"), "1.2.4")
    self.assertEqual(next_version("v1.2.3", [], cfg(), bump="minor"), "1.3.0")
    self.assertEqual(next_version("v0.4.2", [c("fix: a")], cfg(), bump="major"), "1.0.0")
    self.assertEqual(next_version(None, [], cfg(), bump="major"), "0.1.0")
    self.assertEqual(next_version("v1.2.3", [c("fix: a", "Release-As: 3.0.0")], cfg(), bump="patch"), "1.2.4")
def test_exact_version_override(self):
    self.assertEqual(next_version("v1.2.3", [], cfg(), version="2.0.0", bump="minor"), "2.0.0")
    self.assertEqual(next_version("v1.2.3", [c("fix: a")], cfg(), version=""), "1.2.4")
def test_invalid_overrides(self):
    for last, commits, kwargs, fragment in (
        ("v1.2.3", [], {"version": "1.2.3"}, "must be greater than the last release 1.2.3"),
        ("v1.2.3", [], {"version": "v2.0.0"}, "must be X.Y.Z"),
        ("v1.2.3", [], {"version": "2.0"}, "must be X.Y.Z"),
        ("v1.2.3", [c("fix: a")], {"bump": "huge"}, "bump must be one of auto, patch, minor, major"),
        ("v1.2", [c("fix: a")], {}, "is not a release tag"),
        ("v1.2.3", [c("fix: a", "Release-As: 3.0")], {}, "Release-As: 3.0 is not X.Y.Z"),
        ("v1.2.3", [c("fix: a", "Release-As: 1.0.0")], {}, "must be greater than the last release 1.2.3"),
    ):
        with self.subTest(kwargs=kwargs, last=last), self.assertRaisesRegex(ReleaseError, re.escape(fragment)) as caught:
            next_version(last, commits, cfg(), **kwargs)
        self.assertNotIsInstance(caught.exception, NothingToRelease)
```

- [x] **Step 2: Run** `python -m unittest tests.test_release_version -v`. Expected: FAIL (module missing).
- [x] **Step 3: Implement** `next_version` (no I/O; versions compared as integer tuples).
- [x] **Step 4: Run** the suite, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS.
- [x] **Step 5: Commit** `feat(release): calculate the next version from conventional commits`

### Task 6: Differential test against release-please 17.6.0

**Files:**
- Create: `tests/release_please_17_versioning.cjs`, `tests/test_release_parity.py`
- Modify: `scripts/run_test_suites.py` (`SUITE_WEIGHTS`, add `"test_release_parity.py": 8`)

**Interfaces:**
- Consumes: `parse_commit` (Task 3), `next_version` (Task 5), `ReleaseConfig` (Task 2).
- Produces: harness CLI `node tests/release_please_17_versioning.cjs RELEASE_PLEASE_ROOT CASES_JSON` printing one JSON array `[{"id": str, "version": str | null}]`.

Harness (mirrors `tests/release_please_17_contract.cjs`: checks `package.json` version is `17.6.0` and loads files from `build/src/`): for each case `{id, last, bumpMinorPreMajor, types, sections, messages}` plus an optional `prBodies` (one pull request body per message, added in Task 9a and read by release-please as `commit.pullRequest.body`) it builds raw commits `{sha, message, files: []}` (newest first), runs `parseConventionalCommits` (`build/src/commit.js`), computes `new DefaultVersioningStrategy({bumpMinorPreMajor}).bump(Version.parse(last), commits)` (`build/src/versioning-strategies/default.js`, `build/src/version.js`) and the release decision of `BaseStrategy.buildReleasePullRequest`: no parsed commits → `null`; otherwise `await new DefaultChangelogNotes().buildNotes(commits, {owner: "acme", repository: "widget", version, currentTag: "v" + version, changelogSections: sections, commits: []})` and `null` when `notes.split("\n").length <= 1` (`BaseStrategy.changelogEmpty`).

Case generator `parity_cases() -> list[dict]` in the test module:
- `TYPES = ["feat", "feature", "Feat", "fix", "deps(gradle)", "chore", "chore(deps)", "docs", "perf", "refactor", "revert", "ci", "test", "build", "style"]`; each in four forms: `"{t}: a"`, `"{t}!: a"`, `"{t}: a\n\nBREAKING CHANGE: b"`, `"{t}: a\n\nBREAKING-CHANGE: b"` (60), plus `"Merge branch 'x'"`, `"fix: a\n\nRelease-As: 3.0.0"`, `"docs: a\n\nRelease-As: 3.0.0"`, and (ruling of Task 6, so the engine's guard rests on a run) `"Merge branch 'x'\n\nRelease-As: 3.0.0"` and `"wip: a\n\nRelease-As: 3.0.0"` → 65 one-commit sets; all 64 ordered pairs of `["feat: a", "fix: a", "docs: a", "docs!: a", "chore: a", "deps(gradle): a", "Merge branch 'x'", "fix: a\n\nRelease-As: 3.0.0"]`; and the empty set → 130 sets. Task 9a adds 9 one-commit sets with a pull request body (`OVERRIDE_SETS`: an override into `feat`, into a breaking change by `!` and by footer, into `fix`, a `feat` lowered to `docs`, an empty block, two blocks of two messages each (one with a breaking footer), and a body that only mentions a conventional message in prose).
- × `last` in `("0.4.2", "1.2.3")` × `bumpMinorPreMajor` in `(True, False)` × release types in `(DEFAULT_RELEASE_TYPES, Q4J)` → 1040 cases, plus 72 override cases → **1112 cases**. `sections` = one `{type, section: type}` per release type plus `{type, section: type, hidden: true}` for each of `chore docs style refactor test build ci deps perf revert feat fix` not in the release types.
- Python side of each case: `next_version("v" + last, [parse_commit(f"{i:040x}", subject, body) ...], config)`, each commit first passed through `commit_override`/`apply_override` when the case has a body, `None` on `NothingToRelease`.

- [x] **Step 1: Write the failing test** `ReleasePleaseParityTests` with `setUpClass` doing the `npm install --prefix <tmp> --no-package-lock --ignore-scripts release-please@17.6.0` exactly as `tests/test_release_notes_config.py` lines 160-183; skip when `node`/`npm` is missing **only if** `os.environ.get("GITHUB_ACTIONS") != "true"`, otherwise `self.fail`.

```python
def test_generator_size(self):
    self.assertEqual(len(parity_cases()), 1112)
def test_version_py_matches_release_please(self):
    expected = {row["id"]: row["version"] for row in run_harness(cases)}
    mismatches = [(case["id"], expected[case["id"]], ours(case)) for case in cases if expected[case["id"]] != ours(case)]
    self.assertEqual(mismatches[:20], [])
    self.assertEqual(len(expected), 1112)
```

- [x] **Step 2: Run** `python -m unittest tests.test_release_parity -v`. Expected: FAIL (harness file missing) — or, if written first, mismatches listed; every mismatch is a bug in Task 3/5 code unless it is one of the Global Constraints' "not ported" items, which the generator must not produce. Fix the engine, never the expectation. As run: the first run had 12 mismatches of 1024; two engine fixes (`feature` is not an alias of `feat` for releasing; a `Release-As` commit of a conventional type releases whatever its type) and the two Task 5 expectations that release-please refuted were changed to its answers.
- [x] **Step 3: Implement** the harness and the generator; add the `SUITE_WEIGHTS` entry.
- [x] **Step 4: Run** `python -m unittest tests.test_release_parity -v` (needs Node 24 and network for `npm`), `python scripts/run_test_suites.py --list-shards 4`, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: 1112 cases (1024 when this task was first run), no mismatch; shard listing contains `test_release_parity.py` once.
- [x] **Step 5: Commit** `test(release): prove version parity with release-please 17.6.0`

### Task 7: Version files and updater goldens

**Files:**
- Create: `tools/ci_kit/release/files.py`, `tests/test_release_files.py`
- Create: `tests/fixtures/release-version-files/archgate-0.4.0/`, `tests/fixtures/release-version-files/q4j-0.17.0/` (each: `config.json`, `before/<path>.golden`, `after/<path>.golden`)
- Modify: `tests/fixtures/README.md` (append a "Release version file fixtures" section)

**Interfaces:**
- Consumes: `ReleaseConfig`, `VersionFile` (Task 2), `ReleaseError` (Task 1), `GitRepo` (Task 1).
- Produces: `update_version_files(repo: Path, config: ReleaseConfig, version: str) -> list[Path]` (sorted repository-relative paths whose content changed), `check_version_files(repo: Path, config: ReleaseConfig, version: str) -> list[str]`.

Decisions (design section 7 left these to the builder):
- Candidates are `git ls-files -z` of `repo` (tracked files only). Glob: `**/` at the start of a segment matches zero or more directories, a final `**` segment matches every file below (as minimatch, which release-please 17.6.0 uses for `extra-files`, reads it; final wave), a `**` inside a segment is two `*`, `*` and `?` never cross `/`, everything else literal; a path without glob characters must be tracked. A tracked symlink → `ReleaseError`.
- An entry matching nothing → `ReleaseError("version file pattern <path> matched no tracked file")`. An `annotated` entry whose matched files contain no `x-release-please-version` / `x-release-please-start-version` marker at all → `ReleaseError("version file pattern <path> has no x-release-please marker")`.
- `plain`: the file must hold a single `X.Y.Z` line (optionally ending in `\n` or `\r\n`), else `ReleaseError("<path>: a plain version file must hold a single X.Y.Z line")` from both functions; content becomes `f"{version}\n"`, what release-please's `DefaultUpdater` writes (final wave).
- Two phases: every entry is resolved and every new content computed before any file is written, so a failing entry leaves the working tree untouched (Task 7 review). Every failure, I/O included, is a `ReleaseError`.
- `annotated`: port of `build/src/updaters/generic.js` `updateContent` restricted to the `version` scope: per line, if `x-release-please-(major|minor|patch|version-date|version|date)` matches, replace the first `(\d+)\.(\d+)\.(\d+)(-[\w.]+)?(\+[-\w.]+)?` (ASCII) with `version`; inside a block (opened by a line matching `x-release-please-start-(…same scopes…)`, the opening line itself untouched) replace on every line including the one matching `x-release-please-end`, which closes the block; an unterminated block runs to end of file. Any scope other than `version` → `ReleaseError("<path>:<line>: unsupported marker x-release-please-<scope>")`. Line endings are preserved (Release Please would rewrite CRLF to LF; no fleet file has CRLF — unverified, check with `git ls-files --eol | grep crlf` in each repository at capture time).
- `check_version_files` problems, sorted by path then line: `"<path>: expected <version>, found <version in the file>"` for `plain`, and `"<path>: expected <version> ending in a single LF"` when only the line ending differs (the check reports exactly what the update would change); `"<path>:<line>: expected <version>, found <first semver on that line>"` for `annotated`. `version` must match `[0-9]+\.[0-9]+\.[0-9]+` (ASCII) in both functions.

Golden capture (read-only, from local clones of the public repositories): `before/<p>.golden` = `git show <tag>^1:<p>`, `after/<p>.golden` = `git show <tag>:<p>`; the test strips the `.golden` suffix (ruling of Task 7: verbatim third-party Markdown with relative links cannot pass this repository's link check under its own name).
- `archgate-0.4.0` (tag `v0.4.0`, Release Please commit `chore(main): release 0.4.0 (#65)`): `version.txt` (plain), `README.md`, `docs/configuration.md` (annotated). `config.json` = `{"version": "0.4.0", "version_files": [{"path": "version.txt", "kind": "plain"}, {"path": "README.md", "kind": "annotated"}, {"path": "docs/configuration.md", "kind": "annotated"}]}`.
- `q4j-0.17.0` (tag `v0.17.0`, `chore(main): release 0.17.0 (#904)`, 36 README files changed): the four `extra-files` patterns of q4j's `.github/release-please/config.json` (`common-utils/**/README.md`, `data-utils/**/README.md`, `integrations/**/README.md`, `testng-extensions/README.md`) as `annotated` entries, and one file per pattern: `common-utils/jackson/json/README.md` (nested), `data-utils/nosql/redis/README.md`, the first `integrations/**/README.md` listed by `git show --stat v0.17.0`, `testng-extensions/README.md`. As captured, every golden file is changed by its release (the fixtures README says so); lines without a marker outside a block stay byte-identical inside the changed files.

- [x] **Step 1: Write the failing tests:**

```python
def write(self, files: dict[str, str]) -> Path:   # helper: GitRepo with these files committed, returns its root
    repo = GitRepo(Path(self.tmp)); repo.commit("init", files=files); return repo.root

def test_plain_file_is_rewritten(self):
    for before in ("0.3.0\n", "0.3.0"):
        with self.subTest(before=before):
            root = self.write({"version.txt": before})
            self.assertEqual(update_version_files(root, cfg(("version.txt", "plain")), "0.4.0"), [Path("version.txt")])
            self.assertEqual((root / "version.txt").read_text(), "0.4.0\n")

def test_inline_marker_replaces_the_first_semver(self):
    root = self.write({"a.md": "a 1.2.3 b 2.3.4 # x-release-please-version\n", "b.md": "v1.2.3-rc.1+b7 x-release-please-version"})
    update_version_files(root, cfg(("a.md", "annotated"), ("b.md", "annotated")), "1.4.0")
    self.assertEqual((root / "a.md").read_text(), "a 1.4.0 b 2.3.4 # x-release-please-version\n")
    self.assertEqual((root / "b.md").read_text(), "v1.4.0 x-release-please-version")

def test_block_markers(self):
    before = "<!-- x-release-please-start-version -->\nlib:1.2.3\nnone\nend 1.2.3 <!-- x-release-please-end -->\nafter 1.2.3\n"
    after = "<!-- x-release-please-start-version -->\nlib:1.4.0\nnone\nend 1.4.0 <!-- x-release-please-end -->\nafter 1.2.3\n"
    root = self.write({"README.md": before})
    update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")
    self.assertEqual((root / "README.md").read_text(), after)

def test_unterminated_block_runs_to_the_end(self):
    root = self.write({"README.md": "x-release-please-start-version\na 1.2.3\nb 1.2.3\n"})
    update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")
    self.assertEqual((root / "README.md").read_text(), "x-release-please-start-version\na 1.4.0\nb 1.4.0\n")

def test_crlf_is_preserved(self):
    root = self.write({"README.md": "v 1.2.3 x-release-please-version\r\n"})
    update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")
    self.assertEqual((root / "README.md").read_bytes(), b"v 1.4.0 x-release-please-version\r\n")

def test_globs(self):
    marked = "v 1.2.3 x-release-please-version\n"
    files = {p: marked for p in ("README.md", "common-utils/core/README.md", "common-utils/jackson/json/README.md", "docs/README.md", "docs/a/b.md")}
    for pattern, expected in (
        ("common-utils/**/README.md", [Path("common-utils/core/README.md"), Path("common-utils/jackson/json/README.md")]),
        ("**/README.md", [Path("README.md"), Path("common-utils/core/README.md"), Path("common-utils/jackson/json/README.md"), Path("docs/README.md")]),
        ("docs/*.md", [Path("docs/README.md")]),
        ("docs/**", [Path("docs/README.md"), Path("docs/a/b.md")]),
        ("**", sorted(Path(p) for p in files)),
    ):
        with self.subTest(pattern=pattern):
            root = self.write(files)
            self.assertEqual(update_version_files(root, cfg((pattern, "annotated")), "1.4.0"), expected)

def test_untracked_files_are_ignored_and_symlinks_refused(self):
    root = self.write({"docs/README.md": "v 1.2.3 x-release-please-version\n"})
    (root / "docs/extra.md").write_text("v 1.2.3 x-release-please-version\n")
    self.assertEqual(update_version_files(root, cfg(("docs/*.md", "annotated")), "1.4.0"), [Path("docs/README.md")])
    self.assertEqual((root / "docs/extra.md").read_text(), "v 1.2.3 x-release-please-version\n")
    (root / "link.md").symlink_to(root / "docs/README.md"); GitRepo(root).commit("link")
    with self.assertRaisesRegex(ReleaseError, "link.md"):
        update_version_files(root, cfg(("link.md", "annotated")), "1.5.0")

def test_unsupported_markers_are_refused(self):
    for line in ("v 1 x-release-please-major", "x-release-please-start-minor"):
        with self.subTest(line=line):
            root = self.write({"README.md": f"title\n{line}\n"})
            with self.assertRaisesRegex(ReleaseError, r"^README\.md:2: unsupported marker x-release-please-"):
                update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")

def test_patterns_that_match_nothing_or_no_marker_fail(self):
    root = self.write({"README.md": "no marker 1.2.3\n"})
    with self.assertRaisesRegex(ReleaseError, r"version file pattern docs/\*\*/\*\.md matched no tracked file"):
        update_version_files(root, cfg(("docs/**/*.md", "annotated")), "1.4.0")
    with self.assertRaisesRegex(ReleaseError, r"version file pattern README\.md has no x-release-please marker"):
        update_version_files(root, cfg(("README.md", "annotated")), "1.4.0")

def test_missing_plain_file_fails(self):
    root = self.write({"README.md": "x\n"})
    with self.assertRaisesRegex(ReleaseError, r"version file pattern version\.txt matched no tracked file"):
        update_version_files(root, cfg(("version.txt", "plain")), "1.4.0")

def test_second_run_is_a_fixed_point(self):
    root = self.write({"version.txt": "0.3.0\n", "README.md": "v 0.3.0 x-release-please-version\n"})
    config = cfg(("version.txt", "plain"), ("README.md", "annotated"))
    update_version_files(root, config, "0.4.0")
    snapshot = {p: (root / p).read_bytes() for p in ("version.txt", "README.md")}
    self.assertEqual(update_version_files(root, config, "0.4.0"), [])
    self.assertEqual({p: (root / p).read_bytes() for p in snapshot}, snapshot)

def test_check_reports_each_stale_place(self):
    root = self.write({"version.txt": "0.3.0\n", "README.md": "a\nb\nlib 0.3.0 x-release-please-version\n"})
    config = cfg(("version.txt", "plain"), ("README.md", "annotated"))
    self.assertEqual(check_version_files(root, config, "0.4.0"),
                     ["README.md:3: expected 0.4.0, found 0.3.0", "version.txt: expected 0.4.0, found 0.3.0"])
    update_version_files(root, config, "0.4.0")
    self.assertEqual(check_version_files(root, config, "0.4.0"), [])

def test_invalid_version_is_refused(self):
    root = self.write({"version.txt": "0.3.0\n"})
    for function in (update_version_files, check_version_files):
        with self.subTest(function=function.__name__), self.assertRaisesRegex(ReleaseError, "must be X.Y.Z"):
            function(root, cfg(("version.txt", "plain")), "v0.4.0")

def test_release_please_goldens(self):
    for name in ("archgate-0.4.0", "q4j-0.17.0"):
        with self.subTest(name):
            golden = FIXTURES / "release-version-files" / name
            spec = json.loads((golden / "config.json").read_text())
            before = {p.relative_to(golden / "before").as_posix().removesuffix(".golden"): p.read_text() for p in (golden / "before").rglob("*") if p.is_file()}
            root = self.write(before)
            config = cfg(*((entry["path"], entry["kind"]) for entry in spec["version_files"]))
            changed = update_version_files(root, config, spec["version"])
            after = {p.relative_to(golden / "after").as_posix().removesuffix(".golden"): p.read_text() for p in (golden / "after").rglob("*") if p.is_file()}
            self.assertEqual({path: (root / path).read_text() for path in after}, after)
            self.assertEqual(changed, sorted(Path(p) for p in after if after[p] != before[p]))
            self.assertEqual(check_version_files(root, config, spec["version"]), [])
```

Helper `cfg(*entries)` = `ReleaseConfig("branch", True, DEFAULT_RELEASE_TYPES, tuple(VersionFile(p, k) for p, k in entries), None, MappingProxyType({"contents": "read"}))`.

- [x] **Step 2: Run** `python -m unittest tests.test_release_files -v`. Expected: FAIL (module missing).
- [x] **Step 3: Implement** `files.py`; capture the goldens; append provenance (repository, tag, release commit subject, capture date, "files copied verbatim, no edits") to `tests/fixtures/README.md`.
- [x] **Step 4: Run** the suite, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS. Copied files are never edited: if one fails `git diff --check` (trailing whitespace), pick another file of the same pattern.
- [x] **Step 5: Commit** `feat(release): update plain and annotated version files`

### Task 8: Renderer `--render-release`

**Files:**
- Modify: `scripts/enrich_release_notes.py`: constants block (lines 13-51, add `RELEASE_MARKER_PATTERN`), `rendered_notes_of` (lines 824-830), new section after `render_changelog` (line ~857), new functions after `_source_prs` (line ~1213), `main` (lines 1420-1470)
- Modify: `modules/release/template/.github/scripts/enrich_release_notes.py.jinja` (byte-identical copy)
- Create: `tests/test_release_render.py`

**Interfaces:**
- Consumes: `commits.json` in the `to_render_json` shape (Task 3). Existing: `Entry`, `make_entry`, `render_notes`, `pull_link`, `_version_ranges`, `_source_prs(repository, numbers, *, strict=False)`, `_neutralize` (via `render_notes`), `EnrichmentError`, `REPOSITORY_PATTERN`, `SHA_PATTERN`, `NOTES_MARKER`.
- Produces (module-level in the script):
  - `RELEASE_MARKER_PATTERN = re.compile(r"<!-- project-toolkit:release-notes v2(?: source=(?P<source>[0-9a-f]{40}))? -->")`
  - `release_marker(source_sha: str) -> str`
  - `release_heading(repository: str, version: str, previous_tag: str | None, date: str) -> str`
  - `release_entries(commits: Sequence[Mapping[str, object]], sources: Mapping[int, Mapping[str, object]]) -> tuple[list[Entry], list[tuple[str | None, bool, str]]]`
  - `render_release(*, repository: str, version: str, previous_tag: str | None, date: str, commits: Sequence[Mapping[str, object]], sources: Mapping[int, Mapping[str, object]], source_sha: str) -> tuple[str, str]` → `(heading, notes)`; `notes` starts with `release_marker(source_sha)`.
  - `write_release_section(changelog: str, heading: str, notes: str) -> str`
  - `top_section_info(changelog_text: str) -> tuple[str, str | None] | None`
  - `load_release_commits(path: Path) -> list[dict[str, object]]`
  - CLI: `--render-release` with `--repository --version --previous-tag --date --commits --changelog --notes-out --source-sha` (all required except `--previous-tag`).
  - `cli() -> None`: the body of today's `if __name__ == "__main__":` block (calls `main()`, turns `EnrichmentError` into `SystemExit(f"enrich_release_notes: {error}")`); the `__main__` block becomes `cli()`.

Decisions:
- One `Entry` per distinct `pr` (newest commit first wins its subject; `breaking` is true if any of its commits is breaking; `footer` = the union of their `breaking_notes`, in order). With a source: `make_entry(pr, source, fallback_type=commit["type"].casefold() if commit["type"] else None)`; without one (fetch failed or not a PR): `make_entry(pr, {"title": <subject without the trailing " (#N)">})`. Then `entry.breaking` and `entry.footer` are set **from the commit** (design 5.1), overriding the PR title's `!`.
- A commit without `pr` → one unattributed tuple `(type.casefold() or None, breaking, text)`: `text` = `"; ".join(breaking_notes)` when breaking with notes, else `**scope:** summary` / `summary` for a conventional subject, else the subject as is. `render_notes` neutralizes it.
- `notes = render_notes(...)` then the leading `NOTES_MARKER` is replaced by `release_marker(source_sha)` (`render_notes` is untouched; it always starts with the marker).
- `write_release_section`: section = `heading + "\n\n" + notes`. Empty or whitespace-only changelog → `"# Changelog\n\n" + section + "\n"`. No `##` heading (per `_version_ranges`, which skips fenced lines) → `text.rstrip("\n") + "\n\n" + section + "\n"`. Top heading's version (`^##[ \t]+\[?(\d+\.\d+\.\d+)\]?`) equals the new heading's → the top range is replaced by `section + ("\n\n" if more follows else "\n")`; otherwise the section is inserted at the top range's start followed by `"\n\n"`. Everything else is preserved byte for byte.
- `top_section_info`: `None` when there is no `##` heading or the first one has no `X.Y.Z`; otherwise `(version, source)` where `source` is the `source=` of `RELEASE_MARKER_PATTERN` on the first non-empty line after the heading, or `None`.
- `rendered_notes_of` accepts both markers (`RELEASE_MARKER_PATTERN.fullmatch` on the first line) so a new-flow section is recognised as rendered.
- CLI validation (each an `EnrichmentError`, so `main`'s wrapper prints `enrich_release_notes: <message>` and exits non-zero): repository `REPOSITORY_PATTERN`; version `^\d+\.\d+\.\d+$`; previous tag `^v\d+\.\d+\.\d+$`; date `^\d{4}-\d{2}-\d{2}$` and a real date (`datetime.date.fromisoformat`); source SHA `SHA_PATTERN`; `commits.json` a list of objects with exactly the seven keys and types (`sha` 40-hex, `subject` str, `type`/`scope` str or null, `breaking` bool, `breaking_notes` list of str, `pr` positive int or null). Sources come from `_source_prs(repository, prs, strict=False)`. Writes the changelog with `newline="\n"` and `notes-out` = `heading + "\n\n" + notes + "\n"`.

- [x] **Step 1: Write the failing tests** (`REPO = "acme/widget"`, `SHA = "a" * 40`; `commit(...)` builds one `commits.json` row):

```python
REPO, SHA = "acme/widget", "a" * 40
H = notes.release_heading(REPO, "1.5.0", "v1.4.0", "2026-12-07")
N = notes.release_marker(SHA) + "\n**At a glance:** 1 fixed\n\n### 🐛 Fixed\n\n- x"
OLD = "# Changelog\n\n## [1.4.0](https://github.com/acme/widget/compare/v1.3.0...v1.4.0) (2026-11-01)\n\nold\n"
OLDER = OLD[len("# Changelog\n\n"):]

def commit(sha, subject, type_, scope, pr, breaking=False, notes_=()):
    return {"sha": sha, "subject": subject, "type": type_, "scope": scope, "breaking": breaking, "breaking_notes": list(notes_), "pr": pr}

def render(commits, sources=None):
    return notes.render_release(repository=REPO, version="1.5.0", previous_tag="v1.4.0", date="2026-12-07",
                                commits=commits, sources=sources or {}, source_sha=SHA)

def test_heading_forms(self):
    self.assertEqual(H, "## [1.5.0](https://github.com/acme/widget/compare/v1.4.0...v1.5.0) (2026-12-07)")
    self.assertEqual(notes.release_heading(REPO, "0.1.0", None, "2026-12-07"), "## 0.1.0 (2026-12-07)")

def test_marker_carries_the_source(self):
    self.assertEqual(notes.release_marker(SHA), f"<!-- project-toolkit:release-notes v2 source={SHA} -->")
    with self.assertRaises(notes.EnrichmentError):
        notes.release_marker("abc")

def test_render_maps_commits_to_entries(self):
    commits = [commit("b" * 40, "feat(api): add search (#12)", "feat", "api", 12),
               commit("c" * 40, "docs: tidy (#13)", "docs", None, 13),
               commit("d" * 40, "fix: hand-made hotfix", "fix", None, None)]
    sources = {12: {"number": 12, "title": "feat(api): add search", "body": "## Release note\nSearch is here.", "labels": [], "merged_at": "2026-12-01T00:00:00Z"}}
    heading, rendered = render(commits, sources)
    self.assertEqual(heading, H)
    self.assertTrue(rendered.startswith(notes.release_marker(SHA) + "\n**At a glance:** 1 new · 1 fixed · 1 internal"))
    self.assertIn("- **api:** add search — Search is here. ([#12](https://github.com/acme/widget/pull/12))", rendered)
    self.assertIn("### 🐛 Fixed\n\n- hand-made hotfix", rendered)
    self.assertIn("[#13](https://github.com/acme/widget/pull/13)", rendered.split("<details>")[1])

def test_type_falls_back_to_the_commit_when_the_title_is_not_conventional(self):
    _, rendered = render([commit("b" * 40, "feat: add search (#12)", "feat", None, 12)],
                         {12: {"number": 12, "title": "Add search", "body": "", "labels": [], "merged_at": ""}})
    self.assertIn("### ✨ New\n\n- Add search ([#12]", rendered)

def test_breaking_comes_from_the_commit(self):
    _, rendered = render([commit("b" * 40, "feat: x (#12)", "feat", None, 12, True, ["the API moved"])],
                         {12: {"number": 12, "title": "feat: x", "body": "", "labels": [], "merged_at": ""}})
    self.assertIn("### ⚠️ Breaking changes", rendered)
    self.assertIn("the API moved", rendered)
    _, rendered = render([commit("b" * 40, "feat: x (#12)", "feat", None, 12)],
                         {12: {"number": 12, "title": "feat!: x", "body": "", "labels": [], "merged_at": ""}})
    self.assertNotIn("Breaking changes", rendered)

def test_one_entry_per_pull_request(self):
    _, rendered = render([commit("b" * 40, "fix: x (#12)", "fix", None, 12), commit("c" * 40, "fix: x (#12)", "fix", None, 12)])
    self.assertEqual(rendered.count("/pull/12)"), 1)

def test_unattributed_commit_text_is_neutralized(self):
    heading, rendered = render([commit("b" * 40, "fix: x <!-- y", "fix", None, None),
                                commit("c" * 40, "fix: a ## 9.9.9", "fix", None, None)])
    self.assertIn("x &lt;!-- y", rendered)
    self.assertNotIn("<!-- y", rendered)
    written = notes.write_release_section("", heading, rendered)
    self.assertEqual(notes.top_section_info(written), ("1.5.0", SHA))
    self.assertFalse(any(line.startswith("## 9.9.9") for line in written.split("\n")))

def test_write_into_an_empty_changelog(self):
    self.assertEqual(notes.write_release_section("", H, N), f"# Changelog\n\n{H}\n\n{N}\n")

def test_write_without_a_version_heading(self):
    self.assertEqual(notes.write_release_section("# Changelog\n", H, N), f"# Changelog\n\n{H}\n\n{N}\n")

def test_insert_above_the_previous_version(self):
    self.assertEqual(notes.write_release_section(OLD, H, N), f"# Changelog\n\n{H}\n\n{N}\n\n" + OLDER)

def test_same_version_is_replaced_and_is_a_fixed_point(self):
    once = notes.write_release_section(OLD, H, N)
    self.assertEqual(notes.write_release_section(once, H, N), once)

def test_same_version_on_a_later_date_replaces_the_section(self):
    later = H.replace("2026-12-07", "2026-12-08")
    result = notes.write_release_section(notes.write_release_section(OLD, H, N), later, N)
    self.assertEqual(result, f"# Changelog\n\n{later}\n\n{N}\n\n" + OLDER)

def test_fenced_heading_in_the_preamble_is_not_a_version(self):
    preamble = "# Changelog\n\n```\n## 9.9.9\n```\n\n"
    self.assertEqual(notes.write_release_section(preamble + OLDER, H, N), preamble + f"{H}\n\n{N}\n\n" + OLDER)

def test_top_section_info(self):
    self.assertEqual(notes.top_section_info(notes.write_release_section(OLD, H, N)), ("1.5.0", SHA))
    self.assertEqual(notes.top_section_info(OLD.replace("old\n", notes.NOTES_MARKER + "\n")), ("1.4.0", None))
    self.assertIsNone(notes.top_section_info("# Changelog\n"))
    self.assertIsNone(notes.top_section_info("## Changelog\n"))

def test_rendered_notes_of_accepts_both_markers(self):
    self.assertEqual(notes.rendered_notes_of(f"{H}\n\n{N}\n"), N)
    legacy = N.replace(notes.release_marker(SHA), notes.NOTES_MARKER)
    self.assertEqual(notes.rendered_notes_of(f"{H}\n\n{legacy}\n"), legacy)

def run_cli(self, *extra: str) -> None:   # helper: writes commits.json / CHANGELOG.md in self.tmp, patches _gh_json, calls main()
    argv = ["enrich_release_notes.py", "--render-release", "--repository", REPO, "--version", "1.5.0", "--date", "2026-12-07",
            "--commits", str(self.commits), "--changelog", str(self.changelog), "--notes-out", str(self.notes_out), *extra]
    with mock.patch.object(sys, "argv", argv), mock.patch.object(notes, "_gh_json", side_effect=self.fake_pull):
        notes.main()

def test_cli_end_to_end_is_a_fixed_point(self):
    self.run_cli("--previous-tag", "v1.4.0", "--source-sha", SHA)
    first = self.changelog.read_bytes()
    self.run_cli("--previous-tag", "v1.4.0", "--source-sha", SHA)
    self.assertEqual(self.changelog.read_bytes(), first)
    heading, rendered = render(self.commit_rows, {12: self.source_12})
    self.assertEqual(self.notes_out.read_text(), f"{heading}\n\n{rendered}\n")
    self.assertEqual(first.decode(), f"# Changelog\n\n{heading}\n\n{rendered}\n\n" + OLDER)

def test_cli_first_release_omits_the_previous_tag(self):
    self.run_cli("--source-sha", SHA)
    self.assertTrue(self.notes_out.read_text().startswith("## 1.5.0 (2026-12-07)\n\n"))

def test_cli_rejects_bad_input(self):
    for extra in (("--version", "1.5"), ("--previous-tag", "1.4.0"), ("--date", "2026-13-01"), ("--source-sha", "abc")):
        with self.subTest(extra=extra), self.assertRaisesRegex(SystemExit, "^enrich_release_notes: "):
            self.run_cli_main_wrapper("--source-sha", SHA, *extra)   # later flags win in argparse
    for payload in ({}, [{k: v for k, v in self.commit_rows[0].items() if k != "pr"}]):
        self.commits.write_text(json.dumps(payload))
        with self.subTest(payload=payload), self.assertRaisesRegex(SystemExit, "^enrich_release_notes: "):
            self.run_cli_main_wrapper("--source-sha", SHA)
    with self.assertRaises(SystemExit) as caught:
        self.run_cli()
    self.assertEqual(caught.exception.code, 2)

def test_script_has_no_jinja_delimiters(self):
    source = (ROOT / "scripts/enrich_release_notes.py").read_text(encoding="utf-8")
    for delimiter in ("{{", "{%", "{#"):
        self.assertNotIn(delimiter, source)
```

`setUp` writes `self.commits` (rows: `commit("b" * 40, "feat(api): add search (#12)", "feat", "api", 12)`), `self.changelog` = `OLD`, `self.notes_out`; `self.source_12` is a `PrepareTests._pull(12, title="feat(api): add search")`-shaped payload and `fake_pull(arguments)` returns it for `["api", "repos/acme/widget/pulls/12"]`. `run_cli_main_wrapper(*extra)` runs `main()` the way the script's `if __name__ == "__main__"` block does (catching `EnrichmentError` into `SystemExit(f"enrich_release_notes: {error}")`); extract that block into `def cli() -> None` in the script so the test calls it.

- [x] **Step 2: Run** `python -m unittest tests.test_release_render -v`. Expected: FAIL (`AttributeError: module 'enrich_release_notes' has no attribute 'release_heading'`).
- [x] **Step 3: Implement** the functions and the CLI branch in `main` (checked before `--prepare`; `--prepare`, `--sync-releases` and the `--changelog --pull-requests` path stay unchanged). Copy the script to the `.jinja` file.
- [x] **Step 4: Run** `python -m unittest tests.test_release_render tests.test_enrich_release_notes tests.test_pr_contract tests.test_release_notes_config -v` (existing goldens and `test_generated_helper_is_byte_identical_and_renders_through_jinja` stay green), `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS.
- [x] **Step 5: Commit** `feat(release): render a release section from the engine's commit list`

### Task 9a (added during execution): honour `BEGIN_COMMIT_OVERRIDE` from the pull request body

Why: the replay of Task 9 found q4j `v0.14.1 → v0.15.0`, inside the repository's last ten transitions, explained only by this Release Please feature, so design 5.9 item 1 required the port. Committed before Task 9.

**Files:**
- Modify: `tools/ci_kit/release/commits.py`, `tests/test_release_commits.py`, `tests/release_test_support.py` (`missing_pulls`)
- Modify: `tests/release_please_17_versioning.cjs`, `tests/test_release_parity.py` (`prBodies`, `OVERRIDE_SETS`)

**Interfaces:**
- Produces: `commit_override(pr_body: str | None) -> str | None`, `apply_override(commit: Commit, override: str) -> list[Commit]`, `merged_shas(sha: str, body: str) -> set[str]`, `pull_request_override(pull: Any, number: int, shas: set[str]) -> str | None`, `resolve_commit(sha, parents, subject, body, gh, pulls_by_number) -> list[Commit]` (a first-parent commit as Release Please sees it; `pulls_by_number` caches pull requests across one range).

Decisions as built (the rulings of Task 9a and the final wave included):
- Extraction: the text between the first line that holds only `BEGIN_COMMIT_OVERRIDE` and the next line that holds only `END_COMMIT_OVERRIDE` (whitespace around a marker allowed, CRLF works), trimmed with JavaScript's whitespace set as release-please trims it; `None` for no block or an empty one. A marker inside a line or in prose is not a marker (deliberate difference from Release Please); a begin line without an end line raises `ReleaseError`.
- Application: the block replaces the commit's message; several conventional messages in one block are split as release-please's `splitMessages` splits them, one `Commit` per message, each keeping the original SHA. A `(#N)` in an overriding subject wins; without one, the entry keeps the commit's number.
- Binding: one `GET repos/{repository}/pulls/N` per distinct number in a range (a 404 is cached as "no pull request"; any other failure propagates); a merge-committed PR reuses its `commits/{sha}/pulls` answer. The override counts only when the pull request is merged and its `merge_commit_sha` is the commit's SHA or the 40-character SHA of the commit's cherry-pick trailer. `BEGIN_NESTED_COMMIT` inside the block raises `ReleaseError`.
- Visibility (final wave): every applied override writes `::notice::commit <sha12> is released as the commit override in the body of pull request #N` to stderr.
- Order in `release_range`: resolve merges, apply overrides, drop generated, dedupe.

- [x] **Step 1: Write the failing tests:** extraction (`CommitOverrideTest`), application (`ApplyOverrideTest`), and in `ReleaseRangeTest` the q4j shape (`test(selenide): tidy (#869)` overridden to a breaking `feat`), a 404 lookup, a failing lookup, an open PR, a PR merged as another commit, a cherry-pick keeping the original PR's override, a nested commit, a merge-committed PR reusing its body, and from the final wave the notice, a prose mention, a missing end line and an abbreviated trailer.
- [x] **Step 2: Run** `python -m unittest tests.test_release_commits -v`. Expected: FAIL.
- [x] **Step 3: Implement** the helpers and the parity extension (`prBodies`, 9 override sets, 1112 cases).
- [x] **Step 4: Run** `python -m unittest tests.test_release_commits tests.test_release_parity -v`, `python scripts/validate.py --static --skip-suites`, `git diff --check`. Expected: PASS, zero parity mismatches.
- [x] **Step 5: Commit** `feat(release): honour BEGIN_COMMIT_OVERRIDE from the pull request body`

### Task 9: Replay over real history and classification of misses

**Files:**
- Create: `scripts/capture_release_fixtures.py`, `tests/test_release_replay.py`
- Create: `tests/fixtures/release-history/<repository>.json` (12 files), `tests/fixtures/release-history/exclusions.json`
- Modify: `tests/fixtures/README.md` (append "Release history fixtures")

**Interfaces:**
- Consumes: `parse_commit`, `is_generated`, `TAG_PATTERN` (Task 3), `next_version` (Task 5), `ReleaseConfig` (Task 2), `Gh` (Task 1) in the replay test; the capture script uses `TAG_PATTERN`, `previous_tag`, `release_range`, `resolve_commit` (Task 9a), `to_render_json` and, since the final wave, the engine's log reader `_log_records`.
- Produces: `scripts/capture_release_fixtures.py history --repository O/R --clone DIR --out FILE [--tag-pattern REGEX] [--captured YYYY-MM-DD]` and (used in Task 10) `notes --repository O/R --clone DIR --tag vX.Y.Z --out DIR [--with-rendered]`; pure helpers `sanitize_body(body: str) -> str` and `release_config_at(clone: Path, ref: str) -> dict` tested in the suite. The script inserts `tools/` into `sys.path` like `scripts/verify_ci_gate.py` line 16, only reads (`git`, `gh api` GET), and writes only under `--out`.

Fixture format (one file per repository, name = repository name):

```json
{"repository": "quokkify/ci-kit", "captured": "YYYY-MM-DD", "tag_pattern": "^v\\d+\\.\\d+\\.\\d+$",
 "transitions": [{"from": "4.3.7", "to": "4.4.0", "bump_minor_pre_major": true,
                  "release_types": ["feat", "fix", "deps", "perf", "refactor", "revert", "chore"],
                  "commits": [{"sha": "…", "subject": "…", "body": "…"}]}]}
```

Capture decisions: tags matching the pattern (default `TAG_PATTERN`, matched with ASCII digits; marketdesk `^(?:hermes-)?marketdesk-v\d+\.\d+\.\d+$`, its root-package series, by ruling of Task 9: the brief's `^assets-v…` series would give one transition of one component) on the first-parent history of `origin/<default branch>`, oldest first; consecutive pairs; commits = first-parent `from..to`, newest first, each resolved by the engine's `resolve_commit` (merge commits under their PR title through `gh api repos/O/R/commits/SHA/pulls`, subject `"<title> (#N)"`, body `""`; a commit override of Task 9a applied, so the fixture holds the messages as Release Please saw them), Release Please's release commits kept (the replay drops them with `is_generated`). Config is read at `to` from `.github/release-please/config.json` (`packages["."]` keys, then top-level keys), else `release-please-config.json`; `bump_minor_pre_major` defaults to `false`; `release_types` = non-hidden `changelog-sections` types, or `["feat", "fix", "perf", "revert"]` when none are configured (Release Please's `DEFAULT_CHANGELOG_SECTIONS` in `build/src/util/filter-commits.js`). `sanitize_body` drops `Co-authored-by:`/`Signed-off-by:` lines and any line containing `\S+@\S+\.\S+`. Repositories not cloned locally are cloned read-only into a scratch directory outside the worktree (`git clone --filter=blob:none https://github.com/O/R`). The 12 repositories: `ci-kit, q4j, archgate, marketdesk, path-of-exile-starter, allure-report-action, gh-pages-subdir-action, compose-health-check-action, skills, renovate-presets, java-test-automation-template, car-service-platform` (owner `quokkify`).

Exclusions (`exclusions.json`, a list of `{"repository", "from", "to", "category", "reason"}` plus `"feature"` for one category). Allowed categories:
- `manual-version`: the version was set by hand (reset, configured `release-as`), with the evidence in `reason`.
- `missing-tag`: an intermediate release has no tag, so the transition spans two releases.
- `deliberate-deviation`: the design changes the outcome on purpose (merge-committed PR counted once; first release `0.1.0`). Allowed, but no exclusion uses it as captured.
- `unported-feature` (+ `"feature"`: `multi-message-body` or `bump-patch-for-minor-pre-major`; `begin-commit-override` was removed when Task 9a ported it): allowed only when the transition is not among its repository's last ten transitions. If an unported feature caused a miss in any repository's last ten releases, **stop and add a task to this plan that ports it** (test first, in `commits.py`/`version.py`, and extend the Task 6 generator), as design 5.9 item 1 requires.
There is no "unexplained" category: classifying every miss is the phase-1 exit criterion. A miss that cannot be explained after the steps below is a blocker to report, not an exclusion. Outcome: 233 transitions over the 12 repositories, 10 exclusions (9 `manual-version`, 1 `missing-tag`), every other transition replays clean; the only miss caused by an unported feature (q4j `v0.14.1 → v0.15.0`) led to Task 9a.

Starting points from a read-only probe on 2026-12-07 (current configs, nine local clones): ci-kit 93/93, archgate 6/6, gh-pages-subdir-action 3/3, skills 16/16 replay cleanly; q4j `v0.2.3 → v0.4.0` (release commit `chore(main): release 0.3.0 (#467)` exists, tag `v0.3.0` not found; confirm with `git ls-remote --tags`), q4j `v0.14.1 → v0.15.0` (only `fix`/`deps`/`chore`/`ci`/`test`/`docs` subjects; release PR #846 predates the range's PRs #847-#869; found cause: the `BEGIN_COMMIT_OVERRIDE` block in the body of PR #869, which turns `test(selenide): tidy (#869)` into a breaking `feat`), renovate-presets `v1.1.1 → v0.2.0` (hand-made reset). The design counts eight misses; the others are in repositories the probe could not read with current configs.

- [x] **Step 1: Write the failing tests** in `tests/test_release_replay.py`:

```python
REPOSITORIES = {"ci-kit", "q4j", "archgate", "marketdesk", "path-of-exile-starter", "allure-report-action",
                "gh-pages-subdir-action", "compose-health-check-action", "skills", "renovate-presets",
                "java-test-automation-template", "car-service-platform"}
CATEGORIES = {"manual-version", "missing-tag", "deliberate-deviation", "unported-feature"}
FEATURES = {"multi-message-body", "bump-patch-for-minor-pre-major"}
EMAIL = re.compile(r"\S+@\S+\.\S+")

def test_every_repository_has_a_fixture(self):
    self.assertEqual({p.stem for p in HISTORY.glob("*.json") if p.name != "exclusions.json"}, REPOSITORIES)

def test_replay_matches_except_recorded_exclusions(self):
    self.assertEqual(mismatches(), excluded())   # sets of (repository, from, to); a stale exclusion fails too

def test_exclusions_are_classified(self):
    for item in json.loads((HISTORY / "exclusions.json").read_text()):
        with self.subTest(item=item):
            self.assertIn(item["category"], CATEGORIES)
            self.assertTrue(item["reason"].strip())
            if item["category"] == "unported-feature":
                self.assertIn(item["feature"], FEATURES)
                transitions = fixture(item["repository"])["transitions"]
                index = [(t["from"], t["to"]) for t in transitions].index((item["from"], item["to"]))
                self.assertLess(index, len(transitions) - 10)

def test_fixtures_carry_no_email_addresses(self):
    for path in HISTORY.glob("*.json"):
        with self.subTest(path.name):
            self.assertIsNone(EMAIL.search(path.read_text(encoding="utf-8")))

def test_sanitize_body(self):
    self.assertEqual(capture.sanitize_body("x\n\nCo-authored-by: A <a@b.c>\nRelease-As: 1.0.0\n"), "x\n\nRelease-As: 1.0.0\n")
    self.assertEqual(capture.sanitize_body("Signed-off-by: B\nmail me at b@c.d\nkeep\n"), "keep\n")

def test_release_config_at_reads_package_then_top_level(self):
    repo = GitRepo(Path(self.tmp))
    repo.commit("c", files={".github/release-please/config.json": json.dumps({"bump-minor-pre-major": False, "packages": {".": {
        "bump-minor-pre-major": True, "changelog-sections": [{"type": "feat", "section": "F"}, {"type": "docs", "section": "D", "hidden": True}]}}})})
    self.assertEqual(capture.release_config_at(repo.root, "HEAD"), {"bump_minor_pre_major": True, "release_types": ["feat"]})
    repo.commit("d", files={".github/release-please/config.json": "{}"})
    self.assertEqual(capture.release_config_at(repo.root, "HEAD"), {"bump_minor_pre_major": False, "release_types": ["feat", "fix", "perf", "revert"]})
```

`replay(transition)`: `next_version("v" + from, [parse_commit(c["sha"], c["subject"], c["body"]) for c in commits if not is_generated(c["subject"])], ReleaseConfig("release-please", flag, tuple(types), (), None, MappingProxyType({"contents": "read"})))`, `None` on `NothingToRelease`; a mismatch is `replay(t) != t["to"]`.

- [x] **Step 2: Run** `python -m unittest tests.test_release_replay -v`. Expected: FAIL (no fixtures, no script).
- [x] **Step 3: Implement** the script; capture the 12 fixtures (needs `gh auth status` OK; reads only).
- [x] **Step 4: Classify every mismatch.** For each, record the evidence that decides the category: `git show <to>` and the release PR (`gh pr view N --repo O/R --json body,title,commits`), `git log --format=%B` of the range for footers that look like commits (`^(feat|fix|perf|revert|deps|docs|chore|refactor)(\(.*\))?!?: ` inside a body), `gh api search/issues -X GET -f q='org:quokkify is:pr BEGIN_COMMIT_OVERRIDE in:body'`, and the config at `to` for `release-as`. Write `exclusions.json`.
- [x] **Step 5: Run** the suite, `python scripts/validate.py --static --skip-suites`, `git diff --check`, and `gitleaks dir --redact --no-banner tests/fixtures/release-history` (CI runs gitleaks on the whole tree; if it is not installed locally, say so). Expected: PASS with every mismatch classified.
- [x] **Step 6: Commit** `test(release): replay real release history against the version engine`

### Task 10: Notes goldens from recent ci-kit releases

**Files:**
- Create: `tests/fixtures/release-notes-replay/ci-kit-<version>/` for four ci-kit releases (as built, by ruling of Task 10: `4.3.5`, `4.3.6`, `4.3.7` render identically and `4.4.0` is a recorded divergence), each with `meta.json`, `commits.json`, `sources.json`, `expected-section.md`; `4.4.0` also with `divergence.json` (`category` `deliberate-deviation` and the reason) and `rendered-section.md` (the renderer's section, written by `notes --with-rendered`)
- Modify: `scripts/capture_release_fixtures.py` (`notes` mode), `tests/test_release_render.py`, `tests/fixtures/README.md`

**Interfaces:**
- Consumes: `release_range`, `previous_tag`, `to_render_json` (Tasks 3-4), `Gh` (Task 1), `render_release`, `top_section` (Task 8 and existing).
- Produces: `notes` capture mode; `meta.json` = `{"repository": "quokkify/ci-kit", "version": "X.Y.Z", "previous_tag": "vA.B.C", "date": "YYYY-MM-DD", "source_sha": "<tag^1>"}`.

Capture: `commits.json` = `to_render_json(release_range(clone, previous_tag(clone, tag), tag, Gh("quokkify/ci-kit")))`; `sources.json` = `_source_prs` output for the PR numbers, with bodies sanitized the way `tests/fixtures/release-notes/*/sources.json` are (fixture README: keep only the published sections, or the first Renovate `Package | Change` table), minus `Co-authored-by:`/`Signed-off-by:` lines and every line with an e-mail address (a title or label with an address is refused); `expected-section.md` = `top_section(<CHANGELOG.md at tag>)[2]`, verbatim except that the trailing blank line is dropped so the file ends with one newline (ruling of Task 10); `source_sha` = the tag's first parent (the newest non-generated commit; the tag is Release Please's release commit).

- [x] **Step 1: Write the failing test** in `tests/test_release_render.py`:

```python
def test_recent_ci_kit_releases_render_identically(self):   # every directory without divergence.json
    for directory in replay_directories(divergent=False):
        with self.subTest(directory.name):
            self.assertEqual(mask(rendered_section(directory)), mask(section_text(directory / "expected-section.md")))
def test_three_recent_releases_render_identically(self):
    self.assertEqual(len(replay_directories(divergent=False)), 3)
def test_recorded_divergence_is_exact_and_not_stale(self):
    self.assertEqual([directory.name for directory in replay_directories(divergent=True)], ["ci-kit-4.4.0"])
    for directory in replay_directories(divergent=True):
        divergence = load(directory / "divergence.json")
        self.assertEqual(divergence["category"], "deliberate-deviation")
        rendered = mask(rendered_section(directory))
        self.assertNotEqual(rendered, mask(section_text(directory / "expected-section.md")))   # still differs: not stale
        self.assertEqual(rendered, mask(section_text(directory / "rendered-section.md")))
```

`mask` applies exactly two substitutions: the heading's trailing `(YYYY-MM-DD)` → `(DATE)`, and `RELEASE_MARKER_PATTERN` → `NOTES_MARKER`. No other normalisation.

- [x] **Step 2: Run** `python -m unittest tests.test_release_render -v`. Expected: FAIL (fixtures missing).
- [x] **Step 3: Implement** the `notes` mode and capture the three fixtures.
- [x] **Step 4: Run** the test. Any difference after the two masks is a bug in `render_release`/`release_entries` (fix it, test first) unless it comes from a change the design makes on purpose (the old hidden-commit recovery forced the internal label on hidden-type PRs; the new mode classifies by type). In that case **stop and report the diff** to the plan owner instead of adding a mask or editing `expected-section.md`. As run: 4.4.0 differed (the published section lists #625 twice, the engine mode once, under New); the owner's ruling kept it as the recorded divergence above and added 4.3.5, so three releases still prove identity.
- [x] **Step 5: Full verification:** `python scripts/validate.py` (complete canonical suite), `python -m unittest tests.test_release_parity -v` with Node available, `git diff --check`, and a scan of every changed file for `TODO`, `skip(`, `.only`, `NotImplementedError`. Expected: all pass; report the exact commands and results.
- [x] **Step 6: Commit** `test(release): compare rendered notes with recent ci-kit releases`

### Final wave: fixes after the whole-branch review

Changes made after Task 10, each with regression tests named `test_regression_guard_…`:
- Dedupe span: released identities are collected over `git log <last> --not <first parent of the range's oldest commit>` (Task 4 text above), so a cherry-pick stays released after an intervening hotfix release.
- Error contract: `git log -z` framing, UTF-8 decoding with replacement in `commits.py` and `gh.py`, a missing `git`, a malformed `commits/{sha}/pulls` answer and an unreadable declaration all raise `ReleaseError`.
- Override: the notice line per applied override, marker lines only, a begin line without an end line stops, cherry-pick trailers must name 40 hex characters.
- ASCII digits: `TAG_PATTERN` is compiled with `re.ASCII` in the engine, the capture script and the renderer's `--render-release` checks.
- Version files: a `plain` file must hold one version line and the check reports exactly what the update would change; a final `**` segment matches every file below.
- The capture script reads git history through the engine's `_log_records`; the replay's address test also scans `release-version-files/`.
- Not taken here, by ruling: exact generated subjects (`is_generated`) and the open items of the renderer seam move to Plan 2.

---

## Self-review notes

- Spec coverage: 5.1 package and packaging (T1), declaration and schema (T2), last release and range (T3-T4), version calculation and "not ported" list (T5, Global Constraints), version files (T7), renderer mode, idempotent section, marker, first-section of an empty changelog, `top_section_info` (T8); 5.9 item 1 table/differential/replay with the miss rule (T5, T6, T9, and the override port T9a), item 2 (T7), item 3 (T10). Section 7 builder items in scope decided here: updater regex port and glob semantics (T7), fixture capture script and the probe's misses (T9).
- Out of scope by contract: workflows, templates other than the renderer copy, CLI commands, `prepare`, error codes, docs chapters.
