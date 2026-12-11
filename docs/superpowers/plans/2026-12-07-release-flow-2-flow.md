# Release Flow, Phase 2: Flow Commands, Workflows and Module Template Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the release-branch flow end to end inside ci-kit: the idempotent `prepare`, the five flow commands behind `ci-kit release`, four reusable workflows that run them with an org GitHub App token, and a `release` module that renders either the unchanged Release Please caller or the new flow from one `release_flow` answer.

**Architecture:** `tools/ci_kit/release/prepare.py` is the fixed point (render the CHANGELOG section through the toolkit's renderer, update version files) plus its offline `check`. `tools/ci_kit/release/flow.py` holds `cut`, `refresh`, `guard`, `tag` and `back_merge`; each takes a `Run` context, does all GitHub access through Plan 1's `Gh`, all Git work through `git` in the caller's checkout, returns an exit code and writes `$GITHUB_OUTPUT`. The four reusable workflows check the caller out without credentials, install ci-kit from `job.workflow_sha`, mint a per-job App token after the install, and call one `ci-kit release` command. The module template switches on `release_flow`; `release-please` stays byte-identical to today.

**Tech Stack:** Python 3.12+ (`unittest`, `argparse`, `dataclasses`), Git CLI, GitHub REST and GraphQL through Plan 1's `ci_kit.release.gh.Gh`, GitHub Actions reusable workflows, `actions/create-github-app-token` v3.4.0, Copier 9.19.1 + Jinja, actionlint 1.7.12.

**Spec:** `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md`

> **Executed on 2026-12-08.** Where a task's step text differs from the code on the branch or from the design's section "Amendments after implementing Plan 2 (2026-12-08)", the code and that section are authoritative.

## Deviations from the contract

None that rename or re-sign a contract item. Additions and decisions the contract leaves open:

1. `Prepared` gains one extra field, `paths: tuple[str, ...]` (repository-relative files `prepare` wrote), so callers stage exactly those files.
2. `flow.py` signatures (the contract writes `...`) are fixed in Task 2's Interfaces block: every command takes a `Run` context as its first argument.
3. `prepare(...)` keeps its contract signature; it finds the renderer through the environment variable `CI_KIT_RENDERER` (set by the workflows to `.toolkit/scripts/enrich_release_notes.py`), falling back to `scripts/enrich_release_notes.py` next to the source tree.
4. The four workflows are added to `tools/ci_kit/workflow_inputs.json` through a new `RELEASE_WORKFLOWS` tuple in `tools/ci_kit/inputs.py`, not through `WORKFLOWS`: `WORKFLOWS` keys are module names that drive `ci-kit plan` matrices (`tools/ci_kit/cli.py:57`, `tools/ci_kit/plan.py:243`).
5. Error codes `CIK-REL-001` to `CIK-REL-015` are taken by this plan. Plan 3's `doctor` should number from `CIK-REL-020`.
6. If Plan 3 merged first and `tools/ci_kit/cli.py` already has a `release` group, Task 5 extends that group instead of creating it.

## Global Constraints

- Branch `feat/release-flow-commands` (one branch for all tasks). Never commit to `main`. Do not create or move tags. No push, PR or GitHub write from the implementer.
- Conventional Commits. Each commit leaves `python scripts/validate.py --static` green (it needs `copier` and `actionlint` on `PATH`; it runs every `tests/test_*.py` suite through `scripts/run_test_suites.py`).
- Plan 1 (engine core) is merged. Use its names exactly: `ReleaseError(message, *, status=None)` (`exit_code`; `.status` parsed from gh's `(HTTP NNN)`), `NothingToRelease` (exit 3), `Gh(repository, *, token_env="GH_TOKEN").api(method, path, payload=None)`, `ReleaseConfig`, `load_config(repo_root)`, `Commit`, `TAG_PATTERN` (matched with `re.ASCII`, so only ASCII digits make a release tag), `GENERATED_SUBJECT_PREFIX = "chore(release):"`, `to_render_json(commits) -> list[dict]`, `is_generated(subject) -> bool`, `last_tag(repo, ref="origin/main")`, `previous_tag(repo, tag)`, `release_range(repo, last, head, gh)`, `next_version(last, commits, config, *, bump="auto", version=None)`, `Bump`, `update_version_files(repo, config, version) -> list[Path]`, `check_version_files(repo, config, version) -> list[str]`, renderer mode `--render-release` and `top_section_info(changelog_text)`.
- Plan 1 facts this plan relies on: `Gh.api("POST", "graphql", payload)` runs `gh api --method POST graphql --input -` with `payload` as the JSON body; `release_range` returns commits newest first; `next_version` treats `version=""` as no override and does not check whether the tag exists (`cut` and `refresh` keep that check); the renderer replaces the top section when its version matches, whatever its date. `release_range` reads `GET repos/{r}/pulls/{n}` once for every distinct `(#N)` in the range (the commit override of Plan 1 Task 9a; a 404 means no override, any other failure raises), and prints one `::notice::` line per applied override; an override block with `BEGIN_NESTED_COMMIT` or without its end line raises `ReleaseError`. `is_generated` accepts exactly `chore(release): X.Y.Z`, `chore(release): refresh X.Y.Z`, `Release X.Y.Z (#N)`, `Back-merge release X.Y.Z (#N)` and Release Please's release subjects (narrowed in Task 2). Plan 1's test helpers live in `tests/release_test_support.py` (`FakeGh(repository="acme/widget", responses=..., missing_pulls=False)` with scripted responses; `missing_pulls=True` answers every unlisted `GET repos/{r}/pulls/{n}` with a 404; `GitRepo`).
- Branch names are constants, not configuration: `dev`, `main`, `release/X.Y.Z`, `back-merge/vX.Y.Z`. Remote name `origin`.
- Generated commit subjects: `chore(release): X.Y.Z` (cut) and `chore(release): refresh X.Y.Z` (refresh).
- PR titles: `Release X.Y.Z` (head `release/X.Y.Z`, base `main`); `Back-merge release X.Y.Z` (head `back-merge/vX.Y.Z`, base `dev`).
- Release PR notes markers, exact: `<!-- ci-kit:release-notes:start -->` and `<!-- ci-kit:release-notes:end -->`.
- Tag `vX.Y.Z`, lightweight, created at the release merge SHA, never moved. GitHub Release name `vX.Y.Z`, `make_latest: "true"`.
- Back-merge: `mergeable` polled for up to 60 s; merge wait bounded by input `timeout-minutes` (default 45, at most 50: the App token lives 60 minutes).
- Exit codes: 0 success, 1 refusal or failure (`ReleaseError`), 3 nothing to release.
- In the four reusable workflows: top-level `permissions: contents: read`; caller checked out with `persist-credentials: false`; toolkit checked out from `${{ job.workflow_repository }}` at `${{ job.workflow_sha }}` into `.toolkit` exactly as `.github/workflows/validate.yml:28-44` does; ci-kit installed from `${{ runner.temp }}` with `python -I -m pip install`: in the three workflows that mint the App token, first `requirements/fleet-build.lock` and `requirements/fleet.lock` with `--require-hashes --no-deps`, then the toolkit with `--no-deps --no-build-isolation`; in `release-guard.yml`, `python -I -m pip install "$GITHUB_WORKSPACE/.toolkit"`; no `pull_request_target`; no `secrets: inherit`; `RELEASE_APP_PRIVATE_KEY` only in `release-branch.yml`, `release-tag.yml`, `release-back-merge.yml`.
- Pins, exact: `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1`, `actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0` with `python-version: "3.15"`, `actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3.4.0` (latest release on 2026-12-07; verified by reading its `action.yml`).
- Workflow expressions reach shell only through `env:`; no `${{ inputs.* }}`, `${{ steps.* }}` or `${{ github.event.* }}` inside a `run:` script.
- `release_flow` defaults to `release-please`; with that answer every rendered file except `.copier-answers.release.yml` (which gains the `release_flow` answer) is byte-identical to today's render.
- Never write a private key or anything matching `BEGIN ... PRIVATE KEY` into tests or fixtures: `scripts/validate.py` rejects that pattern repository-wide.
- Repository is public: no machine paths, personal names, internal URLs or tokens in committed files.
- No skipped, focused or assertion-free tests; no TODO placeholders.

## Review Focus

1. Double dispatch of `create-release-branch`: two runs pass step 2 at the same time; the second push must not fast-forward or overwrite the first run's `release/X.Y.Z` (Task 2 test `test_cut_create_only_push_never_touches_an_existing_branch`).
2. The owner ticked checklist items or wrote under the notes, or deleted the markers, before a refresh: only the marked block changes, and a body without markers gets the block appended rather than replaced wholesale (Task 2 tests `test_refresh_replaces_only_the_marked_notes_block`, `test_refresh_appends_notes_block_when_markers_were_removed`).
3. Re-run of `create-release-branch` after the branch push succeeded and the PR call failed, while a new `feat` landed on `dev` in between: the computed version no longer matches the branch, so the run refuses instead of opening a PR for a stale branch (Task 2 test `test_cut_rerun_refuses_when_dev_moved_to_another_version`).
4. Re-run of `back-merge` after the owner pushed a conflict resolution to `back-merge/vX.Y.Z`: the branch is ahead of the release SHA and must be kept and reused, not reported as foreign (Task 4 test `test_back_merge_keeps_a_branch_the_owner_advanced`).
5. A same-named `release/X.Y.Z` head from a fork: `guard` rejects it and `tag` rejects its pull request; a merge that carries a release commit then fails loudly (Task 3 tests `test_guard_rejects_fork_release_head`, `test_tag_rejects_fork_release_head`).

---

## File map

| File | Responsibility |
|---|---|
| `tools/ci_kit/release/prepare.py` (create) | `Prepared`, `prepare`, `check`, `source_commit`, renderer lookup |
| `tools/ci_kit/release/flow.py` (create) | `Run`, `cut`, `refresh`, `guard`, `tag`, `back_merge`, PR body and outputs helpers |
| `tools/ci_kit/cli.py` (modify) | `ci-kit release <command>` group |
| `tools/ci_kit/codes.py` (modify), `docs/errors/CIK-REL-0xx.md` (create) | Error registry and runbooks |
| `tools/ci_kit/inputs.py`, `tools/ci_kit/workflow_inputs.json` (modify) | Input table of the four workflows |
| `.github/workflows/release-{branch,guard,tag,back-merge}.yml` (create) | Reusable workflows |
| `scripts/validate.py` (modify), `tests/fixtures/release-flow-workflows/**` (create) | Static checks and negative fixtures |
| `copier.yml`, `modules/release/template/**` (modify) | `release_*` questions, both flows |
| `modules/core/template/docs/ci-kit.md.jinja`, `docs/modules.md` (modify) | Releasing chapter, question table |
| `tests/release_flow_support.py` (create) | Bare-repository fixture, `StatefulGh`, fake `gh` executable |
| `tests/test_release_prepare.py`, `tests/test_release_flow_cut_refresh.py`, `tests/test_release_flow_guard_tag.py`, `tests/test_release_flow_back_merge.py`, `tests/test_ci_kit_release_cli.py`, `tests/test_release_flow_workflows.py` (create) | Tests of 5.9 items 4-5 |
| `tests/test_privileged_workflow_hardening.py`, `tests/test_modules_render.py`, `tests/test_ci_kit_inputs.py`, `tests/test_generated_output.py`, `tests/scenarios/modules/core-release-branch.yml` | Template and contract tests |

---

### Task 1: Test harness and `prepare` / `check`

**Files:**
- Create: `tests/release_flow_support.py`
- Create: `tools/ci_kit/release/prepare.py`
- Test: `tests/test_release_prepare.py`

**Interfaces:**
- Consumes (Plan 1): `ReleaseConfig`, `last_tag`, `release_range`, `update_version_files`, `check_version_files`, `to_render_json`, `is_generated`, `Gh`, renderer `--render-release` and `top_section_info`.
- Produces in `prepare.py`:
  - `@dataclass(frozen=True) class Prepared: changed: bool; notes: str; source_sha: str; paths: tuple[str, ...]`
  - `prepare(repo: Path, *, version: str, repository: str, date: str, config: ReleaseConfig, gh: Gh, commits: Sequence[Commit] | None = None) -> Prepared` (`cut` passes the range it computed; `None` makes `prepare` compute it); refuses a `CHANGELOG.md` that is a symbolic link or not a regular file
  - `check(repo: Path, *, version: str, config: ReleaseConfig) -> list[str]`
  - `source_commit(repo: Path, ref: str = "HEAD") -> str` — newest commit on the first-parent history of `ref` whose subject is not generated by `commits.is_generated` (so neither a `chore(release):` commit nor a Release Please `chore(main): release X.Y.Z (#N)` commit can anchor the notes, which matters for the first release after a migration).
  - `load_renderer() -> types.ModuleType` — imports the renderer script by path (used by `check`, `flow.tag`, `flow` date handling).
  - `private_renderer() -> ContextManager[Path]` — copies the configured renderer to a fresh temporary directory outside any checkout and sends every renderer use in the process (in-process load and subprocess) to the copy until the block ends; yields the original path. `refresh` enters it before its first Git command that can change the work tree.
  - `section_at(repo: Path, rev: str, version: str) -> str | None` — the top CHANGELOG section of `rev` (via `git show rev:CHANGELOG.md` and the renderer's existing `top_section`, `scripts/enrich_release_notes.py:816`), stripped, or `None` when absent or not `version`.
  - `CHANGELOG = "CHANGELOG.md"`, `RENDERER_ENV = "CI_KIT_RENDERER"`.
- Produces in `tests/release_flow_support.py` (later tasks rely on these names):
  - `class Origin` — `Origin.create(tmp: Path, repository: str = "acme/widget") -> Origin` builds `origin.git` (bare), a `seed` clone for authoring and `checkout()` clones for the code under test. Methods: `commit(subject: str, body: str = "", files: dict[str, str] | None = None, *, branch: str = "dev") -> str` (commit in seed and push), `merge(head: str, base: str, title: str) -> str` (non-fast-forward merge commit in seed, pushed), `tag(name: str, rev: str)`, `branch(name: str, rev: str)`, `rev(ref: str) -> str` (from the bare repo), `checkout(ref: str = "dev") -> Path` (fresh clone, `git fetch --tags`, at `ref`).
  - `class StatefulGh` — named apart from Plan 1's `FakeGh` in `tests/release_test_support.py`, which only replays scripted `(method, path)` responses: the flow tests need API state that changes as the code under test writes (a ref the command creates must be visible to its next call and to `git` in the bare repository, a PR it opens must be found on re-run). Same `api(method, path, payload=None)` contract as `Gh`; raises `ReleaseError` with `.status` 404/422 like `Gh`. Git refs routes (`git/ref/...`, `git/refs`, `git/matching-refs/...`) read and write the bare repository with `git update-ref`, so Git state and API state never disagree. PR, comment, release and GraphQL routes are in-memory. `calls: list[tuple[str, str, dict | None]]` records every call; `writes()` returns only non-GET calls. `pr_script: dict[int, list[dict]]` scripts successive `GET pulls/{n}` states for the back-merge tests; `fail: dict[tuple[str, str], ReleaseError]` injects failures. Open item from Plan 1: `release_range` asks `GET repos/{r}/pulls/{n}` for the `(#N)` of every fixture commit, so `StatefulGh` must answer it for each number in every fixture (a merged pull request object with `merged_at`, `merge_commit_sha` and `body`, or a 404), and every test in this plan built on Plan 1's `FakeGh` must list those responses or pass `missing_pulls=True`.
  - `fake_gh_bin(tmp: Path, prs: dict[int, dict]) -> Path` — writes an executable `gh` that answers `gh api repos/<repo>/pulls/<n>` from `prs` and exits 1 for anything else; tests prepend its directory to `PATH` so the renderer subprocess never reaches GitHub.
  - `GIT_ENV` reused from `tests/module_test_support.py`.
  - Also used by the test code in Tasks 1-4: `Origin.rev_or_none(ref) -> str | None`, `Origin.subject(rev) -> str`, `Origin.show(rev, path) -> str`, `Origin.path` (the bare repository); `commit_all(repo, message, *, allow_empty=False) -> str`; `StatefulGh.prs: dict[int, dict]` (current PR objects, `body` included), `StatefulGh.created_prs: list[dict]` (POST payloads in order), `StatefulGh.comments: dict[int, list[str]]`, `StatefulGh.releases: dict[str, dict]` (by tag), `StatefulGh.auto_merge_armed(number, method) -> bool`. Each test module defines its own small fixture helpers (`run_at(branch, today="2026-12-07") -> Run` for a fresh checkout of `branch`, `fresh_run()`, `make_case(name)`, `outputs(run)`, and `recorded`, the `(argv, cwd)` list filled by the patched `prepare._render`); `stdout`/`stderr` in the snippets are the captured streams of the call under test.

- [ ] **Step 1: Write the harness and the failing tests** in `tests/test_release_prepare.py` (`unittest`, imports `tools` like `tests/test_ci_kit_inputs.py:7-8`). Fixture per test: `Origin` with `main` and `dev` at a commit tagged `v1.2.0`, then on `dev`: `feat(api): add search (#11)`, `fix(api): handle empty query (#12)`; `version_files: [{path: version.txt, kind: plain}]` with `version.txt` = `1.2.0\n`; `StatefulGh`; `fake_gh_bin` serving merged PRs 11 and 12; `date="2026-12-07"`.

```python
def test_prepare_writes_section_and_version_files(self):
    p = prepare(repo, version="1.3.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh)
    text = (repo / "CHANGELOG.md").read_text()
    head = git(repo, "rev-parse", "HEAD")
    self.assertTrue(p.changed)
    self.assertEqual(p.source_sha, head)
    self.assertEqual(sorted(p.paths), ["CHANGELOG.md", "version.txt"])
    self.assertIn("## [1.3.0](https://github.com/acme/widget/compare/v1.2.0...v1.3.0) (2026-12-07)", text)
    self.assertIn(f"<!-- project-toolkit:release-notes v2 source={head} -->", text)
    self.assertEqual((repo / "version.txt").read_text(), "1.3.0\n")
    self.assertEqual(p.notes, load_renderer().top_section(text)[2].strip())   # heading + notes = the top section

def test_prepare_twice_is_a_fixed_point(self):
    prepare(repo, version="1.3.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh)
    commit_all(repo, "chore(release): 1.3.0")
    self.assertFalse(prepare(repo, version="1.3.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh).changed)
    self.assertEqual(git(repo, "status", "--porcelain"), "")

def test_prepare_creates_a_missing_changelog(self):         # fixture without CHANGELOG.md
    self.assertFalse((repo / "CHANGELOG.md").exists())
    prepare(repo, version="1.3.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh)
    self.assertEqual(load_renderer().top_section_info((repo / "CHANGELOG.md").read_text())[0], "1.3.0")

def test_prepare_first_release_omits_previous_tag(self):     # fixture without tags; prepare._render patched to record (argv, cwd)
    prepare(repo, version="0.1.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh)
    argv, _ = recorded[0]
    self.assertNotIn("--previous-tag", argv)
    self.assertEqual(argv[argv.index("--version") + 1], "0.1.0")

def test_prepare_runs_the_renderer_isolated_outside_the_checkout(self):   # CI_KIT_RENDERER set; _render patched to record
    prepare(repo, version="1.3.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh)
    argv, cwd = recorded[0]
    self.assertEqual(argv[:3], [sys.executable, "-I", os.environ["CI_KIT_RENDERER"]])
    self.assertFalse(Path(cwd).resolve().is_relative_to(repo.resolve()))

def test_source_commit_skips_generated_commits(self):
    fix = git(repo, "rev-parse", "HEAD")
    commit_all(repo, "chore(release): 1.3.0", allow_empty=True)
    commit_all(repo, "chore(release): refresh 1.3.0", allow_empty=True)
    self.assertEqual(source_commit(repo), fix)

def test_source_commit_skips_release_please_commits(self):
    fix = git(repo, "rev-parse", "HEAD")
    commit_all(repo, "chore(main): release 1.2.0 (#9)", allow_empty=True)
    self.assertEqual(source_commit(repo), fix)

def test_check_passes_at_a_fixed_point(self):
    prepare(repo, version="1.3.0", repository="acme/widget", date="2026-12-07", config=config, gh=gh)
    commit_all(repo, "chore(release): 1.3.0")
    self.assertEqual(check(repo, version="1.3.0", config=config), [])
def test_check_reports_each_problem(self):
    cases = {
        "missing": ["CHANGELOG.md is missing"],
        "other version": ["CHANGELOG.md top section is 1.2.0, expected 1.3.0"],
        "stale": [f"CHANGELOG.md top section was rendered from {old}, the branch head is {new}"],
        "no marker": ["CHANGELOG.md top section has no source marker"],
    }
    for name, expected in cases.items():
        with self.subTest(case=name):
            repo = make_case(name)                        # fixture helper: one CHANGELOG state per key, committed
            self.assertEqual(check(repo, version="1.3.0", config=config), expected)

def test_check_appends_version_file_problems_after_changelog_problems(self):
    repo = make_case("stale")
    (repo / "version.txt").write_text("1.2.0\n")
    commit_all(repo, "revert version")
    problems = check(repo, version="1.3.0", config=config)
    self.assertEqual(problems[1:], check_version_files(repo, config, "1.3.0"))
    self.assertTrue(problems[0].startswith("CHANGELOG.md top section was rendered from "))

def test_renderer_lookup_prefers_the_environment(self):   # CI_KIT_RENDERER=<tmp>/r.py, a copy of the script
    self.assertEqual(Path(load_renderer().__file__), tmp / "r.py")

def test_renderer_lookup_fails_with_an_actionable_error(self):   # CI_KIT_RENDERER=<tmp>/missing.py
    with self.assertRaises(ReleaseError) as caught:
        load_renderer()
    self.assertIn("CI_KIT_RENDERER", str(caught.exception))
```

- [ ] **Step 2: Run** `python -m unittest tests.test_release_prepare -v`. Expected: FAIL with `ModuleNotFoundError: No module named 'ci_kit.release.prepare'`.

- [ ] **Step 3: Implement `tools/ci_kit/release/prepare.py`.**
  - Renderer path: `os.environ[RENDERER_ENV]` when set, else `Path(__file__).resolve().parents[3] / "scripts/enrich_release_notes.py"`; missing file → `ReleaseError("renderer not found at <path>; set CI_KIT_RENDERER to the toolkit's scripts/enrich_release_notes.py")`. `load_renderer()` uses `importlib.util.spec_from_file_location` (the pattern of `tests/test_enrich_release_notes.py:23`), cached.
  - `prepare`: create an empty `CHANGELOG.md` if absent; `last = last_tag(repo)`; `commits = release_range(repo, last, "HEAD", gh)`; write `commits.json` as `json.dumps(to_render_json(commits))` and `notes.md` into a `tempfile.TemporaryDirectory`; run the renderer through a private `_render(argv: list[str], cwd: Path) -> None` (`subprocess.run(argv, cwd=tmp, check=False)`, non-zero → `ReleaseError` with its stderr) with argv `[sys.executable, "-I", <renderer>, "--render-release", "--repository", repository, "--version", version, *(["--previous-tag", last] if last else []), "--date", date, "--commits", ..., "--changelog", str(repo / CHANGELOG), "--notes-out", ..., "--source-sha", source_commit(repo)]`; then `update_version_files`; `paths` = `CHANGELOG.md` plus the returned paths relative to `repo`; `changed` = `git status --porcelain -- <paths>` non-empty; `notes` = `notes.md` stripped.
  - `check`: offline (no `gh` parameter; only `git` and file reads). Produces exactly the strings in the test, then appends `check_version_files(...)`.
  - Open items from Plan 1's final review, decided:
    - Range once per command (review M11): `prepare` takes the keyword-only `commits` from its caller; `cut` passes the range it computed, `refresh` lets `prepare` compute it. The renderer's own pull request lookup stays (it needs title, body and labels a `Commit` does not carry).
    - A pull request lookup in the renderer that fails for a reason other than a 404 fails `--render-release` (non-zero exit), so `prepare` raises `ReleaseError`; a deterministic answer (404, not merged, another repository) keeps degrading to the commit subject with its warning.
    - The override decides the version, the pull request title and body decide the notes entry (review M2); documented in the Releasing chapter (Task 8), no renderer change.
  - All `git` calls go through one private `_git(repo, *args) -> str` that passes `-c core.hooksPath=/dev/null`.

- [ ] **Step 4: Run** `python -m unittest tests.test_release_prepare -v`, then `python scripts/validate.py --static`. Expected: all PASS; `static validation: OK`.

- [ ] **Step 5: Commit**

```bash
git add tools/ci_kit/release/prepare.py tests/release_flow_support.py tests/test_release_prepare.py
git commit -m "feat(release): add the idempotent prepare step and its offline check"
```

---

### Task 2: `flow.py` core, `cut` and `refresh`

**Files:**
- Create: `tools/ci_kit/release/flow.py`
- Modify: `tools/ci_kit/codes.py` (append to `CODES`, lines 3-22)
- Create: `docs/errors/CIK-REL-001.md` … `CIK-REL-005.md`
- Test: `tests/test_release_flow_cut_refresh.py`

**Interfaces:**
- Consumes: Task 1 (`prepare`, `check`, `section_at`, `Prepared`); Plan 1 (`last_tag`, `release_range`, `next_version`, `Bump`, `NothingToRelease`, `ReleaseError`, `TAG_PATTERN`).
- Produces in `flow.py`:

```python
@dataclass(frozen=True)
class Run:
    repo: Path                    # caller checkout with remote "origin"
    repository: str               # OWNER/REPO
    gh: Gh
    config: ReleaseConfig
    today: str                    # YYYY-MM-DD (UTC), injected
    github_output: Path | None = None
    step_summary: Path | None = None

def cut(run: Run, *, ref: str, bump: Bump = "auto", version: str | None = None, dry_run: bool = False) -> int
def refresh(run: Run, *, ref: str) -> int
# Task 3: guard(run, *, head_ref, head_repository) ; tag(run, *, sha)
# Task 4: back_merge(run, *, tag, sha, timeout_minutes=45, clock=time.monotonic, sleep=time.sleep)

RELEASE_BRANCH = re.compile(r"^release/((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))$")
NOTES_START = "<!-- ci-kit:release-notes:start -->"
NOTES_END = "<!-- ci-kit:release-notes:end -->"
def release_pr_body(version: str, notes: str) -> str
def replace_notes_block(body: str, notes: str) -> str   # replace from the first start marker to the last end marker; append "\n\n" + block when markers are missing
def write_outputs(path: Path | None, values: Mapping[str, str]) -> None   # appends key=value lines; refuses a value containing "\n"
def report(error: ReleaseError) -> int   # prints "::error title=<code>::<escaped>" to stdout under Actions, else the plain message to stderr; returns error.exit_code
# every flow and CLI test that asserts on stderr runs with GITHUB_ACTIONS removed from the environment
```

- Each command catches `ReleaseError` (including `NothingToRelease`) and returns `report(error)`; it never raises to the CLI. Escaping reuses `_annotations`, `_escape_data`, `_escape_property` from `tools/ci_kit/cli.py:21-30` (imported at the top of `flow.py`; `cli.py` imports `flow` lazily inside its handlers, as it already does for `update` and `add` at lines 89 and 110, so there is no import cycle). The code is the leading `CIK-REL-\d{3}` of the message when present, else `ci-kit release`.
- Codes appended to `CODES`, with the message prefix each refusal starts with:

| Code | Registry text | Message (exact start; `<…>` are values) |
|---|---|---|
| `CIK-REL-001` | Release branch can only be cut from dev | `CIK-REL-001 create-release-branch runs on dev, not <ref>: run the Release workflow from the dev branch` |
| `CIK-REL-002` | Another release is open | `CIK-REL-002 finish or cancel the open release first: <branch>` + ` (<PR url>)` when a PR exists, or ` (released as v<X.Y.Z>: delete the branch)` when its tag exists; several branches are joined by `, `. A resumable branch cut from another commit: `CIK-REL-002 finish or cancel the open release first: <branch> was cut from <parent>, not from <head>: delete the branch to cut again` |
| `CIK-REL-003` | main is not an ancestor of dev | `CIK-REL-003 back-merge pending: main is not an ancestor of dev; ` + `merge <PR url>` or `re-run the back-merge job of the last Release run, or create back-merge/<last tag> at origin/main, open its pull request into dev and merge it with a merge commit` |
| `CIK-REL-004` | The release tag already exists | `CIK-REL-004 tag v<X.Y.Z> already exists` (the fixed part); the advice after `; ` is per command, for `cut`: `set the version input to an unreleased version` |
| `CIK-REL-005` | Release branch name or version is invalid | `CIK-REL-005 <ref> is not release/X.Y.Z` or `CIK-REL-005 <X.Y.Z> is not greater than the last release <A.B.C>` |

- Runbooks `docs/errors/CIK-REL-00N.md`: first line `# CIK-REL-00N`, a one-sentence summary, then `## Cause`, `## Fix`, `## Example` (enforced by `tests/test_ci_kit_codes.py:27-32`), in the style of `docs/errors/CIK-ADD-001.md`. Fix sections use the design's recovery wording (section 5.6 table and "Reference semantics, mapped").

- [ ] **Step 1: Write the failing tests** in `tests/test_release_flow_cut_refresh.py`. Base fixture: `v1.2.0` on `main`, `dev` = `main` + `feat(api): add search (#11)` + `fix(api): handle empty query (#12)`, config with `version.txt` plain, `Run(today="2026-12-07", github_output=tmp/"out", step_summary=tmp/"summary")`. Helper `outputs(run) -> dict[str, str]` parses the output file.

```python
def test_cut_refuses_outside_dev(self):
    self.assertEqual(cut(run, ref="refs/heads/main"), 1)
    self.assertIn("CIK-REL-001 create-release-branch runs on dev, not refs/heads/main", stderr)
    self.assertEqual(gh.writes(), [])

def test_cut_refuses_when_a_release_branch_exists(self):          # origin has release/1.2.5
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.2.5", stderr)

def test_cut_refuses_when_main_is_not_an_ancestor_of_dev(self):   # main has a commit dev lacks; open PR 40, head back-merge/v1.2.1, base dev
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertIn("CIK-REL-003 back-merge pending: main is not an ancestor of dev; merge https://github.com/acme/widget/pull/40", stderr)
def test_cut_back_merge_pending_without_pr_says_how_to_open_one(self):   # same state, no open back-merge PR
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertIn("CIK-REL-003 back-merge pending: main is not an ancestor of dev; re-run the back-merge job of the last Release run, or create back-merge/v1.2.0 at origin/main, open its pull request into dev and merge it with a merge commit", stderr)
def test_cut_refuses_when_the_tag_exists(self):                   # tag v1.3.0 exists elsewhere
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertIn("CIK-REL-004 tag v1.3.0 already exists; set the version input to an unreleased version", stderr)
    self.assertEqual(gh.writes(), [])
def test_cut_nothing_to_release_exits_3(self):                    # dev only adds "docs: typo (#13)"; release_types without docs
    self.assertEqual(cut(run, ref="refs/heads/dev"), 3)
    self.assertEqual(gh.writes(), [])
    self.assertIsNone(origin.rev_or_none("refs/heads/release/1.2.1"))
def test_cut_first_release_is_0_1_0(self):                        # fixture without tags
    self.assertEqual(cut(run, ref="refs/heads/dev"), 0)
    self.assertEqual(outputs(run)["version"], "0.1.0")
    self.assertEqual(origin.subject("refs/heads/release/0.1.0"), "chore(release): 0.1.0")

def test_cut_dry_run_writes_summary_and_changes_nothing(self):
    self.assertEqual(cut(run, ref="refs/heads/dev", dry_run=True), 0)
    summary = (tmp / "summary").read_text()
    for text in ("1.3.0", "feat(api): add search (#11)", "fix(api): handle empty query (#12)", "## [1.3.0]"):
        self.assertIn(text, summary)
    self.assertEqual(outputs(run), {"version": "1.3.0", "branch": "", "pull-request": ""})
    self.assertEqual(gh.writes(), [])
    self.assertIsNone(origin.rev_or_none("refs/heads/release/1.3.0"))

def test_cut_creates_branch_release_commit_and_pr(self):
    self.assertEqual(cut(run, ref="refs/heads/dev"), 0)
    tip = origin.rev("refs/heads/release/1.3.0")
    self.assertEqual(origin.subject(tip), "chore(release): 1.3.0")
    self.assertEqual(origin.rev(f"{tip}^"), origin.rev("refs/heads/dev"))
    method, path, payload = gh.writes()[-1]
    self.assertEqual((method, path), ("POST", "repos/acme/widget/pulls"))
    self.assertEqual({k: payload[k] for k in ("title", "head", "base")}, {"title": "Release 1.3.0", "head": "release/1.3.0", "base": "main"})
    self.assertIn(NOTES_START + "\n## [1.3.0]", payload["body"])
    self.assertEqual(outputs(run), {"version": "1.3.0", "branch": "release/1.3.0", "pull-request": "https://github.com/acme/widget/pull/1"})

def test_cut_with_bump_and_version_overrides(self):
    for kwargs, expected in (({"bump": "major"}, "2.0.0"), ({"version": "1.5.0"}, "1.5.0")):
        with self.subTest(**kwargs):
            run = fresh_run()                                     # new Origin + checkout per case
            self.assertEqual(cut(run, ref="refs/heads/dev", dry_run=True, **kwargs), 0)
            self.assertEqual(outputs(run)["version"], expected)
def test_cut_create_only_push_never_touches_an_existing_branch(self):
    # StatefulGh hides release/* from matching-refs (simulated race) while origin already has release/1.3.0 at dev^:
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertEqual(origin.rev("refs/heads/release/1.3.0"), before)
    self.assertIn("CIK-REL-002", stderr)
def test_cut_rerun_resumes_at_the_pr_step(self):                   # release/1.3.0 already carries "chore(release): 1.3.0", no PR
    self.assertEqual(cut(run, ref="refs/heads/dev"), 0)
    self.assertEqual(origin.rev("refs/heads/release/1.3.0"), before)    # no new commit
    self.assertEqual([c[:2] for c in gh.writes()], [("POST", "repos/acme/widget/pulls")])
def test_cut_rerun_refuses_when_dev_moved_to_another_version(self):
    # release/1.3.0 carries "chore(release): 1.3.0", no PR; then dev gains "feat(api)!: drop v1 search (#14)" -> computed 2.0.0
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.3.0", stderr)
    self.assertEqual(gh.writes(), [])
def test_cut_refuses_when_the_resumable_branch_already_has_a_pr(self):   # release/1.3.0 with its release commit and open PR 7
    self.assertEqual(cut(run, ref="refs/heads/dev"), 1)
    self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.3.0 (https://github.com/acme/widget/pull/7)", stderr)

def test_refresh_rejects_bad_branch_names(self):
    for ref in ("refs/heads/release/1.2", "refs/heads/release/v1.3.0", "refs/heads/release/01.3.0", "refs/heads/dev"):
        self.assertEqual(refresh(run, ref=ref), 1); self.assertIn(f"CIK-REL-005 {ref.removeprefix('refs/heads/')} is not release/X.Y.Z", stderr)
def test_refresh_rejects_a_version_not_above_the_last_release(self):   # origin has release/1.2.0 at main
    self.assertEqual(refresh(run_at("release/1.2.0"), ref="refs/heads/release/1.2.0"), 1)
    self.assertIn("CIK-REL-005 1.2.0 is not greater than the last release 1.2.0", stderr)
def test_refresh_rejects_an_existing_tag(self):                       # tag v1.3.0 created on another commit, not on main
    self.assertEqual(refresh(run_at("release/1.3.0"), ref="refs/heads/release/1.3.0"), 1)
    self.assertIn("CIK-REL-004 tag v1.3.0 already exists", stderr)
    self.assertEqual(gh.writes(), [])

def test_refresh_twice_makes_one_commit(self):
    # after cut: cherry-pick -x the dev fix "fix(api): trim input (#15)" onto release/1.3.0 and push
    self.assertEqual(refresh(run_at("release/1.3.0"), ref="refs/heads/release/1.3.0"), 0)
    self.assertEqual(origin.subject("refs/heads/release/1.3.0"), "chore(release): refresh 1.3.0")
    first = origin.rev("refs/heads/release/1.3.0")
    self.assertEqual(refresh(run_at("release/1.3.0"), ref="refs/heads/release/1.3.0"), 0)
    self.assertEqual(origin.rev("refs/heads/release/1.3.0"), first)
    self.assertEqual(len([c for c in gh.writes() if c[0] == "PATCH"]), 1)

def test_refresh_on_a_later_day_keeps_the_heading_date(self):        # after cut on 2026-12-07
    before = origin.rev("refs/heads/release/1.3.0")
    self.assertEqual(refresh(run_at("release/1.3.0", today="2026-12-09"), ref="refs/heads/release/1.3.0"), 0)
    self.assertEqual(origin.rev("refs/heads/release/1.3.0"), before)
    self.assertIn("(2026-12-07)", origin.show("refs/heads/release/1.3.0", "CHANGELOG.md"))
def test_refresh_opens_the_pr_for_a_hand_made_hotfix_branch(self):   # release/1.2.1 = main + "fix(api): crash (#16)"
    self.assertEqual(refresh(run_at("release/1.2.1"), ref="refs/heads/release/1.2.1"), 0)
    self.assertEqual(origin.subject("refs/heads/release/1.2.1"), "chore(release): refresh 1.2.1")
    self.assertEqual(gh.created_prs[0]["title"], "Release 1.2.1"); self.assertEqual(gh.created_prs[0]["base"], "main")
def test_refresh_replaces_only_the_marked_notes_block(self):
    # PR 1 body = release_pr_body("1.3.0", old_notes) with every "- [ ]" ticked to "- [x]" and "Owner note." after NOTES_END;
    # then the cherry-pick "fix(api): trim input (#15)" is pushed
    self.assertEqual(refresh(run_at("release/1.3.0"), ref="refs/heads/release/1.3.0"), 0)
    body = gh.prs[1]["body"]
    self.assertNotIn("- [ ]", body)
    self.assertIn("- [x]", body); self.assertIn("Owner note.", body); self.assertIn("trim input", body)
def test_refresh_appends_notes_block_when_markers_were_removed(self):   # PR 1 body = "Owner text only."
    self.assertEqual(refresh(run_at("release/1.3.0"), ref="refs/heads/release/1.3.0"), 0)
    body = gh.prs[1]["body"]
    self.assertTrue(body.startswith("Owner text only.\n\n" + NOTES_START + "\n## [1.3.0]"))
    self.assertTrue(body.endswith(NOTES_END))
def test_release_pr_body_names_markers_and_merge_method(self):
    body = release_pr_body("1.3.0", "## [1.3.0] notes")
    self.assertEqual(body.count(NOTES_START), 1); self.assertEqual(body.count(NOTES_END), 1)
    self.assertIn("merge commit", body); self.assertIn("release/1.3.0", body)
def test_report_escapes_workflow_commands(self):
    with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), redirect_stdout(io.StringIO()) as out:
        code = report(ReleaseError("CIK-REL-002 x\n::error::pwned 100%"))
    self.assertEqual(code, 1)
    self.assertEqual(out.getvalue(), "::error title=CIK-REL-002::CIK-REL-002 x%0A::error::pwned 100%25\n")
```

- [ ] **Step 2: Run** `python -m unittest tests.test_release_flow_cut_refresh -v`. Expected: FAIL, `ci_kit.release.flow` missing.

- [ ] **Step 3: Implement `cut` and `refresh` in `flow.py`** following design 5.1 "What each command does". Decisions the design leaves open, fixed here:
  - Open release branches: `GET repos/{r}/git/matching-refs/heads/release/`. Open PR lookup: `GET repos/{r}/pulls?state=open&head={owner}:{branch}` (plus `&base=main` for release PRs, `&base=dev` for back-merges), keeping only a pull request whose `head.repo.full_name` is this repository.
  - `cut` order: ref check (001) → compute `last`, range on `HEAD`, `next_version` (exit 3 here) → release-branch check: none → continue; exactly `release/<computed>` whose tip subject is `chore(release): <computed>`, no open PR, and whose tip's parent is `HEAD` → jump to the PR step (skipping the ancestor and tag checks); the same branch with another parent → 002 (cut from another commit); anything else → 002 → `git merge-base --is-ancestor origin/main HEAD` else 003 (link: the open PR into `dev` from this repository whose head starts `back-merge/`) → tag check `GET repos/{r}/git/ref/tags/v<V>` (404 = absent) else 004 → dry run → `prepare` with `date=run.today` → `git switch -c release/<V>`, `git add -- <paths>`, `git commit -m "chore(release): <V>"` → push.
  - Create-only push (design 5.1 step 6): `git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push --force-with-lease=refs/heads/release/<V>: origin HEAD:refs/heads/release/<V>` (empty expected value = the ref must not exist). The credential-helper prefix is the one pinned for the existing enrich job at `tests/test_privileged_workflow_hardening.py:245-247`. The push runs with `--porcelain`; only a lease rejection (`[rejected] (stale info)` for the ref) → `CIK-REL-002 finish or cancel the open release first: release/<V>`; any other refusal → `git push origin HEAD:refs/heads/release/<V> was refused: <summary>` followed by each `remote:` line. Release commits go through Git, not the Git Data API (design section 7 leaves the choice): local bare repositories then exercise the real push semantics in tests.
  - Refresh renders from a private copy of the renderer (`private_renderer`), taken before the move below; after the move it refuses a branch that tracks the renderer's original path: `the notes renderer <path> is tracked by release/<V>: a release branch must not carry the toolkit's files; remove the path from the branch and run the `Release` workflow on release/<V>`. Refresh works on the branch tip: fetch `release/<V>` first; `HEAD` an ancestor of the tip → switch to the tip; the branch no longer contains `HEAD` → fail (`release/<V> no longer contains <head>, the commit this run checked out ...`). Refresh push: same credential prefix, `git push --porcelain origin HEAD:refs/heads/release/<V>` (fast-forward only); a `[rejected]` summary → `release/<V> moved while this run refreshed it (<summary>): run the `Release` workflow on release/<V> to refresh its new tip`; any other refusal as in `cut`.
  - Refresh date: if `section_at(repo, "HEAD", V)` exists, reuse the `(YYYY-MM-DD)` at the end of its heading line; otherwise `run.today`. The renderer replaces a top section of the same version whatever its date, so passing `run.today` would rewrite the heading; reusing the date is what keeps a refresh on a later day a no-op.
  - PR step (shared by `cut` and `refresh`): open PR exists → `PATCH repos/{r}/pulls/{n}` with `replace_notes_block(body, notes)` only when it differs; none → `POST repos/{r}/pulls` with `title`, `head`, `base: main`, `body: release_pr_body(V, notes)`. On the resumed `cut` path, `notes = section_at(repo, "origin/release/<V>", V)` after `git fetch origin release/<V>`.
  - `release_pr_body` text (exact):

```text
This pull request releases {version}. Merge it with a merge commit; `main` allows no other method.

Merging tags the merge commit `v{version}`, creates the GitHub Release from the notes below, runs the publish job when the repository has one, and opens `back-merge/v{version}` into `dev`, which the release automation merges.

Before merging
- [ ] The notes below describe this release. To fix an entry, edit the source pull request's title or body, then run the `Release` workflow on `release/{version}`.
- [ ] Every fix for this release was merged into `dev` first and cherry-picked here with `git cherry-pick -x`.
- [ ] `Release guard` and the required checks are green.

After merging
- [ ] The Release run on `main` finished: tag, GitHub Release, publish (if any) and back-merge.
- [ ] The back-merge pull request into `dev` merged.

To cancel, close this pull request and delete `release/{version}`; the next cut computes the same version.

<!-- ci-kit:release-notes:start -->
{notes}
<!-- ci-kit:release-notes:end -->
```

  - Dry-run summary (Markdown appended to `run.step_summary`): `### Release <V> (dry run)`, the commit subjects as a bullet list, then the notes. A commit whose subject comes from a pull request's commit override is flagged in that list (for example `(override from #N)`), so the operator sees that a pull request body, not the commit, decided the entry; the job log carries the engine's notice too.
  - `Gh` error detail (open item of Plan 1 Task 1): `Gh.api` reports an HTTP failure as `gh api METHOD PATH failed: HTTP N` and drops the rest of `gh`'s stderr (for example `Validation Failed`), so a bare `HTTP 422` on PR creation cannot be diagnosed. Fix it, test first, before any write command of this task ships.
  - Generated subjects (review M6), decided: `commits.is_generated` accepts exactly `chore(release): X.Y.Z`, `chore(release): refresh X.Y.Z`, `Release X.Y.Z (#N)`, `Back-merge release X.Y.Z (#N)` and Release Please's release commits; a human `chore(release): …` subject stays in the range. Only the caller's refresh `if` still keys on the prefix.
  - Same version below the top (review M1), decided: move it to the top. The renderer removes every section of the version, wherever it is, and writes the new one on top.
  - Outputs: `version`, `branch`, `pull-request` (the PR `html_url`), empty strings for keys a path does not produce.
- [ ] **Step 4: Add codes 001-005 to `CODES` and write their five runbooks.**
- [ ] **Step 5: Run** `python -m unittest tests.test_release_flow_cut_refresh tests.test_ci_kit_codes -v`, then `python scripts/validate.py --static`. Expected: all PASS.
- [ ] **Step 6: Commit**

```bash
git add tools/ci_kit/release/flow.py tools/ci_kit/codes.py docs/errors/CIK-REL-00[1-5].md tests/test_release_flow_cut_refresh.py
git commit -m "feat(release): cut and refresh release branches"
```

---

### Task 3: `guard` and `tag`

**Files:**
- Modify: `tools/ci_kit/release/flow.py`
- Modify: `tools/ci_kit/codes.py`; Create: `docs/errors/CIK-REL-006.md` … `CIK-REL-011.md`
- Test: `tests/test_release_flow_guard_tag.py`

**Interfaces:**
- Consumes: Task 1 `check`, `section_at`; Task 2 `Run`, `RELEASE_BRANCH`, `report`, `write_outputs`.
- Produces: `guard(run: Run, *, head_ref: str, head_repository: str) -> int` (run on a checkout of the PR head SHA); `tag(run: Run, *, sha: str) -> int` (outputs `released`, `version`, `tag`, `sha`).
- Codes:

| Code | Registry text | Message |
|---|---|---|
| `CIK-REL-006` | Pull request into main is not a release | `CIK-REL-006 only \`release/X.Y.Z\` merges into \`main\`; retarget this PR to \`dev\`` (exact, design 5.1) |
| `CIK-REL-007` | Release branch does not contain main | `CIK-REL-007 <head_ref> does not contain main: merge origin/main into it and push` |
| `CIK-REL-008` | Release branch is not prepared | `CIK-REL-008 <head_ref> is not prepared: <problems joined by "; ">; run the `Release` workflow on <head_ref>`, or for an unreadable version file `CIK-REL-008 <head_ref> is not prepared: <error>; fix it on the branch and push` |
| `CIK-REL-009` | Release tag points at another commit | `CIK-REL-009 tag v<V> points at <other>, not <sha>; a release tag is never moved` |
| `CIK-REL-010` | Release merge has no CHANGELOG section | `CIK-REL-010 CHANGELOG.md at <sha> has no <V> section on top` |
| `CIK-REL-011` | Release merge tree differs from the release branch | `CIK-REL-011 merge commit <sha> does not have the tree of release/<V>` |

  `guard` reuses `CIK-REL-004` (tag exists) and `CIK-REL-005` (not greater than last).
  `check_version_files` raises a `ReleaseError` for a `plain` file that is not a single version line instead of returning a problem, so `guard` must expect that error from the check and report it rather than read it as a problem list.

- [ ] **Step 1: Write the failing tests.** Guard fixture: after a real `cut` (Task 2) checked out at the release branch tip. Tag fixture: release PR merged into `main` with `Origin.merge("release/1.3.0", "main", "Release 1.3.0 (#1)")`, `StatefulGh` PR 1 with `merged_at`, `base.ref: "main"`, `merge_commit_sha: <merge sha>`, `head: {ref: "release/1.3.0", sha: ..., repo: {full_name: "acme/widget"}}`.

```python
def test_guard_passes_at_a_fixed_point(self):
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="acme/widget"), 0)
    self.assertEqual(gh.calls, [])                       # offline: a PR title edited after rendering cannot fail it
def test_guard_rejects_non_release_heads(self):
    for head in ("feature/x", "dev", "release/1.3", "back-merge/v1.2.0"):
        self.assertEqual(guard(run, head_ref=head, head_repository="acme/widget"), 1)
        self.assertIn("CIK-REL-006 only `release/X.Y.Z` merges into `main`; retarget this PR to `dev`", stderr)
def test_guard_rejects_fork_release_head(self):
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="fork/widget"), 1)
    self.assertIn("CIK-REL-006 only `release/X.Y.Z` merges into `main`; retarget this PR to `dev`", stderr)
def test_guard_rejects_existing_tag(self):                # tag v1.3.0 fetched into the checkout
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="acme/widget"), 1); self.assertIn("CIK-REL-004 tag v1.3.0 already exists", stderr)
def test_guard_rejects_version_not_above_last(self):      # main tagged v1.3.0 meanwhile (and merged into the head)
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="acme/widget"), 1); self.assertIn("CIK-REL-005 1.3.0 is not greater than the last release 1.3.0", stderr)
def test_guard_requires_main_in_the_head(self):           # hotfix release v1.2.1 merged into main after the cut
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="acme/widget"), 1)
    self.assertIn("CIK-REL-007 release/1.3.0 does not contain main: merge origin/main into it and push", stderr)
def test_guard_rejects_stale_notes(self):                # cherry-pick pushed, no refresh
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="acme/widget"), 1)
    self.assertIn(f"CIK-REL-008 release/1.3.0 is not prepared: CHANGELOG.md top section was rendered from {old}, the branch head is {new}; run the `Release` workflow on release/1.3.0", stderr)
def test_guard_rejects_stale_version_file(self):          # commit on the head resets version.txt to "1.2.0\n", then refresh-free
    self.assertEqual(guard(run, head_ref="release/1.3.0", head_repository="acme/widget"), 1)
    problems = check_version_files(repo, config, "1.3.0")
    self.assertIn("CIK-REL-008 release/1.3.0 is not prepared: ", stderr)
    self.assertIn(problems[-1], stderr)

def test_tag_creates_lightweight_tag_and_release(self):
    self.assertEqual(tag(run, sha=merge), 0)
    self.assertEqual(git(origin.path, "cat-file", "-t", "refs/tags/v1.3.0"), "commit")
    self.assertEqual(origin.rev("refs/tags/v1.3.0"), merge)
    release = gh.releases["v1.3.0"]
    self.assertEqual((release["name"], release["make_latest"]), ("v1.3.0", "true"))
    self.assertEqual(release["body"], section_at(repo, merge, "1.3.0"))
    self.assertEqual(outputs(run), {"released": "true", "version": "1.3.0", "tag": "v1.3.0", "sha": merge})
def test_tag_not_a_release_merge(self):                  # push of a non-release merge
    self.assertEqual(tag(run, sha=other), 0)
    self.assertIn("not a release merge, nothing to do", stdout)
    self.assertEqual(outputs(run), {"released": "false", "version": "", "tag": "", "sha": ""})
    self.assertEqual(gh.writes(), [])
def test_tag_rejects_fork_release_head(self):             # PR 1 head.repo.full_name = "acme/widget-fork"
    self.assertEqual(tag(run, sha=merge), 1)               # a merged release commit no pull request explains
    self.assertIn("has it as its merge commit (rejected: https://github.com/acme/widget/pull/1 has its head in "
                  "acme/widget-fork): merge a release only through its release pull request", stderr)
    self.assertEqual(gh.writes(), [])
def test_tag_rejects_pr_whose_merge_commit_is_another_sha(self):   # PR 1 merge_commit_sha = "f" * 40
    self.assertEqual(tag(run, sha=merge), 1)
    self.assertIn("has it as its merge commit: merge a release only through its release pull request", stderr)
    self.assertEqual(gh.writes(), [])
def test_tag_accepts_existing_tag_at_the_same_sha(self):  # refs/tags/v1.3.0 pre-created at merge
    self.assertEqual(tag(run, sha=merge), 0)
    self.assertEqual([c[:2] for c in gh.writes()], [("POST", "repos/acme/widget/releases")])
    self.assertEqual(outputs(run)["released"], "true")
def test_tag_refuses_tag_at_another_sha(self):            # refs/tags/v1.3.0 pre-created at merge^1
    self.assertEqual(tag(run, sha=merge), 1)
    self.assertIn(f"CIK-REL-009 tag v1.3.0 points at {first_parent}, not {merge}; a release tag is never moved", stderr)
    self.assertNotIn("releases", " ".join(path for _, path, _ in gh.writes()))
def test_tag_updates_release_body_only_when_it_differs(self):   # tag at merge; Release id 5 with body "x"
    self.assertEqual(tag(run, sha=merge), 0)
    self.assertEqual([c[:2] for c in gh.writes()], [("PATCH", "repos/acme/widget/releases/5")])
    self.assertEqual(tag(run, sha=merge), 0)
    self.assertEqual(len(gh.writes()), 1)
def test_tag_requires_changelog_section(self):            # release branch whose CHANGELOG top section is 1.2.0, merged as PR 1
    self.assertEqual(tag(run, sha=merge), 1)
    self.assertIn(f"CIK-REL-010 CHANGELOG.md at {merge} has no 1.3.0 section on top", stderr)
    self.assertEqual(gh.writes(), [])
def test_tag_requires_merge_tree_equal_to_release_head(self):   # merge commit made with an extra file absent from its second parent
    self.assertEqual(tag(run, sha=merge), 1)
    self.assertIn(f"CIK-REL-011 merge commit {merge} does not have the tree of release/1.3.0", stderr)
    self.assertEqual(gh.writes(), [])
```

- [ ] **Step 2: Run** `python -m unittest tests.test_release_flow_guard_tag -v`. Expected: FAIL, `guard`/`tag` not defined.
- [ ] **Step 3: Implement.**
  - `guard`: order = head name and same-repository (006) → `V > last_tag(repo)` (005) → `GET`-free tag check through `git rev-parse -q --verify refs/tags/v<V>` (the checkout fetched tags; the check stays offline) (004) → `git merge-base --is-ancestor origin/main HEAD` (007) → `check(repo, version=V, config=run.config)` (008).
  - `tag`: one `GET repos/{r}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100`; among the pull requests with `merge_commit_sha == sha` that have `merged_at` set, `base.ref == "main"` and `head.repo.full_name == run.repository`, the one whose `head.ref` matches `RELEASE_BRANCH` is the release PR (accepted PRs without a release head: not a release merge). When none was accepted and the second parent of `sha` has a generated subject (`is_generated`), fail without a code: `<sha> merges the release commit <p2> (<subject>) but none of the last 100 closed pull requests into main from <repo> has it as its merge commit (rejected: <url> <reason>; ...): merge a release only through its release pull request. Re-run this job if the list lagged behind the merge; otherwise release the merged state as the next patch through a hotfix`. Then: `<sha>^2` must equal the PR's `head.sha` and `git rev-parse <sha>^{tree}` must equal `<sha>^2^{tree}` (011; the R5 fallback of design section 8, kept active so a platform difference refuses instead of tagging an unreviewed tree); a second parent missing from the checkout fails with its own message (fetch-depth 0); `section_at(repo, sha, V)` (010); tag: `POST repos/{r}/git/refs {"ref": "refs/tags/v<V>", "sha": sha}`, on 422 read `GET repos/{r}/git/ref/tags/v<V>` and compare `object.sha` (same → continue, other → 009); Release: `GET repos/{r}/releases/tags/v<V>`, 404 → `POST repos/{r}/releases {"tag_name", "name": "v<V>", "body", "make_latest": "true"}`, else `PATCH repos/{r}/releases/{id} {"body"}` when the body differs.
- [ ] **Step 4: Add codes 006-011 and their runbooks.**
- [ ] **Step 5: Run** `python -m unittest tests.test_release_flow_guard_tag tests.test_ci_kit_codes -v`, then `python scripts/validate.py --static`. Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "feat(release): guard release pull requests and tag release merges"` (with the files above added).

---

### Task 4: `back_merge` state machine

**Files:**
- Modify: `tools/ci_kit/release/flow.py`
- Modify: `tools/ci_kit/codes.py`; Create: `docs/errors/CIK-REL-012.md` … `CIK-REL-014.md`
- Test: `tests/test_release_flow_back_merge.py`

**Interfaces:**
- Consumes: Task 2 `Run`, `report`, `write_outputs`.
- Produces: `back_merge(run: Run, *, tag: str, sha: str, timeout_minutes: int = 45, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> int`, output `pull-request`. Constants `MERGEABLE_WAIT_SECONDS = 60`, `MERGEABLE_POLL_SECONDS = 5`, `MERGE_POLL_SECONDS = 30`, `CONFLICT_MARKER = "<!-- ci-kit:back-merge-conflict -->"`, `MAX_TIMEOUT_MINUTES = 50`.
- Codes:

| Code | Registry text | Message |
|---|---|---|
| `CIK-REL-012` | Back-merge branch does not contain the release | `CIK-REL-012 back-merge/v<V> exists but does not contain <sha>` |
| `CIK-REL-013` | Back-merge conflicts with dev | `CIK-REL-013 back-merge/v<V> conflicts with dev: resolution steps are on <url>; ` + `auto-merge stays armed` when armed, else `auto-merge is not armed, re-run the back-merge job after resolving the conflict` |
| `CIK-REL-014` | Back-merge did not merge in time | `CIK-REL-014 <url> was not merged within <N> minutes; ` + `auto-merge stays armed` when armed, else `auto-merge is not armed (<reason>), re-run the back-merge job`; + `; the last poll failed: <error>` when the last poll failed; or `CIK-REL-014 <url> was closed without merging` |
| `CIK-REL-015` | Back-merge was merged without a merge commit | `CIK-REL-015 <url> was merged without a merge commit: <sha> is not in dev; re-run the back-merge job to open a new pull request and let it merge with a merge commit` |

- [ ] **Step 1: Write the failing tests**, one per starting state (design 5.9 item 4: "from every starting state"). Fixture: tagged release merge `M` on `main`, `dev` without it; `StatefulGh`; `clock`/`sleep` fakes where `sleep(s)` advances `clock` by `s`.

```python
def test_back_merge_done_when_release_is_in_dev(self):          # dev already merged M
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M), 0); self.assertEqual(gh.writes(), [])
def test_back_merge_from_nothing(self):
    # pr_script: [{"mergeable": None}, {"mergeable": True}] then [{"merged": True}]
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 0)
    self.assertEqual(origin.rev("refs/heads/back-merge/v1.3.0"), M)
    self.assertEqual(gh.created_prs[0]["title"], "Back-merge release 1.3.0"); self.assertEqual(gh.created_prs[0]["base"], "dev")
    self.assertTrue(gh.auto_merge_armed(1, "MERGE"))
    self.assertEqual(outputs(run), {"pull-request": "https://github.com/acme/widget/pull/1"})
def test_back_merge_reuses_existing_branch_and_pr(self):        # back-merge/v1.3.0 at M and open PR 3 exist; PR merges on first poll
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 0)
    paths = [(m, p) for m, p, _ in gh.writes()]
    self.assertNotIn(("POST", "repos/acme/widget/git/refs"), paths); self.assertNotIn(("POST", "repos/acme/widget/pulls"), paths)
    self.assertEqual(outputs(run), {"pull-request": "https://github.com/acme/widget/pull/3"})
