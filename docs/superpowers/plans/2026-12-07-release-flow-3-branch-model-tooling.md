# Release Flow, Phase 3: Branch-Model Tooling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give ci-kit everything a repository needs to move from trunk to the `dev → release/X.Y.Z → main` branch model, without changing how any repository behaves until its owner runs the migration: `[dev, main]` trigger filters, the four flow rulesets, a dry-run-first migration script with rollback, `ci-kit release doctor`, and fleet reporting that knows about `dev`.

**Architecture:** One new data module `tools/ci_kit/release/branch_model.py` holds the constants of the branch model (ruleset profiles, the guard context, repository settings) so `scripts/reconcile_ruleset.py`, `scripts/migrate_release_flow.py` and `ci_kit.release.doctor` agree by construction. `reconcile_ruleset.py` gains `--profile`, keeps its legacy `--branch` mode byte-for-byte, and stays the only code that writes rulesets; the migration script calls its `reconcile()` and reuses its `GitHubClient`, as `scripts/migration_checks.py` already does. `doctor` is read-only and talks to GitHub only through Plan 1's `Gh`. `scripts/fleet_health.py` adds a `release_flow` observation that `scripts/update_copier_fleet.py` turns into attention rows.

**Tech Stack:** Python 3.12, `unittest`, PyYAML, `jsonschema` (schema fixture), Copier render helpers in `tests/module_test_support.py`, GitHub REST API `2022-11-28`.

**Spec:** `docs/superpowers/specs/2026-12-07-dev-main-release-flow-design.md`