def test_back_merge_does_not_rearm_armed_auto_merge(self):      # GraphQL query answers autoMergeRequest {mergeMethod: MERGE}
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 0)
    self.assertFalse(any("enablePullRequestAutoMerge" in str(payload) for _, _, payload in gh.calls))
def test_back_merge_keeps_a_branch_the_owner_advanced(self):    # back-merge/v1.3.0 = M + "Merge origin/dev" resolution commit R
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 0)
    self.assertEqual(origin.rev("refs/heads/back-merge/v1.3.0"), R)
    self.assertNotIn(("POST", "repos/acme/widget/git/refs"), [(m, p) for m, p, _ in gh.writes()])
def test_back_merge_refuses_a_foreign_branch(self):             # back-merge/v1.3.0 exists at dev, without M
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 1)
    self.assertIn(f"CIK-REL-012 back-merge/v1.3.0 exists but does not contain {M}", stderr)
    self.assertEqual(gh.writes(), [])
def test_back_merge_conflict_comments_once_and_fails(self):
    # pr_script for PR 1: mergeable False on every poll
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 1)
    self.assertIn("CIK-REL-013 back-merge/v1.3.0 conflicts with dev: resolution steps are on https://github.com/acme/widget/pull/1; auto-merge stays armed", stderr)
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 1)
    comments = gh.comments[1]
    self.assertEqual(len(comments), 1)
    self.assertTrue(comments[0].startswith(CONFLICT_MARKER))
    self.assertIn("git switch back-merge/v1.3.0", comments[0]); self.assertIn("git merge origin/dev", comments[0])