> **Executed on 2026-12-11.** Where a task's step text differs from the code on the branch or from the design's section "Amendments after implementing Plan 3 (2026-12-11)", the code and that section are authoritative. Two tasks were added during execution: Task 9 (the release guard without a token; the guide's prerequisites) and Task 10 (the back-merge moved out of `flow.py`).

## Deviations from the contract

- **Design 5.7 says `git switch main` → `dev` in the core docs template.** The template is also rendered for repositories that stay on `main` only, so the line switches to the repository's default branch instead (Task 1).
- **Addition, not a change:** `tools/ci_kit/release/branch_model.py` (constants only, no I/O). The contract fixes Plan 3's `doctor.py`; this module is the private helper that keeps `doctor`, the reconciler and the migration script on one definition of the four rulesets. Plan 2 may import `GUARD_CONTEXT` from it; nothing in Plans 1–2 is renamed.
- `doctor` signature is exactly `doctor(repository: str, gh: Gh, repo: Path | None = None) -> int`. The CLI flag for the repository is `--repository OWNER/REPO` (not `--repo`), because every existing `ci-kit` subcommand uses `--repo` for a local path (`tools/ci_kit/cli.py:203-224`); the optional local clone is `--checkout PATH`.
- The migration script is a maintainer script under `scripts/`, so it uses `reconcile_ruleset.GitHubClient`, not `ci_kit.release.gh.Gh`: it must call `reconcile()`, which is typed against that client. Only `doctor` uses `Gh`.

## Global Constraints

- Branch `feat/release-flow-branch-model-tooling`. Never commit to `main`. No tags, no push, no PR, no GitHub write from the implementer.
- Nothing in tests touches the network or a real repository: every GitHub call goes to a fake. Every mutation in the shipped code sits behind `--apply` (migration) or `--active` (reconciler); the default of both scripts performs only `GET` requests.
- Branch names: `dev`, `main`, `release/X.Y.Z`, `back-merge/vX.Y.Z`. Ruleset names: `ci-kit/flow/dev`, `ci-kit/flow/main`, `ci-kit/flow/release`, `ci-kit/flow/tags`. Guard context: `Release guard / verify` (design section 7: confirm in the rehearsal before the first real ruleset write).
- Ruleset table (design 5.4), no bypass actors:
  - `ci-kit/flow/dev`, target `branch`, `refs/heads/dev`: `deletion`, `non_fast_forward`, `pull_request` (`allowed_merge_methods: [squash, merge]`), `required_status_checks` = today's list.
  - `ci-kit/flow/main`, target `branch`, `refs/heads/main`: same rules, `allowed_merge_methods: [merge]`, required checks = today's list + `Release guard / verify`.
  - `ci-kit/flow/release`, target `branch`, `refs/heads/release/**`: `non_fast_forward` only.
  - `ci-kit/flow/tags`, target `tag`, `refs/tags/v*`: `deletion` and `update` (`update_allows_fetch_and_merge: false`); no `creation` rule.
- `--approvals` defaults to `1`; the fleet (migration script) passes `0`. Flow profiles have no `evaluate` step: `--dry-run`, then `--active`.
- Repository settings (design 5.4): `allow_merge_commit=true`, `allow_squash_merge=true`, `allow_rebase_merge=false`, `allow_auto_merge=true`, `delete_branch_on_merge=true`, `merge_commit_title=PR_TITLE`, `squash_merge_commit_title=PR_TITLE`; `squash_merge_commit_message` keeps the repository's value.
- Templates render `branches: [dev, main]` unconditionally (a filter on a missing branch is inert).
- Each commit passes `python scripts/validate.py --static`. Before hand-back: `python scripts/validate.py`, `actionlint .github/workflows/*.yml examples/*.yml` (say so if actionlint is not installed), `git diff --check`. Install dependencies first with `python -m pip install -e .`.
- Conventional Commits. Public repository: no machine paths, personal names, tokens or internal URLs in committed files. No skipped, focused or assertion-free tests; no TODO placeholders.

## Review Focus

1. **A repository whose hand-made ruleset is ambiguous** (two non-`ci-kit/` branch rulesets on `~DEFAULT_BRANCH`/`refs/heads/main`, or one targeting `refs/heads/main` explicitly): the migration must refuse and ask for `--legacy-ruleset ID`, never guess which one carries "today's checks" (Task 6, `test_ambiguous_legacy_ruleset_refuses`).
2. **A migration re-run after a partial failure** (stopped after `ci-kit/flow/main` was created, before the default switch): a second `--apply` resumes at the default switch, sends no second `POST /rulesets`, and ends with every step `done` (Task 6, `test_rerun_after_partial_apply_resumes_without_duplicates`).
3. **Legacy reconciler runs against GitHub readbacks that now carry `allowed_merge_methods`**: `--branch main` with an existing ruleset whose readback lists all three methods must stay `noop`, not turn into a readback mismatch (Task 2, `test_legacy_mode_treats_absent_merge_methods_as_github_default`).
4. **A Release Please config the derivation cannot express** (several packages, a non-`simple` release type, a `json`/`xml` `extra-files` entry): refuse and name the entry instead of silently dropping a version file (Task 5, `test_derivation_refuses_what_it_cannot_express`).
5. **`doctor` with a token that cannot read org installations or Actions variables**: that check is `unknown` naming the missing read access, the other checks still run, exit 1, and no traceback (Task 8, `test_forbidden_endpoint_is_unknown_not_a_crash`).

---

### Task 1: `[dev, main]` trigger filters and the core docs template

**Files:**
- Modify: `modules/core/template/.github/workflows/validate.yml.jinja:5-6` (`push.branches`)
- Modify: `modules/security/template/.github/workflows/codeql.yml.jinja:5-6`, `modules/security/template/.github/workflows/gitleaks.yml.jinja:5-6`
- Modify: `modules/labels/template/.github/workflows/labels.yml.jinja:4-5`
- Modify: `.github/workflows/validate-toolkit.yml:5-6`, `.github/workflows/codeql.yml:4-5`
- Modify: `modules/core/template/docs/ci-kit.md.jinja:41` (`git switch main && git pull --ff-only` → `git switch "$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)" && git pull --ff-only`; the snippet already uses `gh` on its next line, and consumers that stay on `main` only must not be told to switch to `dev`)
- Modify: `tests/test_labels_workflow.py:139` (pins `{"branches": ["main"], ...}`)
- Create: `tests/test_branch_filters.py`

**Interfaces:**
- Produces: every listed workflow has `push: {branches: [dev, main]}` (labels keeps its `paths`). `release.yml.jinja` is Plan 2's and is not touched.

- [ ] **Step 1: Failing tests.** In `tests/test_branch_filters.py` (import `rendered_repo` from `module_test_support` the way `tests/test_labels_workflow.py:15-16` does; load YAML and map the `True` key to `"on"` as `tests/test_labels_workflow.py:24-27` does):
  - `test_rendered_module_workflows_push_on_dev_and_main`: render `rendered_repo("core", "security", "labels")`; for `.github/workflows/validate.yml`, `codeql.yml`, `gitleaks.yml`: `on["push"] == {"branches": ["dev", "main"]}`; `labels.yml`: `on["push"]["branches"] == ["dev", "main"]`.
  - `test_pull_request_triggers_stay_unfiltered`: in the rendered `validate.yml`, `codeql.yml`, `gitleaks.yml`, `on["pull_request"]` is `None` (no `branches` key), so PRs into both `dev` and `main` run.
  - `test_toolkit_own_workflows_push_on_dev_and_main`: `.github/workflows/validate-toolkit.yml` and `.github/workflows/codeql.yml` have `on["push"] == {"branches": ["dev", "main"]}`.
  - `test_ci_kit_doc_updates_from_the_default_branch`: rendered `docs/ci-kit.md` contains `git switch "$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)" && git pull --ff-only` and neither `git switch main` nor `git switch dev`.
  - Change `tests/test_labels_workflow.py:139` to expect `{"branches": ["dev", "main"], "paths": [".github/labels.yml", ".github/workflows/labels.yml"]}`.
- [ ] **Step 2:** Run `python -m unittest tests.test_branch_filters tests.test_labels_workflow -v`. Expected: the five new/changed assertions fail on `['main']` / `git switch main`.
- [ ] **Step 3: Edit the six workflow files and the doc template** to the values above (flow-style `[dev, main]`, matching the files' current style).
- [ ] **Step 4:** Run `python -m unittest tests.test_branch_filters tests.test_labels_workflow tests.test_codeql_module tests.test_modules_render -v` and `python scripts/validate.py --static`. Expected: all pass (the latter also runs actionlint on `.github/workflows/*.yml`).
- [ ] **Step 5: Commit.** `ci(templates): run push workflows on dev and main`

### Task 2: Branch-model constants and `reconcile_ruleset.py` profiles

**Files:**
- Create: `tools/ci_kit/release/branch_model.py`
- Modify: `scripts/reconcile_ruleset.py`: `ReconcileError` (l.21-22), `GitHubClient.request` (l.30-57), `build_desired` (l.77-125), `_policy_view` (l.137-188), `reconcile` (l.285-350), `parser` (l.353-364), `main` (l.367-382)
- Modify: `tests/test_reconcile_ruleset.py`
- Modify: `tests/fixtures/README.md:9` (fixture scope sentence only; the JSON already contains `allowed_merge_methods`, the `update`/`creation` rules and `target: tag`, so the fixture and its SHA-256 stay unchanged)
- Modify: `docs/security.md:45-70` (rulesets section: profiles, `--approvals`, `--allow-unpublished`, no `evaluate` for profiles)

**Interfaces:**
- Produces in `ci_kit.release.branch_model` (frozen data, no I/O):
  ```python
  DEV = "dev"; MAIN = "main"; RELEASE_PREFIX = "release/"; BACK_MERGE_PREFIX = "back-merge/"
  GUARD_CONTEXT = "Release guard / verify"
  FLEET_APPROVALS = 0
  MERGE_METHODS = ("merge", "squash", "rebase")          # GitHub's default when a ruleset omits the field

  @dataclass(frozen=True)
  class RulesetProfile:
      key: str                                   # "dev" | "main" | "release" | "tags"
      name: str                                  # "ci-kit/flow/<key>"
      target: str                                # "branch" | "tag"
      include: str                               # ref pattern
      rules: tuple[str, ...]                     # rule types, request order
      merge_methods: tuple[str, ...] | None      # pull_request.allowed_merge_methods
      takes_checks: bool

  PROFILES: dict[str, RulesetProfile]            # exactly the four rows of Global Constraints
  REPOSITORY_SETTINGS: dict[str, bool | str]     # the seven values of Global Constraints
  ```
- Produces in `scripts/reconcile_ruleset.py` (existing positional signatures unchanged; `scripts/migration_checks.py:37,140,315` keeps working):
  - `class ReconcileError(RuntimeError)` gains `__init__(self, message: str, *, status: int | None = None)` and attribute `status`; `GitHubClient.request` passes `status=exc.code` on `HTTPError`.
  - `build_desired(name, branch, checks, mode, codeql_threshold, *, approvals: int = 1, merge_methods: Sequence[str] | None = None) -> dict[str, Any]`
  - `build_profile_desired(profile: str, checks: list[str], mode: str, *, approvals: int = 1, merge_methods: Sequence[str] | None = None, codeql_threshold: str | None = None) -> dict[str, Any]`
  - `reconcile(client, repo, branch, checks, revision, mode, dry_run, codeql_threshold=None, *, profile: str | None = None, approvals: int = 1, merge_methods: Sequence[str] | None = None, allow_unpublished: Sequence[str] = ()) -> dict[str, Any]`; result gains key `"profile"` (`None` in legacy mode).

- [ ] **Step 1: Failing tests** in `tests/test_reconcile_ruleset.py` (reuse `FakeClient` and `_client`; add `sys.path.insert(0, str(ROOT / "tools"))` and import `branch_model`):
  - `test_profiles_match_the_design_table`: for each key, `build_profile_desired(key, checks, "active", approvals=0)` gives `name`, `target`, `conditions.ref_name.include == [include]`, `exclude == []`, the rule types in order, and for `dev`/`main` `pull_request.parameters.allowed_merge_methods == ["squash", "merge"]` / `["merge"]` and `required_approving_review_count == 0`; `tags` rules equal `[{"type": "deletion"}, {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}]`; `release` rules equal `[{"type": "non_fast_forward"}]`. Use `checks=["Validate"]` for dev, `["Validate", "Release guard / verify"]` for main, `[]` for the others.
  - `test_zero_approvals_drop_last_push_approval`: `require_last_push_approval` is `False` with `approvals=0`, `True` with `approvals=1` (today's value; it would otherwise demand a second person on every PR).
  - `test_main_profile_requires_the_guard_check`: `build_profile_desired("main", ["Validate"], "active")` raises `ReconcileError` matching `Release guard / verify`.
  - `test_release_and_tags_refuse_checks_and_codeql`: `--check` or a CodeQL threshold with `release`/`tags` raises; `dev`/`main` with no check raises.
  - `test_profiles_have_no_evaluate_step`: `reconcile(..., mode="evaluate", dry_run=False, profile="dev")` raises matching `--dry-run` and `--active`; with `dry_run=True` it returns `desired["enforcement"] == "active"` and makes no `POST`/`PUT`.
  - `test_allow_unpublished_skips_only_named_contexts`: published `["Validate"]`; `profile="main"`, checks `["Validate", GUARD_CONTEXT]`, `allow_unpublished=[GUARD_CONTEXT]` → succeeds (create + readback); without it → `ReconcileError` naming the guard; `allow_unpublished=["Other"]` (not in checks) → `ReconcileError`.
  - `test_release_and_tags_need_no_revision`: `profile="tags"`, `revision=None`, `mode="active"`, `dry_run=False` → creates; no `check-runs` request in `client.calls`.
  - `test_profile_create_then_noop_repeat`: same shape as `test_create_then_idempotent_repeat_uses_realistic_list_and_detail_shapes` for `profile="dev"` → `create`, then `noop` with one `POST` total.
  - `test_legacy_mode_treats_absent_merge_methods_as_github_default`: legacy `build_desired(...)` has no `allowed_merge_methods` key; an existing detail whose `pull_request.parameters` adds `"allowed_merge_methods": ["rebase", "merge", "squash"]` makes `reconcile(..., "main", ...)` return `action == "noop"`.
  - `test_policy_view_compares_merge_methods_unordered`: `["merge", "squash"]` equals `["squash", "merge"]`; `["merge"]` differs from `["merge", "squash"]`.
  - `test_http_error_carries_status`: as `test_http_error_body_is_safely_truncated` with code 404 → `caught.exception.status == 404`.
  - Extend `test_complete_post_and_put_bodies_match_pinned_github_schema` with a `subTest` per profile validating the POST body of `build_profile_desired`.
  - Extend `test_pinned_github_schema_rejects_invalid_complete_bodies` with: `allowed_merge_methods: ["fast-forward"]` and an `update` rule with `"parameters": {}` are rejected.
  - `test_cli_profile_flags`: `parser()` accepts `--profile {dev,main,release,tags}`, repeatable `--allowed-merge-method {merge,squash,rebase}`, `--approvals N`, repeatable `--allow-unpublished`; `main([... "--profile", "dev", "--branch", "main" ...])` exits 2 (`--branch` is legacy only); `--profile dev` without `--dry-run` or `--active` exits 2; `--approvals -1` exits 2.
- [ ] **Step 2:** Run `python -m unittest tests.test_reconcile_ruleset -v`. Expected: new tests fail (`build_profile_desired` missing, unexpected keyword arguments); existing tests pass.
- [ ] **Step 3: Implement `branch_model.py`** with the values of Global Constraints.
- [ ] **Step 4: Implement the reconciler changes.**
  - `reconcile_ruleset.py` imports `branch_model` with the `sys.path.insert(0, <repo>/tools)` pattern of `scripts/migration_checks.py:32-33`.
  - One private builder for the `pull_request` rule: `required_approving_review_count=approvals`, `dismiss_stale_reviews_on_push=True`, `require_code_owner_review=False`, `require_last_push_approval=approvals > 0`, `required_review_thread_resolution=False`, and `allowed_merge_methods=list(merge_methods)` only when given. Legacy defaults reproduce today's body exactly.
  - `build_profile_desired` takes the profile's merge methods unless `merge_methods` overrides them; `tags` sets `"target": "tag"`.
  - `_policy_view`: add `allowed_merge_methods` to the compared `pull_request` keys as `sorted(params.get("allowed_merge_methods") or MERGE_METHODS)`.
  - `reconcile`: with `profile`, the name comes from the profile and `branch` is ignored; refuse `mode == "evaluate"` unless `dry_run`; in dry run, build with `"active"`; the published-context preflight runs when `revision` is set and checks `set(checks) - set(allow_unpublished)`; `--revision` is required for a mutation only when that set is non-empty. Unmanaged-rule preservation (l.308-321) is unchanged for profiles.
  - CLI: `--check` becomes optional at argparse level (validated in `build_*`); `--branch` default `None`, legacy uses `"main"`; `--profile` refuses `--branch`; with `--profile`, `--active` or `--dry-run` is required; `--approvals` must be `>= 0`.
- [ ] **Step 5: Docs.** `tests/fixtures/README.md:9`: add "the `allowed_merge_methods` pull-request parameter, the `update` rule and tag-targeted rulesets" to the scope sentence. `docs/security.md`: a "Release-flow rulesets" paragraph after the existing rulesets text with the profile table (one line per profile), the commands `python scripts/reconcile_ruleset.py --repo OWNER/REPOSITORY --profile main --approvals 0 --check <today's check> --check "Release guard / verify" --allow-unpublished "Release guard / verify" --revision SHA --dry-run` then `--active`, and the sentence that `evaluate` is an Enterprise feature and is skipped for profiles.
- [ ] **Step 6:** Run `python -m unittest tests.test_reconcile_ruleset tests.test_migration_checks -v`, `python tests/test_reconcile_ruleset.py` (the CI entrypoint, `.github/workflows/validate-toolkit.yml:65-66`) and `python scripts/validate.py --static`. Expected: all pass.
- [ ] **Step 7: Commit.** `feat(rulesets): add dev, main, release and tags flow profiles`

### Task 3: Fleet wording for a default branch that is not `main`

**Files:**
- Modify: `scripts/update_copier_fleet.py`: `console_lines` (l.501-517, `release-please=` label), `feature_summary` (l.520-528, key `"release-please"`), `ATTENTION_BUCKETS` (l.577-586, `"main-ci"` labels), `attention_facts` (l.717-719), fleet table header and explanation (l.905, l.917-921), `create_pull_request` body (l.1390-1393), `add_module_pull_request` body (l.2009)
- Modify: `tests/test_update_copier_fleet.py:1297, 1453, 1641, 1818, 1820`
- Modify: `docs/fleet-health.md:83, 89`, `docs/usage.md:79` (the "Release Please ... states" phrase → "release ... states")

**Interfaces:**
- Unchanged: `FEATURE_PATHS["release_please"]`, the `TemplateInventory.release_please` field, JSON keys and `schema_version` 6 (labels only change in human output).

- [ ] **Step 1: Update the pinned strings first** (they become the failing tests):
  - l.1297 body: `"This keeps the organization baseline (validation, CodeQL, Gitleaks, release automation, and Renovate) synchronized while leaving merge approval to maintainers.\n\n"`.
  - l.1453: `self.assertIn("workflow on the default branch", body)`.
  - l.1641: header `"| Repository | Template | CI on default branch | Last automation PR |\n| --- | --- | --- | --- |"`.
  - l.1818: verdict `"## Copier fleet: ❌ action required — 1 failing CI on the default branch\n"`; l.1820: `"CI on the default branch failing: Tests. Health exception expired on 2026-09-01: waiting on vendor."`.
  - New `test_console_and_summary_label_the_release_feature`: for an inventory with `release_please="enabled"`, `console_lines` contains `release=on` and not `release-please=`; `feature_summary(...)[0]` contains `release=1/1`.
- [ ] **Step 2:** Run `python -m unittest tests.test_update_copier_fleet -v`. Expected: exactly these six assertions fail.
- [ ] **Step 3: Edit the strings in `update_copier_fleet.py`.** Bucket `main-ci` keeps its key; singular and plural become `"failing CI on the default branch"`. Explanation text: `**CI on default branch** counts required checks ...`.
- [ ] **Step 4:** Run `python -m unittest tests.test_update_copier_fleet tests.test_fleet_health -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 5: Commit.** `fix(fleet): name the default branch instead of main in reports`

### Task 4: `fleet_health.py` release-flow signals and their attention rows

**Files:**
- Modify: `scripts/fleet_health.py`: new function after `check_evidence` (l.104-141); `collect_health` (l.144-227) calls it and invalidates it in the recheck block (l.215-226)
- Modify: `scripts/update_copier_fleet.py`: `ATTENTION_BUCKETS` (l.577-586), `attention_facts` (l.664-720)
- Modify: `tests/test_fleet_health.py` (`API` fake, l.31-84), `tests/test_update_copier_fleet.py` (`FleetReportTests`, l.1615)
- Modify: `docs/fleet-health.md` (attention order at l.82-85; one paragraph on the release-flow signals)

**Interfaces:**
- Produces in `fleet_health`:
  ```python
  RELEASE_PR_MAX_AGE_HOURS = 168      # decided here: one week (design section 7 leaves thresholds to the builder)
  BACK_MERGE_PR_MAX_AGE_HOURS = 24    # design 5.5
  def release_flow_signals(request: Callable[[str], Any], repository: str, default_branch: str, sha: str, now: datetime) -> dict[str, Any]
  ```
  Returns `{"status": "observed", "flow": "branch" | "release-please" | None, "signals": [...]}` or `unknown(reason)`. Each signal: `{"signal": <id>, "detail": str}` plus `"url"`, `"number"`, `"age_hours"` for PR signals. Ids: `default-branch-not-dev`, `main-not-ancestor-of-dev`, `stale-release-pull-request`, `stale-back-merge-pull-request`.
- `collect_health` result gains key `release_flow` (always present once the default revision is known).
- Produces in `update_copier_fleet`: bucket `AttentionBucket("release-flow", "release-flow problem", "release-flow problems", "⚠️")`, ordered right after `main-ci`.

Behaviour of `release_flow_signals`:
- `flow` = `release_flow` from `repos/{r}/contents/.copier-answers.release.yml?ref={sha}` (base64 YAML, as l.159-162); `None` answer (404) → `flow: None`, no signals; a missing key → `"release-please"`. Only `flow == "branch"` yields signals.
- `default-branch-not-dev` when `default_branch != "dev"`.
- `main-not-ancestor-of-dev`: `repos/{r}/compare/dev...main`; signal unless `status` is `behind` or `identical`.
- Stale PRs: `pages(request, f"repos/{r}/pulls?state=open&base=main")`, same-repository heads starting `release/`, age from `created_at` over `RELEASE_PR_MAX_AGE_HOURS`; `base=dev` with heads starting `back-merge/` over `BACK_MERGE_PR_MAX_AGE_HOURS`.
- Any exception → `unknown("release-flow evidence unavailable")`, never raised.

- [ ] **Step 1: Failing tests.** Extend `API` with `release_answers: str | None = None` (served base64 for `/contents/.copier-answers.release.yml?ref=`, `None` when unset), `compare_status = "behind"` for `repos/acme/demo/compare/dev...main`, and route `/pulls?state=open&base=` to `self.flow_pulls = []`. Tests in `HealthTests`:
  - `test_release_please_repository_has_no_flow_signals`: no answers → `result["release_flow"] == {"status": "observed", "flow": None, "signals": []}`.
  - `test_branch_flow_on_main_default_is_a_signal`: answers `release_flow: branch\n`, default `main` → one signal `default-branch-not-dev`.
  - `test_main_not_ancestor_of_dev`: default `dev` (fake returns `{"default_branch": "dev"}` and serves `commits/dev`), `compare_status = "diverged"` → signal `main-not-ancestor-of-dev`; `"identical"` → none.
  - `test_stale_release_and_back_merge_pull_requests`: with `NOW`, a `release/1.2.0` PR created 8 days earlier → `stale-release-pull-request` with `age_hours == 192`; a `back-merge/v1.2.0` PR into `dev` created 25 hours earlier → `stale-back-merge-pull-request`; a 23-hour back-merge and a fork-headed `release/9.9.9` → no signal.
  - `test_flow_evidence_failure_is_unknown`: `denied` contains `compare/` → `release_flow["status"] == "unknown"`, `default_ci` unaffected.
  - `test_default_advancing_invalidates_flow_signals`: `default_stale = True` → `release_flow["status"] == "unknown"`.
  In `FleetReportTests`:
  - `test_release_flow_signals_need_attention`: health with the four signals renders one `⚠️` row for the repository whose text contains `` Default branch is `main`, not `dev`, on the release-branch flow. `` and `` `main` is not an ancestor of `dev`: a back-merge is pending. `` and a link `[#7](https://github.com/quokkify/a/pull/7)`; the verdict line counts `1 release-flow problem`.
  - `test_flow_signal_text_is_sanitized`: a `detail` of `"| x\n# <script>"` renders as entities like `test_reports_preserve_old_fields_and_sanitize_health_markdown`.
- [ ] **Step 2:** Run `python -m unittest tests.test_fleet_health tests.test_update_copier_fleet -v`. Expected: new tests fail with `KeyError: 'release_flow'` / missing bucket.
- [ ] **Step 3: Implement** `release_flow_signals` and the `collect_health` wiring. Then the facts in `attention_facts`, one per signal, steps:
  - `default-branch-not-dev` → `**Run** scripts/migrate_release_flow.py for this repository.`
  - `main-not-ancestor-of-dev` → `**Merge** the open back-merge PR, or open one from back-merge/vX.Y.Z with a merge commit.`
  - `stale-release-pull-request` → happened `Release PR <link> open <age>.`, step `**Merge** or close it; a release in flight blocks the next cut.`
  - `stale-back-merge-pull-request` → happened `Back-merge PR <link> open <age>.`, step `**Fix** its checks or conflict; auto-merge completes it.`
  PR links go through `pull_request_link` (URL validated by `PULL_REQUEST_URL_PATTERN`); all free text through `markdown_text`.
- [ ] **Step 4: Docs** (`docs/fleet-health.md`): add "release-flow problem" after "failing CI on the default branch" in the attention order and one paragraph naming the four signals and both thresholds.
- [ ] **Step 5:** Run `python -m unittest tests.test_fleet_health tests.test_update_copier_fleet -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 6: Commit.** `feat(fleet): report release-flow health signals`

### Task 5: Migration script core: filter scan and derived Copier answers

**Files:**
- Create: `scripts/migrate_release_flow.py` (pure functions and CLI skeleton in this task)
- Create: `tests/test_migrate_release_flow.py` (load the script with `importlib.util.spec_from_file_location`, as `tests/test_reconcile_ruleset.py:17-22`)

**Interfaces:**
- Produces:
  ```python
  class Refusal(RuntimeError):
      """Raised by a step that changed nothing and cannot continue; the run exits 2."""
  GENERATED_WORKFLOWS = (".github/workflows/validate.yml", ".github/workflows/codeql.yml",
                         ".github/workflows/gitleaks.yml", ".github/workflows/labels.yml")
  RELEASE_WORKFLOW = ".github/workflows/release.yml"   # replaced by the flow PR; exempt from the scan

  def scan_filters(workflows: Mapping[str, str], keep_main: Collection[str] = ()) -> tuple[list[str], list[str]]
      # (blocking, notices); each item "<path>: <event> filters on main only" or similar one-liner
  def derive_release_answers(config: Mapping[str, Any], has_version_txt: bool) -> dict[str, Any]
      # keys: release_flow, release_bump_minor_pre_major, release_types, release_version_files
  def parser() -> argparse.ArgumentParser
  ```
- CLI (all flags defined now; steps arrive in Tasks 6–7): `--repo OWNER/REPO` (required), `--apply`, `--rollback`, repeatable `--check CONTEXT`, `--checks-revision SHA`, `--legacy-ruleset ID` (int), repeatable `--keep-main PATH`, `--close-release-please`, `--baseline-tag vX.Y.Z` with `--baseline-from TAG` (both or neither), `--settings-from PATH`, `--report PATH`. Token only from `GH_TOKEN`/`GITHUB_TOKEN`, as `scripts/reconcile_ruleset.py:374-376`. Exit codes: `0` every step done (or dry-run plan without refusal), `2` refusal or API error, `3` a manual step is pending.

`scan_filters` rules (design section 3 trap "required checks that only run for PRs into `main`"):
- Blocking: a `pull_request` or `pull_request_target` trigger whose `branches` names `main` and not `dev`; a file in `GENERATED_WORKFLOWS` whose `push.branches` lacks `dev` (the ci-kit template update of runbook step 1 is not merged); a workflow that is not valid YAML or has no mapping `on`.
- Notice (reported, not blocking): `push` or `workflow_run` `branches` naming `main` without `dev` in a project-owned file (docs and Pages sites legitimately stay on `main`, design 5.7).
- `RELEASE_WORKFLOW` and every path in `keep_main` are skipped entirely. `branches-ignore` is ignored. YAML `on` parsed as `True` is handled.

`derive_release_answers` rules (design 5.8 step 7; release-please option precedence: `packages["."]` over top level):
- Refuse when `packages` has a key other than `"."` (component releases; marketdesk is derived by hand in its own plan), or when the effective `release-type` is not `simple`.
- `release_bump_minor_pre_major` = effective `bump-minor-pre-major`, default `False`.
- `release_types` = types of effective `changelog-sections` without `hidden: true`, in file order; when `changelog-sections` is absent, Release Please's visible defaults `["feat", "fix", "perf", "revert"]`.
- `release_version_files` = `[{"path": "version.txt", "kind": "plain"}]` when `has_version_txt`, then each `extra-files` entry as `{"path": p, "kind": "annotated"}` (a string `p`, or an object with `type: generic`); any other entry type refuses, naming it.
- `release_flow` = `"branch"`.

- [ ] **Step 1: Failing tests.**
  - `test_pull_request_filter_on_main_blocks`: `{".github/workflows/test.yml": "on:\n  pull_request:\n    branches: [main]\n"}` → blocking `[".github/workflows/test.yml: pull_request filters on main only"]`.
  - `test_dev_and_main_filters_pass`: `branches: [dev, main]` on `pull_request` and `push` → `([], [])`.
  - `test_generated_workflow_without_dev_blocks`: `validate.yml` with `push: {branches: [main]}` → one blocking item naming the template update.
  - `test_push_on_main_is_a_notice`: project `docs.yml` with `push: {branches: [main]}` → `([], [".github/workflows/docs.yml: push filters on main only"])`.
  - `test_release_workflow_and_keep_main_are_exempt`: `release.yml` with `pull_request: {branches: [main]}` and `pr-title.yml` in `keep_main` → `([], [])`.
  - `test_unreadable_workflow_blocks`: `"on: ["` → blocking item contains `cannot read triggers`.
  - `test_derives_the_ci_kit_config`: the JSON of `modules/release/template/.github/release-please/config.json.jinja` (it contains no Jinja expressions) → `{"release_flow": "branch", "release_bump_minor_pre_major": True, "release_types": ["feat", "fix", "deps", "perf", "refactor", "revert", "chore"], "release_version_files": []}`.
  - `test_version_txt_and_extra_files`: `has_version_txt=True`, `extra-files: ["README.md", {"type": "generic", "path": "docs/configuration.md"}]` → `[{"path": "version.txt", "kind": "plain"}, {"path": "README.md", "kind": "annotated"}, {"path": "docs/configuration.md", "kind": "annotated"}]`.
  - `test_absent_options_take_release_please_defaults`: `{"release-type": "simple", "packages": {".": {}}}` → `bump False`, types `["feat", "fix", "perf", "revert"]`.
  - `test_derivation_refuses_what_it_cannot_express`: (a) packages `{".": {}, "backend": {}}`, (b) `release-type: maven`, (c) `extra-files: [{"type": "json", "path": "package.json", "jsonpath": "$.version"}]` → each raises `Refusal` whose message names `backend` / `maven` / `package.json`.
  - `test_cli_guards`: `main(["--repo", "acme"])` exits 2; `--baseline-tag v1.0.0` without `--baseline-from` exits 2; `--apply --rollback` without a token returns 2 with `ERROR: set GH_TOKEN or GITHUB_TOKEN` on stderr.
- [ ] **Step 2:** Run `python -m unittest tests.test_migrate_release_flow -v`. Expected: fail, module missing.
- [ ] **Step 3: Implement** the two pure functions, `Refusal`, `parser()` and a `main(argv) -> int` that validates arguments and the token, then (until Task 6) returns 0. Module docstring: the runbook of design 5.8 in five lines, "dry-run by default; `--apply` mutates; every step reads its result back".
- [ ] **Step 4:** Run `python -m unittest tests.test_migrate_release_flow -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 5: Commit.** `feat(migration): derive release-flow answers and scan branch filters`

### Task 6: Migration forward steps against a fake GitHub

**Files:**
- Modify: `scripts/migrate_release_flow.py`
- Modify: `tests/test_migrate_release_flow.py`

**Interfaces:**
- Consumes: `reconcile_ruleset.GitHubClient`, `ReconcileError` (with `.status`, Task 2), `list_rulesets`, `_find_existing`, `reconcile(..., profile=, approvals=, allow_unpublished=)`; `branch_model.PROFILES`, `GUARD_CONTEXT`, `FLEET_APPROVALS`, `REPOSITORY_SETTINGS`; `scan_filters`, `derive_release_answers` (Task 5).
- Produces:
  ```python
  @dataclass(frozen=True)
  class Step:
      name: str
      status: Literal["done", "changed", "would-change", "pending", "refused"]
      detail: str

  def migrate(client: GitHubClient, repo: str, options: Options, *, apply: bool) -> Report
  @dataclass
  class Report:
      steps: list[Step]
      settings_before: dict[str, Any] | None   # written by the first run that changes settings
      derived_answers: dict[str, Any] | None
  # Options: frozen dataclass mirroring the CLI flags of Task 5
  ```
  `main` prints `json.dumps(asdict(report), indent=2, sort_keys=True)` (and writes it to `--report`) and returns 0/2/3 from the step statuses.

Steps, in this order; each first reads state (`done` when already true), in dry run reports `would-change` and lets later steps treat it as satisfied, with `--apply` mutates and reads back (`changed`), and refuses with a one-line reason otherwise. The first `refused` stops the run.

| # | `Step.name` | Reads | Mutation (`--apply`) | Readback / refusal |
|---|---|---|---|---|
| 1 | `branch-filters` | `GET /repos/{r}/contents/.github/workflows?ref=main`, each `*.yml`/`*.yaml` file | none | refuse on any `scan_filters` blocking item; notices go into `detail` |
| 2 | `release-please` | open PRs `GET /repos/{r}/pulls?state=open&per_page=100` with head starting `release-please--branches--main`; `GET /repos/{r}/git/matching-refs/heads/release-please--branches--main`; `GET /repos/{r}/actions/runs?branch=main&status=in_progress` | with `--close-release-please`: `PATCH /repos/{r}/pulls/{n}` `{"state": "closed"}`, then `DELETE /repos/{r}/git/refs/heads/{name}` per ref | refuse while an RP PR is open without the flag ("merge it and let its publish finish, or pass --close-release-please"), or while a run on `main` is in progress |
| 3 | `ruleset-main` | checks: `--check`, else the legacy ruleset's `required_status_checks`, else the existing `ci-kit/flow/dev`'s; refuse if none | `reconcile(client, repo, None, checks + [GUARD_CONTEXT], revision, "active", not apply, profile="main", approvals=FLEET_APPROVALS, allow_unpublished=[GUARD_CONTEXT])`, `revision` = `--checks-revision` or the tip of `main` | reconcile's readback; a missing context refuses with the hint to pass `--checks-revision` = a recent PR head |
| 4 | `dev-branch` | `GET /repos/{r}/git/ref/heads/dev` (404 = absent) | `POST /repos/{r}/git/refs` `{"ref": "refs/heads/dev", "sha": <main tip>}` | existing `dev` is accepted only when `GET /repos/{r}/compare/dev...main` is `behind`/`identical` |
| 5 | `settings` | `GET /repos/{r}` | `PATCH /repos/{r}` with `REPOSITORY_SETTINGS`, plus `merge_commit_message` kept when it is `PR_BODY`/`BLANK`, else `PR_BODY` (GitHub only pairs `PR_TITLE` titles with those; decided here) | `GET` again, every key equal; `settings_before` records the eight values read first |
| 6 | `default-branch` | `GET /repos/{r}` | `PATCH /repos/{r}` `{"default_branch": "dev"}` | **precondition:** `ci-kit/flow/main` exists with `enforcement == "active"` (read from its detail; in dry run, step 3 `would-change` counts); else refuse "protect main first" |
| 7–9 | `ruleset-dev`, `ruleset-release`, `ruleset-tags` | — | `reconcile(... profile=..., approvals=FLEET_APPROVALS)`; `dev` uses the checks of step 3 with `GUARD_CONTEXT` removed | reconcile's readback |
| 10 | `legacy-ruleset` | rulesets not named `ci-kit/…`, target `branch`, include `~DEFAULT_BRANCH` or `refs/heads/main` (detail per candidate), or `--legacy-ruleset ID` | `PUT /repos/{r}/rulesets/{id}` with the detail's `name`, `target`, `conditions`, `rules`, `bypass_actors` and `"enforcement": "disabled"` | readback `enforcement == "disabled"`; more than one candidate without `--legacy-ruleset` refuses listing their ids and names; none is `done` |
| 11 | `retarget` | open PRs with `base.ref == "main"` | `PATCH /repos/{r}/pulls/{n}` `{"base": "dev"}` for every head except `release/*` and `release-please--*` | readback `base.ref == "dev"` per PR; `detail` lists the numbers |
| 12 | `flow-pr` | `GET /repos/{r}/contents/.copier-answers.release.yml?ref=dev`, `.../contents/.github/release-please?ref=dev`, `.../contents/.github/release-please/config.json?ref=dev`, `.../contents/version.txt?ref=dev` | none | `done` when `release_flow: branch` and `.github/release-please` is absent; else `pending` with `derived_answers` set and `detail` = "open the flow PR into dev with these answers and `git rm -r .github/release-please/`"; no release answers file refuses |
| 13 | `baseline-tag` (only with `--baseline-tag`) | `GET /repos/{r}/git/ref/tags/{from}` (an annotated tag is peeled with `GET /repos/{r}/git/tags/{sha}`), `GET /repos/{r}/git/ref/tags/{tag}` | `POST /repos/{r}/git/refs` `{"ref": "refs/tags/<tag>", "sha": <peeled sha>}` | present at the same SHA is `done`; present elsewhere refuses (never moved) |

After step 13 the report ends with the next actions of runbook step 9 in `detail` of a final `Step("next", "pending" | "done", ...)`: `ci-kit release doctor --repository <r>`, then `Release` dispatched on `dev` with `dry-run: true`. Paths are URL-quoted with `urllib.parse.quote(..., safe="")` per segment as `scripts/fleet_health.py:61` does.

- [ ] **Step 1: Fake.** In the test file, `FakeGitHub` with state: `repo` settings dict (default branch `main`, the nine-repository values `allow_rebase_merge=True`, `allow_auto_merge=False`, `squash_merge_commit_message="BLANK"`), `refs` (`heads/main`, optional `heads/dev`, tags), `rulesets` (id → detail; one legacy `{"name": "main", "target": "branch", "enforcement": "active", "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}, "rules": [... required_status_checks ["Validate"] ...], "bypass_actors": []}`), `pulls`, `contents` (path@ref → text), `check_runs` (sha → names), `runs`. It implements `request(method, path, payload)` for exactly the endpoints of the table plus those `reconcile()` calls (`/rulesets?includes_parents=true&per_page=100&page=1`, `/rulesets/{id}`, `POST /rulesets`, `PUT /rulesets/{id}`, `/commits/{sha}/check-runs?...`, `/commits/{sha}/statuses?...`, `GET /repos/{r}/commits/main`), applies mutations to state, raises `ReconcileError(..., status=404)` for absent refs/contents, `AssertionError` for anything else, and records `calls`. A fixture builder `ready_repo()` returns a fake where step 1 passes (generated workflows with `[dev, main]`) and `dev`'s release answers say `release_flow: branch`.
- [ ] **Step 2: Failing tests.**
  - `test_dry_run_sends_only_get`: `migrate(fake, "acme/widgets", Options(), apply=False)` → every call method is `GET`; statuses are `would-change` for steps 3–11 and `pending` for `flow-pr` on a fake without release answers.
  - `test_apply_converges_and_reads_back`: on `ready_repo()`, `--apply` ends with default branch `dev`, settings equal `REPOSITORY_SETTINGS` and `squash_merge_commit_message == "BLANK"`, four `ci-kit/flow/*` rulesets active, legacy `disabled`, `ci-kit/flow/main` checks `["Release guard / verify", "Validate"]` (sorted, as `build_desired` sorts), `ci-kit/flow/dev` checks `["Validate"]`; `report.settings_before["allow_rebase_merge"] is True`.
  - `test_main_is_protected_before_the_default_switch`: in `fake.calls`, the index of the `POST /repos/acme/widgets/rulesets` whose payload name is `ci-kit/flow/main` is lower than the index of the `PATCH` carrying `default_branch`, and the legacy ruleset `PUT` comes after the `ci-kit/flow/dev` `POST`.
  - `test_default_switch_refuses_without_active_main_ruleset`: a fake whose `POST /rulesets` for `ci-kit/flow/main` returns enforcement `evaluate` on readback → run refuses at `ruleset-main` (readback mismatch), and no `PATCH` with `default_branch` was sent.
  - `test_default_switch_rereads_main_ruleset`: patch `module.reconcile` to return `{"action": "noop", "matches": True}` without creating anything → `--apply` refuses at `default-branch` with "protect main first"; no `PATCH` with `default_branch` was sent (the step re-reads the ruleset instead of trusting step 3).
  - `test_dev_checks_never_carry_the_guard`: `check=["Validate", "Release guard / verify"]` → `ci-kit/flow/dev` checks are `["Validate"]`.
  - `test_rerun_after_partial_apply_resumes_without_duplicates`: make `POST /repos/acme/widgets/git/refs` raise `ReconcileError("HTTP 500", status=500)` once; first `--apply` returns 2 with `dev-branch` refused; second `--apply` returns 0, exactly one `ci-kit/flow/main` ruleset exists, one `POST` for it in total.
  - `test_second_apply_is_all_done`: after a converging run, a second `--apply` reports every step `done` and sends no non-`GET` request.
  - `test_main_only_pull_request_filter_refuses_before_any_mutation`: a project `test.yml` with `pull_request: {branches: [main]}` → exit 2 at `branch-filters`, no non-`GET` call.
  - `test_open_release_please_pr_refuses_or_is_closed`: open PR head `release-please--branches--main--components--x` → refuses without the flag; with `close_release_please=True` the PR is closed and the matching refs deleted, then the run continues.
  - `test_ambiguous_legacy_ruleset_refuses`: two legacy candidates → refusal naming both ids at `ruleset-main` (checks unresolvable); with `legacy_ruleset=<id>` the run converges and only that one is disabled.
  - `test_retarget_skips_release_heads`: open PRs heads `feat/x`, `renovate/y`, `automation/copier-template-update`, `release/1.2.0` into `main` → the first three now target `dev`, the release PR still targets `main`.
  - `test_existing_dev_must_contain_main`: `heads/dev` present and compare `diverged` → refuses at `dev-branch`.
  - `test_flow_pr_pending_reports_derived_answers`: `dev` still carries `.github/release-please/config.json` (ci-kit's template config) → exit 3, `flow-pr` `pending`, `report.derived_answers == ` the dict of `test_derives_the_ci_kit_config`.
  - `test_baseline_tag_created_once_never_moved`: `baseline_tag="v0.21.1"`, `baseline_from="assets-v0.21.1"` (annotated, peels to `"d" * 40`) → creates `refs/tags/v0.21.1` at `"d" * 40`; rerun `done`; a pre-existing `v0.21.1` at `"e" * 40` refuses.
  - `test_main_prints_report_and_maps_exit_codes`: patch `module.GitHubClient` to return the fake (as `tests/test_migration_checks.py:203` patches); `main(["--repo", "acme/widgets", "--report", <tmp>])` prints JSON with `steps`, writes the same to the file, returns 3 when `flow-pr` is pending, 0 when converged.
- [ ] **Step 3:** Run `python -m unittest tests.test_migrate_release_flow -v`. Expected: the new tests fail (`migrate` missing).
- [ ] **Step 4: Implement** `Step`, `Report`, `Options`, `migrate` and one private function per row. Catch `ReconcileError` and `Refusal` per step and turn them into `refused` with the message.
- [ ] **Step 5:** Run `python -m unittest tests.test_migrate_release_flow tests.test_reconcile_ruleset -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 6: Commit.** `feat(migration): migrate a repository to the release-branch flow`

### Task 7: Migration rollback

**Files:**
- Modify: `scripts/migrate_release_flow.py`, `tests/test_migrate_release_flow.py`

**Interfaces:**
- Produces: `rollback(client: GitHubClient, repo: str, options: Options, *, apply: bool) -> Report`; `main` dispatches to it on `--rollback`.

Steps (design 5.8 "Rollback"), same `Step` semantics, this order so `main` and `dev` are never both unprotected:

| # | `Step.name` | Mutation (`--apply`) | Rule |
|---|---|---|---|
| 1 | `legacy-ruleset` | `PUT` the legacy ruleset with `"enforcement": "active"` | candidate = non-`ci-kit/` ruleset on `~DEFAULT_BRANCH`/`refs/heads/main` with enforcement `disabled`, or `--legacy-ruleset`; ambiguity refuses |
| 2 | `default-branch` | `PATCH /repos/{r}` `{"default_branch": "main"}` | precondition: step 1 `done`/`changed` |
| 3 | `flow-rulesets` | `PUT` `ci-kit/flow/dev`, `ci-kit/flow/main`, `ci-kit/flow/release` with `"enforcement": "disabled"` | `ci-kit/flow/tags` is left active (right under either flow) |
| 4 | `retarget` | open PRs `base.ref == "dev"` → `main`, except heads `back-merge/*` (listed in `detail`) | readback per PR |
| 5 | `merge-dev` | `POST /repos/{r}/pulls` `{"head": "dev", "base": "main", "title": "chore(ci): merge dev back into main"}` unless an open PR `dev → main` exists | `pending` until `compare/main...dev` is `behind`/`identical` |
| 6 | `settings` | `PATCH /repos/{r}` with the `settings_before` object read from `--settings-from` (the forward report) | without `--settings-from`: `pending`, `detail` lists today's values |
| 7 | `manual` | none | always `pending` while step 5 is: "revert the flow PR; if releases were cut under the new flow, set .github/release-please/manifest.json to the latest tag's version before re-enabling Release Please" |

- [ ] **Step 1: Failing tests** (start from the converged fake of Task 6):
  - `test_rollback_dry_run_sends_only_get`.
  - `test_rollback_restores_trunk`: `--apply --rollback --settings-from <forward report>` → default `main`, legacy `active`, the three branch flow rulesets `disabled`, `ci-kit/flow/tags` `active`, settings equal `settings_before`, one PR `dev → main` opened, exit 3 (manual steps pending).
  - `test_rollback_reenables_legacy_before_switching`: call index of the legacy `PUT` < `PATCH default_branch` < first flow-ruleset `PUT`.
  - `test_rollback_is_idempotent`: a second `--apply --rollback` sends no non-`GET` request (no second PR); every step is `done` or `pending`.
  - `test_rollback_without_settings_file_is_pending`: `settings` is `pending` and no settings `PATCH` was sent.
- [ ] **Step 2:** Run `python -m unittest tests.test_migrate_release_flow -v`. Expected: the five tests fail.
- [ ] **Step 3: Implement** `rollback` reusing the Task 6 step helpers.
- [ ] **Step 4:** Run `python -m unittest tests.test_migrate_release_flow -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 5: Docs.** In `docs/security.md`'s new "Release-flow rulesets" paragraph add two sentences: the migration script runs dry by default, `--apply` mutates with readback, `--rollback` reverses it; keep the forward `--report` file, it is the input of `--settings-from`. Re-run `python scripts/validate.py --static`.
- [ ] **Step 6: Commit.** `feat(migration): roll a repository back to trunk`

### Task 8: `ci-kit release doctor`

**Files:**
- Create: `tools/ci_kit/release/doctor.py`
- Modify: `tools/ci_kit/cli.py:199-236` (`main`): the `release` group and its `doctor` subcommand
- Create: `tests/test_release_doctor.py` (import style of `tests/test_ci_kit_gate.py:13-16`)

**Interfaces:**
- Consumes: `ci_kit.release.gh.Gh` (`api(method, path, payload=None)`; non-2xx raises `ReleaseError(message, status=<HTTP status>)`), `FakeGh` from `tests/release_test_support.py` (Plan 1), `ci_kit.release.errors.ReleaseError`, `ci_kit.release.commits.last_tag(repo, ref="origin/main") -> str | None`, `branch_model` (Task 2).
- Produces:
  ```python
  @dataclass(frozen=True)
  class Check:
      name: str
      status: Literal["ok", "warn", "fail", "unknown"]
      detail: str
  def collect(repository: str, gh: Gh, repo: Path | None = None) -> list[Check]
  def doctor(repository: str, gh: Gh, repo: Path | None = None) -> int
      # prints one line per check "<status:7><name>: <detail>"; returns 1 if any fail or unknown, else 0
  ```
- CLI: `ci-kit release doctor --repository OWNER/REPO [--checkout PATH]`; constructs `Gh(args.repository)` inside the handler (`from .release.gh import Gh`). If `tools/ci_kit/cli.py` already has `sub.add_parser("release")` (Plan 2 merged), add `doctor` to that group; otherwise create `release = sub.add_parser("release")` with `release.add_subparsers(dest="release_command", required=True)`, which Plan 2 then extends. A `ReleaseError` escaping `doctor` prints `ci-kit release doctor: <message>` to stderr and returns `exc.exit_code`.

Checks, in this order (all `GET`; a `ReleaseError` with `.status` 403/404 inside one check makes that check `unknown` with "token cannot read <what>"; any other `ReleaseError` makes it `unknown` with the message):

| `Check.name` | Source | Result |
|---|---|---|
| `default branch` | `repos/{r}` | `ok` when `dev`, else `fail` |
| `settings` | `repos/{r}` | `fail` listing every key that differs from `REPOSITORY_SETTINGS` |
| `squash message` | `repos/{r}` | always `ok`; detail = the value, plus "breaking changes need `!` in the PR title" when `BLANK` (design 5.4) |
| `ruleset ci-kit/flow/<key>` (×4) | `repos/{r}/rulesets?includes_parents=true&per_page=100&page=N`, detail `repos/{r}/rulesets/{id}` | `fail` when absent, not `active`, target/include differ, rule types differ from the profile, merge methods differ, or `bypass_actors` non-empty; detail names the approvals count |
| `required checks` | the two details | `fail` unless main's contexts == dev's contexts ∪ {`GUARD_CONTEXT`} |
| `published contexts` | newest merged PR into `dev` (`repos/{r}/pulls?state=closed&base=dev&sort=updated&direction=desc&per_page=30`), its `head.sha` check-runs and statuses; newest PR into `main` with a `release/` head for the guard | `fail` naming dev contexts never published; guard not yet published → `warn` "expected until the first release PR" |
| `release app` | `repos/{r}/actions/organization-variables?per_page=100` (`RELEASE_APP_CLIENT_ID`), `repos/{r}/actions/organization-secrets?per_page=100` (`RELEASE_APP_PRIVATE_KEY`), `orgs/{owner}/installations?per_page=100` (an installation of the App with that Client ID, not suspended), and when its `repository_selection` is `selected`, `user/installations/{id}/repositories?per_page=100` lists the repository | `fail` when a name or the installation is missing; `unknown` on 403/404 (these endpoints need admin-level read; unverified which token kinds may call the last one, verify in the rehearsal) |
| `main ancestor of dev` | `repos/{r}/compare/dev...main` | `ok` for `behind`/`identical`; `fail` otherwise, detail lists open PRs with a `back-merge/` head (`repos/{r}/pulls?state=open&base=dev`) |
| `other rulesets` | the ruleset list and details | `warn` for each active branch ruleset not named `ci-kit/flow/*` whose include has `~DEFAULT_BRANCH`, `refs/heads/dev` or `refs/heads/main` (its rules stack on the flow's) |
| `last release` | only when `repo` is given: `last_tag(repo)` | `ok`, detail the tag or "none: the first release will be 0.1.0" |

- [ ] **Step 1: Failing tests.** Use `FakeGh("acme/widgets", responses)` from `tests/release_test_support.py` (Plan 1: scripted `(method, path)` responses, a stored `ReleaseError` is raised, an unlisted call raises `AssertionError`, `calls` records every call); a 404 is `ReleaseError("HTTP 404", status=404)`. Builder `healthy()` returns responses for a fully migrated `acme/widgets` (rulesets built from `branch_model.PROFILES` with checks `["Validate"]` / `["Validate", GUARD_CONTEXT]`, settings equal `REPOSITORY_SETTINGS` plus `squash_merge_commit_message: "BLANK"`, compare `behind`, a merged dev PR whose head published `Validate`, a release PR head that published the guard, variable, secret and an `all`-selection installation).
  - `test_healthy_repository_is_green`: `doctor("acme/widgets", FakeGh("acme/widgets", healthy()))` returns 0; every `Check.status` is `ok`; every call method is `GET`.
  - `test_default_branch_and_settings_failures`: default `main` and `allow_rebase_merge: True` → two `fail` checks, detail of `settings` contains `allow_rebase_merge`; return 1.
  - `test_ruleset_shape_failures`: `ci-kit/flow/main` with `allowed_merge_methods: ["merge", "squash"]` → `fail`; `ci-kit/flow/tags` missing → `fail`; a bypass actor on `ci-kit/flow/dev` → `fail`.
  - `test_required_checks_must_differ_only_by_the_guard`: main without the guard → `required checks` `fail`.
  - `test_unpublished_guard_is_a_warning_before_the_first_release`: no release PR → `published contexts` `warn`; return 0 when everything else is ok.
  - `test_main_not_ancestor_of_dev_names_the_back_merge`: compare `diverged`, open PR `back-merge/v1.2.0` #12 → `fail` with `#12` in detail.
  - `test_forbidden_endpoint_is_unknown_not_a_crash`: `orgs/acme/installations?per_page=100` raises a 403 → `release app` `unknown` with "token cannot read", other checks still evaluated, return 1.
  - `test_other_active_ruleset_on_default_branch_warns`: an extra active ruleset `main` on `~DEFAULT_BRANCH` → `other rulesets` `warn`.
  - `test_last_release_uses_the_checkout`: patch `ci_kit.release.doctor.last_tag` to return `"v1.4.0"`; with `repo=Path(".")` the `last release` detail is `v1.4.0`; with `None` there is no `last release` check.
  - `test_cli_wires_release_doctor`: patch `ci_kit.release.gh.Gh` to return `FakeGh("acme/widgets", healthy())`; `main(["release", "doctor", "--repository", "acme/widgets"])` returns 0 and prints `ok`; `main(["release", "doctor"])` raises `SystemExit` 2.
- [ ] **Step 2:** Run `python -m unittest tests.test_release_doctor -v`. Expected: fail, module missing.
- [ ] **Step 3: Implement** `doctor.py` (one private function per row, each returning `Check`s and catching `ReleaseError`) and the CLI wiring.
- [ ] **Step 4:** Run `python -m unittest tests.test_release_doctor tests.test_ci_kit_gate tests.test_ci_kit_plan -v` and `python scripts/validate.py --static`. Expected: pass.
- [ ] **Step 5: Final verification.** `python scripts/validate.py` (full, all suites), `actionlint .github/workflows/*.yml examples/*.yml`, `git diff --check`; grep the changed files for `skip`, `only`, `TODO` and empty tests. Expected: all clean.
- [ ] **Step 6: Commit.** `feat(release): add ci-kit release doctor`

---

## Decisions made here (design left them to the builder)

- Thresholds: release PR one week (168 h), back-merge PR 24 h.
- `require_last_push_approval` follows `approvals > 0`; legacy output is unchanged.
- A ruleset without `allowed_merge_methods` compares as GitHub's default (all three), so legacy reconciles stay `noop`.
- The guard context is required by the `main` profile and is the only context the migration marks `--allow-unpublished`.
- `merge_commit_message` is kept when it is `PR_BODY`/`BLANK`, else set to `PR_BODY`.
- `doctor` emits plain findings without `CIK-*` codes. Plan 2 owns `CIK-REL-001` to `CIK-REL-014`; if `doctor` ever needs codes, they start at `CIK-REL-020`.
- Execution order: Plan 1 first. Plans 2 and 3 can follow in either order; whichever lands second adds its subcommands to the existing `ci-kit release` group.
- Multi-package Release Please configs (marketdesk) are not derived; their answers are written by hand in that repository's own plan. The baseline tag is generic (`--baseline-tag`/`--baseline-from`); marketdesk's invocation is `--baseline-tag v0.21.1 --baseline-from assets-v0.21.1`.
- Rollback needs the forward run's `--report` for the original merge settings; without it that step stays `pending`.

---

## Tasks added during execution

### Task 9: The release guard without a token; the guide's prerequisites

- `.github/workflows/release-guard.yml`: the `verify` job has `contents: read` only and the `ci-kit release guard` step has no `GH_TOKEN`; the branch-flow caller in `modules/release/template/.github/workflows/release.yml.jinja` grants `contents: read` only. `scripts/validate.py` pins those permissions and rejects any token, `github.token` or `secrets.*` in the guard (new fixture `tests/fixtures/release-flow-workflows/release-guard/invalid-github-token.yml`); a test runs the guard through the CLI with no token in the environment.
- `modules/core/template/docs/ci-kit.md.jinja`, chapter Releasing: what a repository needs before it answers `release_flow: branch` (branches, merge settings, the four rulesets with `Release guard / verify` on `main`, `.github/release-please/` removed), that `scripts/migrate_release_flow.py` prepares it and `ci-kit release doctor` reports what is missing, and a hotfix sentence true for the strict `main` ruleset.
- Commits: `fix(release): run the release guard without a token`, `docs(core): list what a repository needs before the release-branch flow`.

### Task 10: The back-merge moved out of `flow.py`

- A behaviour-preserving refactor: the back-merge and everything only it uses move verbatim to `tools/ci_kit/release/back_merge.py`; the workflow-command escaping moves from `tools/ci_kit/cli.py` to `tools/ci_kit/annotations.py`, so the release modules no longer import the CLI; `tools/ci_kit/release/commits.py` exposes its version pattern as `VERSION_PATTERN`, from which `flow.py` builds its release patterns.
- Tests change only in import paths and patch targets, plus one new test that importing `ci_kit.release.flow` and `ci_kit.release.back_merge` leaves `ci_kit.cli` unloaded.
- Commit: `refactor(release): move the back-merge out of flow.py`.