def test_back_merge_unknown_mergeability_after_60s_waits_for_merge(self):  # mergeable None until clock passes 60 s, merged at 120 s
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 0)
    self.assertGreaterEqual(c(), 120)
    self.assertNotIn(("POST", "repos/acme/widget/issues/1/comments"), [(m, p) for m, p, _ in gh.writes()])
def test_back_merge_times_out(self):
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, timeout_minutes=2, clock=c, sleep=s), 1)
    self.assertIn("CIK-REL-014 https://github.com/acme/widget/pull/1 was not merged within 2 minutes; auto-merge stays armed", stderr)
def test_back_merge_closed_pr_fails(self):                      # after mergeable True, PR 1 state "closed", merged False
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 1)
    self.assertIn("CIK-REL-014 https://github.com/acme/widget/pull/1 was closed without merging", stderr)
def test_back_merge_falls_back_to_direct_merge_when_auto_merge_is_refused(self):
    # mutation answers {"errors": [{"message": "Pull request is in clean status"}]}; pulls/1 has mergeable True, mergeable_state "clean", head.sha M
    self.assertEqual(back_merge(run, tag="v1.3.0", sha=M, clock=c, sleep=s), 0)
    self.assertIn(("PUT", "repos/acme/widget/pulls/1/merge", {"merge_method": "merge", "sha": M}), gh.writes())
    self.assertIn("::warning::auto-merge unavailable (Pull request is in clean status); merging in this run when the checks pass", stdout)
def test_back_merge_validates_inputs(self):     # caller errors: no CIK code, the message names the bad input
    for kwargs, word in (({"tag": "1.3.0"}, "tag"), ({"sha": "abc"}, "sha"), ({"timeout_minutes": 0}, "timeout"), ({"timeout_minutes": 51}, "timeout")):
        with self.subTest(**kwargs):
            self.assertEqual(back_merge(run, **{"tag": "v1.3.0", "sha": M, **kwargs}), 1)
            self.assertIn(word, stderr)
    self.assertEqual(gh.calls, [])
```

- [ ] **Step 2: Run** `python -m unittest tests.test_release_flow_back_merge -v`. Expected: FAIL.
- [ ] **Step 3: Implement** design 5.5 steps 1-6, each run from the top:
  1. `git fetch origin dev`; `git merge-base --is-ancestor <sha> origin/dev` → output empty `pull-request`, return 0.
  2. `GET repos/{r}/git/ref/heads/back-merge/v<V>`: 404 → `POST repos/{r}/git/refs {"ref": "refs/heads/back-merge/v<V>", "sha": sha}`; present → `git fetch origin back-merge/v<V>` and require `sha` to be an ancestor of it (012).
  3. Open PR (`head={owner}:back-merge/v<V>`, `base=dev`, head repository this repository) or `POST repos/{r}/pulls {"title": "Back-merge release <V>", "head", "base": "dev", "body"}` with body: ``Merges release <V> (`v<V>`, <sha>) back into `dev` so that `main` is an ancestor of `dev` again. The release automation merges it with a merge commit; do not squash or rebase it.``
  4. GraphQL through `gh.api("POST", "graphql", {"query": ..., "variables": {"id": node_id}})`: query `node(id:) { ... on PullRequest { autoMergeRequest { mergeMethod } } }`; unless it is armed with `MERGE`, mutation `enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: MERGE})`. A `ReleaseError`, a response with `errors`, or `data` without the confirmation switches to direct mode (R1 fallback, design section 8) and prints `::warning::auto-merge unavailable (<message>); merging in this run when the checks pass`.
  5. Poll `GET pulls/{n}` every `MERGEABLE_POLL_SECONDS` up to `MERGEABLE_WAIT_SECONDS` while `mergeable` is `None`; `False` → post the conflict comment unless a comment with `CONFLICT_MARKER` exists (`GET repos/{r}/issues/{n}/comments`), then 013. The comment's paragraph after the steps follows the mode (armed or direct).
  6. Poll every `MERGE_POLL_SECONDS` until `timeout_minutes`; a poll that fails without a status or with a 5xx is retried until the timeout and a 4xx fails: `merged` → re-check that `sha` is an ancestor of `origin/dev` (else 015), then 0; `state == "closed"` → 014; direct mode and `mergeable_state == "clean"` → `PUT repos/{r}/pulls/{n}/merge {"merge_method": "merge", "sha": head.sha}` (the `--match-head-commit` guard of R1). Timeout → 014.
  Both GraphQL calls go through `Gh.api("POST", "graphql", payload)`, which Plan 1 implements as `gh api --method POST graphql --input -` with the payload as the JSON body.
- [ ] **Step 4: Add codes 012-014 and runbooks** (013's Fix section carries the same four commands as the PR comment).
- [ ] **Step 5: Run** `python -m unittest tests.test_release_flow_back_merge tests.test_ci_kit_codes -v`, then `python scripts/validate.py --static`. Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "feat(release): back-merge released commits into dev with auto-merge"`.

---

### Task 5: `ci-kit release` CLI group

**Files:**
- Modify: `tools/ci_kit/cli.py` (`main`, lines 202-235; new handler functions next to `_gate`)
- Test: `tests/test_ci_kit_release_cli.py`

**Interfaces:**
- Consumes: Tasks 2-4 command functions, Plan 1 `Gh`, `load_config`, `ReleaseError`.
- Produces: `def add_release_commands(sub: argparse._SubParsersAction) -> argparse._SubParsersAction` (returns the `release` group's subparsers; Plan 3 adds `doctor` to it). Subcommands and options:

| Command | Options |
|---|---|
| all | `--repo` (required), `--repository` (required, `OWNER/REPO`), `--github-output`, `--summary` |
| `cut` | `--ref` (required), `--bump {auto,patch,minor,major}` (default `auto`), `--version` (default `""` → `None`), `--dry-run` |
| `refresh` | `--ref` (required) |
| `guard` | `--head-ref`, `--head-repository` (both required) |
| `tag` | `--sha` (required) |
| `back-merge` | `--tag`, `--sha` (required), `--timeout-minutes` (int, default 45) |

  Each handler builds `Run(repo=Path(args.repo).resolve(), repository=args.repository, gh=Gh(args.repository), config=load_config(repo), today=datetime.now(timezone.utc).date().isoformat(), github_output=..., step_summary=...)` and returns the command's exit code; a `ReleaseError` from `load_config` returns `flow.report(error)`.

- [ ] **Step 1: Write the failing tests** (patch `ci_kit.release.flow.<command>` with `unittest.mock`, and `ci_kit.release.config.load_config`):

```python
def test_release_cut_passes_parsed_options(self):
    code = main(["release", "cut", "--repo", ".", "--repository", "acme/widget", "--ref", "refs/heads/dev", "--bump", "minor", "--version", "", "--dry-run"])
    self.assertEqual(code, 0)
    kwargs = cut.call_args.kwargs
    self.assertEqual((kwargs["ref"], kwargs["bump"], kwargs["version"], kwargs["dry_run"]), ("refs/heads/dev", "minor", None, True))
def test_release_exit_codes_propagate(self):
    for returned in (3, 1):
        cut.return_value = returned
        self.assertEqual(main(["release", "cut", "--repo", ".", "--repository", "acme/widget", "--ref", "refs/heads/dev"]), returned)
def test_release_rejects_unknown_bump(self):
    with self.assertRaises(SystemExit) as caught:
        main(["release", "cut", "--repo", ".", "--repository", "acme/widget", "--ref", "refs/heads/dev", "--bump", "huge"])
    self.assertEqual(caught.exception.code, 2)
def test_release_lists_its_commands(self):
    with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()) as out:
        main(["release", "--help"])
    for name in ("cut", "refresh", "guard", "tag", "back-merge"):
        self.assertIn(name, out.getvalue())
def test_release_back_merge_parses_timeout(self):
    main(["release", "back-merge", "--repo", ".", "--repository", "acme/widget", "--tag", "v1.3.0", "--sha", "a" * 40, "--timeout-minutes", "45"])
    self.assertEqual(back_merge.call_args.kwargs["timeout_minutes"], 45)
def test_invalid_declaration_is_reported_not_raised(self):   # load_config patched to raise ReleaseError("bad")
    with redirect_stderr(io.StringIO()) as err:
        self.assertEqual(main(["release", "tag", "--repo", ".", "--repository", "acme/widget", "--sha", "a" * 40]), 1)
    self.assertIn("bad", err.getvalue())
def test_existing_commands_are_unchanged(self):
    parser_names = cli_subcommands()                 # helper: the choices of main()'s top-level subparsers
    self.assertLessEqual({"plan", "doctor", "update", "add", "gate", "release"}, set(parser_names))
```

- [ ] **Step 2: Run** `python -m unittest tests.test_ci_kit_release_cli -v`. Expected: FAIL (`invalid choice: 'release'`).
- [ ] **Step 3: Implement** `add_release_commands` and call it from `main`. Import `flow`, `Gh`, `load_config` inside the handlers (lazy, like `_update` at `cli.py:89`).
- [ ] **Step 4: Run** `python -m unittest tests.test_ci_kit_release_cli tests.test_ci_kit_plan tests.test_ci_kit_gate -v`, then `python scripts/validate.py --static`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(cli): add the ci-kit release command group"`.

---

### Task 6: Four reusable workflows, input table, validator checks, hardening

**Files:**
- Create: `.github/workflows/release-branch.yml`, `release-guard.yml`, `release-tag.yml`, `release-back-merge.yml`
- Modify: `tools/ci_kit/inputs.py` (add `RELEASE_WORKFLOWS` after `WORKFLOWS`, line 12), `tools/ci_kit/workflow_inputs.json` (regenerate)
- Modify: `tests/test_ci_kit_inputs.py` (`test_table_matches_workflows`, lines 14-20, including its regenerate hint)
- Modify: `scripts/validate.py` (new function after `codeql_runner_workflow_errors`, line 1112; calls next to `ERRORS.extend(codeql_runner_workflow_errors(...))`, line 1643; a fixture loop like lines 1644-1648)
- Create: `tests/fixtures/release-flow-workflows/<workflow>/invalid-*.yml`
- Create: `tests/test_release_flow_workflows.py`
- Modify: `tests/test_privileged_workflow_hardening.py` (new class)

**Interfaces:**
- Produces: `RELEASE_WORKFLOWS: tuple[str, ...] = ("release-branch", "release-guard", "release-tag", "release-back-merge")`; `workflow_inputs.json` keys `docker-build, java-ci, node-ci, python-ci` plus these four; validator `release_flow_workflow_errors(path: Path, contract: str) -> list[str]` and constants `RELEASE_FLOW_JOB_PERMISSIONS`, `RELEASE_FLOW_TOKEN_PERMISSIONS` (below).
- Workflow interface (Task 7's caller depends on it):

| Workflow | Inputs (type, default) | Secrets | Outputs | Job id | Job `permissions` | App token `permission-*` |
|---|---|---|---|---|---|---|
| `release-branch.yml` | `mode` (string, required, `cut`/`refresh`), `bump` (string, `auto`), `version` (string, `""`), `dry-run` (boolean, `false`), `client-id` (string, required) | `RELEASE_APP_PRIVATE_KEY` (required) | `version`, `branch`, `pull-request` | `run` | `contents: read` | `contents: write`, `pull-requests: write`, `workflows: write` |
| `release-guard.yml` | none | none | none | `verify` | `contents: read`, `pull-requests: read` | — (uses `github.token`) |
| `release-tag.yml` | `client-id` | `RELEASE_APP_PRIVATE_KEY` | `released`, `version`, `tag`, `sha` | `tag` | `contents: read` | `contents: write`, `pull-requests: read` |
| `release-back-merge.yml` | `tag`, `sha`, `client-id` (string, required), `timeout-minutes` (number, `45`) | `RELEASE_APP_PRIVATE_KEY` | `pull-request` | `back-merge` | `contents: read` | `contents: write`, `pull-requests: write`, `workflows: write` |

  `workflows: write` follows the App permission set of design 5.8 and risk R3 (a back-merge or release branch whose history touches `.github/workflows/**`); drop it from both tokens if the rehearsal shows it is not needed. Required string inputs get `default: ""` in the table only where `extract_inputs` (`tools/ci_kit/inputs.py:17-26`) needs one: it reads `default` or falls back to `""`/`false`, and has no fallback for `number`, so `timeout-minutes` must declare `default: 45`.

- `release-branch.yml`, exact shape (the other three follow it; differences listed below):

```yaml
name: Release branch

on:
  workflow_call:
    inputs:
      mode: {type: string, required: true, description: "cut or refresh"}
      bump: {type: string, default: auto}
      version: {type: string, default: ""}
      dry-run: {type: boolean, default: false}
      client-id: {type: string, required: true}
    secrets:
      RELEASE_APP_PRIVATE_KEY: {required: true}
    outputs:
      version: {value: "${{ jobs.run.outputs.version }}"}
      branch: {value: "${{ jobs.run.outputs.branch }}"}
      pull-request: {value: "${{ jobs.run.outputs.pull-request }}"}

permissions:
  contents: read

jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    permissions:
      contents: read
    outputs:
      version: ${{ steps.release.outputs.version }}
      branch: ${{ steps.release.outputs.branch }}
      pull-request: ${{ steps.release.outputs.pull-request }}
    steps:
      - name: Check out repository        # actions/checkout pin, fetch-depth: 0, persist-credentials: false
      - name: Check out toolkit           # identical to .github/workflows/validate.yml:28-34
      - name: Set up Python               # setup-python pin, python-version "3.15"
      - name: Install ci-kit              # working-directory: ${{ runner.temp }}; set -euo pipefail, the two fleet locks with --require-hashes --no-deps, then .toolkit with --no-deps --no-build-isolation
      - name: Mint release token
        id: token
        uses: actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3.4.0
        with:
          client-id: ${{ inputs.client-id }}
          private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}
          owner: ${{ github.repository_owner }}
          repositories: ${{ github.event.repository.name }}
          permission-contents: write
          permission-pull-requests: write
          permission-workflows: write
      - name: Resolve release identity
        id: identity
        env:
          GH_TOKEN: ${{ steps.token.outputs.token }}
          APP_SLUG: ${{ steps.token.outputs.app-slug }}
        run: |
          id="$(gh api "users/${APP_SLUG}[bot]" --jq .id)"
          echo "name=${APP_SLUG}[bot]" >> "$GITHUB_OUTPUT"
          echo "email=${id}+${APP_SLUG}[bot]@users.noreply.github.com" >> "$GITHUB_OUTPUT"
      - name: Run release command
        id: release
        working-directory: ${{ runner.temp }}
        env:
          GH_TOKEN: ${{ steps.token.outputs.token }}
          CI_KIT_RENDERER: ${{ github.workspace }}/.toolkit/scripts/enrich_release_notes.py
          GIT_AUTHOR_NAME: ${{ steps.identity.outputs.name }}
          GIT_AUTHOR_EMAIL: ${{ steps.identity.outputs.email }}
          GIT_COMMITTER_NAME: ${{ steps.identity.outputs.name }}
          GIT_COMMITTER_EMAIL: ${{ steps.identity.outputs.email }}
          MODE: ${{ inputs.mode }}
          BUMP: ${{ inputs.bump }}
          VERSION: ${{ inputs.version }}
          DRY_RUN: ${{ inputs.dry-run }}
        run: |
          case "$MODE" in
            cut)
              args=(--bump "$BUMP" --version "$VERSION")
              if [[ "$DRY_RUN" == true ]]; then args+=(--dry-run); fi ;;
            refresh) args=() ;;
            *) echo "::error::mode must be cut or refresh" >&2; exit 2 ;;
          esac
          ci-kit release "$MODE" --repo "$GITHUB_WORKSPACE" --repository "$GITHUB_REPOSITORY" \
            --ref "$GITHUB_REF" --github-output "$GITHUB_OUTPUT" --summary "$GITHUB_STEP_SUMMARY" "${args[@]}"
```

  The identity lookup is the documented recipe of `actions/create-github-app-token` v3.4.0's README ("Get GitHub App User ID"). `client-id` receives the value of the org variable `RELEASE_APP_CLIENT_ID`, which holds the App's Client ID (the action's README defines the input as "GitHub App Client ID").
  - `release-guard.yml`: no token step, no identity step; checkout `ref: ${{ github.event.pull_request.head.sha }}`; run step env `GH_TOKEN: ${{ github.token }}`, `CI_KIT_RENDERER` as above, `HEAD_REF: ${{ github.head_ref }}`, `HEAD_REPOSITORY: ${{ github.event.pull_request.head.repo.full_name }}`; command `ci-kit release guard --repo "$GITHUB_WORKSPACE" --repository "$GITHUB_REPOSITORY" --head-ref "$HEAD_REF" --head-repository "$HEAD_REPOSITORY"`; job `timeout-minutes: 10`. Job id `verify`, no `name`, so the check context in the caller is `Release guard / verify` (design 5.4; Plan 3 confirms it before writing it into a ruleset).
  - `release-tag.yml`: checkout `ref: ${{ github.sha }}`; no identity step (it writes refs and releases only through the API); command `ci-kit release tag ... --sha "$GITHUB_SHA"`; job `timeout-minutes: 10`.
  - `release-back-merge.yml`: no identity step; env `TAG`, `SHA`, `TIMEOUT_MINUTES` from inputs; command `ci-kit release back-merge ... --tag "$TAG" --sha "$SHA" --timeout-minutes "$TIMEOUT_MINUTES"`; job `timeout-minutes: 60` (the CLI caps the wait at `MAX_TIMEOUT_MINUTES = 50`; the App token lives 60 minutes).

- Validator `release_flow_workflow_errors(path, contract)` reports, prefixed with the repository-relative path:
  1. the workflow root has no key other than `name`, `on`, `permissions`, `jobs` (`RELEASE_FLOW_ROOT_KEYS`); top-level `permissions` is exactly `{"contents": "read"}`;
  2. the only trigger is `workflow_call`, and the text contains no `pull_request_target`;
  3. every `actions/checkout@` step sets `persist-credentials: false`;
  4. a step named `Check out toolkit` has `with` exactly `{"repository": "${{ job.workflow_repository }}", "ref": "${{ job.workflow_sha }}", "path": ".toolkit", "persist-credentials": False}` (the shape `allure_publisher_workflow_errors` already pins at `scripts/validate.py:1781-1782`);
  5. job `permissions` equal `RELEASE_FLOW_JOB_PERMISSIONS[contract]`;
  6. `RELEASE_APP_PRIVATE_KEY` appears in the text if and only if `contract != "release-guard"`; when present it is declared `required: true` under `workflow_call.secrets` and used only as `private-key` of the one `actions/create-github-app-token@` step, whose `permission-*` inputs equal `RELEASE_FLOW_TOKEN_PERMISSIONS[contract]` and which comes after `Install ci-kit`;
  7. no job has `secrets: inherit`; no `run:` contains `${{`;
  8. each job's step names are exactly, in order, `Check out repository`, `Check out toolkit`, `Set up Python`, `Install ci-kit`, `Mint release token` (not in `release-guard`), `Resolve release identity` (only in `release-branch`), `Run release command`;
  9. per step name, `RELEASE_FLOW_STEP_SHAPES` fixes the action (`actions/checkout`, `actions/setup-python`, `actions/create-github-app-token`, or a run step) and the exact key set; every `uses` is pinned to a 40-character SHA; a `uses` that starts with `.` is refused; the token step is found by name or by action and must be one step with both;
  10. `Install ci-kit` has exactly `working-directory: ${{ runner.temp }}` and the run text `RELEASE_FLOW_LOCKED_INSTALL_RUN` in the three token-holding workflows, `RELEASE_FLOW_PLAIN_INSTALL_RUN` in `release-guard`;
  11. no job sets `env`, `defaults`, `container` or `services`; every job has `runs-on: ubuntu-latest` (`RELEASE_FLOW_RUNNER`).
  Module level: run it for the four workflows; every other `.github/workflows/*.yml` must not contain `RELEASE_APP_PRIVATE_KEY`; every `tests/fixtures/release-flow-workflows/<contract>/invalid-*.yml` must produce at least one error.
- Fixtures (each a copy of the real workflow with one breach): `release-branch/invalid-persist-credentials.yml`, `release-branch/invalid-toolkit-ref.yml` (`ref: main`), `release-branch/invalid-top-permissions.yml` (`contents: write`), `release-branch/invalid-token-before-install.yml`, `release-branch/invalid-inline-input.yml` (`run: echo ${{ inputs.version }}`), `release-branch/invalid-token-scope.yml` (adds `permission-administration: write`), `release-guard/invalid-app-secret.yml`, `release-guard/invalid-pull-request-target.yml`, `release-tag/invalid-secrets-inherit.yml`; added while executing: `release-branch/invalid-checkout-order.yml`, `invalid-install-source.yml`, `invalid-key-outside-token.yml`, `invalid-secret-optional.yml`, `invalid-step-action.yml`, `invalid-local-action.yml`, `invalid-step-keys.yml`, `invalid-job-env.yml`, `invalid-job-defaults.yml`, `invalid-job-container.yml`, `invalid-job-services.yml`, `invalid-root-env.yml`, `invalid-root-defaults.yml`, `invalid-runs-on.yml`, `release-tag/invalid-extra-step.yml`, `invalid-job-permissions.yml`, `invalid-token-step-action.yml`, `invalid-unlocked-install.yml` (27 fixtures in all).

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_ci_kit_inputs.py::test_table_matches_workflows` compares against `{name: extract_inputs(...) for name in (*WORKFLOWS.values(), *RELEASE_WORKFLOWS)}`; add `test_release_workflow_inputs`:

```python
def test_release_workflow_inputs(self):
    table = load_inputs()
    self.assertEqual(table["release-guard"], {})
    self.assertEqual(table["release-back-merge"]["timeout-minutes"], {"type": "number", "default": 45})
    self.assertEqual(set(table["release-branch"]), {"mode", "bump", "version", "dry-run", "client-id"})
    self.assertEqual(table["release-branch"]["dry-run"], {"type": "boolean", "default": False})
```

  - `tests/test_release_flow_workflows.py` extracts `release_flow_workflow_errors` and its two constants from `scripts/validate.py` with `ast` (the pattern of `tests/test_validation_entrypoints.py:259-263`): `test_real_workflows_pass` (all four → `[]`), `test_every_invalid_fixture_fails` (loop, `subTest` per file, non-empty), `test_each_breach_names_its_rule` (`invalid-toolkit-ref.yml` → an error containing `workflow_sha`; `invalid-app-secret.yml` → `RELEASE_APP_PRIVATE_KEY`), `test_workflows_pass_actionlint` (`actionlint -ignore 'property "workflow_(repository|sha)" is not defined'` over the four files, exit 0), `test_outputs_map_to_step_outputs` (each `workflow_call.outputs.<k>.value` is `${{ jobs.<job>.outputs.<k> }}` and the job output is `${{ steps.release.outputs.<k> }}`).
  - `tests/test_privileged_workflow_hardening.py`, new class `ReleaseFlowAppTokenTests` (docstring: "Regression guard: the App token exists only after the toolkit is installed and reaches only the ci-kit command."): `test_token_is_minted_after_install` (step index of `Mint release token` > `Install ci-kit` > `Check out toolkit`); `test_token_reaches_only_identity_and_command_steps` (the only steps whose text contains `steps.token.outputs.token` are `Resolve release identity` and `Run release command`); `test_token_is_scoped_to_this_repository` (`owner` and `repositories` values as in the YAML above); `test_no_checkout_persists_credentials`; `test_guard_holds_no_app_secret`; `test_called_workflow_never_exceeds_job_permissions` (each reusable job's `permissions` ⊆ the job permissions listed in the interface table — the caller side is Task 7).
- [ ] **Step 2: Run** `python -m unittest tests.test_ci_kit_inputs tests.test_release_flow_workflows tests.test_privileged_workflow_hardening -v`. Expected: FAIL (workflows and function missing).
- [ ] **Step 3: Write the four workflows**, add `RELEASE_WORKFLOWS`, regenerate the table with the updated hint command from `test_table_matches_workflows`, add the validator function, its module-level calls and the fixtures.
- [ ] **Step 4: Run** the Step 2 command, `actionlint -ignore 'property "workflow_(repository|sha)" is not defined' .github/workflows/*.yml examples/*.yml`, and `python scripts/validate.py --static`. Expected: PASS, no actionlint findings, `static validation: OK`.
- [ ] **Step 5: Commit** `git commit -m "feat(release): add the four reusable release-flow workflows"`.

---

### Task 7: `release` module renders both flows

**Files:**
- Modify: `copier.yml` (`_exclude`, lines 5-15; `release_mode`, lines 294-301: insert the new questions before it and change its `when`)
- Modify: `modules/release/template/.github/workflows/release.yml.jinja`, `modules/release/template/.ci/modules/release.yml.jinja`
- Create: `tests/fixtures/release-module/release-please-release.yml` (golden of today's render)
- Create: `tests/scenarios/modules/core-release-branch.yml`
- Modify: `tests/test_modules_render.py`, `tests/test_generated_output.py` (`SCENARIOS`, line 13), `tests/test_privileged_workflow_hardening.py` (`test_callers_grant_everything_the_jobs_request`, lines 219-233), `scripts/validate.py` (`invalid_cases`, next to the `release_mode components` case at line 2164), `docs/modules.md` (release row, line 15)

**Interfaces:**
- Consumes: Task 6 workflow interface and `load_inputs()`; Plan 1 `load_config` and `tools/ci_kit/schemas/release.v1.json`.
- Produces Copier questions (all `when` include `module == 'release'`):

| Question | Type, default | `when` adds | Validator (message must contain the question name) |
|---|---|---|---|
| `release_flow` | str, `release-please`, choices `[release-please, branch]` | — | choices |
| `release_bump_minor_pre_major` | bool, `true` | `release_flow == 'branch'` | — |
| `release_types` | yaml, `[feat, fix, deps, perf, refactor, revert, chore]` | same | non-empty list of unique strings matching `^[a-z][a-z0-9-]*$` |
| `release_version_files` | yaml, `[]` | same | list of mappings with exactly `path` (non-empty string, not absolute, no `..` segment) and `kind` in `[plain, annotated]` |
| `release_publish_workflow` | str, `""` | same | empty or `^\.github/workflows/[A-Za-z0-9._-]+\.ya?ml$` |
| `release_publish_permissions` | yaml, `{contents: read}` | `release_flow == 'branch' and release_publish_workflow` | mapping; keys in `[actions, attestations, checks, contents, deployments, discussions, id-token, issues, packages, pages, pull-requests, security-events, statuses]`; values in `[read, write, none]`; must contain `contents` |

  `release_mode` keeps its definition; its `when` becomes `"{{ module == 'release' and release_flow == 'release-please' }}"` (design 5.1: only read for that flow). `_exclude` gains `"{% if module == 'release' and release_flow == 'branch' %}.github/release-please{% endif %}"`; `.github/scripts/enrich_release_notes.py` keeps rendering for both flows until v5.

- Declaration template: unchanged output (`schema_version: 1`) for `release-please`; for `branch`:

```jinja
schema_version: 1
{%- if release_flow == 'branch' %}
flow: branch
bump_minor_pre_major: {{ release_bump_minor_pre_major | to_json }}
release_types: {{ release_types | to_json }}
version_files: {{ release_version_files | to_json }}
publish_workflow: {{ (release_publish_workflow or none) | to_json }}
publish_permissions: {{ (release_publish_permissions if release_publish_workflow else {'contents': 'read'}) | to_json }}
{%- endif %}
```

- Workflow template: `{% if release_flow == 'branch' %}<branch caller>{% else %}<today's file, unchanged>{% endif %}`. The branch caller is the design 5.1 YAML with these fixed details: every `${{ … }}` wrapped in `{% raw %}…{% endraw %}`; ci-kit references `quokkify/ci-kit/.github/workflows/<name>.yml@{{ toolkit_version }}`; job-level `permissions` on every ci-kit call (`create-release-branch`, `refresh-release-branch`, `tag-release`, `back-merge`: `{contents: read}`; `release-guard`: `{contents: read, pull-requests: read}`); `secrets: {RELEASE_APP_PRIVATE_KEY: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}}` on the four privileged calls; `with.client-id: ${{ vars.RELEASE_APP_CLIENT_ID }}` on them; `back-merge.with` = `{tag: ${{ needs.tag-release.outputs.tag }}, sha: ${{ needs.tag-release.outputs.sha }}, client-id: …}`; `create-release-branch.if` = `github.event_name == 'workflow_dispatch' && !startsWith(github.ref, 'refs/heads/release/')`; `refresh-release-branch.if` = `startsWith(github.ref, 'refs/heads/release/') && (github.event_name == 'workflow_dispatch' || (github.event_name == 'push' && !startsWith(github.event.head_commit.message, 'chore(release):'))) && !inputs.dry-run`; the `publish` job only `{% if release_publish_workflow %}`, `uses: ./{{ release_publish_workflow }}`, `permissions` rendered from `release_publish_permissions` in mapping order, `secrets: inherit`; without it `back-merge` has `needs: tag-release` and `if: needs.tag-release.outputs.released == 'true'`.

- [ ] **Step 1: Capture the golden before editing.** Render `release` with defaults and `toolkit_version=v99.0.0` (`render_tree(shared_template_repo(), None, {"module": "release", "toolkit_version": "v99.0.0"})`) and save `.github/workflows/release.yml` as `tests/fixtures/release-module/release-please-release.yml`.
- [ ] **Step 2: Write the failing tests** in `tests/test_modules_render.py` (new methods in `ModuleRenderTests` unless noted):

```python
def test_release_please_flow_renders_todays_workflow(self):
    tree = render_tree(shared_template_repo(), None, {"module": "release", "toolkit_version": "v99.0.0"})
    self.assertEqual(tree[".github/workflows/release.yml"], (ROOT / "tests/fixtures/release-module/release-please-release.yml").read_bytes())
    self.assertEqual(tree[".ci/modules/release.yml"], b"schema_version: 1\n")
def test_branch_flow_renders_exact_file_set(self):
    self.assertEqual(files_of(self.render("release", "release_flow=branch")), {
        ".copier-answers.release.yml", ".ci/modules/release.yml", ".github/workflows/release.yml", ".github/scripts/enrich_release_notes.py"})
def test_branch_flow_workflow_shape(self):
    jobs = yaml.safe_load(workflow)["jobs"]
    self.assertEqual(set(jobs), {"create-release-branch", "refresh-release-branch", "release-guard", "tag-release", "back-merge"})
    self.assertEqual(jobs["release-guard"]["name"], "Release guard")
    self.assertEqual(jobs["refresh-release-branch"]["if"], "startsWith(github.ref, 'refs/heads/release/') && (github.event_name == 'workflow_dispatch' || (github.event_name == 'push' && !startsWith(github.event.head_commit.message, 'chore(release):'))) && !inputs.dry-run")
    self.assertEqual(jobs["back-merge"]["needs"], "tag-release")
    self.assertEqual(jobs["create-release-branch"]["uses"], "quokkify/ci-kit/.github/workflows/release-branch.yml@v99.0.0")
    for name in ("create-release-branch", "refresh-release-branch", "tag-release", "back-merge"):
        self.assertEqual(jobs[name]["secrets"], {"RELEASE_APP_PRIVATE_KEY": "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"})
    self.assertNotIn("secrets", jobs["release-guard"])
def test_branch_flow_with_publish_workflow(self):
    # release_publish_workflow=.github/workflows/publish.yml, release_publish_permissions={"contents": "read", "packages": "write"}
    self.assertEqual(jobs["publish"]["permissions"], {"contents": "read", "packages": "write"})
    self.assertEqual(jobs["publish"]["secrets"], "inherit")
    self.assertEqual(jobs["back-merge"]["needs"], ["tag-release", "publish"])
    (dest / ".github/workflows/publish.yml").write_text(STUB_PUBLISH)   # workflow_call inputs version, tag, sha; one echo job
    result = subprocess.run(["actionlint", ".github/workflows/release.yml", ".github/workflows/publish.yml"], cwd=dest, capture_output=True, text=True)
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
def test_branch_flow_declaration_loads_as_release_config(self):
    # release_version_files=[{"path": "version.txt", "kind": "plain"}], release_types=["feat", "fix", "docs"], release_bump_minor_pre_major=false
    config = load_config(dest)
    self.assertEqual((config.flow, config.bump_minor_pre_major, config.release_types), ("branch", False, ("feat", "fix", "docs")))
    self.assertEqual(config.version_files, (VersionFile("version.txt", "plain"),))
    jsonschema.validate(yaml.safe_load((dest / ".ci/modules/release.yml").read_text()), self.load_schema("release", 1))
def test_branch_flow_declaration_does_not_drift(self):
    dest = self.render_modules({"core": {"toolkit_version": "v99.0.0"}, "release": {"toolkit_version": "v99.0.0", "release_flow": "branch"}})
    self.assertEqual(build_plan(dest, drift=True, src_override=str(self.repo)).findings, [])
def test_branch_flow_answers_drop_release_mode(self):
    answers = yaml.safe_load((self.render("release", "release_flow=branch") / ".copier-answers.release.yml").read_text())
    self.assertEqual(answers["release_flow"], "branch")
    self.assertNotIn("release_mode", answers)
def test_branch_caller_passes_only_declared_inputs(self):
    table = load_inputs()
    for job in jobs.values():
        if str(job.get("uses", "")).startswith("quokkify/ci-kit/.github/workflows/"):
            name = job["uses"].rsplit("/", 1)[1].split(".yml@")[0]
            self.assertLessEqual(set(job.get("with", {})), set(table[name]))
def test_release_option_validators(self):                      # in ModuleOptionsTests, via render_failure
    cases = (({"module": "release", "release_flow": "trunk"}, "trunk"),
             ({"module": "release", "release_flow": "branch", "release_types": []}, "release_types"),
             ({"module": "release", "release_flow": "branch", "release_types": ["feat", "feat"]}, "release_types"),
             ({"module": "release", "release_flow": "branch", "release_version_files": [{"path": "../v.txt", "kind": "plain"}]}, "release_version_files"),
             ({"module": "release", "release_flow": "branch", "release_version_files": [{"path": "v.txt", "kind": "json"}]}, "release_version_files"),
             ({"module": "release", "release_flow": "branch", "release_publish_workflow": "publish.yml"}, "release_publish_workflow"),
             ({"module": "release", "release_flow": "branch", "release_publish_workflow": ".github/workflows/p.yml", "release_publish_permissions": {"packages": "write"}}, "release_publish_permissions"))
    for data, message in cases:
        with self.subTest(data=data):
            self.assertIn(message, render_failure(data))
```

  - `tests/test_privileged_workflow_hardening.py::test_callers_grant_everything_the_jobs_request`: replace the regex strip of the template (it would merge both flows into one document) with `render_tree(shared_template_repo(), None, {"module": "release", "toolkit_version": "v99.0.0"})`, keeping the assertions; add `test_branch_callers_grant_what_each_called_job_requests`: render with `release_flow=branch`, and for each caller job that calls a ci-kit workflow, every scope of every job in `.github/workflows/<name>.yml` has rank ≤ the caller job's `permissions` (ranks `none` 0, `read` 1, `write` 2; a scope absent from the caller counts as `none`, because the caller's top-level is `contents: read`).
  - `tests/scenarios/modules/core-release-branch.yml`: `core: {project_name: fixture-release, toolkit_version: v1.0.0}`, `release: {toolkit_version: v1.0.0, release_flow: branch, release_version_files: [{path: version.txt, kind: plain}]}` (no publish workflow: actionlint resolves `uses: ./…` reusable workflows from disk, and scenario renders contain no project workflow). Add `"core-release-branch"` to `SCENARIOS` in `tests/test_generated_output.py`.
  - `scripts/validate.py` `invalid_cases`: `("release", "release_flow trunk", {"release_flow": "trunk"})` and `("release", "release_types empty", {"release_flow": "branch", "release_types": []})`.
- [ ] **Step 3: Run** `python -m unittest tests.test_modules_render tests.test_privileged_workflow_hardening tests.test_generated_output -v`. Expected: the new tests FAIL; the golden test PASSES (it pins today's output).
- [ ] **Step 4: Implement** the questions, `_exclude` entry, both templates; update the `release` row of `docs/modules.md` to `release_flow`, `release_mode` (Release Please flow), `release_bump_minor_pre_major`, `release_types`, `release_version_files`, `release_publish_workflow`, `release_publish_permissions` (branch flow).
- [ ] **Step 5: Run** the Step 3 command and `python scripts/validate.py --static` (renders every scenario, including the new one, through Copier and actionlint). Expected: PASS, `static validation: OK`.
- [ ] **Step 6: Commit** `git commit -m "feat(release): render the release-branch flow from a release_flow answer"`.

---

### Task 8: Releasing chapter in the generated guide

**Files:**
- Modify: `modules/core/template/docs/ci-kit.md.jinja` (new `## Releasing` section before `## Check the installation`)
- Test: `tests/test_modules_render.py` (`ModuleOptionsTests`)

**Interfaces:**
- Consumes: names from Tasks 2-7 (workflow name `Release`, job names, inputs `bump`/`version`/`dry-run`, codes).
- Produces: chapter text. The core module cannot see the release module's answers, so the chapter renders unconditionally and opens with: "This chapter applies when the `release` module answers `release_flow: branch`. With `release-please` (the default), releases are Release Please pull requests on the default branch." The existing `git switch main` line under "Update to a newer toolkit release" is left to Plan 3 (fleet wording).

  Subsections and the facts each must state (wording free, facts exact):
  - `### Normal release`: run the `Release` workflow from `dev` (inputs `bump` `auto|patch|minor|major`, `version` `X.Y.Z`, `dry-run`); it opens `Release X.Y.Z` into `main`; merge with a merge commit; tag, GitHub Release, publish and back-merge follow; start with `dry-run: true` on a new repository.
  - `### Fix before release`: fix PR squash-merged into `dev`, then `git cherry-pick -x <sha>` of its squash commit onto `release/X.Y.Z` and push; the notes refresh themselves; the version never changes. An edited pull request title or body reaches the notes through a manual run, `gh workflow run release.yml --ref release/X.Y.Z` (it ignores `bump` and `version`; with `dry-run: true` it runs nothing). The `chore(release):` subject prefix is reserved on release branches.
  - `### Cancel`: close the PR, delete `release/X.Y.Z`; the next cut computes the same version.
  - `### Hotfix`: `git switch -c release/X.Y.(Z+1) origin/main`, commit the fix, push; the refresh job writes the notes and opens the PR. With a release already open: release the hotfix first, then merge `origin/main` into the open `release/X.Y.Z` (`Release guard` demands it at the next push to the release branch). One release is cut from `dev` at a time.
  - `### Roll forward`: never move or delete a tag; revert through a hotfix.
  - Pull request bodies (open item of Plan 1 Task 9a): a pull request's body stays a release input until its release is merged, and after the cut it no longer changes the version, because a `BEGIN_COMMIT_OVERRIDE` block in it replaces the merged commit's message, also after merge; an applied override is announced by a `::notice::` line in the job log; a `BEGIN_NESTED_COMMIT` marker or an unterminated block added late stops the cut until the body is edited. The override is read only when both markers stand alone on a line.
  - `### When a job fails`: a table with the rows of design 5.6 that apply to consumers (create-release-branch, refresh-release-branch, release-guard, tag-release, publish, back-merge), columns "Failure leaves", "Recovery", and the matching `CIK-REL-*` code linked to `https://github.com/quokkify/ci-kit/blob/{{ toolkit_version }}/docs/errors/<code>.md`, plus rows for "nothing to release" (exit 3, red; the way out is `bump`) and an empty `RELEASE_APP_CLIENT_ID`. The re-run advice is limited to transient failures; the `refresh-release-branch` row for `CIK-REL-005` covers a last release of this version or a later one.
  - The one-time setup: the App installed with `Contents`, `Pull requests` and `Workflows` read and write; org variable `RELEASE_APP_CLIENT_ID` (the App's Client ID, from its settings page), org secret `RELEASE_APP_PRIVATE_KEY`, both granted to this repository.

- [ ] **Step 1: Write the failing test**

```python
def test_core_guide_has_releasing_chapter(self):
    guide = render_tree(shared_template_repo(), None, {"module": "core", "toolkit_version": PIN})["docs/ci-kit.md"].decode()
    for heading in ("## Releasing", "### Normal release", "### Fix before release", "### Cancel", "### Hotfix", "### Roll forward", "### When a job fails"):
        self.assertIn(f"\n{heading}\n", guide)
    for text in ("release_flow: branch", "git cherry-pick -x", "RELEASE_APP_CLIENT_ID", "RELEASE_APP_PRIVATE_KEY",
                 f"blob/{PIN}/docs/errors/CIK-REL-013.md"):
        self.assertIn(text, guide)
    self.assertLess(guide.index("## Releasing"), guide.index("## Check the installation"))
```

- [ ] **Step 2: Run** `python -m unittest tests.test_modules_render.ModuleOptionsTests.test_core_guide_has_releasing_chapter -v`. Expected: FAIL.
- [ ] **Step 3: Write the chapter.**
- [ ] **Step 4: Run** the test, `python -m unittest tests.test_generated_output -v` (no trailing whitespace, one final newline) and `python scripts/validate.py --static` (checks `docs/ci-kit.md` for unrendered Jinja and relative links). Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "docs(core): add the Releasing chapter to the generated guide"`.

---

## Before hand-back

- [ ] `python scripts/validate.py` (full canonical suite), `actionlint -ignore 'property "workflow_(repository|sha)" is not defined' .github/workflows/*.yml examples/*.yml`, `git diff --check main...HEAD`. Report any tool that is not installed instead of skipping silently.
- [ ] `python scripts/run_test_suites.py --list-shards 4`; if a new suite takes more than 10 s locally, add it to `SUITE_WEIGHTS` in `scripts/run_test_suites.py` with its measured seconds.
- [ ] Inspect every changed file for `skip`, `.only`, `TODO`, `NotImplementedError` and assertion-free tests.
